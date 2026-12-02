// WORKPLANE (Phase 8-style): the user directory — creation, roles, disabling.
//
// WHY A NEW LAYOUT. The previous version used generic console classes in a basic
// vertical stack: header → form → directory. The result worked but read as an
// afterthought — no visual hierarchy, no sticky context, no search, no responsive
// collapse. This version reuses the permissions page's workspace structure (two-
// column grid, sticky context column, sticky footer bar) with the SAME tokens and
// patterns, so it looks like the rest of the console instead of the one page that
// invented its own look.
//
// This page is the ADMIN side of admin/user separation (Contract 29), and it is
// the UI half only: the gateway refuses every route behind it unless the caller is
// a resolved administrator, so reaching this page grants nothing. Hiding the nav
// entry is a courtesy; the enforcement is server-side (57).
//
// Writes go to the GATEWAY (/v1/admin/users through the BFF), not here. workplane_users
// owns the password hashing; a second implementation in this file would be two answers
// to "how is a Workplane password stored" and the two would drift. The console's
// /api/selfhost/users route only READS the store, for the current user.
//
// Every class used here is declared in users.css (imported below) or inherited from
// revamp.css. A class the stylesheet does not define renders unstyled and reports no
// error — the exact trap the previous version documented in its own header — so a
// permissions-layout-style test (users-layout.test.ts) asserts that every users-
// class in this file has a matching rule.
'use client';

import '../../../users.css';
import { useCallback, useEffect, useMemo, useState } from 'react';

import { harnessFetch } from '@/lib/hfetch';
import {
  canAdminister, fetchAvailableRoles, fetchWorkplaneUser, type Role, type WorkplaneUser,
} from '@/lib/workplane-users';

/** The gateway's own serialization (workplane_users.User.to_json): camelCase, and no password
 *  hash or salt — to_json cannot leak one, so the shape needs no filtering here. */
interface Row {
  id: string;
  org: string;
  role: Role;
  displayName: string;
  createdAt: number;
  disabledAt: number | null;
}

// Deliberately NOT a hardcoded list. The roles come from GET /v1/admin/users now,
// with the compile-time list as the fallback before it loads. This page once offered
// 'admin' while the gateway's ROLE_ADMIN is 'administrator', so the picker produced a
// value set_role refused with `unknown role` — the create form could not mint the very
// role it advertised.
const FALLBACK: readonly Role[] = ['user', 'manager', 'administrator'];

const ADMIN = '/api/harness/v1/admin/users';

/** A human label for a role, derived ONLY from the gateway's role list. §2 forbids
 *  invented vocabulary — this is just presentational capitalisation, not a new role. */
const roleLabel = (r: Role): string => r.charAt(0).toUpperCase() + r.slice(1);

export default function AdminUsersPage() {
  const [me, setMe] = useState<WorkplaneUser | null>(null);
  const [rows, setRows] = useState<Row[] | null>(null);
  const [roles, setRoles] = useState<readonly Role[]>(FALLBACK);
  const [err, setErr] = useState('');
  const [note, setNote] = useState('');

  // A client-side filter over the loaded directory. §14 forbids inventing a new
  // search query system and the gateway has no user search route yet, so this is
  // presentation only — it narrows the rows already fetched.
  const [query, setQuery] = useState('');

  const load = useCallback(async () => {
    // The GATEWAY's admin route, through the BFF that signs the caller — not the console's
    // /api/selfhost/users, which only reads for the current user and cannot see the directory.
    setErr(''); setNote('');
    const res = await harnessFetch(ADMIN, { cache: 'no-store' });
    if (!res.ok) { setErr(`Could not load users (${res.status})`); setRows([]); return; }
    const body = await res.json().catch(() => null);
    setRows(Array.isArray(body?.users) ? body.users : []);
    if (Array.isArray(body?.roles) && body.roles.length) setRoles(body.roles);
  }, []);

  useEffect(() => {
    void Promise.all([fetchWorkplaneUser().then(setMe), load()]).then(() => {});
    void fetchAvailableRoles().then(setRoles);
  }, [load]);

  // The filtered directory: a plain lowercased substring match over display name and id.
  //
  // THIS HOOK MUST STAY ABOVE the concealment guards below. A hook that runs only on the
  // authorized path makes the hook count depend on `me`, and React then throws "Rendered
  // more hooks than during the previous render" the instant the first fetch resolves and
  // re-renders the page with `me` set -- which drops the page into the error boundary for
  // the administrator too. That is exactly what the browser audit caught: the page
  // compiled, type-checked, unit-tested, SSR'd cleanly, and still crashed on hydration.
  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return rows ?? [];
    return (rows ?? []).filter((r) =>
      (r.displayName ?? '').toLowerCase().includes(needle)
      || r.id.toLowerCase().includes(needle),
    );
  }, [rows, query]);

  // CONCEALMENT, not a lock screen. An unauthorized caller gets the SAME empty document a
  // caller who guessed a wrong URL gets. The owner's instruction was explicit: not
  // "Administrators only / This page manages the instance's users", but a 404 -- because
  // that panel tells a non-administrator that an administration area EXISTS, which is the
  // fact being withheld. Rendering nothing is the strongest available answer from a client
  // component; a real 404 status needs a server component, which this deliberately is not.
  //
  // The server already refused: GET /v1/admin/users answers 403 to a manager and 404 to a
  // caller with no administration surface at all. This is presentation, not enforcement.
  if (!me) return null;
  if (!canAdminister(me)) return null;

  async function call(url: string, init: RequestInit): Promise<string | null> {
    setErr('');
    const res = await harnessFetch(url, init);
    if (res.ok) return null;
    const body = await res.json().catch(() => null);
    // The gateway's refusals are prose — "the last administrator cannot be disabled" — so
    // the message is shown rather than replaced with a bare status code.
    return body?.detail || `request failed (${res.status})`;
  }

  // CREATE, ROLE-CHANGE and DISABLE are not here any more. They moved to their own routes:
  // create to /admin/users/new, role and disable to /admin/users/[id]. This page is the
  // DIRECTORY — it answers "who exists", not "change one of them". Keeping the writes inline
  // would mean two implementations of the same rule, and the failure mode of that is a list
  // that disables someone the detail page still shows as active.
  //
  // §31 is satisfied by MOVEMENT, not by duplication: each operation's request (verb, endpoint,
  // body fields) is unchanged and is asserted against its new home in routes-split.test.ts.

  const activeCount = (rows ?? []).filter((r) => r.disabledAt === null).length;
  const disabledCount = (rows ?? []).length - activeCount;

  return (
    <section className="view is-active" id="view-admin-users">
      <div className="users-page">
        {/* §17 the change state is UI-only feedback, surfaced in the header like the
         * permissions page. A half-filled form has not been persisted, so "Unsaved
         * changes" is accurate. */}
        <div className="users-header">
          <div className="users-header__title">
            <h1>Users</h1>
            <p>Each user reaches only their own agents, environments and sessions.
              Administrators reach everything. API keys and service calls are not users and
              keep their existing access.</p>
          </div>
          {/* The "unsaved changes" badge went with the create form: it reported a DRAFT, and a
            * directory has no draft. The header now states the thing that is true of a list — how
            * many accounts exist — instead of a state that was always "no changes" once the form
            * was empty. */}
          <span className="users-header__state">
            {rows ? `${rows.length} ${rows.length === 1 ? 'account' : 'accounts'}` : 'Loading…'}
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

        {/* §19/§20 two-column workspace, unchanged in shape: a sticky context column (the counts
         * and the create entry point) beside the directory, which is the narrow-screen order §21
         * asks for. The create FORM moved to /admin/users/new — what stays here is the button that
         * goes there, because a list with no way to add someone is a dead end. */}
        <div className="users-workspace">
          <aside className="users-context">
            <div className="users-context__sticky">
              <div className="users-card">
                <div className="users-card__head">
                  <h2 className="users-card__title">Add a user</h2>
                </div>
                <p className="users-card__meta">
                  Creating a person has its own page, so the directory is not interrupted by a
                  form and a new account does not land you back in a list you have to re-read.
                </p>
                <div className="users-card__actions">
                  <a className="button primary" href="/admin/users/new">New user</a>
                </div>
              </div>


              {/* Quick count card — §29 forbids vanity metrics, so this shows only what
               * the directory already exposes. */}
              <section className="users-card">
                <div className="users-card__head">
                  <h3>Directory</h3>
                  <span className="users-card__meta">
                    {rows ? `${activeCount} active, ${disabledCount} disabled` : 'Loading…'}
                  </span>
                </div>
              </section>
            </div>
          </aside>

          {/* ── the main column: the directory ────────────────────────────── */}
          <section className="users-directory" aria-label="Users">
            <div className="users-directory__toolbar">
              <span className="users-directory__count">
                {rows ? `${visible.length} of ${rows.length} user(s)` : ''}
              </span>
              <input
                className="users-search"
                type="search"
                placeholder="Search by name or email…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="Search users"
              />
            </div>

            <div className="users-list">
              {(visible ?? []).map((r) => {
                const isDisabled = r.disabledAt !== null;
                return (
                  <div className="user-row" key={r.id} data-state={isDisabled ? 'disabled' : 'active'}>
                    <div className="user-row__identity">
                      <span className="user-row__name">{r.displayName || r.id}</span>
                      <span className="user-row__email">{r.id}</span>
                    </div>
                    <span className="user-row__status" data-state={isDisabled ? 'disabled' : 'active'}>
                      <span className="user-row__status-dot" aria-hidden="true" />
                      {isDisabled ? 'Disabled' : 'Active'}
                    </span>
                    <div className="user-row__role">
                      <span className="user-row__role-label">{roleLabel(r.role)}</span>
                    </div>
                    <div className="user-row__actions">
                      {/* The row is a link, not a form. Role and status are shown here so the list
                        * answers "who exists" at a glance; CHANGING either happens on the detail
                        * route, which is where a single person has room to be configured. */}
                      <a
                        className="button"
                        href={`/admin/users/${encodeURIComponent(r.id)}`}
                        aria-label={`Open ${r.displayName || r.id}`}
                      >
                        Open
                      </a>
                    </div>
                  </div>
                );
              })}
              {!rows && (
                <p className="users-card__meta" style={{ padding: '32px', textAlign: 'center' }}>
                  Loading the directory…
                </p>
              )}
              {rows && visible.length === 0 && query && (
                <p className="users-card__meta" style={{ padding: '32px', textAlign: 'center' }}>
                  No users match “{query}”.
                </p>
              )}
              {rows && rows.length === 0 && (
                <p className="users-card__meta" style={{ padding: '32px', textAlign: 'center' }}>
                  No users yet.
                </p>
              )}
            </div>
          </section>
        </div>
      </div>
    </section>
  );
}
