// WORKPLANE: the role vocabulary must agree ACROSS the UI/gateway boundary.
//
// Two real defects lived here, and neither was caught by any existing test:
//
//   1. ui/src/app/api/selfhost/users/route.ts validated a role against its own hardcoded
//      set(['user','manager','admin']) while the store and gateway use 'administrator'.
//      The mismatch was silent in the worst direction: a real administrator was rewritten to
//      'user', so the admin UI answered "Only an administrator may manage users" to the only
//      person who was one — on a page that returned 200. lib/workplane-users.ts had already
//      fixed this same mistake client-side; the fix never covered this server route.
//
//   2. The same route called resolveWorkplaneUserId() with no argument, so it fell through to
//      the box-credential fallback, matched no user, and answered {"user": null} for every
//      signed-in person — hiding every adminOnly nav entry, permanently and silently.
//
// Why no suite caught either: the gateway tests are Python and assert the gateway's own
// vocabulary; the UI tests never ran the route. The bug lived exactly in the seam. This file
// pins both sides together by reading BOTH sources and comparing them, which is the only place
// the mismatch is observable.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import test from 'node:test';

const here = dirname(fileURLToPath(import.meta.url));
const uiSrc = join(here, '..');
const gatewayDir = join(uiSrc, '..', '..', 'gateway');

const routeSrc = readFileSync(join(uiSrc, 'app', 'api', 'selfhost', 'users', 'route.ts'), 'utf8');
const usersPy = readFileSync(join(gatewayDir, 'workplane_users.py'), 'utf8');

/**
 * The route's comments quote the exact buggy code being guarded against, so a naive regex
 * matches the prose instead of the executable line. Strip comments before asserting on code —
 * otherwise the test fails on the fix that documents the bug, which is worse than no test.
 */
function code(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, ' ')   // block comments
    .replace(/(^|[^:])\/\/.*$/gm, '$1 ');   // line comments (naive: keeps `://` intact)
}

test('gateway role constants are readable from source', () => {
  assert.match(usersPy, /ROLE_USER\s*=\s*"user"/);
  assert.match(usersPy, /ROLE_MANAGER\s*=\s*"manager"/);
  assert.match(usersPy, /ROLE_ADMIN\s*=\s*"administrator"/);
});

test("the console route's ROLES set matches the gateway's ROLE_RANK keys exactly", () => {
  const gatewayRoles = [...usersPy.matchAll(/ROLE_\w+\s*=\s*"([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(gatewayRoles, ['user', 'manager', 'administrator']);

  const m = code(routeSrc).match(/const ROLES = new Set\(\[([^\]]*)\]\)/);
  assert.ok(m, 'the route must declare a ROLES set');
  const consoleRoles = [...m[1].matchAll(/'([^']+)'/g)].map((x) => x[1]);
  assert.deepEqual(
    consoleRoles.sort(),
    gatewayRoles.sort(),
    'the console must not restate the role vocabulary; it must match the gateway',
  );
});

test("the console route never uses the alias 'admin' for a role", () => {
  // 'admin' is the exact typo that shipped. It must not reappear in any form.
  assert.doesNotMatch(code(routeSrc), /'user',\s*'manager',\s*'admin'/);
  assert.doesNotMatch(code(routeSrc), /Set\(\[[^\]]*'admin'/);
});

test('the route passes the session token to the resolver', () => {
  // Regression for the no-argument call that made every signed-in browser resolve to nobody.
  assert.doesNotMatch(
    code(routeSrc),
    /resolveWorkplaneUserId\(\s*\)/,
    'resolveWorkplaneUserId() with no argument silently falls back to the box credential',
  );
  assert.match(code(routeSrc), /resolveWorkplaneUserId\(\s*req\.cookies\.get\(SESSION_COOKIE\)\?\.value\s*\)/);
});

test('the client module and the server route agree on the vocabulary', () => {
  const clientSrc = readFileSync(join(uiSrc, 'lib', 'workplane-users.ts'), 'utf8');
  const m = clientSrc.match(/export type Role = ([^;]+);/);
  assert.ok(m, 'the client must declare a Role union');
  const clientRoles = [...m[1].matchAll(/'([^']+)'/g)].map((x) => x[1]);
  const gatewayRoles = [...usersPy.matchAll(/ROLE_\w+\s*=\s*"([^"]+)"/g)].map((x) => x[1]);
  assert.deepEqual([...clientRoles].sort(), [...gatewayRoles].sort());
});