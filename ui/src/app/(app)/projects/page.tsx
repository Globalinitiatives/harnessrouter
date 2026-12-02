'use client';
// Workplane Projects (Contract 13/48).
//
// A project is a product grouping: it REFERENCES harnesses, environments and workspaces rather
// than copying them (48 keeps "project" and "workspace" distinct concepts, so calling this a
// workspace in the UI would be a lie about the model). Everything on this page is the signed-in
// user's own set — the server refuses anything else, so there is no client-side filtering to
// trust or to get wrong.
//
// The gateway decides what may be edited or deleted and says so per row (`canEdit`, `canDelete`).
// Those flags drive the buttons rather than a role name guessed here, because a UI that infers
// permission is a UI that has to be re-audited every time the policy changes.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { SkelRows } from '@/components/Skel';
import { harnessFetch } from '@/lib/hfetch';

type Project = {
  id: string;
  name: string;
  description: string;
  owner: string;
  createdAt: number;
  updatedAt: number;
  harnessIds: string[];
  environmentIds: string[];
  workspaceIds: string[];
  canEdit: boolean;
  canDelete: boolean;
  isOwner: boolean;
};

const when = (ms: number) => {
  if (!ms) return '';
  const d = new Date(ms);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(undefined, { dateStyle: 'medium' });
};

export default function ProjectsPage() {
  const router = useRouter();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [err, setErr] = useState('');
  const [name, setName] = useState('');
  const [desc, setDesc] = useState('');
  const [busy, setBusy] = useState(false);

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
harnessFetch('/api/harness/v1/projects');
      if (!r.ok) throw new Error(await r.text());
      setProjects((await r.json()).projects ?? []);
    } catch (e) {
      // A failed read must not look like "you have no projects" — that reads as data loss.
      setErr(e instanceof Error ? e.message : 'Your projects could not be loaded.');
      setProjects([]);
    }
  }, []);

  useEffect(() => { void reload(); }, [reload]);

  const create = useCallback(async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    setErr('');
    try {
      const r = await harnessFetch('/api/harness/v1/projects', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), description: desc.trim() }),
      });
      if (!r.ok) throw new Error(await r.text());
      setName(''); setDesc('');
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'The project was not created. Try again.');
    } finally {
      setBusy(false);
    }
  }, [name, desc, busy, reload]);

  const remove = useCallback(async (p: Project) => {
    setErr('');
    try {
      const r = await harnessFetch(`/api/harness/v1/projects/${encodeURIComponent(p.id)}`, { method: 'DELETE' });
      if (!r.ok) throw new Error(await r.text());
      await reload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'The project was not deleted.');
    }
  }, [reload]);

  // The count is derived from what the server sent, so it can never describe a project the user
  // cannot open.
  const summary = useMemo(() => {
    if (!projects) return '';
    const mine = projects.filter((p) => p.isOwner).length;
    return `${projects.length} project${projects.length === 1 ? '' : 's'}${mine ? ` · ${mine} yours` : ''}`;
  }, [projects]);

  return (
    <section className="view is-active" id="view-projects">
      <div className="page">
        <div className="page-header">
          <div>
            <span className="wp-eyebrow">Work organization</span>
            <h1>Projects</h1>
            <p>A project groups the harnesses, environments and workspaces you are working on. It
              references them; it never copies them.</p>
          </div>
          {projects && <span className="status neutral">{summary}</span>}
        </div>

        {err && (
          <div className="notice">
            <iconify-icon icon="tabler:alert-triangle"></iconify-icon>
            <div><strong>Something went wrong</strong>{err}</div>
          </div>
        )}

        <div className="settings-form wp-project-create">
          <form className="form-section" onSubmit={(event) => { event.preventDefault(); void create(); }}>
            <div className="wp-section-heading">
              <div><span className="wp-eyebrow">New context</span><h2>Start a project</h2></div>
              <span className="wp-form-note">Link agents and resources after creation.</span>
            </div>
            <div className="field-stack">
              <label htmlFor="wp-project-name">Name</label>
              <input
                id="wp-project-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="What are you working on?"
              />
              <label htmlFor="wp-project-desc">Description</label>
              <textarea
                id="wp-project-desc"
                value={desc}
                onChange={(e) => setDesc(e.target.value)}
                placeholder="Optional"
                rows={2}
              />
              <div>
                <button className="button primary" type="submit" disabled={busy || !name.trim()}>
                  {busy ? 'Creating…' : 'Create project'}
                </button>
              </div>
            </div>
          </form>
        </div>

        {!projects ? <SkelRows rows={3} /> : projects.length === 0 ? (
          <div className="notice">
            <iconify-icon icon="tabler:folder-open"></iconify-icon>
            <div>
              <strong>No projects yet</strong>
              Create one above to group the harnesses and environments you are working on.
            </div>
          </div>
        ) : (
          <div className="capability-list wp-project-list">
            {projects.map((p) => {
              const refs = p.harnessIds.length + p.environmentIds.length + p.workspaceIds.length;
              return (
                <div key={p.id} className="capability-row">
                  <span className="capability-icon">
                    <iconify-icon icon="tabler:folder"></iconify-icon>
                  </span>
                  <div className="capability-copy">
                    <strong>
                      {p.name}
                      {p.isOwner && <span className="status healthy">Yours</span>}
                    </strong>
                    <span>
                      {p.description || 'No description'}
                      {refs ? ` · ${refs} linked resource${refs === 1 ? '' : 's'}` : ' · nothing linked yet'}
                      {p.updatedAt ? ` · updated ${when(p.updatedAt)}` : ''}
                    </span>
                  </div>
                  <div className="capability-actions">
                    <button className="button primary" onClick={() => router.push(`/projects/${p.id}`)}>Open</button>
                    {p.canDelete && (
                      <button className="button" onClick={() => remove(p)}>Delete</button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
