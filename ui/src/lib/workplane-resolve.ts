// WORKPLANE (Phase 3): which Workplane account this browser is signed in as.
//
// Node-only: it reads the user store from disk. Deliberately separate from
// ./workplane-users.ts, which is the browser's model and must stay free of node:fs and of any key.
//
// THE CHAIN, and why each hop exists:
//
//   login form -> /api/selfhost/login -> gateway /v1/auth/workplane -> signed session cookie
//                                                                            |
//   BFF /api/harness/* -> reads the cookie -> verifyWho() -> signed x-workplane-user -> gateway
//
// The password is checked in exactly ONE place — the gateway's UserStore.authenticate, which owns
// the scrypt hashing. The console forwards credentials; it never hashes, compares or stores them.
// Two verifiers would be two answers to "what makes a Workplane password valid", and they drift.
//
// §24 says not to build a second authentication mechanism. This is the same login form, the same
// POST route and the same signed cookie as upstream. Only two things are added: the credential
// check can name a Workplane account as well as the box, and the cookie can carry a signed `who`
// claim. A rollback drops both and the instance still logs in.
//
// THE FALLBACK IS DELIBERATE, and it is the thing most likely to be "simplified" into a bug later:
// when the session carries no verified claim, this resolves the way it did before per-user sign-in
// existed — the box credential's username, matched against the store. That keeps a Workplane
// instance working after a rollback, after a restart with an old cookie, and for any browser
// holding a cookie minted before per-user sign-in shipped. It cannot be used to become a
// DIFFERENT person: the username comes from the credential the browser already proved it holds, not
// from anything the browser can choose.
import { readFileSync } from 'node:fs';

import { authUser } from './selfhost-credentials';
import { whoFromSession, verifyWho } from './workplane-session';

/** Mirrors HR_USERS_STORE. One path, named once per language — two copies is how a user store
 *  ends up written somewhere the gateway never reads. */
const DEFAULT_STORE = process.env.HR_USERS_STORE || '/data/workplane-users.json';

/**
 * The store this module reads, evaluated per call rather than captured at import.
 *
 * Reading `process.env` on each call instead of once at module load is what makes the resolver
 * testable and, more importantly, makes it correct: `HR_USERS_STORE` is fixed for the life of the
 * process in production, but a module-level capture silently ignores any later change — which is
 * how a test ends up asserting against a stale store and calling it a pass. Same reason upstream
 * stubs `_env_runner` per test in the gateway suite rather than monkeypatching a module global.
 */
let _storeOverride: string | null = null;

/** Test seam: point this module at a different store file, or null to restore the environment. */
export function __setStorePath(path: string | null): void {
  _storeOverride = path;
}

function storePath(): string {
  return _storeOverride ?? process.env.HR_USERS_STORE ?? DEFAULT_STORE;
}

/**
 * One record from HR_USERS_STORE.
 *
 * The field names are the GATEWAY's, camelCase, because workplane_users.User.to_json() is what
 * writes the file: `displayName`, `disabledAt`, `passwordHash`. An earlier version of this file
 * spelled them `display_name` / `disabled_at` — Python conventions — which meant isDisabled() read
 * a field that is never written, so EVERY disabled user resolved as enabled and kept working.
 * Snake_case in the TypeScript and camelCase in the Python is exactly how that happened: each side
 * was internally consistent and the mismatch was invisible.
 *
 * The snake_case spellings are still accepted below as a fallback, because a store written by an
 * older build may carry them. Reading both is defensible here precisely because reading only one is
 * a security bug rather than a cosmetic one.
 */
interface StoredUser {
  id?: unknown;
  email?: unknown;
  display_name?: unknown;
  displayName?: unknown;
  role?: unknown;
  disabled?: unknown;
  disabled_at?: unknown;
  disabledAt?: unknown;
}

/** Box username, case-folded.
 *
 * From authUser(), NOT from HR_AUTH_USER: the operator can change the box username from the
 * profile page, which writes the credential file, and reading the env var instead would keep
 * resolving the OLD name forever — silently turning a renamed box into "no Workplane user" and
 * dropping it back to upstream behaviour with nothing on screen to say why.
 */
function boxUsername(): string {
  return authUser().trim().toLowerCase();
}

function readUsers(): StoredUser[] {
  try {
    const doc = JSON.parse(readFileSync(storePath(), 'utf8')) as { users?: StoredUser[] } | StoredUser[];
    const list = Array.isArray(doc) ? doc : Array.isArray(doc?.users) ? doc.users : [];
    return list.filter((u): u is StoredUser => !!u && typeof u === 'object');
  } catch {
    return [];   // absent until an operator creates a user; must not break every request
  }
}

/** The stored record for `id`, or null.
 *
 * Case-insensitive, because a person types their own address and mail is case-insensitive in
 * practice; the gateway canonicalizes the same way, so both sides agree on which account a given
 * address names.
 */
function findUser(id: string): StoredUser | null {
  const wanted = id.trim().toLowerCase();
  if (!wanted) return null;
  for (const u of readUsers()) {
    const stored = String(u.id ?? u.email ?? '').trim();
    if (stored.toLowerCase() === wanted) return u;
  }
  return null;
}

/**
 * Whether a record is disabled. Checks BOTH spellings and treats any non-null timestamp as
 * disabled, because the store writes an int epoch (`disabledAt: 1700000000`) — a check for a
 * non-empty STRING returns false for a number, which is how a disabled account came to resolve as
 * enabled. Truthiness of the value is the test; its type is not.
 */
function isDisabled(u: StoredUser): boolean {
  if (u.disabled === true) return true;
  for (const v of [u.disabledAt, u.disabled_at]) {
    if (typeof v === 'number' && Number.isFinite(v)) return true;
    if (typeof v === 'string' && v.trim() !== '') return true;
  }
  return false;
}

/**
 * The Workplane user id for this request, or null.
 *
 * null means "send no user header", and the gateway then keeps upstream's behaviour. That is the
 * correct answer for an instance with no users configured, and for one whose credential has no
 * matching record — signing a name the gateway does not know would only earn a 403.
 *
 * Order matters: the VERIFIED session claim is tried first, and only an ABSENT or unverifiable
 * claim falls back to the box credential. A present-but-invalid claim can only ever reach the
 * fallback, which names the box's own user — it cannot become anyone else, because the claim is
 * the only browser-supplied input and an unverified one is never read.
 *
 * A disabled account is signed as nobody: the gateway refuses a header naming a disabled user, so
 * sending one would turn "correctly disabled" into "403 on every page".
 *
 * The session token is a parameter rather than read here because this module must stay usable from
 * the middleware, which reads the cookie itself. It defaults to undefined, which means "no claim"
 * and therefore the box-credential fallback.
 */
export async function resolveWorkplaneUserId(
  sessionToken: string | undefined = undefined,
): Promise<string | null> {
  const claim = await verifyWho(whoFromSession(sessionToken));
  if (claim) {
    const u = findUser(claim.userId);
    if (!u) {
      // The claim is signed but the account has since been deleted. Sending the id anyway would
      // earn a 403 on every page; sending nothing keeps the instance usable, which is the same
      // answer an unclaimed caller already gets.
      return null;
    }
    return isDisabled(u) ? null : canonicalId(u);
  }

  const wanted = boxUsername();
  if (!wanted) return null;
  const u = findUser(wanted);
  if (!u) return null;
  return isDisabled(u) ? null : canonicalId(u);
}

/** The record's canonical id, in the store's own spelling (camelCase first, as written). */
function canonicalId(u: StoredUser): string {
  return String(u.id ?? u.email ?? '').trim();
}