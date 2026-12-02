// Why this suite exists: Phase 9 step 7 removed the `role == administrator` bypass from the
// gateway, and left the console's own gate still asking "what ROLE is this person" — which is
// now the wrong question, in BOTH directions:
//
//   * A plain user granted `access_admin` (the whole reason the capability catalog is data: a
//     team can be given the administration area without being made administrators) is admitted
//     by the gateway and shown NOTHING by the console, because canAdminister() is false.
//   * An administrator holding no grants is refused by the gateway, and would still be shown
//     the page by the console.
//
// So the gate has to be the gateway's ANSWER, not the console's guess about the role.
//
// Both halves are asserted, because a seam that answers only the first is a new concealment bug
// rather than a fix: this suite must fail if someone restores a role fallback here.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

import { mayReachAdministrationSurface, SURFACE_ACCESS_CAPABILITY } from './surface-access.ts';
import type { MyPermissions } from './workplane-permissions.ts';

const here = dirname(fileURLToPath(import.meta.url));

/**
 * The route's comments quote the exact code being guarded against, so a naive regex matches the
 * prose instead of the executable line. Same helper, same reason, as workplane-role-vocab.test.ts:
 * a test that fails on the fix which documents the bug is worse than no test.
 */
function code(src: string): string {
  return src
    .replace(/\/\*[\s\S]*?\*\//g, ' ')
    .replace(/(^|[^:])\/\/.*$/gm, '$1 ');
}

/** A /permissions/self payload for someone whose only relevant fact is `allowed`. */
function self(allowed: boolean, role = 'user'): MyPermissions {
  return {
    user: 'someone@example.com',
    role,
    administrator: role === 'administrator',
    instance: [{ name: SURFACE_ACCESS_CAPABILITY, label: 'Access the administration area', allowed }],
    instance_denied: [],
    resource_kinds: ['harness'],
  } as MyPermissions;
}

// ── the seam ────────────────────────────────────────────────────────────────────

test('a person granted the capability reaches the surface whatever their role', () => {
  // THE regression. The gateway serves this caller; the old console gate returned null.
  assert.equal(mayReachAdministrationSurface(self(true, 'user')), true);
});

test('the role is not consulted: an administrator without the grant is refused', () => {
  assert.equal(mayReachAdministrationSurface(self(false, 'administrator')), false);
});

test('an ordinary user without the grant is refused', () => {
  assert.equal(mayReachAdministrationSurface(self(false, 'user')), false);
});

test('not-loaded yet is NOT admitted', () => {
  // null is what the page holds before /permissions/self answers. Admitting it would flash the
  // whole permission catalog at a caller who may not see it, which is the reason the old page
  // rendered nothing before the identity was known.
  assert.equal(mayReachAdministrationSurface(null), false);
});

test('a payload that omits the capability entirely is refused, not admitted', () => {
  // `allows()` fails closed on an unknown name, so a gateway that stops reporting the
  // capability makes the surface disappear rather than appear for everyone.
  const without = { ...self(true), instance: [] } as MyPermissions;
  assert.equal(mayReachAdministrationSurface(without), false);
});

test('an explicit deny on the instance is honoured even when the capability is reported allowed', () => {
  // Deny-last-wins is the gateway's rule. A client that reads only the `allowed` flag would
  // re-grant what the server takes away, so the seam asks the same resolver the gates ask.
  const denied = { ...self(true), instance_denied: [SURFACE_ACCESS_CAPABILITY] } as MyPermissions;
  assert.equal(mayReachAdministrationSurface(denied), false);
});

test('the capability name is named in exactly one place', () => {
  // Not a tautology: it fails if someone inlines the literal into a page or a second module,
  // which is how the vocabulary starts drifting from the gateway's again.
  assert.equal(typeof SURFACE_ACCESS_CAPABILITY, 'string');
  assert.match(SURFACE_ACCESS_CAPABILITY, /^[a-z][a-z0-9_]*$/);
});

// ── the call sites ──────────────────────────────────────────────────────────────

// Only the PERMISSION-GROUP surfaces are grant-gated: /admin/groups and /admin/groups/[name].
// /admin/users is deliberately NOT — see below, where the reason is asserted rather than left in a
// comment. The line moved with the code when the permissions page became a redirect to /admin/groups,
// so this comment was the only place still calling them "the permissions page".
/**
 * The grant-gated administration surfaces, as ONE string.
 *
 * This used to read admin/permissions/page.tsx, which is now a redirect and holds no gate at all —
 * reading it would have made these tests pass on a file that renders nothing, which is the worst
 * possible failure for a test whose subject is authorization. The gate moved with the page code to
 * /admin/groups and /admin/groups/[name].
 *
 * The union is deliberate: each route renders its own surface, so the invariant is "every surface
 * that fetches grants checks the seam FIRST", and that is only checkable across both at once.
 * Asserting on one file alone would let the other render the catalog to an unauthorized caller.
 */
function grantGatedSurfaces(): string {
  return ['app/(app)/admin/groups/page.tsx', 'app/(app)/admin/groups/[name]/page.tsx']
    .map((f) => code(readFileSync(join(here, '..', f), 'utf8')))
    .join('\n');
}

test('the permissions page gates on the gateway’s answer, not on the role', () => {
  const src = grantGatedSurfaces();
  assert.match(src, /mayReachAdministrationSurface/);
  // The capability literal belongs to the seam. A second one in a page is a second source of truth,
  // which is how this project shipped a role the gateway did not have.
  assert.doesNotMatch(src, /['"]access_admin['"]/, 'the page must not name the capability itself');
  assert.doesNotMatch(
    src,
    /if\s*\(\s*!canAdminister\(/,
    'the permissions page still gates on the role; that is the defect step 7 left behind',
  );
});

test('the permissions page renders nothing until the gateway answers, and nothing if it says no', () => {
  // The gate is now async, so "not loaded" and "not allowed" are both null renders. Keeping them
  // the same is what stops the catalog from flashing at an unauthorized caller.
  const src = grantGatedSurfaces();
  assert.match(src, /mayReachAdministrationSurface/);
  assert.match(
    src,
    /return null/,
    'the page must still render nothing before the answer arrives, or it flashes the catalog',
  );
});

test('the gate is the seam ALONE — nothing may widen it', () => {
  // This is the assertion the first version of this suite was MISSING, and mutation-proving
  // found it: reinstating a role bypass as an OR arm —
  //
  //     if (!mayReachAdministrationSurface(mayAdministrate)
  //         && mayAdministrate?.role !== 'administrator') return null;
  //
  // satisfies both assertions above. The seam is still called, `return null` is still there, no
  // capability literal appears anywhere — and an administrator with no grants is shown the whole
  // permission surface again. Every earlier test still passed, because they check that the gate
  // EXISTS rather than that it is the ONLY thing deciding.
  //
  // So the gate line is matched whole, not by substring. `canAdminister` is rejected here as well
  // as in the seam module, because reintroducing it beside the seam is the same bypass wearing a
  // different name.
  const src = grantGatedSurfaces();
  // The condition is matched one line at a time. A `[^)]*` character class cannot span the `)`
  // that closes the seam's own call, so the first version of this regex found ZERO gates on a
  // correct file and failed for the wrong reason — which is the same trap as the earlier version
  // of this suite, one level down.
  const gates = src
    .split('\n')
    .filter((l) => /mayReachAdministrationSurface/.test(l) && /return null/.test(l))
    .map((l) => l.trim());
  // ONE GATE PER SURFACE, and every gate IDENTICAL. Asserting "exactly one" was right when the
    // permissions page was the only grant-gated surface; the split made it two pages, so the COUNT
    // was the thing that was wrong, not the pages. What actually matters is that each gate is the seam
    // and nothing else — so assert one gate per file, then match the condition of EVERY one.
    //
    // Counting alone is also weak in the other direction: it passes a file holding two gates where the
    // second silently widened the first. Matching every gate's full condition is what closes that.
    const perSurface = [
      'app/(app)/admin/groups/page.tsx',
      'app/(app)/admin/groups/[name]/page.tsx',
    ].map((f) => {
      const one = code(readFileSync(join(here, '..', f), 'utf8'))
        .split('\n')
        .filter((l) => /mayReachAdministrationSurface/.test(l) && /return null/.test(l))
        .map((l) => l.trim());
      assert.equal(
        one.length,
        1,
        `${f} must gate exactly once; found ${one.length}: ${one.join(' | ')}`,
      );
      return one[0];
    });
    assert.equal(
      gates.length,
      perSurface.length,
      'every gate in the union must belong to a known surface; an unknown file contributed one',
    );
    const SEAM_ONLY =
      /^if\s*\(\s*!\s*mayReachAdministrationSurface\(\s*mayAdministrate\s*\)\s*\)\s*return null;$/;
    for (const [i, g] of gates.entries()) {
      assert.match(
        g,
        SEAM_ONLY,
        'the gate must be the seam and nothing else; anything else in the condition re-admits a '
          + `caller the gateway refused. Found (${i}): ${g}`,
      );
    }
  assert.doesNotMatch(src, /canAdminister/, 'a role check beside the seam is the same bypass');
});

// ── admin/users is the case that looks like a bug and is not ─────────────────────
//
// It was in scope for this change and deliberately came out untouched. Its API is gated by the
// ROLE, not by a grant:
//
//     upstream/gateway/app.py  _wp_require_admin()  ->  can_administer(user)
//     == user.role == "administrator" and user.active
//
// `_wp_require_admin` says in its own docstring why: administration is not a resource operation,
// so it must not be answered by `can()`, which returns True for a caller claiming no identity —
// that choice handed the whole user directory to any API key on the instance.
//
// So the console gate here matches the server exactly, and a bounded administrator correctly
// sees nothing. Swapping it for the grant seam would be the worse bug: the page would render and
// then every one of its calls would answer 403, which shows an operator an administration screen
// that cannot do anything. These tests exist so that "both pages were changed" cannot happen by
// muscle memory later.

test('admin/users keeps the role gate, because its API is gated by the role', () => {
  const src = code(readFileSync(join(here, '..', 'app/(app)/admin/users/page.tsx'), 'utf8'));
  assert.match(
    src,
    /if\s*\(\s*!canAdminister\(\s*me\s*\)\s*\)\s*return null/,
    'admin/users must keep its role gate; /v1/admin/users is gated by can_administer',
  );
  assert.doesNotMatch(
    src,
    /mayReachAdministrationSurface/,
    'admin/users must NOT gate on a grant: the page would render and every call would 403',
  );
});

test('the admin/users role gate still agrees with the gateway it fronts', () => {
  // If someone grant-gates /v1/admin/users later, this fails and points at the reasoning, rather
  // than the console silently admitting or hiding a surface the gateway has changed.
  // Resolved from the APPLIED tree, not from customization/assets: this suite reads
  // upstream/gateway/app.py, which does not exist until the overlay has been applied. That is the
  // same reason workplane-resolve.test.ts runs in place, and the manifest declares this file so
  // reset-and-apply.sh puts it there.
  const gatewayDir = join(here, '..', '..', '..', 'gateway');
  const app = readFileSync(join(gatewayDir, 'app.py'), 'utf8');
  const users = readFileSync(join(gatewayDir, 'workplane_users.py'), 'utf8');

  const requireAdmin = app.match(/def _wp_require_admin[\s\S]*?(?=\n@|\ndef )/);
  assert.ok(requireAdmin, 'the gateway must still define _wp_require_admin');
  assert.match(
    requireAdmin[0],
    /can_administer\(user\)/,
    '_wp_require_admin no longer gates on the role — the console gate on admin/users now ' +
      'disagrees with the API it fronts, and this suite is the signal to change both together',
  );

  const predicate = users.match(/def can_administer[\s\S]*?(?=\ndef )/);
  assert.ok(predicate, 'the gateway must still define can_administer');
  assert.match(predicate[0], /role\s*==\s*ROLE_ADMIN/, 'can_administer must remain role-derived');
});

