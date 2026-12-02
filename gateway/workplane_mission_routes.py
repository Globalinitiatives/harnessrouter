"""
A01 Mission Package HTTP Routes

Exposes mission, task, MSC, commitment, and acceptance criteria APIs.
"""

from flask import Blueprint, request, jsonify
from workplane_mission import (
    MissionStore, Mission, Task, MissionStateContract,
    Commitment, AcceptanceCriteria, MISSION_STATUS, TASK_STATUS
)
from datetime import datetime, timezone

mission_bp = Blueprint('mission', __name__, url_prefix='/api/mission')

# Initialize store (in production, use dependency injection)
store = MissionStore()


# Mission endpoints
@mission_bp.route('/missions', methods=['POST'])
def create_mission():
    """Create a new mission."""
    data = request.get_json()
    
    mission = Mission(
        id=data['id'],
        name=data['name'],
        description=data['description'],
        mission_type=data.get('mission_type', 'execution'),
        status=data.get('status', 'draft'),
        priority=data.get('priority', 5),
        owner_id=data['owner_id'],
        parent_mission_id=data.get('parent_mission_id'),
        context=data.get('context', {})
    )
    
    store.create_mission(mission)
    return jsonify(mission.to_dict()), 201


@mission_bp.route('/missions/<mission_id>', methods=['GET'])
def get_mission(mission_id):
    """Get a mission by ID."""
    mission = store.get_mission(mission_id)
    if mission:
        return jsonify(mission.to_dict())
    return jsonify({'error': 'Mission not found'}), 404


@mission_bp.route('/missions', methods=['GET'])
def list_missions():
    """List missions with optional filters."""
    status = request.args.get('status')
    owner_id = request.args.get('owner_id')
    
    missions = store.list_missions(status=status, owner_id=owner_id)
    return jsonify([m.to_dict() for m in missions])


@mission_bp.route('/missions/<mission_id>/start', methods=['POST'])
def start_mission(mission_id):
    """Start a mission."""
    result = store.start_mission(mission_id)
    if result:
        return jsonify({'status': 'started'})
    return jsonify({'error': 'Mission not found or already started'}), 404


@mission_bp.route('/missions/<mission_id>/status', methods=['PUT'])
def update_mission_status(mission_id):
    """Update mission status."""
    data = request.get_json()
    status = data.get('status')
    error_message = data.get('error_message')
    
    result = store.update_mission_status(mission_id, status, error_message)
    if result:
        return jsonify({'status': 'updated'})
    return jsonify({'error': 'Mission not found'}), 404


# Task endpoints
@mission_bp.route('/tasks', methods=['POST'])
def create_task():
    """Create a new task."""
    data = request.get_json()
    
    task = Task(
        id=data['id'],
        mission_id=data['mission_id'],
        task_type=data.get('task_type', 'compute'),
        name=data['name'],
        description=data.get('description', ''),
        status=data.get('status', 'pending'),
        priority=data.get('priority', 5),
        dependencies=data.get('dependencies', []),
        input_schema=data.get('input_schema', {}),
        output_schema=data.get('output_schema', {}),
        config=data.get('config', {})
    )
    
    store.create_task(task)
    return jsonify(task.to_dict()), 201


@mission_bp.route('/tasks/<task_id>', methods=['GET'])
def get_task(task_id):
    """Get a task by ID."""
    task = store.get_task(task_id)
    if task:
        return jsonify(task.to_dict())
    return jsonify({'error': 'Task not found'}), 404


@mission_bp.route('/missions/<mission_id>/tasks', methods=['GET'])
def list_tasks(mission_id):
    """List tasks for a mission."""
    status = request.args.get('status')
    
    tasks = store.list_tasks(mission_id=mission_id, status=status)
    return jsonify([t.to_dict() for t in tasks])


@mission_bp.route('/tasks/<task_id>/status', methods=['PUT'])
def update_task_status(task_id):
    """Update task status."""
    data = request.get_json()
    status = data.get('status')
    result = data.get('result')
    error_message = data.get('error_message')
    
    result_obj = store.update_task_status(task_id, status, result, error_message)
    if result_obj:
        return jsonify({'status': 'updated'})
    return jsonify({'error': 'Task not found'}), 404


# Mission State Contract endpoints
@mission_bp.route('/missions/<mission_id>/msc', methods=['POST'])
def create_msc(mission_id):
    """Create a Mission State Contract."""
    data = request.get_json()
    
    msc = MissionStateContract(
        id=data.get('id', f'msc-{mission_id}'),
        mission_id=mission_id,
        version=data.get('version', '1.0.0'),
        initial_state=data['initial_state'],
        allowed_states=data.get('allowed_states', []),
        transitions=data.get('transitions', []),
        invariants=data.get('invariants', []),
        current_state=data['initial_state'],
        state_history=[]
    )
    
    store.create_msc(msc)
    return jsonify(msc.to_dict()), 201


@mission_bp.route('/missions/<mission_id>/msc', methods=['GET'])
def get_msc(mission_id):
    """Get the Mission State Contract for a mission."""
    msc = store.get_msc(mission_id)
    if msc:
        return jsonify(msc.to_dict())
    return jsonify({'error': 'MSC not found'}), 404


@mission_bp.route('/missions/<mission_id>/msc/state', methods=['PUT'])
def update_msc_state(mission_id):
    """Update the current state in the MSC."""
    data = request.get_json()
    new_state = data.get('new_state')
    state_entry = data.get('state_entry', {})
    
    result = store.update_msc_state(mission_id, new_state, state_entry)
    if result:
        return jsonify({'status': 'updated'})
    return jsonify({'error': 'MSC not found'}), 404


# Commitment endpoints
@mission_bp.route('/commitments', methods=['POST'])
def create_commitment():
    """Create a new commitment."""
    data = request.get_json()
    
    commitment = Commitment(
        id=data['id'],
        mission_id=data['mission_id'],
        task_id=data.get('task_id'),
        commitment_type=data['commitment_type'],
        description=data['description'],
        status=data.get('status', 'pending'),
        condition=data.get('condition', {}),
        target_value=data.get('target_value'),
        deadline=data.get('deadline')
    )
    
    store.create_commitment(commitment)
    return jsonify(commitment.to_dict()), 201


@mission_bp.route('/commitments/<commitment_id>', methods=['GET'])
def get_commitment(commitment_id):
    """Get a commitment by ID."""
    commitment = store.get_commitment(commitment_id)
    if commitment:
        return jsonify(commitment.to_dict())
    return jsonify({'error': 'Commitment not found'}), 404


@mission_bp.route('/missions/<mission_id>/commitments', methods=['GET'])
def list_commitments(mission_id):
    """List commitments for a mission."""
    status = request.args.get('status')
    
    commitments = store.list_commitments(mission_id=mission_id, status=status)
    return jsonify([c.to_dict() for c in commitments])


@mission_bp.route('/commitments/<commitment_id>/fulfill', methods=['POST'])
def fulfill_commitment(commitment_id):
    """Mark a commitment as fulfilled."""
    data = request.get_json()
    actual_value = data.get('actual_value', {})
    
    result = store.fulfill_commitment(commitment_id, actual_value)
    if result:
        return jsonify({'status': 'fulfilled'})
    return jsonify({'error': 'Commitment not found'}), 404


@mission_bp.route('/commitments/<commitment_id>/breach', methods=['POST'])
def breach_commitment(commitment_id):
    """Mark a commitment as breached."""
    data = request.get_json()
    actual_value = data.get('actual_value', {})
    
    result = store.breach_commitment(commitment_id, actual_value)
    if result:
        return jsonify({'status': 'breached'})
    return jsonify({'error': 'Commitment not found'}), 404


# Acceptance Criteria endpoints
@mission_bp.route('/acceptance-criteria', methods=['POST'])
def create_acceptance_criteria():
    """Create new acceptance criteria."""
    data = request.get_json()
    
    criteria = AcceptanceCriteria(
        id=data['id'],
        mission_id=data['mission_id'],
        task_id=data.get('task_id'),
        criteria_type=data['criteria_type'],
        description=data['description'],
        status=data.get('status', 'pending'),
        condition=data.get('condition', {})
    )
    
    store.create_acceptance_criteria(criteria)
    return jsonify(criteria.to_dict()), 201


@mission_bp.route('/acceptance-criteria/<criteria_id>', methods=['GET'])
def get_acceptance_criteria(criteria_id):
    """Get acceptance criteria by ID."""
    criteria = store.get_acceptance_criteria(criteria_id)
    if criteria:
        return jsonify(criteria.to_dict())
    return jsonify({'error': 'Criteria not found'}), 404


@mission_bp.route('/missions/<mission_id>/acceptance-criteria', methods=['GET'])
def list_acceptance_criteria(mission_id):
    """List acceptance criteria for a mission."""
    task_id = request.args.get('task_id')
    
    criteria_list = store.list_acceptance_criteria(mission_id=mission_id, task_id=task_id)
    return jsonify([c.to_dict() for c in criteria_list])


@mission_bp.route('/acceptance-criteria/<criteria_id>/verify', methods=['POST'])
def verify_acceptance_criteria(criteria_id):
    """Verify acceptance criteria."""
    data = request.get_json()
    verified_by = data.get('verified_by')
    evidence = data.get('evidence', {})
    
    result = store.verify_acceptance_criteria(criteria_id, verified_by, evidence)
    if result:
        return jsonify({'status': 'verified'})
    return jsonify({'error': 'Criteria not found'}), 404


@mission_bp.route('/acceptance-criteria/<criteria_id>/reject', methods=['POST'])
def reject_acceptance_criteria(criteria_id):
    """Reject acceptance criteria."""
    result = store.reject_acceptance_criteria(criteria_id)
    if result:
        return jsonify({'status': 'rejected'})
    return jsonify({'error': 'Criteria not found'}), 404
