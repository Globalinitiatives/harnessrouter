"""
A07 QoS Package - Q0/Q1 Operational Monitoring

Implements:
- Q0: Health checks, heartbeat monitoring, component status
- Q1: Basic SLA tracking, uptime metrics, response time monitoring
- Operational dashboards data
- Alert thresholds and notifications

Schema version: 1
"""

import sqlite3
import threading
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional, Dict, List, Any
import json

SCHEMA_VERSION = 1

COMPONENT_STATUS = frozenset({'healthy', 'degraded', 'unhealthy', 'unknown'})
ALERT_SEVERITY = frozenset({'info', 'warning', 'critical'})


@dataclass
class ComponentHealth:
    """Component health status."""
    id: str
    component_name: str
    status: str  # healthy, degraded, unhealthy, unknown
    last_heartbeat: str
    response_time_ms: float
    error_rate: float
    details: str  # JSON details
    checked_at: str = ''
    
    def __post_init__(self):
        if not self.checked_at:
            self.checked_at = datetime.now(timezone.utc).isoformat()
        if not isinstance(self.details, str):
            self.details = json.dumps(self.details)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'component_name': self.component_name,
            'status': self.status,
            'last_heartbeat': self.last_heartbeat,
            'response_time_ms': self.response_time_ms,
            'error_rate': self.error_rate,
            'details': json.loads(self.details) if isinstance(self.details, str) else self.details,
            'checked_at': self.checked_at
        }


@dataclass
class SLAMetric:
    """SLA tracking metric."""
    id: str
    metric_name: str
    target_value: float
    current_value: float
    unit: str
    measurement_period_start: str
    measurement_period_end: str
    is_met: bool
    breach_reason: Optional[str]
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'metric_name': self.metric_name,
            'target_value': self.target_value,
            'current_value': self.current_value,
            'unit': self.unit,
            'measurement_period_start': self.measurement_period_start,
            'measurement_period_end': self.measurement_period_end,
            'is_met': self.is_met,
            'breach_reason': self.breach_reason,
            'created_at': self.created_at
        }


@dataclass
class UptimeRecord:
    """Uptime tracking record."""
    id: str
    component_name: str
    period_start: str
    period_end: str
    uptime_seconds: float
    downtime_seconds: float
    uptime_percentage: float
    downtime_events: int
    notes: str
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'component_name': self.component_name,
            'period_start': self.period_start,
            'period_end': self.period_end,
            'uptime_seconds': self.uptime_seconds,
            'downtime_seconds': self.downtime_seconds,
            'uptime_percentage': self.uptime_percentage,
            'downtime_events': self.downtime_events,
            'notes': self.notes,
            'created_at': self.created_at
        }


@dataclass
class ResponseTimeMetric:
    """Response time monitoring."""
    id: str
    endpoint_or_operation: str
    avg_response_time_ms: float
    p50_response_time_ms: float
    p95_response_time_ms: float
    p99_response_time_ms: float
    max_response_time_ms: float
    request_count: int
    measurement_period_start: str
    measurement_period_end: str
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'endpoint_or_operation': self.endpoint_or_operation,
            'avg_response_time_ms': self.avg_response_time_ms,
            'p50_response_time_ms': self.p50_response_time_ms,
            'p95_response_time_ms': self.p95_response_time_ms,
            'p99_response_time_ms': self.p99_response_time_ms,
            'max_response_time_ms': self.max_response_time_ms,
            'request_count': self.request_count,
            'measurement_period_start': self.measurement_period_start,
            'measurement_period_end': self.measurement_period_end,
            'created_at': self.created_at
        }


@dataclass
class AlertThreshold:
    """Alert threshold configuration."""
    id: str
    metric_name: str
    threshold_type: str  # 'above', 'below', 'range'
    threshold_value: float
    severity: str  # info, warning, critical
    component_name: Optional[str] = None
    is_active: bool = True
    notification_channel: Optional[str] = None
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'metric_name': self.metric_name,
            'threshold_type': self.threshold_type,
            'threshold_value': self.threshold_value,
            'severity': self.severity,
            'component_name': self.component_name,
            'is_active': self.is_active,
            'notification_channel': self.notification_channel,
            'created_at': self.created_at
        }


@dataclass
class AlertEvent:
    """Alert event record."""
    id: str
    metric_name: str
    triggered_value: float
    threshold_value: float
    severity: str
    component_name: Optional[str] = None
    acknowledged: bool = False
    acknowledged_by: Optional[str] = None
    acknowledged_at: Optional[str] = None
    resolved: bool = False
    resolved_at: Optional[str] = None
    notes: str = ''
    created_at: str = ''
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'id': self.id,
            'metric_name': self.metric_name,
            'triggered_value': self.triggered_value,
            'threshold_value': self.threshold_value,
            'severity': self.severity,
            'component_name': self.component_name,
            'acknowledged': self.acknowledged,
            'acknowledged_by': self.acknowledged_by,
            'acknowledged_at': self.acknowledged_at,
            'resolved': self.resolved,
            'resolved_at': self.resolved_at,
            'notes': self.notes,
            'created_at': self.created_at
        }


class QoSBasicStore:
    """SQLite-backed store for QoS Q0/Q1 operational monitoring."""
    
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
            CREATE TABLE IF NOT EXISTS qos_component_health (
                id TEXT PRIMARY KEY,
                component_name TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('healthy', 'degraded', 'unhealthy', 'unknown')),
                last_heartbeat TEXT NOT NULL,
                response_time_ms REAL NOT NULL,
                error_rate REAL NOT NULL,
                details TEXT NOT NULL,
                checked_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_health_component ON qos_component_health(component_name);
            CREATE INDEX IF NOT EXISTS idx_health_status ON qos_component_health(status);
            
            CREATE TABLE IF NOT EXISTS qos_sla_metrics (
                id TEXT PRIMARY KEY,
                metric_name TEXT NOT NULL,
                target_value REAL NOT NULL,
                current_value REAL NOT NULL,
                unit TEXT NOT NULL,
                measurement_period_start TEXT NOT NULL,
                measurement_period_end TEXT NOT NULL,
                is_met INTEGER NOT NULL,
                breach_reason TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_sla_metric ON qos_sla_metrics(metric_name);
            
            CREATE TABLE IF NOT EXISTS qos_uptime_records (
                id TEXT PRIMARY KEY,
                component_name TEXT NOT NULL,
                period_start TEXT NOT NULL,
                period_end TEXT NOT NULL,
                uptime_seconds REAL NOT NULL,
                downtime_seconds REAL NOT NULL,
                uptime_percentage REAL NOT NULL,
                downtime_events INTEGER NOT NULL,
                notes TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_uptime_component ON qos_uptime_records(component_name);
            
            CREATE TABLE IF NOT EXISTS qos_response_time_metrics (
                id TEXT PRIMARY KEY,
                endpoint_or_operation TEXT NOT NULL,
                avg_response_time_ms REAL NOT NULL,
                p50_response_time_ms REAL NOT NULL,
                p95_response_time_ms REAL NOT NULL,
                p99_response_time_ms REAL NOT NULL,
                max_response_time_ms REAL NOT NULL,
                request_count INTEGER NOT NULL,
                measurement_period_start TEXT NOT NULL,
                measurement_period_end TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_response_endpoint ON qos_response_time_metrics(endpoint_or_operation);
            
            CREATE TABLE IF NOT EXISTS qos_alert_thresholds (
                id TEXT PRIMARY KEY,
                metric_name TEXT NOT NULL,
                threshold_type TEXT NOT NULL CHECK(threshold_type IN ('above', 'below', 'range')),
                threshold_value REAL NOT NULL,
                severity TEXT NOT NULL CHECK(severity IN ('info', 'warning', 'critical')),
                component_name TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                notification_channel TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_threshold_metric ON qos_alert_thresholds(metric_name);
            
            CREATE TABLE IF NOT EXISTS qos_alert_events (
                id TEXT PRIMARY KEY,
                metric_name TEXT NOT NULL,
                triggered_value REAL NOT NULL,
                threshold_value REAL NOT NULL,
                severity TEXT NOT NULL CHECK(severity IN ('info', 'warning', 'critical')),
                component_name TEXT,
                acknowledged INTEGER NOT NULL DEFAULT 0,
                acknowledged_by TEXT,
                acknowledged_at TEXT,
                resolved INTEGER NOT NULL DEFAULT 0,
                resolved_at TEXT,
                notes TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_alert_metric ON qos_alert_events(metric_name);
            CREATE INDEX IF NOT EXISTS idx_alert_severity ON qos_alert_events(severity);
            
            CREATE TABLE IF NOT EXISTS qos_schema (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                version INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO qos_schema (id, version) VALUES (1, ?);
        ''')
        conn.execute('INSERT OR IGNORE INTO qos_schema (id, version) VALUES (1, ?)', (SCHEMA_VERSION,))
        conn.commit()
    
    # Component health operations
    def update_component_health(self, health: ComponentHealth) -> ComponentHealth:
        conn = self._get_conn()
        conn.execute('''
            INSERT OR REPLACE INTO qos_component_health
            (id, component_name, status, last_heartbeat, response_time_ms, error_rate, details, checked_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            health.id, health.component_name, health.status, health.last_heartbeat,
            health.response_time_ms, health.error_rate, health.details, health.checked_at
        ))
        conn.commit()
        return health
    
    def get_component_health(self, component_name: str) -> Optional[ComponentHealth]:
        conn = self._get_conn()
        row = conn.execute(
            'SELECT * FROM qos_component_health WHERE component_name = ?',
            (component_name,)
        ).fetchone()
        if row:
            return self._row_to_health(row)
        return None
    
    def list_component_health(self, status: Optional[str] = None) -> List[ComponentHealth]:
        conn = self._get_conn()
        if status:
            rows = conn.execute(
                'SELECT * FROM qos_component_health WHERE status = ?',
                (status,)
            ).fetchall()
        else:
            rows = conn.execute('SELECT * FROM qos_component_health').fetchall()
        return [self._row_to_health(row) for row in rows]
    
    def _row_to_health(self, row: sqlite3.Row) -> ComponentHealth:
        return ComponentHealth(
            id=row['id'],
            component_name=row['component_name'],
            status=row['status'],
            last_heartbeat=row['last_heartbeat'],
            response_time_ms=row['response_time_ms'],
            error_rate=row['error_rate'],
            details=row['details'],
            checked_at=row['checked_at']
        )
    
    # SLA metric operations
    def create_sla_metric(self, metric: SLAMetric) -> SLAMetric:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO qos_sla_metrics
            (id, metric_name, target_value, current_value, unit,
             measurement_period_start, measurement_period_end, is_met, breach_reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            metric.id, metric.metric_name, metric.target_value, metric.current_value,
            metric.unit, metric.measurement_period_start, metric.measurement_period_end,
            1 if metric.is_met else 0, metric.breach_reason, metric.created_at
        ))
        conn.commit()
        return metric
    
    def list_sla_metrics(self, metric_name: Optional[str] = None) -> List[SLAMetric]:
        conn = self._get_conn()
        if metric_name:
            rows = conn.execute(
                'SELECT * FROM qos_sla_metrics WHERE metric_name = ?',
                (metric_name,)
            ).fetchall()
        else:
            rows = conn.execute('SELECT * FROM qos_sla_metrics').fetchall()
        return [self._row_to_sla(row) for row in rows]
    
    def _row_to_sla(self, row: sqlite3.Row) -> SLAMetric:
        return SLAMetric(
            id=row['id'],
            metric_name=row['metric_name'],
            target_value=row['target_value'],
            current_value=row['current_value'],
            unit=row['unit'],
            measurement_period_start=row['measurement_period_start'],
            measurement_period_end=row['measurement_period_end'],
            is_met=bool(row['is_met']),
            breach_reason=row['breach_reason'],
            created_at=row['created_at']
        )
    
    # Uptime record operations
    def create_uptime_record(self, record: UptimeRecord) -> UptimeRecord:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO qos_uptime_records
            (id, component_name, period_start, period_end, uptime_seconds,
             downtime_seconds, uptime_percentage, downtime_events, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            record.id, record.component_name, record.period_start, record.period_end,
            record.uptime_seconds, record.downtime_seconds, record.uptime_percentage,
            record.downtime_events, record.notes, record.created_at
        ))
        conn.commit()
        return record
    
    def list_uptime_records(self, component_name: Optional[str] = None) -> List[UptimeRecord]:
        conn = self._get_conn()
        if component_name:
            rows = conn.execute(
                'SELECT * FROM qos_uptime_records WHERE component_name = ?',
                (component_name,)
            ).fetchall()
        else:
            rows = conn.execute('SELECT * FROM qos_uptime_records').fetchall()
        return [self._row_to_uptime(row) for row in rows]
    
    def _row_to_uptime(self, row: sqlite3.Row) -> UptimeRecord:
        return UptimeRecord(
            id=row['id'],
            component_name=row['component_name'],
            period_start=row['period_start'],
            period_end=row['period_end'],
            uptime_seconds=row['uptime_seconds'],
            downtime_seconds=row['downtime_seconds'],
            uptime_percentage=row['uptime_percentage'],
            downtime_events=row['downtime_events'],
            notes=row['notes'],
            created_at=row['created_at']
        )
    
    # Response time metric operations
    def create_response_time_metric(self, metric: ResponseTimeMetric) -> ResponseTimeMetric:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO qos_response_time_metrics
            (id, endpoint_or_operation, avg_response_time_ms, p50_response_time_ms,
             p95_response_time_ms, p99_response_time_ms, max_response_time_ms,
             request_count, measurement_period_start, measurement_period_end, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            metric.id, metric.endpoint_or_operation, metric.avg_response_time_ms,
            metric.p50_response_time_ms, metric.p95_response_time_ms,
            metric.p99_response_time_ms, metric.max_response_time_ms,
            metric.request_count, metric.measurement_period_start,
            metric.measurement_period_end, metric.created_at
        ))
        conn.commit()
        return metric
    
    def list_response_time_metrics(self, endpoint: Optional[str] = None) -> List[ResponseTimeMetric]:
        conn = self._get_conn()
        if endpoint:
            rows = conn.execute(
                'SELECT * FROM qos_response_time_metrics WHERE endpoint_or_operation = ?',
                (endpoint,)
            ).fetchall()
        else:
            rows = conn.execute('SELECT * FROM qos_response_time_metrics').fetchall()
        return [self._row_to_response(row) for row in rows]
    
    def _row_to_response(self, row: sqlite3.Row) -> ResponseTimeMetric:
        return ResponseTimeMetric(
            id=row['id'],
            endpoint_or_operation=row['endpoint_or_operation'],
            avg_response_time_ms=row['avg_response_time_ms'],
            p50_response_time_ms=row['p50_response_time_ms'],
            p95_response_time_ms=row['p95_response_time_ms'],
            p99_response_time_ms=row['p99_response_time_ms'],
            max_response_time_ms=row['max_response_time_ms'],
            request_count=row['request_count'],
            measurement_period_start=row['measurement_period_start'],
            measurement_period_end=row['measurement_period_end'],
            created_at=row['created_at']
        )
    
    # Alert threshold operations
    def create_alert_threshold(self, threshold: AlertThreshold) -> AlertThreshold:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO qos_alert_thresholds
            (id, metric_name, threshold_type, threshold_value, severity,
             component_name, is_active, notification_channel, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            threshold.id, threshold.metric_name, threshold.threshold_type,
            threshold.threshold_value, threshold.severity, threshold.component_name,
            1 if threshold.is_active else 0, threshold.notification_channel,
            threshold.created_at
        ))
        conn.commit()
        return threshold
    
    def list_alert_thresholds(self, metric_name: Optional[str] = None, active_only: bool = False) -> List[AlertThreshold]:
        conn = self._get_conn()
        if metric_name and active_only:
            rows = conn.execute(
                'SELECT * FROM qos_alert_thresholds WHERE metric_name = ? AND is_active = 1',
                (metric_name,)
            ).fetchall()
        elif metric_name:
            rows = conn.execute(
                'SELECT * FROM qos_alert_thresholds WHERE metric_name = ?',
                (metric_name,)
            ).fetchall()
        elif active_only:
            rows = conn.execute(
                'SELECT * FROM qos_alert_thresholds WHERE is_active = 1'
            ).fetchall()
        else:
            rows = conn.execute('SELECT * FROM qos_alert_thresholds').fetchall()
        return [self._row_to_threshold(row) for row in rows]
    
    def _row_to_threshold(self, row: sqlite3.Row) -> AlertThreshold:
        return AlertThreshold(
            id=row['id'],
            metric_name=row['metric_name'],
            threshold_type=row['threshold_type'],
            threshold_value=row['threshold_value'],
            severity=row['severity'],
            component_name=row['component_name'],
            is_active=bool(row['is_active']),
            notification_channel=row['notification_channel'],
            created_at=row['created_at']
        )
    
    # Alert event operations
    def create_alert_event(self, event: AlertEvent) -> AlertEvent:
        conn = self._get_conn()
        conn.execute('''
            INSERT INTO qos_alert_events
            (id, metric_name, triggered_value, threshold_value, severity,
             component_name, acknowledged, acknowledged_by, acknowledged_at,
             resolved, resolved_at, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            event.id, event.metric_name, event.triggered_value, event.threshold_value,
            event.severity, event.component_name, 1 if event.acknowledged else 0,
            event.acknowledged_by, event.acknowledged_at, 1 if event.resolved else 0,
            event.resolved_at, event.notes, event.created_at
        ))
        conn.commit()
        return event
    
    def acknowledge_alert(self, alert_id: str, acknowledged_by: str) -> bool:
        conn = self._get_conn()
        cursor = conn.execute(
            'UPDATE qos_alert_events SET acknowledged = 1, acknowledged_by = ?, acknowledged_at = ? WHERE id = ?',
            (acknowledged_by, datetime.now(timezone.utc).isoformat(), alert_id)
        )
        conn.commit()
        return cursor.rowcount > 0
    
    def resolve_alert(self, alert_id: str) -> bool:
        conn = self._get_conn()
        cursor = conn.execute(
            'UPDATE qos_alert_events SET resolved = 1, resolved_at = ? WHERE id = ?',
            (datetime.now(timezone.utc).isoformat(), alert_id)
        )
        conn.commit()
        return cursor.rowcount > 0
    
    def list_alert_events(self, severity: Optional[str] = None, unresolved_only: bool = False) -> List[AlertEvent]:
        conn = self._get_conn()
        if severity and unresolved_only:
            rows = conn.execute(
                'SELECT * FROM qos_alert_events WHERE severity = ? AND resolved = 0',
                (severity,)
            ).fetchall()
        elif severity:
            rows = conn.execute(
                'SELECT * FROM qos_alert_events WHERE severity = ?',
                (severity,)
            ).fetchall()
        elif unresolved_only:
            rows = conn.execute(
                'SELECT * FROM qos_alert_events WHERE resolved = 0'
            ).fetchall()
        else:
            rows = conn.execute('SELECT * FROM qos_alert_events').fetchall()
        return [self._row_to_alert(row) for row in rows]
    
    def _row_to_alert(self, row: sqlite3.Row) -> AlertEvent:
        return AlertEvent(
            id=row['id'],
            metric_name=row['metric_name'],
            triggered_value=row['triggered_value'],
            threshold_value=row['threshold_value'],
            severity=row['severity'],
            component_name=row['component_name'],
            acknowledged=bool(row['acknowledged']),
            acknowledged_by=row['acknowledged_by'],
            acknowledged_at=row['acknowledged_at'],
            resolved=bool(row['resolved']),
            resolved_at=row['resolved_at'],
            notes=row['notes'],
            created_at=row['created_at']
        )
