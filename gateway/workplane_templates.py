"""
A05 Templates Package - Versioned Agent Templates and Catalog

Implements:
- Template definitions: immutable versioned role/instructions/capability templates
- Template versions: pinning, compatibility checking, upgrade approval
- Agent instances: template references with authorized overrides
- Upgrade workflow: diff, compatibility check, approval, rollback

Schema version: 1
"""

import sqlite3
import json
import threading
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional, Dict, List, Any
from enum import Enum

SCHEMA_VERSION = 1

TEMPLATE_COMPATIBILITY = frozenset({'compatible', 'breaking', 'minor', 'patch'})
UPGRADE_STATUS = frozenset({'pending', 'approved', 'rejected', 'applied', 'rolled_back'})


@dataclass
class TemplateDefinition:
    """Immutable versioned template definition."""
    id: str
    name: str
    description: str
    version: str  # Semantic version (e.g., '1.2.3')
    role: str
    instructions: str
    skills: List[str]
    capability_requirements: Dict[str, Any]
    runtime_preferences: Dict[str, Any]
    governance_defaults: Dict[str, Any]
    mission_presets: List[Dict[str, Any]]
    deliverable_schema: Dict[str, Any]
    status: str  # 'draft', 'active', 'deprecated'
    created_by: str
    created_at: str = ''
    deprecated_at: Optional[str] = None
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
        if not isinstance(self.skills, str):
            self.skills = json.dumps(self.skills)
        if not isinstance(self.capability_requirements, str):
            self.capability_requirements = json.dumps(self.capability_requirements)
        if not isinstance(self.runtime_preferences, str):
            self.runtime_preferences = json.dumps(self.runtime_preferences)
        if not isinstance(self.governance_defaults, str):
            self.governance_defaults = json.dumps(self.governance_defaults)
        if not isinstance(self.mission_presets, str):
            self.mission_presets = json.dumps(self.mission_presets)
        if not isinstance(self.deliverable_schema, str):
            self.deliverable_schema = json.dumps(self.deliverable_schema)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'name': self.name,
            'description': self.description,
            'version': self.version,
            'role': self.role,
            'instructions': self.instructions,
            'skills': json.loads(self.skills) if isinstance(self.skills, str) else self.skills,
            'capability_requirements': json.loads(self.capability_requirements) if isinstance(self.capability_requirements, str) else self.capability_requirements,
            'runtime_preferences': json.loads(self.runtime_preferences) if isinstance(self.runtime_preferences, str) else self.runtime_preferences,
            'governance_defaults': json.loads(self.governance_defaults) if isinstance(self.governance_defaults, str) else self.governance_defaults,
            'mission_presets': json.loads(self.mission_presets) if isinstance(self.mission_presets, str) else self.mission_presets,
            'deliverable_schema': json.loads(self.deliverable_schema) if isinstance(self.deliverable_schema, str) else self.deliverable_schema,
            'status': self.status,
            'created_by': self.created_by,
            'created_at': self.created_at,
            'deprecated_at': self.deprecated_at
        }


@dataclass
class AgentInstance:
    """Agent instance pinned to a template version."""
    id: str
    name: str
    template_id: str
    template_version: str
    organization_id: str
    workspace_id: str
    authorized_overrides: Dict[str, Any]
    effective_config: Dict[str, Any]
    policy_version: str
    status: str  # 'active', 'paused', 'terminated'
    created_at: str = ''
    updated_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            now = datetime.now(timezone.utc).isoformat()
            self.created_at = now
            self.updated_at = now
        if not isinstance(self.authorized_overrides, str):
            self.authorized_overrides = json.dumps(self.authorized_overrides)
        if not isinstance(self.effective_config, str):
            self.effective_config = json.dumps(self.effective_config)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'name': self.name,
            'template_id': self.template_id,
            'template_version': self.template_version,
            'organization_id': self.organization_id,
            'workspace_id': self.workspace_id,
            'authorized_overrides': json.loads(self.authorized_overrides) if isinstance(self.authorized_overrides, str) else self.authorized_overrides,
            'effective_config': json.loads(self.effective_config) if isinstance(self.effective_config, str) else self.effective_config,
            'policy_version': self.policy_version,
            'status': self.status,
            'created_at': self.created_at,
            'updated_at': self.updated_at
        }


@dataclass
class UpgradeRequest:
    """Template upgrade request with approval workflow."""
    id: str
    agent_id: str
    current_template_id: str
    current_version: str
    target_template_id: str
    target_version: str
    compatibility: str  # compatible, breaking, minor, patch
    diff_json: str
    status: str
    requested_by: str
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    applied_at: Optional[str] = None
    rollback_available: bool = False
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'agent_id': self.agent_id,
            'current_template_id': self.current_template_id,
            'current_version': self.current_version,
            'target_template_id': self.target_template_id,
            'target_version': self.target_version,
            'compatibility': self.compatibility,
            'diff_json': self.diff_json,
            'status': self.status,
            'requested_by': self.requested_by,
            'approved_by': self.approved_by,
            'approved_at': self.approved_at,
            'applied_at': self.applied_at,
            'rollback_available': self.rollback_available,
            'created_at': self.created_at
        }


class TemplateStore:
    """SQLite-backed template and agent instance store."""
    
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
            CREATE TABLE IF NOT EXISTS templates (
                id TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                version TEXT NOT NULL,
                role TEXT NOT NULL,
                instructions TEXT NOT NULL,
                skills TEXT NOT NULL,
                capability_requirements TEXT NOT NULL,
                runtime_preferences TEXT NOT NULL,
                governance_defaults TEXT NOT NULL,
                mission_presets TEXT NOT NULL,
                deliverable_schema TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('draft', 'active', 'deprecated')),
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                deprecated_at TEXT,
                PRIMARY KEY (id, version)
            );
            CREATE INDEX IF NOT EXISTS idx_template_name ON templates(name);
            CREATE INDEX IF NOT EXISTS idx_template_status ON templates(status);
            
            CREATE TABLE IF NOT EXISTS agent_instances (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                template_id TEXT NOT NULL,
                template_version TEXT NOT NULL,
                organization_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                authorized_overrides TEXT NOT NULL,
                effective_config TEXT NOT NULL,
                policy_version TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('active', 'paused', 'terminated')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (template_id, template_version) REFERENCES templates(id, version)
            );
            CREATE INDEX IF NOT EXISTS idx_agent_template ON agent_instances(template_id, template_version);
            CREATE INDEX IF NOT EXISTS idx_agent_org_workspace ON agent_instances(organization_id, workspace_id);
            
            CREATE TABLE IF NOT EXISTS upgrade_requests (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                current_template_id TEXT NOT NULL,
                current_version TEXT NOT NULL,
                target_template_id TEXT NOT NULL,
                target_version TEXT NOT NULL,
                compatibility TEXT NOT NULL CHECK(compatibility IN ('compatible', 'breaking', 'minor', 'patch')),
                diff_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending', 'approved', 'rejected', 'applied', 'rolled_back')),
                requested_by TEXT NOT NULL,
                approved_by TEXT,
                approved_at TEXT,
                applied_at TEXT,
                rollback_available INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (agent_id) REFERENCES agent_instances(id)
            );
            CREATE INDEX IF NOT EXISTS idx_upgrade_agent ON upgrade_requests(agent_id, status);
            
            CREATE TABLE IF NOT EXISTS template_schema (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                version INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO template_schema (id, version) VALUES (1, ?);
        ''')
        conn.execute('INSERT OR IGNORE INTO template_schema (id, version) VALUES (1, ?)', (SCHEMA_VERSION,))
        conn.commit()
    
    # Template operations
    def create_template(self, template: TemplateDefinition) -> TemplateDefinition:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO templates
            (id, name, description, version, role, instructions, skills, capability_requirements,
             runtime_preferences, governance_defaults, mission_presets, deliverable_schema,
             status, created_by, created_at, deprecated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            template.id, template.name, template.description, template.version, template.role,
            template.instructions, template.skills, template.capability_requirements,
            template.runtime_preferences, template.governance_defaults, template.mission_presets,
            template.deliverable_schema, template.status, template.created_by,
            template.created_at, template.deprecated_at
        ))
        conn.commit()
        return template
    
    def get_template(self, template_id: str, version: str) -> Optional[TemplateDefinition]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM templates WHERE id = ? AND version = ?', (template_id, version)
        ).fetchone()
        if not row:
            return None
        return self._row_to_template(row)
    
    def list_templates(self, name: Optional[str] = None, 
                       status: Optional[str] = None) -> List[TemplateDefinition]:
        conn = self._get_conn()
        query = 'SELECT * FROM templates'
        conditions = []
        params = []
        if name:
            conditions.append('name = ?')
            params.append(name)
        if status:
            conditions.append('status = ?')
            params.append(status)
        if conditions:
            query += ' WHERE ' + ' AND '.join(conditions)
        query += ' ORDER BY created_at DESC'
        rows = conn.execute(query, params).fetchall()
        return [self._row_to_template(row) for row in rows]
    
    def get_latest_version(self, template_id: str) -> Optional[TemplateDefinition]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM templates WHERE id = ? ORDER BY version DESC LIMIT 1',
            (template_id,)
        ).fetchone()
        if not row:
            return None
        return self._row_to_template(row)
    
    def deprecate_template(self, template_id: str, version: str) -> TemplateDefinition:
        conn = self._get_conn()
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            'UPDATE templates SET status = ?, deprecated_at = ? WHERE id = ? AND version = ?',
            ('deprecated', now, template_id, version)
        )
        conn.commit()
        return self.get_template(template_id, version)
    
    def _row_to_template(self, row: sqlite3.Row) -> TemplateDefinition:
        return TemplateDefinition(
            id=row['id'],
            name=row['name'],
            description=row['description'],
            version=row['version'],
            role=row['role'],
            instructions=row['instructions'],
            skills=row['skills'],
            capability_requirements=row['capability_requirements'],
            runtime_preferences=row['runtime_preferences'],
            governance_defaults=row['governance_defaults'],
            mission_presets=row['mission_presets'],
            deliverable_schema=row['deliverable_schema'],
            status=row['status'],
            created_by=row['created_by'],
            created_at=row['created_at'],
            deprecated_at=row['deprecated_at']
        )
    
    # Agent instance operations
    def create_agent_instance(self, agent: AgentInstance) -> AgentInstance:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO agent_instances
            (id, name, template_id, template_version, organization_id, workspace_id,
             authorized_overrides, effective_config, policy_version, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            agent.id, agent.name, agent.template_id, agent.template_version,
            agent.organization_id, agent.workspace_id, agent.authorized_overrides,
            agent.effective_config, agent.policy_version, agent.status,
            agent.created_at, agent.updated_at
        ))
        conn.commit()
        return agent
    
    def get_agent_instance(self, agent_id: str) -> Optional[AgentInstance]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM agent_instances WHERE id = ?', (agent_id,)
        ).fetchone()
        if not row:
            return None
        return self._row_to_agent(row)
    
    def list_agent_instances(self, organization_id: str, 
                             workspace_id: Optional[str] = None) -> List[AgentInstance]:
        conn = self._get_conn()
        if workspace_id:
            rows = conn.execute(
                'SELECT * FROM agent_instances WHERE organization_id = ? AND workspace_id = ?',
                (organization_id, workspace_id)
            ).fetchall()
        else:
            rows = conn.execute(
                'SELECT * FROM agent_instances WHERE organization_id = ?',
                (organization_id,)
            ).fetchall()
        return [self._row_to_agent(row) for row in rows]
    
    def update_agent_template(self, agent_id: str, template_id: str, 
                              template_version: str) -> AgentInstance:
        conn = self._get_conn()
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            'UPDATE agent_instances SET template_id = ?, template_version = ?, updated_at = ? WHERE id = ?',
            (template_id, template_version, now, agent_id)
        )
        conn.commit()
        return self.get_agent_instance(agent_id)
    
    def _row_to_agent(self, row: sqlite3.Row) -> AgentInstance:
        return AgentInstance(
            id=row['id'],
            name=row['name'],
            template_id=row['template_id'],
            template_version=row['template_version'],
            organization_id=row['organization_id'],
            workspace_id=row['workspace_id'],
            authorized_overrides=row['authorized_overrides'],
            effective_config=row['effective_config'],
            policy_version=row['policy_version'],
            status=row['status'],
            created_at=row['created_at'],
            updated_at=row['updated_at']
        )
    
    # Upgrade request operations
    def create_upgrade_request(self, request: UpgradeRequest) -> UpgradeRequest:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO upgrade_requests
            (id, agent_id, current_template_id, current_version, target_template_id, target_version,
             compatibility, diff_json, status, requested_by, approved_by, approved_at,
             applied_at, rollback_available, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            request.id, request.agent_id, request.current_template_id, request.current_version,
            request.target_template_id, request.target_version, request.compatibility,
            request.diff_json, request.status, request.requested_by, request.approved_by,
            request.approved_at, request.applied_at, 1 if request.rollback_available else 0,
            request.created_at
        ))
        conn.commit()
        return request
    
    def get_upgrade_request(self, request_id: str) -> Optional[UpgradeRequest]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM upgrade_requests WHERE id = ?', (request_id,)
        ).fetchone()
        if not row:
            return None
        return self._row_to_upgrade_request(row)
    
    def list_upgrade_requests(self, agent_id: str, 
                              status: Optional[str] = None) -> List[UpgradeRequest]:
        conn = self._get_conn()
        query = 'SELECT * FROM upgrade_requests WHERE agent_id = ?'
        params = [agent_id]
        if status:
            query += ' AND status = ?'
            params.append(status)
        rows = conn.execute(query, params).fetchall()
        return [self._row_to_upgrade_request(row) for row in rows]
    
    def approve_upgrade(self, request_id: str, approved_by: str) -> UpgradeRequest:
        conn = self._get_conn()
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            'UPDATE upgrade_requests SET status = ?, approved_by = ?, approved_at = ? WHERE id = ?',
            ('approved', approved_by, now, request_id)
        )
        conn.commit()
        return self.get_upgrade_request(request_id)
    
    def apply_upgrade(self, request_id: str) -> UpgradeRequest:
        conn = self._get_conn()
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            'UPDATE upgrade_requests SET status = ?, applied_at = ? WHERE id = ?',
            ('applied', now, request_id)
        )
        conn.commit()
        return self.get_upgrade_request(request_id)
    
    def reject_upgrade(self, request_id: str) -> UpgradeRequest:
        conn = self._get_conn()
        conn.execute(
            'UPDATE upgrade_requests SET status = ? WHERE id = ?',
            ('rejected', request_id)
        )
        conn.commit()
        return self.get_upgrade_request(request_id)
    
    def _row_to_upgrade_request(self, row: sqlite3.Row) -> UpgradeRequest:
        return UpgradeRequest(
            id=row['id'],
            agent_id=row['agent_id'],
            current_template_id=row['current_template_id'],
            current_version=row['current_version'],
            target_template_id=row['target_template_id'],
            target_version=row['target_version'],
            compatibility=row['compatibility'],
            diff_json=row['diff_json'],
            status=row['status'],
            requested_by=row['requested_by'],
            approved_by=row['approved_by'],
            approved_at=row['approved_at'],
            applied_at=row['applied_at'],
            rollback_available=bool(row['rollback_available']),
            created_at=row['created_at']
        )
