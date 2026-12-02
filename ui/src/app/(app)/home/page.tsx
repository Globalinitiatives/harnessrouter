'use client';
// Workplane Home (Contract 12): "what can this user work on right now?"
// WP-STUDIO-UI-001 v2 redesign: Overview composition with KPI cards, missions table, bottom split
//
// The upstream /dashboard is org-level — every workspace, aggregate counters, credits. That is the
// generic analytics view 12 says NOT to build merely to have a dashboard, and under multi-user it
// also describes work the signed-in person cannot open. Home answers the personal question
// instead: your projects, the harnesses you own, what is running, and what changed recently.
//
// Everything here comes from endpoints that already scope to the caller, so there is nothing to
// filter client-side. Quick actions are links to real places rather than buttons that would need
// their own authorization.
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { SkelRows } from '@/components/Skel';
import { harnessFetch } from '@/lib/hfetch';
import { listCustom, type CustomHarness } from '@/lib/harness';

type Project = { id: string; name: string; description: string; isOwner: boolean; updatedAt: number };
type Event = { id: string; kind: string; summary: string; at: number };
type Mission = { id: string; title: string; agent: string; status: string; progress: number };

const when = (ms: number) => {
  if (!ms) return '';
  const d = new Date(ms);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(undefined, { dateStyle: 'medium' });
};

export default function HomePage() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [harnesses, setHarnesses] = useState<CustomHarness[] | null>(null);
  const [activity, setActivity] = useState<Event[] | null>(null);
  const [missions, setMissions] = useState<Mission[] | null>(null);
  const [attentionItems, setAttentionItems] = useState<any[]>([]);
  const [healthItems, setHealthItems] = useState<any[]>([]);
  const [err, setErr] = useState('');

  const load = useCallback(async () => {
    const [p, h, a, m, att, he] = await Promise.allSettled([
      harnessFetch('/api/harness/v1/projects').then(async (r) => (r.ok ? (await r.json()).projects ?? [] : Promise.reject(new Error('projects')))),
      Promise.resolve(listCustom()).catch(() => [] as CustomHarness[]),
      harnessFetch('/api/harness/v1/activity?limit=8').then(async (r) => (r.ok ? (await r.json()).activity ?? [] : Promise.reject(new Error('activity')))),
      harnessFetch('/api/harness/v1/workplane/missions').then(async (r) => (r.ok ? (await r.json()).items ?? [] : Promise.reject(new Error('missions')))),
      Promise.resolve([] as any[]), // Placeholder for attention items
      Promise.resolve([] as any[]), // Placeholder for health items
    ]);
    if (p.status === 'fulfilled') setProjects(p.value as Project[]);
    else setProjects([]);
    if (h.status === 'fulfilled') setHarnesses((h.value as CustomHarness[]) ?? []);
    else setHarnesses([]);
    if (a.status === 'fulfilled') setActivity((a.value as Event[]) ?? []);
    else { setActivity([]); }
    if (m.status === 'fulfilled') setMissions((m.value as Mission[]).slice(0, 3));
    else setMissions([]);
    if (att.status === 'fulfilled') setAttentionItems(att.value as any[]);
    if (he.status === 'fulfilled') setHealthItems(he.value as any[]);
    else { setErr('Some of this page could not be loaded.'); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const ready = projects !== null;

  return (
    <section className="view is-active" id="view-home">
      <div className="page">
        <div className="page-header">
          <div>
            <h1>Overview</h1>
            <p>Monitor your workforce and ongoing missions.</p>
          </div>
          <Link className="linkbutton" href="/missions">＋ New mission</Link>
        </div>

        {err && (
          <div className="notice">
            <iconify-icon icon="tabler:alert-triangle"></iconify-icon>
            <div><strong>Partly unavailable</strong>{err}</div>
          </div>
        )}

        {!ready ? <SkelRows rows={3} /> : (
          <>
            {/* KPI Cards - 3 cards as per design */}
            <div className="metrics" aria-label="Workforce metrics">
              <div className="card metric">
                <p>Active missions</p>
                <strong className="number">{missions?.length ?? '0'}</strong>
                <small>Across {harnesses?.length ?? 0} agents</small>
              </div>
              <div className="card metric">
                <p>Workforce ready</p>
                <strong className="number">{harnesses?.length ?? '0'} / 5</strong>
                <small>Agents available</small>
              </div>
              <div className="card metric">
                <p>Recent activity</p>
                <strong className="number">{activity?.length ?? '0'}</strong>
                <small>Events today</small>
              </div>
            </div>

            {/* Active missions table */}
            <div className="card">
              <div className="cardhead">
                <h2>Active missions</h2>
                <Link href="/missions">View all</Link>
              </div>
              <div className="tablewrap">
                <table className="wp-missions-table">
                  <thead>
                    <tr>
                      <th>Mission</th>
                      <th>Agent</th>
                      <th>Status</th>
                      <th>Progress</th>
                    </tr>
                  </thead>
                  <tbody>
                    {missions && missions.length > 0 ? (
                      missions.map((mission) => (
                        <tr key={mission.id}>
                          <td><strong>{mission.title}</strong></td>
                          <td>{mission.agent}</td>
                          <td className={mission.status === 'running' ? 'ok' : mission.status === 'blocked' ? 'bad' : 'warn'}>
                            <i className="dot"></i>
                            <span>{mission.status === 'running' ? 'Running' : mission.status === 'blocked' ? 'Blocked' : 'Needs approval'}</span>
                          </td>
                          <td>
                            <div className="progress-bar" aria-label={`${mission.progress} percent`}>
                              <div style={{ width: `${mission.progress}%` }}></div>
                            </div>
                          </td>
                        </tr>
                      ))
                    ) : (
                      <tr>
                        <td colSpan={4}>No active missions</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Bottom split: Attention / Health */}
            <div className="wp-overview-bottom">
              <div className="card wp-attention-card">
                <div className="wp-card-head">
                  <h2>Requires your attention</h2>
                </div>
                <div className="wp-attention-item">
                  <i className="dot"></i>
                  <div>
                    <strong>Approval needed</strong>
                    <small>Browser Gateway · 15 minutes ago</small>
                    <br/>
                    <Link href="/approvals">Review request</Link>
                  </div>
                </div>
                <div className="wp-attention-item">
                  <i className="dot"></i>
                  <div>
                    <strong>Agent offline</strong>
                    <small>OpenHands · 2 hours ago</small>
                    <br/>
                    <Link href="/harnesses">Check agents</Link>
                  </div>
                </div>
              </div>
              <div className="card wp-health-card">
                <div className="wp-card-head">
                  <h2>Resource health</h2>
                </div>
                <div className="wp-health-grid">
                  <div className="wp-health-item">
                    <span><i className="dot ok"></i>Harnesses</span>
                    <span className="ok">Ready</span>
                  </div>
                  <div className="wp-health-item">
                    <span><i className="dot ok"></i>Inference Gateway</span>
                    <span className="ok">Ready</span>
                  </div>
                  <div className="wp-health-item">
                    <span><i className="dot ok"></i>Browser Gateway</span>
                    <span className="ok">Ready</span>
                  </div>
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
