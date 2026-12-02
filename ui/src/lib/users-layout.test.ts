// Step 8-style: the layout contract for /admin/users, asserted against the page's SOURCE.
//
// WHY SOURCE ASSERTIONS AND NOT A RENDERED SCREENSHOT. A screenshot cannot tell you
// that a role change still posts the same field name, that the role picker still sends
// gateway-validated values, or that the create form and the directory still talk to the
// same route. Those are the operations that survive (or don't) a redesign. So the
// invariants are asserted on markup, and the browser audit stays the check for how it
// LOOKS.
//
// The stylesheet is a customization asset like any other, so it is asserted here too: a
// layout that depends on a class no stylesheet defines renders unstyled and reports no
// error — the exact trap /admin/users documents in its header, where the previous
// version used generic console classes that worked but read as an afterthought. This
// test fails if the page uses a users-* class that users.css does not define.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const here = dirname(fileURLToPath(import.meta.url));
const pagePath = join(here, '..', 'app', '(app)', 'admin', 'users', 'page.tsx');
const cssPath = join(here, '..', 'app', 'users.css');

const src = readFileSync(pagePath, 'utf8');
const css = readFileSync(cssPath, 'utf8');

// The route split moved create onto /admin/users/new and role/disable onto /admin/users/[id], so
// assertions about those operations cannot read the list page any more. These are the two new
// sources. Read with a helper that returns '' for a missing file rather than throwing, so a suite
// written before a route exists fails with a message naming the route.
const pageDir = join(here, '..', 'app', '(app)', 'admin', 'users');
function read(parts: string[]): string {
  const p = join(pageDir, ...parts);
  try { return readFileSync(p, 'utf8'); } catch { return ''; }
}

// Comments quote the code they guard against, so strip them before asserting on markup.
function code(s: string): string {
  return s.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(^|[^:])\/\/.*$/gm, '$1 ');
}

const body = code(src);
const bodyNew = code(read(['new', 'page.tsx']));
const bodyId = code(read(['[id]', 'page.tsx']));

// ── §31 / §39 every existing operation must survive ─────────────────────────────────
test('§31 every existing operation is still wired, on the route that owns it now', () => {
  // The operations MOVED in the route split: create to /admin/users/new, role and disable to
  // /admin/users/[id]. §31 requires them to survive, which after a split means surviving SOMEWHERE
  // -- so this asserts against the union of the three routes, and the per-route ownership is
  // pinned separately in routes-split.test.ts.
  //
  // Asserting the wire format, not a local helper name: a `patch(id, { role })` helper is the
  // better shape, and pinning the call site would test a variable name rather than the request the
  // gateway validates.
  const all = [body, bodyNew, bodyId].join('\n');

  // Create: POST to the directory route, not a new endpoint. §39 rule 1 forbids inventing routes.
  assert.match(all, /POST/, 'POST create is gone entirely');
  assert.match(all, /id: email\.trim\(\)/, 'the create body must send the gateway id field');
  assert.match(all, /display_name: name\.trim\(\)/, 'the create body must use the gateway display_name');
  assert.match(all, /JSON\.stringify/, 'create must post the canonical shape, not a renamed field');

  // Role: PATCH /v1/admin/users/{id} with { role }. Disabled: the same verb with { disabled }.
  assert.match(all, /PATCH/, 'PATCH is gone entirely');
  assert.match(all, /\{\s*role\s*:|role:\s*next|\{\s*role\b/,
    'the role change must send the gateway\'s `role` field');
  assert.match(all, /disabled:/,
    'the disable/enable toggle must flip the gateway disabled field');
});

test('§31 no invented roles, routes or scopes', () => {
  // §2 and §39 rule 1-3. The vocabulary must still come from the gateway.
  assert.doesNotMatch(body, /['"](?:admin|superadmin|owner)['"]/i, 'a role name was hardcoded');
  assert.match(body, /const FALLBACK.*readonly Role/, 'roles must come from the gateway, not a literal');
  assert.match(body, /body\.roles/, 'the role list must come from the gateway response');
  // §39: no invented search route.
  assert.doesNotMatch(body, /users\?q=/, 'a new user search query system was invented');
});

// ── the workspace two-column grid ─────────────────────────────────────────────────
test('§19/§20 the workspace is a two-column grid', () => {
  assert.match(body, /className="users-workspace"/, 'the workspace container is missing');
  assert.match(body, /className="users-context"/, 'the context column is missing');
  assert.match(
    css,
    /\.users-workspace\s*\{[^}]*display:\s*grid/,
    'the workspace must be a grid',
  );
  assert.match(
    css,
    /grid-template-columns:[^;]*minmax/,
    'the columns must be fluid, not fixed pixels',
  );
});

test('§19 the context column is actually sticky', () => {
  // §19: the create form must stay visible while the directory scrolls.
  assert.match(css, /\.users-context\s*\{[^}]*position:\s*sticky/, 'the context must be sticky');
  // align-self: start is load-bearing for a sticky grid item.
  assert.match(
    css,
    /\.users-workspace\s*\{[^}]*align-items:\s*start/,
    'the grid needs align-items: start so the sticky column can stick',
  );
  // The narrow-screen block legitimately unpins it (§21). Check the desktop rule.
  const desktop = css.replace(/@media[^{]*\{[\s\S]*?\n\}/g, '');
  assert.match(
    desktop,
    /\.users-context\s*\{[^}]*position:\s*sticky/,
    '.users-context must be sticky on desktop',
  );
});

// ── §21 the collapse order ─────────────────────────────────────────────────────────
test('§21 the columns collapse on narrow screens', () => {
  const order = [...css.matchAll(/@media[^{]*\{([\s\S]*?)\n\}/g)]
    .map((m) => m[1])
    .find((b) => /\.users-workspace/.test(b));
  assert.ok(order, 'no narrow-screen block found');
  assert.match(
    order,
    /grid-template-columns[^;]*minmax\(0,\s*1fr\)/,
    'the narrow rule must collapse the workspace to one column',
  );
});

// ── the page joins the shell scroller ─────────────────────────────────────────────
test('the page joins the shell scroller', () => {
  const root = /\.users-page\s*\{([^}]*)\}/.exec(css);
  assert.ok(root, 'the page must declare a .users-page root');
  const decls = root[1];
  assert.match(decls, /height\s*:\s*100vh|100dvh/, '.users-page must be one viewport tall');
  assert.match(decls, /display\s*:\s*flex/, '.users-page must be a flex column');
  const scroll = /\.users-page__scroll\s*\{([^}]*)\}/.exec(css);
  assert.ok(scroll, 'the workspace needs a scrolling body');
  assert.match(scroll[1], /overflow-y\s*:\s*auto/, '.users-page__scroll must own the overflow');
  assert.match(scroll[1], /min-height\s*:\s*0/, 'scroller must not clip its content');
});

// ── §26 every create-form control has a bound label ────────────────────────────────
test('§26 every create-form control has a bound label, on the route that owns the form', () => {
  // The form moved to /admin/users/new, so its ids are asserted there. The ids themselves are the
  // NEW route's own — a different prefix per route, because two routes sharing `wpUserEmail`
  // would collide the moment both were rendered.
  const ids = ['wpNewUserEmail', 'wpNewUserName', 'wpNewUserRole', 'wpNewUserPassword'];
  for (const id of ids) {
    assert.ok(bodyNew, 'no /admin/users/new source to hold the create form');
    assert.match(bodyNew, new RegExp(`id="${id}"`), `input ${id} is missing`);
    assert.match(
      bodyNew,
      new RegExp(`htmlFor="${id}"`),
      `label for ${id} is missing — React must use htmlFor, not for`,
    );
  }
  // A raw `for` would silently stop associating — reject it.
  assert.doesNotMatch(bodyNew, /<label\b[^>]*\sfor=/, 'JSX labels must use htmlFor, not for');
  // The detail route carries a select, which is just as focusable and just as unlabelled-by-shape.
  assert.match(bodyId, /id="wpDetailRole"/, 'the role select on /admin/users/[id] has no id');
  assert.match(bodyId, /htmlFor="wpDetailRole"/, 'the role select has no bound label');
});

// ── every hook runs unconditionally (the hydration crash) ───────────────────────────
//
// CAUGHT BY THE BROWSER AUDIT, NOT BY ANYTHING ELSE. This page compiled, type-checked
// clean, passed all of the tests above, and server-rendered 26KB of correct HTML — and
// still threw "Rendered more hooks than during the previous render" the instant the
// browser hydrated it. The cause was `useMemo` sitting BELOW the two concealment guards
// (`if (!me) return null; if (!canAdminister(me)) return null;`): the first render ran 13
// hooks, and the re-render after `me` resolved ran 14.
//
// The invariant is the Rules of Hooks in one assertion — no hook may appear after an
// early return. Pin it here, because nothing else in this repo would ever notice.
test('no hook runs conditionally — every hook precedes the early returns', () => {
  const hook = /\b(?:use[A-Z]\w*)\s*\(/g;
  const lines = body.split('\n');

  // The index of the FIRST early return that exits the COMPONENT.
  //
  // Two shapes must be caught, and only at the component's own two-space indent:
  //   if (!me) return null;          <- one line, which is how the guards are written
  //   if (x) { return null; }         <- braced
  // An earlier `return null;` lives inside a nested helper (`load()` returns null on the
  // ok path, at four spaces), so matching any indent would flag every hook in the file.
  const guardAt = lines.findIndex((l, idx) =>
    /^ {2}if\s*\(.*\)\s*return\s+(?:null|undefined)\s*;\s*$/.test(l)
    || (/^ {2}return\s+(?:null|undefined)\s*;\s*$/.test(l)
      && /^\s{0,4}if\s*\(/.test(lines[idx - 1] ?? '')));
  assert.ok(guardAt >= 0, 'no early return found — did the concealment guards move?');

  // Scan AFTER the guard, not before. Hooks above an early return are correct — that is
  // the whole point of the Rules of Hooks. A hook below it is the defect.
  const below = lines.slice(guardAt + 1);
  for (let i = 0; i < below.length; i += 1) {
    // `functionName(` in a non-hook call is fine; only React hooks matter. Strip strings
    // first so `"useMemo("` inside a string or comment-free literal does not count.
    const line = below[i].replace(/(['"`]).*?\1/g, '""');
    for (const m of line.matchAll(hook)) {
      assert.fail(
        `hook ${m[0].replace(/\s*\($/, '')}() is called at line ${guardAt + i + 2}, below the `
        + `early return at line ${guardAt + 1}. React compares hook counts between renders, `
        + 'so a hook that only runs on the authorized path crashes the page on hydration.',
      );
    }
  }
});

// ── the concealment guards are still the FIRST thing after the hooks ───────────────
test('the concealment guards still run before any rendering', () => {
  const guard = body.indexOf('if (!me) return null;');
  const admin = body.indexOf('if (!canAdminister(me)) return null;');
  assert.ok(guard >= 0, 'the signed-out concealment guard is gone');
  assert.ok(admin >= 0, 'the unauthorized-role concealment guard is gone');
  assert.ok(guard < admin, 'the guards should read signed-out first, then role');
});

// ── every users-* class the page uses is DEFINED by the stylesheet ─────────────────
test('every users-* class the page uses is defined by the stylesheet', () => {
  const used = new Set(
    [...body.matchAll(/className="([^"]*)"/g)]
      .flatMap((m) => m[1].split(/\s+/))
      .filter((c) => c.startsWith('users-') || c.startsWith('user-')),
  );
  assert.ok(used.size > 0, 'no users-* classes found — the test below would be vacuous');
  for (const cls of used) {
    assert.match(css, new RegExp(`\\.${cls}(?![\\w-])`), `.${cls} is used but never defined`);
  }
});
