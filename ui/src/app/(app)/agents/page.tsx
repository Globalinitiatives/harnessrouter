/**
 * Agents Page - WP-STUDIO-UI-001 v2 redesign
 * Matches design contract: /home/amilcar/workplane-labs/docs/design/Workplane-Studio-Redesign/studio/agents.html
 */

'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { harnessFetch } from '@/lib/hfetch';

interface Agent {
  id: string;
  name: string;
  description: string;
  status: 'healthy' | 'active' | 'idle' | 'error';
  type: 'foundation' | 'custom';
  model: string;
  capacity: number;
  utilization: number;
}

export default function AgentsPage() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  useEffect(() => {
    const fetchData = async () => {
      try {
        const res = await harnessFetch('/api/harness/v1/workplane/agents');
        if (res.ok) {
          const data = await res.json();
          setAgents(data.agents ?? []);
        } else {
          setErr('Failed to load agents');
        }
      } catch (e: any) {
        setErr(e.message || 'Failed to load agents');
      } finally {
        setLoading(false);
      }
    };
    void fetchData();
  }, []);

  // Calculate KPI metrics
  const workforceReady = agents.filter(a => a.status === 'healthy' || a.status === 'active').length;
  const activeMissions = agents.reduce((sum, a) => sum + Math.floor(a.utilization), 0);
  const totalCapacity = agents.reduce((sum, a) => sum + a.capacity, 0);
  const availableCapacity = totalCapacity - activeMissions;

  // Status color mapping
  const getStatusColor = (status: string) => {
    switch (status) {
      case 'healthy': case 'active': return 'ok';
      case 'idle': return 'warn';
      case 'error': return 'bad';
      default: return 'muted';
    }
  };

  const getStatusLabel = (status: string) => {
    switch (status) {
      case 'healthy': case 'active': return 'Ready';
      case 'idle': return 'Running';
      case 'error': return 'Needs attention';
      default: return status;
    }
  };

  if (loading) {
    return (
      <section className="view is-active" id="view-agents">
        <div className="page">
          <div className="page-header">
            <div>
              <span className="wp-eyebrow">Workforce</span>
              <h1>Agents</h1>
              <p>Inspect workforce instances and their operational availability.</p>
            </div>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="view is-active" id="view-agents">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">Workforce</span>
            <h1>Agents</h1>
            <p>Inspect workforce instances and their operational availability.</p>
          </div>
          <Link className="linkbutton" href="/agents/provision">＋ Provision agent</Link>
        </div>

        {err && (
          <div className="notice">
            <iconify-icon icon="tabler:alert-triangle"></iconify-icon>
            <div><strong>Failed to load</strong> {err}</div>
          </div>
        )}

        {/* KPI Cards */}
        <div className="metrics">
          <div className="card metric">
            <p>Workforce ready</p>
            <strong className="number">{workforceReady} / {agents.length}</strong>
            <small>Agents available</small>
          </div>
          <div className="card metric">
            <p>Active missions</p>
            <strong className="number">{activeMissions}</strong>
            <small>Across the workforce</small>
          </div>
          <div className="card metric">
            <p>Capacity</p>
            <strong className="number">{availableCapacity} slots</strong>
            <small>Available capacity</small>
          </div>
        </div>

        {/* Agent Tiles */}
        <div className="tiles">
          {agents.map((agent) => (
            <section key={agent.id} className="card tile">
              <div className="symbol">
                {agent.type === 'foundation' ? '🤖' : '⚙️'}
              </div>
              <h2>{agent.name}</h2>
              <p>{agent.description} · Model: {agent.model}</p>
              <div className="tagrow">
                <span className={`pill ${getStatusColor(agent.status)}`}>
                  {getStatusLabel(agent.status)}
                </span>
                <span className="pill" style={{ background: '#eef2f7', color: '#64748b' }}>
                  {agent.type === 'foundation' ? 'Foundation' : 'Custom'}
                </span>
              </div>
              <Link href={`/agents/${agent.id}`}>Inspect →</Link>
            </section>
          ))}
        </div>

        {/* Workforce Inventory */}
        <section className="card">
          <div className="cardhead">
            <h2>Workforce inventory</h2>
          </div>
          <div className="panelbody">
            <p style={{ color: '#64748b' }}>
              <Link href="/marketplace/my-library">View acquired templates</Link> · 
              <Link href="/marketplace/discover-agents"> Explore marketplace</Link>
            </p>
          </div>
        </section>
      </div>
    </section>
  );
}
