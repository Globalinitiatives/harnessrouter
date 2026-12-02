'use client';

// The stylesheet import matters more here than anywhere else in the app: Next scopes CSS to the
// module that imports it, so a page that USES users-* classes without importing users.css renders
// completely unstyled and reports nothing — no build error, no test failure, no console message.
// The directory at /admin/users imports it; these two routes do not inherit from it.
import '../../../../users.css';
// One user: identity, role, status, group membership, effective permissions.
//
// WHY THE DETAIL IS ITS OWN ROUTE. The directory row carried a role select and a disable toggle
// inline, so every row was a form. Configuring one person meant scrolling a table, and the table
// re-rendered around them. On a detail route the person is the subject and the operations have room.
//
// The operations are MOVED, not duplicated: create lives on /admin/users/new, and role-change and
// disable live here. Both are the same PATCH to the same admin base with the same field names, so
// nothing about the write contract changed — only where it is issued from (§31).

import { useEffect, useMemo, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import {
  canAdminister,
  fetchAvailableRoles,
  fetchWorkplaneUser,
  type Role,
} from '@/lib/workplane-users';

/** A human label for a role, derived ONLY from the gateway's role list. Presentational
 *  capitalisation, not a new role — §2 forbids inventing vocabulary. Defined here for the same
 *  reason the list page defines it: `workplane-users.ts` does not export it, and importing a
 *  label helper that does not exist is a build error rather than a small duplication. */
const roleLabel = (r: Role): string => r.charAt(0).toUpperCase() + r.slice(1);
import {
  fetchAssignments,
  fetchUserPermissions,
  type PersonPermissions,
} from '@/lib/workplane-permissions';
import { harnessFetch } from '@/lib/hfetch';

const ADMIN = '/api/harness/v1/admin/users';

/** The gateway's own serialization (workplane_users.User.to_json). */
interface Row {
  id: string;
  org: string;
  role: Role;
  displayName: string;
  createdAt: number;
  disabledAt: number | null;
}

const FALLBACK: readonly Role[] = ['user', 'manager', 'administrator'];

export default function UserDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  // A dynamic segment arrives percent-encoded. Decoding here rather than at the call site means a
  // user id containing a slash or an at-sign cannot be smuggled into a different request path.
  const id = decodeURIComponent(String(params?.id ?? ''));

  const [me, setMe] = useState<Awaited<ReturnType<typeof fetchWorkplaneUser>>>(null);
  const [row, setRow] = useState<Row | null>(null);
  const [roles, setRoles] = useState<readonly Role[]>(FALLBACK);
  const [perms, setPerms] = useState<PersonPermissions | null>(null);
  const [groups, setGroups] = useState<string[]>([]);
  const [err, setErr] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [missing, setMissing] = useState(false);

  // Every hook above the concealment guards. A hook below them makes the hook count depend on
  // `me`, and React throws "Rendered more hooks than during the previous render" the moment the
  // first fetch resolves — the page dies for the administrator too.
  // WHY THIS READS THE DIRECTORY AND NOT /admin/users/{id}.
  //
  // There is no read-by-id route on the gateway. `/v1/admin/users/{uid}` is declared for PATCH and
  // DELETE only, so `harnessFetch(`${ADMIN}/${encodeURIComponent(id)}`)` answered 405 on every visit
  // to this page. Nothing caught it but a browser: the call type-checked, the route compiled, every
  // source suite was green, and the audit reported
  // `non-2xx responses: 405 .../admin/users/sam%40example.com`.
  //
  // The directory is the read. `GET /v1/admin/users` returns the same `to_json` shape this page
  // already declares as `Row` -- org, role, displayName, createdAt, disabledAt -- plus every other
  // account, so selecting the one row that matches is exact rather than approximate. On a self-hosted
  // instance the directory is tens of rows, so filtering in memory costs nothing and needs no
  // endpoint that does not exist.
  const load = useMemo(() => async () => {
    const res = await harnessFetch(ADMIN);
    if (!res.ok) {
      const body = await res.json().catch(() => null);
      setErr(body?.detail || `could not load this user (${res.status})`);
      return;
    }
    const body = await res.json() as { users?: Row[] };
    const found = (body.users ?? []).find((u) => u.id === id) ?? null;
    // A deleted user is absent, not broken. Same answer as a URL that never existed.
    setMissing(found === null);
    setRow(found);
  }, [id]);

  useEffect(() => {
    let live = true;
    void (async () => {
      const [u, r] = await Promise.all([
        fetchWorkplaneUser(),
        fetchAvailableRoles().catch(() => FALLBACK),
      ]);
      if (!live) return;
      setMe(u);
      if (r.length) setRoles(r);
    })();
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (!id) return;
    void load();
    // Membership and effective permissions are read from the permission surface, which answers for
    // one person. Both are best-effort here: the page is still correct without them, and a caller
    // who cannot read the permission surface should see the identity, not an error page.
    void fetchUserPermissions(id)
      .then((p) => {
        setPerms(p);
        // Group names come from each grant's `groups` list. Reading `grant.kind` here would list
        // the RESOURCE KINDS ("agent", "workspace") under a heading called "Groups" — a wrong fact
        // that compiles, because both fields are strings. Membership is the assignment's own
        // answer about which groups a person holds.
        const held = new Set<string>();
        for (const g of p.grants ?? []) for (const name of g.groups ?? []) held.add(name);
        setGroups([...held].sort((a, b) => a.localeCompare(b)));
      })
      .catch(() => { setPerms(null); });
    void fetchAssignments()
      .then((a) => setGroups(a.filter((x) => x.user === id).flatMap((x) => x.groups)))
      .catch(() => { /* membership stays empty; the page is still usable */ });
  }, [id, load]);

  async function patch(body: Record<string, unknown>) {
    setErr('');
    setNote('');
    setBusy(true);
    const res = await harnessFetch(`${ADMIN}/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
    });
    setBusy(false);
    if (!res.ok) {
      const payload = await res.json().catch(() => null);
      setErr(payload?.detail || `could not save (${res.status})`);
      return;
    }
    setNote('Saved.');
    await load();
  }

  function toggleDisabled() {
    if (!row) return;
    // "Send the opposite of the account's CURRENT state", which is why this is an equality and not
    // an inequality. The gateway spells an ACTIVE account as `disabledAt: null`, so an account is
    // active when `disabledAt === null`:
    //
    //     active    (null)  -> disabled: true   -> Disable account
    //     disabled  (1234)  -> disabled: false  -> Enable account
    //
    // This was `row.disabledAt !== null`, which inverts BOTH branches: the button labelled
    // "Disable account" sent `disabled: false` and the one labelled "Enable account" sent `true`.
    // Nothing caught it. The page compiled, every source suite was green, the rendered-page audit
    // reported h1 and no failures, and the label on the button was correct throughout -- the only
    // way to see it was to click it and read the request it made.
    return patch({ disabled: row.disabledAt === null });
  }

  function changeRole(next: string) {
    return patch({ role: next });
  }

  // Concealment: administration renders nothing to a caller the gateway would refuse.
  if (!me) return null;
  if (!canAdminister(me)) return null;

  if (missing) {
    return (
      <section className="view is-active" id="view-admin-user-detail">
        <div className="users-page">
          <div className="users-header">
            <div className="users-header__title">
              <h1>No such user</h1>
              <p>This account does not exist. It may have been deleted.</p>
            </div>
          </div>
        </div>
      </section>
    );
  }

  const groupsHeld = [...new Set([...groups])].sort();
  /**
   * The capabilities this person actually HOLDS.
   *
   * `PersonPermissions.instance` is a plain `string[]` — already only what they hold — so it is used
   * directly. This is NOT the same field as `MyPermissions.instance` on /myaccount/permissions,
   * which is one entry per catalogued capability with an `allowed` boolean; that one has to be
   * filtered. Two routes, two shapes, both named `instance`, and reading the wrong one's semantics
   * is a silent wrong answer rather than a type error when the shapes happen to line up.
   */
  const held = [...(perms?.instance ?? [])].sort((a, b) => a.localeCompare(b));

  return (
    <section className="view is-active" id="view-admin-user-detail">
      <div className="users-page">
        <div className="users-header">
          <div className="users-header__title">
            <h1>{row?.displayName || id}</h1>
            <p>{id}{row ? ` · ${row.org}` : ''}</p>
          </div>
          <span className="users-header__state" data-dirty={row?.disabledAt ? 'true' : undefined}>
            {row?.disabledAt ? 'Disabled' : 'Active'}
          </span>
        </div>

        {err ? (
          <div className="notice" role="alert">
            <iconify-icon icon="tabler:alert-triangle" />
            <div><strong>Could not save</strong>{err}</div>
          </div>
        ) : null}
        {note ? (
          <div className="notice" role="status">
            <iconify-icon icon="tabler:check" />
            <div>{note}</div>
          </div>
        ) : null}

        <div className="users-workspace">
          {/* Context: who this is, and the two operations that belong to this person. */}
          <aside className="users-context">
            <div className="users-context__sticky">
              <div className="users-card">
                <div className="users-card__head">
                  <h2 className="users-card__title">Account</h2>
                </div>
                <div className="field-stack">
                  <div className="field">
                    <label htmlFor="wpDetailRole">Role</label>
                    <select id="wpDetailRole" value={row?.role ?? 'user'} disabled={busy}
                      onChange={(e) => void changeRole(e.target.value)}>
                      {roles.map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}
                    </select>
                    <span className="field-help">
                      A role is a starting point, not a ceiling. What this person can actually do
                      is their instance capabilities plus whatever groups grant them.
                    </span>
                  </div>
                </div>
                <div className="users-card__actions">
                  <button className="button" type="button" disabled={busy || !row}
                    onClick={() => void toggleDisabled()}>
                    {row?.disabledAt ? 'Enable account' : 'Disable account'}
                  </button>
                  <button className="button" type="button"
                    onClick={() => router.push('/admin/users')}>
                    Back to users
                  </button>
                </div>
              </div>
            </div>
          </aside>

          {/* Main: what this person actually reaches. */}
          <div className="users-directory">
            <section className="users-card">
              <div className="users-card__head">
                <h2 className="users-card__title">Groups</h2>
                <span className="users-card__meta">{groupsHeld.length} assigned</span>
              </div>
              {groupsHeld.length ? (
                <ul className="users-rows">
                  {groupsHeld.map((g) => (
                    <li key={g} className="users-row">
                      <a className="users-row__link" href={`/admin/groups/${encodeURIComponent(g)}`}>
                        {g}
                      </a>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="users-empty">Not in any group. Their access is their own only.</p>
              )}
            </section>

            <section className="users-card">
              <div className="users-card__head">
                <h2 className="users-card__title">Effective access</h2>
                <span className="users-card__meta">
                  {held.length} instance {held.length === 1 ? 'capability' : 'capabilities'}
                </span>
              </div>
              {held.length ? (
                <ul className="users-rows">
                  {held.map((c) => (
                    <li key={c} className="users-row"><span>{c}</span></li>
                  ))}
                </ul>
              ) : (
                <p className="users-empty">
                  No instance capabilities of their own. Everything they can do comes from a group.
                </p>
              )}
            </section>
          </div>
        </div>
      </div>
    </section>
  );
}
