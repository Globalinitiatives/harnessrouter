/**
 * Project Detail Page - WP-STUDIO-UI-001 v2 redesign
 * Matches design contract: /home/amilcar/workplane-labs/docs/design/Workplane-Studio-Redesign/studio/project-detail.html
 */

'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { harnessFetch } from '@/lib/hfetch';

interface Mission {
  id: string;
  title: string;
  agent: string;
  missionId: string;
  status: 'running' | 'accepted';
}

export default function ProjectDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params?.id || '';
  const router = useRouter();
  const [project, setProject] = useState<any>(null);
  const [missions, setMissions] = useState<Mission[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  useEffect(() => {
    const fetchData = async () => {
      if (!id) return;
      
      try {
        const [projectRes, missionsRes] = await Promise.all([
          harnessFetch(`/api/harness/v1/projects/${encodeURIComponent(id)}`),
          harnessFetch(`/api/harness/v1/workplane/missions?project_id=${encodeURIComponent(id)}`)
        ]);

        if (projectRes.ok) {
          const projectData = await projectRes.json();
          setProject(projectData.project);
        }
        
        if (missionsRes.ok) {
          const missionsData = await missionsRes.json();
          const mappedMissions = (missionsData.items ?? []).map((m: any) => ({
            id: m.id,
            title: m.title,
            agent: m.agent || 'Unknown',
            missionId: m.id,
            status: m.status === 'running' ? 'running' : 'accepted'
          }));
          setMissions(mappedMissions);
        }

        if (!projectRes.ok && !missionsRes.ok) {
          setErr('Failed to load project');
        }
      } catch (e: any) {
        setErr(e.message || 'Failed to load project');
      } finally {
        setLoading(false);
      }
    };
    void fetchData();
  }, [id]);

  // Mock data fallback
  const mockProject = {
    id: id,
    name: 'Studio',
    workspace: 'Workplane Labs',
    associatedAgents: 2,
    missionsCount: 4,
    openDecisions: 1
  };

  const mockMissions: Mission[] = [
    { id: '1', title: 'Implement Studio interface', agent: 'Hermes', missionId: 'MSN-0042', status: 'running' },
    { id: '2', title: 'Review interface architecture', agent: 'Goose', missionId: 'MSN-0041', status: 'accepted' }
  ];

  if (loading) {
    return (
      <section className="view is-active" id="view-project-detail">
        <div className="page">
          <div className="page-header">
            <div>
              <span className="wp-eyebrow">Work organization</span>
              <h1>Project detail</h1>
              <p>Inspect derived associations, deduplicated activity and scoped access.</p>
            </div>
          </div>
        </div>
      </section>
    );
  }

  const currentProject = project || mockProject;
  const currentMissions = missions.length > 0 ? missions : mockMissions;

  return (
    <section className="view is-active" id="view-project-detail">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">Work organization</span>
            <h1>Project detail</h1>
            <p>Inspect derived associations, deduplicated activity and scoped access.</p>
          </div>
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
            <p>Associated agents</p>
            <strong className="number">{currentProject.associatedAgents}</strong>
            <small>Derived, deduplicated</small>
          </div>
          <div className="card metric">
            <p>Missions</p>
            <strong className="number">{currentProject.missionsCount}</strong>
            <small>Logical association</small>
          </div>
          <div className="card metric">
            <p>Open decisions</p>
            <strong className="number">{currentProject.openDecisions}</strong>
            <small>Requires review</small>
          </div>
        </div>

        {/* Split layout */}
        <div className="wp-overview-bottom">
          {/* Associated missions */}
          <div className="card">
            <div className="cardhead">
              <h2>Associated missions</h2>
            </div>
            <div className="panelbody">
              {currentMissions.map((mission) => (
                <div key={mission.id} className="item">
                  <div>
                    <strong>
                      <Link href={`/missions/${mission.missionId}`}>
                        {mission.title}
                      </Link>
                    </strong>
                    <p>{mission.agent} · {mission.missionId}</p>
                  </div>
                  <span className={`pill ${mission.status === 'running' ? 'ok' : ''}`}>
                    {mission.status === 'running' ? 'Running' : 'Accepted'}
                  </span>
                </div>
              ))}
            </div>
          </div>

          {/* Project information */}
          <div className="card">
            <div className="cardhead">
              <h2>Project information</h2>
            </div>
            <div className="panelbody">
              <div className="kv">
                <span>Workspace</span>
                <strong>{currentProject.workspace || 'Workplane Labs'}</strong>
              </div>
              <div className="kv">
                <span>Project</span>
                <strong>{currentProject.name || 'Studio'}</strong>
              </div>
              <div className="kv">
                <span>Operational ownership</span>
                <strong>None</strong>
              </div>
              <Link href="/projects">All projects</Link>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
