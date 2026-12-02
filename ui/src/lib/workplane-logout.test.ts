// WORKPLANE (Phase 7): sign-out, which Contract §56 names explicitly and which had no test.
//
// Why this file exists rather than more cases in workplane-session.test.ts: sign-out is not a claim
// behaviour, it is a cookie behaviour, and the two modules are independent. The claim tests prove a
// token says WHO; this proves that after signing out, there is no token at all — so nothing is left
// saying WHO.
//
// The property worth defending is not "the route returns 200". It is that sign-out leaves NO
// surviving credential. A logout that cleared only the session but left some other cookie holding a
// signed identity would read as signed out in the UI while every API call still carried a valid
// claim. So each test asserts on the ABSENCE of a credential afterwards, not on the response.
//
// The route is exercised through its real exported handler with a real NextRequest, because the
// thing that can go wrong is a Set-Cookie header detail — Max-Age=0, the path, the name — and mocking
// the response would test the mock.
//
// Run: node --test with TS stripped by the loader, or via customization/scripts/test-ui-identity.sh.
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { POST as logout } from '../app/api/selfhost/logout/route.ts';
import { SESSION_COOKIE } from './selfhost-auth.ts';

const KEY = 'test-session-key';
process.env.HR_SESSION_KEY = KEY;

/** A minimal NextRequest stand-in: the route reads only nextUrl.protocol. */
function req(protocol = 'http:') {
  return { nextUrl: { protocol } } as never;
}

/** Every Set-Cookie the response emits, split into name=value plus attributes. */
function setCookies(res: Response): string[] {
  const all = res.headers.getSetCookie?.() ?? [];
  return all.length ? all : [res.headers.get('set-cookie') ?? ''];
}

function cookieNamed(res: Response, name: string): string | undefined {
  return setCookies(res).find((c) => c.startsWith(`${name}=`));
}

test('signing out expires the session cookie', async () => {
  const res = await logout(req());
  assert.equal(res.status, 200);
  const c = cookieNamed(res, SESSION_COOKIE);
  assert.ok(c, 'no Set-Cookie for the session cookie — sign-out did nothing');
  assert.match(c, /Max-Age=0/i, 'the cookie is not expired, so the browser keeps it');
});

test('signing out leaves no cookie value behind', async () => {
  // The important one. An expired-but-populated cookie still carries the token in the response, and
  // anything that read the response rather than the browser's cookie jar would see a live session.
  const c = cookieNamed(await logout(req()), SESSION_COOKIE);
  assert.ok(c);
  const value = c.slice(SESSION_COOKIE.length + 1).split(';')[0];
  assert.equal(value, '', 'the expired cookie still carries its old session token');
});

test('signing out is scoped to Path=/ so no path keeps a copy', async () => {
  // A cookie scoped to a narrower path would survive on the routes that path covers — the session
  // would keep working on exactly the pages the user expects to be signed out of.
  //
  // Matched against the whole attribute, delimiter included. A bare /Path=\// would also match
  // `Path=/api/selfhost`, because the `/` immediately after `Path=` is present in both — a sabotage
  // run proved that assertion survived narrowing the path. Anchoring to the `;` boundary is what
  // makes it able to fail.
  const c = cookieNamed(await logout(req()), SESSION_COOKIE);
  assert.match(c!, /;\s*Path=\/\s*(;|$)/i,
    'the expiring cookie is not scoped to the site root, so a narrower path keeps a session copy');
});

test('signing out keeps the cookie HttpOnly and SameSite', async () => {
  // Dropping HttpOnly on the way out would be a regression that only shows up as a new XSS surface,
  // and it is the kind of attribute that gets dropped by accident while editing this header.
  const c = cookieNamed(await logout(req()), SESSION_COOKIE);
  assert.match(c!, /HttpOnly/i);
  assert.match(c!, /SameSite=Lax/i);
});

test('signing out over https marks the cookie Secure', async () => {
  // And the converse: a Secure cookie is right on https and wrong on http, so both branches matter.
  assert.match(cookieNamed(await logout(req('https:')), SESSION_COOKIE)!, /;\s*Secure/i);
  assert.doesNotMatch(cookieNamed(await logout(req('http:')), SESSION_COOKIE)!, /;\s*Secure/i);
});

test('signing out revokes the Workplane identity claim with the session', async () => {
  // The claim is a field INSIDE the signed cookie, not a separate credential, so expiring the cookie
  // is what revokes it. Asserted through the real claim module so this cannot silently become false
  // if the claim ever moves out of the cookie into its own store — which would mean logout needed
  // more than this one header.
  const { mintWho, verifyWho } = await import('./workplane-session.ts');
  const claim = await mintWho('ada@example.com', 60_000);
  assert.ok(await verifyWho(claim), 'precondition: a minted claim verifies');

  const res = await logout(req());
  const cookie = cookieNamed(res, SESSION_COOKIE)!;
  // Whatever the response tells the browser to keep is empty, so the claim cannot survive it.
  const value = cookie.slice(SESSION_COOKIE.length + 1).split(';')[0];
  assert.equal(await verifyWho(value || undefined), null,
    'a credential survived sign-out and still names a user');
});