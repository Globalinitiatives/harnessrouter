// /myaccount/agents — the agents YOUR OWN account can reach.
//
// READ-ONLY, AND THE SCOPING IS NOT DONE HERE. Both facts are the point of the page.
//
// The owner's direction: an account sees only the agents it was provisioned or purchased. The
// instance's own system agents are never generally available. That rule is enforced by the gateway,
// not by this component: `GET /v1/harnesses` narrows its list with `_wp_filter_rows(request, items,
// "member")` — deliberately the same predicate the by-id gate uses, so a list can never show an
// agent that clicking it would then refuse.
//
// That comment in the gateway is the reason this file contains no filter of its own. Filtering by
// owner in React would be a second, weaker copy of a rule that already exists, and the two would
// drift: the page would quietly hide rows the gateway had already decided to refuse, and would do
// nothing at all about rows it did not. A row the browser filtered out looks identical to a row the
// server withheld, which is exactly the ambiguity that makes people distrust an access surface.
//
// It is read-only for the same reason this page exists at all. The next sprint adds duplication and
// per-user assignment, and that is the work that earns a write here; until then a create or delete
// button would be a control for a capability the account cannot have. Nothing on this page mutates.
//
// `/agents` is a different thing entirely and must not be linked from here as if it were related:
// it renders `AGENTS.md`, documentation for coding agents to read. This page lists agents a person
// RUNS.
'use client';

import { useEffect, useMemo, useState } from 'react';

import { listCustom, type CustomHarness } from '@/lib/harness';
import { SELF_HOSTED } from '@/lib/edition';

type Loaded =
  | { state: 'loading' }
  | { state: 'unavailable' }
  | { state: 'ready'; rows: CustomHarness[] };

export default function MyAccountAgentsPage() {
  const [data, setData] = useState<Loaded>({ state: 'loading' });
  const [query, setQuery] = useState('');

  // Above the early returns below, unconditionally: a conditional hook here is the users-page crash
  // that this split had to fix once already ("Rendered more hooks than during the previous render").
  useEffect(() => {
    if (!SELF_HOSTED) { setData({ state: 'unavailable' }); return; }
    let live = true;
    void (async () => {
      try {
        const rows = await listCustom();
        if (live) setData({ state: 'ready', rows });
      } catch {
        // Distinct from "you have none", for the same reason /myaccount/permissions separates them:
        // collapsing them is how an outage reads as a revoked account.
        if (live) setData({ state: 'unavailable' });
      }
    })();
    return () => { live = false; };
  }, []);

  /**
   * Search runs over rows the gateway already returned. It is a LOCAL filter and deliberately is not
   * an access control — searching text cannot widen anything, because the rows it searches are the
   * rows the server chose to send.
   *
   * The searched fields are the ones `CustomHarness` actually declares. `description` was tried here
   * and is not on the type — tsc caught it, which is the only reason it is not still in this file.
   */
  const visible = useMemo(() => {
    if (data.state !== 'ready') return [];
    const q = query.trim().toLowerCase();
    if (!q) return data.rows;
    return data.rows.filter((r) =>
      [r.name, r.baseLabel, r.base, r.defaultModel].some((v) => (v || '').toLowerCase().includes(q)));
  }, [data, query]);

  const total = data.state === 'ready' ? data.rows.length : 0;

  return (
    <section className="view is-active" id="view-myaccount-agents">
      <div className="page">
        <div className="page-header">
          <div>
            <h1>My agents</h1>
            <p>The agents available to your account on this instance.</p>
          </div>
        </div>

        {data.state === 'loading' ? (
          <div className="notice"><iconify-icon icon="tabler:loader" /><div>Loading your agents…</div></div>
        ) : data.state === 'unavailable' ? (
          <div className="notice" role="status">
            <iconify-icon icon="tabler:info-circle" />
            <div>This instance did not report your agents.</div>
          </div>
        ) : total === 0 ? (
          /* The EXPECTED state for every account today, not an edge case: nothing assigns agents to
             people yet. Saying so prevents the blank page from reading as a failure, and saying
             WHERE assignment will appear keeps it from reading as a dead end. */
          <div className="notice" role="status">
            <iconify-icon icon="tabler:users" />
            <div>
              No agents are assigned to your account yet.
              <div className="hr-meta">
                Agents become available once an administrator provisions one for you. This instance’s
                own agents are not shared with every account.
              </div>
            </div>
          </div>
        ) : (
          <>
            <section className="form-section">
              <div className="settings-form-head">
                <div>
                  <h2 className="hr-h2">Available to you</h2>
                  <p className="hr-meta">
                    {total === 1 ? '1 agent' : `${total} agents`}
                    {query.trim() ? `, ${visible.length} matching` : ''}
                    .
                  </p>
                </div>
                {total > 1 ? (
                  <div className="field" style={{ maxWidth: 260 }}>
                    <label htmlFor="myagents-search">Search</label>
                    <input
                      id="myagents-search"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="Name or base"
                    />
                  </div>
                ) : null}
              </div>

              {visible.length ? (
                <div className="field-stack">
                  {visible.map((r) => (
                    <div className="field" key={r.id}>
                      <label htmlFor={`myagent-${r.id}`}>{r.name}</label>
                      <input id={`myagent-${r.id}`} value={r.baseLabel || r.base || ''} readOnly />
                    </div>
                  ))}
                </div>
              ) : (
                <p className="hr-meta">No agent matches “{query.trim()}”.</p>
              )}
            </section>

            {/* Stated here rather than omitted, because the absence of an edit control on a page
                called "My agents" is otherwise indistinguishable from a missing permission. */}
            <section className="form-section">
              <div className="settings-form-head">
                <div>
                  <h2 className="hr-h2">What this page does not do</h2>
                </div>
              </div>
              <p className="hr-meta">
                This is a read-only list. Creating, duplicating and editing agents is an
                administrator action, so there is nothing to change here — an administrator assigns
                an agent to your account and it appears in this list.
              </p>
            </section>
          </>
        )}

        <div className="field-stack">
          <a className="button" href="/myaccount/overview">Back to my account</a>
        </div>
      </div>
    </section>
  );
}
