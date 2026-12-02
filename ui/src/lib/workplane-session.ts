// WORKPLANE (Phase 3): which Workplane account this browser signed in as.
//
// Node-only, Edge-safe: uses the same WebCrypto HMAC as lib/selfhost-auth.ts and no filesystem, so
// the MIDDLEWARE can read it. The middleware cannot read the user store (that is on disk, behind
// node:fs, and importing that module would drag it into the Edge bundle and fail the build).
//
// WHY THIS EXISTS. Upstream's self-hosted session answers exactly one question: "does this browser
// hold the box's credential?" There is no person behind it — edition.ts pins LOCAL_MEMBER to
// local@localhost and every request is stamped with it, so on a shared instance every person IS
// the same person as far as the gateway is concerned. Contract §24 asks for a clear authenticated
// user identity and §58 requires that not be blindly exposed in a multi-user context. Phase 3
// built the roles, ownership and admin split; this is the part that makes two people two people.
//
// §24 also says: "Do not build a second authentication mechanism if the existing application can be
// extended appropriately." That is what this does. It does not mint a new cookie, replace the login
// form, or add a second gate. It adds an optional `who` claim to the cookie upstream already sets
// and already verifies, and it is signed with the SAME key and checked with the SAME constant-time
// compare. An upstream session with no claim is still a valid session — see verify().
//
// The claim is signed, so the browser cannot change who it is. It carries no password material and
// no secret: the id is the email the operator gave the account, which the console already displays
// in the account menu. Signing it means it cannot be swapped for another user, which is the whole
// point — an unsigned id would be self-asserted identity, exactly the §57 hole.
const enc = new TextEncoder();

// Bumped ONLY if the claim format changes incompatibly. The upstream cookie stays `v1` so a
// rollback to an un-customized console still accepts the cookies this module mints — an instance
// that cannot log in after a failed rollback cannot be recovered from the console.
const WHO_VERSION = 'wp1';

// Same key as the upstream session: HR_SESSION_KEY. A second key would be a second thing to
// provision and a second thing to get wrong, and the id is already covered by the cookie's own
// signature once present.
const KEY_PREFIX = 'hr-selfhost:';

async function hmac(message: string, key: string): Promise<string> {
  const k = await crypto.subtle.importKey(
    'raw', enc.encode(KEY_PREFIX + key),
    { name: 'HMAC', hash: 'SHA-256' }, false, ['sign'],
  );
  const sig = await crypto.subtle.sign('HMAC', k, enc.encode(message));
  return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, '0')).join('');
}

/** Length-independent compare. A plain === leaks how much of a secret was right via timing. */
function sameSecret(a: string, b: string): boolean {
  const x = enc.encode(a);
  const y = enc.encode(b);
  let diff = x.length ^ y.length;
  const n = Math.max(x.length, y.length);
  for (let i = 0; i < n; i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

/** The session key, matching lib/selfhost-auth.ts's bootSessionKey(). */
function key(): string {
  return process.env.HR_SESSION_KEY || '';
}

/**
 * Mint the `who` claim for a signed-in Workplane user.
 *
 * Format: `wp1.<expiry>.<base64url id>.<sig>` — hex-free and dot-free in the payload so the id can
 * contain an email address without needing to be escaped. User ids ARE email addresses, and an
 * earlier token format split on every dot, which rejected exactly the users whose addresses contain
 * a dot in the local part. The id is base64url for that reason.
 */
export async function mintWho(userId: string, ttlMs: number): Promise<string> {
  const expires = Date.now() + ttlMs;
  const b64 = base64UrlEncode(userId);
  const body = `${WHO_VERSION}.${expires}.${b64}`;
  return `${body}.${await hmac(body, key())}`;
}

export interface WhoClaim {
  userId: string;
  expires: number;
}

/**
 * Verify a `who` claim, returning the user id it names.
 *
 * Returns null for anything unverified: absent, malformed, expired, wrong version, or a signature
 * that does not match. Callers must treat null as "no Workplane identity claimed" and fall back to
 * the single-credential behaviour — never as an error, because an instance with Workplane users
 * switched off must keep working exactly as before.
 *
 * The signature is checked BEFORE the id is returned, and the expiry is checked before the compare
 * so an expired-but-valid token is rejected cheaply. Both orderings are safe here because the id is
 * not used until this function has returned it.
 */
export async function verifyWho(claim: string | undefined): Promise<WhoClaim | null> {
  if (!claim) return null;
  const parts = claim.split('.');
  if (parts.length !== 4 || parts[0] !== WHO_VERSION) return null;
  const [, expiresRaw, b64, sig] = parts;
  const expires = Number(expiresRaw);
  if (!Number.isFinite(expires) || Date.now() > expires) return null;
  const body = `${WHO_VERSION}.${expiresRaw}.${b64}`;
  if (!sameSecret(sig, await hmac(body, key()))) return null;
  let userId: string;
  try {
    userId = base64UrlDecode(b64);
  } catch {
    return null;
  }
  // An empty id is not an identity. It would sign as "nobody" and, depending on the caller, either
  // match an unowned record or produce a header the gateway refuses — both worse than no claim.
  if (!userId.trim()) return null;
  return { userId: userId.trim(), expires };
}

/**
 * Pack a `who` claim into a session token minted by lib/selfhost-auth.ts.
 *
 * The upstream token is `v1.<expires>.<sig>`. The claim is appended as a 4th dot-separated field
 * rather than nested inside the signed body, so an un-customized console reading a customized
 * cookie still sees exactly the upstream shape it expects for the first three fields and ignores
 * the rest. That is what makes the customization revertible without locking anyone out.
 */
export async function attachWho(sessionToken: string, userId: string, ttlMs: number): Promise<string> {
  return `${sessionToken}.${await mintWho(userId, ttlMs)}`;
}

/** The `who` field of a session token, or undefined. Unverified — pass it to verifyWho(). */
export function whoFromSession(sessionToken: string | undefined): string | undefined {
  if (!sessionToken) return undefined;
  const parts = sessionToken.split('.');
  // v1.<expires>.<sig>.<who...>; the claim itself contains no dots (base64url).
  if (parts.length < 4) return undefined;
  return parts.slice(3).join('.');
}

/** Whether a session token carries a Workplane claim at all, without verifying it. */
export function sessionHasWho(sessionToken: string | undefined): boolean {
  return whoFromSession(sessionToken) !== undefined;
}

// base64url: '+' and '/' become '-' and '_', and padding is dropped, so the payload is safe inside a
// dot-delimited cookie field. Implemented directly rather than via Buffer because this module runs
// in the Edge runtime, where Buffer is not available.
function base64UrlEncode(s: string): string {
  const bytes = enc.encode(s);
  let bin = '';
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function base64UrlDecode(b64: string): string {
  const norm = b64.replace(/-/g, '+').replace(/_/g, '/');
  const padded = norm + '='.repeat((4 - (norm.length % 4)) % 4);
  const bin = atob(padded);
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}