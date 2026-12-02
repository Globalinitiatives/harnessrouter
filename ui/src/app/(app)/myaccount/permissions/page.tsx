// /myaccount/permissions — what YOUR OWN account can reach.
//
// THIS PAGE CANNOT SHOW WHAT /admin/users/[id] SHOWS, AND SAYS SO RATHER THAN PRETENDING.
//
// The two look like the same screen and they are not. An administrator viewing someone else reads
// `GET /permissions/{uid}`, which answers with resolved grants AND their provenance — which group
// granted what, and what a deny elsewhere overrides. That route requires `access_admin`. A person
// reading their own account reads `GET /permissions/self`, which answers with their resolved
// CAPABILITIES and no provenance.
//
// The provenance is the part that matters operationally: "can I open that?" has two answers. "No,
// nobody has granted you that" and "yes, but group X is denying it" need different conversations with
// an administrator, and only the second is answerable here. So this page lists what works, and names
// the limitation in a sentence rather than letting the absence read as "that is all there is".
//
// It is read-only by construction: `GET /permissions/self` takes no body, and no write in this file
// would be authorized without `manage_grants`. Change anything through a permission group, which is
// how access is actually granted (Q2(c) — there are no per-user overrides to edit here).
'use client';

import { useEffect, useMemo, useState } from 'react';

import {
  fetchAssignments, fetchCatalog, myPermissions, NotYourSurface,
  type Catalog, type MyPermissions,
} from '@/lib/workplane-permissions';
import { SELF_HOSTED } from '@/lib/edition';

type Loaded = { state: 'loading' } | { state: 'unavailable' } | {
  state: 'ready'; mine: MyPermissions; labels: Record<string, string>; groups: string[];
};

export default function MyAccountPermissionsPage() {
  const [data, setData] = useState<Loaded>({ state: 'loading' });

  // One hook, above the early returns below. Every fetch is caught individually: a person who
  // cannot read their groups still deserves to see their capabilities, so the two answers do not
  // fail each other.
  useEffect(() => {
    if (!SELF_HOSTED) { setData({ state: 'unavailable' }); return; }
    let live = true;
    void (async () => {
      const [mine, cat, rows] = await Promise.all([
        myPermissions().catch(() => null),
        fetchCatalog().catch(() => null),
        fetchAssignments().catch(() => null),
      ]);
      if (!live) return;
      if (!mine) { setData({ state: 'unavailable' }); return; }
      const labels: Record<string, string> = {};
      for (const c of (cat as Catalog | null)?.capabilities ?? []) labels[c.name] = c.label || c.name;
      // Which groups the person holds. `fetchAssignments` is an ADMIN read, so it will usually be
      // refused for the caller this page is written for — hence `groups` is best-effort and the page
      // does not claim to know it when it does not. Reading it anyway is deliberate: if a future
      // build does allow it, the answer appears for free instead of needing the page rewritten.
      const groups = rows
        ? [...new Set(rows.filter((r) => r.user === mine.user).flatMap((r) => r.groups))].sort()
        : [];
      setData({ state: 'ready', mine, labels, groups });
    })();
    return () => { live = false; };
  }, []);

  /**
   * Only the capabilities this account HOLDS. `permissions/self` answers with one entry per
   * catalogued capability and an `allowed` boolean, so taking the list as-is would render the entire
   * catalog as though the person had been granted it.
   */
  const capabilities = useMemo(
    () => (data.state === 'ready'
      ? data.mine.instance.filter((c) => c.allowed).map((c) => c.name).sort((a, b) => a.localeCompare(b))
      : []),
    [data],
  );
  const denied = useMemo(
    () => (data.state === 'ready'
      ? [...(data.mine.instance_denied ?? [])].sort((a, b) => a.localeCompare(b))
      : []),
    [data],
  );

  return (
    <section className="view is-active" id="view-myaccount-permissions">
      <div className="page">
        <div className="page-header">
          <div>
            <h1>My permissions</h1>
            <p>What your account can do on this instance.</p>
          </div>
        </div>

        {data.state === 'loading' ? (
          <div className="notice"><iconify-icon icon="tabler:loader" /><div>Loading your permissions…</div></div>
        ) : data.state === 'unavailable' ? (
          /* §24 — "unavailable" and "you have none" are different answers, and collapsing them is
           * how someone concludes they were stripped of access. This says the instance did not
           * answer. */
          <div className="notice" role="status">
            <iconify-icon icon="tabler:info-circle" />
            <div>This instance did not report your permissions.</div>
          </div>
        ) : (
          <>
            <section className="form-section">
              <div className="settings-form-head">
                <div>
                  <h2 className="hr-h2">Capabilities you have</h2>
                  <p className="hr-meta">
                    {capabilities.length === 1 ? '1 capability' : `${capabilities.length} capabilities`}
                    , resolved from your account and your groups.
                  </p>
                </div>
              </div>
              {capabilities.length ? (
                <div className="field-stack">
                  {capabilities.map((c) => (
                    <div className="field" key={c}>
                      <label htmlFor={`myperm-${c}`}>{data.labels[c] ?? c}</label>
                      <input id={`myperm-${c}`} value={c} readOnly />
                    </div>
                  ))}
                </div>
              ) : (
                <p className="hr-meta">
                  No instance capabilities. Anything you can do comes from a permission group.
                </p>
              )}
            </section>

            {/* The deny list IS in `permissions/self`, unlike the provenance — so it is shown rather
                than withheld. A person who is refused something deserves to know it is a deny and
                not a missing grant. */}
            {denied.length ? (
              <section className="form-section">
                <div className="settings-form-head">
                  <div>
                    <h2 className="hr-h2">Denied on this instance</h2>
                    <p className="hr-meta">
                      A deny is resolved LAST, so these override any group that grants them.
                    </p>
                  </div>
                </div>
                <div className="field-stack">
                  {denied.map((c) => (
                    <div className="field" key={c}>
                      <label htmlFor={`mydeny-${c}`}>{data.labels[c] ?? c}</label>
                      <input id={`mydeny-${c}`} value={c} readOnly />
                    </div>
                  ))}
                </div>
              </section>
            ) : null}

            {data.groups.length ? (
              <section className="form-section">
                <div className="settings-form-head">
                  <div>
                    <h2 className="hr-h2">Your groups</h2>
                    <p className="hr-meta">Where your capabilities come from.</p>
                  </div>
                </div>
                <div className="field-stack">
                  {data.groups.map((g) => (
                    <div className="field" key={g}>
                      <label htmlFor={`mygroup-${g}`}>{g}</label>
                      <input id={`mygroup-${g}`} value={g} readOnly />
                    </div>
                  ))}
                </div>
              </section>
            ) : null}

            {/* The honest limitation, stated where the person is looking. Not a caveat at the
                bottom of a page nobody re-reads. */}
            <section className="form-section">
              <div className="settings-form-head">
                <div>
                  <h2 className="hr-h2">What this page does not show</h2>
                </div>
              </div>
              <p className="hr-meta">
                This is what your account RESOLVES to. It does not show which group granted each
                capability, because that breakdown is only visible to an administrator — ask one to
                check under Users if you need to know why something is missing.
              </p>
              <p className="hr-meta">
                Nothing here is editable. Access is changed through a permission group, so there are
                no per-user exceptions to adjust.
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