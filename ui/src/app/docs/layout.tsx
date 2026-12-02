// The /docs page became a client component in Phase 5 so it can read window.location.origin and
// build its curl example against this instance instead of upstream's hosted API. A 'use client'
// page may not export `metadata`, so the title lives here.
//
// This exists only because of that change — before it, /docs was a server component and carried
// its own `export const metadata`.
export const metadata = { title: 'Docs' };

export default function DocsLayout({ children }: { children: React.ReactNode }) {
  return children;
}