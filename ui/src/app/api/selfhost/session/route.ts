// Who is signed in to this instance.
//
// The username can't be a NEXT_PUBLIC_* build-time constant: the image is built once and the
// credentials are set when it RUNS, so the client has to ask. Only the username is returned —
// it is a label, not a secret, and the password never leaves the server.
//
// Reaching this route at all means the middleware already validated the session.
import type { NextRequest } from 'next/server';
import { AUTH_DISABLED, SELF_HOSTED, SESSION_COOKIE } from '@/lib/selfhost-auth';
import { authUser } from '@/lib/selfhost-credentials';
// WORKPLANE (Phase 3): the signed per-account claim — verified, never trusted.
import { verifyWho, whoFromSession } from '@/lib/workplane-session';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

export async function GET(req: NextRequest) {
  if (!SELF_HOSTED) return Response.json({ detail: 'not a self-hosted instance' }, { status: 404 });
  // WORKPLANE (Phase 3): report WHICH Workplane account this browser signed in as, so the
  // console labels the session instead of always showing the box's username. The claim is
  // verified, not read. An instance with no claim reports the box user exactly as before, which
  // is what keeps the sign-in screen and account menu correct after a rollback.
  const claim = await verifyWho(whoFromSession(req.cookies.get(SESSION_COOKIE)?.value));
  return Response.json({
    user: claim?.userId || authUser(),
    gated: !AUTH_DISABLED,
    // Explicit rather than inferred from a differing username: a Workplane id can be any string,
    // so a consumer cannot tell "signed in as an account" from "signed in as the box" by looking.
    workplane: claim !== null,
  });
}
