// Every nav entry a Workplane page adds must be in SELF_HOSTED_NAV, or the console silently drops
// it. Phase 5 found four such entries: /admin/users, /home, /projects and /activity all built,
// typechecked and were reachable by URL, and none of them could be reached from the navigation —
// because Shell filters by EXACT href membership in that list.
//
// This is a source-reading test on purpose. The failure it guards against is invisible to the
// compiler, the bundler and every runtime gate: the page exists, the route works, and the link is
// gone. Only comparing the two source lists catches it.
const fs = require('fs');
const path = require('path');

// scripts/ lives directly under ui/, and the source tree is ui/src — so this is ../src, not ../.
const SRC = path.join(__dirname, '..', 'src');
const read = (p) => fs.readFileSync(path.join(SRC, p), 'utf8');

let failures = 0;
const check = (name, ok, detail) => {
  if (ok) {
    console.log(`  ok   ${name}`);
  } else {
    failures += 1;
    console.log(`  FAIL ${name}${detail ? ` — ${detail}` : ''}`);
  }
};

const edition = read('lib/edition.ts');
const shell = read('components/revamp/Shell.tsx');

// The allow-list, as the module actually declares it.
const listMatch = edition.match(/SELF_HOSTED_NAV\s*=\s*\[([\s\S]*?)\]/);
check('SELF_HOSTED_NAV is declared', !!listMatch);
const allowed = new Set((listMatch ? listMatch[1] : '').match(/'([^']+)'/g)?.map((s) => s.slice(1, -1)) || []);

// Shell really does filter by membership — if upstream ever changes that, this file is obsolete
// and should be deleted rather than quietly passing.
check(
  'Shell still filters nav by SELF_HOSTED_NAV membership',
  /SELF_HOSTED_NAV\.includes\(/.test(shell),
  'the filter this test depends on is gone; re-check how nav visibility works',
);

// Every href the Shell declares, with its label.
const entries = [...shell.matchAll(/\{ href: '(\/[^']*)'[^\n]*?label: '([^']*)'/g)]
  .map((m) => ({ href: m[1], label: m[2] }));
check('nav entries were found', entries.length > 0, `found ${entries.length}`);

// The defect: a nav entry missing from the allow-list is invisible on self-host.
for (const e of entries) {
  check(`self-host shows ${e.href} (${e.label})`, allowed.has(e.href), 'not in SELF_HOSTED_NAV');
}

// The Workplane surfaces that motivated this file. Named explicitly so deleting a page or
// renaming a route fails here rather than quietly dropping a product surface.
// They all live in the (app) route group, so the page path is app/(app)/<route>/page.tsx.
const pageAt = (route) => {
  const rel = route.replace(/^\//, '');
  return [path.join(SRC, 'app', rel, 'page.tsx'),
          path.join(SRC, 'app', '(app)', rel, 'page.tsx')].some(fs.existsSync);
};
for (const p of ['/home', '/projects', '/activity', '/admin/users']) {
  check(`Workplane surface ${p} is allowed`, allowed.has(p));
  check(`Workplane page ${p} exists`, pageAt(p), 'neither app/ nor app/(app)/ has this page');
}

// A route the nav points at must resolve to a real page, so a rename cannot leave a dead link.
for (const e of entries) {
  if (e.href.includes('[')) continue;
  check(`${e.href} resolves to a page`, pageAt(e.href));
}

console.log(failures === 0 ? '\nnav visibility: OK' : `\nnav visibility: ${failures} FAILURE(S)`);
process.exit(failures === 0 ? 0 : 1);
