// WORKPLANE (Phase 3): signing the Workplane user header the gateway verifies.
//
// Node-only, and that is the point: this is the one place that holds HARNESS_INTERNAL_KEY, and it
// must never be imported into the Edge bundle or the middleware. Everything the browser may see
// lives in ./workplane-users.ts, which has no key material at all.
//
// The MAC format and the verification rules must match gateway/workplane_authz.py exactly:
//   token = `wp1.<user id>.<hex hmac-sha256(secret, "wp1.<user id>")>`
//   verified with a constant-time compare.
//
// Two details that are easy to get wrong and fail only for some users:
//   * user ids are email addresses, so the MAC is split off the END. Splitting on every '.' breaks
//     for exactly the users whose addresses contain a dot in the local part;
//   * the secret is the internal key, because that is the one secret both sides already have and
//     that self-host is guaranteed to have. HARNESS_SESSION_KEY would be a second key to provision.
import { createHmac, timingSafeEqual } from 'node:crypto';

const VERSION = 'wp1';

/** The header name. Must match gateway/workplane_authz.py USER_HEADER. */
export const USER_HEADER = 'x-workplane-user';

function secret(): string {
  // Empty means Phase 3 is off. An empty key must NOT sign: an HMAC under an empty secret is
  // computable by anyone who read this file, which would turn the header into a self-asserted
  // identity — precisely the hole the signed header exists to close.
  return process.env.HARNESS_INTERNAL_KEY || '';
}

/** The signed header value for `userId`, or null when Workplane cannot identify the caller.
 *
 *  null is a real answer and not an error: with no internal key there is no signing key, and the
 *  gateway keeps upstream behaviour for a caller that sends no user header. Returning an unsigned
 *  or wrongly-keyed value instead would be worse than sending nothing.
 */
export async function signedUserHeader(userId: string | null | undefined): Promise<string | null> {
  const id = (userId ?? '').trim();
  if (!id) return null;
  const key = secret();
  if (!key) return null;
  const body = `${VERSION}.${id}`;
  const mac = createHmac('sha256', key).update(body).digest('hex');
  return `${body}.${mac}`;
}

/** Verify a token, exactly as the gateway does. Used by this repo's own tests to prove the two
 *  implementations agree; the gateway never calls back into the UI. */
export function verifySignedUserHeader(token: string | null | undefined): string | null {
  if (!token) return null;
  const firstDot = token.indexOf('.');
  const lastDot = token.lastIndexOf('.');
  if (firstDot <= 0 || lastDot <= firstDot) return null;
  if (token.slice(0, firstDot) !== VERSION) return null;
  const id = token.slice(firstDot + 1, lastDot);
  const mac = token.slice(lastDot + 1);
  if (!id || !mac) return null;
  const key = secret();
  if (!key) return null;
  const want = createHmac('sha256', key).update(`${VERSION}.${id}`).digest('hex');
  const a = Buffer.from(mac, 'utf8');
  const b = Buffer.from(want, 'utf8');
  if (a.length !== b.length || !timingSafeEqual(a, b)) return null;
  return id;
}