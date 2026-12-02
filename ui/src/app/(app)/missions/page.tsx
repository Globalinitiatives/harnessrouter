/**
 * Missions Page - WP-STUDIO-UI-001 v2 redesign
 * Matches design contract: /home/amilcar/workplane-labs/docs/design/Workplane-Studio-Redesign/studio/missions.html
 */

'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { harnessFetch } from '@/lib/hfetch';

interface Mission {
  id: string;
  title: string;
  agent: string;
  project: string;
  status: 'running' | 'awaiting-approval' | 'blocked';
  status_label: string;
  updated: string;
}

export default function MissionsPage() {
  const [missions, setMissions] = useState<Mission[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  useEffect(() => {
    const fetchData = async () => {
      try {
        const res = await harnessFetch('/api/harness/v1/workplane/missions');
        if (res.ok) {
          const data = await res.json();
          // Map the data to match design contract format
          const mappedMissions = (data.items ?? []).map((m: any) => ({
            id: m.id,
            title: m.title,
            agent: m.agent || 'Unknown',
            project: m.project || 'Default',
            status: m.status || 'running',
            status_label: m.status === 'running' ? 'Running' : 
                      m.status === 'awaiting-approval' ? 'Awaiting approval' : 'Blocked',
            updated: m.updated || '—'
          }));
          setMissions(mappedMissions);
        } else {
          setErr('Failed to load missions');
        }
      } catch (e: any) {
        setErr(e.message || 'Failed to load missions');
      } finally {
        setLoading(false);
      }
    };
    void fetchData();
  }, []);

  // Calculate KPI metrics
  const runningMissions = missions.filter(m => m.status === 'running').length;
  const awaitingApproval = missions.filter(m => m.status === 'awaiting-approval').length;
  const blockedMissions = missions.filter(m => m.status === 'blocked').length;

  // Status styling
  const getStatusStyle = (status: string) => {
    switch (status) {
      case 'running': return { color: 'var(--wp-green)', label: 'Running' };
      case 'awaiting-approval': return { color: 'var(--wp-amber)', label: 'Awaiting approval' };
      case 'blocked': return { color: 'var(--wp-red)', label: 'Blocked' };
      default: return { color: 'var(--wp-muted)', label: status };
    }
  };

  if (loading) {
    return (
      <section className="view is-active" id="view-missions">
        <div className="page">
          <div className="page-header">
            <div>
              <span className="wp-eyebrow">Autonomous workforce</span>
              <h1>Missions</h1>
              <p>Find and monitor durable business objectives.</p>
            </div>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="view is-active" id="view-missions">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">Autonomous workforce</span>
            <h1>Missions</h1>
            <p>Find and monitor durable business objectives.</p>
          </div>
          <Link className="linkbutton" href="/missions/create">＋ New mission</Link>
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
            <p>Running</p>
            <strong className="number">{runningMissions}</strong>
            <small>Active execution</small>
          </div>
          <div className="card metric">
            <p>Awaiting approval</p>
            <strong className="number">{awaitingApproval}</strong>
            <small>Needs operator</small>
          </div>
          <div className="card metric">
            <p>Blocked</p>
            <strong className="number">{blockedMissions}</strong>
            <small>Needs intervention</small>
          </div>
        </div>

        {/* Search and filter toolbar */}
        <div className="toolbar">
          <input aria-label="Filter records" placeholder="Search records…" type="search" />
          <button data-demo="">Filters</button>
        </div>

        {/* Missions table */}
        <div className="card tablewrap">
          <table className="wp-missions-table">
            <thead>
              <tr>
                <th>Mission</th>
                <th>Agent</th>
                <th>Project</th>
                <th>Status</th>
                <th>Updated</th>
              </tr>
            </thead>
            <tbody>
              {missions.length > 0 ? (
                missions.map((mission) => {
                  const style = getStatusStyle(mission.status);
                  return (
                    <tr key={mission.id}>
                      <td><Link href={`/missions/${mission.id}`}><strong>{mission.title}</strong></Link></td>
                      <td>{mission.agent}</td>
                      <td>{mission.project}</td>
                      <td style={{ color: style.color }}>
                        <i className="dot"></i>
                        {style.label}
                      </td>
                      <td>{mission.updated}</td>
                    </tr>
                  );
                })
              ) : (
                <tr>
                  <td colSpan={5}>No missions found</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
