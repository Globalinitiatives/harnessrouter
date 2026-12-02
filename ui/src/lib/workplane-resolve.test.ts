// WORKPLANE (Phase 3): tests for resolveWorkplaneUserId — WHICH account a request is made as.
//
// This is the join between the signed session claim and the gateway's ownership rules, so it is
// where "two people are two people" is actually decided. The behaviours that matter:
//
//   * a verified claim resolves to THAT account, not the box's identity;
//   * an absent claim falls back to the box credential (so an old cookie still works);
//   * an INVALID claim can never name anyone but the box's own user;
//   * a disabled or deleted account signs as nobody, so the failure is "no identity" and not a
//     403 on every page.
//
// It reads the user store from disk and verifies real HMACs, so it runs against a temporary store
// rather than mocks: a mocked store would happily agree with a bug in how the store is consulted.
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { after, before, test } from 'node:test';

process.env.HR_SESSION_KEY = 'resolver-test-key';

// Set BEFORE any import of the modules under test. selfhost-credentials.ts captures
// `const ENV_USER = process.env.HR_AUTH_USER` at module evaluation, so a value assigned later —
// inside before(), or mid-suite — is silently ignored and the suite quietly tests whatever name
// was in the environment when the module first loaded. That is why these four assertions were
// answering 'ada@example.com' no matter what they set.
//
// 'operator-not-a-workplane-user' is deliberately NOT a store account, so "nobody" is the only
// correct answer whenever the store cannot substantiate an identity. The fallback's positive case
// pins its own box user explicitly.
// A fixed path, absent until a test writes it. It cannot be repointed later: CREDENTIAL_STORE is
// captured at import, like ENV_USER.
export const CREDENTIAL_FILE = join(tmpdir(), 'wp-resolve-auth.json');
process.env.HR_AUTH_STORE = CREDENTIAL_FILE;
process.env.HR_AUTH_USER = 'operator-not-a-workplane-user';

type Resolve = typeof import('./workplane-resolve.ts');

/**
 * Records in the GATEWAY's serialization — camelCase, and `disabledAt` as an int epoch, because
 * that is what workplane_users.User.to_json() writes. An earlier fixture here used snake_case and
 * a string timestamp, i.e. a format the product never produces; it passed against a resolver that
 * had the matching blind spot, which is precisely how "every disabled user stays enabled" reached
 * a green suite. The fixture must be the real format or it tests nothing.
 */
const USERS = [
  { id: 'ada@example.com',  displayName: 'Ada',  role: 'manager', salt: 's', passwordHash: 'h' },
  { id: 'sam@example.com',  displayName: 'Sam',  role: 'user',    salt: 's', passwordHash: 'h' },
  { id: 'gone@example.com', displayName: 'Gone', role: 'user',    salt: 's', passwordHash: 'h',
    disabledAt: 1700000000 },
];

let dir: string;

before(() => {
  dir = mkdtempSync(join(tmpdir(), 'wp-resolve-'));
  writeFileSync(join(dir, 'users.json'), JSON.stringify({ users: USERS }));
  process.env.HR_USERS_STORE = join(dir, 'users.json');
  // The credential path is fixed (CREDENTIAL_STORE is frozen at import), so a file left by an
  // earlier run would silently make every test see a box user that happens to be a store account.
  // Removed here so each run starts from the same state.
  if (existsSync(CREDENTIAL_FILE)) rmSync(CREDENTIAL_FILE);
});

after(() => { /* the OS reaps mkdtemp; nothing to clean */ });

// Imported lazily so the env above is set before the module reads it.
async function load(): Promise<Resolve> {
  return await import('./workplane-resolve.ts');
}

/** Point the resolver at a specific store file for ONE test, and always restore it.
 *
 * Tests use this rather than mutating HR_USERS_STORE because the store path is what differs between
 * them, and sharing one process-wide value made each test depend on the order the others ran in:
 * a credential file written by the fallback test leaked into the three tests after it, which
 * answered a user instead of null and looked like a product bug. Per-test state removes the
 * coupling instead of ordering around it.
 */
async function withStore<T>(path: string | null, fn: (m: Resolve) => Promise<T>): Promise<T> {
  const m = await load();
  m.__setStorePath(path);
  try {
    return await fn(m);
  } finally {
    m.__setStorePath(null);
  }
}

// The upstream session shape; the claim is appended as a 4th field.
const UPSTREAM = 'v1.99999999999999.deadbeef';

test('a signed claim resolves to the account it names', async () => {
  const { resolveWorkplaneUserId } = await load();
  const { attachWho } = await import('./workplane-session.ts');
  const cookie = await attachWho(UPSTREAM, 'ada@example.com', 60_000);
  assert.equal(await resolveWorkplaneUserId(cookie), 'ada@example.com');
});

test('two different claims resolve to two different accounts', async () => {
  // The assertion per-account sign-in exists to make possible. Before it, every browser resolved
  // to the same id, which is why two people shared one identity.
  const { resolveWorkplaneUserId } = await load();
  const { attachWho } = await import('./workplane-session.ts');
  const ada = await resolveWorkplaneUserId(await attachWho(UPSTREAM, 'ada@example.com', 60_000));
  const sam = await resolveWorkplaneUserId(await attachWho(UPSTREAM, 'sam@example.com', 60_000));
  assert.equal(ada, 'ada@example.com');
  assert.equal(sam, 'sam@example.com');
  assert.notEqual(ada, sam);
});

test('the claim wins over the box credential', async () => {
  // Order matters. If the box username were consulted first, every Workplane user would collapse
  // into the box's single identity — precisely the bug this replaces.
  const { resolveWorkplaneUserId } = await load();
  const { attachWho } = await import('./workplane-session.ts');
  const cookie = await attachWho(UPSTREAM, 'sam@example.com', 60_000);
  // HR_AUTH_USER is a name that is NOT a store account, so a box-first resolver would answer
  // null and this test would fail — which is what makes it a test of ORDER rather than of the
  // claim in isolation.
  assert.equal(await resolveWorkplaneUserId(cookie), 'sam@example.com');
});

test('a claim is matched case-insensitively', async () => {
  const { resolveWorkplaneUserId } = await load();
  const { attachWho } = await import('./workplane-session.ts');
  const cookie = await attachWho(UPSTREAM, 'Ada@Example.COM', 60_000);
  assert.equal(await resolveWorkplaneUserId(cookie), 'ada@example.com');
});

test('a claim for a deleted account resolves to nobody', async () => {
  // The account is gone but the claim is still signed. Sending the id would earn a 403 on every
  // page; sending nothing keeps the instance usable.
  const { resolveWorkplaneUserId } = await load();
  const { attachWho } = await import('./workplane-session.ts');
  const cookie = await attachWho(UPSTREAM, 'deleted@example.com', 60_000);
  assert.equal(await resolveWorkplaneUserId(cookie), null);
});

test('a claim for a disabled account resolves to nobody', async () => {
  const { resolveWorkplaneUserId } = await load();
  const { attachWho } = await import('./workplane-session.ts');
  const cookie = await attachWho(UPSTREAM, 'gone@example.com', 60_000);
  assert.equal(await resolveWorkplaneUserId(cookie), null);
});

test('a forged claim cannot name another account', async () => {
  // Tampered payload, original signature. This is the attack; it must land on null, never on
  // 'ada@example.com'.
  const { resolveWorkplaneUserId } = await load();
  const { attachWho } = await import('./workplane-session.ts');
  const real = await attachWho(UPSTREAM, 'ada@example.com', 60_000);
  const parts = real.split('.');
  const forged = [parts[0], parts[1],
    Buffer.from('root@example.com').toString('base64url'), parts[3]].join('.');
  const cookie = `${UPSTREAM}.${forged}`;
  const id = await resolveWorkplaneUserId(cookie);
  assert.ok(id !== 'root@example.com', 'a forged claim must never resolve to the named account');
});

test('an unsigned fourth cookie field is not a claim', async () => {
  // The box user is set to something that is NOT a Workplane user, so the ONLY way this could
  // resolve to ada@example.com is by reading the forged field. That makes the assertion about
  // forgery specifically, rather than about whichever credential happens to be configured.
  const { resolveWorkplaneUserId } = await load();
  const spoof = `${UPSTREAM}.wp1.9999999999999.YWRhQGV4YW1wbGUuY29t.notasignature`;
  assert.equal(await resolveWorkplaneUserId(spoof), null);
});

test('with no claim it falls back to the box credential', async () => {
  // The compatibility path. An instance whose cookie predates per-user sign-in must still resolve
  // to someone, or every request silently loses its identity after a restart.
  //
  // The box user is set through the CREDENTIAL FILE rather than HR_AUTH_USER, because
  // selfhost-credentials.ts freezes ENV_USER at module load while authUser() re-reads the file on
  // every call. The file is also what an operator actually changes from the profile page, so this
  // is the realistic path rather than a test-only convenience.
  // The file path is FIXED before any import: selfhost-credentials.ts exports
  // `CREDENTIAL_STORE` as a module-level const, so HR_AUTH_STORE assigned mid-suite is ignored
  // exactly like HR_AUTH_USER is. Writing the credential file at that fixed path is therefore the
  // only way to drive the fallback — and it is also the realistic path, since the file is what the
  // profile page writes when an operator renames their box user.
  writeFileSync(CREDENTIAL_FILE, JSON.stringify({
    user: 'ada@example.com', salt: 's', hash: 'h', updatedAt: 1,
  }));
  const { resolveWorkplaneUserId } = await load();
  assert.equal(await resolveWorkplaneUserId(UPSTREAM), 'ada@example.com');
  assert.equal(await resolveWorkplaneUserId(undefined), 'ada@example.com');
  // Removed immediately: the path is frozen at import, so leaving this file behind makes the box
  // user 'ada@example.com' for every test that runs after this one — which is a false PASS for a
  // test whose correct answer is null.
  rmSync(CREDENTIAL_FILE, { force: true });
});

test('the fallback cannot name anyone the browser did not already prove', async () => {
  // With a forged claim AND a box credential that is not a user, the answer is null — the fallback
  // never invents an identity.
  const { resolveWorkplaneUserId } = await load();
  const forged = `${UPSTREAM}.wp1.9999999999999.YWRhQGV4YW1wbGUuY29t.forged`;
  assert.equal(await resolveWorkplaneUserId(forged), null);
});

test('a missing store resolves to nobody rather than throwing', async () => {
  // Every request runs through this. A missing file must not take the console down. The box user
  // is not a Workplane user, so "nobody" is the only correct answer — an empty store must not
  // leave the caller claiming an identity it cannot substantiate.
  await withStore(join(dir, 'does-not-exist.json'), async (m) => {
    assert.equal(await m.resolveWorkplaneUserId(UPSTREAM), null);
  });
});

test('a corrupt store resolves to nobody rather than throwing', async () => {
  const { resolveWorkplaneUserId } = await load();
  const bad = join(dir, 'bad.json');
  writeFileSync(bad, '{ this is not json');
  await withStore(bad, async (m) => {
    assert.equal(await m.resolveWorkplaneUserId(UPSTREAM), null);
  });
});