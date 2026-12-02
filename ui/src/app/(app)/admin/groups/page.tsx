// /admin/groups — the permission-group DIRECTORY.
//
// WHY THIS ROUTE EXISTS. The permission workspace used to be one page doing four jobs: the group
// list, the per-group permission editor, the group→member transfer, and the person-level effective
// permission inspection. Two of those are about a GROUP ("what is in analysts, who holds it") and
// two are about a PERSON ("what does this account actually reach"). Keeping both on one screen
// meant the subject changed as you scrolled, and every control on it competed for the same
// attention.
//
// The split is by SUBJECT, not by size: this route lists groups and owns the group-level write
// verbs — create, rename, delete — because each of those names, renames or removes a GROUP. The
// things that configure one named group (its capabilities, its members) are on /admin/groups/[name],
// where the group in question is the page's own subject instead of one row of forty.
//
// NOTHING HERE IS A NEW PRODUCT. Every request is one the gateway already served and the previous
// page already made: POST /permissions for a new group, PATCH /groups/{name} for a rename,
// DELETE /groups/{name} for a removal, GET /groups/{name}/members for the counts. §31 is satisfied
// by MOVEMENT — see routes-split.test.ts, which pins each verb to the route that owns it.
'use client';

import '../../../permissions.css';
import { useCallback, useEffect, useMemo, useState } from 'react';

import {
  createGroup, deleteGroup, fetchAssignments, fetchCatalog, groupMembers,
  myPermissions, NotYourSurface, renameGroup, type Assignment, type Catalog, type Group,
  type MyPermissions,
} from '@/lib/workplane-permissions';
import { byName } from '@/lib/permissions-view';
import { mayReachAdministrationSurface } from '@/lib/surface-access';

/** §14/§31/§32 — a non-blocking notification. Never a modal: a rejected rename is a routine event
 *  and must not interrupt whatever the operator was doing next. */
type Flash = { tone: 'error' | 'ok'; text: string } | null;

export default function GroupsPage() {
  // The GATEWAY's answer to "may this caller see the permissions surface", asked as a permission
  // rather than guessed from the role. Step 7 made the role question wrong in both directions: a
  // plain user granted `access_admin` is served, and an administrator holding no grants is not.
  const [mayAdministrate, setMayAdministrate] = useState<MyPermissions | null>(null);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [rows, setRows] = useState<Assignment[]>([]);
  // `loaded` separates "the catalog has not arrived" from "the catalog never arrived". During an
  // outage the old page rendered its shell with no heading and no error, which is indistinguishable
  // from concealment — the one thing this page must make obvious.
  const [loaded, setLoaded] = useState(false);
  const [err, setErr] = useState('');
  const [flash, setFlash] = useState<Flash>(null);
  /** §31 — one in-flight mutation at a time, for the same reason the editor has one: two writes
   *  issued from one screen must not interleave against the same store. */
  const [busy, setBusy] = useState(false);

  // ── §5.1 the add modal ────────────────────────────────────────────────────────────
  const [addOpen, setAddOpen] = useState(false);
  const [newGroupName, setNewGroupName] = useState('');

  // ── §6 the inline rename ─────────────────────────────────────────────────────────
  const [renaming, setRenaming] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');

  // ── §15 the delete confirmation ──────────────────────────────────────────────────
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);

  /** Member counts by group, read once per group. §15's delete rule is a question about
   *  membership, and a list that renders "…" beside a count it could have read is a page that has
   *  not answered its own question. A failure here is NOT fatal: the list must still render, with
   *  the count unknown, because refusing to show the groups at all would make a permissions
   *  problem look like an empty instance. */
  const [counts, setCounts] = useState<Record<string, number>>({});

  const fail = useCallback((message: string) => {
    setFlash({ tone: 'error', text: message });
  }, []);

  const load = useCallback(async () => {
    try {
      const [cat, list] = await Promise.all([fetchCatalog(), fetchAssignments()]);
      setCatalog(cat);
      setGroups(Array.isArray(cat?.groups) ? cat.groups : []);
      setRows(Array.isArray(list) ? list : []);
      setLoaded(true);
      setErr('');
    } catch (e) {
      // A 404 is concealment, not failure: repeating it here would re-announce a surface policy
      // says does not exist for this caller.
      if (e instanceof NotYourSurface) return;
      setLoaded(true);
      setErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  const loadCounts = useCallback(async () => {
    const names = groups.map((g) => g.name);
    if (!names.length) { setCounts({}); return; }
    const settled = await Promise.allSettled(names.map((n) => groupMembers(n)));
    const next: Record<string, number> = {};
    settled.forEach((r, i) => {
      if (r.status === 'fulfilled' && r.value) next[names[i]] = r.value.member_count;
    });
    setCounts(next);
  }, [groups]);

  useEffect(() => {
    let live = true;
    myPermissions()
      .then((p) => { if (live) setMayAdministrate(p); })
      .catch(() => { if (live) setMayAdministrate(null); });
    return () => { live = false; };
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { void loadCounts(); }, [loadCounts]);

  /**
   * Who holds each group, counted from the assignment rows ALREADY on screen.
   *
   * This list already reads `GET /groups/{name}/members` per group for the exact count, and
   * `fetchAssignments` for the person-level rows. Counting the rows a second time is the obvious
   * shortcut and it is wrong in one specific way: an assignment row can name a group this catalog
   * does not list, and `member_count` is the gateway's own answer while a row count is this page's
   * guess. §15's delete rule turns on the number, so the number must be the gateway's.
   */
  const assignedPeople = useMemo(() => {
    const out: Record<string, Set<string>> = {};
    for (const r of rows) {
      for (const g of r.groups ?? []) {
        (out[g] ??= new Set()).add(r.user);
      }
    }
    return out;
  }, [rows]);

  /** Every mutation funnels through here so §32's rule holds in one place: a failure converges back
   *  to the backend's own answer and says what failed, rather than leaving a row that looks
   *  renamed when the gateway never accepted it. */
  async function run(fn: () => Promise<void>, ok?: string) {
    setBusy(true); setErr(''); setFlash(null);
    try {
      await fn();
      if (ok) setFlash({ tone: 'ok', text: ok });
      await load();
      await loadCounts();
    } catch (e) {
      fail(e instanceof Error ? e.message : String(e));
      await load();
    } finally {
      setBusy(false);
    }
  }

  // ── §5.1 add ──────────────────────────────────────────────────────────────────────
  const submitNewGroup = () => {
    const name = newGroupName.trim();
    if (!name) return;
    void run(async () => {
      await createGroup(name, []);
      setNewGroupName('');
      setAddOpen(false);
    }, `Created “${name}”. Open it to add its permissions and members.`);
  };

  // ── §6 rename ────────────────────────────────────────────────────────────────────
  const commitRename = (name: string) => {
    const next = renameDraft.trim();
    setRenaming(null);
    setRenameDraft(name);
    if (!next || next === name) return;
    void run(async () => {
      const moved = await renameGroup(name, next);
      // §6 — say how many assignments moved, because a rename that quietly unassigned people is
      // not something to learn from a support ticket. The route reports the number it rewrote;
      // re-reading it with a second request could observe a different state than the rename did.
      setFlash({
        tone: 'ok',
        text: moved?.members
          ? `Renamed to “${moved.name}”. ${moved.members} assignment(s) updated.`
          : `Renamed to “${moved?.name ?? next}”.`,
      });
    }).catch(() => {
      // §6 — the previous name is already back in place above, and the failure says so rather than
      // leaving a renamed-looking row the gateway never accepted.
      void run(async () => {}, 'Could not rename the group. The previous name was kept.');
    });
  };

  // ── §15 delete ───────────────────────────────────────────────────────────────────
  const doDelete = (name: string) => {
    void run(async () => {
      await deleteGroup(name);
      setConfirmDelete(null);
    }, `Deleted “${name}”.`);
  };

  const names = useMemo(() => byName(groups.map((g) => g.name)), [groups]);

  // Nothing renders before the GATEWAY has answered; rendering then hiding would flash the whole
  // catalog at a caller who is not allowed to see it. `null` also means "not allowed", which is
  // what fails closed here.
  if (!mayReachAdministrationSurface(mayAdministrate)) return null;

  if (!loaded) {
    return (
      <section className="perm-page" id="view-admin-groups">
        <div className="page perm-page__scroll">
          <div className="page-header"><div><h1>Permission groups</h1></div></div>
          <div className="notice">
            <iconify-icon icon="tabler:loader" />
            <div>Loading the permission catalog…</div>
          </div>
        </div>
      </section>
    );
  }
  if (err && !catalog) {
    return (
      <section className="perm-page" id="view-admin-groups">
        <div className="page perm-page__scroll">
          <div className="page-header"><div><h1>Permission groups</h1></div></div>
          <div className="notice" role="alert">
            <iconify-icon icon="tabler:alert-triangle" />
            <div><strong>Could not load the permission catalog</strong>{err} Nothing has been changed.</div>
          </div>
          <section className="form-section">
            <div className="field-stack">
              <div className="field">
                <button className="button" type="button" onClick={() => { setErr(''); void load(); }}>
                  Try again
                </button>
              </div>
            </div>
          </section>
        </div>
      </section>
    );
  }

  return (
    <section className="perm-page" id="view-admin-groups">
      <div className="page perm-page__scroll">
        <div className="page-header">
          <div>
            <h1>Permission groups</h1>
            <p>A permission group is a reusable set of capabilities. Assigning the group grants
              everything in it, so access is changed on the group and reaches everyone who holds it
              at once. There are no per-user exceptions.</p>
          </div>
        </div>

        {flash ? (
          <div className="notice perm-flash" role="status" data-tone={flash.tone}>
            <iconify-icon icon={flash.tone === 'error' ? 'tabler:alert-triangle' : 'tabler:check'} />
            <div>{flash.text}</div>
          </div>
        ) : null}

        {/* One column, not two: with the editor and the transfer gone, a second column would hold
         * only a summary of the rows already listed beside it. */}
        <section className="perm-main" aria-label="Permission groups">
          <div className="perm-groups-view">
            <div className="perm-sectionhead">
              <h2 className="perm-sectionhead__title">Groups</h2>
              <button className="button primary" type="button" disabled={busy}
                onClick={() => { setNewGroupName(''); setAddOpen(true); }}>
                <iconify-icon icon="tabler:plus" /> Add group
              </button>
            </div>

            <div className="perm-list">
              {names.map((name) => {
                const g = groups.find((x) => x.name === name) as Group;
                const memberCount = counts[name];
                const permCount = g.permissions?.length ?? 0;
                const occupied = Boolean(memberCount);
                return (
                  <div className="perm-group" key={name}>
                    <div className="perm-group__identity">
                      {renaming === name ? (
                        /* §6 inline rename: Enter saves, Escape restores the previous name, and
                         * both buttons say the same thing so neither is a mystery. */
                        <>
                          <input className="perm-rename__input" value={renameDraft}
                            aria-label={`Rename ${name}`} autoFocus
                            onChange={(e) => setRenameDraft(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') { e.preventDefault(); commitRename(name); }
                              if (e.key === 'Escape') { e.preventDefault(); setRenameDraft(name); setRenaming(null); }
                            }} />
                          <button className="perm-rename__ok" type="button"
                            aria-label={`Save the new name for ${name}`} disabled={busy}
                            onClick={() => commitRename(name)}>
                            <iconify-icon icon="tabler:check" />
                          </button>
                          <button className="perm-rename__cancel" type="button"
                            aria-label={`Cancel renaming ${name}`}
                            onClick={() => { setRenameDraft(name); setRenaming(null); }}>
                            <iconify-icon icon="tabler:x" />
                          </button>
                        </>
                      ) : (
                        <>
                          {/* The name is a LINK, not a button. On this route the name's job is to take
                           * you to that group's own page; the capabilities are configured there.
                           * §7 made it a button because it opened a modal, and with no modal the
                           * honest control is a link — which also means it can be opened in a new
                           * tab and has a real href for a screen reader to read. */}
                          <a className="perm-group__name" href={`/admin/groups/${encodeURIComponent(name)}`}>
                            {name}
                          </a>
                          {/* The count stays a LINK too, so "how much is in here" and "open what is
                           * in here" are the same action at the same href — spelled as its own
                           * control so the size is visible without opening anything. */}
                          <a className="perm-group__count" href={`/admin/groups/${encodeURIComponent(name)}`}
                            aria-label={`Edit the ${permCount} permission(s) in ${name}`}>
                            {permCount === 0 ? '(0)' : `(${permCount})`}
                          </a>
                          {/* §6 — the pencil renames and NOTHING else. */}
                          <button className="perm-group__rename" type="button"
                            aria-label={`Rename ${name}`}
                            onClick={() => { setRenameDraft(name); setRenaming(name); }}>
                            <iconify-icon icon="tabler:pencil" />
                          </button>
                        </>
                      )}
                    </div>
                    <div className="perm-group__users">
                      {/* §5 — the user count. Undefined means the membership read has not answered,
                       * which is shown as "…" rather than as zero. */}
                      <span className="perm-group__usercount"
                        title={memberCount === undefined
                          ? 'Reading who holds this group…'
                          : occupied
                            ? 'This group cannot be deleted because it is assigned to users.'
                            : 'Not assigned to anyone.'}>
                        {memberCount === undefined ? '…' : memberCount} user{memberCount === 1 ? '' : 's'}
                      </span>
                      <a className="button" href={`/admin/groups/${encodeURIComponent(name)}`}>
                        Open
                      </a>
                      {/* §15 — delete is unavailable while people hold the group, and confirmed when
                       * it is available. The reason is in the title too, because a disabled
                       * control with no explanation is §26's "state by absence". */}
                      <button className="button" type="button"
                        disabled={busy || g.builtin || Boolean(memberCount)}
                        title={g.builtin
                          ? 'A built-in group is part of the product.'
                          : occupied
                            ? 'This group cannot be deleted because it is assigned to users.'
                            : `Delete “${name}”`}
                        onClick={() => setConfirmDelete(name)}>
                        Delete
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>

            {/* §24 — the no-groups state says what is actually empty and offers the fix. */}
            {!groups.length ? (
              <div className="perm-empty">
                <p><strong>No permission groups yet.</strong></p>
                <p>Create the first one to start defining access.</p>
                <button className="button primary" type="button"
                  onClick={() => { setNewGroupName(''); setAddOpen(true); }}>
                  <iconify-icon icon="tabler:plus" /> Add Permission Group
                </button>
              </div>
            ) : null}
          </div>
        </section>

        {/* ── §5.1 the add modal: a NAME, and nothing else ──────────────────────
         * Creating a group and configuring it are separate acts, so this dialog holds one input and
         * no capability controls at all. A single combined form is what makes a permission page
         * feel like a settings form, and it is the workflow §5.1 separates on purpose. */}
        {addOpen ? (
          <div className="modal-backdrop" onClick={() => setAddOpen(false)}>
            <div className="modal perm-modal" role="dialog" aria-modal="true"
              aria-labelledby="permAddTitle"
              onClick={(e) => e.stopPropagation()}>
              <div className="modal-header">
                <h2 id="permAddTitle">Add a permission group</h2>
                <button className="modal-close" type="button" aria-label="Close"
                  onClick={() => setAddOpen(false)}>
                  <iconify-icon icon="tabler:x" />
                </button>
              </div>
              <div className="modal-body">
                <div className="field">
                  <label htmlFor="permNewGroupName">Group name</label>
                  <input id="permNewGroupName" value={newGroupName} autoFocus
                    onChange={(e) => setNewGroupName(e.target.value)}
                    onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); submitNewGroup(); } }} />
                  <span className="field-help">
                    The group starts empty. Open it afterwards to add permissions and members.
                  </span>
                </div>
                <div className="modal-actions">
                  <button className="button" type="button" onClick={() => setAddOpen(false)}>Cancel</button>
                  <button className="button primary" type="button"
                    disabled={busy || !newGroupName.trim()} onClick={submitNewGroup}>
                    {busy ? 'Creating…' : 'Create'}
                  </button>
                </div>
              </div>
            </div>
          </div>
        ) : null}

        {/* ── §15 the delete confirmation ────────────────────────────────────────
         * Confirming a delete is the one place a modal is right: the action is not reversible and
         * the operator is one click from losing a group's whole definition. */}
        {confirmDelete ? (
          <div className="modal-backdrop" onClick={() => setConfirmDelete(null)}>
            <div className="modal perm-modal perm-confirm-delete" role="alertdialog" aria-modal="true"
              aria-labelledby="permDeleteTitle"
              onClick={(e) => e.stopPropagation()}>
              <div className="modal-header">
                <h2 id="permDeleteTitle">Delete “{confirmDelete}”?</h2>
                <button className="modal-close" type="button" aria-label="Close"
                  onClick={() => setConfirmDelete(null)}>
                  <iconify-icon icon="tabler:x" />
                </button>
              </div>
              <div className="modal-body">
                <p>This group grants nothing to anyone, so deleting it changes no one’s access.
                  The name is released for reuse.</p>
                <div className="modal-actions">
                  <button className="button" type="button" onClick={() => setConfirmDelete(null)}>
                    Cancel
                  </button>
                  <button className="button primary" type="button" disabled={busy}
                    onClick={() => doDelete(confirmDelete)}>
                    {busy ? 'Deleting…' : 'Delete group'}
                  </button>
                </div>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}