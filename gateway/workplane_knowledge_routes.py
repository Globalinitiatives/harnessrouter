"""
A06 Knowledge Intelligence Integration - HTTP routes

Routes:
- POST /v1/workplane/knowledge/sources - Create knowledge source
- GET /v1/workplane/knowledge/sources/{id} - Get source
- GET /v1/workplane/knowledge/sources - List sources by org/workspace
- PUT /v1/workplane/knowledge/sources/{id}/sync - Update sync time
- POST /v1/workplane/knowledge/documents - Create document
- GET /v1/workplane/knowledge/documents/{id} - Get document
- GET /v1/workplane/knowledge/documents - List documents by collection
- POST /v1/workplane/knowledge/retrieval - Create retrieval request
- GET /v1/workplane/knowledge/retrieval/{id} - Get retrieval request
- GET /v1/workplane/knowledge/retrieval - List retrieval requests by entity
- POST /v1/workplane/knowledge/evidence - Create evidence
- GET /v1/workplane/knowledge/evidence/{id} - Get evidence
- GET /v1/workplane/knowledge/evidence - List evidence by retrieval
- POST /v1/workplane/knowledge/evidence/{id}/verify - Verify evidence
- POST /v1/workplane/knowledge/context - Create/update context
- GET /v1/workplane/knowledge/context - Get context by entity
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Optional
from flask import Blueprint, request, jsonify

from workplane_knowledge import (
    KnowledgeStore, KnowledgeSource, KnowledgeDocument, RetrievalRequest,
    EvidenceRecord, KnowledgeContext, SOURCE_TYPES, VERIFICATION_STATUS
)

knowledge_bp = Blueprint('knowledge', __name__, url_prefix='/v1/workplane/knowledge')

_store = None


def get_store() -> KnowledgeStore:
    global _store
    if _store is None:
        _store = KnowledgeStore()
    return _store


def set_store(store: KnowledgeStore):
    global _store
    _store = store


# Source routes
@knowledge_bp.route('/sources', methods=['POST'])
def create_source():
    """Create a knowledge source."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    store = get_store()
    
    required = ['id', 'organization_id', 'workspace_id', 'collection_name', 
                'source_type', 'connection_config']
    for field in required:
        if field not in data:
            return jsonify({'error': f'missing required field: {field}'}), 400
    
    if data['source_type'] not in SOURCE_TYPES:
        return jsonify({'error': f'invalid source_type: {data["source_type"]}'}), 400
    
    source = KnowledgeSource(
        id=data['id'],
        organization_id=data['organization_id'],
        workspace_id=data['workspace_id'],
        collection_name=data['collection_name'],
        source_type=data['source_type'],
        connection_config=data['connection_config'] if isinstance(data['connection_config'], str) else json.dumps(data['connection_config']),
        sync_schedule=data.get('sync_schedule'),
        last_synced_at=data.get('last_synced_at'),
        status=data.get('status', 'active')
    )
    
    try:
        store.create_source(source)
        return jsonify(source.to_dict()), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@knowledge_bp.route('/sources/<source_id>', methods=['GET'])
def get_source(source_id: str):
    """Get a knowledge source by ID."""
    store = get_store()
    source = store.get_source(source_id)
    if not source:
        return jsonify({'error': 'source not found'}), 404
    return jsonify(source.to_dict())


@knowledge_bp.route('/sources', methods=['GET'])
def list_sources():
    """List knowledge sources by organization and optionally workspace."""
    organization_id = request.args.get('organization_id')
    workspace_id = request.args.get('workspace_id')
    
    if not organization_id:
        return jsonify({'error': 'organization_id required'}), 400
    
    store = get_store()
    sources = store.list_sources(organization_id, workspace_id)
    return jsonify([s.to_dict() for s in sources])


@knowledge_bp.route('/sources/<source_id>/sync', methods=['PUT'])
def update_sync_time(source_id: str):
    """Update last synced time for a source."""
    store = get_store()
    source = store.update_sync_time(source_id)
    if not source:
        return jsonify({'error': 'source not found'}), 404
    return jsonify(source.to_dict())


# Document routes
@knowledge_bp.route('/documents', methods=['POST'])
def create_document():
    """Create a knowledge document."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    store = get_store()
    
    required = ['id', 'source_id', 'collection_name', 'title', 'content_hash', 'content_type']
    for field in required:
        if field not in data:
            return jsonify({'error': f'missing required field: {field}'}), 400
    
    doc = KnowledgeDocument(
        id=data['id'],
        source_id=data['source_id'],
        collection_name=data['collection_name'],
        title=data['title'],
        content_hash=data['content_hash'],
        content_type=data['content_type'],
        metadata_json=data.get('metadata_json', {}) if not isinstance(data.get('metadata_json'), str) else data.get('metadata_json', '{}')
    )
    
    try:
        store.create_document(doc)
        return jsonify(doc.to_dict()), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@knowledge_bp.route('/documents/<doc_id>', methods=['GET'])
def get_document(doc_id: str):
    """Get a knowledge document by ID."""
    store = get_store()
    doc = store.get_document(doc_id)
    if not doc:
        return jsonify({'error': 'document not found'}), 404
    return jsonify(doc.to_dict())


@knowledge_bp.route('/documents', methods=['GET'])
def list_documents():
    """List documents by collection."""
    collection_name = request.args.get('collection_name')
    
    if not collection_name:
        return jsonify({'error': 'collection_name required'}), 400
    
    store = get_store()
    docs = store.list_documents(collection_name)
    return jsonify([d.to_dict() for d in docs])


# Retrieval routes
@knowledge_bp.route('/retrieval', methods=['POST'])
def create_retrieval():
    """Create a retrieval request."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    store = get_store()
    
    required = ['entity_type', 'entity_id', 'collection_names', 'query', 'top_k']
    for field in required:
        if field not in data:
            return jsonify({'error': f'missing required field: {field}'}), 400
    
    request_obj = RetrievalRequest(
        id=data.get('id', str(uuid.uuid4())),
        entity_type=data['entity_type'],
        entity_id=data['entity_id'],
        collection_names=data['collection_names'] if isinstance(data['collection_names'], str) else json.dumps(data['collection_names']),
        query=data['query'],
        top_k=int(data['top_k']),
        results_json=data.get('results_json', []) if not isinstance(data.get('results_json'), str) else json.dumps(data.get('results_json', []))
    )
    
    try:
        store.create_retrieval_request(request_obj)
        return jsonify(request_obj.to_dict()), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@knowledge_bp.route('/retrieval/<request_id>', methods=['GET'])
def get_retrieval(request_id: str):
    """Get a retrieval request by ID."""
    store = get_store()
    request_obj = store.get_retrieval_request(request_id)
    if not request_obj:
        return jsonify({'error': 'retrieval request not found'}), 404
    return jsonify(request_obj.to_dict())


@knowledge_bp.route('/retrieval', methods=['GET'])
def list_retrieval():
    """List retrieval requests by entity."""
    entity_type = request.args.get('entity_type')
    entity_id = request.args.get('entity_id')
    
    if not entity_type or not entity_id:
        return jsonify({'error': 'entity_type and entity_id required'}), 400
    
    store = get_store()
    requests = store.list_retrieval_requests(entity_type, entity_id)
    return jsonify([r.to_dict() for r in requests])


# Evidence routes
@knowledge_bp.route('/evidence', methods=['POST'])
def create_evidence():
    """Create an evidence record."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    store = get_store()
    
    required = ['retrieval_id', 'document_id', 'snippet', 'relevance_score']
    for field in required:
        if field not in data:
            return jsonify({'error': f'missing required field: {field}'}), 400
    
    evidence = EvidenceRecord(
        id=data.get('id', str(uuid.uuid4())),
        retrieval_id=data['retrieval_id'],
        document_id=data['document_id'],
        snippet=data['snippet'],
        relevance_score=float(data['relevance_score']),
        verification_status=data.get('verification_status', 'pending'),
        verified_by=data.get('verified_by'),
        verified_at=data.get('verified_at')
    )
    
    try:
        store.create_evidence(evidence)
        return jsonify(evidence.to_dict()), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@knowledge_bp.route('/evidence/<evidence_id>', methods=['GET'])
def get_evidence(evidence_id: str):
    """Get an evidence record by ID."""
    store = get_store()
    evidence = store.get_evidence(evidence_id)
    if not evidence:
        return jsonify({'error': 'evidence not found'}), 404
    return jsonify(evidence.to_dict())


@knowledge_bp.route('/evidence', methods=['GET'])
def list_evidence():
    """List evidence by retrieval request."""
    retrieval_id = request.args.get('retrieval_id')
    
    if not retrieval_id:
        return jsonify({'error': 'retrieval_id required'}), 400
    
    store = get_store()
    evidence_list = store.list_evidence(retrieval_id)
    return jsonify([e.to_dict() for e in evidence_list])


@knowledge_bp.route('/evidence/<evidence_id>/verify', methods=['POST'])
def verify_evidence(evidence_id: str):
    """Verify an evidence record."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    verified_by = data.get('verified_by')
    if not verified_by:
        return jsonify({'error': 'verified_by required'}), 400
    
    store = get_store()
    evidence = store.verify_evidence(evidence_id, verified_by)
    return jsonify(evidence.to_dict())


# Context routes
@knowledge_bp.route('/context', methods=['POST'])
def create_or_update_context():
    """Create or update a knowledge context."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    store = get_store()
    
    required = ['entity_type', 'entity_id', 'collection_names']
    for field in required:
        if field not in data:
            return jsonify({'error': f'missing required field: {field}'}), 400
    
    context = KnowledgeContext(
        id=data.get('id', str(uuid.uuid4())),
        entity_type=data['entity_type'],
        entity_id=data['entity_id'],
        collection_names=data['collection_names'] if isinstance(data['collection_names'], str) else json.dumps(data['collection_names']),
        active_document_ids=data.get('active_document_ids', []) if not isinstance(data.get('active_document_ids'), str) else json.dumps(data.get('active_document_ids', []))
    )
    
    try:
        store.create_or_update_context(context)
        return jsonify(context.to_dict())
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@knowledge_bp.route('/context', methods=['GET'])
def get_context():
    """Get knowledge context by entity."""
    entity_type = request.args.get('entity_type')
    entity_id = request.args.get('entity_id')
    
    if not entity_type or not entity_id:
        return jsonify({'error': 'entity_type and entity_id required'}), 400
    
    store = get_store()
    context = store.get_context(entity_type, entity_id)
    if not context:
        return jsonify({'error': 'context not found'}), 404
    return jsonify(context.to_dict())
