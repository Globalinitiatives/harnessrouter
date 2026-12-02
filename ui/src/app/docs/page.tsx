'use client';
// WORKPLANE (Phase 5, audit row 24 — ADAPT).
//
// Upstream shipped this page with a hardcoded `curl https://api.harnessrouter.com/v1/run`, which
// is wrong for Workplane in two separate ways:
//
//   1. It points at HarnessRouter's HOSTED API. On a self-hosted instance a user who copies this
//      command sends their request to a third party's service instead of their own gateway — with
//      their bearer token attached to it.
//   2. It is not even correct for this install. HARNESS_GATEWAY_URL is an env var read server-side
//      by the BFF, so the page genuinely cannot know the gateway host at build time.
//
// The fix reads window.location.origin instead, which is what the rest of the console already does
// (TaskChat's share links, the plugins OAuth callback, the integrations instance field). That is the
// console's own host, which is where a self-hosted user reaches their gateway.
//
// This is a server component's job, so it becomes a client component to read the origin. It is a
// static shell with no data fetching, so nothing about that costs anything.
import Link from 'next/link';
import { useEffect, useState } from 'react';

// No `export const metadata` here: a 'use client' component may not export it, and Next fails the
// build rather than ignoring it. tsc does not catch this — the production build does. The page title
// comes from the sibling layout.tsx instead.
export default function Docs() {
  // Empty until the client resolves, and the snippet is only rendered once it has — printing a
  // curl example against "undefined" would be worse than printing the old wrong host.
  const [origin, setOrigin] = useState('');
  useEffect(() => setOrigin(window.location.origin), []);

  return (
    <div className="hr-wrap">
      <nav className="lp-nav" style={{ padding: 0, marginBottom: 12 }}>
        {/* eslint-disable-next-line @next/next/no-img-element -- static brand asset */}
        <Link href="/" className="hr-brand" aria-label="Workplane"><img className="hr-brand-logo" src="/brand/workplane-horizontal.svg" alt="Workplane" /></Link>
        <span className="sp" /><Link href="/login" className="hr-btn primary">Get API key</Link>
      </nav>
      <h2 className="hr-h2">Docs</h2>
      <p className="hr-meta">Quickstart: get an API key, then route any request to a harness.</p>
      {origin ? (
        <pre style={{ background: '#0B0F1A', color: '#E6E9F0', padding: 18, borderRadius: 12, fontSize: 13 }}>{`curl ${origin}/api/harness/v1/run \\
  -H "Authorization: Bearer $WORKPLANE_API_KEY" \\
  -d '{"harness":"claude-code","input":"Hello"}'`}</pre>
      ) : null}
      <p className="hr-meta" style={{ marginTop: 12 }}>
        Create the key from <Link href="/quickstart">Connect a coding agent</Link>, or from{' '}
        <Link href="/keys">API keys</Link>. A key is a durable credential that keeps working after
        the session that created it, so an administrator creates them.
      </p>
    </div>
  );
}