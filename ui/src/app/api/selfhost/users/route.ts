// WORKPLANE (Phase 3): which Workplane user is this browser?
//
// One job, and it must stay on the server: tell the UI who is signed in (id, display name, role)
// so the navigation can be user-aware — §29's "user-aware navigation".
//
// What this route must never do:
//   * return a password hash, a salt, or anyone else's record. It answers for THIS browser only.
//   * proxy to the gateway. That would mean handing the internal key to a route with no business
//     holding it; reading the same file the gateway reads is the smaller risk.
//   * 500 when the store is missing. An instance with no users configured is the normal state —
//     Phase 3 ships off — and a 500 here would break the shell of every such instance.
//
// Reaching this route at all means the middleware already validated the session.
import { readFileSync } from 'node:fs';

import { AUTH_DISABLED, SELF_HOSTED, SESSION_COOKIE, sessionValid } from '@/lib/selfhost-auth';
import { resolveWorkplaneUserId } from '@/lib/workplane-resolve';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

/** Mirrors HR_USERS_STORE in customization/manifest.json's wp-users-env. */
const USERS_STORE = process.env.HR_USERS_STORE || '/data/workplane-users.json';

/** Roles the gateway will accept — MUST stay identical to ROLE_RANK's keys in
 *  gateway/workplane_users.py (`user`, `manager`, `administrator`).
 *
 *  This set said `admin` once, and the mismatch failed silently in the worst direction: the store
 *  holds `administrator`, so `ROLES.has('administrator')` was false, this route rewrote a real
 *  administrator to `user`, and normalize() in lib/workplane-users.ts accepted that as a
 *  legitimate answer. The visible result was an admin UI reporting "Only an administrator may
 *  manage users" to the only person who was one, on a page that answered 200. lib/workplane-users.ts
 *  had already fixed this exact mismatch on the client side; the fix never covered this server
 *  route, and no gateway test could catch it because the bug lives entirely across the
 *  UI<->gateway boundary where no single suite spans it.
 *
 *  An unrecognised role falls through to `user` (least privilege) rather than being passed on
 *  for a screen to interpret — the same reasoning as normalize() on the client.
 */
const ROLES = new Set(['user', 'manager', 'administrator']);

interface StoredUser {
  id?: unknown;
  email?: unknown;
  display_name?: unknown;
  role?: unknown;
  disabled?: unknown;
  disabled_at?: unknown;
}

/** Every record, so a DISABLED user can still be reported as disabled. resolveWorkplaneUserId
 *  returns null for those, which is right for signing and wrong for explaining. */
function readUsers(): StoredUser[] {
  try {
    const doc = JSON.parse(readFileSync(USERS_STORE, 'utf8')) as { users?: StoredUser[] } | StoredUser[];
    const list = Array.isArray(doc) ? doc : Array.isArray(doc?.users) ? doc.users : [];
    return list.filter((u): u is StoredUser => !!u && typeof u === 'object');
  } catch {
    return [];
  }
}

export async function GET(req: Request & { cookies: { get: (n: string) => { value: string } | undefined } }) {
  if (!SELF_HOSTED) return Response.json({ detail: 'not a self-hosted instance' }, { status: 404 });

  const trusted = AUTH_DISABLED || await sessionValid(req.cookies.get(SESSION_COOKIE)?.value);
  if (!trusted) return Response.json({ detail: 'not signed in' }, { status: 401 });

  // The resolver owns the box-credential -> user mapping, so this route and the BFF that SIGNS
  // that id can never disagree about who is signed in. Duplicating the mapping here is how the
  // nav ends up showing one person while the gateway enforces another.
  // The session token MUST be passed in. Calling `resolveWorkplaneUserId()` with no argument made
  // this route fall straight through to the box-credential fallback, which matches no user in the
  // store — so it answered `{"user": null}` for a correctly signed-in administrator and the nav
  // hid every adminOnly entry, for everyone, permanently. It was invisible: 200 on the route, the
  // page rendered fine, and the only symptom was a menu that never grew the entries.
  const id = await resolveWorkplaneUserId(req.cookies.get(SESSION_COOKIE)?.value);
  const match = id
    ? readUsers().find((u) => String(u.id ?? u.email ?? '').trim().toLowerCase() === id.toLowerCase())
    : null;
  if (!id || !match) return Response.json({ user: null });

  const rawRole = String(match.role ?? 'user');
  const display = String(match.display_name ?? '').trim();
  return Response.json({
    user: {
      id,
      display_name: display || id,
      role: ROLES.has(rawRole) ? rawRole : 'user',
      disabled: match.disabled === true
        || (typeof match.disabled_at === 'string' && !!match.disabled_at),
    },
  });
}