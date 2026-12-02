import { notFound } from 'next/navigation';

// WORKPLANE (Phase 5, audit row 22 — REMOVE).
//
// Unlinked nine-line "Coming soon" stub: one line of copy under a Marketplace heading.
//
// 404 rather than delete, for the same reason as /monetization. An unlinked page that still
// answers is worse than one that is honestly absent — a reachable "Coming soon" reads as a feature
// Workplane promised and has not built, which is exactly the impression a stub should not leave on
// a customer instance.
export default function Marketplace() {
  notFound();
}