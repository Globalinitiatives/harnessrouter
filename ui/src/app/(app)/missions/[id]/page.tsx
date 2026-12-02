'use client';

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'next/navigation';
import { SkelRows } from '@/components/Skel';
import { harnessFetch } from '@/lib/hfetch';

type Task = { id: string; title: string; instruction: string; state: string; assignee_agent_id: string; dependencies: string[] };
type Evaluation = { outcome: string; authority: string; evaluated_at: number; evidence_refs: string[] };
type Commitment = { id: string; kind: string; metric: string; unit: string; comparator: string; threshold: string; evaluation_window: string; mandatory: boolean; evaluations: Evaluation[] };
type Msc = { version: number; profile: string; body: Record<string, unknown>; author_id: string; approved_by: string; created_at: number };
type Mission = { id: string; title: string; objective: string; workspace_id: string; agent_id: string; project_id: string; mode: string; autonomy_profile: string; lifecycle: string; activity_state: string; acceptance_state: string; active_msc_version: number; owner_id: string };
type Detail = { mission: Mission; msc_versions: Msc[]; tasks: Task[]; commitments: Commitment[]; acceptance_decisions: { state: string; authority: string; decided_at: number; rationale: string }[] };
const label = (value: string) => value.replace(/_/g, ' ').replace(/\b\w/g, (x) => x.toUpperCase());
const time = (seconds: number) => seconds ? new Date(seconds * 1000).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '';

export default function MissionDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params?.id || '';
  const [detail, setDetail] = useState<Detail | null>(null);
  const [missing, setMissing] = useState(false);
  const [err, setErr] = useState('');
  const [taskTitle, setTaskTitle] = useState('');
  const [instruction, setInstruction] = useState('');
  const [commitment, setCommitment] = useState({ kind: 'quality', metric: '', unit: '', comparator: '>=', threshold: '', evaluation_window: 'final' });
  const [busy, setBusy] = useState<'task' | 'commitment' | ''>('');

  const load = useCallback(async () => {
    if (!id) return;
    try {
      const response = await harnessFetch(`/api/harness/v1/workplane/missions/${encodeURIComponent(id)}`);
      if (response.status === 404) { setMissing(true); return; }
      if (!response.ok) throw new Error(await response.text());
      setDetail(await response.json()); setMissing(false);
    } catch (error) { setErr(error instanceof Error ? error.message : 'Mission details could not be loaded.'); }
  }, [id]);
  useEffect(() => { void load(); }, [load]);
  const activeMsc = useMemo(() => detail?.msc_versions.find((msc) => msc.version === detail.mission.active_msc_version) || detail?.msc_versions.at(-1), [detail]);

  const addTask = useCallback(async () => {
    if (!detail || !taskTitle.trim() || !instruction.trim() || busy) return;
    setBusy('task'); setErr('');
    try {
      const response = await harnessFetch(`/api/harness/v1/workplane/missions/${encodeURIComponent(detail.mission.id)}/tasks`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ title: taskTitle.trim(), instruction: instruction.trim() }) });
      if (!response.ok) throw new Error(await response.text());
      setTaskTitle(''); setInstruction(''); await load();
    } catch (error) { setErr(error instanceof Error ? error.message : 'The task could not be added.'); }
    finally { setBusy(''); }
  }, [busy, detail, instruction, load, taskTitle]);
  const addCommitment = useCallback(async () => {
    if (!detail || !commitment.metric.trim() || !commitment.unit.trim() || !commitment.threshold.trim() || busy) return;
    setBusy('commitment'); setErr('');
    try {
      const response = await harnessFetch(`/api/harness/v1/workplane/missions/${encodeURIComponent(detail.mission.id)}/commitments`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ ...commitment, metric: commitment.metric.trim(), unit: commitment.unit.trim(), threshold: commitment.threshold.trim(), mandatory: true }) });
      if (!response.ok) throw new Error(await response.text());
      setCommitment({ kind: 'quality', metric: '', unit: '', comparator: '>=', threshold: '', evaluation_window: 'final' }); await load();
    } catch (error) { setErr(error instanceof Error ? error.message : 'The commitment could not be added.'); }
    finally { setBusy(''); }
  }, [busy, commitment, detail, load]);

  if (missing) return <section className="view is-active" id="view-mission"><div className="page"><div className="page-header"><div><h1>Mission not available</h1><p>You may not have access, or this Mission no longer exists.</p></div><Link className="button" href="/missions">All Missions</Link></div></div></section>;
  if (!detail) return <section className="view is-active" id="view-mission"><div className="page"><div className="page-header"><div><span className="wp-eyebrow">Mission Control</span><h1>Loading Mission</h1></div></div>{err ? <div className="notice error"><div><strong>Could not load this Mission</strong>{err}</div></div> : <SkelRows rows={5} />}</div></section>;
  const { mission } = detail;
  return <section className="view is-active" id="view-mission"><div className="page">
    <div className="wp-mission-detail-head"><div><Link className="wp-back-link" href="/missions"><iconify-icon icon="tabler:arrow-left"></iconify-icon> Missions</Link><span className="wp-eyebrow">Mission Control</span><h1>{mission.title}</h1><p>{mission.objective}</p></div><div className="wp-mission-status"><span className={`wp-state wp-state--${mission.lifecycle}`}>{label(mission.lifecycle)}</span><span>Activity: <strong>{label(mission.activity_state)}</strong></span><span>Acceptance: <strong>{label(mission.acceptance_state)}</strong></span></div></div>
    {err && <div className="notice error"><iconify-icon icon="tabler:alert-triangle"></iconify-icon><div><strong>Something needs attention</strong>{err}</div></div>}
    <div className="wp-mission-facts"><div><span>Workspace</span><strong>{mission.workspace_id}</strong></div><div><span>Mission Agent</span><strong>{mission.agent_id}</strong></div><div><span>Operating mode</span><strong>{label(mission.mode)}</strong></div><div><span>Autonomy</span><strong>{label(mission.autonomy_profile)}</strong></div></div>

    <div className="wp-mission-layout"><main>
      <section className="wp-mission-panel"><div className="wp-panel-heading"><div><span className="wp-eyebrow">Success contract · v{mission.active_msc_version}</span><h2>What this Mission is accountable for</h2></div><span className="status neutral">{activeMsc?.profile || 'lightweight'}</span></div><p className="wp-contract-objective">{String(activeMsc?.body?.objective || mission.objective)}</p><div className="wp-contract-grid"><div><span>Scope</span><p>{Array.isArray(activeMsc?.body?.scope) && activeMsc!.body.scope.length ? (activeMsc!.body.scope as string[]).join(' · ') : 'To be defined in the Mission plan.'}</p></div><div><span>Deliverables</span><p>{Array.isArray(activeMsc?.body?.deliverables) && activeMsc!.body.deliverables.length ? (activeMsc!.body.deliverables as string[]).join(' · ') : 'To be defined before acceptance.'}</p></div></div><p className="wp-panel-note">The contract is versioned. This surface shows the approved baseline; governed revision controls follow the approval-policy package.</p></section>

      <section className="wp-mission-panel"><div className="wp-panel-heading"><div><span className="wp-eyebrow">Work plan</span><h2>Tasks directed by the Mission Agent</h2></div><span className="status neutral">{detail.tasks.length} planned</span></div><p className="wp-panel-intro">Tasks are the unit of work. Adding one plans work; it does not start an agent or reserve resources.</p><div className="wp-task-list">{detail.tasks.length ? detail.tasks.map((task, index) => <article key={task.id} className="wp-task"><span className="wp-task__index">{index + 1}</span><div><h3>{task.title}</h3><p>{task.instruction}</p><span className="wp-task__state">{label(task.state)}{task.assignee_agent_id ? ` · ${task.assignee_agent_id}` : ''}</span></div></article>) : <div className="wp-empty-inline">No tasks planned yet. Start by naming the first verifiable piece of work.</div>}</div><div className="wp-inline-form"><label htmlFor="task-title">New task</label><input id="task-title" value={taskTitle} onChange={(event) => setTaskTitle(event.target.value)} placeholder="e.g. Research priority customer segments" /><label htmlFor="task-instruction">Instructions</label><textarea id="task-instruction" rows={2} value={instruction} onChange={(event) => setInstruction(event.target.value)} placeholder="Give the Mission Agent a clear, bounded unit of work." /><button className="button" type="button" disabled={busy === 'task' || !taskTitle.trim() || !instruction.trim()} onClick={() => void addTask()}>{busy === 'task' ? 'Adding…' : 'Add task'}</button></div></section>

      <section className="wp-mission-panel"><div className="wp-panel-heading"><div><span className="wp-eyebrow">Commitments</span><h2>How success will be measured</h2></div><span className="status neutral">{detail.commitments.length} commitment{detail.commitments.length === 1 ? '' : 's'}</span></div><p className="wp-panel-intro">A commitment is independently evaluated against evidence; it is not a task checkbox.</p><div className="wp-commitment-list">{detail.commitments.length ? detail.commitments.map((item) => <article key={item.id} className="wp-commitment"><div><strong>{item.metric}</strong><span>{item.kind} · {item.mandatory ? 'required' : 'advisory'}</span></div><div className="wp-commitment__threshold">{item.comparator} {item.threshold} {item.unit}</div><div className="wp-commitment__evidence">{item.evaluations.length ? `${label(item.evaluations[0].outcome)} · reviewed ${time(item.evaluations[0].evaluated_at)}` : 'Awaiting evidence-based evaluation'}</div></article>) : <div className="wp-empty-inline">No commitments yet. Define at least one observable measure before calling a Mission successful.</div>}</div><div className="wp-commitment-form"><label htmlFor="commitment-metric">Measure</label><input id="commitment-metric" value={commitment.metric} onChange={(event) => setCommitment({ ...commitment, metric: event.target.value })} placeholder="e.g. Evidence coverage" /><div className="wp-form-grid"><div><label htmlFor="commitment-threshold">Target</label><input id="commitment-threshold" value={commitment.threshold} onChange={(event) => setCommitment({ ...commitment, threshold: event.target.value })} placeholder="95" /></div><div><label htmlFor="commitment-unit">Unit</label><input id="commitment-unit" value={commitment.unit} onChange={(event) => setCommitment({ ...commitment, unit: event.target.value })} placeholder="percent" /></div></div><div className="wp-mission-field"><span>Comparator</span><div className="wp-chip-row">{['>=', '<=', '='].map((value) => <button type="button" key={value} className={commitment.comparator === value ? 'is-selected' : ''} onClick={() => setCommitment({ ...commitment, comparator: value })}>{value}</button>)}</div></div><button className="button" type="button" disabled={busy === 'commitment' || !commitment.metric.trim() || !commitment.unit.trim() || !commitment.threshold.trim()} onClick={() => void addCommitment()}>{busy === 'commitment' ? 'Adding…' : 'Add commitment'}</button></div></section>
    </main><aside className="wp-mission-side"><section><span className="wp-eyebrow">Execution</span><h2>Not started</h2><p>Mission Control has recorded the intent and plan. It has not created a HarnessRouter session, provisioned a resource, or taken an external action.</p><div className="wp-side-lock"><iconify-icon icon="tabler:lock"></iconify-icon><span>Run controls appear with governed action reconciliation, resource policy, and live monitoring.</span></div></section><section><span className="wp-eyebrow">Acceptance</span><h2>{label(mission.acceptance_state)}</h2><p>{detail.acceptance_decisions.length ? detail.acceptance_decisions[0].rationale : 'No acceptance decision has been submitted.'}</p></section><section><span className="wp-eyebrow">Record</span><dl><div><dt>Owner</dt><dd>{mission.owner_id}</dd></div><div><dt>Contract versions</dt><dd>{detail.msc_versions.length}</dd></div><div><dt>Project</dt><dd>{mission.project_id || 'Not linked'}</dd></div></dl></section></aside></div>
  </div></section>;
}
