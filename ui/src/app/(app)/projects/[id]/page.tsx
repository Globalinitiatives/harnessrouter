'use client';
// One Workplane project (Contract 13).
//
// The project holds REFERENCES to harnesses, environments and workspaces, never copies (48 keeps
// "project" and "workspace" distinct concepts). This page resolves those references to names by
// reading the signed-in user's own harness and environment lists — not by asking the gateway to
// dereference them.
//
// That choice is deliberate. A resolving endpoint would have to answer "what is this id called?"
// for an id the user may not be allowed to open, and the honest answer to that is a refusal. By
// reading lists that are already scoped, an id the user cannot otherwise see simply has no name
// here and is reported as unavailable — a project can never be a way to learn the name of a
// resource behind its authorization.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { SkelRows } from '@/components/Skel';
import { harnessFetch } from '@/lib/hfetch';
import { listCustom, type CustomHarness } from '@/lib/harness';
import { listEnvironments, type Environment } from '@/lib/environments';
import { useWorkspace } from '@/lib/workspace';
import { toggleResourceId, unavailableResourceIds } from '@/lib/project-resource-links';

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
  activity: { id: string; kind: string; summary: string; at: number }[];
};

const when = (ms: number) => {
  if (!ms) return '';
  const d = new Date(ms);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
};

type ResourceOption = { id: string; label: string };

function ResourcePicker({
  title, empty, options, selectedIds, onToggle, disabled, loading,
}: {
  title: string;
  empty: string;
  options: ResourceOption[];
  selectedIds: string[];
  onToggle: (id: string, checked: boolean) => void;
  disabled: boolean;
  loading?: boolean;
}) {
  const unavailable = unavailableResourceIds(selectedIds, options.map((option) => option.id));
  return (
    <div className="field-stack">
      <strong>{title}</strong>
      {loading ? <span>Loading available {title.toLowerCase()}…</span> : options.length === 0 ? (
        <span>{empty}</span>
      ) : options.map((option) => (
        <label key={option.id}>
          <input
            type="checkbox"
            checked={selectedIds.includes(option.id)}
            disabled={disabled}
            onChange={(event) => onToggle(option.id, event.target.checked)}
          />{' '}
          {option.label}
        </label>
      ))}
      {unavailable.map((id) => (
        <span key={id}>
          {id} (not available to you; kept linked)
        </span>
      ))}
    </div>
  );
}

export default function ProjectDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const pid = params?.id ?? '';

  const [project, setProject] = useState<Project | null>(null);
  const [missing, setMissing] = useState(false);
  const [err, setErr] = useState('');
  const [harnesses, setHarnesses] = useState<CustomHarness[]>([]);
  const [environments, setEnvironments] = useState<Environment[]>([]);
  const { workspaces, loading: workspacesLoading } = useWorkspace();
  const [harnessIds, setHarnessIds] = useState<string[]>([]);
  const [environmentIds, setEnvironmentIds] = useState<string[]>([]);
  const [workspaceIds, setWorkspaceIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await   // WORKPLANE (Phase 6 FIX): the BFF prefix, same as every other Workplane page and every
  // upstream call site. A template literal here is exactly as easy to miss as a quoted string
  // — the first sweep for this bug only looked for quoted paths and reported this file as
  // clean, so the fix and its check both have to cover both spellings.
harnessFetch(`/api/harness/v1/projects/${encodeURIComponent(pid)}`);
      if (r.status === 403) { setErr('You cannot open this project.'); setMissing(true); return; }
      if (r.status === 404) { setErr('This project no longer exists.'); setMissing(true); return; }
      if (!r.ok) throw new Error(await r.text());
      const next = await r.json() as Project;
      setProject(next);
      setHarnessIds(next.harnessIds ?? []);
      setEnvironmentIds(next.environmentIds ?? []);
      setWorkspaceIds(next.workspaceIds ?? []);
    } catch (e) {
      // "Could not load" and "does not exist" are different answers and only one is true.
      setErr(e instanceof Error ? e.message : 'This project could not be loaded.');
      setMissing(true);
    }
    // The name sources are best-effort: a project still renders without them.
    const [h, e] = await Promise.allSettled([listCustom(), listEnvironments()]);
    if (h.status === 'fulfilled') setHarnesses((h.value as CustomHarness[]) ?? []);
    if (e.status === 'fulfilled') setEnvironments((e.value as Environment[]) ?? []);
  }, [pid]);

  useEffect(() => { void load(); }, [load]);

  const save = useCallback(async (patch: {
    name?: string;
    description?: string;
    harness_ids?: string[];
    environment_ids?: string[];
    workspace_ids?: string[];
  }) => {
    if (!project || busy) return;
    setBusy(true);
    setErr('');
    try {
      const r = await harnessFetch(`/api/harness/v1/projects/${encodeURIComponent(project.id)}`, {
        method: 'PATCH',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(patch),
      });
      if (!r.ok) throw new Error(await r.text());
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'The project was not saved.');
    } finally {
      setBusy(false);
    }
  }, [project, busy, load]);

  const harnessOptions = useMemo<ResourceOption[]>(() => harnesses.map((h) => ({
    id: h.id, label: h.name || h.id,
  })), [harnesses]);
  const environmentOptions = useMemo<ResourceOption[]>(() => environments.map((environment) => ({
    id: environment.id, label: environment.name || environment.slug || environment.id,
  })), [environments]);
  const workspaceOptions = useMemo<ResourceOption[]>(() => workspaces
    .filter((workspace) => workspace.id)
    .map((workspace) => ({ id: workspace.id, label: workspace.name || workspace.id })), [workspaces]);

  const linksDirty = !!project && (
    JSON.stringify(harnessIds) !== JSON.stringify(project.harnessIds)
    || JSON.stringify(environmentIds) !== JSON.stringify(project.environmentIds)
    || JSON.stringify(workspaceIds) !== JSON.stringify(project.workspaceIds)
  );

  const remove = useCallback(async () => {
    if (!project || busy) return;
    setBusy(true);
    setErr('');
    try {
      const r = await harnessFetch(`/api/harness/v1/projects/${encodeURIComponent(project.id)}`, { method: 'DELETE' });
      if (!r.ok) throw new Error(await r.text());
      router.push('/projects');
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'The project was not deleted.');
      setBusy(false);
    }
  }, [project, busy, router]);

  if (missing) {
    return (
      <section className="view is-active" id="view-project">
        <div className="page">
          <div className="page-header"><div><h1>Project</h1></div></div>
          <div className="notice">
            <iconify-icon icon="tabler:alert-triangle"></iconify-icon>
            <div><strong>Not available</strong>{err}</div>
          </div>
          <div><Link className="button" href="/projects">Back to projects</Link></div>
        </div>
      </section>
    );
  }

  return (
    <section className="view is-active" id="view-project">
      <div className="page">
        <div className="page-header">
          <div>
            <h1>{project ? project.name : 'Project'}</h1>
            {project?.description && <p>{project.description}</p>}
          </div>
          <div>
            <Link className="button" href="/projects">All projects</Link>
          </div>
        </div>

        {err && (
          <div className="notice">
            <iconify-icon icon="tabler:alert-triangle"></iconify-icon>
            <div><strong>Something went wrong</strong>{err}</div>
          </div>
        )}

        {!project ? <SkelRows rows={4} /> : (
          <>
            <div className="settings-form">
              <div className="form-section">
                <h2>Details</h2>
                <div className="field-stack">
                  <label htmlFor="wp-pd-name">Name</label>
                  <input
                    id="wp-pd-name"
                    defaultValue={project.name}
                    disabled={!project.canEdit || busy}
                    onBlur={(e) => { const v = e.target.value.trim(); if (v && v !== project.name) void save({ name: v }); }}
                  />
                  <label htmlFor="wp-pd-desc">Description</label>
                  <textarea
                    id="wp-pd-desc"
                    defaultValue={project.description}
                    rows={2}
                    disabled={!project.canEdit || busy}
                    onBlur={(e) => { const v = e.target.value.trim(); if (v !== project.description) void save({ description: v }); }}
                  />
                  {project.owner && <span>Owner: {project.isOwner ? 'you' : project.owner}</span>}
                  {project.createdAt ? <span>Created {when(project.createdAt)}</span> : null}
                </div>
              </div>
            </div>

            <div className="settings-form">
              <div className="form-section">
                <h2>Linked resources</h2>
                <p>Link resources already available to you. A project only stores references; it never changes their ownership or access.</p>
                <ResourcePicker
                  title="Harnesses"
                  empty="No accessible harnesses."
                  options={harnessOptions}
                  selectedIds={harnessIds}
                  onToggle={(id, checked) => setHarnessIds((ids) => toggleResourceId(ids, id, checked))}
                  disabled={!project.canEdit || busy}
                />
                <ResourcePicker
                  title="Environments"
                  empty="No accessible environments."
                  options={environmentOptions}
                  selectedIds={environmentIds}
                  onToggle={(id, checked) => setEnvironmentIds((ids) => toggleResourceId(ids, id, checked))}
                  disabled={!project.canEdit || busy}
                />
                <ResourcePicker
                  title="Workspaces"
                  empty="No accessible workspaces."
                  options={workspaceOptions}
                  selectedIds={workspaceIds}
                  onToggle={(id, checked) => setWorkspaceIds((ids) => toggleResourceId(ids, id, checked))}
                  disabled={!project.canEdit || busy}
                  loading={workspacesLoading}
                />
                <div>
                  <button
                    className="button"
                    disabled={!project.canEdit || busy || !linksDirty}
                    onClick={() => void save({ harness_ids: harnessIds, environment_ids: environmentIds, workspace_ids: workspaceIds })}
                  >
                    {busy ? 'Saving…' : 'Save linked resources'}
                  </button>
                </div>
              </div>
            </div>

            <div className="page-header"><div><h2>Activity</h2></div></div>
            {project.activity.length === 0 ? (
              <div className="notice">
                <iconify-icon icon="tabler:activity"></iconify-icon>
                <div><strong>Nothing yet</strong>Changes to this project will appear here.</div>
              </div>
            ) : (
              <div className="capability-list">
                {project.activity.map((e) => (
                  <div key={e.id} className="capability-row">
                    <span className="capability-icon"><iconify-icon icon="tabler:point"></iconify-icon></span>
                    <div className="capability-copy">
                      <strong>{e.kind.replace(/^project\./, '').replace(/\./g, ' ')}</strong>
                      <span>{e.summary}{e.at ? ` · ${when(e.at)}` : ''}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {project.canDelete && (
              <div>
                <button className="button" onClick={remove} disabled={busy}>
                  {busy ? 'Working…' : 'Delete this project'}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
