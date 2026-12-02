"""
A09 Delegation Package - Child Missions

Implements:
- Mission delegation to child agents
- Parent-child mission relationships
- Delegation lifecycle management
- Child mission progress tracking
- Delegation results aggregation

Schema version: 1
"""

import sqlite3
import json
import threading
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional, Dict, List, Any

SCHEMA_VERSION = 1

DELEGATION_STATUS = frozenset({'pending', 'active', 'completed', 'failed', 'cancelled'})
CHILD_STATUS = frozenset({'pending', 'running', 'completed', 'failed', 'cancelled'})


@dataclass
class DelegationRequest:
    """Delegation request from parent to child."""
    id: str
    parent_mission_id: str
    child_agent_id: str
    delegation_type: str  # 'subtask', 'expertise', 'parallel', 'sequential'
    task_description: str
    constraints: str  # JSON constraints
    deadline: Optional[str] = None
    priority: str = 'medium'
    status: str = 'pending'
    result: Optional[str] = None
    error_message: Optional[str] = None
    created_at: str = ''
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
        if not isinstance(self.constraints, str):
            self.constraints = json.dumps(self.constraints)
        if self.result and not isinstance(self.result, str):
            self.result = json.dumps(self.result)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'parent_mission_id': self.parent_mission_id,
            'child_agent_id': self.child_agent_id,
            'delegation_type': self.delegation_type,
            'task_description': self.task_description,
            'constraints': json.loads(self.constraints) if isinstance(self.constraints, str) else self.constraints,
            'deadline': self.deadline,
            'priority': self.priority,
            'status': self.status,
            'result': json.loads(self.result) if self.result and isinstance(self.result, str) else self.result,
            'error_message': self.error_message,
            'created_at': self.created_at,
            'started_at': self.started_at,
            'completed_at': self.completed_at
        }


@dataclass
class ChildMission:
    """Child mission tracking record."""
    id: str
    parent_mission_id: str
    delegation_id: str
    child_agent_id: str
    mission_state: str  # current state of child mission
    progress_percentage: float
    completed_tasks: str  # JSON array
    resources_consumed: str  # JSON resource usage
    status: str
    current_task: Optional[str] = None
    error_message: Optional[str] = None
    created_at: str = ''
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
        if not isinstance(self.completed_tasks, str):
            self.completed_tasks = json.dumps(self.completed_tasks)
        if not isinstance(self.resources_consumed, str):
            self.resources_consumed = json.dumps(self.resources_consumed)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'parent_mission_id': self.parent_mission_id,
            'delegation_id': self.delegation_id,
            'child_agent_id': self.child_agent_id,
            'mission_state': self.mission_state,
            'progress_percentage': self.progress_percentage,
            'current_task': self.current_task,
            'completed_tasks': json.loads(self.completed_tasks) if isinstance(self.completed_tasks, str) else self.completed_tasks,
            'resources_consumed': json.loads(self.resources_consumed) if isinstance(self.resources_consumed, str) else self.resources_consumed,
            'status': self.status,
            'error_message': self.error_message,
            'created_at': self.created_at,
            'started_at': self.started_at,
            'completed_at': self.completed_at
        }


@dataclass
class DelegationResult:
    """Aggregated delegation result."""
    id: str
    parent_mission_id: str
    delegation_id: str
    child_agent_id: str
    success: bool
    output: str  # JSON output
    metrics: str  # JSON metrics (tokens, time, cost)
    attribution: str  # JSON attribution chain
    quality_score: Optional[float] = None
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
        if not isinstance(self.output, str):
            self.output = json.dumps(self.output)
        if not isinstance(self.metrics, str):
            self.metrics = json.dumps(self.metrics)
        if not isinstance(self.attribution, str):
            self.attribution = json.dumps(self.attribution)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'parent_mission_id': self.parent_mission_id,
            'delegation_id': self.delegation_id,
            'child_agent_id': self.child_agent_id,
            'success': self.success,
            'output': json.loads(self.output) if isinstance(self.output, str) else self.output,
            'metrics': json.loads(self.metrics) if isinstance(self.metrics, str) else self.metrics,
            'quality_score': self.quality_score,
            'attribution': json.loads(self.attribution) if isinstance(self.attribution, str) else self.attribution,
            'created_at': self.created_at
        }


class DelegationStore:
    """SQLite-backed store for delegation and child missions."""
    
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
            CREATE TABLE IF NOT EXISTS delegation_requests (
                id TEXT PRIMARY KEY,
                parent_mission_id TEXT NOT NULL,
                child_agent_id TEXT NOT NULL,
                delegation_type TEXT NOT NULL CHECK(delegation_type IN ('subtask', 'expertise', 'parallel', 'sequential')),
                task_description TEXT NOT NULL,
                constraints TEXT NOT NULL,
                deadline TEXT,
                priority TEXT NOT NULL CHECK(priority IN ('low', 'medium', 'high', 'critical')),
                status TEXT NOT NULL CHECK(status IN ('pending', 'active', 'completed', 'failed', 'cancelled')),
                result TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_delegation_parent ON delegation_requests(parent_mission_id);
            CREATE INDEX IF NOT EXISTS idx_delegation_agent ON delegation_requests(child_agent_id);
            CREATE INDEX IF NOT EXISTS idx_delegation_status ON delegation_requests(status);
            
            CREATE TABLE IF NOT EXISTS child_missions (
                id TEXT PRIMARY KEY,
                parent_mission_id TEXT NOT NULL,
                delegation_id TEXT NOT NULL,
                child_agent_id TEXT NOT NULL,
                mission_state TEXT NOT NULL,
                progress_percentage REAL NOT NULL,
                completed_tasks TEXT NOT NULL,
                resources_consumed TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending', 'running', 'completed', 'failed', 'cancelled')),
                current_task TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_child_parent ON child_missions(parent_mission_id);
            CREATE INDEX IF NOT EXISTS idx_child_delegation ON child_missions(delegation_id);
            CREATE INDEX IF NOT EXISTS idx_child_status ON child_missions(status);
            
            CREATE TABLE IF NOT EXISTS delegation_results (
                id TEXT PRIMARY KEY,
                parent_mission_id TEXT NOT NULL,
                delegation_id TEXT NOT NULL,
                child_agent_id TEXT NOT NULL,
                success INTEGER NOT NULL,
                output TEXT NOT NULL,
                metrics TEXT NOT NULL,
                quality_score REAL,
                attribution TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_result_parent ON delegation_results(parent_mission_id);
            CREATE INDEX IF NOT EXISTS idx_result_delegation ON delegation_results(delegation_id);
            
            CREATE TABLE IF NOT EXISTS delegation_schema (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                version INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO delegation_schema (id, version) VALUES (1, ?);
        ''')
        conn.execute('INSERT OR IGNORE INTO delegation_schema (id, version) VALUES (1, ?)', (SCHEMA_VERSION,))
        conn.commit()
    
    # Delegation request operations
    def create_delegation_request(self, request: DelegationRequest) -> DelegationRequest:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO delegation_requests
            (id, parent_mission_id, child_agent_id, delegation_type, task_description,
             constraints, deadline, priority, status, result, error_message,
             created_at, started_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            request.id, request.parent_mission_id, request.child_agent_id,
            request.delegation_type, request.task_description, request.constraints,
            request.deadline, request.priority, request.status, request.result,
            request.error_message, request.created_at, request.started_at,
            request.completed_at
        ))
        conn.commit()
        return request
    
    def get_delegation_request(self, delegation_id: str) -> Optional[DelegationRequest]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM delegation_requests WHERE id = ?',
            (delegation_id,)
        ).fetchone()
        if row:
            return self._row_to_delegation(row)
        return None
    
    def list_delegation_requests(self, parent_mission_id: Optional[str] = None,
                                  status: Optional[str] = None) -> List[DelegationRequest]:
        conn = self._get_conn()
        query = 'SELECT * FROM delegation_requests WHERE 1=1'
        params = []
        
        if parent_mission_id:
            query += ' AND parent_mission_id = ?'
            params.append(parent_mission_id)
        if status:
            query += ' AND status = ?'
            params.append(status)
        
        rows = conn.execute(query, params).fetchall()
        return [self._row_to_delegation(row) for row in rows]
    
    def update_delegation_status(self, delegation_id: str, status: str,
                                  result: Optional[str] = None,
                                  error_message: Optional[str] = None) -> bool:
        conn = self._get_conn()
        completed_at = datetime.now(timezone.utc).isoformat() if status in ('completed', 'failed', 'cancelled') else None
        
        # Serialize result if it's a dict/list
        if result and not isinstance(result, str):
            result = json.dumps(result)
        
        cursor = conn.execute('''
            UPDATE delegation_requests
            SET status = ?, result = ?, error_message = ?, completed_at = ?
            WHERE id = ?
        ''', (status, result, error_message, completed_at, delegation_id))
        conn.commit()
        return cursor.rowcount > 0
    
    def start_delegation(self, delegation_id: str) -> bool:
        conn = self._get_conn()
        cursor = conn.execute('''
            UPDATE delegation_requests
            SET status = 'active', started_at = ?
            WHERE id = ? AND status = 'pending'
        ''', (datetime.now(timezone.utc).isoformat(), delegation_id))
        conn.commit()
        return cursor.rowcount > 0
    
    def _row_to_delegation(self, row: sqlite3.Row) -> DelegationRequest:
        return DelegationRequest(
            id=row['id'],
            parent_mission_id=row['parent_mission_id'],
            child_agent_id=row['child_agent_id'],
            delegation_type=row['delegation_type'],
            task_description=row['task_description'],
            constraints=row['constraints'],
            deadline=row['deadline'],
            priority=row['priority'],
            status=row['status'],
            result=row['result'],
            error_message=row['error_message'],
            created_at=row['created_at'],
            started_at=row['started_at'],
            completed_at=row['completed_at']
        )
    
    # Child mission operations
    def create_child_mission(self, mission: ChildMission) -> ChildMission:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO child_missions
            (id, parent_mission_id, delegation_id, child_agent_id, mission_state,
             progress_percentage, completed_tasks, resources_consumed,
             status, current_task, error_message, created_at, started_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            mission.id, mission.parent_mission_id, mission.delegation_id,
            mission.child_agent_id, mission.mission_state, mission.progress_percentage,
            mission.completed_tasks, mission.resources_consumed,
            mission.status, mission.current_task, mission.error_message, mission.created_at,
            mission.started_at, mission.completed_at
        ))
        conn.commit()
        return mission
    
    def get_child_mission(self, child_mission_id: str) -> Optional[ChildMission]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM child_missions WHERE id = ?',
            (child_mission_id,)
        ).fetchone()
        if row:
            return self._row_to_child(row)
        return None
    
    def list_child_missions(self, parent_mission_id: Optional[str] = None,
                            status: Optional[str] = None) -> List[ChildMission]:
        conn = self._get_conn()
        query = 'SELECT * FROM child_missions WHERE 1=1'
        params = []
        
        if parent_mission_id:
            query += ' AND parent_mission_id = ?'
            params.append(parent_mission_id)
        if status:
            query += ' AND status = ?'
            params.append(status)
        
        rows = conn.execute(query, params).fetchall()
        return [self._row_to_child(row) for row in rows]
    
    def update_child_progress(self, child_mission_id: str, progress_percentage: float,
                               current_task: Optional[str] = None,
                               completed_tasks: Optional[List[str]] = None) -> bool:
        conn = self._get_conn()
        
        if completed_tasks is not None:
            completed_tasks_json = json.dumps(completed_tasks)
        else:
            # Get current completed tasks
            current = self.get_child_mission(child_mission_id)
            completed_tasks_json = current.completed_tasks if current else '[]'
        
        cursor = conn.execute('''
            UPDATE child_missions
            SET progress_percentage = ?, current_task = ?, completed_tasks = ?
            WHERE id = ?
        ''', (progress_percentage, current_task, completed_tasks_json, child_mission_id))
        conn.commit()
        return cursor.rowcount > 0
    
    def complete_child_mission(self, child_mission_id: str, status: str,
                                error_message: Optional[str] = None) -> bool:
        conn = self._get_conn()
        cursor = conn.execute('''
            UPDATE child_missions
            SET status = ?, error_message = ?, completed_at = ?
            WHERE id = ?
        ''', (status, error_message, datetime.now(timezone.utc).isoformat(), child_mission_id))
        conn.commit()
        return cursor.rowcount > 0
    
    def _row_to_child(self, row: sqlite3.Row) -> ChildMission:
        return ChildMission(
            id=row['id'],
            parent_mission_id=row['parent_mission_id'],
            delegation_id=row['delegation_id'],
            child_agent_id=row['child_agent_id'],
            mission_state=row['mission_state'],
            progress_percentage=row['progress_percentage'],
            completed_tasks=row['completed_tasks'],
            resources_consumed=row['resources_consumed'],
            status=row['status'],
            current_task=row['current_task'],
            error_message=row['error_message'],
            created_at=row['created_at'],
            started_at=row['started_at'],
            completed_at=row['completed_at']
        )
    
    # Delegation result operations
    def create_delegation_result(self, result: DelegationResult) -> DelegationResult:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO delegation_results
            (id, parent_mission_id, delegation_id, child_agent_id, success,
             output, metrics, quality_score, attribution, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            result.id, result.parent_mission_id, result.delegation_id,
            result.child_agent_id, 1 if result.success else 0,
            result.output, result.metrics, result.quality_score,
            result.attribution, result.created_at
        ))
        conn.commit()
        return result
    
    def get_delegation_result(self, result_id: str) -> Optional[DelegationResult]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM delegation_results WHERE id = ?',
            (result_id,)
        ).fetchone()
        if row:
            return self._row_to_result(row)
        return None
    
    def list_delegation_results(self, parent_mission_id: Optional[str] = None,
                                 delegation_id: Optional[str] = None) -> List[DelegationResult]:
        conn = self._get_conn()
        query = 'SELECT * FROM delegation_results WHERE 1=1'
        params = []
        
        if parent_mission_id:
            query += ' AND parent_mission_id = ?'
            params.append(parent_mission_id)
        if delegation_id:
            query += ' AND delegation_id = ?'
            params.append(delegation_id)
        
        rows = conn.execute(query, params).fetchall()
        return [self._row_to_result(row) for row in rows]
    
    def _row_to_result(self, row: sqlite3.Row) -> DelegationResult:
        return DelegationResult(
            id=row['id'],
            parent_mission_id=row['parent_mission_id'],
            delegation_id=row['delegation_id'],
            child_agent_id=row['child_agent_id'],
            success=bool(row['success']),
            output=row['output'],
            metrics=row['metrics'],
            quality_score=row['quality_score'],
            attribution=row['attribution'],
            created_at=row['created_at']
        )
