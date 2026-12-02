/**
 * Mission Detail (Command Center) - WP-STUDIO-UI-001 v2 redesign
 * Matches design contract: /home/amilcar/workplane-labs/docs/design/Workplane-Studio-Redesign/studio/mission-command-center.html
 */

'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { harnessFetch } from '@/lib/hfetch';

interface Mission {
  id: string;
  title: string;
  objective: string;
  agent: string;
  status: 'running' | 'paused' | 'blocked';
  statusLabel: string;
  missionId: string;
  updatedAt: string;
}

interface Task {
  id: string;
  title: string;
  state: string;
  status: 'done' | 'active' | 'pending';
}

export default function MissionDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params?.id || '';
  const router = useRouter();
  const [mission, setMission] = useState<Mission | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');
  const [activeTab, setActiveTab] = useState('command-center');

  useEffect(() => {
    const fetchData = async () => {
      if (!id) return;
      
      try {
        const [missionRes, tasksRes] = await Promise.all([
          harnessFetch(`/api/harness/v1/workplane/missions/${encodeURIComponent(id)}`),
          harnessFetch(`/api/harness/v1/workplane/missions/${encodeURIComponent(id)}/tasks`)
        ]);

        if (missionRes.ok) {
          const data = await missionRes.json();
          const missionData = data.mission || data;
          setMission({
            id: missionData.id,
            title: missionData.title,
            objective: missionData.objective || '',
            agent: missionData.agent || missionData.agent_id || 'Unknown',
            status: missionData.status || missionData.lifecycle || 'running',
            statusLabel: missionData.status || missionData.lifecycle || 'Running',
            missionId: missionData.id,
            updatedAt: missionData.updated_at ? new Date(missionData.updated_at * 1000).toLocaleTimeString() : '—'
          });
        }

        if (tasksRes.ok) {
          const data = await tasksRes.json();
          const mappedTasks = (data.tasks ?? []).map((t: any) => ({
            id: t.id,
            title: t.title,
            state: t.state || 'pending',
            status: t.state === 'done' ? 'done' : t.state === 'active' ? 'active' : 'pending'
          }));
          setTasks(mappedTasks);
        }

        if (!missionRes.ok && !tasksRes.ok) {
          setErr('Failed to load mission');
        }
      } catch (e: any) {
        setErr(e.message || 'Failed to load mission');
      } finally {
        setLoading(false);
      }
    };
    void fetchData();
  }, [id]);

  // Mock data fallback
  const mockMission: Mission = {
    id: id,
    title: 'Implement Studio interface',
    objective: 'Implement the approved UI/UX contract. Preserve existing capabilities and pass acceptance gates.',
    agent: 'Hermes',
    status: 'running',
    statusLabel: 'Running',
    missionId: 'MSN-0042',
    updatedAt: '19:46'
  };

  const mockTasks: Task[] = [
    { id: '1', title: 'Audit routes', state: 'done', status: 'done' },
    { id: '2', title: 'Implement interface', state: 'active', status: 'active' },
    { id: '3', title: 'Visual validation', state: 'pending', status: 'pending' },
    { id: '4', title: 'Acceptance tests', state: 'pending', status: 'pending' }
  ];

  const currentMission = mission || mockMission;
  const currentTasks = tasks.length > 0 ? tasks : mockTasks;

  if (loading) {
    return (
      <section className="view is-active" id="view-mission">
        <div className="page">
          <div className="page-header">
            <div>
              <span className="wp-eyebrow">Mission Control</span>
              <h1>Loading Mission</h1>
            </div>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="view is-active" id="view-mission">
      <div className="page">
        {/* Top bar */}
        <header className="mission-top">
          <button aria-label="Toggle navigation" className="mobile-menu">☰</button>
          <span>
            <Link href="/overview">Workplane Labs</Link> / Agents / {currentMission.agent} / Missions
          </span>
        </header>

        <section className="mission-heading">
          <div>
            <h1>{currentMission.title}</h1>
            <span className="status">
              <i className="dot"></i>{currentMission.statusLabel}
            </span>
            <p>{currentMission.missionId} · {currentMission.agent} · Project: Studio</p>
          </div>
          <div className="mission-actions">
            <button className="wp-btn-pause">II Pause</button>
            <button className="wp-btn-cancel">Cancel</button>
          </div>
        </section>

        {/* Tabs */}
        <nav className="mission-tabs">
          <a className={activeTab === 'command-center' ? 'active' : ''} onClick={() => setActiveTab('command-center')}>
            Command center
          </a>
          <a className={activeTab === 'tasks' ? '' : ''} onClick={() => setActiveTab('tasks')}>
            Tasks
          </a>
          <a className={activeTab === 'executions' ? '' : ''} onClick={() => setActiveTab('executions')}>
            Executions
          </a>
          <a className={activeTab === 'deliverables' ? '' : ''} onClick={() => setActiveTab('deliverables')}>
            Deliverables
          </a>
          <a className={activeTab === 'success-contract' ? '' : ''} onClick={() => setActiveTab('success-contract')}>
            Success contract
          </a>
          <a className={activeTab === 'qos' ? '' : ''} onClick={() => setActiveTab('qos')}>
            QoS
          </a>
          <a className={activeTab === 'resources' ? '' : ''} onClick={() => setActiveTab('resources')}>
            Resources
          </a>
          <a className={activeTab === 'history' ? '' : ''} onClick={() => setActiveTab('history')}>
            History
          </a>
          <a className={activeTab === 'settings' ? '' : ''} onClick={() => setActiveTab('settings')}>
            Settings
          </a>
        </nav>

        {/* Mission command center layout */}
        <div className="mission-command">
          {/* Left column - 2.1:1 ratio */}
          <div className="mission-stack">
            <section className="card objective">
              <div className="mission-eyebrow">MISSION OBJECTIVE</div>
              <strong>{currentMission.objective || 'Implement the approved UI/UX contract.'}</strong>
              <p>Preserve existing capabilities and pass acceptance gates.</p>
              <Link href={`/missions/${currentMission.id}/success-contract`}>View success contract v1.0</Link>
            </section>

            <section className="card">
              <div className="cardhead">
                <h2>Mission activity</h2>
                <small className="ok"><i className="dot"></i>Connected</small>
              </div>
              <div className="timeline">
                <div className="event">
                  <time>19:42</time>
                  <strong>Route audit completed</strong>
                  <p>12 existing routes inventoried</p>
                </div>
                <div className="event">
                  <time>19:44</time>
                  <strong>Implementing application shell</strong>
                  <p>Updated shared navigation components</p>
                </div>
                <div className="event">
                  <time>19:46</time>
                  <strong>Visual validation</strong>
                  <p>Preparing responsive test fixtures</p>
                </div>
              </div>
              <div className="mission-composer">
                <textarea aria-label="Mission instruction" placeholder="Send an instruction to the Mission Agent..."></textarea>
                <footer>
                  <a href="#">＋ Attach context</a>
                  <button className="button primary">Send</button>
                </footer>
              </div>
            </section>
          </div>

          {/* Right column - fixed width */}
          <div className="mission-stack">
            <section className="card">
              <div className="cardhead">
                <h2>Task progress</h2>
              </div>
              <div className="panelbody">
                {currentTasks.map((task) => (
                  <div key={task.id} className="task">
                    <b className={task.status === 'done' ? 'ok' : task.status === 'active' ? '' : 'muted'}>
                      {task.status === 'done' ? '✓' : task.status === 'active' ? '◉' : '○'}
                    </b>
                    {task.title}
                  </div>
                ))}
              </div>
            </section>

            <section className="card">
              <div className="cardhead">
                <h2>Quality of Service</h2>
              </div>
              <div className="panelbody">
                <p className="ok"><i className="dot"></i>Progress evidence available</p>
                <p className="warn"><i className="dot"></i>Validation pending</p>
                <Link href={`/missions/${currentMission.id}/qos`}>Inspect QoS evidence</Link>
              </div>
            </section>

            <section className="card">
              <div className="cardhead">
                <h2>Execution context</h2>
              </div>
              <div className="panelbody">
                <p>Harness: {currentMission.agent}</p>
                <Link href={`/missions/${currentMission.id}/executions`}>Inspect runtime attempt</Link>
              </div>
            </section>
          </div>
        </div>
      </div>
    </section>
  );
}
