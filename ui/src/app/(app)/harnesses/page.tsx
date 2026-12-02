'use client';
// Agent harnesses: the one page for the product's core object (the v2 design, 终版).
//
// Three panes. The nav. A harness panel: search across harnesses and tasks, a Dashboard row
// (the index of every harness), and each harness with its own task list, a New task and a
// settings control. A main area that is one of: a task (its conversation and trace), the
// harness index, or a harness's settings. Tasks are not a separate page any more: a task
// belongs to its harness, and it opens where the harness is.
//
// The URL is the state: ?h= names the harness, ?sid= the task, ?view=index|settings the view.
// Old /tasks and /harnesses/[id] links redirect here with the same names.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { SkelListItems } from '@/components/Skel';
import { HarnessLogo } from '@/components/HarnessLogo';
import { CopyId } from '@/components/CopyId';
import { ConfigChat, ShareModal, type ConvTotals } from '@/components/TaskChat';
import { HarnessSettings } from '@/components/HarnessSettings';
import { OOB, oobById, oobDefaultModel, oobModels, useModelCatalog, createCustom, listCustom, deleteSession, getHarnessPlugs,
         cloneCustom, cloneFromOob, renameSession, type CustomHarness } from '@/lib/harness';
import { useConvState, usePaneState, setPaneState, getPaneState } from '@/lib/conversation';
import { fetchHarnessRows, groupByHarness, timeAgo, p95Of, avgCreditsOf, RUNNING, TERMINAL_OK, TERMINAL_BAD,
         type HarnessRow, type TraceCard, fetchHarnessTasks, sortByActivity } from '@/lib/revamp-data';
import { track } from '@/lib/analytics';
import { getCurrentWorkspaceRef } from '@/lib/workspace';
import { SELF_HOSTED } from '@/lib/edition';
import { useInstancePermissions } from '@/lib/use-instance-permissions';
import { useEscape } from '@/lib/useEscape';
import { getConvState, type UserMsg } from '@/lib/conversation';

type View = 'index' | 'chat' | 'settings';
type TaskState = 'done' | 'running' | 'failed' | 'cancelled' | 'incomplete';

const INCOMPLETE = new Set(['incomplete', 'max_turns', 'timeout', 'interrupted']);
function taskState(status?: string): TaskState {
  const s = status || '';
  if (TERMINAL_OK.has(s)) return 'done';
  if (RUNNING.has(s)) return 'running';
  if (TERMINAL_BAD.has(s)) return 'failed';
  if (s === 'cancelled') return 'cancelled';
  if (INCOMPLETE.has(s)) return 'incomplete';
  // a card the server has written but not yet given a status is a live task, not a stopped one;
  // the pill flashed "incomplete" in that gap
  return 'running';
}

/** A harness's loaded tasks: the pages read so far, the cursor for the next, and whether one is in flight. */
interface TaskSlice { list: TraceCard[]; cursor: string; pages: number; loading: boolean }

/** "4.2s" under a minute, "1m 12s" past it. */
function fmtLatency(s: number): string {
  if (s < 60) return `${s < 10 ? s.toFixed(1) : Math.round(s)}s`;
  const m = Math.floor(s / 60);
  return `${m}m ${Math.round(s - m * 60)}s`;
}

/** "Codex · gpt-5.4" for a row, from the same fields the old list read. */
function runtimeOf(r: HarnessRow): { baseId: string; name: string; model: string } {
  if (r.kind === 'builtin') {
    const o = oobById(r.id);
    return { baseId: r.id, name: o?.name || r.name, model: oobDefaultModel(o) || '' };
  }
  const [rawBase, rawModel] = r.runtime.split(' · ');
  const o = OOB.find((x) => x.id === rawBase || x.name === rawBase || x.id === rawBase?.toLowerCase().replace(/\s+/g, '-'));
  return { baseId: o?.id || '', name: o?.name || rawBase || '—', model: rawModel === 'backend default' ? '' : (rawModel || '') };
}

export default function HarnessesPage() {
  const router = useRouter();
  const params = useSearchParams();
  useModelCatalog();
  const h = params.get('h') || '';
  const sid = params.get('sid') || '';
  const view: View = params.get('view') === 'settings' && h ? 'settings' : (h && params.get('view') !== 'index') ? 'chat' : 'index';

  const [custom, setCustom] = useState<CustomHarness[]>([]);
  const [rows, setRows] = useState<HarnessRow[] | null>(null);
  // the two groups of the tree, yours first and the system's below; collapse is a per-viewer convenience
  const [groupsOpen, setGroupsOpen] = useState<{ yours: boolean; system: boolean }>(() => {
    try { const v = typeof window !== 'undefined' ? window.localStorage.getItem('hx.groups') : null; if (v) return JSON.parse(v); } catch { /* fresh */ }
    return { yours: true, system: true };
  });
  const toggleGroup = (g: 'yours' | 'system') => setGroupsOpen((prev) => {
    const next = { ...prev, [g]: !prev[g] };
    try { window.localStorage.setItem('hx.groups', JSON.stringify(next)); } catch { /* private mode */ }
    return next;
  });
  // The system group is a permission, not a layout choice: `view_sys_agents` decides whether
  // the section exists for this viewer at all. The gateway answers, because a console that
  // decided this locally would be a second authorization source — the exact failure this
  // project has already shipped twice. `answered` gates the reveal so the section is never
  // briefly shown and then withdrawn, which would read as a rendering fault.
  const wpInstance = useInstancePermissions();
  const mayViewSysAgents = wpInstance.answered && wpInstance.may('view_sys_agents');
  // The Runtime column (which backend and model an agent runs on) is administrator-only.
  // It is not cosmetic: the backend and model name an agent's execution target, which is
  // exactly the detail an ordinary member of a shared instance has no business reading off
  // a table listing other people's agents.
  //
  // The flag comes from the gateway's own `administrator` answer on the same
  // /permissions/self response the tree already reads -- no second request, and no local
  // role check that could disagree with it. `answered` is required so the column is not
  // shown and then withdrawn a moment later, which reads as a rendering fault.
  //
  // Removing the column is a CSS change as well as a markup one: the table is a fixed
  // 10-track grid, and dropping a cell without its track would shift every column after it
  // one place left under the wrong heading. See `hx-no-rt` in v2.css.
  const showRuntime = wpInstance.answered && !!wpInstance.permissions?.administrator;
  // Cloning, per group. `clone_agents` covers copying one of your OWN agents; `clone_sys_agents`
  // covers forking a SYSTEM harness, which is shared product surface and so a separate grant.
  // Same fail-closed posture as everything else read from this answer: until the gateway has
  // answered, neither `+` is offered, and a permission that resolves false hides the button
  // rather than showing one that would be refused on click.
  const mayCloneAgents = wpInstance.answered && wpInstance.may('clone_agents');
  const mayCloneSysAgents = wpInstance.answered && wpInstance.may('clone_sys_agents');
  // Whether this person may choose the model a task runs on. Read from the same gateway answer
  // as everything else on this page, and passed down to the composer rather than fetched there:
  // one read, one answer, one place that can disagree with itself.
  const maySelectLlm = wpInstance.answered && wpInstance.may('can_select_llm');
  // Which group's clone modal is open, or null. One piece of state rather than two booleans,
  // because the two modals are the same component and only one can be open at a time.
  const [cloning, setCloning] = useState<'yours' | 'system' | null>(null);
  const [cards, setCards] = useState<TraceCard[]>([]);
  const [q, setQ] = useState('');
  // One harness is expanded at a time (an accordion), so the task refresh has one folder to keep
  // current and the panel never becomes a wall of every harness's tasks.
  const [open, setOpen] = useState<string | null>(h || null);
  // Each expanded harness lists ITS OWN tasks, paged 50 at a time from that harness's index with
  // "Load more" at the foot of the folder. The org-wide window (`cards`) is the newest 200
  // sessions across the workspace; in a busy org that is a few days, and every harness whose
  // last task is older would read "No tasks yet".
  const [perHarness, setPerHarness] = useState<Record<string, TaskSlice>>({});
  const [tick, setTick] = useState(0);
  const loadTasks = useCallback(async (id: string, cursor = '') => {
    setPerHarness((p) => ({ ...p, [id]: { list: p[id]?.list ?? [], cursor: p[id]?.cursor ?? '', pages: p[id]?.pages ?? 0, loading: true } }));
    const { sessions, cursor: next } = await fetchHarnessTasks(id, cursor);
    setPerHarness((p) => {
      const prev = p[id] ?? { list: [], cursor: '', pages: 0, loading: false };
      const seen = new Set(sessions.map((c) => c.session_id));
      // A refresh re-reads the first page and keeps the deeper pages already loaded; a
      // "Load more" appends. Either way one entry per session, most recent activity first.
      const list = sortByActivity(cursor ? [...prev.list, ...sessions.filter((c) => !prev.list.some((x) => x.session_id === c.session_id))]
                                        : [...sessions, ...prev.list.filter((c) => !seen.has(c.session_id))]);
      return { ...p, [id]: { list, cursor: cursor || prev.pages <= 1 ? next : prev.cursor, pages: cursor ? prev.pages + 1 : Math.max(prev.pages, 1), loading: false } };
    });
  }, []);
  const [adding, setAdding] = useState(false);
  const [sharing, setSharing] = useState(false);
  // WHICH account is signed in, so "Your Agents" can mean the signed-in user's own harnesses
  // rather than every non-builtin harness the gateway's list let through. The gateway stamps
  // a harness's owner as the CALLER's principal, which under Workplane is the box credential
  // (`local@localhost`), not the account — so the identity to compare against is the signed
  // `who` claim that /api/selfhost/session reports, never getSession()'s constant principal.
  //
  // '' until the fetch answers, and the filter below treats '' as "identity unknown": it then
  // keeps rows that carry any owner at all rather than hiding everything on an unanswered
  // question. A page that flashes empty and refills is worse than one that waits.
  const [me, setMe] = useState('');
  useEffect(() => {
    let alive = true;
    if (!SELF_HOSTED) return;
    fetch('/api/selfhost/session')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (alive && d?.user) setMe(String(d.user)); })
      .catch(() => { /* identity unknown: the filter falls back to "any owner" */ });
    return () => { alive = false; };
  }, []);
  // The Browser control: there whenever this harness includes the browser plugin, its dot alive
  // with the shown task's browser, opening the pane with or without a browser in it.
  const [hasBrowser, setHasBrowser] = useState(false);
  useEffect(() => {
    let alive = true; setHasBrowser(false);
    if (!h) return;
    getHarnessPlugs(h).then((r) => { if (alive) setHasBrowser(!!r && r.enabled !== false && (r.plugs || []).includes('browser')); }).catch(() => {});
    return () => { alive = false; };
  }, [h]);
  const taskBrowser = useConvState(sid || '').browser;
  const pane = usePaneState(h);
  const toggleBrowserPane = () => {
    const open = !pane.open;
    const dismissed = !open && sid && taskBrowser?.open ? { ...getPaneState(h).dismissed, [sid]: taskBrowser.epoch } : getPaneState(h).dismissed;
    setPaneState(h, { open, dismissed, ...(open ? {} : { mode: 'docked' as const }) });
  };
  const [totals, setTotals] = useState<ConvTotals | null>(null);
  // A task about to be deleted: its id, title, and harness, for the confirm and the refresh after.
  const [confirmDel, setConfirmDel] = useState<{ sid: string; title: string; hid: string } | null>(null);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => { setTotals(null); }, [sid]);
  // Narrow screens (CSS <=820px) alternate between the panel and the main area, as Tasks did.
  const [mobileDetail, setMobileDetail] = useState(false);
  useEffect(() => { if (h || view === 'index') setMobileDetail(!!h || params.get('view') === 'index'); }, [h, view]); // eslint-disable-line react-hooks/exhaustive-deps

  const reloadCustom = useCallback(() => { void listCustom().then(setCustom).catch(() => setCustom([])); }, []);
  const refresh = useCallback(() => {
    void fetchHarnessRows().then(({ rows: r, all }) => { setRows(r); setCards(all); }).catch(() => setRows((prev) => prev || []));
    setTick((t) => t + 1);
  }, []);
  useEffect(() => { if (open) void loadTasks(open); }, [open, tick, loadTasks]);
  useEffect(() => { reloadCustom(); refresh(); }, [reloadCustom, refresh]);
  // A running task keeps the panel fresh; an idle page does not poll.
  const anyRunning = cards.some((c) => RUNNING.has(c.status || ''));
  useEffect(() => {
    if (!anyRunning) return;
    const iv = setInterval(refresh, 15000);
    return () => clearInterval(iv);
  }, [anyRunning, refresh]);
  // The selected harness's own tasks stay open in the panel.
  useEffect(() => { if (h) setOpen(h); }, [h]);

  const byHarness = useMemo(() => groupByHarness(cards), [cards]);
  const tasksOf = useCallback((id: string) => perHarness[id]?.list ?? byHarness.get(id) ?? [], [perHarness, byHarness]);
  const oob = oobById(h);
  const ch = oob ? null : (custom.find((c) => c.id === h) || null);
  const harnessName = oob?.name || ch?.name || '';
  const row = (rows || []).find((r) => r.id === h) || null;
  const card = sid ? cards.find((c) => c.session_id === sid) || Object.values(perHarness).flatMap((s) => s.list).find((c) => c.session_id === sid) || null : null;
  // A session that was born in this tab has a conversation before it has an index record: its
  // first message is the title until the record lands.
  const liveFirst = sid && !card
    ? ((getConvState(sid)?.msgs || []).find((m) => m.role === 'user') as UserMsg | undefined)?.text?.split('\n')[0].slice(0, 120) || ''
    : '';

  const go = useCallback((next: { h?: string; sid?: string; view?: 'index' | 'settings' }, replace = false) => {
    const p = new URLSearchParams();
    if (next.h) p.set('h', next.h);
    if (next.sid) p.set('sid', next.sid);
    if (next.view) p.set('view', next.view);
    const url = `/harnesses${p.toString() ? `?${p.toString()}` : ''}`;
    if (replace) router.replace(url); else router.push(url);
  }, [router]);

  // ── the panel: harnesses with their tasks, filtered by one search ──
  const needle = q.trim().toLowerCase();
  const panel = useMemo(() => (rows || [])
    // `view_sys_agents` is applied HERE rather than only on the group heading, because
    // `panel` is what both groups read and what the count and the search filter see.
    // Hiding just the heading would leave the sixteen built-ins reachable through search,
    // which is not a permission -- it is a heading that is missing.
    //
    // The gateway cannot answer this for us and the reason is structural, not an oversight:
    // the built-ins come from the console's own `OOB` catalog in revamp-data.ts, not from
    // /api/harness/v1/harnesses. They are not vertex records at all -- a by-id read of
    // `codex` 404s before any Workplane code runs -- so there is no gateway list to filter
    // and no record to gate. The permission is still the gateway's (it is catalogued,
    // grantable and instance-scoped); only the ENFORCEMENT point is here, because this is
    // where the rows exist.
    .filter((r) => r.kind !== 'builtin' || mayViewSysAgents)
    .map((r) => {
    const tasks = tasksOf(r.id);
    const shownTasks = needle ? tasks.filter((c) => (c.title || '').toLowerCase().includes(needle)) : tasks;
    const nameHit = !needle || r.name.toLowerCase().includes(needle);
    const slice = perHarness[r.id];
    return { r, tasks: shownTasks, loaded: (slice?.pages ?? 0) > 0, more: !needle && !!slice?.cursor, loading: !!slice?.loading, visible: nameHit || shownTasks.length > 0 };
  }).filter((x) => x.visible), [rows, tasksOf, perHarness, needle, mayViewSysAgents]);

  // ── the header ──
  const rt = row ? runtimeOf(row) : null;
  // The breadcrumb's second segment is the runtime -- `SamsOwnAgent / Codex · gpt-5.4`, which
  // names the agent's backend and model. That is the same information the index table's Runtime
  // column carries and which `showRuntime` already withholds from non-administrators, so it is
  // gated by the same flag rather than a second rule that could disagree with the first.
  //
  // Dropping the SEGMENT rather than the whole breadcrumb: `crumb[0]` is the agent's name,
  // which the caller already sees in the tree and in the title below, and losing that would
  // leave the header with no context about which agent is open.
  const crumb = view === 'index' ? ['Agent harnesses', 'reusable agents']
    : [harnessName || '…', showRuntime && rt ? [rt.name, rt.model].filter(Boolean).join(' · ') : ''];
  // The name the person gave this task, if they renamed it in this tab. Not a second source of
  // truth: it only covers the window between the rename landing and the refreshed card arriving,
  // so the heading never flips back to the old prompt excerpt for a moment and then forward.
  const [titleOverride, setTitleOverride] = useState<string | null>(null);
  const title = view === 'index' ? 'Agent harnesses' : view === 'settings' ? harnessName
    : titleOverride || card?.title || liveFirst || (sid ? 'Task' : 'New task');
  const pill = view === 'index' ? 'workspace' : view === 'settings' ? 'harness settings' : (sid ? taskState(card?.status) : 'draft');

  // A rename belongs to the task it was made on. Without this, renaming task A and then
  // opening task B shows A's new name on B's heading until B's own card arrives — a name the
  // person never gave B. Cleared on every task change, not just on rename.
  useEffect(() => { setTitleOverride(null); }, [sid]);
  const openIndex = () => { setMobileDetail(true); go({ view: 'index' }); };
  const openTask = (hid: string, s: string) => { setMobileDetail(true); go({ h: hid, sid: s }); };
  const openNew = (hid: string) => {
    setMobileDetail(true);
    // already on this harness's fresh draft: there is nowhere to go, so put the caret back in the box
    if (hid === h && !sid && view === 'chat') { (document.querySelector('.wbx-conv-main .wbx-composer textarea') as HTMLTextAreaElement | null)?.focus(); return; }
    go({ h: hid });
  };
  const openSettings = (hid: string) => { setMobileDetail(true); go({ h: hid, view: 'settings' }); };
  // Opening a harness also opens a fresh task in it with the caret in the box: the click that
  // reveals the folder is the same click that starts work there. Closing only folds the list.
  const toggle = (hid: string) => {
    if (open === hid) { setOpen(null); return; }
    setOpen(hid);
    openNew(hid);
  };

  return (
    <section className={'hx-root' + (mobileDetail ? ' m-detail' : '')} id="view-harnesses">
      <aside className="hx-side" aria-label="Harnesses and their tasks">
        <div className="hx-side-head">
          <span className="hx-side-title">Agent harnesses</span>
          <label className="hx-search">
            <iconify-icon icon="tabler:search"></iconify-icon>
            <input type="search" placeholder="Search harnesses and tasks" aria-label="Search harnesses and tasks"
              value={q} onChange={(e) => setQ(e.target.value)} autoComplete="off" />
          </label>
        </div>
        {/* The Dashboard row stays put; only the harness list scrolls. */}
        <div className="hx-side-fixed">
          <button type="button" className={'hx-index' + (view === 'index' ? ' is-on' : '')} aria-current={view === 'index' ? 'page' : undefined} onClick={openIndex}>
            <iconify-icon icon="tabler:layout-grid"></iconify-icon>
            <span>Dashboard</span>
          </button>
          <div className="hx-div" />
        </div>
        <div className="hx-side-scroll">
          {!rows ? <SkelListItems rows={4} /> : panel.length === 0 ? (
            <div className="hx-empty">{needle ? 'Nothing matches that.' : 'No harnesses yet.'}</div>
          ) : ([
            { key: 'yours' as const, label: 'Your Agents', items: panel.filter((x) => x.r.kind !== 'builtin'), empty: needle ? '' : (mayViewSysAgents ? 'None yet. Fork a system harness, or create one.' : 'None yet. Create one to get started.') },
            { key: 'system' as const, label: 'System harnesses', items: panel.filter((x) => x.r.kind === 'builtin'), empty: '' },
          ]).filter((g) => g.key !== 'system' || mayViewSysAgents).map((g) => (
            <div key={g.key} className={'hx-group' + (groupsOpen[g.key] || needle ? ' is-open' : '')}>
              <div className="hx-group-row">
                <button type="button" className="hx-group-btn" aria-expanded={groupsOpen[g.key] || !!needle} onClick={() => toggleGroup(g.key)}>
                  <iconify-icon icon={groupsOpen[g.key] || needle ? 'tabler:chevron-down' : 'tabler:chevron-right'} className="hx-caret"></iconify-icon>
                  <span className="hx-group-label">{g.label}</span>
                  <span className="hx-group-count">{g.items.length}</span>
                </button>
                {/* Each group's `+` opens the CLONE modal, and only for a caller who holds the
                    capability that applies to that group's sources: `clone_agents` to copy one
                    of your own, `clone_sys_agents` to fork a system harness. Hidden rather
                    than disabled, and only once the gateway has answered -- a greyed-out `+`
                    would leave a permitted user unable to tell a refusal from a pending answer.
                    
                    This replaces the old single `+`, which created a NEW harness from a base
                    and sat on "Your Agents" only. Cloning is the operation that belongs here:
                    the group already lists the sources, and "create from scratch" is still
                    reachable from the Dashboard's New harness button. */}
                {g.key === 'yours' && mayCloneAgents && (
                  <button type="button" className="hx-ic hx-group-add" title="Clone one of your agents" aria-label="Clone one of your agents" onClick={() => setCloning('yours')}>
                    <iconify-icon icon="tabler:plus"></iconify-icon>
                  </button>
                )}
                {g.key === 'system' && mayCloneSysAgents && (
                  <button type="button" className="hx-ic hx-group-add" title="Clone a system harness" aria-label="Clone a system harness" onClick={() => setCloning('system')}>
                    <iconify-icon icon="tabler:plus"></iconify-icon>
                  </button>
                )}
              </div>
              {(groupsOpen[g.key] || !!needle) && (g.items.length === 0 ? (g.empty ? <div className="hx-group-empty">{g.empty}</div> : null) : g.items.map(({ r, tasks, loaded, more, loading }) => {
            const isOpen = open === r.id || !!needle;
              const running = tasks.filter((c) => RUNNING.has(c.status || '')).length;
              return (
                <div key={r.id} className={'hx-proj' + (r.id === h ? ' is-current' : '')}>
                  <div className="hx-proj-row">
                    <button type="button" className="hx-proj-btn" aria-expanded={isOpen} onClick={() => toggle(r.id)}>
                      <iconify-icon icon={isOpen ? 'tabler:chevron-down' : 'tabler:chevron-right'} className="hx-caret"></iconify-icon>
                      <HarnessLogo id={r.kind === 'builtin' ? r.id : runtimeOf(r).baseId} size={14} />
                      <span className="hx-proj-name">{r.name}</span>
                      {running > 0 && <span className="hx-proj-badge" title={`${running} running`}>{running}</span>}
                    </button>
                    <button type="button" className="hx-ic" title="New task" aria-label={`New task in ${r.name}`} onClick={() => openNew(r.id)}>
                      <iconify-icon icon="tabler:plus"></iconify-icon>
                    </button>
                    <button type="button" className="hx-ic" title="Harness settings" aria-label={`Settings for ${r.name}`} onClick={() => openSettings(r.id)}>
                      <iconify-icon icon="tabler:settings"></iconify-icon>
                    </button>
                  </div>
                  {isOpen && (
                    <div className="hx-tasks">
                      {tasks.length === 0 ? (loaded ? <div className="hx-tasks-empty">No tasks yet</div> : (
                        <div className="hx-tasks-skel" aria-hidden="true">
                          <div className="hx-task-row"><span className="sk hx-skel-dot" /><span className="sk hx-skel-bar" style={{ width: '58%' }} /></div>
                          <div className="hx-task-row"><span className="sk hx-skel-dot" /><span className="sk hx-skel-bar" style={{ width: '42%' }} /></div>
                        </div>
                      )) : tasks.map((c) => {
                        const on = c.session_id === sid;
                        return (
                          <div key={c.session_id} className={'hx-task-row' + (on ? ' is-on' : '')}>
                            <button type="button" className={'hx-task' + (on ? ' is-on' : '')}
                              aria-current={on ? 'true' : undefined} onClick={() => openTask(r.id, c.session_id)}>
                              <i className={'hx-dot is-' + taskState(c.status)} aria-hidden="true" />
                              <span>{c.title || 'Task'}</span>
                            </button>
                            <button type="button" className="hx-task-x" title="Delete this task" aria-label={`Delete the task ${c.title || 'Task'}`}
                              onClick={(e) => { e.stopPropagation(); setConfirmDel({ sid: c.session_id, title: c.title || 'Task', hid: r.id }); }}>
                              <iconify-icon icon="tabler:trash"></iconify-icon>
                            </button>
                          </div>
                        );
                      })}
                      {more && (
                        <button type="button" className="hx-more" disabled={loading} onClick={() => void loadTasks(r.id, perHarness[r.id]?.cursor)}>
                          {loading ? 'Loading' : 'Load more'}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            }))}
            </div>
          ))}
        </div>
      </aside>

      <div className="hx-main">
        <header className={'hx-head' + (view === 'chat' ? ' has-tabs' : '')}>
          <div className="hx-head-row">
            <div className="hx-head-lead">
              <button className="hx-back" type="button" onClick={() => setMobileDetail(false)}>
                <iconify-icon icon="tabler:chevron-left"></iconify-icon>Harnesses
              </button>
              <div className="hx-crumb"><span>{crumb[0]}</span>{crumb[1] ? <><span className="hx-crumb-sep">/</span><span className="hx-crumb-cfg">{crumb[1]}</span></> : null}</div>
              <div className="hx-title-row">
                {/* A task's NAME, editable. Until now the title was the first line of whatever
                    the person first typed, so a task's name was really a quote of its opening
                    prompt and changed meaning whenever a later turn ran. The gateway keeps a
                    chosen title permanently (`title_custom`), so this only has to send it once.

                    Only for a SAVED task (`sid`): a fresh draft has no session to name yet, and
                    the name it gets is the one derived from its first message — which is the
                    right behaviour for something nobody has committed to yet. Clicking the name
                    turns it into a field; Enter commits, Escape reverts, blur commits. */}
                {view === 'chat' && sid ? (
                  <RenamableTitle sid={sid} value={title}
                    onRenamed={(next) => { setTitleOverride(next); refresh(); }} />
                ) : (
                  <h1 className="hx-title" title={title}>{title}</h1>
                )}
                <span className={'hx-pill is-' + (view === 'chat' ? pill : 'neutral')}>{pill}</span>
                {/* What this task has taken and cost. Credits come from the task record (the whole
                    session, priced at every settle); latency from the turns that carry it, "≥" when
                    older turns do not. Nothing is shown before either is known. */}
                {view === 'chat' && sid && (() => {
                  const credits = card?.credits != null && card.credits > 0 ? card.credits
                    : totals && totals.costed > 0 ? totals.credits : null;
                  const creditsPartial = !(card?.credits != null && card.credits > 0) && !!totals && totals.costed < totals.finished;
                  // latency from the turns that carry it; a record from before per-turn stamping still
                  // knows its own elapsed, so fall back to that rather than show nothing
                  const latency = totals && totals.timed > 0 ? totals.elapsed : (card?.elapsed != null && card.elapsed > 0 ? card.elapsed : null);
                  const latencyPartial = !!totals && totals.timed > 0 && totals.timed < totals.finished;
                  if (credits == null && latency == null) return null;
                  return (
                    <span className="hx-badges" aria-label="Task totals">
                      {latency != null && (
                        <span className="hx-badge" title={`Total latency${latencyPartial ? `, from ${totals!.timed} of ${totals!.finished} turns` : ''}`}>
                          <iconify-icon icon="tabler:clock"></iconify-icon>{latencyPartial ? '≥ ' : ''}{fmtLatency(latency)}
                        </span>
                      )}
                      {credits != null && (
                        <span className="hx-badge" title="Credits this task has used">
                          <iconify-icon icon="tabler:coins"></iconify-icon>{creditsPartial ? '≥ ' : ''}{credits < 1 ? credits.toFixed(3) : credits.toLocaleString(undefined, { maximumFractionDigits: 2 })} credits
                        </span>
                      )}
                    </span>
                  );
                })()}
              </div>
            </div>
            <div className="hx-head-actions">
              {view === 'chat' && h && hasBrowser && (
                <button className={'hx-icbtn wbx-browser-hbtn' + (pane.open ? ' is-on' : '')} type="button" aria-pressed={pane.open}
                  title={pane.open ? 'Hide the browser' : taskBrowser?.open ? 'Show the browser the agent is using' : 'Browser'} aria-label="Browser" onClick={toggleBrowserPane}>
                  <iconify-icon icon="tabler:browser"></iconify-icon>
                  <span className={'wbx-live-dot' + (taskBrowser?.open ? (taskBrowser.control === 'user' ? ' is-user' : ' is-on') : '')} aria-hidden="true" />
                </button>
              )}
              {view === 'chat' && sid && (
                <button className="hx-icbtn" type="button" title="Share this task" aria-label="Share this task" onClick={() => setSharing(true)}>
                  <iconify-icon icon="tabler:share-2"></iconify-icon>
                </button>
              )}
              {view === 'chat' && sid && h && (
                <button className="hx-icbtn" type="button" title="Delete this task" aria-label="Delete this task" onClick={() => setConfirmDel({ sid, title, hid: h })}>
                  <iconify-icon icon="tabler:trash"></iconify-icon>
                </button>
              )}
              {view === 'chat' && h && <button className="hx-secondary" type="button" onClick={() => openNew(h)}>New task</button>}
              {view === 'settings' && h && <button className="hx-secondary" type="button" onClick={() => go({ h })}>Back to tasks</button>}
              {/* Behind `clone_sys_agents`, for the same reason as the System group's `+`:
                  this modal's base picker is built from the system harnesses (`OOB.filter(ready)`),
                  so "New harness" is a fork of a builtin under a different label. Offering it to
                  someone who may not fork a system harness would be the gate with a second door.

                  Hidden rather than disabled, and only once the gateway has answered, matching
                  the two `+` buttons in the tree. */}
              {view === 'index' && mayCloneSysAgents && <button className="hx-primary" type="button" onClick={() => setAdding(true)}>New harness</button>}
            </div>
          </div>
        </header>

        <div className={'hx-body' + (view === 'chat' ? ' is-chat' : '')}>
          {view === 'index' && (
            <IndexTable rows={panel.filter((x) => x.visible).map((x) => x.r)} byHarness={byHarness} showRuntime={showRuntime} onOpen={(r) => {
              // Open the harness's newest task, from its own index, else a fresh draft.
              const pick = (list: TraceCard[]) => { const newest = list[0]; if (newest) openTask(r.id, newest.session_id); else openNew(r.id); };
              if (perHarness[r.id]?.pages) pick(perHarness[r.id].list); else void fetchHarnessTasks(r.id).then(({ sessions }) => pick(sortByActivity(sessions)));
            }} />
          )}
          {view === 'settings' && h && (
            <HarnessSettings key={h} id={h} embedded
              onNavigate={(to) => { if (to === 'tasks') go({ h }); else go({ view: 'index' }); reloadCustom(); refresh(); }} />
          )}
          {/* Keyed by harness only: the task to show travels through deepSid, so a draft that
              just became a session keeps streaming instead of being remounted. */}
          {view === 'chat' && h && (oob || ch) && (
            <ConfigChat key={h}
              oob={oob} ch={ch} harnessId={h} harnessName={harnessName} deepSid={sid || undefined}
              onActiveSid={(s) => {
                if (!s || s === sid) return;
                go({ h, sid: s }, true);
                // The index lists the new session a moment after it is accepted; read it again then.
                refresh(); setTimeout(refresh, 2500); setTimeout(refresh, 8000);
              }}
              onHarness={(id) => { if (id !== h) go({ h: id, sid }, true); }}
              canSelectModel={maySelectLlm}
              onActivity={() => { refresh(); setTimeout(refresh, 2500); setTimeout(refresh, 8000); }}
              onTotals={setTotals}
              onSaved={reloadCustom} />
          )}
          {view === 'chat' && h && !oob && !ch && custom.length > 0 && (
            <div className="hx-empty-main">This harness is not in this workspace. Pick one from the list.</div>
          )}
        </div>
      </div>
      {confirmDel && (
        <div className="modal-backdrop" onClick={() => { if (!deleting) setConfirmDel(null); }}>
          <section className="modal" role="dialog" aria-modal="true" aria-labelledby="hx-del-title" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header"><div><h2 id="hx-del-title">Delete this task?</h2>
              <p>&ldquo;{confirmDel.title}&rdquo; and its files are removed for good, and the agent memory it holds is freed.</p></div></div>
            <div className="modal-body">
              <div className="modal-actions">
                <button className="button" type="button" disabled={deleting} onClick={() => setConfirmDel(null)}>Cancel</button>
                <button className="button danger" type="button" disabled={deleting}
                  onClick={async () => {
                    setDeleting(true);
                    try {
                      await deleteSession(confirmDel.sid);
                      track('task_deleted', { harness: confirmDel.hid });
                      const wasOpen = confirmDel.sid === sid;
                      setConfirmDel(null);
                      // The refresh below keeps rows the first page no longer returns, on purpose:
                      // they may be deeper pages. A deleted task is not, so it leaves here.
                      setPerHarness((p) => p[confirmDel.hid]
                        ? { ...p, [confirmDel.hid]: { ...p[confirmDel.hid], list: p[confirmDel.hid].list.filter((c) => c.session_id !== confirmDel.sid) } }
                        : p);
                      setCards((cs) => cs.filter((c) => c.session_id !== confirmDel.sid));
                      await loadTasks(confirmDel.hid);
                      refresh();
                      if (wasOpen) go({ h: confirmDel.hid });
                    } catch { /* the row stays; the next attempt says so again */ }
                    finally { setDeleting(false); }
                  }}>{deleting ? 'Deleting' : 'Delete'}</button>
              </div>
            </div>
          </section>
        </div>
      )}

      {sharing && sid && <ShareModal sid={sid} onClose={() => setSharing(false)} />}
      {adding && (
        <AddHarness onClose={() => setAdding(false)} existing={(rows || []).filter((r) => r.kind !== 'builtin').length}
          onCreated={(id) => { setAdding(false); reloadCustom(); refresh(); openSettings(id); }} />
        )}
        {/* The clone modal, for whichever group's `+` was pressed. Sources come from the same
            filtered panel the tree renders, so the list offered here can never contain an agent
            the caller was not already shown -- a modal that listed something the sidebar hides
            would undo the very gate that hid it. */}
        {cloning === 'yours' && (
          <CloneHarness
            source={panel.filter((x) => x.visible && x.r.kind !== 'builtin').map((x) => ({ id: x.r.id, name: x.r.name, base: runtimeOf(x.r).baseId }))}
            title="Clone one of your agents"
            sub="Copy one of your agents, then change the copy. The original is left untouched."
            onClose={() => setCloning(null)}
            onCreated={(id) => { setCloning(null); reloadCustom(); refresh(); openSettings(id); }} />
        )}
        {cloning === 'system' && (
          <CloneHarness
            source={panel.filter((x) => x.visible && x.r.kind === 'builtin').map((x) => ({ id: x.r.id, name: x.r.name }))}
            title="Clone a system harness"
            sub="Fork a system harness into one of your own, then configure it as yours."
            onClose={() => setCloning(null)}
            onCreated={(id) => { setCloning(null); reloadCustom(); refresh(); openSettings(id); }} />
        )}
    </section>
  );
}

// ── a task's name: shown as a heading, edited in place on click ────────────────────────────
//
// Why this exists at all: a task used to be named after the first line of its first message, so
// the name was really a quotation of the opening prompt, and it kept being rewritten by later
// turns. The gateway has always been able to hold a chosen title permanently (`title_custom` on
// the card, honoured by `_card_title` on every later turn); what was missing was any way to set
// one from the console. This is that way, and only that — no local state becomes the truth, the
// gateway does.
//
// The optimistic update is deliberate and narrow: the heading changes the moment Enter is
// pressed, because waiting for a round trip to see your own edit is worse than the rare case
// where the write fails. On failure the field is restored and an error is shown, so a rename
// that did not take is visible rather than silently reverted behind the person's back.
function RenamableTitle({ sid, value, onRenamed }: { sid: string; value: string; onRenamed: (next: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const inputRef = useRef<HTMLInputElement | null>(null);

  // A different task opened under the same component instance: re-seed rather than showing the
  // previous task's name in an open editor.
  useEffect(() => { if (!editing) setDraft(value); }, [value, editing]);

  function start() { setDraft(value); setErr(''); setEditing(true); }
  // Autofocus after the element exists; a ref-based focus in the click handler fires before the
  // input is mounted, so the caret silently never lands and the first keystroke is lost.
  useEffect(() => { if (editing) inputRef.current?.select(); }, [editing]);

  async function commit() {
    const next = draft.trim();
    // Unchanged, or emptied: the gateway refuses an empty title (400 invalid_title), so clearing
    // the box is not a rename the UI should attempt. Escape is the way out.
    if (!next || next === value) { setEditing(false); setErr(''); return; }
    setBusy(true); setErr('');
    try {
      await renameSession(sid, next);
      onRenamed(next);
      setEditing(false);
    } catch (e) {
      // Keep the editor open with the person's text in it: closing it here would throw away
      // what they typed and make them start again for a failure they did nothing to cause.
      setErr(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  }

  if (!editing) {
    return (
      <h1 className="hx-title hx-title-edit" title={`${value} — click to rename`}
        onClick={start} role="button" tabIndex={0}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); start(); } }}>
        {value}
      </h1>
    );
  }
  return (
    <span className="hx-title-edit-wrap">
      <input ref={inputRef} className="hx-title-input" aria-label="Task name" value={draft}
        autoFocus maxLength={120} disabled={busy}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); void commit(); }
          else if (e.key === 'Escape') { e.preventDefault(); setEditing(false); setErr(''); }
        }}
        onBlur={() => { if (!busy) void commit(); }} />
      {err && <span className="hx-title-err" role="alert">{err}</span>}
    </span>
  );
}

// ── the index: every harness, its health and its numbers over the last 7 days ─────────────
function IndexTable({ rows, byHarness, onOpen, showRuntime }: {
  rows: HarnessRow[] | null; byHarness: Map<string, TraceCard[]>; onOpen: (r: HarnessRow) => void;
  showRuntime: boolean;
}) {
  return (
    <div className={'hx-index-wrap' + (showRuntime ? '' : ' hx-no-rt')}>
      <div className="hx-index-note">{rows ? `${rows.length} ${rows.length === 1 ? 'harness' : 'harnesses'} · last 7 days` : ''}</div>
      <div className="hx-card">
        <div className="hx-thead" aria-hidden="true">
          <span>Harness</span><span className="hx-th-id">Harness ID</span><span>Health</span>
          {showRuntime && <span className="hx-th-rt">Runtime</span>}
          <span className="hx-th-n">Tasks</span><span className="hx-th-n hx-th-success">Success</span><span className="hx-th-n hx-th-p95">P95</span><span className="hx-th-n hx-th-cpt">Cr / task</span>
          <span className="hx-th-last">Last activity</span><span />
        </div>
        {!rows ? <SkelListItems rows={4} /> : rows.length === 0 ? (
          <div className="hx-empty-main">No harnesses yet. Create one to give an agent a name, instructions and tools.</div>
        ) : rows.map((r) => {
          const rt = runtimeOf(r);
          const s = r.stats;
          const idle = s.tasks7d === 0;
          const bad = s.success != null && s.success < 0.9 && s.tasks7d >= 3;
          const health = idle ? 'idle' : bad ? 'degraded' : 'healthy';
          return (
            <button key={r.id} type="button" className="hx-row" onClick={() => onOpen(r)}>
              <span className="hx-row-name">
                <b>{r.name}</b>
                <small>{r.kind === 'builtin' ? `Built-in · ${r.purpose}` : r.purpose}</small>
              </span>
              <span className="hx-row-id hx-th-id" onClick={(e) => e.stopPropagation()}><CopyId value={r.id} /></span>
              <span className={'hx-health is-' + health}><i aria-hidden="true" />{health}</span>
              {showRuntime && (
                <span className="hx-row-rt hx-th-rt">
                  <HarnessLogo id={rt.baseId} size={16} />
                  <span><b>{rt.name}</b>{rt.model ? <small>{rt.model}</small> : null}</span>
                </span>
              )}
              <span className="hx-num hx-th-n">{s.tasks7d}</span>
              <span className={'hx-num hx-th-n hx-th-success' + (bad ? ' is-bad' : '')}>{s.success != null ? `${Math.round(s.success * 100)}%` : '—'}</span>
              <span className="hx-num hx-th-n hx-th-p95">{p95Of(byHarness.get(r.id)) ?? '—'}</span>
              <span className="hx-num hx-th-n hx-th-cpt">{avgCreditsOf(byHarness.get(r.id)) ?? '—'}</span>
              <span className="hx-num hx-th-last">{s.lastActivity ? timeAgo(s.lastActivity) : '—'}</span>
              <span className="hx-row-chev" aria-hidden="true">›</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

// ── clone an agent: copy one of your own, or a system harness, into a new one of yours ────
//
// Two callers, one modal, because the operation is the same and only the source list differs:
//   - "Your Agents" clones one of the caller's OWN agents (full copy, instructions and all);
//   - "System harnesses" clones a builtin, which is a fork of shared product surface.
// The capability differs per caller (`clone_agents` vs `clone_sys_agents`), and each caller
// only offers the `+` when it holds the one that applies to it.
//
// A clone is `createCustom`, not a write to the source: the original is never modified, so
// there is nothing here to lose and no confirmation step worth the click.
function CloneHarness({ source, title, sub, onClose, onCreated }: {
  source: { id: string; name: string; base?: string }[];
  title: string;
  sub: string;
  onClose: () => void;
  onCreated: (id: string) => void;
}) {
  const [pick, setPick] = useState(source[0]?.id || '');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  useEscape(true, () => { if (!busy) onClose(); });
  const chosen = source.find((s) => s.id === pick);

  async function submit() {
    if (!pick || busy) return;
    setBusy(true); setErr('');
    try {
      // `cloneFromOob` for a builtin, `cloneCustom` for one of the caller's own agents: both
      // helpers already exist in harness.ts and do exactly these two copies, so this reuses
      // them rather than re-implementing a create-with-base and hoping the two stay in step.
      // The branch is on the SOURCE's kind, which the caller knows, not on a lookup that
      // could guess wrong for an own agent whose id happens to look like a builtin's.
      const c = chosen?.base ? await cloneCustom(pick) : await cloneFromOob(pick);
      if (!c) throw new Error('nothing was cloned');
      onCreated(c.id);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); setBusy(false); }
  }

  return (
    <div className="ak-scrim" onMouseDown={() => { if (!busy) onClose(); }}>
      <section className="ak-modal hx-add" role="dialog" aria-modal="true" aria-labelledby="hxCloneTitle" onMouseDown={(e) => e.stopPropagation()}>
        <div className="ak-modal-body">
          <h2 id="hxCloneTitle">{title}</h2>
          <p className="ak-modal-sub">{sub}</p>
          <div className="ak-field">
            <div className="ak-field-k">Clone from</div>
            <div className="hx-bases" role="radiogroup" aria-label="Clone from">
              {source.map((s) => (
                <button key={s.id} type="button" role="radio" aria-checked={pick === s.id} className={'hx-base' + (pick === s.id ? ' is-on' : '')}
                  onClick={() => setPick(s.id)}>
                  <HarnessLogo id={s.base ? (oobById(s.base)?.id || s.base) : s.id} size={18} />
                  <span className="hx-base-copy"><b>{s.name}</b></span>
                </button>
              ))}
            </div>
            <div className="hx-add-help">The copy is yours to change. The original is not touched.</div>
          </div>
          {err && <div className="ak-err" style={{ marginTop: 14 }} role="alert">Could not clone the agent. {err}</div>}
        </div>
        <div className="ak-modal-foot">
          <span className="hx-add-next">You land in settings to review what the copy inherited.</span>
          <button className="ak-secondary" type="button" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="ak-primary" type="button" onClick={() => void submit()} disabled={busy || !pick}>{busy ? 'Cloning…' : 'Clone and configure'}</button>
        </div>
      </section>
    </div>
  );
}

// ── add a harness: name, base, default model; lands in its settings ───────────────────────
function AddHarness({ onClose, onCreated, existing }: { onClose: () => void; onCreated: (id: string) => void; existing: number }) {
  const ready = OOB.filter((o) => o.status === 'ready');
  const [name, setName] = useState('');
  const [base, setBase] = useState(ready[0]?.id || 'codex');
  const [model, setModel] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  useEscape(true, () => { if (!busy) onClose(); });
  const baseObj = oobById(base);
  async function submit() {
    if (!name.trim() || busy) return;
    setBusy(true); setErr('');
    try {
      const chosen = model || oobDefaultModel(baseObj);
      const c = await createCustom({ name: name.trim(), base, defaultModel: chosen });
      track('harness_created', { base, model: chosen || null, harness_count_before: existing,
                                 workspace_id: getCurrentWorkspaceRef()?.id || null });
      onCreated(c.id);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); setBusy(false); }
  }
  const blurb = (id: string) => id === 'codex' ? 'Repository work, code changes, shell commands, generated files.'
    : id === 'hermes' ? 'Self-improving agent that builds memory and skills across tasks.'
    : id === 'omp' ? 'Full tool harness with hash-anchored edits, LSP, Python, browser, and subagents.'
    : 'Long-context analysis, document workflows, structured review.';
  return (
    <div className="ak-scrim" onMouseDown={() => { if (!busy) onClose(); }}>
      <section className="ak-modal hx-add" role="dialog" aria-modal="true" aria-labelledby="hxAddTitle" onMouseDown={(e) => e.stopPropagation()}>
        <div className="ak-modal-body">
          <h2 id="hxAddTitle">Add harness</h2>
          <p className="ak-modal-sub">Choose the base harness first. Instructions, tools, skills and limits are configured after creation.</p>
          <div className="ak-field">
            <div className="ak-field-k">Name</div>
            <input value={name} placeholder="Customer Support Agent" autoFocus aria-label="Harness name"
              onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') void submit(); }} />
            <div className="hx-add-help">Name the reusable agent configuration, not an individual task.</div>
          </div>
          <div className="ak-field">
            <div className="ak-field-k">Base harness</div>
            <div className="hx-bases" role="radiogroup" aria-label="Base harness">
              {ready.map((o) => (
                <button key={o.id} type="button" role="radio" aria-checked={base === o.id} className={'hx-base' + (base === o.id ? ' is-on' : '')}
                  onClick={() => { setBase(o.id); setModel(''); }}>
                  <HarnessLogo id={o.id} size={18} />
                  <span className="hx-base-copy"><b>{o.name}</b><small>{blurb(o.id)}</small></span>
                  <span className="hx-base-def">{oobDefaultModel(o)}</span>
                </button>
              ))}
            </div>
            <div className="hx-add-help">The base harness determines compatible models and inherited capabilities. It cannot be changed after creation.</div>
          </div>
          <div className="ak-field">
            <div className="ak-field-k">Default model</div>
            <select className="hx-add-select" aria-label="Default model" value={model || oobDefaultModel(baseObj)} onChange={(e) => setModel(e.target.value)}>
              {oobModels(baseObj).map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </div>
          {err && <div className="ak-err" style={{ marginTop: 14 }} role="alert">Could not create the harness. {err}</div>}
        </div>
        <div className="ak-modal-foot">
          <span className="hx-add-next">Next you land in harness settings to review inherited tools and skills.</span>
          <button className="ak-secondary" type="button" onClick={onClose} disabled={busy}>Cancel</button>
          <button className="ak-primary" type="button" onClick={() => void submit()} disabled={busy || !name.trim()}>{busy ? 'Creating…' : 'Create and configure'}</button>
        </div>
      </section>
    </div>
  );
}
