'use client';
// Workplane Activity (Contract 30).
//
// This is a PRODUCT event feed, not runtime logs. 30 draws that line explicitly, so the events
// here are the ones the product itself recorded — a project created, a project changed — rather
// than anything scraped out of the engine's traces. The gateway writes them; this page only reads.
//
// Every row is the signed-in user's own trail, plus events on projects they can open. The server
// decides that, and omits an event about a foreign project entirely rather than showing it without
// its project (the id would confirm the record exists).
//
// An empty feed is stated plainly rather than shown as a spinner forever, and a failed read says
// so — "nothing happened" and "we could not load it" are different answers and conflating them
// makes a broken endpoint look like a quiet account.
import { useCallback, useEffect, useState } from 'react';
import { SkelRows } from '@/components/Skel';
import { harnessFetch } from '@/lib/hfetch';

type Event = {
  id: string;
  kind: string;
  actor: string;
  summary: string;
  subject: string;
  projectId: string;
  at: number;
};

const ICON: Record<string, string> = {
  'project.created': 'tabler:folder-plus',
  'project.updated': 'tabler:folder-edit',
  'project.deleted': 'tabler:folder-minus',
  'project.member.added': 'tabler:user-plus',
  'project.member.removed': 'tabler:user-minus',
};

const label = (kind: string) =>
  kind.replace(/^project\./, '').replace(/\./g, ' ').replace(/^\w/, (c) => c.toUpperCase());

const when = (ms: number) => {
  if (!ms) return '';
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
};

export default function ActivityPage() {
  const [events, setEvents] = useState<Event[] | null>(null);
  const [err, setErr] = useState('');

  const reload = useCallback(async () => {
    try {
      const r = await   // WORKPLANE (Phase 6 FIX): this path must include the BFF prefix.
  //
  // harnessFetch() does NOT add it. Every upstream call site spells the whole path
  // ('/api/harness/v1/bases', '/api/harness/v1/kits'); these three pages were written with a bare
  // '/v1/...', which the browser resolved against the console's own origin, got a 404, and
  // rendered an empty page. It stayed invisible through Phase 4's typecheck, build and
  // project tests, because none of them renders anything: the endpoint is correct, the
  // gateway answers it, and only the browser — which must go through the BFF that signs the
  // signed-in Workplane user — sees the 404.
  //
  // Consequence worth stating: these pages were also reaching the gateway with NO identity,
  // so even had the prefix been right they would have fallen back to the box credential.
harnessFetch('/api/harness/v1/activity?limit=50');
      if (!r.ok) throw new Error(await r.text());
      setEvents((await r.json()).activity ?? []);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Your activity could not be loaded.');
      setEvents([]);
    }
  }, []);

  useEffect(() => { void reload(); }, [reload]);

  return (
    <section className="view is-active" id="view-activity">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">Work history</span>
            <h1>Activity</h1>
            <p>What has happened on the work you can see: projects created and changed, and the
              people who changed them.</p>
          </div>
        </div>

        {err && (
          <div className="notice">
            <iconify-icon icon="tabler:alert-triangle"></iconify-icon>
            <div><strong>Something went wrong</strong>{err}</div>
          </div>
        )}

        {!events ? <SkelRows rows={5} /> : events.length === 0 ? (
          <div className="notice">
            <iconify-icon icon="tabler:activity"></iconify-icon>
            <div>
              <strong>Nothing yet</strong>
              Activity appears here as you create and change projects.
            </div>
          </div>
        ) : (
          <div className="capability-list wp-activity-list">
            {events.map((e) => (
              <div key={e.id} className="capability-row">
                <span className="capability-icon">
                  <iconify-icon icon={ICON[e.kind] || 'tabler:point'}></iconify-icon>
                </span>
                <div className="capability-copy">
                  <strong>{label(e.kind)}</strong>
                  <span>{e.summary}{e.at ? ` · ${when(e.at)}` : ''}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
