#!/usr/bin/env node
// Every browser-side gateway call must go through the BFF at /api/harness/*.
//
// WHY THIS GATE EXISTS. The BFF is not a convenience — it is the only hop that holds
// HARNESS_INTERNAL_KEY, and on a Workplane instance it is also what SIGNS the signed-in user onto
// the gateway. A page that calls `/v1/...` directly from the browser therefore does two wrong things
// at once: it hits the console's own origin (a 404), and it reaches the gateway with no identity
// (the box credential, so every person is the same person).
//
// Five such call sites shipped in Phase 4 and survived a green typecheck, a green production build
// and a green project test suite, because none of those renders a page. The endpoint path is
// syntactically valid TypeScript and the gateway does implement it — only the browser, which must go
// through the BFF, sees the failure.
//
// So this is a source gate for a rendering defect: the rule is not "does this endpoint exist", it is
// "does this path start where a browser is allowed to reach the gateway".
//
// Two spellings are checked because the first sweep for this bug only looked for quoted paths and
// reported the project-detail page clean — it uses template literals, so the real count was 8, not 5.

const fs = require('node:fs');
const path = require('node:path');

// __dirname is ui/scripts, so '..' is ui and '..','src' is ui/src. Getting this wrong is
// the same mistake test-nav-visibility.cjs made first (it pointed at ui/ instead of ui/src/)
// and it fails as ENOENT rather than as a false pass — which is the better of the two.
const SRC = path.join(__dirname, '..', 'src');
const PREFIX = '/api/harness';
// Paths that legitimately do not carry the prefix.
const ALLOWED = [
  // Concatenation: '/api/harness' + path is the prefix, spelled at runtime.
  { file: 'studio/traces/api.js', match: "harnessFetch('/api/harness' + path)", ok: true },
];

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) {
      // node_modules and build output cannot contain source call sites.
      if (['node_modules', '.next', 'dist', 'build', 'coverage'].includes(e.name)) continue;
      walk(p, out);
    } else if (/\.(ts|tsx|js|jsx)$/.test(e.name)) {
      out.push(p);
    }
  }
  return out;
}

const findings = [];
let scanned = 0;

for (const file of walk(SRC)) {
  const rel = path.relative(SRC, file);
  if (ALLOWED.some((a) => a.ok && rel.endsWith(a.file))) continue;
  const text = fs.readFileSync(file, 'utf8');
  scanned += 1;

  const lines = text.split('\n');
  lines.forEach((line, i) => {
    // Quoted:  harnessFetch('/v1/...')   and   fetch('/v1/...')
    // Backticked: harnessFetch(`/v1/...`)
    const m = line.match(/(?:harnessFetch|fetch)\(\s*([`'])\/v1\b/);
    if (!m) return;
    // A line may legitimately be the FIX itself, i.e. mention the bad form in a comment.
    const trimmed = line.trim();
    if (trimmed.startsWith('//') || trimmed.startsWith('*') || trimmed.startsWith('/*')) return;
    findings.push(`${rel}:${i + 1}  ${trimmed.slice(0, 100)}`);
  });
}

console.log(`scanned ${scanned} source file(s) under ui/src`);

if (findings.length) {
  console.error(`\nFAIL: ${findings.length} browser-side gateway call(s) bypass the BFF:`);
  for (const f of findings) console.error(`  ${f}`);
  console.error('\nEvery one of these 404s in the browser and reaches the gateway with no identity.');
  console.error("Fix: prefix with '/api/harness', or use the BFF route that already exists.");
  process.exit(1);
}

console.log('OK: every browser-side gateway call goes through /api/harness/*');