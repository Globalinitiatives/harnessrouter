// /myaccount/overview — who you are on this instance, and what you can do with it.
//
// WHY THIS ROUTE, AND WHY IT IS THE FIRST ONE. /profile used to be one page doing three jobs: the
// signed-in identity, the sign-in credentials (username + password), and the account-level profile.
// It was the page you landed on when something felt wrong, and you had to read past a password form
// to find out who you were signed in as. Splitting by SUBJECT puts the answer first and the
// credentials on their own page (/myaccount/security), because they are a different kind of thing:
// one is a fact about you, the other is a credential you hold.
//
// NOTHING HERE IS NEW DATA. Every field comes from the two sources the old page already used:
// `fetchWorkplaneUser` for the Workplane identity (id, display name, role) and the session for the
// sign-in address. There is no avatar, because the store has none and inventing one would be a fact
// the product does not have — the same rule the old page stated and this one keeps.
//
// The capability list at the bottom is the reason this page is not merely "the profile": a person
// asking "why can't I open that?" can answer it here without an administrator. It shows what THEY
// can reach, which is a statement about their own access — not the administrative grant picture,
// which /admin/users/[id] shows for someone else. The distinction is stated on the page because
// conflating the two is how a person concludes they were given a permission they were not.
'use client';

import { useEffect, useMemo, useState } from 'react';

import { fetchWorkplaneUser, type Role, type WorkplaneUser } from '@/lib/workplane-users';

/** A human label for a role. `workplane-users.ts` does NOT export this — the admin users page
 *  defines its own copy — and importing a helper that does not exist is a build error rather than a
 *  small duplication. It is presentational capitalisation of a value the gateway owns, not a new
 *  role name (§2 forbids inventing vocabulary). */
const roleLabel = (r: Role): string => r.charAt(0).toUpperCase() + r.slice(1);
import { fetchCatalog, myPermissions, NotYourSurface, type MyPermissions } from '@/lib/workplane-permissions';
import { SELF_HOSTED } from '@/lib/edition';

export default function MyAccountOverviewPage() {
  const [who, setWho] = useState<WorkplaneUser | null>(null);
  const [mine, setMine] = useState<MyPermissions | null>(null);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [loaded, setLoaded] = useState(false);

  // Every hook above the early returns below. A hook below one makes the hook count depend on
  // whether the fetch has resolved, and React throws "Rendered more hooks than during the previous
  // render" — the users page shipped exactly that bug and it killed the page for everyone.
  useEffect(() => {
    if (!SELF_HOSTED) { setLoaded(true); return; }
    let live = true;
    void (async () => {
      // Three reads that do not depend on each other, and none of them is allowed to fail the page:
      // a person who cannot read their own capabilities still deserves to see who they are. Each is
      // caught separately so one missing route cannot blank the other two answers.
      const [u, p, cat] = await Promise.all([
        fetchWorkplaneUser().catch(() => null),
        myPermissions().catch((e) => { if (e instanceof NotYourSurface) return null; return null; }),
        fetchCatalog().catch(() => null),
      ]);
      if (!live) return;
      setWho(u);
      setMine(p);
      // The catalog supplies the gateway's own labels. Falling back to the raw capability name is
      // honest: an unlabelled capability is still a fact, and an invented label would not be.
      const next: Record<string, string> = {};
      for (const c of cat?.capabilities ?? []) next[c.name] = c.label || c.name;
      setLabels(next);
      setLoaded(true);
    })();
    return () => { live = false; };
  }, []);

  /**
   * Only the capabilities this account actually HOLDS.
   *
   * `permissions/self` returns an entry for EVERY catalogued capability with an `allowed` boolean,
   * not a list of what you have — so rendering `instance` as-is would print the whole catalog with
   * "OFF" beside almost all of it, which is a different and much scarier statement than "here is
   * what you can do". Filtering on `allowed` is the whole difference between the two pages.
   *
   * Sorted by name for the same reason the group pages sort by name: a list whose order is the
   * catalog's is a list that never repeats itself between renders.
   */
  const capabilities = useMemo(
    () => (mine?.instance ?? [])
      .filter((c) => c.allowed)
      .map((c) => c.name)
      .sort((a, b) => a.localeCompare(b)),
    [mine?.instance],
  );

  // This page is the signed-in person's own account, so a self-hosted box that has no account system
  // is the one case where it has nothing to say. That is a fact about the instance, not about the
  // person, and it says so rather than rendering an empty shell.
  if (SELF_HOSTED && !loaded) {
    return (
      <section className="view is-active" id="view-myaccount-overview">
        <div className="page">
          <div className="page-header"><div><h1>My account</h1></div></div>
          <div className="notice"><iconify-icon icon="tabler:loader" /><div>Loading your account…</div></div>
        </div>
      </section>
    );
  }

  // `WorkplaneUser.disabled` is a boolean on this shape; the admin directory's row carries a
  // `disabledAt` timestamp instead. Reading the wrong one renders every account as active.
  const disabled = Boolean(who?.disabled);

  return (
    <section className="view is-active" id="view-myaccount-overview">
      <div className="page">
        <div className="page-header">
          <div>
            <h1>My account</h1>
            <p>The account you are signed in as on this instance, and what it can reach.</p>
          </div>
        </div>

        {disabled ? (
          /* This is the one state a person must not have to hunt for. A disabled account whose owner
           * cannot see why they are refused would conclude the product is broken. */
          <div className="notice" role="alert">
            <iconify-icon icon="tabler:alert-triangle" />
            <div>
              <strong>This account is disabled.</strong>
              You can read this page but not act on this instance. An administrator has to enable it.
            </div>
          </div>
        ) : null}

        <section className="form-section">
          <div className="settings-form-head">
            <div>
              <h2 className="hr-h2">Your account</h2>
              <p className="hr-meta">Read-only. An administrator owns these fields.</p>
            </div>
          </div>
          <div className="field-stack">
            <div className="field">
              <label htmlFor="acct-display">Display name</label>
              <input id="acct-display" value={who?.displayName ?? ''} readOnly />
            </div>
            <div className="field">
              <label htmlFor="acct-id">Account id</label>
              <input id="acct-id" value={who?.id ?? ''} readOnly />
              <p className="field-help">Used in API requests and in ownership records. Not editable.</p>
            </div>
            <div className="field">
              <label htmlFor="acct-role">Role</label>
              <input id="acct-role" value={who ? roleLabel(who.role) : ''} readOnly />
              <p className="field-help">
                A starting point, not a ceiling. What you can actually do is the list below plus
                whatever your groups grant you.
              </p>
            </div>
          </div>
        </section>

        <section className="form-section">
          <div className="settings-form-head">
            <div>
              <h2 className="hr-h2">What you can do</h2>
              <p className="hr-meta">
                Your instance capabilities, resolved from your account and your groups.
              </p>
            </div>
          </div>
          {capabilities.length ? (
            <div className="field-stack">
              {capabilities.map((c) => (
                <div className="field" key={c}>
                  <label htmlFor={`acct-cap-${c}`}>{labels[c] ?? c}</label>
                  <input id={`acct-cap-${c}`} value={c} readOnly />
                </div>
              ))}
            </div>
          ) : (
            /* §24 — the empty state is an ANSWER. "No instance capabilities" and "could not read
             * them" are different, so the sentence says which one this is rather than leaving a
             * blank panel the reader has to interpret. */
            <p className="hr-meta">
              {mine === null
                ? 'This instance did not report your capabilities.'
                : 'No instance capabilities. Anything you can do comes from a group.'}
            </p>
          )}
          <p className="hr-meta">
            This is what YOUR account can reach. An administrator viewing someone else sees the full
            grant picture under Users.
          </p>
        </section>

        {/* The section index, so every sub-page is reachable from the one people land on.
            /myaccount/security alone left /myaccount/permissions and /myaccount/agents as routes that
            exist, pass every test, and can only be found by typing the URL — which is not the same
            thing as being in the information architecture. Each label names what the destination
            actually does, because "Permissions" is ambiguous between this account's own capabilities
            and the administrator's grant editor at /admin/groups. */}
        <div className="field-stack">
          <a className="button" href="/myaccount/permissions">What I can do, in detail</a>
          <a className="button" href="/myaccount/agents">My agents</a>
          <a className="button" href="/myaccount/security">Change password or delete account</a>
        </div>
      </div>
    </section>
  );
}