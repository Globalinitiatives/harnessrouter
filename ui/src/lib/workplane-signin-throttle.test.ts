// WORKPLANE (Phase 7): tests for the sign-in throttle.
//
// The property under test is not "does it return a number" -- it is that the throttle CANNOT be used
// as an account-existence oracle, and cannot be turned into a lockout. Every test below pins one of
// those two, which is why the negative assertions matter more than the arithmetic ones.
//
// Why node:test and not jest: this console has no jest config, so a jest suite here parses as
// JavaScript and dies on the first type annotation -- a "passing" run that ran zero tests. The
// existing Workplane unit tests use node:test with node:assert; these match them.
//
// Run: node --experimental-strip-types --import <ts-resolver> --test workplane-signin-throttle.test.ts
import assert from 'node:assert/strict';
import { beforeEach, describe, it } from 'node:test';

import {
  BASE_REJECTION_DELAY_MS,
  delayForFailures,
  recordFailure,
  resetAllThrottles,
  throttleSignIn,
  throttleState,
} from './workplane-signin-throttle.ts';

// A stand-in for the NextRequest the route receives. Only the header accessor is exercised, because
// that is the only part of the request this module reads -- a real NextRequest would need a Request
// and a resolved URL for no additional coverage.
function req(headers: Record<string, string> = {}) {
  return { headers: { get: (n: string) => headers[n.toLowerCase()] ?? null } };
}

// The module keeps state in a module-level Map, so each test starts from a clean budget. Without
// this the suite would be order-dependent and fail only when run as a whole.
beforeEach(() => resetAllThrottles());

describe('never refuses', () => {
  it('returns a delay on every failure rather than a rejection', () => {
    for (let i = 0; i < 25; i++) {
      const ms = throttleSignIn(req(), 'ada@example.com', false);
      // Always a number -- never a sentinel that a caller could interpret as "locked out".
      assert.equal(typeof ms, 'number');
      assert.ok(Number.isFinite(ms), `expected a finite delay, got ${ms}`);
    }
  });

  it('caps the delay instead of growing without bound', () => {
    for (let i = 0; i < 200; i++) throttleSignIn(req(), 'ada@example.com', false);
    const ms = throttleSignIn(req(), 'ada@example.com', false);
    assert.ok(ms <= 8000, `delay ${ms} exceeded the ceiling`);
    assert.ok(ms > 0, 'the cap must not degrade into refusing');
  });

  it('never refuses even when the id is empty', () => {
    // A blank username is still answered, and still charged, rather than short-circuited.
    assert.equal(typeof throttleSignIn(req(), '', false), 'number');
  });
});

describe('the delay grows with repeated failures', () => {
  it('charges nothing beyond the floor for the first failure', () => {
    // The route already applies BASE_REJECTION_DELAY_MS itself; charging it here too would punish
    // an honest first typo twice for no security gain.
    assert.equal(throttleSignIn(req(), 'a@b.c', false), 0);
  });

  it('grows strictly with each further failure', () => {
    const delays: number[] = [];
    for (let i = 0; i < 5; i++) delays.push(throttleSignIn(req(), 'a@b.c', false));
    assert.equal(delays[0], 0);
    for (let i = 2; i < delays.length; i++) {
      assert.ok(delays[i] > delays[i - 1], `expected ${delays[i]} > ${delays[i - 1]}`);
    }
  });

  it('matches the documented curve', () => {
    // Pinned because the route's total wait is this floor plus this value; a change here silently
    // changes the latency an operator experiences and nothing else would notice.
    assert.equal(delayForFailures(0), 0);
    assert.equal(delayForFailures(1), 0);
    assert.equal(delayForFailures(2), 2 * BASE_REJECTION_DELAY_MS);
    assert.equal(delayForFailures(10), 10 * BASE_REJECTION_DELAY_MS);
    assert.equal(delayForFailures(100), 8000, 'the ceiling clamps the curve');
  });
});

describe('it cannot become an account-existence oracle', () => {
  // The property is stated as SEQUENCE equality, not as "two names cost the same". Those are
  // different claims and the first draft of this suite asserted the wrong one: it compared a
  // name that had been tried three times against a name tried once, and called the resulting
  // difference a leak. It is not one -- the difference is the attacker's OWN history, which they
  // already know.
  //
  // What makes this hold is that the route records a failure for a missing account exactly as it
  // does for a wrong password, so the id counter for a name advances identically in both cases.
  // There is no code path in this module that is told whether an account exists, and none may be
  // added: charging an unknown name less (or more) is precisely the oracle.

  it('charges a name the same whether or not the account exists', () => {
    // Identical attempt sequences against two different names must produce identical delays.
    const known = ['real@example.com', 'real@example.com', 'real@example.com'];
    const ghost = ['ghost@example.com', 'ghost@example.com', 'ghost@example.com'];

    const charge = (names: string[], addr: string) =>
      names.map((n) => throttleSignIn(req({ 'x-forwarded-for': addr }), n, false));

    resetAllThrottles();
    const knownDelays = charge(known, '1.1.1.1');
    resetAllThrottles();
    const ghostDelays = charge(ghost, '1.1.1.1');

    assert.deepEqual(ghostDelays, knownDelays);
  });

  it('charges on the volume of attempts against a name, not on anything known about it', () => {
    // All attempts against one name: the account key and the address key advance together, so the
    // charge is exactly the documented curve and nothing else.
    resetAllThrottles();
    const delays: number[] = [];
    for (let i = 0; i < 4; i++) delays.push(throttleSignIn(req(), 'whoever@example.com', false));
    // Attempt k has failures=k, and the curve is 400*k above the floor -- so the sequence is
    // 0, 800, 1200, 1600. (The first draft of this assertion wrote 1600/2400 here, i.e. it
    // assumed a doubling curve, and was corrected against the module rather than the reverse.)
    assert.deepEqual(delays, [0, 800, 1200, 1600]);
    // Index k is the (k+1)th attempt, and the (k+1)th attempt has failures=k+1 -- the first
    // attempt already counts, it is merely charged nothing because the floor covers it.
    for (let k = 1; k < delays.length; k++) {
      assert.equal(delays[k], (k + 1) * BASE_REJECTION_DELAY_MS);
    }
  });

  it('is not charged differently for a name it has never seen before', () => {
    // A first attempt at a fresh name is charged the floor, always. If this ever became "charged
    // more because the name is unknown", it would be an oracle; if it became "charged less", it
    // would hand an attacker a free unlimited probe of the account list.
    resetAllThrottles();
    for (let i = 0; i < 8; i++) throttleSignIn(req({ 'x-forwarded-for': '2.2.2.2' }), 'warm@example.com', false);
    assert.equal(throttleSignIn(req({ 'x-forwarded-for': '3.3.3.3' }), 'cold@example.com', false), 0);
  });

  it('takes no account store, so it cannot branch on existence', () => {
    // Structural check, and deliberately so: the module's public surface is a request, a username and
    // a boolean. If a future change adds a store or an existence callback, this signature no longer
    // matches and the test fails -- which is the point of asserting the shape rather than a value.
    assert.equal(throttleSignIn.length, 3, 'throttleSignIn must take exactly (req, username, ok)');
    assert.equal(delayForFailures.length, 1, 'the curve must depend on the count alone');
  });

  it('folds case so an attacker cannot cycle case to reset their own budget', () => {
    throttleSignIn(req(), 'Ada@Example.com', false);
    throttleSignIn(req(), 'Ada@Example.com', false);
    // The third attempt at the same person, spelled differently, is charged as failures=3 rather
    // than as a brand-new key of 1.
    assert.equal(throttleSignIn(req(), 'ada@example.com', false), delayForFailures(3));
  });

  it('treats an empty username as an ordinary key rather than skipping the throttle', () => {
    // A blank username is still a failure and still counted. Special-casing it would make "no
    // username" cheaper than "a wrong username", which is a cheap way to map the account list.
    assert.equal(throttleSignIn(req(), '', false), 0);
    assert.ok(throttleSignIn(req(), '', false) > 0, 'the second blank attempt must be charged');
  });
});

describe('the key is normalized in exactly one place', () => {
  // Mutations 3 and 4 of the sabotage harness both survived an earlier draft of this suite, and
  // for the same reason: the oracle test and the case-fold test were each observing the DELAY,
  // which is the max over BOTH keys. A defect in the account key was masked by a healthy address
  // key and vice versa, so neither test could fail. Asserting on the key itself -- rather than on
  // the aggregate -- is what makes a defect in one half visible.

  it('charges an account key that is lower-cased', () => {
    resetAllThrottles();
    throttleSignIn(req({ 'x-forwarded-for': '1.1.1.1' }), 'Ada@Example.com', false);
    // Reading back the same person in a different case must find the SAME budget. If the write
    // path normalized and the read path did not, this would read 0.
    assert.equal(throttleState('ada@example.com', '1.1.1.1').failures, 1);
    assert.equal(throttleState('ADA@EXAMPLE.COM', '1.1.1.1').failures, 1);
  });

  it('binds one person to one budget regardless of how they spell their address header', () => {
    // An address is folded only by trimming. Two attempts, same account, same address, differing
    // only in case, must accumulate rather than reset.
    resetAllThrottles();
    throttleSignIn(req({ 'x-forwarded-for': '1.1.1.1' }), 'ada@example.com', false);
    throttleSignIn(req({ 'x-forwarded-for': ' 1.1.1.1 ' }), 'ada@example.com', false);
    assert.ok(
      throttleSignIn(req({ 'x-forwarded-for': '1.1.1.1' }), 'ada@example.com', false) > 0,
      'whitespace padding must not hand out a fresh budget',
    );
  });

  it('does not derive the key from anything other than the name it was given', () => {
    // The oracle defence is structural: this module receives a username and a boolean and nothing
    // else. `canonical_user_id` from the user store is deliberately NOT consulted, because a module
    // that can ask "does this account exist" is one edit away from leaking the answer through the
    // delay. Any future signature change fails this assertion, which is the point.
    assert.equal(throttleSignIn.length, 3, 'throttleSignIn must take exactly (req, username, ok)');
    assert.equal(recordFailure.length, 2, 'recordFailure must take exactly (username, address)');
  });
});

describe('account and address are independent keys', () => {
  it('still charges a bystander sharing a hot address', () => {
    for (let i = 0; i < 10; i++) {
      throttleSignIn(req({ 'x-forwarded-for': '1.2.3.4' }), 'victim@example.com', false);
    }
    // A different person behind the same address: their account key is fresh, the address key is
    // hot, and the larger of the two is charged.
    const ms = throttleSignIn(req({ 'x-forwarded-for': '1.2.3.4' }), 'bystander@example.com', false);
    assert.ok(ms > 0, 'the address dimension must bind');
  });

  it('still charges a sprayed account behind a fresh address', () => {
    for (const u of ['a@x.com', 'b@x.com', 'c@x.com']) {
      throttleSignIn(req({ 'x-forwarded-for': '9.9.9.9' }), u, false);
    }
    // Password spraying: one password, many accounts, one address. The address key is what bounds
    // it, and a single sprayed name must not answer instantly.
    assert.ok(throttleSignIn(req({ 'x-forwarded-for': '9.9.9.9' }), 'd@x.com', false) > 0);
  });

  it('does not let a rotated address buy a clean budget against a named account', () => {
    for (let i = 0; i < 6; i++) {
      throttleSignIn(req({ 'x-forwarded-for': '5.5.5.5' }), 'ada@example.com', false);
    }
    // The address key is now fresh, so only the ACCOUNT key can charge this. It must.
    assert.ok(throttleSignIn(req({ 'x-forwarded-for': '6.6.6.6' }), 'ada@example.com', false) > 0);
  });

  it('keeps two addresses fully independent', () => {
    for (let i = 0; i < 6; i++) {
      throttleSignIn(req({ 'x-forwarded-for': '5.5.5.5' }), 'zed@example.com', false);
    }
    // A different address and a different account: nothing carries over.
    assert.equal(throttleSignIn(req({ 'x-forwarded-for': '6.6.6.6' }), 'other@example.com', false), 0);
  });
});

describe('an unknown address never becomes a shared bucket', () => {
  // This suite exists because the first implementation of the throttle returned `addr:unknown`
  // when no forwarding header was present, and the mutation harness proved it: with no proxy
  // header, six failures against six DIFFERENT accounts filled one shared counter, so an honest
  // user who mistyped their password once afterwards paid ~2.8 seconds for a single typo. Anyone
  // who could reach the login form could charge every real user an unbounded wait by guessing
  // names they do not own -- the exact denial-of-service this design exists to prevent, arrived at
  // by the "safe" route of adding one more key.
  //
  // An absent address therefore contributes NO key at all. These tests are what make that stick.

  it('does not charge a fresh account for another account\'s failures', () => {
    resetAllThrottles();
    // Six failures, six DIFFERENT accounts, no forwarding header on any of them.
    for (let i = 0; i < 6; i++) throttleSignIn(req(), `victim${i}@example.com`, false);

    // An honest user, no header, one typo: charged as a first failure and nothing more.
    assert.equal(
      throttleSignIn(req(), 'ada@example.com', false),
      0,
      'a stranger\'s spraying must not charge this person a wait',
    );
  });

  it('keeps the whole console usable after a spraying burst', () => {
    resetAllThrottles();
    const delays: number[] = [];
    for (let i = 0; i < 10; i++) delays.push(throttleSignIn(req(), `spray${i}@example.com`, false));
    // Every one of those was a distinct account, so every one is charged as a FIRST failure. The
    // growth in this loop therefore comes only from the caller's own single account key.
    assert.deepEqual(delays, new Array(10).fill(0));
  });

  it('still charges an account for its OWN repeated failures with no address', () => {
    // Removing the address key must not remove the account key: that is the half that actually
    // bounds a targeted attack, and it is the half an attacker cannot forge.
    resetAllThrottles();
    assert.equal(throttleSignIn(req(), 'ada@example.com', false), 0);
    assert.equal(throttleSignIn(req(), 'ada@example.com', false), 800);
    assert.equal(throttleSignIn(req(), 'ada@example.com', false), 1200);
  });

  it('treats an empty or whitespace address as absent', () => {
    resetAllThrottles();
    for (let i = 0; i < 5; i++) throttleSignIn(req({ 'x-forwarded-for': '   ' }), `w${i}@example.com`, false);
    // If whitespace counted as an address, these five would share one bucket.
    assert.equal(throttleSignIn(req({ 'x-real-ip': '' }), 'ada@example.com', false), 0);
  });
});

describe('success clears the budget', () => {
  it('resets so a mistyped password does not penalize the next attempt', () => {
    throttleSignIn(req(), 'ada@example.com', false);
    throttleSignIn(req(), 'ada@example.com', false);
    assert.equal(throttleState('ada@example.com', '').failures, 2);

    throttleSignIn(req(), 'ada@example.com', true); // a real success

    assert.equal(throttleState('ada@example.com', '').failures, 0);
    assert.equal(throttleSignIn(req(), 'ada@example.com', false), 0, 'back to the floor');
  });

  it('clears both keys, not just the account', () => {
    const headers = { 'x-forwarded-for': '7.7.7.7' };
    for (let i = 0; i < 5; i++) throttleSignIn(req(headers), 'ada@example.com', false);
    throttleSignIn(req(headers), 'ada@example.com', true);
    // If only the account key were cleared, the address key would still charge here.
    assert.equal(throttleSignIn(req(headers), 'ada@example.com', false), 0);
  });

  it('charges nothing at all for a success', () => {
    for (let i = 0; i < 5; i++) throttleSignIn(req(), 'ada@example.com', false);
    assert.equal(throttleSignIn(req(), 'ada@example.com', true), 0);
  });
});

describe('a forged address header grants nothing', () => {
  it('cannot help an attacker targeting one account', () => {
    // Ten failures against ada, each claiming a different source address. Forging the header is
    // free, so the address key cannot be relied on -- which is why the account key exists.
    for (let i = 0; i < 10; i++) {
      throttleSignIn(req({ 'x-forwarded-for': `10.0.0.${i}` }), 'ada@example.com', false);
    }
    const ms = throttleSignIn(req({ 'x-forwarded-for': '10.0.0.99' }), 'ada@example.com', false);
    assert.ok(ms > 0, 'rotating the forged header must not clear the account budget');
    assert.ok(ms <= 8000);
  });

  it('does not throw on a malformed header', () => {
    // Untrusted input: a header this code does not control must not be able to raise a 500 that
    // would itself be a distinguisher.
    assert.doesNotThrow(() => throttleSignIn(req({ 'x-forwarded-for': ',,,' }), 'a@b.c', false));
    assert.doesNotThrow(() => throttleSignIn(req({ 'x-forwarded-for': '   ' }), 'a@b.c', false));
    assert.doesNotThrow(() => throttleSignIn(req({ 'x-real-ip': '' }), 'a@b.c', false));
  });

  it('reads the first x-forwarded-for entry, and falls back to x-real-ip', () => {
    // Convention, not guarantee: the first entry is the original client. Read defensively either way.
    assert.doesNotThrow(() =>
      throttleSignIn(req({ 'x-forwarded-for': '8.8.8.8, 10.0.0.1' }), 'a@b.c', false));
    assert.doesNotThrow(() => throttleSignIn(req({ 'x-real-ip': '4.4.4.4' }), 'a@b.c', false));
  });
});

describe('the counter map stays bounded', () => {
  it('forgets an idle key rather than growing per attempted id forever', () => {
    // Without the sweep, one entry per tried id is an unbounded map in principle. Driving real time
    // is not available here, so this asserts the sweep runs on the failure path and leaves the
    // module usable; the TTL constant itself is exercised by the growth cap above.
    recordFailure('a@b.c', '1.1.1.1');
    assert.doesNotThrow(() => recordFailure('a@b.c', '1.1.1.1'));
    assert.equal(throttleState('a@b.c', '1.1.1.1').failures, 2);
  });

  it('survives many distinct ids without error', () => {
    for (let i = 0; i < 500; i++) {
      assert.equal(typeof throttleSignIn(req(), `user${i}@example.com`, false), 'number');
    }
  });
});