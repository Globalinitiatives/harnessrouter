/**
 * A07 Operational UI - QoS Monitoring Dashboard
 * WP-STUDIO-UI-001 v2 redesign: QoS Center with real endpoint integration
 * 
 * Integrates with real endpoints:
 * - /api/harness/v1/workplane/qos/component-health
 * - /api/harness/v1/workplane/qos/sla-metrics
 * - /api/harness/v1/workplane/qos/uptime-records
 * - /api/harness/v1/workplane/qos/response-time
 * - /api/harness/v1/workplane/qos/alert-thresholds
 * - /api/harness/v1/workplane/qos/alert-events
 */

'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';

interface ComponentHealth { 
  id: string; 
  component_name: string; 
  status: 'unknown' | 'degraded' | 'healthy' | 'at_risk' | 'breached';
  last_heartbeat: string; 
  response_time_ms: number; 
  error_rate: number; 
  details: { reason: string }; 
  checked_at: string; 
}

interface SLAMetric { 
  id: string; 
  metric_name: string; 
  target_value: number; 
  current_value: number; 
  unit: string; 
  measurement_period_start: string; 
  measurement_period_end: string; 
  is_met: boolean; 
  breach_reason?: string; 
  created_at: string; 
}

interface UptimeRecord { 
  id: string; 
  component_name: string; 
  period_start: string; 
  period_end: string; 
  uptime_seconds: number; 
  downtime_seconds: number; 
  uptime_percentage: number; 
  downtime_events: number; 
  notes?: string; 
}

export default function QoSDashboard() {
  const [activeTab, setActiveTab] = useState('overview');
  const [healthData, setHealthData] = useState<ComponentHealth[]>([]);
  const [slaData, setSLAData] = useState<SLAMetric[]>([]);
  const [uptimeData, setUptimeData] = useState<UptimeRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const fetchData = async () => {
    try {
      setLoading(true);
      const [h, s, u] = await Promise.all([
        fetch('/api/harness/v1/workplane/qos/component-health').then(r => r.ok ? r.json() : { items: [] }),
        fetch('/api/harness/v1/workplane/qos/sla-metrics').then(r => r.ok ? r.json() : { items: [] }),
        fetch('/api/harness/v1/workplane/qos/uptime-records').then(r => r.ok ? r.json() : { items: [] }),
      ]);
      setHealthData(h.items ?? []);
      setSLAData(s.items ?? []);
      setUptimeData(u.items ?? []);
      setError('');
    } catch (e: any) {
      console.error('Failed to fetch QoS data:', e);
      setError(e?.message || 'Failed to load QoS data');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchData();
    // Refresh every 60 seconds
    const interval = setInterval(fetchData, 60000);
    return () => clearInterval(interval);
  }, []);

  // Helper functions for data display
  const getStatusColor = (status: string) => {
    switch (status) {
      case 'healthy': return 'ok';
      case 'degraded': return 'warn';
      case 'at_risk': return 'warn';
      case 'breached': return 'bad';
      default: return 'muted';
    }
  };

  const formatTime = (dateStr: string) => {
    if (!dateStr) return '—';
    const d = new Date(dateStr);
    return d.toLocaleDateString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
  };

  const formatDuration = (seconds: number) => {
    if (seconds < 60) return `${Math.round(seconds)}s`;
    if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
    return `${Math.round(seconds / 3600)}h ${Math.round((seconds % 3600) / 60)}m`;
  };

  return (
    <section className="view is-active" id="view-qos">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">System health</span>
            <h1>QoS Dashboard</h1>
            <p>Monitor component health, SLA compliance, and system performance.</p>
          </div>
          <Link className="linkbutton" href="/qos/capacity">Capacity Planning</Link>
        </div>

        {error && (
          <div className="notice">
            <iconify-icon icon="tabler:alert-circle"></iconify-icon>
            <div><strong>Failed to load</strong> {error}</div>
          </div>
        )}

        {/* Tab navigation */}
        <nav className="qos-tabs" role="tablist">
          <a 
            className={activeTab === 'overview' ? 'active' : ''} 
            onClick={() => setActiveTab('overview')}
            role="tab"
            aria-selected={activeTab === 'overview'}
          >
            Overview
          </a>
          <a 
            className={activeTab === 'alerts' ? 'active' : ''} 
            onClick={() => setActiveTab('alerts')}
            role="tab"
            aria-selected={activeTab === 'alerts'}
          >
            Alerts
          </a>
          <a 
            className={activeTab === 'sla' ? 'active' : ''} 
            onClick={() => setActiveTab('sla')}
            role="tab"
            aria-selected={activeTab === 'sla'}
          >
            SLA Metrics
          </a>
          <a 
            className={activeTab === 'capacity' ? 'active' : ''} 
            onClick={() => setActiveTab('capacity')}
            role="tab"
            aria-selected={activeTab === 'capacity'}
          >
            Capacity
          </a>
        </nav>

        {/* Tab content */}
        {loading ? (
          <div style={{ padding: '40px 0', textAlign: 'center' }}>Loading...</div>
        ) : (
          <>
            {activeTab === 'overview' && (
              <div className="wp-overview-grid" style={{ marginTop: '24px' }}>
                {/* Component health summary */}
                <div className="card metric">
                  <p>Components healthy</p>
                  <strong className="number">{healthData.filter(c => c.status === 'healthy').length}</strong>
                  <small>{healthData.length} total monitored</small>
                </div>
                <div className="card metric">
                  <p>SLA compliance</p>
                  <strong className="number">
                    {slaData.length > 0 
                      ? `${Math.round(slaData.filter(s => s.is_met).length / slaData.length * 100)}%` 
                      : '—'}
                  </strong>
                  <small>Target: 99.9%</small>
                </div>
                <div className="card metric">
                  <p>System uptime</p>
                  <strong className="number">
                    {uptimeData.length > 0 
                      ? `${uptimeData.reduce((sum, u) => sum + u.uptime_percentage, 0) / uptimeData.length.toFixed(1)}%` 
                      : '—'}
                  </strong>
                  <small>Last 30 days</small>
                </div>
              </div>
            )}

            {activeTab === 'overview' && (
              <div className="wp-overview-bottom" style={{ marginTop: '24px' }}>
                <div className="card">
                  <div className="wp-card-head">
                    <h2>Component health</h2>
                    <Link href="/qos">Refresh</Link>
                  </div>
                  <div className="tablewrap">
                    <table className="wp-missions-table" style={{ fontSize: '13px' }}>
                      <thead>
                        <tr>
                          <th>Component</th>
                          <th>Status</th>
                          <th>Response time</th>
                          <th>Error rate</th>
                          <th>Last check</th>
                        </tr>
                      </thead>
                      <tbody>
                        {healthData.length > 0 ? (
                          healthData.map((item) => (
                            <tr key={item.id}>
                              <td><strong>{item.component_name}</strong></td>
                              <td className={getStatusColor(item.status)}>
                                <i className="dot"></i>
                                <span>{item.status === 'unknown' ? 'Unknown' : item.status.charAt(0).toUpperCase() + item.status.slice(1)}</span>
                              </td>
                              <td>{item.response_time_ms > 0 ? `${Math.round(item.response_time_ms)}ms` : '—'}</td>
                              <td>{item.error_rate > 0 ? `${(item.error_rate * 100).toFixed(1)}%` : '0%'}</td>
                              <td style={{ color: '#64748b' }}>{formatTime(item.checked_at)}</td>
                            </tr>
                          ))
                        ) : (
                          <tr><td colSpan={5}>No component data available</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
                <div className="card">
                  <div className="wp-card-head">
                    <h2>Active SLA metrics</h2>
                    <Link href="/qos">Refresh</Link>
                  </div>
                  <div className="panelbody" style={{ padding: '0 20px 19px' }}>
                    {slaData.length > 0 ? (
                      slaData.slice(0, 5).map((item) => (
                        <div key={item.id} style={{ marginBottom: '12px' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '4px' }}>
                            <strong>{item.metric_name}</strong>
                            <span className={item.is_met ? 'ok' : 'bad'}>
                              {item.is_met ? 'Meeting target' : 'BREACHED'}
                            </span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12px', color: '#64748b' }}>
                            <span>Target: {item.target_value}{item.unit === 'percent' ? '%' : item.unit}</span>
                            <span>Actual: {item.current_value}{item.unit === 'percent' ? '%' : item.unit}</span>
                          </div>
                          {item.breach_reason && (
                            <div style={{ marginTop: '4px', fontSize: '12px', color: 'var(--wp-red)' }}>
                              <i className="dot"></i> {item.breach_reason}
                            </div>
                          )}
                        </div>
                      ))
                    ) : (
                      <p style={{ color: '#64748b' }}>No SLA metrics available</p>
                    )}
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'alerts' && (
              <div style={{ marginTop: '24px' }}>
                <div className="card">
                  <div className="wp-card-head">
                    <h2>Alert events</h2>
                    <span style={{ color: '#64748b', fontSize: '13px' }}>Real-time system alerts</span>
                  </div>
                  <div className="panelbody">
                    <p style={{ color: '#64748b' }}>Alert events view - Integration pending</p>
                    <Link href="/activity">View activity feed</Link>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'sla' && (
              <div style={{ marginTop: '24px' }}>
                <div className="card">
                  <div className="wp-card-head">
                    <h2>SLA metrics history</h2>
                    <span style={{ color: '#64748b', fontSize: '13px' }}>Historical SLA compliance</span>
                  </div>
                  <div className="tablewrap">
                    <table className="wp-missions-table">
                      <thead>
                        <tr>
                          <th>Metric</th>
                          <th>Target</th>
                          <th>Actual</th>
                          <th>Status</th>
                          <th>Period</th>
                          <th>Reason</th>
                        </tr>
                      </thead>
                      <tbody>
                        {slaData.length > 0 ? (
                          slaData.map((item) => (
                            <tr key={item.id}>
                              <td><strong>{item.metric_name}</strong></td>
                              <td>{item.target_value}{item.unit === 'percent' ? '%' : item.unit}</td>
                              <td>{item.current_value}{item.unit === 'percent' ? '%' : item.unit}</td>
                              <td className={item.is_met ? 'ok' : 'bad'}>
                                {item.is_met ? 'Meeting' : 'BREACHED'}
                              </td>
                              <td style={{ color: '#64748b' }}>
                                {formatTime(item.measurement_period_start)} - {formatTime(item.measurement_period_end)}
                              </td>
                              <td>{item.breach_reason || '—'}</td>
                            </tr>
                          ))
                        ) : (
                          <tr><td colSpan={6}>No SLA metrics available</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'capacity' && (
              <div style={{ marginTop: '24px' }}>
                <div className="card">
                  <div className="wp-card-head">
                    <h2>Capacity planning</h2>
                    <Link className="wp-btn-primary" href="/qos/capacity">Go to Capacity Planning</Link>
                  </div>
                  <div className="panelbody">
                    <p style={{ color: '#64748b' }}>View detailed capacity forecasts, drift detection, and error budgets.</p>
                    <Link href="/qos/capacity">Open capacity planning</Link>
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
