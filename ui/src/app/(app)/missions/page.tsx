'use client';

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { SkelRows } from '@/components/Skel';
import { harnessFetch } from '@/lib/hfetch';
import { listCustom, OOB } from '@/lib/harness';
import { useWorkspace } from '@/lib/workspace';

type Mission = {
  id: string; title: string; objective: string; agent_id: string; workspace_id: string;
  mode: string; autonomy_profile: string; lifecycle: string; activity_state: string;
  acceptance_state: string; updated_at: number;
};
type AgentChoice = { id: string; name: string; detail: string };
const modes = [
  ['interactive', 'Interactive', 'A human directs each step.'],
  ['objective', 'Objective', 'The Mission works toward a defined outcome.'],
  ['scheduled', 'Scheduled', 'Runs on an agreed schedule.'],
  ['continuous', 'Continuous', 'Maintains an ongoing operating responsibility.'],
  ['event', 'Event-driven', 'Responds to a defined business event.'],
] as const;
const autonomy = [['advisory', 'Advisory'], ['supervised', 'Supervised'], ['bounded', 'Bounded'], ['delegated', 'Delegated']] as const;

const label = (value: string) => value.replace(/_/g, ' ').replace(/\b\w/g, (x) => x.toUpperCase());
const date = (seconds: number) => seconds ? new Date(seconds * 1000).toLocaleDateString(undefined, { dateStyle: 'medium' }) : '';

export default function MissionsPage() {
  const router = useRouter();
  const { current, loading: workspacesLoading } = useWorkspace();
  const [missions, setMissions] = useState<Mission[] | null>(null);
  const [agents, setAgents] = useState<AgentChoice[]>([]);
  const [agentId, setAgentId] = useState('');
  const [title, setTitle] = useState('');
  const [objective, setObjective] = useState('');
  const [mode, setMode] = useState<(typeof modes)[number][0]>('objective');
  const [profile, setProfile] = useState<(typeof autonomy)[number][0]>('supervised');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const reload = useCallback(async () => {
    try {
      const response = await harnessFetch('/api/harness/v1/workplane/missions');
      if (!response.ok) throw new Error(await response.text());
      setMissions((await response.json()).missions ?? []);
    } catch (error) {
      setErr(error instanceof Error ? error.message : 'Missions could not be loaded.');
      setMissions([]);
    }
  }, []);

  useEffect(() => { void reload(); }, [reload]);
  useEffect(() => {
    let live = true;
    void listCustom().then((custom) => {
      if (!live) return;
      const choices = [...OOB.map((agent) => ({ id: agent.id, name: agent.name, detail: 'Foundation agent' })),
        ...custom.map((agent) => ({ id: agent.id, name: agent.name || agent.id, detail: agent.baseLabel || 'Configured agent' }))];
      setAgents(choices);
      setAgentId((selected) => selected || choices[0]?.id || '');
    }).catch(() => { if (live) setAgents([]); });
    return () => { live = false; };
  }, []);

  const selectedAgent = useMemo(() => agents.find((agent) => agent.id === agentId), [agents, agentId]);
  const canCreate = !!title.trim() && !!objective.trim() && !!agentId && !!current.id && !busy;
  const create = useCallback(async () => {
    if (!canCreate) return;
    setBusy(true); setErr('');
    try {
      const response = await harnessFetch('/api/harness/v1/workplane/missions', {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ workspace_id: current.id, agent_id: agentId, title: title.trim(),
          objective: objective.trim(), mode, autonomy_profile: profile }),
      });
      if (!response.ok) throw new Error(await response.text());
      const mission = (await response.json()).mission as Mission;
      router.push(`/missions/${encodeURIComponent(mission.id)}`);
    } catch (error) {
      setErr(error instanceof Error ? error.message : 'The Mission could not be created.');
    } finally { setBusy(false); }
  }, [agentId, canCreate, current.id, mode, objective, profile, router, title]);

  return <section className="view is-active" id="view-missions"><div className="page">
    <div className="page-header wp-missions-header"><div>
      <span className="wp-eyebrow">Autonomous workforce</span><h1>Missions</h1>
      <p>Define a measurable outcome, appoint a Mission Agent, and keep the work, its success contract, and its evidence in one accountable record.</p>
    </div>{missions && <span className="status neutral">{missions.length} Mission{missions.length === 1 ? '' : 's'}</span>}</div>
    {err && <div className="notice error"><iconify-icon icon="tabler:alert-triangle"></iconify-icon><div><strong>Something needs attention</strong>{err}</div></div>}

    <section className="wp-mission-create" aria-labelledby="new-mission-title">
      <div className="wp-mission-create__intro"><span className="wp-eyebrow">New Mission</span><h2 id="new-mission-title">Frame the work before it runs</h2><p>A Mission is not a chat or a runtime session. It is the durable agreement for a workforce outcome.</p>
        <div className="wp-mission-workspace"><iconify-icon icon="tabler:building-community"></iconify-icon><span>Workspace</span><strong>{workspacesLoading ? 'Resolving…' : current.name || 'Choose a workspace'}</strong></div>
      </div>
      <div className="wp-mission-create__form">
        <label htmlFor="mission-title">Mission name</label><input id="mission-title" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="e.g. Prepare the Q2 market entry brief" />
        <label htmlFor="mission-objective">Business objective</label><textarea id="mission-objective" value={objective} onChange={(event) => setObjective(event.target.value)} rows={3} placeholder="What must be true when this Mission succeeds?" />
        <div className="wp-mission-field"><span>Operating mode</span><div className="wp-choice-grid">{modes.map(([id, name, description]) => <button type="button" key={id} className={mode === id ? 'is-selected' : ''} onClick={() => setMode(id)}><strong>{name}</strong><small>{description}</small></button>)}</div></div>
        <div className="wp-mission-field"><span>Autonomy boundary</span><div className="wp-chip-row">{autonomy.map(([id, name]) => <button type="button" key={id} className={profile === id ? 'is-selected' : ''} onClick={() => setProfile(id)}>{name}</button>)}</div></div>
        <div className="wp-mission-field"><span>Mission Agent</span><details className="wp-rich-picker"><summary><span>{selectedAgent?.name || 'Choose an agent'}</span><small>{selectedAgent?.detail || 'Available agents are scoped to you'}</small><iconify-icon icon="tabler:chevron-down"></iconify-icon></summary><div className="wp-rich-picker__menu">{agents.length ? agents.map((agent) => <button type="button" key={agent.id} className={agent.id === agentId ? 'is-selected' : ''} onClick={() => setAgentId(agent.id)}><strong>{agent.name}</strong><span>{agent.detail}</span></button>) : <span>No accessible agents are available.</span>}</div></details></div>
        <div className="wp-mission-create__actions"><button className="button primary" type="button" disabled={!canCreate} onClick={() => void create()}>{busy ? 'Creating Mission…' : 'Create Mission'}</button><span>The Mission starts as a draft. Running and provisioning controls are introduced only when their governed execution package is ready.</span></div>
      </div>
    </section>

    {!missions ? <SkelRows rows={3} /> : missions.length === 0 ? <div className="notice"><iconify-icon icon="tabler:target-arrow"></iconify-icon><div><strong>No Missions yet</strong>Create one from a clear objective, then define its work plan and measurable commitments.</div></div> : <div className="wp-mission-list">{missions.map((mission) => <Link href={`/missions/${mission.id}`} key={mission.id} className="wp-mission-card"><div className="wp-mission-card__top"><span className={`wp-state wp-state--${mission.lifecycle}`}>{label(mission.lifecycle)}</span><span>{date(mission.updated_at)}</span></div><h2>{mission.title}</h2><p>{mission.objective}</p><div className="wp-mission-card__meta"><span><iconify-icon icon="tabler:route"></iconify-icon>{label(mission.mode)}</span><span><iconify-icon icon="tabler:cpu"></iconify-icon>{mission.agent_id}</span><span><iconify-icon icon="tabler:circle-check"></iconify-icon>{label(mission.acceptance_state)}</span></div></Link>)}</div>}
  </div></section>;
}
