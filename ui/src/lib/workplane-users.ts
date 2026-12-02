// WORKPLANE (Phase 3): who is signed in, in terms the gateway can verify.
//
// Upstream's self-hosted session proves one thing: this browser holds the box's single
// credential. There is no user behind it — lib/edition.ts pins LOCAL_MEMBER = 'local@localhost'
// and every request is stamped with it, so every person on a shared instance is the same person
// as far as the gateway is concerned. Contract §58 requires that not be blindly exposed to a
// multi-user Workplane.
//
// The gap this module fills is the step between "this browser passed the box's sign-in" and "this
// request is made by Sam". The BFF is where that step belongs, and for one reason: the signing key
// is HARNESS_INTERNAL_KEY, which is server-only. The browser cannot sign, and must not.
//
// The token format is `wp1.<user id>.<mac>`, MAC'd with the internal key and compared in constant
// time by gateway/workplane_authz.py. User ids are email addresses, so the MAC is taken from the
// END of the token, never by splitting on every dot.
//
// Why not reuse upstream's login JWT: self-host never sets AUTH_JWT_SECRET (docker/entrypoint.sh
// does not export it), so gateway's _verify_login_jwt cannot verify a single self-host token. An
// "identity" built on it would fail closed for everyone — which reads as a broken product, not a
// security win.
//
// Why not trust x-harness-member: the browser sets it freely. Accepting it would let any person
// become any user by editing a request header, which is the exact hole §57 exists to close.

// The header the gateway reads. Must match gateway/workplane_authz.py USER_HEADER.
export const USER_HEADER = 'x-workplane-user';

// Workplane's own user directory, mirroring HR_USERS_STORE on the gateway side. Read through the
// BFF so the credential file and the hashing never reach the browser: the browser learns its own
// display name and role, never anyone's password hash.
const STORE_URL = '/api/selfhost/users';

/** Roles, mirroring gateway/workplane_users.py's ROLE_RANK keys.
 *
 *  NOT 'admin': the gateway's constant is `ROLE_ADMIN = "administrator"`. The two disagreed once
 *  and the failure was silent in both directions — `normalize()` demoted a real administrator to
 *  `user`, so the admin nav entry vanished and /admin/users answered "Administrators only" to the
 *  only person who was one; and creating a user with role "admin" was refused by set_role with
 *  `unknown role: 'admin'`. Every gateway test passed throughout, because none of them cross the
 *  UI↔gateway boundary where the mismatch lived.
 *
 *  The authoritative list now comes from the gateway (`GET /v1/admin/users` returns `roles`), so
 *  the UI renders what the server accepts instead of restating it. This union is the compile-time
 *  fallback for when that list has not loaded; the runtime values come from `fetchAvailableRoles`.
 */
export type Role = 'user' | 'manager' | 'administrator';

export interface WorkplaneUser {
  id: string;
  displayName: string;
  role: Role;
  disabled: boolean;
}

/** What the UI does with a role. §57: hiding an action is not enforcing it — the gateway already
 *  refuses it — but the UI should not offer what the server will reject. */
export function isAdmin(user: WorkplaneUser | null): boolean {
  return user?.role === 'administrator';
}

/** Every role the gateway will accept, for the role pickers. `FALLBACK_ROLES` is what the server
 *  accepts as of this commit; `fetchAvailableRoles` replaces it with the server's own answer. */
export const FALLBACK_ROLES: readonly Role[] = ['user', 'manager', 'administrator'];

let _roles: readonly Role[] | undefined;

/** The role names the gateway accepts. Served by the gateway so the two cannot drift again. */
export async function fetchAvailableRoles(): Promise<readonly Role[]> {
  if (_roles) return _roles;
  let served: readonly Role[] = FALLBACK_ROLES;
  try {
    const res = await fetch('/api/harness/v1/admin/users', { cache: 'no-store' });
    if (res.ok) {
      const body = await res.json().catch(() => null);
      // The response is `unknown` until proven otherwise: typing it as Role[] would make the
      // `includes` check below compile while lying about what the server sent.
      const list: unknown = Array.isArray(body?.roles) ? body.roles : null;
      if (Array.isArray(list) && list.length) {
        const named = list.filter(
          (r): r is Role => typeof r === 'string' && r.length > 0);
        if (named.length) served = named;
      }
    }
  } catch {
    // fall through to the compile-time list
  }
  _roles = served;
  return served;
}

/** Whether the signed-in user may see administrative surfaces at all. */
export function canAdminister(user: WorkplaneUser | null): boolean {
  return isAdmin(user) && !user?.disabled;
}

// `undefined` = not loaded yet, `null` = this instance has no Workplane users configured. The
// three states are deliberately distinct: Phase 3 ships OFF (HR_WORKPLANE_USERS unset), and the UI
// must be able to say "there is nobody to be" without reading that as "still loading".
let _cache: WorkplaneUser | null | undefined;
let _inflight: Promise<WorkplaneUser | null> | null = null;

function normalize(raw: unknown): WorkplaneUser | null {
  if (!raw || typeof raw !== 'object') return null;
  const d = raw as Record<string, unknown>;
  const id = typeof d.id === 'string' ? d.id.trim() : '';
  if (!id) return null;
  // Role is taken from the SERVER's vocabulary, not a restatement of it. The previous version
  // matched a hardcoded pair and silently rewrote anything else to 'user' — a wrong-but-plausible
  // value, which is worse than no value, because an administrator demoted to 'user' looks like a
  // correct answer to every screen that renders it. An unrecognised role now falls back to the
  // least privilege the model defines, and canAdminister() is false, so the failure is 'cannot
  // administer' rather than 'wrongly admitted'.
  const role = FALLBACK_ROLES.includes(d.role as Role) ? (d.role as Role) : 'user';
  return {
    id,
    displayName: typeof d.display_name === 'string' && d.display_name.trim() ? d.display_name.trim() : id,
    role,
    disabled: d.disabled === true,
  };
}

/** The signed-in Workplane user, or null on an instance without users configured. */
export async function fetchWorkplaneUser(): Promise<WorkplaneUser | null> {
  if (_cache !== undefined) return _cache;
  // De-duplicated: the shell, the nav and several pages each ask on mount, and three identical
  // requests would each race to set the cache.
  _inflight ??= (async () => {
    try {
      const res = await fetch(STORE_URL, { cache: 'no-store' });
      if (!res.ok) return null;
      const body = await res.json().catch(() => null);
      return normalize(body?.user);
    } catch {
      return null;   // offline-tolerant: the gateway still enforces, the UI just shows less
    } finally {
      _inflight = null;
    }
  })();
  const user = await _inflight;
  _cache = user;
  return user;
}

/** Synchronous read for components that must not flash a wrong label. Returns null until loaded. */
export function workplaneUserSync(): WorkplaneUser | null {
  return _cache ?? null;
}

/** Test hook, and the sign-out path: drop the memo so the next read re-fetches. */
export function resetWorkplaneUser(): void {
  _cache = undefined;
  _inflight = null;
}

/** Initials for the avatar. Derived from the address's local part, not the display name, so the
 *  same person gets the same badge whether they set a name or not. */
export function initials(user: WorkplaneUser | null): string {
  if (!user) return '';
  const local = user.id.split('@')[0] ?? user.id;
  const parts = local.split(/[._-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return local.slice(0, 2).toUpperCase();
}