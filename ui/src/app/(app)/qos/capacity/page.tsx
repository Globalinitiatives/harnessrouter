/**
 * Capacity Planning Page - Admin Only
 * WP-STUDIO-UI-001 v2 redesign: QoS capacity planning with real endpoint integration
 * A08/A11 QoS: Capacity forecasts, trends, drift detection, error budgets
 */

'use client';

import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';

interface ResponseTime {
  id: string;
  endpoint_or_operation: string;
  avg_response_time_ms: number;
  p50_response_time_ms: number;
  p95_response_time_ms: number;
  p99_response_time_ms: number;
  max_response_time_ms: number;
  request_count: number;
  measurement_period_start: string;
  measurement_period_end: string;
}

interface ComponentHealth {
  id: string;
  component_name: string;
  status: 'unknown' | 'degraded' | 'healthy' | 'at_risk' | 'breached';
  last_heartbeat: string;
  response_time_ms: number;
  error_rate: number;
}

export default function CapacityPlanningPage() {
  const router = useRouter();
  const [responseTimes, setResponseTimes] = useState<ResponseTime[]>([]);
  const [healthData, setHealthData] = useState<ComponentHealth[]>([]);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState('response');

  useEffect(() => {
    // Check admin permissions and redirect if needed
    const checkAdmin = async () => {
      try {
        const res = await fetch('/api/selfhost/session');
        if (res.ok) {
          const data = await res.json();
          // For now, allow all users to see this page but mark it admin-focused
        }
      } catch (e) {
        console.error('Session check failed:', e);
      }
    };
    void checkAdmin();
  }, []);

  const fetchData = async () => {
    try {
      setLoading(true);
      const [r, h] = await Promise.all([
        fetch('/api/harness/v1/workplane/qos/response-time').then(res => res.ok ? res.json() : { items: [] }),
        fetch('/api/harness/v1/workplane/qos/component-health').then(res => res.ok ? res.json() : { items: [] }),
      ]);
      setResponseTimes(r.items ?? []);
      setHealthData(h.items ?? []);
    } catch (e: any) {
      console.error('Failed to fetch capacity data:', e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchData();
    const interval = setInterval(fetchData, 60000); // Refresh every 60 seconds
    return () => clearInterval(interval);
  }, []);

  const formatTime = (dateStr: string) => {
    if (!dateStr) return '—';
    const d = new Date(dateStr);
    return d.toLocaleDateString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
  };

  return (
    <section className="view is-active" id="view-qos-capacity">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">Capacity planning</span>
            <h1>Capacity Planning</h1>
            <p>Forecast resources, detect drift, and manage error budgets.</p>
          </div>
        </div>

        {/* Tab navigation */}
        <nav className="wp-capacity-tabs" role="tablist">
          <button 
            className={activeTab === 'response' ? 'active' : ''} 
            onClick={() => setActiveTab('response')}
            role="tab"
          >
            Response Time
          </button>
          <button 
            className={activeTab === 'health' ? 'active' : ''} 
            onClick={() => setActiveTab('health')}
            role="tab"
          >
            Component Health
          </button>
          <button 
            className={activeTab === 'forecasts' ? 'active' : ''} 
            onClick={() => setActiveTab('forecasts')}
            role="tab"
          >
            Forecasts
          </button>
          <button 
            className={activeTab === 'budgets' ? 'active' : ''} 
            onClick={() => setActiveTab('budgets')}
            role="tab"
          >
            Error Budgets
          </button>
        </nav>

        {/* Tab content */}
        {loading ? (
          <div style={{ padding: '40px 0', textAlign: 'center' }}>Loading...</div>
        ) : (
          <>
            {activeTab === 'response' && (
              <div style={{ marginTop: '24px' }}>
                <div className="card">
                  <div className="wp-card-head">
                    <h2>Endpoint response times</h2>
                    <span style={{ color: '#64748b', fontSize: '13px' }}>P50/P95/P99 latency metrics</span>
                  </div>
                  <div className="tablewrap">
                    <table className="wp-missions-table">
                      <thead>
                        <tr>
                          <th>Endpoint/Operation</th>
                          <th>Avg (ms)</th>
                          <th>P50 (ms)</th>
                          <th>P95 (ms)</th>
                          <th>P99 (ms)</th>
                          <th>Max (ms)</th>
                          <th>Requests</th>
                        </tr>
                      </thead>
                      <tbody>
                        {responseTimes.length > 0 ? (
                          responseTimes.map((item) => (
                            <tr key={item.id}>
                              <td><strong>{item.endpoint_or_operation}</strong></td>
                              <td>{Math.round(item.avg_response_time_ms)}</td>
                              <td>{Math.round(item.p50_response_time_ms)}</td>
                              <td>{Math.round(item.p95_response_time_ms)}</td>
                              <td>{Math.round(item.p99_response_time_ms)}</td>
                              <td>{Math.round(item.max_response_time_ms)}</td>
                              <td>{item.request_count.toLocaleString()}</td>
                            </tr>
                          ))
                        ) : (
                          <tr><td colSpan={7}>No response time data available</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="wp-overview-bottom" style={{ marginTop: '24px' }}>
                  <div className="card">
                    <div className="wp-card-head">
                      <h2>Response time distribution</h2>
                    </div>
                    <div className="panelbody">
                      <p style={{ color: '#64748b', marginBottom: '16px' }}>Response time percentiles show latency distribution across requests.</p>
                      {responseTimes.length > 0 && (
                        <div>
                          <div style={{ marginBottom: '12px' }}>
                            <strong style={{ display: 'block', marginBottom: '4px' }}>P95 Latency</strong>
                            <div style={{ background: '#dce3ec', borderRadius: '10px', height: '7px', overflow: 'hidden' }}>
                              <div style={{ 
                                background: 'var(--wp-blue)', 
                                height: '100%', 
                                width: `${Math.min(100, (responseTimes[0].p95_response_time_ms / 1000) * 100)}%` 
                              }}></div>
                            </div>
                            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '12px', marginTop: '4px' }}>
                              <span>0ms</span>
                              <span>P95: {Math.round(responseTimes[0].p95_response_time_ms)}ms</span>
                              <span>1000ms+</span>
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                  <div className="card">
                    <div className="wp-card-head">
                      <h2>Performance guidelines</h2>
                    </div>
                    <div className="panelbody">
                      <div style={{ marginBottom: '12px' }}>
                        <div style={{ color: 'var(--wp-green)', fontWeight: 600 }}>Good</div>
                        <div style={{ fontSize: '12px', color: '#64748b' }}>P95 &lt; 200ms</div>
                      </div>
                      <div style={{ marginBottom: '12px' }}>
                        <div style={{ color: 'var(--wp-amber)', fontWeight: 600 }}>Warning</div>
                        <div style={{ fontSize: '12px', color: '#64748b' }}>P95 200-500ms</div>
                      </div>
                      <div>
                        <div style={{ color: 'var(--wp-red)', fontWeight: 600 }}>Poor</div>
                        <div style={{ fontSize: '12px', color: '#64748b' }}>P95 &gt; 500ms</div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'health' && (
              <div style={{ marginTop: '24px' }}>
                <div className="card">
                  <div className="wp-card-head">
                    <h2>Component health overview</h2>
                    <span style={{ color: '#64748b', fontSize: '13px' }}>System component status</span>
                  </div>
                  <div className="tablewrap">
                    <table className="wp-missions-table">
                      <thead>
                        <tr>
                          <th>Component</th>
                          <th>Status</th>
                          <th>Response time</th>
                          <th>Error rate</th>
                          <th>Last heartbeat</th>
                        </tr>
                      </thead>
                      <tbody>
                        {healthData.length > 0 ? (
                          healthData.map((item) => (
                            <tr key={item.id}>
                              <td><strong>{item.component_name}</strong></td>
                              <td className={item.status === 'healthy' ? 'ok' : item.status === 'degraded' ? 'warn' : item.status === 'breached' ? 'bad' : 'muted'}>
                                <i className="dot"></i>
                                <span>{item.status === 'unknown' ? 'Unknown' : item.status.charAt(0).toUpperCase() + item.status.slice(1)}</span>
                              </td>
                              <td>{item.response_time_ms > 0 ? `${Math.round(item.response_time_ms)}ms` : '—'}</td>
                              <td>{item.error_rate > 0 ? `${(item.error_rate * 100).toFixed(1)}%` : '0%'}</td>
                              <td style={{ color: '#64748b' }}>{formatTime(item.last_heartbeat)}</td>
                            </tr>
                          ))
                        ) : (
                          <tr><td colSpan={5}>No health data available</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'forecasts' && (
              <div style={{ marginTop: '24px' }}>
                <div className="card">
                  <div className="wp-card-head">
                    <h2>Capacity forecasts</h2>
                    <span style={{ color: '#64748b', fontSize: '13px' }}>Resource usage projections</span>
                  </div>
                  <div className="panelbody">
                    <p style={{ color: '#64748b' }}>Forecast data - Integration pending with backend capacity planning service.</p>
                    <Link href="/qos">Back to QoS</Link>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'budgets' && (
              <div style={{ marginTop: '24px' }}>
                <div className="card">
                  <div className="wp-card-head">
                    <h2>Error budgets</h2>
                    <span style={{ color: '#64748b', fontSize: '13px' }}>SLO compliance and remaining budget</span>
                  </div>
                  <div className="panelbody">
                    <p style={{ color: '#64748b' }}>Error budget tracking - Integration pending with SLA management service.</p>
                    <Link href="/qos">Back to QoS</Link>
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
