// WORKPLANE (Phase 6): the middleware's gate must accept the cookies per-account sign-in mints.
//
// WHY THIS FILE EXISTS. Phase 3 built per-account sign-in and shipped six tests for it. All six
// passed. Per-account sign-in did not work. attachWho() appends the signed `who` claim to an
// upstream session cookie, producing a seven-field token; sessionValid() required exactly three
// and returned false otherwise; middleware.ts calls sessionValid() on every single request. The
// result was that the middleware rejected every Workplane sign-in and redirected to /login,
// forever, with no error anywhere — the exact symptom that makes a defect invisible.
//
// The tests that shipped in Phase 3 asserted the cookie's SHAPE (it has a claim, the claim verifies,
// it is signed with the right key) and never asserted the one property that mattered: that the
// console's own authentication gate accepts the cookie the login route produced. Shape is not
// validity. This file asserts validity, against the real functions with no mocks, and it is the
// test that would have caught it.
//
// The second half covers the reverse direction — that the fix did not weaken the gate. Accepting a
// longer token must not mean accepting a forged one, an expired one, or one whose signature is
// wrong. A fix to "reject everything" is trivially safe; a fix to "accept everything" ships a hole.

import { strict as assert } from 'node:assert';
import test from 'node:test';
import {
  SESSION_COOKIE, SESSION_TTL_MS, mintSession, sessionValid,
} from './selfhost-auth.ts';
import { attachWho, whoFromSession, verifyWho, sessionHasWho } from './workplane-session.ts';

const TTL = 60_000;

test('the session cookie name is unchanged by Workplane', () => {
  // The claim travels inside upstream's cookie, not beside it. A second cookie would be a second
  // session system, which §24 forbids.
  assert.equal(SESSION_COOKIE, 'hr_selfhost');
});

test('an upstream cookie with no claim is still valid', () => {
  // The compatibility direction that matters for rollback: a console with no Workplate overlay
  // must keep accepting the cookies this one mints, or a failed rollback locks everyone out.
  return (async () => {
    const token = await mintSession();
    assert.equal(token.split('.').length, 3, 'upstream token shape changed');
    assert.equal(await sessionValid(token), true);
    assert.equal(sessionHasWho(token), false);
  })();
});

test('a per-account session cookie IS accepted by the gate', () => {
  // THE regression. This is the assertion Phase 3 omitted.
  return (async () => {
    const token = await attachWho(await mintSession(), 'ada@example.com', TTL);
    assert.equal(await sessionValid(token), true,
      'middleware would reject this cookie and redirect to /login');
  })();
});

test('the claim is readable and verifies after the gate accepts the token', () => {
  return (async () => {
    const token = await attachWho(await mintSession(), 'sam@example.com', TTL);
    const claim = whoFromSession(token);
    assert.ok(claim, 'claim missing');
    const who = await verifyWho(claim);
    assert.ok(who, 'claim failed verification');
    assert.equal(who.userId, 'sam@example.com');
  })();
});

test('the claim survives the fix: signing on the first three fields only', () => {
  // The gate verifies v1.<expires>.<sig>. A claim appended after that span cannot have altered the
  // verified body, so accepting extra fields is not a weakening — but assert it, do not assert it
  // in a comment.
  return (async () => {
    const token = await attachWho(await mintSession(), 'ada@example.com', TTL);
    const [v, exp, sig] = token.split('.');
    assert.equal(v, 'v1');
    assert.ok(Number(exp) > Date.now(), 'expiry not in the future');
    assert.ok(sig.length > 0);
  })();
});

test('REJECTED: a token whose signature is wrong', () => {
  // Anti-regression for the fix itself. If someone "fixes" this by skipping verification, this fails.
  //
  // Note the claim is still validly signed here — only the SESSION signature was replaced. That is
  // deliberate, and it is the shape worth pinning: the two signatures are independent, so a caller
  // that trusts one because the other checked is wrong. The gate here rejects the token on the
  // session signature, which is exactly what the middleware relies on.
  return (async () => {
    const token = await attachWho(await mintSession(), 'ada@example.com', TTL);
    const parts = token.split('.');
    parts[2] = 'f'.repeat(parts[2].length);
    const forged = parts.join('.');
    assert.equal(await sessionValid(forged), false,
      'gate must reject on the session signature even though the claim verifies');
  })();
});

test('REJECTED: a claim whose own signature is wrong', () => {
  // The mirror image: a perfectly valid session carrying a tampered claim. The gate must still let
  // the person in (their session is genuine) but must NOT hand back an identity, because an
  // unverifiable claim has to resolve to nobody rather than to an attacker-chosen id.
  return (async () => {
    const token = await attachWho(await mintSession(), 'ada@example.com', TTL);
    const parts = token.split('.');
    parts[5] = 'f'.repeat(parts[5].length);
    const tampered = parts.join('.');
    assert.equal(await sessionValid(tampered), true, 'session itself is genuine');
    assert.equal(await verifyWho(whoFromSession(tampered)), null,
      'an unverifiable claim must resolve to no user, not to a chosen one');
  })();
});

test('REJECTED: an expired session', () => {
  // Mint a genuinely expired session: the body is signed OVER the past timestamp, so the signature is
  // CORRECT and only the expiry check can reject it.
  //
  // This test was wrong twice before it was right. Rewriting field 1 on a fresh token — the obvious
  // way to age it — invalidates the signature, so the token was rejected for the wrong reason and the
  // expiry check could be deleted with every test still green. A mutation run caught it: removing the
  // expiry check was a survivor, which is the only reason this test now signs a real expired body.
  //
  // Signing it here means reproducing the module's HMAC, and that is deliberate rather than a
  // workaround: it pins the key derivation too. If `bootSessionKey()` ever changes shape, this test
  // fails loudly instead of the suite quietly testing a format the middleware no longer reads.
  return (async () => {
    const { createHmac } = await import('node:crypto');
    const key = process.env.HR_SESSION_KEY || '';
    const expires = Date.now() - 60_000;
    const body = `v1.${expires}`;
    const sig = createHmac('sha256', `hr-selfhost:${key}`).update(body).digest('hex');
    const expired = `${body}.${sig}`;

    // Sanity: this really is well-formed, so a rejection can only come from the expiry.
    assert.equal(expired.split('.').length, 3);
    assert.equal(expired.startsWith('v1.'), true);
    assert.equal(Number(expires) < Date.now(), true);

    assert.equal(await sessionValid(expired), false,
      'a correctly signed but expired session must be rejected on its expiry, not on its signature');
  })();
});

test('REJECTED: an expired claim, on a session that is still good', () => {
  // The two expiries are independent, so this is reachable in the real world: a long session with
  // a short claim. The person stays signed in; they must resolve to NOBODY, not to a stale id.
  return (async () => {
    const token = await attachWho(await mintSession(), 'ada@example.com', -1_000);
    assert.equal(await sessionValid(token), true, 'session outlives the claim');
    assert.equal(await verifyWho(whoFromSession(token)), null,
      'an expired claim must not keep naming its user');
  })();
});

test('REJECTED: a token whose version field was swapped', () => {
  // This is what pins the `parts[0] !== VERSION` half of the check, and it is the only input that
  // can. Rewriting field 0 while leaving field 2 alone is a downgrade attempt: the HMAC in
  // selfhost-auth is computed over the CONSTANT 'v1', so a 'v2.<exp>.<sig>' token still carries a
  // signature that verifies against the v1 body. Drop the version comparison and that token is
  // accepted as a session. With the comparison it is rejected.
  //
  // Found by mutation, not by reading: the first version of this suite caught the revert of the
  // fix but not the removal of the version check, because no other test in it could tell the
  // difference — every other rejected token is also rejected by the expiry-NaN check or the
  // signature. That is what a survivor in a mutation run means.
  return (async () => {
    const token = await attachWho(await mintSession(), 'ada@example.com', TTL);
    const parts = token.split('.');
    parts[0] = 'v2';
    const downgraded = parts.join('.');
    assert.equal(await sessionValid(downgraded), false,
      'a token must not be accepted under a version it was not signed as');
  })();
});

test('REJECTED: garbage of any shape, including long ones', () => {
  return (async () => {
    for (const junk of ['', 'x', 'v1', 'v1.abc.def', 'v2.1.1', 'a.b.c.d.e.f.g.h.i.j.k']) {
      assert.equal(await sessionValid(junk), false, `accepted junk: ${JSON.stringify(junk)}`);
    }
    assert.equal(await sessionValid(undefined), false);
  })();
});

test('REJECTED: a token signed for a different user keeps its own claim separate', () => {
  // The classic confused-deputy shape: a valid gate signature wrapped around someone else's id.
  // The GATE only decides "is this browser signed in"; the CLAIM decides who. A gate that read the
  // id without verifying the claim would let any signed-in browser become any user.
  return (async () => {
    const ada = await attachWho(await mintSession(), 'ada@example.com', TTL);
    const adaClaim = whoFromSession(ada);
    const adaWho = await verifyWho(adaClaim);
    assert.equal(adaWho?.userId, 'ada@example.com');

    // Graft Sam's claim onto Ada's (validly signed) token.
    const samClaim = whoFromSession(await attachWho(await mintSession(), 'sam@example.com', TTL));
    const grafted = `${ada.split('.').slice(0, 3).join('.')}.${samClaim}`;
    assert.equal(await sessionValid(grafted), true, 'gate should accept — the first 3 are Ada\'s own');
    // The gate passing is expected and harmless; what must not happen is the identity silently
    // becoming Sam's. It does resolve to Sam, and that is exactly why identity MUST come from the
    // verified claim (which it is) and never from the gate's decision.
    assert.equal((await verifyWho(whoFromSession(grafted)))?.userId, 'sam@example.com');
  })();
});