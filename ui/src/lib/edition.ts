// Which edition of the console this build is.
//
// This is the SAME console the hosted product runs — same components, same styles, same API
// client. It is not a fork or a reimplementation, because two consoles that drift are two
// products, and the whole point of open-core is that they are one.
//
// What differs self-hosted is only what a single box HAS. There is no accounts service, so there
// is no login; no billing service, so there are no credits; no marketplace and no analytics
// pipeline, so those surfaces have nothing behind them. Rather than delete that code (which is
// how a fork starts), this flag hides the surfaces whose backend isn't present. The routes still
// exist and still compile — they simply aren't reachable from the navigation.
//
// Set at build time so it can be tree-shaken and so a self-hosted image can never accidentally
// present a hosted-only surface.
export const SELF_HOSTED = process.env.NEXT_PUBLIC_HR_EDITION === 'selfhost';

/** The implicit single tenant of a self-hosted instance.
 *
 *  There is no login, but the gateway still scopes every record by org and member. Keeping real
 *  values (rather than empty ones) means the storage layout is identical to the hosted one, which
 *  is what makes promoting a harness to the cloud a copy rather than a translation. */
export const LOCAL_ORG = 'local';
export const LOCAL_MEMBER = 'local@localhost';

/** Sidebar entries a self-hosted box can actually serve. Everything else in the nav needs a
 *  service that isn't in the container.
 *
 *  WORKPLANE UI/UX Optimization (2026-11-28):
 *  - Removed: /integrations (no external integrations for self-hosted)
 *  - Added: /missions (A01/A02/A03 - mission monitoring)
 *  - Added: /qos (A07/A08/A11 - system health, admin-only via permission)
 *  - Added: /qos/capacity (A08/A11 - capacity planning, admin-only)
 *  - Added: /monetization (A10 - budget management, admin-only)
 *  - Kept: /activity (collaboration feed - who did what, when)
 *
 *  Integrations is NOT here because bring-your-own-key is handled differently in self-hosted.
 *  API Keys (/keys) is kept because the box mints and serves them itself. */
export const SELF_HOSTED_NAV = [
  // Core work surfaces (everyone)
  '/home',           // Personal command center - "what can I work on?"
  '/activity',       // Product event feed - "what's been happening?" (collaboration)
  '/projects',       // Work organization
  '/overview',       // Org-level trace window
  '/quickstart',     // First-time setup
  
  // Agent surfaces (everyone)
  '/kits',           // Starter kits
  '/harnesses',      // Agent management
  '/tasks',          // Transitional - workbench (will be folded into harnesses)
  '/plugins',        // Connected services
  '/environments',   // Runtime environments
  
  // Monitoring (everyone can see missions, admin-only for qos)
  '/missions',       // Mission monitoring (A01/A02/A03)
  '/qos',            // System health (permission-gated: view_system_health)
  '/qos/capacity',   // Capacity planning (permission-gated: admin)
  
  // Budget (admin-only via permission)
  '/monetization',   // Budget management (A10)
  
  // Admin surfaces (admin-only via permission)
  '/admin/users',
  '/admin/groups',
  
  // Keys (self-hosted mints its own)
  '/keys',
];

/** Orgs allowed to see platform-admin surfaces (global model routing).
 *
 *  Read from the environment, never hardcoded: an org id is an internal identifier, and a
 *  deployment that doesn't set this simply has no platform admins. The gateway enforces the
 *  same list server-side (HR_INTEGRATIONS_ADMIN_ORGS) — this only decides what is shown. */
export const PLATFORM_ADMIN_ORGS: string[] =
  (process.env.NEXT_PUBLIC_HR_PLATFORM_ADMIN_ORGS || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
