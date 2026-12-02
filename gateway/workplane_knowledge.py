"""
A06 Knowledge Intelligence Integration

Implements:
- Knowledge source bindings: tenant/collection binding configuration
- Retrieval requests: query with provenance tracking
- Evidence records: content-hash provenance, verification status
- Knowledge context: Agent/Mission memory bindings

Schema version: 1
"""

import sqlite3
import json
import threading
import hashlib
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional, Dict, List, Any

SCHEMA_VERSION = 1

VERIFICATION_STATUS = frozenset({'pending', 'verified', 'rejected', 'stale'})
SOURCE_TYPES = frozenset({'document', 'web', 'database', 'api', 'manual'})


@dataclass
class KnowledgeSource:
    """Knowledge source configuration for a tenant."""
    id: str
    organization_id: str
    workspace_id: str
    collection_name: str
    source_type: str  # document, web, database, api, manual
    connection_config: str  # JSON config (credentials, endpoints)
    sync_schedule: Optional[str] = None  # cron expression
    last_synced_at: Optional[str] = None
    status: str = 'active'  # active, paused, error
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
        if not isinstance(self.connection_config, str):
            self.connection_config = json.dumps(self.connection_config)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'organization_id': self.organization_id,
            'workspace_id': self.workspace_id,
            'collection_name': self.collection_name,
            'source_type': self.source_type,
            'connection_config': json.loads(self.connection_config) if isinstance(self.connection_config, str) else self.connection_config,
            'sync_schedule': self.sync_schedule,
            'last_synced_at': self.last_synced_at,
            'status': self.status,
            'created_at': self.created_at
        }


@dataclass
class KnowledgeDocument:
    """Knowledge document with provenance."""
    id: str
    source_id: str
    collection_name: str
    title: str
    content_hash: str
    content_type: str
    metadata_json: str
    created_at: str = ''
    updated_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            now = datetime.now(timezone.utc).isoformat()
            self.created_at = now
            self.updated_at = now
        if not isinstance(self.metadata_json, str):
            self.metadata_json = json.dumps(self.metadata_json)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'source_id': self.source_id,
            'collection_name': self.collection_name,
            'title': self.title,
            'content_hash': self.content_hash,
            'content_type': self.content_type,
            'metadata_json': json.loads(self.metadata_json) if isinstance(self.metadata_json, str) else self.metadata_json,
            'created_at': self.created_at,
            'updated_at': self.updated_at
        }
    
    @staticmethod
    def compute_hash(content: str) -> str:
        """Compute content hash for deduplication."""
        return hashlib.sha256(content.encode()).hexdigest()[:16]


@dataclass
class RetrievalRequest:
    """Knowledge retrieval request with provenance."""
    id: str
    entity_type: str  # 'agent', 'mission', 'task'
    entity_id: str
    collection_names: List[str]
    query: str
    top_k: int
    results_json: str  # JSON array of results with scores
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
        if not isinstance(self.collection_names, str):
            self.collection_names = json.dumps(self.collection_names)
        if not isinstance(self.results_json, str):
            self.results_json = json.dumps(self.results_json)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'entity_type': self.entity_type,
            'entity_id': self.entity_id,
            'collection_names': json.loads(self.collection_names) if isinstance(self.collection_names, str) else self.collection_names,
            'query': self.query,
            'top_k': self.top_k,
            'results_json': json.loads(self.results_json) if isinstance(self.results_json, str) else self.results_json,
            'created_at': self.created_at
        }


@dataclass
class EvidenceRecord:
    """Evidence with verification status."""
    id: str
    retrieval_id: str
    document_id: str
    snippet: str
    relevance_score: float
    verification_status: str
    verified_by: Optional[str] = None
    verified_at: Optional[str] = None
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'retrieval_id': self.retrieval_id,
            'document_id': self.document_id,
            'snippet': self.snippet,
            'relevance_score': self.relevance_score,
            'verification_status': self.verification_status,
            'verified_by': self.verified_by,
            'verified_at': self.verified_at,
            'created_at': self.created_at
        }


@dataclass
class KnowledgeContext:
    """Active knowledge context for Agent/Mission."""
    id: str
    entity_type: str  # 'agent', 'mission'
    entity_id: str
    collection_names: List[str]
    active_document_ids: str  # JSON array
    created_at: str = ''
    updated_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            now = datetime.now(timezone.utc).isoformat()
            self.created_at = now
            self.updated_at = now
        if not isinstance(self.collection_names, str):
            self.collection_names = json.dumps(self.collection_names)
        if not isinstance(self.active_document_ids, str):
            self.active_document_ids = json.dumps(self.active_document_ids)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'entity_type': self.entity_type,
            'entity_id': self.entity_id,
            'collection_names': json.loads(self.collection_names) if isinstance(self.collection_names, str) else self.collection_names,
            'active_document_ids': json.loads(self.active_document_ids) if isinstance(self.active_document_ids, str) else self.active_document_ids,
            'created_at': self.created_at,
            'updated_at': self.updated_at
        }


class KnowledgeStore:
    """SQLite-backed knowledge intelligence store."""
    
    def __init__(self, db_path: str = ':memory:'):
        self.db_path = db_path
        self._local = threading.local()
        self._init_db()
    
    def _get_conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, 'conn') or self._local.conn is None:
            self._local.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self._local.conn.row_factory = sqlite3.Row
            self._local.conn.execute('PRAGMA foreign_keys = ON')
        return self._local.conn
    
    def _init_db(self):
        conn = self._get_conn()
        conn.executescript('''
            CREATE TABLE IF NOT EXISTS knowledge_sources (
                id TEXT PRIMARY KEY,
                organization_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                collection_name TEXT NOT NULL,
                source_type TEXT NOT NULL CHECK(source_type IN ('document', 'web', 'database', 'api', 'manual')),
                connection_config TEXT NOT NULL,
                sync_schedule TEXT,
                last_synced_at TEXT,
                status TEXT NOT NULL CHECK(status IN ('active', 'paused', 'error')),
                created_at TEXT NOT NULL,
                UNIQUE(organization_id, workspace_id, collection_name)
            );
            CREATE INDEX IF NOT EXISTS idx_source_org ON knowledge_sources(organization_id);
            CREATE INDEX IF NOT EXISTS idx_source_collection ON knowledge_sources(collection_name);
            
            CREATE TABLE IF NOT EXISTS knowledge_documents (
                id TEXT PRIMARY KEY,
                source_id TEXT NOT NULL,
                collection_name TEXT NOT NULL,
                title TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                content_type TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (source_id) REFERENCES knowledge_sources(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_doc_source ON knowledge_documents(source_id);
            CREATE INDEX IF NOT EXISTS idx_doc_collection ON knowledge_documents(collection_name);
            CREATE INDEX IF NOT EXISTS idx_doc_hash ON knowledge_documents(content_hash);
            
            CREATE TABLE IF NOT EXISTS knowledge_retrieval_requests (
                id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                collection_names TEXT NOT NULL,
                query TEXT NOT NULL,
                top_k INTEGER NOT NULL,
                results_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_retrieval_entity ON knowledge_retrieval_requests(entity_type, entity_id);
            
            CREATE TABLE IF NOT EXISTS knowledge_evidence (
                id TEXT PRIMARY KEY,
                retrieval_id TEXT NOT NULL,
                document_id TEXT NOT NULL,
                snippet TEXT NOT NULL,
                relevance_score REAL NOT NULL,
                verification_status TEXT NOT NULL CHECK(verification_status IN ('pending', 'verified', 'rejected', 'stale')),
                verified_by TEXT,
                verified_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (retrieval_id) REFERENCES knowledge_retrieval_requests(id) ON DELETE CASCADE,
                FOREIGN KEY (document_id) REFERENCES knowledge_documents(id)
            );
            CREATE INDEX IF NOT EXISTS idx_evidence_retrieval ON knowledge_evidence(retrieval_id);
            CREATE INDEX IF NOT EXISTS idx_evidence_status ON knowledge_evidence(verification_status);
            
            CREATE TABLE IF NOT EXISTS knowledge_contexts (
                id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                collection_names TEXT NOT NULL,
                active_document_ids TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(entity_type, entity_id)
            );
            
            CREATE TABLE IF NOT EXISTS knowledge_schema (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                version INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO knowledge_schema (id, version) VALUES (1, ?);
        ''')
        conn.execute('INSERT OR IGNORE INTO knowledge_schema (id, version) VALUES (1, ?)', (SCHEMA_VERSION,))
        conn.commit()
    
    # Source operations
    def create_source(self, source: KnowledgeSource) -> KnowledgeSource:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO knowledge_sources
            (id, organization_id, workspace_id, collection_name, source_type,
             connection_config, sync_schedule, last_synced_at, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            source.id, source.organization_id, source.workspace_id, source.collection_name,
            source.source_type, source.connection_config, source.sync_schedule,
            source.last_synced_at, source.status, source.created_at
        ))
        conn.commit()
        return source
    
    def get_source(self, source_id: str) -> Optional[KnowledgeSource]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM knowledge_sources WHERE id = ?', (source_id,)
        ).fetchone()
        if not row:
            return None
        return self._row_to_source(row)
    
    def list_sources(self, organization_id: str, 
                     workspace_id: Optional[str] = None) -> List[KnowledgeSource]:
        conn = self._get_conn()
        if workspace_id:
            rows = conn.execute(
                'SELECT * FROM knowledge_sources WHERE organization_id = ? AND workspace_id = ?',
                (organization_id, workspace_id)
            ).fetchall()
        else:
            rows = conn.execute(
                'SELECT * FROM knowledge_sources WHERE organization_id = ?',
                (organization_id,)
            ).fetchall()
        return [self._row_to_source(row) for row in rows]
    
    def update_sync_time(self, source_id: str) -> KnowledgeSource:
        conn = self._get_conn()
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            'UPDATE knowledge_sources SET last_synced_at = ? WHERE id = ?',
            (now, source_id)
        )
        conn.commit()
        return self.get_source(source_id)
    
    def _row_to_source(self, row: sqlite3.Row) -> KnowledgeSource:
        return KnowledgeSource(
            id=row['id'],
            organization_id=row['organization_id'],
            workspace_id=row['workspace_id'],
            collection_name=row['collection_name'],
            source_type=row['source_type'],
            connection_config=row['connection_config'],
            sync_schedule=row['sync_schedule'],
            last_synced_at=row['last_synced_at'],
            status=row['status'],
            created_at=row['created_at']
        )
    
    # Document operations
    def create_document(self, doc: KnowledgeDocument) -> KnowledgeDocument:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO knowledge_documents
            (id, source_id, collection_name, title, content_hash, content_type, metadata_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            doc.id, doc.source_id, doc.collection_name, doc.title, doc.content_hash,
            doc.content_type, doc.metadata_json, doc.created_at, doc.updated_at
        ))
        conn.commit()
        return doc
    
    def get_document(self, doc_id: str) -> Optional[KnowledgeDocument]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM knowledge_documents WHERE id = ?', (doc_id,)
        ).fetchone()
        if not row:
            return None
        return self._row_to_document(row)
    
    def find_by_hash(self, content_hash: str) -> Optional[KnowledgeDocument]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM knowledge_documents WHERE content_hash = ?', (content_hash,)
        ).fetchone()
        if not row:
            return None
        return self._row_to_document(row)
    
    def list_documents(self, collection_name: str) -> List[KnowledgeDocument]:
        conn = self._get_conn()
        rows = conn.execute(
            'SELECT * FROM knowledge_documents WHERE collection_name = ?',
            (collection_name,)
        ).fetchall()
        return [self._row_to_document(row) for row in rows]
    
    def _row_to_document(self, row: sqlite3.Row) -> KnowledgeDocument:
        return KnowledgeDocument(
            id=row['id'],
            source_id=row['source_id'],
            collection_name=row['collection_name'],
            title=row['title'],
            content_hash=row['content_hash'],
            content_type=row['content_type'],
            metadata_json=row['metadata_json'],
            created_at=row['created_at'],
            updated_at=row['updated_at']
        )
    
    # Retrieval operations
    def create_retrieval_request(self, request: RetrievalRequest) -> RetrievalRequest:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO knowledge_retrieval_requests
            (id, entity_type, entity_id, collection_names, query, top_k, results_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            request.id, request.entity_type, request.entity_id, request.collection_names,
            request.query, request.top_k, request.results_json, request.created_at
        ))
        conn.commit()
        return request
    
    def get_retrieval_request(self, request_id: str) -> Optional[RetrievalRequest]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM knowledge_retrieval_requests WHERE id = ?', (request_id,)
        ).fetchone()
        if not row:
            return None
        return self._row_to_retrieval_request(row)
    
    def list_retrieval_requests(self, entity_type: str, entity_id: str) -> List[RetrievalRequest]:
        conn = self._get_conn()
        rows = conn.execute(
            'SELECT * FROM knowledge_retrieval_requests WHERE entity_type = ? AND entity_id = ? ORDER BY created_at DESC',
            (entity_type, entity_id)
        ).fetchall()
        return [self._row_to_retrieval_request(row) for row in rows]
    
    def _row_to_retrieval_request(self, row: sqlite3.Row) -> RetrievalRequest:
        return RetrievalRequest(
            id=row['id'],
            entity_type=row['entity_type'],
            entity_id=row['entity_id'],
            collection_names=row['collection_names'],
            query=row['query'],
            top_k=row['top_k'],
            results_json=row['results_json'],
            created_at=row['created_at']
        )
    
    # Evidence operations
    def create_evidence(self, evidence: EvidenceRecord) -> EvidenceRecord:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO knowledge_evidence
            (id, retrieval_id, document_id, snippet, relevance_score, verification_status, verified_by, verified_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            evidence.id, evidence.retrieval_id, evidence.document_id, evidence.snippet,
            evidence.relevance_score, evidence.verification_status, evidence.verified_by,
            evidence.verified_at, evidence.created_at
        ))
        conn.commit()
        return evidence
    
    def get_evidence(self, evidence_id: str) -> Optional[EvidenceRecord]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM knowledge_evidence WHERE id = ?', (evidence_id,)
        ).fetchone()
        if not row:
            return None
        return self._row_to_evidence(row)
    
    def list_evidence(self, retrieval_id: str) -> List[EvidenceRecord]:
        conn = self._get_conn()
        rows = conn.execute(
            'SELECT * FROM knowledge_evidence WHERE retrieval_id = ?',
            (retrieval_id,)
        ).fetchall()
        return [self._row_to_evidence(row) for row in rows]
    
    def verify_evidence(self, evidence_id: str, verified_by: str) -> EvidenceRecord:
        conn = self._get_conn()
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            'UPDATE knowledge_evidence SET verification_status = ?, verified_by = ?, verified_at = ? WHERE id = ?',
            ('verified', verified_by, now, evidence_id)
        )
        conn.commit()
        return self.get_evidence(evidence_id)
    
    def _row_to_evidence(self, row: sqlite3.Row) -> EvidenceRecord:
        return EvidenceRecord(
            id=row['id'],
            retrieval_id=row['retrieval_id'],
            document_id=row['document_id'],
            snippet=row['snippet'],
            relevance_score=row['relevance_score'],
            verification_status=row['verification_status'],
            verified_by=row['verified_by'],
            verified_at=row['verified_at'],
            created_at=row['created_at']
        )
    
    # Context operations
    def create_or_update_context(self, context: KnowledgeContext) -> KnowledgeContext:
        conn = self._get_conn()
        conn.execute('''
            INSERT OR REPLACE INTO knowledge_contexts
            (id, entity_type, entity_id, collection_names, active_document_ids, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            context.id, context.entity_type, context.entity_id, context.collection_names,
            context.active_document_ids, context.created_at, context.updated_at
        ))
        conn.commit()
        return context
    
    def get_context(self, entity_type: str, entity_id: str) -> Optional[KnowledgeContext]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM knowledge_contexts WHERE entity_type = ? AND entity_id = ?',
            (entity_type, entity_id)
        ).fetchone()
        if not row:
            return None
        return self._row_to_context(row)
    
    def _row_to_context(self, row: sqlite3.Row) -> KnowledgeContext:
        return KnowledgeContext(
            id=row['id'],
            entity_type=row['entity_type'],
            entity_id=row['entity_id'],
            collection_names=row['collection_names'],
            active_document_ids=row['active_document_ids'],
            created_at=row['created_at'],
            updated_at=row['updated_at']
        )
