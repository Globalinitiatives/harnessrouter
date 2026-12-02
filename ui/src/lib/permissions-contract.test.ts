// RED phase for the permissions contract redesign. Asserted against the page's SOURCE.
//
// WHY SOURCE ASSERTIONS. A screenshot cannot tell you that the permission-count control
// opens the editor rather than the rename field, that a rename persists immediately, or
// that module order comes from the catalog rather than from a sort in the browser. Those
// are the properties the contract actually specifies, and they are invisible in a
// picture. So the invariants live here and the browser audit stays the check for how it
// LOOKS.
//
// THE CONTRACT SECTIONS THIS SUITE ENFORCES. §2 (no invented UX), §4 (alphabetical,
// unique), §5/§5.1 (group list, add modal), §6 (inline rename, Enter/Escape, immediate,
// revert on failure), §7 (perm count opens the editor; the pencil does NOT), §8 (editor
// modal, one group at a time), §9 (module dropdown overlay, closes on selection), §10
// (module counts, `3/8` when full), §11 (permission row shape, switch), §12 (stable order,
// never alphabetized), §13 (immediate toggle, no Save), §14 (failure reverts counts),
// §15 (delete blocked while assigned, confirmation when not), §16/§17 (transfer controls,
// immediate persistence), §18 (alphabetical everywhere), §19/§22 (per-group provenance,
// duplicates preserved), §23 (no user-level overrides), §24 (three empty states),
// §25 (no search or filter), §26 (accessibility, no colour-only state), §29/§30/§31/§32.
//
// THREE DECISIONS THE OWNER MADE, each of which DIVERGES from a literal reading of the
// contract and is therefore asserted here so nobody "fixes" it back by accident:
//
//   Q1(a) §13 immediate per-toggle persistence, implemented as a full-list PUT on every
//        toggle. The store's `grant()` MERGES but the group editor's PUT REPLACES, so a
//        toggle must send the complete post-toggle list. Two operators editing two modules
//        of one group can overwrite each other; that race is acknowledged, not solved.
//
//   Q2(c) §23 is honoured for INSTANCE-scoped direct grants — the assignment UI offers
//        only group membership. RESOURCE-scoped grants (an agent's own "may run this") are
//        a different act on a different record and keep their own surface. So the page must
//        NOT gain a per-user capability list, and must not lose resource-scoped grants.
//
//   §25  the capability SEARCH is removed on instruction. `/users/search` still exists as
//        a route (a gateway feature the UI need not adopt); the assertion is that the page
//        renders no filter input.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const here = dirname(fileURLToPath(import.meta.url));
/** The permissions surface is TWO routes after the step 8g split, so these suites read both.
 *
 *  `/admin/permissions` is now a redirect, so pointing either suite at it would leave every
 *  assertion here vacuous — the page would be five lines and 44 assertions would "pass" against
 *  markup that does not exist. `body` is the UNION of the group directory and the group detail,
 *  which is exactly the surface the contract describes: the semantics being asserted (no Save for
 *  toggles, provenance is per-group, the transfer saves immediately) are unchanged by the split,
 *  they just live on one route or the other now.
 *
 *  The union is joined rather than asserted per-route on purpose. A suite that read each file
 *  separately would need every assertion rewritten to say which route it belonged to, and the
 *  contract's rules are mostly ABOUT both ("no Save button anywhere"), which a per-route assertion
 *  cannot state. Route-specific ownership lives in routes-split.test.ts instead — one suite, one
 *  job: which operation lives on which route. */
const groupDir = join(here, '..', 'app', '(app)', 'admin', 'groups', 'page.tsx');
const groupDetail = join(here, '..', 'app', '(app)', 'admin', 'groups', '[name]', 'page.tsx');
const cssPath = join(here, '..', 'app', 'permissions.css');
const clientPath = join(here, 'workplane-permissions.ts');
/** The shared view helpers (`byName`, `uniqueNames`, `moduleLabel`, the module grouping) were
 *  extracted into their own module by the step 8g split. Four of the contract's assertions are
 *  about a helper EXISTING with one definition, and that definition now lives here rather than in a
 *  page. Asserting it against the page would fail a correct split, and asserting it against the
 *  page's imports would pass the moment a page imported the helper without calling it — so both
 *  are read: `view` for the definition, `body` for the use.
 *
 *  A copy in each page was the alternative and it is worse: two `moduleLabel` implementations can
 *  disagree, and the disagreement shows up as a trigger reading `3` above a list reading `3/8`.
 */
const viewPath = join(here, 'permissions-view.ts');

const src = readFileSync(groupDir, 'utf8') + '\n' + readFileSync(groupDetail, 'utf8');
const css = readFileSync(cssPath, 'utf8');
const client = readFileSync(clientPath, 'utf8');
const view = readFileSync(viewPath, 'utf8');

/** Comments quote the code they guard against, so strip them before asserting on markup. */
function code(s: string): string {
  return s.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(^|[^:])\/\/.*$/gm, '$1 ');
}

const body = code(src);

/** The declarations inside one CSS rule, comments removed. */
function rule(stylesheet: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const found = new RegExp(`(?:^|\\n)\\s*${escaped}\\s*\\{([^}]*)\\}`, 'm').exec(stylesheet);
  return found ? code(found[1]) : '';
}

// ── §4 alphabetical order, everywhere ─────────────────────────────────────────────

test('§4/§18 groups are sorted alphabetically at every render', () => {
  // ONE sort helper, used by the group list, the transfer columns and the inspection
  // sections. Asserted as a single definition AND as its use in each of the three places,
  // because a helper that exists and is not called is the common way this regresses.
  // The definition is asserted once, in the module that owns it; the call sites below prove the
  // pages actually use it. Asserting both halves separately is what stops "the helper exists" from
  // becoming a thing that is true and unused.
  assert.equal(
    (view.match(/(?:const|function) byName\b/g) || []).length, 1,
    'byName must have exactly ONE definition — two copies can disagree',
  );
  assert.match(view, /const byName = /, 'a single alphabetical sort helper must exist');
  assert.match(body, /byName\(/, 'the sort helper must actually be called');
  // Three call sites: group list, available column, selected column. Plus inspection.
  const uses = (body.match(/byName\(/g) || []).length;
  assert.ok(uses >= 4, `expected the sort applied at 4+ sites (list, available, selected, inspection); saw ${uses}`);
});

// ── the user picker is a SET, not one entry per group membership ───────────────────
//
// CAUGHT BY THE BROWSER AUDIT, NOT BY A TEST. A person in four groups produced four
// identical `<option key={user}>` entries, and React logged "Encountered two children with
// the same key" 32 times — which silently drops and duplicates rows rather than throwing,
// so the page rendered with a corrupt subject picker. The membership API returns one row
// PER GROUP, so the raw `rows.map(r => r.user)` is a multiset by construction.
test('the subject picker dedupes users — membership rows are one row per group', () => {
  assert.match(
    view,
    /export const uniqueNames = \(xs: readonly string\[\]\)[^=]*=>\s*byName\(\[\.\.\.new Set\(xs\)\]\)/,
    'a sorted-but-not-deduped list of group members produces duplicate React keys',
  );
  // The picker must use it. A bare byName(...) here is the defect this test exists for.
  assert.match(
    body,
    /uniqueNames\(rows\.map\(\(r\) => r\.user\)\)/,
    'the subject picker must dedupe, because rows repeat a user once per group',
  );
  assert.doesNotMatch(
    body,
    /byName\(rows\.map\(\(r\) => r\.user\)\)/,
    'byName only sorts — it must not be used to key a list built from membership rows',
  );
});

// ── §5 the group list, §5.1 the add modal ────────────────────────────────────────
test('§5/§5.1 the primary view is a group list with an Add modal that asks only for a name', () => {
  assert.match(body, /perm-groups-view/, 'the group list view is missing');
  assert.match(body, /Add group|perm-add-group/, 'the add action is missing');
  // §5.1: the add modal must NOT be the permission editor. An input for the name, and no
  // capability checkboxes inside the add flow.
  assert.match(body, /id="permNewGroupName"/, 'the new-group name input is missing');
  const addModal = body.slice(body.indexOf('permNewGroupName') - 400, body.indexOf('permNewGroupName') + 900);
  assert.doesNotMatch(
    addModal,
    /checkbox/,
    '§5.1: creating a group and configuring its permissions are separate actions',
  );
});

// ── §6 inline rename ──────────────────────────────────────────────────────────────
test('§6 renaming is inline, with Enter to save and Escape to cancel', () => {
  assert.match(body, /perm-rename/, 'the inline rename control is missing');
  assert.match(body, /onKeyDown/, 'the rename input needs keyboard handling');
  // Enter saves, Escape cancels — both must be present as explicit keys.
  assert.match(body, /'Enter'/, 'Enter must save the rename');
  assert.match(body, /'Escape'/, 'Escape must cancel the rename');
  // §6 persists immediately: PATCH the group, no staged save for a rename.
  assert.match(body, /renameGroup/, 'rename must call the gateway rename route');
  // §6 failure: restore the previous name and notify non-blockingly.
  assert.match(body, /Could not rename/, 'a failed rename must say so');
});

// ── §7 the perm COUNT opens the editor; the pencil does NOT ───────────────────────
test('§7 the permission count opens the group, and the pencil only renames', () => {
  // The count is a separate control from the pencil, and they do different things. Asserting they
  // are separate elements is the point of §7.
  assert.match(body, /perm-group__count/, 'the interactive permission count is missing');
  assert.match(body, /perm-group__rename/, 'the separate rename action is missing');

  // THE SPLIT CHANGED THIS ONE DELIBERATELY, and the assertion follows the decision rather than the
  // old shape. §7 made the count open the permission editor, because the editor was a MODAL over
  // the list. The editor is now a ROUTE — /admin/groups/[name] — and a route is not "opened" by a
  // button, it is navigated to. So the count and the name are links sharing one href, while the
  // pencil stays a button because renaming is an in-place edit, not a navigation.
  //
  // What survives §7 is the part that mattered: "how much is in here" and "change what is in here"
  // are one click apart. A link says that more honestly than a button ever did — it can be opened
  // in a new tab and a screen reader can read its destination.
  const links = body.match(/href=\{`\/admin\/groups\/\$\{encodeURIComponent\([^)]*\)\}`\}/g) ?? [];
  assert.ok(links.length >= 2,
    `the name and the count must both navigate to the group page; saw ${links.length} links`);
  // A bare "(3)" is meaningless to anyone not looking at it, so the count names its group and its
  // number. This is §26's "state by absence" in its label form, and it was true before the split.
  assert.match(body, /aria-label=\{`Edit the \$\{permCount\} permission\(s\) in \$\{name\}`\}/,
    'the permission count must name its group and its number for assistive technology');
  // Renaming stays a button that renames: the one operation that must NOT navigate away.
  assert.match(body, /perm-group__rename[\s\S]{0,400}?onClick=\{\(\) => \{ setRenameDraft/,
    'the pencil must rename in place, not navigate to the detail route');
  // And no editor remains open on the list: a modal and a detail route for the same group is two
  // ways to edit one thing, which is the drift the split exists to remove.
  assert.doesNotMatch(body, /setEditing/,
    'the list page still opens the editor in a modal — the editor is its own route now');
});

// ── §8/§9/§10 the editor modal and the module selector ────────────────────────────
test('§8 the permission editor is a modal for one group', () => {
  assert.match(body, /perm-modal/, 'the editor modal is missing');
  assert.match(body, /role="dialog"/, 'a modal must be a dialog to assistive technology');
  assert.match(body, /aria-modal="true"/, 'the dialog must claim modality');
});

test('§9 the module selector is a dropdown that closes on selection', () => {
  assert.match(body, /perm-moduledrop/, 'the module dropdown is missing');
  // §9: selecting a module closes it. Asserted structurally — the select handler must set
  // the open flag to false, not merely change the module.
  assert.match(
    body,
    /onChange[\s\S]{0,300}?setModuleOpen\(false\)/,
    'selecting a module must close the dropdown immediately',
  );
  // §9: it OVERLAYS the list rather than reflowing it. Asserted as BOTH halves, because either
  // one alone is satisfiable by a broken implementation: a `position: absolute` menu whose
  // containing block is unpositioned escapes to the nearest positioned ancestor (here, the
  // viewport), and a positioned wrapper with no absolute menu is an ordinary in-flow panel that
  // pushes the list down and loses its scroll position.
  assert.match(
    css,
    /\.perm-moduledrop__menu\s*\{[^}]*position:\s*absolute/,
    'the open module menu must be taken out of flow so it overlays the list',
  );
  assert.match(
    css,
    /\.perm-moduledrop\s*\{[^}]*position:\s*relative/,
    'the wrapper must be the menu\'s containing block, or the menu positions against the viewport',
  );
});

test('§10 module counts show enabled-of-total when the module is fully enabled', () => {
  // `Club management (3)` for partial, `(3/8)` when every permission in the module is on.
  //
  // Asserted against the ONE formatter both the trigger and the dropdown options render through.
  // The earlier version searched for a bare `/\/${...}/` fragment, which matched an unrelated
  // string anywhere in the file and so could not distinguish a correct formatter from a missing
  // one — a test that passes when the feature is absent is worse than no test.
  const at = view.indexOf('export function moduleLabel');
  assert.ok(at >= 0, 'a single module-label formatter must exist');
  assert.equal(
    (view.match(/function moduleLabel\b/g) || []).length +
      (body.match(/function moduleLabel\b/g) || []).length,
    1,
    'moduleLabel must have exactly ONE definition — a second copy can disagree with the first',
  );
  const fn = view.slice(at, at + 400);
  assert.match(
    fn,
    /\?\s*`\$\{on\}\/\$\{total\}`\s*:\s*on/,
    'a fully-enabled module must render n/total, and a partial one just its enabled count',
  );
  // BOTH the closed trigger and the open options must render through it: a formatter that exists
  // but is bypassed at one of them means the control reads `3` above a list reading `3/8`, and the
  // operator has no way to tell which is current.
  //
  // The count is of CALLS, and the definition is deliberately not one of them. The pre-split page
  // matched 3 — trigger, option, and its own `function moduleLabel(` declaration — so the threshold
  // was satisfied by the definition and one real call site was never checked. Extracting the helper
  // dropped the count to the truth: exactly TWO call sites, and the assertion now says two.
  //
  // Two is the correct number, not a lowered bar. These are the only two places a module's label is
  // rendered; the header's aggregate count is a plain number and does not use this formatter.
  const uses = (body.match(/moduleLabel\(/g) || []).length;
  assert.equal(uses, 2,
    `the closed trigger and the open option are the only two module labels; saw ${uses}`);
  // The order the dropdown renders comes from the catalog, never from a sort of our own.
  assert.match(body, /moduleList\.map/, 'the dropdown must iterate the catalog\'s modules');
  assert.match(body, /moduleCounts/, 'per-module counts must be computed');
});

test('§11/§12 permission rows use a switch and the catalog\'s stable order', () => {
  assert.match(body, /perm-switch/, 'the permission control must be a switch');
  // §12: NEVER alphabetize permissions, and never sort by insertion or enabled state.
  assert.doesNotMatch(
    body,
    /capabilities[^;]*\.sort\(|\.sort\([^)]*label|\.sort\(\(\s*a\s*,\s*b\s*\)\s*=>\s*a\.name/s,
    '§12: permissions must not be sorted in the browser — the catalog order is the order',
  );
  // The order comes from the catalog.
  assert.match(body, /catalog\?\.modules|catalog\.modules/, 'module order must come from the catalog');
});

// ── §13 immediate toggle persistence, no Save button ──────────────────────────────
test('§13 permission toggles persist immediately with no Save button', () => {
  // The toggle handler must call the replace route itself, not set a dirty flag.
  assert.match(body, /replaceGroup/, 'toggling must persist through the group replace route');
  // §33: no Save-All workflow for permissions.
  assert.doesNotMatch(body, /Save permissions|Save group/, '§13/§33: there is no Save button for permissions');
  // Q1(a): the PUT must send the COMPLETE post-toggle list, because the route REPLACES.
  // Sending only the toggled capability would silently drop every other one.
  assert.match(
    body,
    /replaceGroup\([\s\S]{0,200}?next/,
    'a toggle must PUT the full post-toggle list, not just the toggled capability',
  );
});

// ── §14/§32 failure reverts and notifies, never a blocking modal ──────────────────
test('§14 a failed toggle reverts and notifies non-blockingly', () => {
  assert.match(body, /Could not update/, 'a failed toggle must name what failed');
  // §14: revert. The optimistic value must be rolled back to the server's answer.
  assert.match(body, /revert|rollback|optimistic/i, 'a failed toggle must revert to the server state');
  // §14/§31: not a blocking error modal.
  assert.doesNotMatch(body, /perm-modal[\s\S]{0,200}?Could not update/, 'a failed toggle must not open a blocking modal');
});

// ── §15 group deletion rules ──────────────────────────────────────────────────────
test('§15 delete is disabled while users are assigned and confirmed when not', () => {
  assert.match(body, /member_count|memberCount/, 'the member count must be read');
  // Disabled state, semantically disabled (§29). Matched on the DELETE control's own disabled
  // expression, so the assertion cannot be satisfied by some other button on the page.
  const del = body.slice(body.indexOf('cannot be deleted because it is assigned to users') - 1400);
  assert.match(
    del,
    /disabled=\{[^}]*memberCount[^}]*\}/,
    'delete must be semantically disabled while the group has members',
  );
  // §15: the reason must be understandable.
  assert.match(body, /cannot be deleted because it is assigned to users/, '§15: the reason must be stated');
  // §15: confirmation when it is available.
  assert.match(body, /Delete “|Confirm delete|perm-confirm-delete/, 'deleting an empty group must be confirmed');
  // And the confirmation must actually reach the delete route rather than only warn. Matched
  // across the whole file rather than in a positional slice: the handler is defined above the
  // dialog that calls it, so a forward-only search finds the call site and never the definition.
  assert.match(
    body,
    /(?:function|const) doDelete[\s\S]{0,400}?await deleteGroup\(/,
    'the confirmation must perform the delete, not merely warn about it',
  );
  assert.match(
    body,
    /perm-confirm-delete[\s\S]{0,1600}?doDelete\(confirmDelete\)/,
    'the confirmation dialog must be what triggers the delete',
  );
});

// ── §16/§17 the transfer interface, persisted immediately ─────────────────────────
test('§16/§17 group assignment is a two-column transfer that persists immediately', () => {
  assert.match(body, /perm-transfer/, 'the transfer interface is missing');
  // The two collections are DISTINCT, not one list with checkboxes.
  assert.match(body, /Available groups|perm-transfer__available/, 'the available column is missing');
  assert.match(body, /Selected groups|perm-transfer__selected/, 'the selected column is missing');
  // §17: `>` and `<` move between them, and each persists on its own — no Save.
  assert.match(body, /perm-transfer__add/, 'the add (>) control is missing');
  assert.match(body, /perm-transfer__remove/, 'the remove (<) control is missing');
  assert.doesNotMatch(body, /Save assignment/, '§17: there is no global Save for group assignment');
});

// ── §19/§20/§21/§22 inspection with per-group provenance ──────────────────────────
test('§20/§21 inspection shows assigned groups as expandable sections', () => {
  assert.match(body, /perm-inspect/, 'the inspection view is missing');
  assert.match(body, /aria-expanded/, 'expandable sections must expose their state to assistive technology');
  // §21: only GRANTED permissions for that group — never the whole catalog.
  assert.match(
    body,
    /contributes|grants|groupPermissions/,
    'a section must list what THAT group grants, not every capability',
  );
});

test('§22 a permission granted by two groups is shown under both', () => {
  // The rendering must iterate GROUPS and show each group's own contents. Deduplicating
  // across groups is explicitly forbidden, so a Set-over-capabilities union is the bug.
  assert.doesNotMatch(
    body,
    /new Set\([^)]*capabilities[^)]*\.flatMap/,
    '§22: provenance is the point — do not union and deduplicate across groups',
  );
});

// ── §23 no user-level overrides (Q2c) ────────────────────────────────────────────
test('§23/§39 the assignment UI offers no per-user capability overrides', () => {
  // Q2(c): instance-scoped direct grants are hidden. The page must not post a
  // per-user `permissions` array to the assignment route.
  assert.doesNotMatch(
    body,
    /assign\(\s*target[^)]*permissions:/,
    '§23: a user\'s capabilities come from groups, not from a per-user list',
  );
  assert.doesNotMatch(
    body,
    /draftDeny|draftDeny\[/,
    '§23: there are no per-user deny rules in the assignment UI',
  );
  // Q2(c): the capability CATALOG must still be reachable for the group editor, and the
  // resource-scoped grant surface is a DIFFERENT page — so this page must not claim to own it.
  assert.match(body, /catalog/, 'the group editor still needs the catalog');
});

// ── §24 empty states ──────────────────────────────────────────────────────────────
test('§24 the three empty states each exist and describe the real absence', () => {
  assert.match(body, /No permission groups yet/, '§24: the no-groups state is missing');
  assert.match(body, /No permission groups assigned/, '§24: the no-assigned-groups state is missing');
  // A zero-permission group must read as (0), not vanish.
  assert.match(body, /\(0\)|length === 0/, 'a group with no permissions must read as zero');
});

// ── §25 no search or filter ──────────────────────────────────────────────────────
test('§25 the page renders no search or filter control', () => {
  assert.doesNotMatch(body, /Search capabilities|perm-filter|Search groups/, '§25: no search or filter');
  assert.doesNotMatch(body, /type="search"/, '§25: no search input');
});

// ── §29/§30/§31/§32 ───────────────────────────────────────────────────────────────
test('§29 switches and disabled destructive actions are keyboard and screen-reader reachable', () => {
  // Every permission switch needs a label bound to its input.
  const inputs = (body.match(/<input\b[^>]*type="checkbox"/g) || []).length;
  const labels = (body.match(/<label\b[^>]*htmlFor=/g) || []).length;
  assert.ok(inputs > 0, 'no switches found — the label assertions below would be vacuous');
  assert.ok(labels >= inputs, `each switch needs a label; ${inputs} inputs vs ${labels} labels`);
  assert.doesNotMatch(body, /<label\b[^>]*\sfor=/, 'JSX labels must use htmlFor, not for');
  // §26/§29: state is not carried by colour alone.
  assert.match(css, /\.perm-switch\[data-on="true"\]/, 'a switch must have a non-colour state marker');
});

test('§30 the transfer collapses to a stacked composition on narrow screens', () => {
  const narrow = [...css.matchAll(/@media[^{]*\{([\s\S]*?)\n\}/g)]
    .map((m) => m[1])
    .find((b) => /\.perm-transfer/.test(b));
  assert.ok(narrow, 'no narrow-screen rule for the transfer columns');
  assert.match(narrow, /grid-template-columns/, 'the transfer must restack on narrow screens');
});

test('§31 in-flight controls are disabled so a double submit is impossible', () => {
  assert.match(body, /disabled=\{[^}]*busy[^}]*\}/, 'a control must be disabled while its request is in flight');
});

// ── the stylesheet the layout depends on ──────────────────────────────────────────
test('every perm- class the page uses is defined by the stylesheet', () => {
  // The /admin/users header records the incident this prevents: invented class names that
  // exist in no stylesheet produce an unstyled page and no build reports it.
  const used = new Set(
    [...body.matchAll(/className="([^"]*)"/g)]
      .flatMap((m) => m[1].split(/\s+/))
      .filter((c) => c.startsWith('perm-')),
  );
  assert.ok(used.size > 0, 'no perm- classes found — the assertion below would be vacuous');
  for (const cls of used) {
    assert.match(css, new RegExp(`\\.${cls}(?![\\w-])`), `.${cls} is used but never defined`);
  }
});

test('the editor modal is positioned above the page, not inside a clipping ancestor', () => {
  // A modal inside a `overflow-y: auto` scroller is clipped by it. The permissions page
  // owns `.perm-page__scroll`, so the modal must be fixed to the viewport, not absolute
  // within the scroller — this is the same class of defect the sticky column already hit.
  const modal = rule(css, '.perm-modal');
  assert.ok(modal, 'no .perm-modal rule');
  assert.match(modal, /position:\s*fixed/, 'the modal must be viewport-fixed so the scroller cannot clip it');
});

// ── the client library must expose the routes the page calls ──────────────────────
test('the client exposes every route the contract requires', () => {
  // §6 rename, §13 replace, §15 member count, §16/§17 removal.
  //
  // Both export forms are accepted: this file uses `export const x = () =>` for the
  // one-line readers and `export function` for the multi-line writers, and a test that
  // demanded one spelling would fail a correct file for a formatting reason — which is
  // the same trap the permissions-layout suite documents for `htmlFor` vs `for`.
  for (const fn of ['renameGroup', 'replaceGroup', 'groupMembers', 'removeGroupMember']) {
    assert.match(
      client,
      new RegExp(`export (?:async )?(?:function ${fn}\\b|const ${fn}\\b)`),
      `${fn} is not exported`,
    );
  }
  // The rename must be a PATCH and the replace a PUT — the store's merge-vs-replace
  // semantics depend on the method, and a client that posts would silently only widen.
  assert.match(client, /'PATCH'/, 'renameGroup must use PATCH');
  assert.match(client, /'PUT'/, 'replaceGroup must use PUT');
});
