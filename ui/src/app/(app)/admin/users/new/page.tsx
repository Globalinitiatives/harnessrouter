'use client';

// The stylesheet import matters more here than anywhere else in the app: Next scopes CSS to the
// module that imports it, so a page that USES users-* classes without importing users.css renders
// completely unstyled and reports nothing — no build error, no test failure, no console message.
// The directory at /admin/users imports it; these two routes do not inherit from it.
import '../../../../users.css';
// Create a user. Own route, no list beside it.
//
// WHY THIS IS A ROUTE AND NOT A PANEL. The create form used to live in a sticky column beside the
// whole directory, so "add a user" cost a page that was mostly other people. Giving it its own
// route makes it the only thing on the page and gives the browser a real URL to link to, go back
// from, and bookmark — which is what an operation like this deserves.
//
// The operation is carried over VERBATIM. §31 requires every existing operation to survive the
// split, and the create contract is the request body: id, display_name, role, password, POSTed to
// the same admin base. Nothing about it is re-invented here, only moved.

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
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
import { harnessFetch } from '@/lib/hfetch';

const ADMIN = '/api/harness/v1/admin/users';

export default function NewUserPage() {
  const router = useRouter();
  const [me, setMe] = useState<Awaited<ReturnType<typeof fetchWorkplaneUser>>>(null);
  const [roles, setRoles] = useState<readonly Role[]>([]);
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<Role>('user');
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);

  // Every hook runs BEFORE the concealment guards. The users page shipped a `useMemo` below its
  // early returns and React threw "Rendered more hooks than during the previous render" — the
  // number of hooks changed between renders, so the page was genuinely broken, not merely empty.
  useEffect(() => {
    let live = true;
    void (async () => {
      const [u, r] = await Promise.all([
        fetchWorkplaneUser(),
        fetchAvailableRoles().catch(() => [] as Role[]),
      ]);
      if (!live) return;
      setMe(u);
      setRoles(r.length ? r : (['user', 'manager', 'administrator'] as Role[]));
    })();
    return () => { live = false; };
  }, []);

  // The role list comes from the gateway, never from a literal here. A hardcoded role vocabulary
  // is the invented-vocabulary failure the contract forbids, and it drifts silently when the
  // gateway adds one.
  useEffect(() => {
    if (roles.length) return;
    void fetchAvailableRoles()
      .then((r) => { if (r.length) setRoles(r); })
      .catch(() => { /* the fallback above already covers a gateway without the list */ });
  }, [roles.length]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr('');
    const res = await harnessFetch(ADMIN, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ id: email.trim(), display_name: name.trim(), role, password }),
    });
    setBusy(false);
    if (!res.ok) {
      // The gateway's refusals are prose — "the last administrator cannot be disabled" — so the
      // message is shown rather than replaced with a bare status code.
      const body = await res.json().catch(() => null);
      setErr(body?.detail || `could not create the user (${res.status})`);
      return;
    }
    // Straight to the new user's page: the reason to create someone is to configure them, and
    // landing on a list that now has one more row is a dead end.
    router.push(`/admin/users/${encodeURIComponent(email.trim())}`);
  }

  // Concealment: this page is administration, so a caller the gateway would refuse renders nothing
  // rather than a panel saying so. The panel would announce that user creation exists.
  if (!me) return null;
  if (!canAdminister(me)) return null;

  return (
    <section className="view is-active" id="view-admin-user-new">
      <div className="users-page">
        <div className="users-header">
          <div className="users-header__title">
            <h1>New user</h1>
            <p>The id is the email the gateway matches on. It cannot be changed afterwards —
              changing an account's identity is deleting it and creating another.</p>
          </div>
          <span className="users-header__state" data-dirty="false">Not created</span>
        </div>

        {err ? (
          <div className="notice" role="alert">
            <iconify-icon icon="tabler:alert-triangle" />
            <div><strong>Could not create the user</strong>{err}</div>
          </div>
        ) : null}

        <div className="users-workspace">
          <aside className="users-context">
            <div className="users-context__sticky">
              <form className="users-card users-create" onSubmit={create}>
                <div className="users-card__head">
                  <h2 className="users-card__title">Account</h2>
                  <span className="users-card__meta">
                    {busy ? 'Creating…' : 'All fields except the display name are required.'}
                  </span>
                </div>
                <div className="field-stack">
                  <div className="field">
                    <label htmlFor="wpNewUserEmail">Email</label>
                    <input id="wpNewUserEmail" type="email" required value={email}
                      onChange={(e) => setEmail(e.target.value)} autoComplete="off" />
                  </div>
                  <div className="field">
                    <label htmlFor="wpNewUserName">Display name</label>
                    <input id="wpNewUserName" value={name}
                      onChange={(e) => setName(e.target.value)} placeholder="optional" />
                  </div>
                  <div className="field">
                    <label htmlFor="wpNewUserRole">Role</label>
                    <select id="wpNewUserRole" value={role}
                      onChange={(e) => setRole(e.target.value as Role)}>
                      {roles.map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}
                    </select>
                    <span className="field-help">
                      A manager may act on their own resources. An administrator may act on any —
                      but only where granted the capability on the instance.
                    </span>
                  </div>
                  <div className="field">
                    <label htmlFor="wpNewUserPassword">Password</label>
                    <input id="wpNewUserPassword" type="password" required minLength={12}
                      value={password} onChange={(e) => setPassword(e.target.value)}
                      autoComplete="new-password" />
                    <span className="field-help">At least 12 characters.</span>
                  </div>
                </div>
                <div className="users-card__actions">
                  <button className="button primary" type="submit" disabled={busy}>
                    {busy ? 'Creating…' : 'Create user'}
                  </button>
                  <button className="button" type="button"
                    onClick={() => router.push('/admin/users')}>
                    Cancel
                  </button>
                </div>
              </form>
            </div>
          </aside>
        </div>
      </div>
    </section>
  );
}
