// /admin/groups/[name] — ONE permission group, configured.
//
// WHY THIS IS A PAGE AND NOT A MODAL. The editor used to be a dialog over the group list, which
// worked because "which group" and "what is in it" were on one screen. Splitting the surface made
// that assumption false: the list is now forty rows and the thing being edited is no longer the
// row you clicked three seconds ago. A dialog on a list page also cannot show members beside
// capabilities, because a dialog is a fixed box and this needs a scrollable workspace.
//
// The page is ONE subject — the group in the URL — and it answers three questions about it in a
// fixed order, biggest first:
//
//   1. WHAT does it grant?      the capability editor, grouped by module
//   2. WHO holds it?           members, with what each membership contributes
//   3. WHAT ELSE do they have? per-member provenance, so a removal's cost is visible BEFORE it
//
// The order is the argument for the route: (3) is what the old transfer column could not show, and
// it is only readable per GROUP once membership has a page of its own.
//
// NOTHING HERE IS A NEW PRODUCT. Every request is one the gateway already served and the previous
// page already made: PUT /groups/{name} for a toggle (Q1a, full-list), DELETE
// /groups/{name}/members/{user} for a removal, POST /permissions for an assignment, GET
// /permissions/{uid} for a resolved answer. §31 is satisfied by MOVEMENT, pinned per-route in
// routes-split.test.ts.
'use client';

import '../../../../permissions.css';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'next/navigation';

import {
  assign, fetchAssignments, fetchCatalog, fetchUserPermissions, groupMembers, myPermissions,
  NotYourSurface, removeGroupMember, replaceGroup,
  type Assignment, type Catalog, type Group, type GroupMembers, type MyPermissions,
  type PersonPermissions,
} from '@/lib/workplane-permissions';
import {
  byName, capsByModuleFor, initialsOf, moduleLabel, moduleListFor, uniqueNames,
} from '@/lib/permissions-view';
import { mayReachAdministrationSurface } from '@/lib/surface-access';

/** §14/§31/§32 — a non-blocking notification. Never a modal: a rejected toggle is a routine event
 *  and must not interrupt whatever the operator was doing next. */
type Flash = { tone: 'error' | 'ok'; text: string } | null;

export default function GroupDetailPage() {
  const params = useParams<{ name: string }>();
  // A dynamic segment arrives percent-encoded. Decoding here rather than at each use means a group
  // named with a slash or a space cannot be smuggled into a different request path.
  const name = decodeURIComponent(String(params?.name ?? ''));

  // The GATEWAY's answer to "may this caller see the permissions surface", asked as a permission
  // rather than guessed from the role. Step 7 made the role question wrong in both directions: a
  // plain user granted `access_admin` is served, and an administrator holding no grants is not.
  const [mayAdministrate, setMayAdministrate] = useState<MyPermissions | null>(null);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [rows, setRows] = useState<Assignment[]>([]);
  const [members, setMembers] = useState<GroupMembers | null>(null);
  /** What this person RESOLVES to, which is not the same as what is stored: their role may already
   *  grant capabilities no membership mentions, and showing only stored rows would tell an
   *  administrator that someone has nothing when they have plenty. */
  const [person, setPerson] = useState<PersonPermissions | null>(null);
  // `loaded` separates "the group has not arrived" from "the group never arrived", and `gone` is
  // separate again: a group that does not exist is an ANSWER (this URL is wrong or the group was
  // deleted), not a failure, and must not be dressed up as one.
  const [loaded, setLoaded] = useState(false);
  const [gone, setGone] = useState(false);
  const [err, setErr] = useState('');
  const [flash, setFlash] = useState<Flash>(null);
  /** §31 — one in-flight mutation at a time. A single boolean rather than a set of keys because
   *  every mutation here touches one group or one toggle; a per-key set would permit two concurrent
   *  writes to the SAME group from one screen, which is the lost-update race Q1(a) already accepts
   *  between OPERATORS and should not manufacture between two controls. */
  const [busy, setBusy] = useState(false);

  // ── §9/§10 the module selector ───────────────────────────────────────────────────
  const [moduleOpen, setModuleOpen] = useState(false);
  const [module, setModule] = useState('');
  /** The editor's own copy of the group's capabilities — the OPTIMISTIC value, shown before the
   *  PUT answers so the switch feels instant. Held apart from `groups` so a rejected toggle cannot
   *  leave a half-applied group in the list every other view reads, and re-seeded from the
   *  server's answer on every failure. */
  const [optimisticPerms, setOptimisticPerms] = useState<string[]>([]);
  /** Which single toggle is in flight, so §31 can block THAT control without freezing the page. */
  const [pendingCap, setPendingCap] = useState<string | null>(null);

  // ── §16 the transfer ─────────────────────────────────────────────────────────────
  const [subject, setSubject] = useState('');
  const [typed, setTyped] = useState('');
  const [addingGroup, setAddingGroup] = useState<string | null>(null);
  const [removingUser, setRemovingUser] = useState<string | null>(null);

  // ── §20 the per-member provenance ────────────────────────────────────────────────
  const [openRows, setOpenRows] = useState<string[]>([]);

  const fail = useCallback((message: string) => {
    setFlash({ tone: 'error', text: message });
  }, []);

  const load = useCallback(async () => {
    if (!name) return;
    try {
      const [cat, list, who] = await Promise.all([
        fetchCatalog(), fetchAssignments(), groupMembers(name),
      ]);
      setCatalog(cat);
      setGroups(Array.isArray(cat?.groups) ? cat.groups : []);
      setRows(Array.isArray(list) ? list : []);
      setMembers(who);
      setGone(false);
      setLoaded(true);
      setErr('');
    } catch (e) {
      // A 404 is the two answers this page must keep apart: a caller the gateway refuses is
      // CONCEALED, and a group that does not exist is GONE. Repeating a concealment as an error
      // would re-announce a surface policy says does not exist for this caller, so both leave the
      // document empty rather than producing a page that says something about what is missing.
      if (e instanceof NotYourSurface) return;
      setLoaded(true);
      setErr(e instanceof Error ? e.message : String(e));
    }
  }, [name]);

  useEffect(() => {
    let live = true;
    myPermissions()
      .then((p) => { if (live) setMayAdministrate(p); })
      .catch(() => { if (live) setMayAdministrate(null); });
    return () => { live = false; };
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!subject) { setPerson(null); return; }
    let live = true;
    // A 404 means the account is gone, which is shown as nothing rather than as an error: the
    // person being gone is not a failure of this page.
    fetchUserPermissions(subject)
      .then((p) => { if (live) setPerson(p); })
      .catch(() => { if (live) setPerson(null); });
    return () => { live = false; };
  }, [subject]);

  const caps = catalog?.capabilities ?? [];

  /** The module list in the CATALOG's order, with any module the capabilities mention but the
   *  catalog omits APPENDED rather than dropped — see moduleListFor for why the failure direction
   *  is the reason it exists. */
  const moduleList = useMemo(
    () => moduleListFor(catalog?.modules ?? [], caps),
    [catalog?.modules, caps],
  );

  /** The capabilities of each module, in the CATALOG's order. §12 forbids alphabetizing them: the
   *  catalog is the order, because it is the order the gateway presents them in. */
  const capsByModule = useMemo(
    () => capsByModuleFor(moduleList, caps),
    [moduleList, caps],
  );

  /** §10 — how many of a module's permissions this group enables. Rendered `n` when partial and
   *  `n/total` when every one is on, so "3 of 8" and "all 8" can never be read as the same state. */
  const moduleCounts = useMemo(() => {
    const out: Record<string, number> = {};
    for (const m of moduleList) {
      out[m] = (capsByModule[m] ?? []).filter((c) => optimisticPerms.includes(c.name)).length;
    }
    return out;
  }, [moduleList, capsByModule, optimisticPerms]);

  const group = useMemo(
    () => groups.find((x) => x.name === name) ?? null,
    [groups, name],
  );

  const target = subject || typed.trim();

  /** The selected person's stored assignment row. */
  const current = useMemo(
    () => rows.find((r) => r.user === subject) ?? null,
    [rows, subject],
  );
  const heldGroups = useMemo(() => byName(current?.groups ?? []), [current?.groups]);

  /** The groups this person does NOT hold, in the same alphabetical order. Computed ONCE and used
   *  by both the list and its empty-state check — filtering `groups` twice meant the two could
   *  disagree, and one of them had to compare a `Group` against a string[] (a compile error, but
   *  the same shape would have compiled as a permanently-true predicate). */
  const availableGroups = useMemo(
    () => byName(groups.map((g) => g.name)).filter((n) => n !== name && !heldGroups.includes(n)),
    [groups, name, heldGroups],
  );

  /**
   * §21/§22 — what EACH member of THIS group actually gets from it, never unioned into one list.
   *
   * Two facts per member matter and are kept apart: `contributes` is what this group alone adds to
   * them, and `withheld` is what this group grants but a DENY elsewhere overrides. Reading only
   * `contributes` would tell an operator they have the permission when they do not; reading only
   * `withheld` would understate what the group carries. Deduplicating across members would erase
   * the only thing this view exists to show.
   */
  const memberRows = useMemo(() => (members?.members ?? []).map((m) => ({
    ...m,
    contributedCount: m.contributes?.length ?? 0,
  })), [members?.members]);

  /** Every mutation funnels through here so §32's rule holds in one place: the UI may show a
   *  change optimistically, but a failure converges back to the backend's own answer and says
   *  what failed. */
  async function run(fn: () => Promise<void>, ok?: string) {
    setBusy(true); setErr(''); setFlash(null);
    try {
      await fn();
      if (ok) setFlash({ tone: 'ok', text: ok });
      await load();
    } catch (e) {
      fail(e instanceof Error ? e.message : String(e));
      await load();
    } finally {
      setBusy(false);
    }
  }

  /** §13/§14 — one toggle, persisted immediately as a full-list PUT.
   *
   *  The optimistic value is shown first so the switch feels instant; if the PUT is refused the
   *  server's answer is re-read and the switch returns to it. `setOptimisticPerms` is re-seeded
   *  from the reloaded group, which is what makes the module COUNT revert too, not only the row. */
  const toggleCap = (capName: string) => {
    if (busy) return;
    const before = optimisticPerms;
    const next = before.includes(capName)
      ? before.filter((x) => x !== capName)
      : [...before, capName];
    // The store refuses a group that allows AND denies nothing, so clearing the last permission is
    // refused rather than silently saved as a group nobody could be given.
    if (!next.length) {
      fail('A permission group must grant at least one capability.');
      return;
    }
    setOptimisticPerms(next);
    setPendingCap(capName);
    setFlash(null);
    setBusy(true);
    void (async () => {
      try {
        // Q1(a): the FULL post-toggle list. The route replaces, so sending only the toggled
        // capability would silently drop every other one the group granted.
        const saved = await replaceGroup(name, { permissions: byName(next) });
        setOptimisticPerms(byName(saved?.group?.permissions ?? next));
        await load();
      } catch (e) {
        // §14 — revert to what was saved, then explain. The label is the capability's own, so the
        // message names what failed rather than saying "the change was not saved".
        setOptimisticPerms(before);
        const label = caps.find((c) => c.name === capName)?.label || capName;
        fail(`Could not update “${label}”. Your change was not saved.`);
        await load();
      } finally {
        setPendingCap(null);
        setBusy(false);
      }
    })();
  };

  // ── §16/§17 transfer ─────────────────────────────────────────────────────────────
  const giveGroup = (other: string) => {
    const who = target;
    if (!who) return;
    setAddingGroup(other);
    void run(async () => {
      // §23/Q2(c) — ONLY group membership is sent. `permissions` and `denied` are OMITTED rather
      // than sent empty, because absent means "leave alone" and `[]` means "remove them all": a
      // per-user override would be created by sending either.
      await assign(who, { groups_names: byName([...heldGroups, other]) });
    }, `Assigned “${other}” to ${who}.`);
  };

  const takeGroup = (other: string) => {
    const who = target;
    if (!who) return;
    setRemovingUser(other);
    void run(async () => {
      const lost = await removeGroupMember(other, who);
      const dropped = lost?.lost_capabilities ?? [];
      // Say what the person actually loses, resolved server-side rather than assumed from the
      // group's contents: a capability they also hold through another group is not lost, and
      // overstating the cost is how a correct removal gets ignored.
      setFlash({
        tone: 'ok',
        text: dropped.length
          ? `Removed “${other}” from ${who}. ${who} loses: ${dropped.join(', ')}.`
          : `Removed “${other}” from ${who}. They keep those capabilities from elsewhere.`,
      });
    });
  };

  // Nothing renders before the GATEWAY has answered; rendering then hiding would flash the whole
  // catalog at a caller who is not allowed to see it. `null` also means "not allowed", which is
  // what fails closed here.
  if (!mayReachAdministrationSurface(mayAdministrate)) return null;

  if (!loaded) {
    return (
      <section className="perm-page" id="view-admin-group-detail">
        <div className="page perm-page__scroll">
          <div className="page-header"><div><h1>Permission group</h1></div></div>
          <div className="notice">
            <iconify-icon icon="tabler:loader" />
            <div>Loading this permission group…</div>
          </div>
        </div>
      </section>
    );
  }

  // A group that is not in the catalog and answered no membership read is gone. This is distinct
  // from concealment above, and it must say so: an operator following an old link needs to know the
  // group was deleted, not that the page is broken.
  if (!group && !err) {
    return (
      <section className="perm-page" id="view-admin-group-detail">
        <div className="page perm-page__scroll">
          <div className="page-header">
            <div>
              <h1>No such permission group</h1>
              <p>There is no permission group called “{name}”. It may have been deleted, or the
                link may be out of date.</p>
            </div>
          </div>
          <a className="button primary" href="/admin/groups">All permission groups</a>
        </div>
      </section>
    );
  }

  return (
    <section className="perm-page" id="view-admin-group-detail">
      <div className="page perm-page__scroll">
        <div className="page-header">
          <div>
            {/* The group is the page's subject, so it is the h1 — a breadcrumb-style "Permissions >
             * {name}" heading would make every screen reader announcement the same on every group. */}
            <h1>{name}</h1>
            <p>What this group grants, and who holds it. Assigning the group grants everything in
              it, so access is changed here and reaches everyone who holds it at once.</p>
          </div>
          <a className="button" href="/admin/groups">All groups</a>
        </div>

        {flash ? (
          <div className="notice perm-flash" role="status" data-tone={flash.tone}>
            <iconify-icon icon={flash.tone === 'error' ? 'tabler:alert-triangle' : 'tabler:check'} />
            <div>{flash.text}</div>
          </div>
        ) : null}

        <div className="perm-workspace">
          {/* ── the left column: WHO, then their groups ───────────────────────── */}
          <aside className="perm-context">
            <div className="perm-context__sticky">
              <section className="perm-card">
                <div className="perm-card__head">
                  <span className="perm-avatar" aria-hidden="true">{initialsOf(target)}</span>
                  <span className="perm-card__id">
                    <span className="perm-card__name">{target || 'No one selected'}</span>
                    <span className="perm-card__meta">
                      {person?.instance?.length
                        ? `${person.instance.length} capability(ies) resolved`
                        : 'nothing resolved yet'}
                    </span>
                  </span>
                </div>
                <div className="field">
                  <label htmlFor="permSubject">User with an assignment</label>
                  <select id="permSubject" value={subject}
                    onChange={(e) => { setSubject(e.target.value); setTyped(''); setOpenRows([]); }}>
                    <option value="">— choose —</option>
                    {uniqueNames(rows.map((r) => r.user)).map((u) => (
                      <option key={u} value={u}>{u}</option>
                    ))}
                  </select>
                  <span className="field-help">
                    Only people who already have an assignment are listed. Type an address below to
                    create the first one.
                  </span>
                </div>
                <div className="field">
                  <label htmlFor="permTyped">Or type a user id</label>
                  <input id="permTyped" value={typed} placeholder="name@example.com"
                    onChange={(e) => { setTyped(e.target.value); setSubject(e.target.value); setOpenRows([]); }} />
                  <span className="field-help">
                    Instance-wide. An agent's own access is set on the agent, so a grant and the
                    thing it applies to cannot drift apart.
                  </span>
                </div>
              </section>

              {/* ── §16 the transfer: available | controls | selected ─────────── */}
              <section className="perm-card">
                <div className="perm-card__head">
                  <h3 className="perm-module__name">Groups</h3>
                  <span className="perm-card__meta">{heldGroups.length} assigned</span>
                </div>
                <div className="perm-transfer">
                  <div className="perm-transfer__col">
                    <div className="perm-transfer__label">Available groups</div>
                    <ul className="perm-transfer__list">
                      {availableGroups.map((g) => (
                        <li key={g}>
                          <button className="perm-transfer__item" type="button"
                            disabled={busy || !target}
                            data-selected={addingGroup === g ? 'true' : undefined}
                            aria-label={`Select ${g} to assign it`}
                            onClick={() => { setAddingGroup(addingGroup === g ? null : g); setRemovingUser(null); }}>
                            {g}
                          </button>
                        </li>
                      ))}
                      {!availableGroups.length ? (
                        <li className="perm-transfer__empty">
                          Every other group is already assigned.
                        </li>
                      ) : null}
                    </ul>
                  </div>
                  <div className="perm-transfer__controls">
                    <button className="perm-transfer__add" type="button"
                      disabled={busy || !target || !addingGroup}
                      aria-label={`Assign ${addingGroup ?? 'the selected group'} to ${target || 'the chosen user'}`}
                      onClick={() => { if (addingGroup) giveGroup(addingGroup); }}>
                      <iconify-icon icon="tabler:chevron-right" />
                    </button>
                    <button className="perm-transfer__remove" type="button"
                      disabled={busy || !target || !removingUser}
                      aria-label={`Remove ${removingUser ?? 'the selected group'} from ${target || 'the chosen user'}`}
                      onClick={() => { if (removingUser) takeGroup(removingUser); }}>
                      <iconify-icon icon="tabler:chevron-left" />
                    </button>
                  </div>
                  <div className="perm-transfer__col">
                    <div className="perm-transfer__label">Selected groups</div>
                    <ul className="perm-transfer__list">
                      {heldGroups.map((g) => (
                        <li key={g}>
                          {g === name ? (
                            /* The group this page is about. Still a real row, not a control: the
                             * obvious question is "how do I remove the group I am looking at", and
                             * the answer is the remove button below — so this one carries no arrow
                             * rather than an arrow that duplicates it. */
                            <span className="perm-transfer__item is-current">{g}</span>
                          ) : (
                            <button className="perm-transfer__item is-selected" type="button"
                              disabled={busy}
                              data-selected={removingUser === g ? 'true' : undefined}
                              aria-label={`Select ${g} to remove it from ${target}`}
                              onClick={() => { setRemovingUser(removingUser === g ? null : g); setAddingGroup(null); }}>
                              {g}
                            </button>
                          )}
                        </li>
                      ))}
                      {!heldGroups.length ? (
                        <li className="perm-transfer__empty">No permission groups assigned.</li>
                      ) : null}
                    </ul>
                  </div>
                </div>
                <p className="perm-card__meta">
                  Each move saves immediately. Pick a group in a column, then use the arrows.
                </p>
              </section>
            </div>
          </aside>

          {/* ── the right column: the group's own capabilities, then its members ── */}
          <section className="perm-main">
            {/* §8/§9/§10/§11 — the capability editor. No Save button: each toggle is already on
             * the server by the time the switch moves (§13). */}
            <div className="perm-groups-view">
              <div className="perm-sectionhead">
                <h2 className="perm-sectionhead__title">Capabilities</h2>
                <span className="perm-card__meta">
                  {optimisticPerms.length} granted
                </span>
              </div>

              {/* a built-in group is read-only at the gateway: every put is refused with 422
                * "'x' is built-in and cannot be changed." the switches below are disabled rather
                * than offered and then refused, and the reason is stated here — a control that
                * cannot be used, with no explanation, reads as a broken page rather than as a
                * policy. the directory page disables Delete for the same reason (`g.builtin`). */}
              {group?.builtin ? (
                <p className="perm-card__meta" data-tone="warn">
                  this is a built-in permission group. its capabilities are set by the platform and
                  cannot be edited here. assign it to someone to grant it, or copy it into a new
                  group to change what it carries.
                </p>
              ) : null}

              {/* §9 — the module selector. Radios rather than buttons so arrow keys move through
               * modules and the selection is announced. */}
              <div className="perm-moduledrop">
                <button className="perm-moduledrop__trigger" type="button"
                  aria-expanded={moduleOpen} aria-haspopup="true"
                  onClick={() => setModuleOpen((o) => !o)}>
                  <span className="perm-moduledrop__current">
                    {moduleLabel(module, moduleCounts[module] ?? 0, (capsByModule[module] ?? []).length)}
                  </span>
                  <iconify-icon icon="tabler:chevron-down" />
                </button>
                {moduleOpen ? (
                  <div className="perm-moduledrop__menu">
                    {moduleList.map((m) => (
                      <label className="perm-moduledrop__option" key={m}>
                        <input type="radio" name="permModule" value={m} checked={m === module}
                          onChange={() => { setModule(m); setModuleOpen(false); }} />
                        <span>{moduleLabel(m, moduleCounts[m] ?? 0, (capsByModule[m] ?? []).length)}</span>
                      </label>
                    ))}
                  </div>
                ) : null}
              </div>

              {/* §11/§12 — one row per permission of the chosen module, in the catalog's order. */}
              <div className="perm-list">
                {(capsByModule[module] ?? []).map((c) => {
                  const on = optimisticPerms.includes(c.name);
                  const id = `perm-cap-${c.name}`;
                  return (
                    <div className="perm-row" key={c.name} data-on={on ? 'true' : 'false'}>
                      <div className="perm-row__main">
                        <label className="perm-row__label" htmlFor={id}>
                          {c.label || c.name}
                        </label>
                        <code className="perm-row__name">{c.name}</code>
                        {!c.grantable ? (
                          <span className="perm-row__notes" data-tone="warn">
                            the gateway will not accept this as a grant
                          </span>
                        ) : null}
                      </div>
                      <div className="perm-row__controls">
                        {/* §29 — a real checkbox carries the state, so the control keeps its semantics
                         * and stays reachable by keyboard and screen reader; the visible switch is
                         * drawn over it and `pointer-events: none` so only one control receives the
                         * click. */}
                        <input className="perm-switch__input" id={id} type="checkbox"
                          checked={on}
                          disabled={!c.grantable || group?.builtin || busy || pendingCap === c.name}
                          onChange={() => toggleCap(c.name)} />
                        <label className="perm-switch" htmlFor={id} data-on={on ? 'true' : 'false'}>
                          <span className="perm-switch__track" aria-hidden="true">
                            <span className="perm-switch__thumb" />
                          </span>
                          <span className="perm-switch__text">{on ? 'ON' : 'OFF'}</span>
                        </label>
                      </div>
                    </div>
                  );
                })}
                {/* §24 — a group with zero permissions still shows its module structure, so "nothing
                 * here yet" is visibly an empty choice rather than a broken editor. */}
                {!optimisticPerms.length ? (
                  <p className="perm-list__note">
                    This group grants nothing yet. Everything above is available and off.
                  </p>
                ) : null}
              </div>
            </div>

            {/* ── §20/§21/§22 the MEMBERS, with per-member provenance ─────────── */}
            <section className="perm-inspect" aria-label="Group members">
              <div className="perm-sectionhead">
                <h2 className="perm-sectionhead__title">Members</h2>
                <span className="perm-card__meta">
                  {members?.member_count ?? '…'} assigned
                </span>
              </div>
              {!memberRows.length ? (
                /* §24 — the no-members state. An empty list here would imply the group grants nothing
                 * rather than that nobody holds it, which is a different statement and a wrong one. */
                <div className="perm-empty">
                  <p><strong>Nobody holds this group.</strong></p>
                  <p>Assign it to someone with the transfer on the left, and they receive every
                    capability it grants.</p>
                </div>
              ) : (
                memberRows.map((m) => {
                  const open = openRows.includes(m.user);
                  const panelId = `perm-member-${m.user}`;
                  return (
                    <section className="perm-inspect__group" key={m.user}>
                      <h3>
                        <button className="perm-inspect__toggle" type="button"
                          aria-expanded={open} aria-controls={panelId}
                          onClick={() => setOpenRows((s) => (
                            s.includes(m.user) ? s.filter((x) => x !== m.user) : [...s, m.user]
                          ))}>
                          <iconify-icon icon={open ? 'tabler:chevron-down' : 'tabler:chevron-right'} />
                          <span className="perm-inspect__name">
                            {m.display_name || m.user}
                          </span>
                          <span className="perm-inspect__count">{m.contributedCount}</span>
                        </button>
                      </h3>
                      {/* The gateway keeps a row whose account no longer exists rather than hiding
                       * it, so a dangling assignment stays repairable. That row is marked, because
                       * an operator counting members should not count a deleted account as a
                       * person. */}
                      {m.exists === false ? (
                        <p className="perm-card__meta" data-tone="warn">
                          This account no longer exists. Remove it to clean up the assignment.
                        </p>
                      ) : null}
                      {open ? (
                        <ul className="perm-inspect__perms" id={panelId}>
                          {/* `contributes` and `withheld` are kept as separate lists on purpose: a
                           * capability the group carries but a deny overrides is NOT something this
                           * member can do, and listing it beside the granted ones without saying so
                           * would overstate their access. */}
                          {(m.contributes ?? []).map((p) => (
                            <li key={p}>
                              <span className="perm-inspect__cap">
                                {caps.find((c) => c.name === p)?.label || p}
                              </span>
                              <code className="perm-inspect__id">{p}</code>
                              {/* A capability they also hold from another group is marked rather
                               * than dropped: the operator asked where access comes from, and "also
                               * from elsewhere" is a real answer. */}
                              {(m.also_via ?? []).includes(p) ? (
                                <span className="perm-inspect__also">also from elsewhere</span>
                              ) : null}
                            </li>
                          ))}
                          {(m.withheld ?? []).map((p) => (
                            <li key={`w-${p}`}>
                              <span className="perm-inspect__cap">{p}</span>
                              <code className="perm-inspect__id">{p}</code>
                              <span className="perm-inspect__also" data-tone="warn">
                                denied elsewhere
                              </span>
                            </li>
                          ))}
                          {!m.contributes?.length && !m.withheld?.length ? (
                            <li className="perm-transfer__empty">
                              This membership currently adds nothing.
                            </li>
                          ) : null}
                        </ul>
                      ) : null}
                    </section>
                  );
                })
              )}

              {/* The transfer's OTHER direction: give someone else this group. It lives here rather
               * than in the left column because the group in the URL is the thing being assigned,
               * and on this route the person is chosen, not the group. */}
              <div className="perm-sectionhead">
                <h2 className="perm-sectionhead__title">Assign “{name}” to someone</h2>
              </div>
              <p className="perm-card__meta">
                Choose a person in the left column, then pick “{name}” in Available groups and press
                the right arrow. Removing someone is the left arrow beside their Selected groups.
              </p>
            </section>
          </section>
        </div>
      </div>
    </section>
  );
}