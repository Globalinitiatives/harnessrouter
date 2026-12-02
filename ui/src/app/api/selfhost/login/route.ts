// Sign in to a self-hosted instance. Sets the session cookie; the middleware does the checking.
import type { NextRequest } from 'next/server';
import {
  AUTH_DISABLED, SELF_HOSTED, SESSION_COOKIE, SESSION_TTL_MS, mintSession,
} from '@/lib/selfhost-auth';
import { credentialsValid } from '@/lib/selfhost-credentials';
// WORKPLANE (Phase 3): per-account sign-in. Same form, same route, same cookie — this only adds
// an alternative credential check and a signed claim naming WHO signed in. §24 forbids building a
// second authentication mechanism, so nothing here replaces anything upstream already does.
import { workplaneLogin } from '@/lib/workplane-login';
import { attachWho } from '@/lib/workplane-session';
// WORKPLANE (Phase 7): repeated failures cost progressively more time. See
// workplane-signin-throttle.ts for why this throttles instead of locking out.
import { throttleSignIn, BASE_REJECTION_DELAY_MS } from '@/lib/workplane-signin-throttle';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/** Deliberately uniform: "user not found" and "wrong password" are the same answer, because the
 *  difference only helps someone who doesn't know either. */
const REJECT = { detail: 'Incorrect username or password.' };

export async function POST(req: NextRequest) {
  if (!SELF_HOSTED || AUTH_DISABLED) {
    return Response.json({ detail: 'sign-in is not enabled on this instance' }, { status: 404 });
  }
  let body: { username?: string; password?: string };
  try {
    body = await req.json();
  } catch {
    return Response.json(REJECT, { status: 401 });
  }
  const username = String(body.username || '');
  const password = String(body.password || '');

  // A Workplane account is checked FIRST, then the box credential.
  //
  // Order, not preference: the box credential remains the operator's way in, and it must keep
  // working when Workplane is switched off, when the gateway is unreachable, and after a rollback.
  // Checking the account first means a person with a Workplane password signs in as themselves
  // even if they also know the box password; checking it second would make every Workplane user
  // collapse into the box's single identity, which is the bug per-user sign-in exists to remove.
  //
  // The fallback is what makes this safe to ship: if workplaneLogin returns null for ANY reason —
  // including a gateway outage — the box credential is tried exactly as before.
  const wpUser = await workplaneLogin(username, password);

  // Whether THIS attempt failed, decided before any early return so the throttle below sees every
  // outcome. The box credential is compared even when a Workplane account already matched: it is one
  // cheap comparison, it does not change who signs in (wpUser still wins below), and knowing whether
  // the attempt was fully clean is what decides between charging the delay and clearing it.
  const boxOk = wpUser ? false : credentialsValid(username, password);
  const attemptFailed = !wpUser && !boxOk;

  // WORKPLANE (Phase 7): charge repeated failures. Refuses nothing -- see
  // workplane-signin-throttle.ts. A success clears the counters and costs zero.
  const throttleMs = throttleSignIn(req, username, !attemptFailed);

  if (attemptFailed) {
    // A small delay costs an honest user nothing and makes online guessing tediously slow. It
    // also covers the Workplane attempt above, so neither path answers measurably faster. The
    // floor is always charged; the throttle's growing delay is added on top of it.
    await new Promise((r) => setTimeout(r, BASE_REJECTION_DELAY_MS + throttleMs));
    return Response.json(REJECT, { status: 401 });
  }

  const res = Response.json({ ok: true });
  const secure = req.nextUrl.protocol === 'https:' ? '; Secure' : '';
  // The `who` claim is appended INSIDE the signed cookie, so the browser cannot change who it is.
  // Without a claim (box credential) the token is exactly upstream's, which is what keeps an
  // un-customized console able to read a cookie this one minted — an instance that cannot log in
  // after a failed rollback cannot be recovered from the console.
  const session = await mintSession();
  const cookie = wpUser
    ? await attachWho(session, wpUser.id, SESSION_TTL_MS)
    : session;
  res.headers.set('set-cookie',
    `${SESSION_COOKIE}=${cookie}; Path=/; Max-Age=${Math.floor(SESSION_TTL_MS / 1000)}`
    + `; HttpOnly; SameSite=Lax${secure}`);
  return res;
}
