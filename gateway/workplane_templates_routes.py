"""
A05 Templates Package - HTTP routes for template and agent management

Routes:
- POST /v1/workplane/templates - Create template
- GET /v1/workplane/templates/{id}/{version} - Get template
- GET /v1/workplane/templates - List templates
- GET /v1/workplane/templates/{id}/latest - Get latest version
- PUT /v1/workplane/templates/{id}/{version}/deprecate - Deprecate template
- POST /v1/workplane/agents - Create agent instance
- GET /v1/workplane/agents/{id} - Get agent instance
- GET /v1/workplane/agents - List agents by org/workspace
- PUT /v1/workplane/agents/{id}/template - Update agent template
- POST /v1/workplane/upgrade-requests - Create upgrade request
- GET /v1/workplane/upgrade-requests/{id} - Get upgrade request
- GET /v1/workplane/upgrade-requests - List upgrade requests by agent
- POST /v1/workplane/upgrade-requests/{id}/approve - Approve upgrade
- POST /v1/workplane/upgrade-requests/{id}/apply - Apply upgrade
- POST /v1/workplane/upgrade-requests/{id}/reject - Reject upgrade
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Optional
from flask import Blueprint, request, jsonify

from workplane_templates import (
    TemplateStore, TemplateDefinition, AgentInstance, UpgradeRequest,
    TEMPLATE_COMPATIBILITY, UPGRADE_STATUS
)

templates_bp = Blueprint('templates', __name__, url_prefix='/v1/workplane')

_store = None


def get_store() -> TemplateStore:
    global _store
    if _store is None:
        _store = TemplateStore()
    return _store


def set_store(store: TemplateStore):
    global _store
    _store = store


# Template routes
@templates_bp.route('/templates', methods=['POST'])
def create_template():
    """Create a new template definition."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    store = get_store()
    
    required = ['id', 'name', 'version', 'role', 'instructions', 'created_by']
    for field in required:
        if field not in data:
            return jsonify({'error': f'missing required field: {field}'}), 400
    
    template = TemplateDefinition(
        id=data['id'],
        name=data['name'],
        description=data.get('description', ''),
        version=data['version'],
        role=data['role'],
        instructions=data['instructions'],
        skills=data.get('skills', []),
        capability_requirements=data.get('capability_requirements', {}),
        runtime_preferences=data.get('runtime_preferences', {}),
        governance_defaults=data.get('governance_defaults', {}),
        mission_presets=data.get('mission_presets', []),
        deliverable_schema=data.get('deliverable_schema', {}),
        status=data.get('status', 'draft'),
        created_by=data['created_by'],
        deprecated_at=data.get('deprecated_at')
    )
    
    try:
        store.create_template(template)
        return jsonify(template.to_dict()), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@templates_bp.route('/templates/<template_id>/<version>', methods=['GET'])
def get_template(template_id: str, version: str):
    """Get a template by ID and version."""
    store = get_store()
    template = store.get_template(template_id, version)
    if not template:
        return jsonify({'error': 'template not found'}), 404
    return jsonify(template.to_dict())


@templates_bp.route('/templates', methods=['GET'])
def list_templates():
    """List templates with optional filtering."""
    name = request.args.get('name')
    status = request.args.get('status')
    
    store = get_store()
    templates = store.list_templates(name, status)
    return jsonify([t.to_dict() for t in templates])


@templates_bp.route('/templates/<template_id>/latest', methods=['GET'])
def get_latest_version(template_id: str):
    """Get the latest version of a template."""
    store = get_store()
    template = store.get_latest_version(template_id)
    if not template:
        return jsonify({'error': 'template not found'}), 404
    return jsonify(template.to_dict())


@templates_bp.route('/templates/<template_id>/<version>/deprecate', methods=['PUT'])
def deprecate_template(template_id: str, version: str):
    """Deprecate a template version."""
    store = get_store()
    template = store.deprecate_template(template_id, version)
    if not template:
        return jsonify({'error': 'template not found'}), 404
    return jsonify(template.to_dict())


# Agent instance routes
@templates_bp.route('/agents', methods=['POST'])
def create_agent():
    """Create an agent instance."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    store = get_store()
    
    required = ['id', 'name', 'template_id', 'template_version', 
                'organization_id', 'workspace_id', 'policy_version']
    for field in required:
        if field not in data:
            return jsonify({'error': f'missing required field: {field}'}), 400
    
    agent = AgentInstance(
        id=data['id'],
        name=data['name'],
        template_id=data['template_id'],
        template_version=data['template_version'],
        organization_id=data['organization_id'],
        workspace_id=data['workspace_id'],
        authorized_overrides=data.get('authorized_overrides', {}),
        effective_config=data.get('effective_config', {}),
        policy_version=data['policy_version'],
        status=data.get('status', 'active')
    )
    
    try:
        store.create_agent_instance(agent)
        return jsonify(agent.to_dict()), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@templates_bp.route('/agents/<agent_id>', methods=['GET'])
def get_agent(agent_id: str):
    """Get an agent instance by ID."""
    store = get_store()
    agent = store.get_agent_instance(agent_id)
    if not agent:
        return jsonify({'error': 'agent not found'}), 404
    return jsonify(agent.to_dict())


@templates_bp.route('/agents', methods=['GET'])
def list_agents():
    """List agent instances by organization and optionally workspace."""
    organization_id = request.args.get('organization_id')
    workspace_id = request.args.get('workspace_id')
    
    if not organization_id:
        return jsonify({'error': 'organization_id required'}), 400
    
    store = get_store()
    agents = store.list_agent_instances(organization_id, workspace_id)
    return jsonify([a.to_dict() for a in agents])


@templates_bp.route('/agents/<agent_id>/template', methods=['PUT'])
def update_agent_template(agent_id: str):
    """Update an agent's template version."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    template_id = data.get('template_id')
    template_version = data.get('template_version')
    
    if not template_id or not template_version:
        return jsonify({'error': 'template_id and template_version required'}), 400
    
    store = get_store()
    agent = store.update_agent_template(agent_id, template_id, template_version)
    if not agent:
        return jsonify({'error': 'agent not found'}), 404
    return jsonify(agent.to_dict())


# Upgrade request routes
@templates_bp.route('/upgrade-requests', methods=['POST'])
def create_upgrade_request():
    """Create a template upgrade request."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    store = get_store()
    
    required = ['agent_id', 'current_template_id', 'current_version',
                'target_template_id', 'target_version', 'compatibility', 'diff_json', 'requested_by']
    for field in required:
        if field not in data:
            return jsonify({'error': f'missing required field: {field}'}), 400
    
    if data['compatibility'] not in TEMPLATE_COMPATIBILITY:
        return jsonify({'error': f'invalid compatibility: {data["compatibility"]}'}), 400
    
    request_obj = UpgradeRequest(
        id=data.get('id', str(uuid.uuid4())),
        agent_id=data['agent_id'],
        current_template_id=data['current_template_id'],
        current_version=data['current_version'],
        target_template_id=data['target_template_id'],
        target_version=data['target_version'],
        compatibility=data['compatibility'],
        diff_json=data['diff_json'],
        status=data.get('status', 'pending'),
        requested_by=data['requested_by'],
        approved_by=data.get('approved_by'),
        approved_at=data.get('approved_at'),
        applied_at=data.get('applied_at'),
        rollback_available=data.get('rollback_available', False)
    )
    
    try:
        store.create_upgrade_request(request_obj)
        return jsonify(request_obj.to_dict()), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@templates_bp.route('/upgrade-requests/<request_id>', methods=['GET'])
def get_upgrade_request(request_id: str):
    """Get an upgrade request by ID."""
    store = get_store()
    request_obj = store.get_upgrade_request(request_id)
    if not request_obj:
        return jsonify({'error': 'upgrade request not found'}), 404
    return jsonify(request_obj.to_dict())


@templates_bp.route('/upgrade-requests', methods=['GET'])
def list_upgrade_requests():
    """List upgrade requests for an agent."""
    agent_id = request.args.get('agent_id')
    status = request.args.get('status')
    
    if not agent_id:
        return jsonify({'error': 'agent_id required'}), 400
    
    store = get_store()
    requests = store.list_upgrade_requests(agent_id, status)
    return jsonify([r.to_dict() for r in requests])


@templates_bp.route('/upgrade-requests/<request_id>/approve', methods=['POST'])
def approve_upgrade(request_id: str):
    """Approve an upgrade request."""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'request body required'}), 400
    
    approved_by = data.get('approved_by')
    if not approved_by:
        return jsonify({'error': 'approved_by required'}), 400
    
    store = get_store()
    request_obj = store.approve_upgrade(request_id, approved_by)
    return jsonify(request_obj.to_dict())


@templates_bp.route('/upgrade-requests/<request_id>/apply', methods=['POST'])
def apply_upgrade(request_id: str):
    """Apply an approved upgrade request."""
    store = get_store()
    request_obj = store.apply_upgrade(request_id)
    return jsonify(request_obj.to_dict())


@templates_bp.route('/upgrade-requests/<request_id>/reject', methods=['POST'])
def reject_upgrade(request_id: str):
    """Reject an upgrade request."""
    store = get_store()
    request_obj = store.reject_upgrade(request_id)
    return jsonify(request_obj.to_dict())
