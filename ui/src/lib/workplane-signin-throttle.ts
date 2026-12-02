// WORKPLANE (Phase 7): throttle repeated sign-in failures. Never refuse -- only ever cost time.
//
// WHY THIS SHAPE
//
// The obvious design is a lockout: count failures, refuse past N. It was considered and rejected,
// and the reason is worth recording because it constrains everything else here.
//
// A lockout keyed on the ACCOUNT is a denial-of-service primitive against a real user. An attacker
// who knows (or guesses) that `ada@example.com` exists submits N wrong passwords for that name and
// the legitimate owner is now locked out of the console until the window expires. They never need
// the password. That is strictly worse than the guessing it prevents, because the credential it
// protects is one nobody else wants to steal -- it is the operator's own console, on their own box,
// behind their own login page.
//
// A lockout keyed on the SOURCE IP is better but incomplete: it fails the moment the attacker rotates
// addresses, which is a solved problem for anyone actually doing this, and it punishes a shared NAT
// egress (an office, a mobile carrier) for one person's behaviour.
//
// So: the limiter never returns a "locked out" answer. Every attempt is ANSWERED. What changes is
// how long the answer takes. After the first failure the response already waits 400ms; each further
// failure adds more, so N guesses cost O(N^2) wall-clock instead of O(N). Guessing stays possible --
// that is honest, and pretending otherwise would be a lie in the failure message -- but it stops being
// cheap, and it no longer matters that the target is a single account.
//
// WHY THE DELAY IS HERE AND NOT IN THE GATEWAY
//
// The gateway binds 127.0.0.1 only (see phase6_gateway.sh) and `/v1/auth/workplane` is reachable
// only from the console's own `/api/selfhost/login` -- it is not exposed by the BFF. So limiting at
// the UI route bounds every path a browser can take, and there is no second path to forget. A
// gateway-side limiter would also have to be keyed on something the gateway cannot see: it sits
// behind the console, so a forwarded-for header from the browser is attacker-controlled and must not
// be trusted as an identity.
//
// ENUMERATION
//
// The delay must never become an oracle. `UserStore.authenticate` already hashes on the unknown-id
// path so a missing account does not answer faster than an existing one, and the route already delays
// every rejection by 400ms regardless of reason. This module preserves that: the delay depends only
// on the VOLUME of failures, never on which account was named or whether it exists. A locked-out
// account and a nonexistent account produce the same delay after the same number of failures, so the
// throttle reveals nothing an attacker did not already learn from the uniform 401 itself.
//
// STATE
//
// An in-memory Map on the server process. Deliberately not persisted:
//
//   * a restart clears it, which is the right behaviour for a throttle -- it is a speed bump, not an
//     access-control decision, and an attacker must not be able to lock a user out by restarting it;
//   * it holds no credential material, only counts and timestamps;
//   * sharing it would need the gateway's store, and the gateway is not the thing being protected.
//
// The cost is that N gateway workers behind a load balancer each hold their own counters, so the
// effective limit is N times the configured one. That is a deliberate trade for a self-host console
// that runs a single process; the alternative is a shared store for a speed bump.

// Failures counted before the delay starts growing beyond the floor.
const FLOOR_ATTEMPTS = 1;
// The floor itself: the existing fixed 400ms, which every rejection already pays. Charged per
// attempt past the floor, so the first extra failure doubles rather than jumping to the ceiling.
// Exported because the login route adds it to the throttle's contribution, and the route must not
// carry its own copy of the number -- two literals for one floor is how they drift apart.
export const BASE_REJECTION_DELAY_MS = 400;
const BASE_DELAY_MS = BASE_REJECTION_DELAY_MS;
// Ceiling for a single response. Above this, refusing would be cheaper for the server than waiting,
// and this module never refuses -- so it stops here.
const MAX_DELAY_MS = 8000;
// Forget a counter this long after its last failure. Without this the Map grows one entry per
// distinct id or address tried, which on a self-host box is bounded by whoever is guessing but is
// still an unbounded map in principle.
const IDLE_TTL_MS = 15 * 60 * 1000;

interface Counters {
  /** Consecutive failures attributed to this key. Reset by any success. */
  failures: number;
  /** When that most recent failure happened, for the idle expiry. */
  lastFailureMs: number;
}

const counters = new Map<string, Counters>();

function nowMs(): number {
  return Date.now();
}

function sweep(now: number): void {
  // Iterating a Map while deleting its current entry is safe in JS, and the map is tiny.
  for (const [key, c] of counters) {
    if (now - c.lastFailureMs > IDLE_TTL_MS) counters.delete(key);
  }
}

/**
 * The key failures are attributed to.
 *
 * Per-account AND per-address, as two independent keys, so neither dimension alone is sufficient to
 * exhaust a victim's limit. Guessing many passwords for ONE account raises only that account's
 * counter; spraying ONE password across many accounts raises only the address's.
 *
 * The address comes from `x-forwarded-for` / `x-real-ip`, which are attacker-controlled unless a proxy
 * in front of the console rewrites them. That is acceptable here precisely because the consequence of
 * a forged address is only that the attacker throttles THEMSELVES -- forging the header grants no
 * access and blocks no third party, so there is nothing to gain from lying about it. The account half
 * of the key is not forgeable and is what actually bounds a targeted attack.
 *
 * An id is normalized to lower case so `Ada@example.com` and `ada@example.com` are one account's worth
 * of budget. `canonical_user_id` is not used here on purpose: this module must not be able to fail
 * differently for two spellings of the same name.
 */
function keysFor(userId: string, address: string): string[] {
  const id = userId.trim().toLowerCase();

  // NO address bucket at all when the address is unknown.
  //
  // The first draft returned `addr:unknown` when no forwarding header was present, which is a
  // denial-of-service primitive against every legitimate user of the console. Measured: with no
  // proxy header, six failures against six DIFFERENT accounts fill one shared `addr:unknown`
  // counter, and an honest user who then mistypes their own password once pays ~2.8s for a typo.
  // Anyone who can reach the login form could charge every real user an unbounded wait by guessing
  // names they do not even own -- which is precisely the outcome this design was chosen to avoid.
  //
  // So an absent address yields ONLY the account key. The account half still bounds a targeted
  // attack, and that is the half an attacker cannot forge. What is lost is per-address limiting
  // when nothing identifies the address, which was never trustworthy anyway -- `x-forwarded-for`
  // is attacker-controlled, so a real per-address limit would need a trusted proxy in front, which
  // this self-host console does not assume.
  if (!address.trim()) return [`id:${id}`];

  return [`id:${id}`, `addr:${address.trim()}`];
}

/**
 * How long to wait before answering, given how many failures this key already has.
 *
 * `BASE_DELAY_MS * failures` rather than a table. It needs no policy table to keep in sync with the
 * code, it degrades continuously rather than in steps, and the ceiling bounds it. The first extra
 * failure therefore costs 800ms, the second 1.2s, the tenth 4.0s, and the twentieth is clamped to
 * the 8s ceiling.
 */
export function delayForFailures(failures: number): number {
  if (failures <= FLOOR_ATTEMPTS) return 0;
  return Math.min(MAX_DELAY_MS, BASE_DELAY_MS * failures);
}

function readAddress(req: { headers: { get(name: string): string | null } }): string {
  // First entry of x-forwarded-for is the original client by convention. Read defensively: a header
  // this code does not control is untrusted input, and a malformed one must not throw.
  const fwd = req.headers.get('x-forwarded-for');
  if (fwd) {
    const first = fwd.split(',')[0]?.trim();
    if (first) return first;
  }
  return req.headers.get('x-real-ip')?.trim() || '';
}

/** Drop this caller's counters. Called after any success, so a typo does not penalize the next try. */
export function resetThrottle(userId: string, address: string): void {
  for (const key of keysFor(userId, address)) counters.delete(key);
}

/** Test seam: the live counter count for a key. Not used by the route. */
export function throttleState(userId: string, address: string): { failures: number } {
  const worst = keysFor(userId, address).reduce((max, key) => {
    const c = counters.get(key);
    return c && c.failures > max ? c.failures : max;
  }, 0);
  return { failures: worst };
}

/** Test seam: forget everything. Without this a test run inherits the previous run's counters. */
export function resetAllThrottles(): void {
  counters.clear();
}

/**
 * Record a failed sign-in and return how long to wait before answering.
 *
 * Returns 0 for the first failure, because the route already applies its own 400ms and this must not
 * double-charge it.
 */
export function recordFailure(userId: string, address: string): number {
  const now = nowMs();
  sweep(now);
  let worst = 0;
  for (const key of keysFor(userId, address)) {
    const c = counters.get(key);
    const failures = (c && now - c.lastFailureMs <= IDLE_TTL_MS ? c.failures : 0) + 1;
    counters.set(key, { failures, lastFailureMs: now });
    if (failures > worst) worst = failures;
  }
  return delayForFailures(worst);
}

/**
 * What a legitimate caller needs from this module, in one call.
 *
 * On success: clear the counters and answer immediately. A real user who mistypes twice must not
 * inherit a growing delay for the rest of their session's worth of typos.
 *
 * On failure: charge the delay to BOTH keys and return the larger, so the caller waits once for the
 * worse of the two.
 */
export function throttleSignIn(
  req: { headers: { get(name: string): string | null } },
  userId: string,
  ok: boolean,
): number {
  const address = readAddress(req);
  if (ok) {
    resetThrottle(userId, address);
    return 0;
  }
  return recordFailure(userId, address);
}