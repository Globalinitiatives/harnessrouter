'use client';
// WORKPLANE: Phase 7 — root route is /home.
//
// Upstream sends the app root to /harnesses on self-hosted, and to /harnesses or /login on cloud.
// Both are the harness inventory, which is the Console's admin/authoring surface, not the place a
// person lands.
//
// Why /home and not /harnesses. Contract §12 defines Home as the command center — "what can this
// user work on right now?" — answered from the signed-in user's OWN projects, harnesses and
// activity. /harnesses is the raw resource list with no notion of who is asking. Sending the root
// to the inventory makes the first screen the least useful one, and hides the three Workplane
// product surfaces behind a list of upstream objects. This is also the same destination /dashboard
// already redirects to (audit row 7), so the root and that legacy URL now agree.
//
// Why this is a client-side replace rather than a server redirect. Upstream resolves the root
// client-side because auth lives in localStorage; a server redirect() would have no way to know
// whether the visitor is signed in, and would break the cloud path's isAuthed() branch. The shape
// is deliberately kept identical to upstream's so only the destination changes.
//
// Why a redirect rather than deleting the root. The root is the URL people paste and the one that
// shows up in logs; a 404 there reads as a broken install. router.replace() is used, not push(), so
// the root does not land in history — pressing Back from /home returns to wherever the user came
// from rather than bouncing them through the redirect a second time.
//
// The cloud branch is unchanged: Workplane's self-host is the deployed edition, and rewriting the
// SaaS path would be changing upstream's product, not customizing it.
import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { isAuthed } from '@/lib/auth';
import { SELF_HOSTED } from '@/lib/edition';

export default function Root() {
  const router = useRouter();
  useEffect(() => {
    // Self-hosted: no sign-in page and no workbench — Home is the front door.
    if (SELF_HOSTED) { router.replace('/home'); return; }
    router.replace(isAuthed() ? '/harnesses' : '/login');
  }, [router]);
  return null;
}