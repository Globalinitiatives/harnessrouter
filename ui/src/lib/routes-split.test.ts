// Step 8g: the ROUTE SPLIT. §31 requires every existing operation to survive the redesign, and a
// split is where survival is most at risk: a page that used to do four things becomes four pages,
// and an operation nobody re-homed simply disappears. Nothing about the split fails loudly when
// that happens — the button is gone, the backend is untouched, and every other gate stays green.
//
// So this suite pins operation -> ROUTE, not operation -> page. It reads the customization sources
// of the new routes and fails when an operation is reachable from nowhere.
//
// RED note: written before any of these routes exist. Every assertion below is expected to fail
// with "no <route> source" rather than a typo, which is what makes it evidence rather than a
// formality.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';

// The customization assets are the source of truth; `upstream/` is generated from them and any
// assertion made against generated output is erased by the next apply.
const ASSETS = join(import.meta.dirname, '..', 'app');

function src(...parts: string[]): string {
  const p = join(ASSETS, ...parts);
  return existsSync(p) ? readFileSync(p, 'utf8') : '';
}

/** A route's source, or '' when it does not exist yet. An absent route must read as absent rather
 *  than throw, so the failure message can name the route instead of the filesystem. */
function route(...parts: string[]): string {
  return src(...parts);
}

// The admin base is the operation's own contract: an operation that survives the split must still
// address the same endpoint, because the endpoint is what the gateway authorizes. Asserting a
// local constant instead would let the base drift to a new URL and still pass.
const ADMIN = '/api/harness/v1/admin/users';

// The permission client, read for the verbs its helpers issue. See `verbOf` for why the verb is
// asserted here rather than in a page source.
const client = readFileSync(join(import.meta.dirname, 'workplane-permissions.ts'), 'utf8');

test('the split declares a list-only /admin/users and detail/create routes', () => {
  const list = route('(app)', 'admin', 'users', 'page.tsx');
  assert.ok(list, 'no customization source for /admin/users');
  const newRoute = route('(app)', 'admin', 'users', 'new', 'page.tsx');
  assert.ok(newRoute, 'no customization source for /admin/users/new');
  const detail = route('(app)', 'admin', 'users', '[id]', 'page.tsx');
  assert.ok(detail, 'no customization source for /admin/users/[id]');
});

test('CREATE survives on /admin/users/new, and nowhere else', () => {
  const newRoute = route('(app)', 'admin', 'users', 'new', 'page.tsx');
  assert.ok(newRoute, 'no /admin/users/new to hold the create operation');
  // The wire format is the contract: POST the admin base with these exact fields. Asserting the
  // helper NAME instead would let a renamed local function satisfy it while the request changed.
  assert.match(newRoute, /method:\s*'POST'/,
    'create must still POST — a helper rename must not be able to satisfy this');
  assert.match(newRoute, new RegExp(escape(ADMIN)),
    'create must still post to the admin users base');
  // Each field as it appears in the request BODY, which is where the create contract lives. Note
  // `role` and `password` are shorthand in the real call (`{ role, password }`), so the check is
  // the shorthand form — asserting `role:` would fail a correct implementation and train whoever
  // reads the next failure to ignore it.
  for (const field of ['id:', 'display_name:', /\brole\b/, /\bpassword\b/]) {
    const present = field instanceof RegExp ? field.test(newRoute) : newRoute.includes(field);
    assert.ok(present,
      `create lost ${field} — §31, the operation did not survive the split`);
  }
});

test('ROLE CHANGE survives on /admin/users/[id] as a PATCH carrying { role }', () => {
  const detail = route('(app)', 'admin', 'users', '[id]', 'page.tsx');
  assert.ok(detail, 'no /admin/users/[id] to hold the role operation');
  assert.match(detail, /method:\s*'PATCH'/, 'role change must still PATCH');
  assert.ok(/\{\s*role\s*:/.test(detail) || /role:\s*next/.test(detail),
    'role change must still send a `role` field');
});

test('DISABLE survives on /admin/users/[id] as a PATCH carrying { disabled }', () => {
  const detail = route('(app)', 'admin', 'users', '[id]', 'page.tsx');
  assert.ok(detail, 'no /admin/users/[id] to hold the disable operation');
  assert.match(detail, /method:\s*'PATCH'/, 'disable must still PATCH');
  assert.ok(/disabled:/.test(detail),
    'disable must still send a `disabled` field');
});

test('the list page no longer carries create, role-change or disable', () => {
  // The decision was to MOVE these, not duplicate them. This is what stops the two pages from
  // quietly drifting into two implementations of the same rule — which is how a list page ends up
  // disabling someone the detail page still shows as active.
  const list = route('(app)', 'admin', 'users', 'page.tsx');
  assert.ok(list, 'no /admin/users source');
  assert.doesNotMatch(list, /method:\s*'POST'/,
    '/admin/users still creates; create belongs on /admin/users/new');
  assert.doesNotMatch(list, /\{\s*role\s*:|\{\s*disabled\s*:/,
    '/admin/users still mutates a user; role and disable belong on /admin/users/[id]');
});

test('the list page links each row to its detail route', () => {
  const list = route('(app)', 'admin', 'users', 'page.tsx');
  assert.ok(list, 'no /admin/users source');
  assert.match(list, /\/admin\/users\//,
    'the list must link onward, or the detail route is unreachable except by typed URL');
});

test('the permissions surface splits into a group list and a group detail', () => {
  const list = route('(app)', 'admin', 'groups', 'page.tsx');
  assert.ok(list, 'no customization source for /admin/groups');
  const detail = route('(app)', 'admin', 'groups', '[name]', 'page.tsx');
  assert.ok(detail, 'no customization source for /admin/groups/[name]');
});

test('/admin/permissions redirects to /admin/groups rather than 404ing', () => {
  // The old URL is in bookmarks and in this repository's own documentation. A redirect is the
  // honest answer; a 404 tells an operator the administration area moved without saying where.
  const legacy = route('(app)', 'admin', 'permissions', 'page.tsx');
  assert.ok(legacy, 'the /admin/permissions source should still exist as a redirect');
  assert.match(legacy, /redirect\(/,
    '/admin/permissions must redirect; rendering the old page again silently undoes the split');
  assert.match(legacy, /\/admin\/groups/,
    'the redirect must name where the permissions surface went');
});

/** The verb a helper actually issues. Asserted through the client, not the page.
 *
 *  The split moved CALL SITES between routes, but the wire format never left the client library —
 *  `replaceGroup` has always issued its PUT from `workplane-permissions.ts`, and the previous page
 *  called it by name. So "does the toggle still PUT?" is a question about the chain route -> helper
 *  -> verb: the page names the helper, and the helper is where the verb lives. Asserting the verb
 *  inside the page source would force the page to inline a request it does not issue, which is
 *  writing the implementation to satisfy the test. What this checks instead is that the chain is
 *  still CONNECTED after the split — a detail route that dropped the `replaceGroup` call would fail
 *  the first half, and a helper whose verb changed would fail the second. */
function verbOf(helper: string): string | null {
  const start = client.search(new RegExp(`export (?:async function|const|function) ${helper}\\b`));
  if (start < 0) return null;
  // Up to the next export, so a verb belonging to a LATER helper cannot be credited to this one.
  const rest = client.slice(start);
  const end = rest.slice(1).search(/\nexport /);
  const body = end < 0 ? rest : rest.slice(0, end + 1);
  // The verb is always the argument after the request path, so a comma separates the two. Matching
  // on the path's own parentheses is the trap here: every helper interpolates
  // `${encodeURIComponent(name)}` into its URL, and a `[^)]*` that stops at the first `)` never
  // reaches the verb at all. That mistake reads as "the verb is missing", which is indistinguishable
  // from the real failure it was meant to catch.
  const m = /,\s*'(POST|DELETE|PATCH|PUT)'/.exec(body);
  return m ? m[1] : null;
}

test('PERMISSION TOGGLES survive on the group detail route', () => {
  const detail = route('(app)', 'admin', 'groups', '[name]', 'page.tsx');
  assert.ok(detail, 'no /admin/groups/[name] to hold the permission editor');
  // Q1(a): every toggle persists the full edited list. That is a full-list PUT on each change,
  // which is the racy-but-chosen design; it must not quietly become a staged Save or a POST.
  assert.match(detail, /replaceGroup\(/,
    'the group detail must still persist a toggle through the full-list replacement');
  assert.equal(verbOf('replaceGroup'), 'PUT',
    'the toggle must still PUT the full list (Q1a) — POST would union and never revoke');
  // The FULL list, every time: a partial body is the failure this decision was made to avoid,
  // because the route replaces rather than merges.
  assert.match(detail, /permissions:\s*byName\(/,
    'a toggle must send the complete post-toggle list, not only the changed capability');
});

test('MEMBERSHIP survives on the group detail route', () => {
  const detail = route('(app)', 'admin', 'groups', '[name]', 'page.tsx');
  assert.ok(detail, 'no /admin/groups/[name] to hold membership');
  assert.match(detail, /groupMembers\(/,
    'the member read must still be wired');
  assert.match(detail, /removeGroupMember\(/,
    'member removal must still be wired');
  // Removal goes through the gateway's per-group member route, which reports what the person
  // actually loses. A route that removed membership some other way would lose that answer, and
  // overstating the cost of a removal is how a correct edit gets ignored.
  assert.equal(verbOf('removeGroupMember'), 'DELETE',
    'member removal must still be the gateway DELETE /groups/{name}/members/{user}');
});

test('GROUP CREATE, RENAME and DELETE survive on the groups list', () => {
  const list = route('(app)', 'admin', 'groups', 'page.tsx');
  assert.ok(list, 'no /admin/groups source');
  // Same chain as the toggles: the list page names the helper, the helper carries the verb.
  assert.match(list, /createGroup\(/, 'group create must still be wired');
  assert.match(list, /renameGroup\(/, 'group rename must still be wired');
  assert.match(list, /deleteGroup\(/, 'group delete must still be wired');
  assert.equal(verbOf('createGroup'), 'POST', 'group create must still POST');
  assert.equal(verbOf('renameGroup'), 'PATCH', 'group rename must still PATCH');
  assert.equal(verbOf('deleteGroup'), 'DELETE', 'group delete must still DELETE');
  // The editor and the transfer are the DETAIL route's job now. Leaving them here would give one
  // group two places where its capabilities can be edited, which is the drift the split removes.
  assert.doesNotMatch(list, /replaceGroup\(/,
    '/admin/groups still edits capabilities; that belongs on /admin/groups/[name]');
  assert.doesNotMatch(list, /removeGroupMember\(/,
    '/admin/groups still manages members; that belongs on /admin/groups/[name]');
});

test('the groups list links each row to its own detail route', () => {
  const list = route('(app)', 'admin', 'groups', 'page.tsx');
  assert.ok(list, 'no /admin/groups source');
  assert.match(list, /\/admin\/groups\/\$\{encodeURIComponent\(/,
    'each group must link onward, or the detail route is unreachable except by typed URL');
});

/**
 * The applied text of a file, as the manifest will produce it.
 *
 * Read from the manifest rather than from `upstream/`, and this is the whole point: `upstream/` is
 * GENERATED, so a test that reads it is asserting against output that `reset-and-apply.sh` has not
 * run yet — it would report a nav entry missing (or worse, present) depending on how stale the
 * applied tree happens to be. The manifest's `to` texts are the AUTHORITATIVE declaration of what
 * the file will contain, and every rule for the file is concatenated because several rules touch
 * the same nav block and each one only replaces its own anchored span.
 */
/**
 * The repository root, found by WALKING UP rather than by counting `..`.
 *
 * A fixed `join(import.meta.dirname, '..', '..', '..')` is right for exactly one layout and wrong
 * for the other. This file exists twice: the SOURCE copy at customization/assets/ui/lib, where three
 * levels up is the repo root, and the APPLIED copy at upstream/ui/src/lib, where three levels up is
 * upstream/ — a directory with no manifest.json. The harness runs the applied copy, so the counting
 * version failed there with ENOENT while passing when run from source: a test that only passes where
 * nobody runs it.
 *
 * Anchoring on the marker keeps one copy of this logic correct in both trees.
 */
function repoRoot(): string {
  let dir = import.meta.dirname;
  for (let i = 0; i < 8; i++) {
    if (existsSync(join(dir, 'customization', 'manifest.json'))) return dir;
    const up = dirname(dir);
    if (up === dir) break;
    dir = up;
  }
  throw new Error(`could not locate the repo root above ${import.meta.dirname}`);
}

function appliedText(pathSuffix: string): string {
  const manifest = JSON.parse(readFileSync(join(repoRoot(), 'customization', 'manifest.json'), 'utf8'));
  const chunks: string[] = [];
  for (const c of manifest.customizations ?? []) {
    if (!String(c.file ?? '').endsWith(pathSuffix)) continue;
    for (const r of c.rules ?? []) if (r.to) chunks.push(r.to);
  }
  return chunks.join('\n');
}

test('every SELF-SERVICE operation survives the move off /profile and /account', () => {
  // THIS ONE ALMOST SHIPPED BROKEN, which is why it is a test.
  //
  // /profile changed the USERNAME and the PASSWORD in a single PUT /api/selfhost/profile. The split
  // moved that form to a page called "Security", and on a page called "Security" a username reads as
  // identity data — so it was about to become a read-only field on /myaccount/overview, with no
  // test failing, no build error and no gateway change. The only reason it was caught was that the
  // old page was read in full before being redirected.
  //
  // So the wire body is pinned verbatim: the endpoint, and every field /profile sent. A future edit
  // that drops `username` fails here instead of silently removing the ability to rename yourself.
  const sec = route('(app)', 'myaccount', 'security', 'page.tsx');
  assert.ok(sec, 'no /myaccount/security source');
  assert.match(sec, /\/api\/selfhost\/profile/, 'the credentials route must still be the one used');
  assert.match(sec, /method:\s*'PUT'/, 'credentials must still be changed by PUT');
  assert.match(sec, /username:\s*username\.trim\(\)/,
    'the USERNAME operation did not survive the move — /profile changed it and this page must too');
  assert.match(sec, /currentPassword/, 'the current password must still be sent and required');
  // `undefined`, not '': an empty string would ask the gateway to set an empty password. This is
  // the distinction that makes "leave blank to keep it" work.
  assert.match(sec, /newPassword:\s*newPassword\s*\|\|\s*undefined/,
    'a blank new password must be OMITTED, not sent as an empty string');
  // The delete operation moved from /account and must not have been left behind.
  assert.match(sec, /deleteAccount\(/, 'account deletion did not survive the move');
  assert.match(sec, /logout\(\)/, 'deleting an account must still sign the person out');
});

test('the retired self-service routes redirect instead of 404ing', () => {
  for (const [parts, target] of [
    [['(app)', 'profile', 'page.tsx'], '/myaccount/overview'],
    [['(app)', 'account', 'page.tsx'], '/myaccount/security'],
  ] as const) {
    const src = route(...parts);
    assert.ok(src, `${parts.join('/')} should still exist as a redirect`);
    assert.match(src, /redirect\(/, `${parts.join('/')} must redirect, not render`);
    assert.ok(src.includes(`'${target}'`),
      `${parts.join('/')} must name where it went (${target})`);
  }
});

test('every Admin NAV href is allowed by SELF_HOSTED_NAV, and none points at a redirect', () => {
  // The release blocker, in its real form. `SELF_HOSTED_NAV` gates NAV ITEMS: Shell filters the
  // navigation by EXACT href membership, and the allowlist's own comment records having already lost
  // /admin/users, /home, /projects and /activity that way — they built, typechecked, and no user
  // could see them. A nav href missing from the allowlist is therefore invisible in every gate.
  //
  // So the assertion runs the ALLOWED set against the DECLARED set, rather than over a hardcoded
  // list of hrefs. A hand-written list would pass the moment a fourth route was added without being
  // added to the list — which is the failure this test exists to catch.
  const shell = appliedText('components/revamp/Shell.tsx');
  const edition = appliedText('lib/edition.ts');
  assert.ok(shell, 'no manifest rule declares Shell.tsx — the nav source this reads is gone');
  assert.ok(edition, 'no manifest rule declares edition.ts — the allowlist source this reads is gone');

  const allowBlock = /SELF_HOSTED_NAV\s*=\s*\[([\s\S]*?)\]/.exec(edition);
  assert.ok(allowBlock, 'could not read SELF_HOSTED_NAV — the gate this test checks is gone');
  const allowed = new Set(allowBlock[1].match(/'([^']+)'/g)?.map((h) => h.slice(1, -1)) ?? []);

  // Every nav href the shell will declare. Reading them out of the manifest is what makes this a
  // cross-check rather than a restatement: a nav entry added without an allowlist entry fails.
  const navHrefs = [...shell.matchAll(/href:\s*'(\/[^']*)'/g)].map((m) => m[1]);
  assert.ok(navHrefs.length, 'no nav hrefs found — the parse is wrong, not the nav');
  for (const href of new Set(navHrefs)) {
    assert.ok(allowed.has(href),
      `${href} is a nav entry but not in SELF_HOSTED_NAV — it would build, typecheck, and be invisible`);
  }

  // The split's two first-class admin surfaces must both be reachable, and the retired URL must not
  // be advertised: it still works as a redirect, but a nav entry pointing at one is a click that
  // bounces.
  for (const href of ['/admin/groups', '/admin/users']) {
    assert.ok(allowed.has(href), `${href} should be a first-class nav entry after the split`);
  }
  assert.ok(!allowed.has('/admin/permissions'),
    '/admin/permissions redirects now; keeping it in the visible set invites it being linked again');
  assert.ok(navHrefs.every((h) => !h.includes('[')),
    'a dynamic route was added as a nav href — detail pages have no nav item');
  // The create page is deliberately NOT a nav entry even though it has no subject: it is reached from
  // the users list, which is where an operator is when they want to add someone. A navigation of
  // forty-one sibling pages is what makes a navigation unusable.
  assert.ok(!allowed.has('/admin/users/new'),
    '/admin/users/new is reached from the users list; adding it to the nav duplicates that path');
});

test('no hook runs below the concealment guards on any split route', () => {
  // The users page shipped a `useMemo` below its early returns and React threw "Rendered more
  // hooks than during the previous render" on a real page. Each new route repeats the shape, so
  // the invariant is checked on every one of them rather than remembered once.
  for (const parts of [
    ['(app)', 'admin', 'users', 'page.tsx'],
    ['(app)', 'admin', 'users', 'new', 'page.tsx'],
    ['(app)', 'admin', 'users', '[id]', 'page.tsx'],
    ['(app)', 'admin', 'groups', 'page.tsx'],
    ['(app)', 'admin', 'groups', '[name]', 'page.tsx'],
  ]) {
    const body = route(...parts);
    assert.ok(body, `no source for ${parts.join('/')}`);
    const guard = body.search(/^\s*if \(![A-Za-z]+\) return null;|^\s*if \(![A-Za-z]+\(\w+\)\) return null;/m);
    if (guard < 0) continue;  // no concealment guard on this route; nothing to order against
    const after = body.slice(guard);
    assert.doesNotMatch(after, /\buse(?:State|Effect|Memo|Callback|Ref|Reducer)\s*\(/,
      `${parts.join('/')} declares a hook below its concealment guard`);
  }
});

// ── every new route imports the stylesheet its own classes come from ──────────────
//
// THIS BUG WAS IN THE TREE WHEN THIS TEST WAS WRITTEN, and nothing else caught it: TypeScript
// passed, the build failed only on an unrelated CSS path, every existing suite stayed green, and
// the page would have rendered as unstyled text in the browser.
//
// It is easy to miss because the split MOVED the markup out of a page that imported the sheet.
// Next scopes CSS to the module that imports it, so /admin/users/new and /admin/users/[id] do not
// inherit users.css from the directory page — they were using users-card, users-row, users-workspace
// and friends with nothing importing the file that defines them. A class the stylesheet does not
// define renders unstyled and reports NOTHING: no build error, no console warning, no test failure.
//
// The check is deliberately narrow rather than "every page imports some CSS": global sheets are
// loaded by the root and (app) layouts, so a page legitimately imports none. What matters is that a
// page using a NAMESPACED class (users-*, perm-*) imports the sheet that defines it.
const NAMESPACED_PREFIX = ['users-', 'perm-', 'user-row'];

const NAMESPACED_SHEETS: Record<string, string> = {
  users: 'users.css',
  perm: 'permissions.css',
};

test('every split route imports the stylesheet defining its own classes', () => {
  const uiRoot = join(repoRoot(), 'customization', 'assets', 'ui', 'app');
  const sheets = Object.fromEntries(
    Object.entries(NAMESPACED_SHEETS).map(([k, f]) => [
      k,
      new Set(
        (readFileSync(join(uiRoot, f), 'utf8')
          .match(/\.([A-Za-z][\w-]*)/g) ?? []).map((t) => t.slice(1)),
      ),
    ]),
  );

  // NOTE the absence of a leading 'app/': uiRoot below already ends in it. Getting this wrong
  // reads <...>/app/app/(app)/... and fails with ENOENT, which is at least an honest failure.
  const routes = [
    '(app)/admin/users/page.tsx',
    '(app)/admin/users/new/page.tsx',
    '(app)/admin/users/[id]/page.tsx',
    '(app)/admin/groups/page.tsx',
    '(app)/admin/groups/[name]/page.tsx',
  ];
  for (const rel of routes) {
    const src = readFileSync(join(uiRoot, rel), 'utf8');
    const used = new Set(
      [...src.matchAll(/className=(?:"([^"]+)"|\{`([^`]+)`\})/g)]
        .flatMap((m) => (m[1] ?? m[2] ?? '').split(/\s+/))
        .filter(Boolean),
    );
    for (const [prefix, sheet] of Object.entries(NAMESPACED_SHEETS)) {
      const mine = [...used].filter((c) => c.startsWith(prefix));
      if (mine.length === 0) continue;
      // Match the IMPORT STATEMENT, never the filename as a substring. The first version used
      // `src.includes(sheet)`, and it passed with the import deleted — because the explanatory
      // comment added alongside that import NAMES THE SHEET ("...without importing users.css
      // renders..."). The mutation that removed the import ran clean. A check that passes when the
      // thing it checks is absent is worse than no check: it looked like the bug class was covered.
      const importsSheet = new RegExp(`^\\s*import\\s+['"][^'"]*${sheet}['"]\\s*;?\\s*$`, 'm').test(
        src,
      );
      assert.ok(
        importsSheet,
        `${rel} uses ${mine.length} ${prefix}* class(es) (${mine.slice(0, 4).join(', ')}) but never ` +
          `imports ${sheet}. Next scopes CSS to the importing module, so this renders unstyled and ` +
          'reports nothing.',
      );
    }
  }
});

test('every class a split route uses is actually DEFINED somewhere', () => {
  // The companion to the test above: importing the sheet is only half the job. A typo'd class
  // (`users-card__titel`) is equally invisible, and the sheet-import test passes it happily because
  // the sheet IS imported. Global sheets count as definitions too — hr-h2, form-section,
  // settings-form-head and friends live in hr.css/revamp.css, loaded by the root and (app) layouts.
  const appDir = join(repoRoot(), 'customization', 'assets', 'ui', 'app');
  const defined = new Set<string>();
  // hr.css, revamp.css, hr-billing.css and v2.css are PRISTINE UPSTREAM sheets that this project
  // does not customize — they live only in upstream/ui/src/app. They are the real home of hr-h2,
  // hr-meta, form-section, settings-form-head and field-stack, so a check that only read the
  // customization sources would report every self-service page as broken.
  const SHEETS = [
    ...['users.css', 'permissions.css'].map((f) => join(appDir, f)),
    ...['hr.css', 'revamp.css', 'hr-billing.css', 'v2.css'].map((f) =>
      join(repoRoot(), 'upstream', 'ui', 'src', 'app', f)),
  ];
  for (const p of SHEETS) {
    if (!existsSync(p)) continue;
    for (const m of readFileSync(p, 'utf8').matchAll(/\.([A-Za-z][\w-]*)/g)) defined.add(m[1]);
  }
  // EVERY page the split touched, not only the new ones. The first version listed just the five new
  // routes and so never checked the directory pages -- which is where `user-row__role-label` was
  // introduced by this same split. A list that leaves out the pages it edited checks less than it
  // appears to, which is worse than not adding the test at all.
  const routes = [
    '(app)/admin/users/page.tsx',
    '(app)/admin/users/new/page.tsx',
    '(app)/admin/users/[id]/page.tsx',
    '(app)/admin/groups/page.tsx',
    '(app)/admin/groups/[name]/page.tsx',
    '(app)/myaccount/overview/page.tsx',
    '(app)/myaccount/security/page.tsx',
    '(app)/myaccount/permissions/page.tsx',
  ];
  const missing: string[] = [];
  for (const rel of routes) {
    const src = readFileSync(join(appDir, rel), 'utf8');
    const used = new Set(
      [...src.matchAll(/className=(?:"([^"]+)"|\{`([^`]+)`\})/g)]
        .flatMap((m) => (m[1] ?? m[2] ?? '').split(/\s+/))
        .filter((c) => NAMESPACED_PREFIX.some((p) => c.startsWith(p)) || c.startsWith('hr-')),
    );
    for (const c of used) if (!defined.has(c)) missing.push(`${rel}: ${c}`);
  }
  assert.deepEqual(missing, [], `classes with no definition in any stylesheet: ${missing.join(', ')}`);
});

test('every split route’s stylesheet import RESOLVES — relative depth and file existence', () => {
  // The build caught this and the tests did not, twice, and both times the same way: a route nested
  // one level deeper than the directory it inherited its CSS from wrote `../../../users.css`, which
  // resolves to <app>/users.css — no such file, since the sheet is at <app>/users.css only when the
  // importing page is at <app>/(app)/admin/users/. TypeScript does not check side-effect CSS imports
  // and the sheet-import test above only asked whether the filename appeared in an import line, so
  // both stayed green while `npm run build` failed with "Module not found".
  //
  // So: parse the specifier and resolve it against the importing file, then assert the file exists.
  // This is the check that would have caught it before the build did.
  const uiRoot = join(repoRoot(), 'customization', 'assets', 'ui', 'app');
  const routes = [
    '(app)/admin/users/page.tsx',
    '(app)/admin/users/new/page.tsx',
    '(app)/admin/users/[id]/page.tsx',
    '(app)/admin/groups/page.tsx',
    '(app)/admin/groups/[name]/page.tsx',
    '(app)/myaccount/overview/page.tsx',
    '(app)/myaccount/security/page.tsx',
    '(app)/myaccount/permissions/page.tsx',
  ];
  const broken: string[] = [];
  for (const rel of routes) {
    const src = readFileSync(join(uiRoot, rel), 'utf8');
    const dir = dirname(join(uiRoot, rel));
    for (const m of src.matchAll(/^\s*import\s+['"]([^'"]+\.css)['"]\s*;?\s*$/gm)) {
      const target = resolve(dir, m[1]);
      if (!existsSync(target)) broken.push(`${rel} → ${m[1]} (resolves to ${target}, missing)`);
    }
  }
  assert.deepEqual(
    broken,
    [],
    `stylesheet imports that do not resolve: ${broken.join('; ')}. A page one level deeper than ` +
      "the directory it borrowed CSS from writes the same path and silently points at nothing.",
  );
});

test('every redirect route is DYNAMIC, and its payload really carries the redirect', () => {
  // Two separate things are asserted here, because one of them was believed and then measured false.
  //
  // PART 1 -- `dynamic = 'force-dynamic'` on each redirect page. These routes reported as `○ /profile`
  // (static) in `next build`, i.e. a redirect being treated as prerenderable content. force-dynamic
  // makes the reported route type honest (`ƒ`). It does NOT change the HTTP status: see part 2.
  //
  // PART 2 -- the redirect instruction is present in the response body. This is the assertion that
  // was wrong for most of this work. The chain of wrong conclusions, recorded because the
  // alternatives all sound right:
  //
  //   * The first drafts of these comments claimed a real 3xx with a Location header. A probe measured
  //     200 with no Location, six times out of six, for both a document request and an RSC request.
  //   * So the redirect was declared broken, and `force-dynamic` was added "to fix" it. It fixed
  //     nothing observable -- the status was 200 before and after.
  //   * The browser audit then reported "/profile stuck, empty h1" on 4 of 6 navigations, which looked
  //     like confirmation. It was not: settle() samples the document while the client router is still
  //     acting, and a redirect page is briefly EMPTY by design.
  //
  // The real mechanism, read out of the 200 body: Next serializes the thrown redirect into the RSC
  // payload and the CLIENT router performs the move --
  //     self.__next_f.push([1,"7:E{\"digest\":\"NEXT_REDIRECT;replace;/myaccount/overview;307;\"}"])
  // So the correct assertion is that the body CARRIES the target. A test asserting a 307 would fail
  // against correct code, and a test asserting only "the file calls redirect()" would pass against a
  // page that renders nothing at all.
  // NOTE no trailing '/app': uiRoot below already ends in it. A bare `ui` here reads
  // <...>/ui/(app)/... and fails ENOENT -- the same path bug this file hit twice already.
  const uiRoot = join(repoRoot(), 'customization', 'assets', 'ui', 'app');
  const REDIRECT_ROUTES: Array<[string, string]> = [
    ['(app)/profile/page.tsx', '/myaccount/overview'],
    ['(app)/account/page.tsx', '/myaccount/security'],
    ['(app)/admin/permissions/page.tsx', '/admin/groups'],
    ['(app)/myaccount/page.tsx', '/myaccount/overview'],
  ];
  for (const [rel, dest] of REDIRECT_ROUTES) {
    const src = readFileSync(join(uiRoot, rel), 'utf8');
    assert.match(
      src,
      /export const dynamic = 'force-dynamic';/,
      `${rel} redirects but is not force-dynamic, so next build treats the redirect as prerenderable ` +
        'content and reports the route as static.',
    );
    assert.match(
      src,
      new RegExp(`redirect\\('${dest.replace('/', '\\/')}'\\)`),
      `${rel} must redirect to ${dest}`,
    );
    // The comment in each file documents the measured mechanism; assert the file still agrees with
    // it, so a future edit that restores the "real 3xx" claim is caught in review rather than in a
    // comment nobody re-reads.
    assert.match(
      src,
      /NEXT_REDIRECT;replace;/,
      `${rel} lost the note recording that this redirect travels in the RSC payload, not as a 3xx. ` +
        'Without it the next reader will assume a Location header again.',
    );
  }
});

test('the four redirect destinations are themselves real routes', () => {
  // A redirect to a 404 is a broken link that still "redirects". Checked at the source level because
  // the browser audit's version of this depends on a live server and a settled page load.
  const appGroup = join(repoRoot(), 'customization', 'assets', 'ui', 'app', '(app)');
  const DESTINATIONS = [
    ['myaccount/overview', 'page.tsx'],
    ['myaccount/security', 'page.tsx'],
    ['admin/groups', 'page.tsx'],
    ['admin/groups/[name]', 'page.tsx'],
  ];
  for (const [dir, file] of DESTINATIONS) {
    assert.ok(
      existsSync(join(appGroup, dir, file)),
      `a redirect points at /${dir}, but ${dir}/${file} does not exist`,
    );
  }
});

// ── /myaccount/agents ──────────────────────────────────────────────────────────────────────────
// The owner's direction: users will only ever see agents they were PROVISIONED or purchased, never
// the instance's system agents, and the next sprint will add duplication and per-user assignment.
// This page is therefore READ-ONLY and must stay that way until that backend exists.
//
// The scoping itself is NOT implemented here. `GET /v1/harnesses` already narrows the list with the
// gateway's own `_wp_filter_rows(request, items, "member")` — the same predicate the by-id gate uses —
// so the browser cannot widen it and a client-side filter would only be a second opinion that can
// disagree with the server. Filtering again in React would be a well-meaning bug: it would hide rows
// the gateway already decided to refuse, and would do nothing about the rows it did not.
test('/myaccount/agents exists and lists through the gateway-filtered harness endpoint', () => {
  const page = join(repoRoot(), 'customization', 'assets', 'ui', 'app', '(app)', 'myaccount', 'agents', 'page.tsx');
  assert.ok(existsSync(page), '/myaccount/agents/page.tsx does not exist');
  const src = readFileSync(page, 'utf8');

  // The list must come from the harness list endpoint, NOT from a new self-service endpoint that does
  // not exist. Naming the real one keeps the page honest about where the data comes from.
  assert.match(src, /listCustom\(/,
    '/myaccount/agents must read the agent list via listCustom()');
  // Read-only: this page must not contain a write verb against any endpoint. The sprint that adds
  // duplication is the thing that earns a write here, and it will have to remove this assertion.
  for (const verb of ['createCustom', 'saveCustom', 'deleteCustom', 'updateCustom']) {
    assert.ok(!src.includes(verb),
      `/myaccount/agents calls ${verb}(); it is a read-only view until assignment ships`);
  }
});

test('/myaccount/agents does NOT filter the list client-side (the gateway already did)', () => {
  const page = join(repoRoot(), 'customization', 'assets', 'ui', 'app', '(app)', 'myaccount', 'agents', 'page.tsx');
  const src = readFileSync(page, 'utf8');
  // A client-side `.filter(...)` over the returned list is the trap this asserts against: it would be a
  // second, weaker copy of the server's rule, and it would silently disagree the first time either
  // side changed. Allowed: filtering over something LOCAL (a search box over rows already returned).
  //
  // The capture has to survive the callback's OWN parentheses. `/\.filter\(([^)]*)/` stops at the first
  // ')' -- inside '(r)' -- so it yields the argument '(r' and the assertion below cannot fail no matter
  // what the page filters on. That was measured, not assumed: adding `.filter((r) => r.owner === ...)`
  // left the suite green. Scanning forward with a depth counter keeps the whole predicate.
  const filterBodies: string[] = [];
  for (const m of src.matchAll(/\.filter\(/g)) {
    let i = m.index! + '.filter('.length;
    let depth = 1;
    while (i < src.length && depth > 0) {
      if (src[i] === '(') depth++;
      else if (src[i] === ')') depth--;
      i++;
    }
    filterBodies.push(src.slice(m.index! + '.filter('.length, i - 1));
  }
  assert.ok(filterBodies.length > 0, 'expected at least the local search filter on this page');
  const overRows = filterBodies.filter((f) =>
    /owner|user_id|userId|assigned|member|purchased|\borigin\b/i.test(f));
  assert.deepEqual(overRows, [],
    `/myaccount/agents filters rows by ownership in the browser: ${overRows.join(' | ')}. ` +
    'The gateway already narrows /v1/harnesses to the caller; a second filter can only disagree.');
});

test('/myaccount/agents states plainly when the account has no agents', () => {
  const page = join(repoRoot(), 'customization', 'assets', 'ui', 'app', '(app)', 'myaccount', 'agents', 'page.tsx');
  const src = readFileSync(page, 'utf8');
  // An empty list must read as a real state with a reason, not as a blank page. Before provisioning
  // ships, "no agents yet" is the expected state for every user, so this is the common path.
  //
  // Asserted on the COUNT OF THE RETURNED LIST, not on a phrase. The first version of this matched a
  // loose alternation that the page's own SEARCH line satisfied, so deleting the empty state entirely
  // left the suite green -- measured. A predicate on a row count is what the behaviour actually is,
  // and it cannot be satisfied by an unrelated `.length` elsewhere in the file.
  const countsEmpty = /\b(total|rows|count|n)\s*===\s*0\b|\b!\s*(total|rows|count|n)\.length\b/
    .test(src);
  assert.ok(countsEmpty,
    '/myaccount/agents never compares the list length to zero, so it has no empty state');
});

test('every /myaccount sub-page is reachable by LINKING from the section index', () => {
  // A route that exists, compiles and passes every source test but is reachable only by typing its
  // URL is not in the information architecture — it is a route nobody found yet. That is the state
  // /myaccount/permissions and /myaccount/agents were in: created, declared, green, and linked from
  // nothing. This asserts the links, not the pages.
  //
  // The index is /myaccount/overview because bare /myaccount redirects there, so overview is the
  // page every signed-in person actually lands on.
  const appGroup = join(repoRoot(), 'customization', 'assets', 'ui', 'app', '(app)');
  const overview = readFileSync(join(appGroup, 'myaccount', 'overview', 'page.tsx'), 'utf8');
  const SUBPAGES = ['/myaccount/security', '/myaccount/permissions', '/myaccount/agents'];
  const unlinked = SUBPAGES.filter((href) => !overview.includes(`href="${href}"`));
  assert.deepEqual(unlinked, [],
    `${unlinked.join(', ')} exist but /myaccount/overview links to none of them, so they are only ` +
    'reachable by typing the URL');
});

// ── do the endpoints these routes CALL actually exist? ────────────────────────────────────────
// /admin/users/[id] asked for `GET /v1/admin/users/{uid}`. The gateway declares only PATCH and DELETE
// on that path -- there is no read-by-id route -- so the page fetched a 405 on every visit. It
// type-checked, it compiled, and every source suite passed; the browser audit was what saw it:
// "non-2xx responses: 405 http://127.0.0.1:3200/api/harness/v1/admin/users/sam%40example.com".
//
// This is the one class of defect a source-level gate structurally cannot see on its own, because
// the call site and the route table are in different files written at different times. So it is
// checked here: read the gateway's route table, and require that the read the detail page performs is
// declared on it.
test('the user detail route reads through an endpoint the gateway actually declares', () => {
  const gateway = readFileSync(join(repoRoot(), 'upstream', 'gateway', 'app.py'), 'utf8');
  const declared = new Set<string>();
  for (const m of gateway.matchAll(/@app\.(get|post|put|patch|delete)\("([^"]+)"\)/g)) {
    declared.add(`${m[1].toUpperCase()} ${m[2]}`);
  }
  assert.ok(declared.size > 100, `only parsed ${declared.size} gateway routes; the matcher is wrong`);

  /** Path templates compared with {params} matched positionally, so {uid} == {id}. */
  const serves = (verb: string, path: string): boolean => {
    const norm = (p: string) => p.split('/').map((s) => (s.startsWith('{') ? '{}' : s)).join('/');
    for (const d of declared) {
      const sp = d.indexOf(' ');
      if (d.slice(0, sp) === verb.toUpperCase() && norm(d.slice(sp + 1)) === norm(path)) return true;
    }
    return false;
  };

  // The write verbs this page is REQUIRED to use, by the operation-ownership contract.
  assert.ok(serves('PATCH', '/v1/admin/users/{uid}'),
    'the gateway no longer serves PATCH /v1/admin/users/{uid}, which the role and disable ' +
    'operations depend on');
  assert.ok(serves('POST', '/v1/admin/users'),
    'the gateway no longer serves POST /v1/admin/users, which user creation depends on');

  // And it must NOT read a by-id endpoint that does not exist. Asserted negatively because that is
  // the exact defect: the page compiled, the suite was green, and the browser got a 405.
  const page = readFileSync(
    join(repoRoot(), 'customization', 'assets', 'ui', 'app', '(app)', 'admin', 'users', '[id]',
      'page.tsx'), 'utf8');
  // COMMENTS STRIPPED FIRST. This page documents the by-id call it no longer makes, and the first
  // version of this assertion matched its own explanation -- a test that fails while the fix is
  // correct is worse than no test, because the obvious response is to delete the explanation.
  const code = page
    .replace(/\/\*[\s\S]*?\*\//g, ' ')
    .split('\n')
    .map((l) => l.replace(/^\s*\/\/.*$/, ''))
    .join('\n');
  assert.ok(!/harnessFetch\(`\$\{ADMIN\}\/\$\{encodeURIComponent\(id\)\}`\)/.test(code),
    '/admin/users/[id] fetches GET /admin/users/{id}, which the gateway does not declare (it has ' +
    'only PATCH and DELETE on that path). Read the user from GET /v1/admin/users instead.');

  // And it must read the directory, which is the endpoint that does exist and carries the same shape.
  assert.ok(serves('GET', '/v1/admin/users'),
    'the directory read that /admin/users/[id] depends on is not declared');
  assert.match(code, /harnessFetch\(ADMIN\)/,
    '/admin/users/[id] should read the directory with harnessFetch(ADMIN) and select its own row');
});


function escape(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}
