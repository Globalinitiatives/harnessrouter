// WORKPLANE (Phase 3): check a Workplane account's credentials at the gateway.
//
// Node-only. The whole point of this module is that it does NOT verify anything: it forwards the
// credentials to the gateway's /v1/auth/workplane and returns the answer. workplane_users owns the
// scrypt hashing, and a second verifier here would be a second answer to "what makes a Workplane
// password valid". Two implementations of a credential check do not stay equal — one gets a
// workqueue, a rate limit or a KDF upgrade, and then they disagree about who may sign in.
//
// It is also off by default. HR_WORKPLANE_USERS is the same switch the gateway's enforcement reads,
// so there is exactly one flag for the whole feature: set it and Workplane accounts can sign in;
// leave it unset and this module returns null and the login route is byte-identical to upstream.
import { SELF_HOSTED } from '@/lib/selfhost-auth';

const GATEWAY = process.env.HARNESS_GATEWAY_URL || '';
const INTERNAL_KEY = process.env.HARNESS_INTERNAL_KEY || '';

export interface WorkplaneIdentity {
  id: string;
  displayName: string;
  role: string;
}

/** Whether per-user sign-in is switched on at all. */
export function workplaneLoginEnabled(): boolean {
  return SELF_HOSTED && process.env.HR_WORKPLANE_USERS === '1' && !!GATEWAY && !!INTERNAL_KEY;
}

/**
 * Ask the gateway whether these are a Workplane account's credentials.
 *
 * Returns the identity on success and null on ANY failure — wrong password, unknown id, disabled
 * account, Workplane switched off, gateway unreachable. The caller must not distinguish those: an
 * unknown id and a wrong password answer the same on purpose, and a gateway outage must not read
 * as "your account is wrong" when the truth is "the instance is busy".
 *
 * The internal key is attached because this is the console talking to its own gateway, and it is
 * never sent to the browser or logged.
 */
export async function workplaneLogin(
  id: string,
  password: string,
): Promise<WorkplaneIdentity | null> {
  if (!workplaneLoginEnabled()) return null;
  const wanted = id.trim();
  // Nothing to ask about. An empty id must not become a request, because a gateway that answers
  // "no" to it costs a round trip on every keystroke-driven submit and tells us nothing.
  if (!wanted || !password) return null;
  try {
    const res = await fetch(`${GATEWAY.replace(/\/$/, '')}/v1/auth/workplane`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-harness-internal': INTERNAL_KEY },
      body: JSON.stringify({ id: wanted, password }),
      cache: 'no-store',
    });
    if (!res.ok) return null;
    const body = await res.json().catch(() => null);
    const u = body?.user;
    if (!u || typeof u.id !== 'string' || !u.id.trim()) return null;
    return {
      id: u.id.trim(),
      displayName: typeof u.display_name === 'string' ? u.display_name : u.id.trim(),
      role: typeof u.role === 'string' ? u.role : 'user',
    };
  } catch {
    // An unreachable gateway is not an authentication result.
    return null;
  }
}