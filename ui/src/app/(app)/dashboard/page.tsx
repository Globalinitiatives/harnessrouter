'use client';
// WORKPLANE: Phase 5, audit row 7 (RESTRICT).
//
// This was a SECOND dashboard — org-level, unlinked from the navigation, and dependent on a
// credits service that does not exist self-hosted, so the number it showed was always an em dash.
// Workplane's Home is the dashboard (Contract §12: "what can this user work on right now?"), and
// two dashboards means two places to look and two that disagree.
//
// Redirect rather than delete. /dashboard is unlinked but not unknown: it is in upstream's
// history, so anyone holding a bookmark would get a 404 — which reads as "this install is broken"
// rather than "this moved". A redirect costs one hop and preserves what the URL meant.
//
// The original aggregation body is gone, not merely unreachable behind the redirect: it was
// credits-dependent, and leaving it in the tree would keep a second dashboard alive as code
// someone could re-link later.
import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function DashboardPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace('/home');
  }, [router]);
  return null;
}