// Step 8d: the layout contract from WORKPLANE-PERMISSIONS-UI-UX-CONTRACT.md, asserted against the
// page's SOURCE. §31 requires the existing-element mapping to be generated from the real code
// rather than the screenshot, and §37 Step 4 requires every existing operation to survive; this
// suite is how "survived" is checked rather than assumed.
//
// WHY SOURCE ASSERTIONS AND NOT A RENDERED SCREENSHOT. A screenshot cannot tell you that a
// checkbox still posts the same field, that a control is still labelled for its input, or that a
// capability's actions are still attached to that capability. Those are the things §39 rule 5 and
// §39 rule 13 are about, and they are invisible in a picture. So the invariants are asserted on
// markup, and the browser audit (phase6_browser.py) remains the check for how it LOOKS.
//
// The stylesheet is a customization asset like any other, so it is asserted here too: a layout that
// depends on a class no stylesheet defines renders unstyled and reports no error — the exact trap
// the /admin/users page documents in its own header, where six invented class names produced an
// unstyled page that no build complained about.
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
/** The pure view helpers. The step 8g split extracted them so the group directory and the group
 *  detail cannot hold two copies that disagree (see permissions-contract's header). Definitions
 *  are asserted here, call sites on the pages. */
const viewPath = join(here, 'permissions-view.ts');

const src = readFileSync(groupDir, 'utf8') + '\n' + readFileSync(groupDetail, 'utf8');
const css = readFileSync(cssPath, 'utf8');
const view = readFileSync(viewPath, 'utf8');

/** Comments quote the code they guard against, so strip them before asserting on markup. */
function code(s: string): string {
  return s.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(^|[^:])\/\/.*$/gm, '$1 ');
}

const body = code(src);

/** The declarations inside one CSS rule, comments removed so an explanatory note cannot satisfy
 * an assertion about a live declaration (the `.perm-context__sticky` max-height is still quoted
 * in a comment there, and a naive text match reads that as the bug being back). */
function rule(stylesheet: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const found = new RegExp(`(?:^|[}\\n])\\s*${escaped}\\s*\\{([^}]*)\\}`, 'm').exec(stylesheet);
  return found ? code(found[1]) : '';
}

// ── §31 the mapping: what the REDESIGN must still be able to do ───────────────────
//
// SCOPE OF THIS FILE, AFTER THE REDESIGN. The contract superseded the design these tests were
// written against: §5.1 replaces the inline create form with a name-only modal, §13/§33 replace
// Save with per-toggle persistence, §23/decision Q2(c) removes per-user allow/deny overrides, and
// decision §25 removes the capability filter. Tests that asserted the OLD controls were deleted
// rather than rewritten — a test kept alive by weakening its assertions is a test that now proves
// nothing.
//
// What survived is the part that is not about a design at all: the invariants the BROWSER found by
// measurement (the unreachable scroller, the nested scroll container, the 13px hit targets, the
// zero-width detail cell) and the rules about not inventing vocabulary. None of those are
// negotiable in a redesign, and a redesign is exactly when they regress.

test('§31 the subject can still be chosen both ways', () => {
  // Both were real ways to pick a subject, and a group-only assignment is impossible without the
  // second one: a person with no grant yet cannot appear in a list of people who have grants.
  assert.match(body, /id="permSubject"/, 'the granted-user selector is gone');
  assert.match(body, /id="permTyped"/, 'the typed-user input is gone');
});

test('§31 groups can still be created and deleted', () => {
  assert.match(body, /createGroup/, 'creating a group is a real operation');
  assert.match(body, /deleteGroup/, 'deleting a group is a real operation');
  // The create dialog asks for a NAME and nothing else (§5.1): configuring the group's
  // capabilities is a separate action, so capability controls must not leak into it.
  const add = body.slice(body.indexOf('id="permNewGroupName"') - 400, body.indexOf('id="permNewGroupName"') + 900);
  assert.doesNotMatch(add, /checkbox/, '§5.1: creating and configuring a group are separate acts');
});

test('§31 nothing was invented: no new capability, role, group or state', () => {
  // §2 and §39 rule 1-3. The page's vocabulary must still come from the gateway.
  assert.doesNotMatch(body, /['"](?:admin|superadmin|owner|editor)['"]/, 'a role name was hardcoded');
  assert.match(
    body,
    /catalog\?\.capabilities/,
    'the capability list must still come from the catalog, not from a local array',
  );
  // Allow / Deny / Inherit must not appear as a three-state model the backend lacks.
  assert.doesNotMatch(body, /['"]inherit['"]/i);
  assert.doesNotMatch(body, /\btri-?state\b/i);
});

// ── §5/§6/§19/§20 the four zones and the two-column workspace ──────────────────────

// §5's "change state" is GONE, deliberately. §13/§33 replaced the staged Save workflow with
// per-toggle persistence, so there is no unsaved state to report and a header that still claimed
// "Unsaved changes" would be asserting a property the page does not have. There is deliberately no
// test for it: the invariant is that the stale indicator does not come back, which the contract
// suite enforces by forbidding Save outright.

test('§6 the subject is a dedicated, persistent card', () => {
  assert.match(body, /perm-workspace/, 'the workspace container is missing');
  assert.match(body, /perm-context/, 'the sticky subject column is missing');
  assert.match(body, /perm-context__sticky/, 'the subject column must stay visible while the list scrolls');
});

test('§19 the context column is ACTUALLY sticky, not merely named sticky', () => {
  // This assertion is separate from the one above because the one above passed with the column
  // set to `position: static` — it only checks that the class is used in the markup, and a
  // mutation-proven run caught exactly that. §19's requirement ("must always know whose
  // permissions am I editing") is a property of the STYLESHEET, so it has to be asserted there.
  //
  // The narrow-screen block legitimately unpins it (§21), so this checks the desktop rule: a
  // `position: sticky` on `.perm-context` outside any @media block.
  const desktop = css.replace(/@media[^{]*\{[\s\S]*?\n\}/g, '');
  assert.match(
    desktop,
    /\.perm-context\s*\{[^}]*position:\s*sticky/,
    '.perm-context must be sticky on desktop: §19 requires the subject to stay visible while the ' +
      'permission list scrolls',
  );
  // align-self is load-bearing for a sticky grid item — without it the item stretches to the row
  // height and `sticky` has no room to move. Asserted because a grid fix that drops it looks
  // correct in a screenshot until the page is actually scrolled.
  assert.match(
    css,
    /\.perm-workspace\s*\{[^}]*align-items:\s*start/,
    'the grid needs align-items: start or the sticky column cannot stick',
  );
});

test('§8 the capability list is the primary workspace, not a narrow column', () => {
  assert.match(body, /perm-main/, 'the main workspace column is missing');
});

// ── §13 grouping must come from the catalog, never from an invented taxonomy ──────

test('§13 capabilities are grouped by the catalog\'s own module field', () => {
  // §13 says plainly: do not invent capability categories. The gateway ships `module` and
  // `modules` (limitation L7), so the grouping is data. A local grouping object would be a
  // fabricated taxonomy, which is the one thing this section forbids.
  // The grouping itself is pure logic and now lives in permissions-view.ts; the page supplies the
  // catalog. Asserting the definition here and the use below is what keeps both halves honest — a
  // helper nobody calls passes a definition-only check, and a page that reimplements the grouping
  // passes a use-only one.
  assert.match(view, /c\.module/, 'capabilities must be grouped by the catalog module');
  assert.match(body, /capsByModuleFor\(/,
    'the group detail must use the shared grouping helper rather than one of its own');
  assert.match(body, /catalog\?\.modules/, 'the module ORDER must come from the catalog');
  assert.doesNotMatch(body, /Administrative['"]\s*:|['"]Engineering['"]\s*:|['"]Execution['"]\s*:/);
});

test('§13 an ungrouped capability is collected, not dropped', () => {
  // The OLD page bucketed capabilities by module and needed a fallback key for the ones the
  // gateway reported without one. The editor instead shows ONE module at a time, so the question
  // changed: a capability whose module is not in `catalog.modules` must still be reachable, not
  // silently vanish — a row that disappears is indistinguishable from a stale catalog.
  assert.match(view, /c\.module === m/, "capabilities are selected by the catalog's module field");
  // So the catalog's own module list must be the source of the choices.
  assert.match(body, /catalog\?\.modules/, 'the module list must come from the catalog');
  assert.doesNotMatch(body, /Administrative['"]\s*:|['"]Engineering['"]\s*:|['"]Execution['"]\s*:/,
    '§13: no invented module taxonomy');
  // A capability outside every listed module is collected under a neutral bucket, never given a
  // category name the product does not have.
  assert.match(body, /moduleListFor\(/, 'a module list that collects unlisted modules must exist');
  assert.match(view, /!order\.includes\(c\.module\)/,
    'a module missing from catalog.modules must be appended, not dropped');
});

// ── §14 search is client-side presentation over loaded data ────────────────────────

// §14's capability FILTER IS GONE, by explicit decision: search is not part of this page. The
// module dropdown replaced it, and the list is 4-6 rows per module rather than 68. There is no
// test that a filter exists, and §25 of the contract suite asserts none does.

// ── §27 loading / error / saving must survive ─────────────────────────────────────

test('§27 loading, error and saving states all still exist', () => {
  assert.match(body, /Loading the permission catalog/, 'the loading state is gone');
  assert.match(body, /Could not load the permission catalog/, 'the catalog-failed state is gone');
  assert.match(body, /role="alert"/, 'the error surface must stay an alert');
  assert.match(body, /role="status"/, 'the saved confirmation must stay a status region');
  // §27 "do not permit accidental duplicate submissions".
  assert.match(body, /disabled=\{busy \|\|[^}]*\}/, 'a submit control must be disabled while busy');
});

// ── §28 empty states describe real absence, never fiction ──────────────────────────

test('§28 empty states describe the actual absence', () => {
  // The specific COPY changed with the redesign, so it is asserted as a pattern rather than as one
  // literal string — but the rule behind it did not: every empty state names what is actually
  // empty. The old page's "No groups yet" became the contract's three distinct states, and the
  // point is that each one is a real absence rather than a generic placeholder.
  assert.match(body, /No permission groups yet/, 'the no-groups state must name what is empty');
  assert.match(body, /No permission groups assigned/, 'the no-membership state must be distinct');
  assert.doesNotMatch(body, /analytics|health score|security score|KPI/i, '§29 forbids vanity metrics');
});

// ── the stylesheet the layout depends on ──────────────────────────────────────────

test('every workspace class the page uses is defined by the stylesheet', () => {
  // The /admin/users header records the incident this prevents: six class names that exist in no
  // stylesheet produced an unstyled page, and no build reported it.
  // Split every className on whitespace and KEEP ONLY the perm- ones. An earlier version matched
  // the substring `perm-` inside a class string and took the whole string, so `className="page
  // perm-page__scroll"` contributed a phantom `page` that the sheet never had to define -- it
  // failed on a correct file. The filter is on individual names for exactly that reason: a
  // multi-class attribute is normal, and only the perm- names are this sheet's responsibility.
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

test('the layout is a two-column grid that collapses', () => {
  assert.match(css, /\.perm-workspace\s*\{[^}]*display:\s*grid/, 'the workspace must be a grid');
  assert.match(css, /grid-template-columns:[^;]*minmax/, 'the columns must be fluid, not fixed pixels');
  assert.match(css, /@media[^{]*\{[^}]*\.perm-workspace/, 'the two columns must collapse on narrow screens');
  // §21 order on narrow screens: context, then the group list and inspection.
  const order = [...css.matchAll(/@media[^{]*\{([\s\S]*?)\n\}/g)]
    .map((m) => m[1])
    .find((b) => /\.perm-workspace/.test(b));
  assert.ok(order, 'no narrow-screen block found');
  // Both cells must be addressed in the narrow-screen block. Their ORDER in the stylesheet is not
  // asserted: inside a single-column grid a child occupies the only track regardless of which
  // declaration names it, so source order in the media query carries no meaning and asserting it
  // would fail a correct file for a cosmetic difference.
  assert.match(order, /\.perm-context/, 'the collapse must address the context column');
  assert.match(order, /\.perm-main/, 'the collapse must address the main column');
  // And the collapse must genuinely be one column, not two narrower ones.
  assert.match(order, /grid-template-columns:\s*minmax\(0,\s*1fr\)/,
    'the narrow layout must collapse to a single column');
});

test('§26 every capability control keeps a label bound to its input', () => {
  // A checkbox with no <label for> is invisible to a screen reader. The count of labels must equal
  // the count of inputs, and must not be satisfied vacuously — the vacuity guard is the part that
  // matters: an earlier version counted inputs with a template shape the redesign changed, found
  // zero, and failed for the right reason.
  //
  // Matched by COUNTING rather than by matching one literal id, because the id scheme is a
  // formatting choice and a test that pins it reports a formatting change as an accessibility
  // regression. Two earlier versions got this wrong instructively: the first required `for`
  // immediately after `<label`, so it matched old markup and reported ZERO labels; the second
  // allowed attributes in any position but still looked for `for`, failing the same way.
  const count = (re: RegExp) => [...body.matchAll(re)].length;
  // Matched across newlines: the input's attributes are spread over three lines, and a `[^>]*`
  // that cannot cross a newline reports zero inputs — which then fails the vacuity guard for the
  // wrong reason. `[\s\S]` is the difference between asserting a pairing and asserting nothing.
  const capLabels = count(/<label\b[^>]*htmlFor=\{id\}[\s\S]{0,120}?perm-switch/g);
  const capInputs = count(/<input\b[^>]*id=\{id\}[\s\S]{0,120}?type="checkbox"/g);
  assert.ok(capInputs > 0, 'no capability inputs found — the counts above would be vacuous');
  assert.equal(capLabels, capInputs, 'each capability input needs its own label');
  // Every checkbox on the page is reachable by a label, not just the capability switches.
  const allInputs = count(/<input\b[^>]*type="(?:checkbox|radio)"/g);
  const allLabels = count(/<label\b[^>]*htmlFor=/g);
  assert.ok(allLabels >= allInputs, `${allInputs} switches vs ${allLabels} bound labels`);
  // And the negative direction: a raw `for` would silently stop associating, so reject it.
  assert.doesNotMatch(body, /<label\b[^>]*\sfor=/, 'JSX labels must use htmlFor, not for');
});

test('§26 every interactive control in the workspace meets the 24px target minimum', () => {
  // A real browser audit measured 38 block-level targets under 24x24 on /admin/permissions, while
  // the same audit reported 0 on /harnesses and /admin/users. The unstyled checkbox inputs render
  // at the browser default 13px, so the most repetitive control in the workspace was in breach of
  // WCAG 2.2 SC 2.5.8.
  //
  // The switch is now drawn over a real checkbox, so the assertion moves to that input's own box:
  // `width`/`height` rather than `min-width`/`min-height`, because the input is absolutely
  // positioned at an explicit size and a `min-*` floor on an absolutely positioned box with a
  // fixed `width` would never bind. It is invisible (opacity 0) and sits OVER the visible track,
  // so a 24x24 box is the whole hit area — which is why the size is asserted on the input and not
  // on the label: a label-sized target would be the wrong element if the input ever moves.
  const input = /\.perm-switch__input\s*\{([^}]*)\}/.exec(css);
  assert.ok(input, 'no .perm-switch__input rule');
  const w = /(?:^|;)\s*width\s*:\s*(\d+(?:\.\d+)?)px/.exec(input[1]);
  const h = /(?:^|;)\s*height\s*:\s*(\d+(?:\.\d+)?)px/.exec(input[1]);
  assert.ok(w && h, 'the switch input must declare an explicit hit area');
  assert.ok(Number(w[1]) >= 24 && Number(h[1]) >= 24,
    `SC 2.5.8: the switch hit area must be >= 24x24, got ${w[1]}x${h[1]}`);
  // The visible switch must not intercept the click, or the two controls disagree about state.
  assert.match(css, /\.perm-switch__track\s*\{[^}]*pointer-events:\s*none/,
    'the drawn track must not swallow clicks meant for the input beneath it');
});

test('§8 the capability workspace must actually be reachable: it cannot overflow a clip', () => {
  // THE BUG THIS EXISTS FOR. A browser measurement found `main.v2-main` with scrollHeight 1188
  // and clientHeight 1000 -- so the scroller advanced only 188px -- while the last capability row
  // sat at y=2990. Twenty-two of thirty-four capabilities were BELOW an unreachable cutoff. The
  // page looked correct in every screenshot, because a screenshot cannot scroll.
  //
  // The cause is structural and worth stating, because it is invisible in this stylesheet: the app
  // shell uses an INNER scroller (`body { overflow: hidden }` + `main.v2-main { overflow-y: auto
  // }`), and every established v2 page opts into it with a `height: 100vh` root and a
  // `flex: 1; min-height: 0; overflow-y: auto` body (see .us-root/.us-body, .ak-root/.ak-body,
  // .hx-root/.hx-body). This page contributed neither, so its content stacked inside a main that
  // is only `min-height: 100vh`, and everything past one viewport was unreachable.
  //
  // So the assertion is not "the CSS has no max-height" -- my sheet never had one, and the page
  // still broke. It is that the workspace must JOIN the shell's scroller rather than relying on
  // the document, and it must leave room for the sticky apply bar so the last row is not trapped
  // underneath it.
  const root = /\.perm-page\s*\{([^}]*)\}/.exec(css);
  assert.ok(root, 'the page must declare a .perm-page root that opts into the shell scroller');
  const decls = root[1];
  // A root that scrolls with the shell: full viewport height, and it becomes a flex column so the
  // body below can take the remaining space and scroll on its own.
  assert.match(decls, /height\s*:\s*100vh|100dvh/,
    '.perm-page must be one viewport tall (the shell hides body overflow)');
  assert.match(decls, /display\s*:\s*flex/,
    '.perm-page must be a flex column so the workspace body can scroll independently');

  const scroll = /\.perm-page__scroll\s*\{([^}]*)\}/.exec(css);
  assert.ok(scroll, 'the workspace needs a scrolling body, the way the other v2 pages have one');
  assert.match(scroll[1], /overflow-y\s*:\s*auto/,
    '.perm-page__scroll must own the overflow, or the capabilities below the fold are unreachable');
  assert.match(scroll[1], /min-height\s*:\s*0/,
    'a flex child will not shrink below its content without min-height: 0, which reintroduces the clip');

  // The subtle one, and the reason this test needed two attempts. Giving the scroller `flex: 1;
  // min-height: 0; overflow-y: auto` is necessary and NOT sufficient: `.page` is a COLUMN flex
  // container, so `.perm-workspace` is itself a flex item, and a flex item shrinks by default.
  // The first fix produced a scroller that reported scrollHeight 1212 while its lowest descendant
  // sat at y=2991 — every assertion above still passed, because the scroller genuinely existed and
  // genuinely scrolled, it just had nothing to scroll to. Children must be told not to shrink.
  const kids = /\.perm-page__scroll\s*>\s*\*\s*\{([^}]*)\}/.exec(css);
  assert.ok(kids, "the scroller's children must be pinned, or they shrink and hide the list");
  assert.match(kids[1], /flex\s*:\s*none|flex-shrink\s*:\s*0/,
    'scroller children must not shrink, or the capabilities are clipped inside a working scroller');

  // The SAME trap, now for dialogs. An `overflow-y: auto` scroller CLIPS an absolutely positioned
  // child, so a modal declared `position: absolute` here opens and renders entirely outside the
  // visible area — the modal version of the unreachable row, and equally invisible to a
  // screenshot. The editor and the delete confirmation must therefore be viewport-fixed. (The
  // contract suite asserts the same rule; it is repeated here because this suite owns the scroller
  // whose clipping causes it, and a defect fixed in one place can be reintroduced in the other.)
  const modal = /\.perm-modal\s*\{([^}]*)\}/.exec(css);
  assert.ok(modal, 'no .perm-modal rule');
  assert.match(modal[1], /position\s*:\s*fixed/,
    'a modal inside an overflow-y:auto scroller is clipped by it; it must be viewport-fixed');
});

// ── Group rows: found by the browser, not by reading the stylesheet ───────────────────────
//
// All three of these came from measuring the rendered page, and all three were invisible in the
// source. `.perm-group` declared THREE columns for FOUR children, so the button landed in an
// implicit column and `minmax(0, 1fr)` resolved against the wrong child; `.perm-context__sticky`
// was a second scroller inside the page's own; and the capability detail span was squeezed to
// 0px. A stylesheet can look correct and render unusably, which is the argument for measuring.

test('the sticky context column is not a second scroll container', () => {
  // Measured at 1440x1000: the Groups card's bottom sat 111px BELOW this box's bottom edge --
  // the group list was cut off inside the pinned column while the page scrolled around it.
  const sticky = rule(css, '.perm-context__sticky');
  assert.ok(sticky, 'no .perm-context__sticky rule');
  assert.doesNotMatch(sticky, /overflow-y\s*:\s*(auto|scroll)/,
    'the sticky column must not scroll: position: sticky already pins it, and its own overflow ' +
    'clips the cards inside it (measured: the Groups card 111px below its clip edge)');
  assert.doesNotMatch(sticky, /max-height\s*:\s*calc\(/,
    'a viewport-derived max-height is what created the nested scroller in the first place');
});

test('every group-row child is placed in a named grid area', () => {
  // The original bug was a COUNT mismatch: three declared columns for FOUR children, so the last
  // one landed in an implicit column and `minmax(0, 1fr)` resolved against the wrong child. The
  // row now has two children in two explicit tracks, and the invariant is that the TRACK COUNT and
  // the CHILD COUNT agree — asserted both ways, because either half alone is satisfiable by the
  // defect this test exists for.
  const group = rule(css, '.perm-group');
  assert.ok(group, 'no .perm-group rule');
  const cols = /grid-template-columns\s*:\s*([^;]+);/.exec(group);
  assert.ok(cols, '.perm-group must declare its columns explicitly');
  const tracks = cols[1].split(/\s+(?![^\(]*\))/).filter(Boolean).length;
  assert.equal(tracks, 2,
    `.perm-group must declare one track per child (identity, users), saw ${tracks}: ` +
      'a mismatch puts the second child in an implicit column and squeezes the first to zero width');
  // Both children are placed by a named area rather than relying on source order.
  for (const area of ['identity', 'users']) {
    assert.match(css, new RegExp(`grid-area\\s*:\\s*${area}\\s*;`),
      `no rule assigns grid-area: ${area}`);
  }
  // The identity cell must be allowed to shrink; the old row gave the DETAIL a 1fr it could not
  // survive and it measured 0-21px wide. `minmax(0, ...)` is the fix and it must stay.
  assert.match(cols[1], /minmax\(0/,
    'the text-bearing track needs minmax(0, …) or long names measure zero width');
});

test('long content in a pinned column is clamped or scrollable, never clipped', () => {
  // Measured: the `administrators` group's capability detail wrapped to six lines and 89px, making
  // its row 157px against 83px for the others — one row nearly twice as tall for no reason an
  // operator could act on. That element is gone with the redesign (the group list is now name +
  // count + users), but the RULE is why the transfer lists carry an explicit `max-height`: an
  // unbounded list in a STICKY column that outgrows the viewport cannot be reached at all, because
  // the sticky positioning pins the column and the page cannot scroll to its overflow.
  const list = rule(css, '.perm-transfer__list');
  assert.match(list, /max-height/,
    "a pinned column's list must be bounded or it grows past the viewport and becomes unreachable");
  // And its overflow must be its OWN (scrollable) rather than hidden (clipped).
  assert.match(list, /overflow-y\s*:\s*(auto|scroll)/,
    'a bounded list must scroll rather than clip; `hidden` strands rows below the edge');
  assert.doesNotMatch(list, /overflow-y\s*:\s*hidden/,
    'clipping a list strands rows with no way to reach them');
});

// SC 2.5.8 for the GROUP LIST rows. The switch got the attention first (see the test above), but a
// browser audit on the finished page then measured EIGHT more block-level targets under 24px:
// `button:administrators(99x20)`, `button:editor(45x20)`, `button:(12)(42x20)`, `button:(3)(34x20)`.
// Those are the two buttons in each of the four group rows -- the name and the capability count --
// measured at 20px tall, four rows times two.
//
// 4 rows x 2 controls is exactly 8, which is why the audit reported 8 and not an arbitrary number.
// The cause is structural rather than accidental: both buttons are text-sized (`padding: 2px 4px`
// and `2px 8px` around an 11.5-13px line box), so their height is whatever the font happens to
// produce. Any font change re-breaks this silently, which is the argument for asserting it in
// source instead of leaving it to a screenshot.
test('\u00a726 the group list rows\u2019 name and count buttons meet the 24px target minimum', () => {
  // `min-height` rather than `height`: these are inline-block text buttons whose width must still
  // track their content (a 4-character group name and a 5-character count have very different
  // widths), so only the vertical axis can be floored. A fixed `height` would be right for the
  // square icon buttons and wrong here.
  for (const sel of ['.perm-group__name', '.perm-group__count']) {
    const decls = rule(css, sel);
    assert.ok(decls, `no ${sel} rule`);
    const mh = /(?:^|;)\s*min-height\s*:\s*(\d+(?:\.\d+)?)px/.exec(decls);
    assert.ok(mh, `${sel} declares no min-height, so its hit area is whatever the font renders`);
    assert.ok(Number(mh[1]) >= 24,
      `SC 2.5.8: ${sel} must be >= 24px tall, got ${mh[1]}px`);
  }
});

test('\u00a726 the group list rows declare an explicit target height, not just padding', () => {
  // Guards the fix above against regressing into the padding-only form. `padding: 2px 4px` around
  // a 13px line box yields 20px -- under the floor and dependent on the loaded font metrics, which
  // is exactly what the audit measured. Assert the padding is no longer the thing carrying the size.
  const name = rule(css, '.perm-group__name');
  const pad = /(?:^|;)\s*padding\s*:\s*(\d+(?:\.\d+)?)px/.exec(name);
  if (pad) {
    assert.ok(Number(pad[1]) < 4,
      `.perm-group__name vertical padding ${pad[1]}px plus a ~13px line box lands under 24px; `
      + 'the min-height above is what must carry the target, so padding must not re-inflate the '
      + 'row and break the grid alignment against the count badge');
  }
});
