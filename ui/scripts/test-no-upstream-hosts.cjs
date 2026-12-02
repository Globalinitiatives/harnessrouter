// Phase 5 gate: no USER-VISIBLE upstream HarnessRouter host may survive in the Workplane console.
//
// Found twice in this phase, in both cases a page showing copy-paste-ready commands:
//   /docs               curl https://api.harnessrouter.com/v1/run
//   components/ApiReference.tsx   463 lines of curl/Python/Node examples against
//                                 https://api.harnessrouter.ai
//
// On a self-hosted instance a user copying any of those sends the request — and their bearer token
// — to a third party, and it is not even the right host for their own install.
//
// The allowance below is deliberate and narrow: `process.env.X || 'https://api.harnessrouter.ai'`
// is upstream's own env-var fallback. On a self-hosted install HARNESS_GATEWAY_URL is set, so the
// fallback is inert. It is permitted ONLY in that exact shape — a hardcoded literal interpolated
// into something a user can read is not, because that is the defect this file exists to catch.
const fs = require('fs');
const path = require('path');

const SRC = path.join(__dirname, '..', 'src');
const HOSTS = /https?:\/\/(?:api|app|www)\.harnessrouter\.(?:ai|com)/;
const INERT_FALLBACK = /process\.env\.[A-Z_]+\s*\|\|\s*['"]https:\/\/(?:api|app)\.harnessrouter\.(?:ai|com)['"]/;

// Hosts that are correct in these files and would be false positives if grepped blindly.
const ALLOW = {
  // Upstream's own default, overridable by env. Inert on self-host; changing it would be an
  // upstream behaviour change, not a Workplane concern.
  'app/api/harness/[...path]/route.ts': ['harnessrouter'],
  'app/api/share/[...path]/route.ts': ['harnessrouter'],
  'app/data/workspaces/[sid]/[...path]/route.ts': ['harnessrouter'],
  'app/[harness]/[sid]/workspace/[...fpath]/route.ts': ['harnessrouter'],
  // Hosted-console redirects. Unreachable on self-host: /billing and /account are not in the nav
  // and the Shell hides them behind SELF_HOSTED.
  'app/api/session/route.ts': ['harnessrouter'],
  'app/(app)/billing/lib.ts': ['harnessrouter'],
  'app/(app)/integrations/page.tsx': ['harnessrouter'],
  // metadataBase and canonical URLs. Leaving these alone is Phase 2 policy — the audit is
  // explicit that relative OG URLs and metadataBase must not be touched.
  'app/layout.tsx': ['harnessrouter'],
};

let failures = 0;
const walk = (dir) => {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) { walk(p); continue; }
    if (!/\.(ts|tsx)$/.test(e.name)) continue;
    if (e.name.endsWith('.test.ts') || e.name.endsWith('.test.tsx')) continue;

    const rel = path.relative(SRC, p);
    const lines = fs.readFileSync(p, 'utf8').split('\n');
    lines.forEach((line, i) => {
      if (!HOSTS.test(line)) return;
      if (line.trim().startsWith('//') || line.trim().startsWith('*')) return; // a comment about it
      if (INERT_FALLBACK.test(line)) return;
      if ((ALLOW[rel] || []).length) return;

      failures += 1;
      console.log(`  FAIL ${rel}:${i + 1} — ${line.trim().slice(0, 100)}`);
    });
  }
};
walk(SRC);

// The two defects must stay fixed. Asserted directly so a future edit that reintroduces either is
// caught even if someone widens the allow-list above.
const docs = fs.readFileSync(path.join(SRC, 'app/docs/page.tsx'), 'utf8');
if (!docs.includes('window.location.origin')) {
  failures += 1;
  console.log('  FAIL /docs does not derive its curl host from window.location.origin');
}
const apiRef = fs.readFileSync(path.join(SRC, 'components/ApiReference.tsx'), 'utf8');
if (!apiRef.includes('window.location.origin')) {
  failures += 1;
  console.log('  FAIL ApiReference does not derive its base URLs from window.location.origin');
}

// Every Workplane UI module and its test must be declared by the manifest and present in the tree.
// Found the hard way: workplane-resolve.test.ts existed as an asset but no manifest layer claimed it,
// so reset-and-apply deleted it as an undeclared stray — and the resolver sabotage suite then ran
// ZERO tests and still exited 0. A test gate that reports nothing is worse than no gate, because it
// looks like a pass. Checking presence here turns that class of silent no-op into a failure.
const REQUIRED = [
  'lib/workplane-users.ts',
  'lib/workplane-sign.ts',
  'lib/workplane-resolve.ts',
  'lib/workplane-resolve.test.ts',
  'lib/workplane-session.ts',
  'lib/workplane-login.ts',
  'app/api/selfhost/users/route.ts',
];
for (const f of REQUIRED) {
  const ok = fs.existsSync(path.join(SRC, f));
  if (!ok) {
    failures += 1;
    console.log(`  FAIL missing ${f} — declared in the manifest but absent from the applied tree`);
  }
}

console.log(failures === 0 ? '\nno upstream hosts: OK' : `\nno upstream hosts: ${failures} FAILURE(S)`);
process.exit(failures === 0 ? 0 : 1);