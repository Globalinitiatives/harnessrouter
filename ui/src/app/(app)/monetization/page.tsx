import { notFound } from 'next/navigation';

// WORKPLANE (Phase 5, audit row 21 — REMOVE).
//
// Unlinked upstream stub: Overview / Products & pricing / Customers & access / Payouts, all of it
// Stripe Connect copy for a payments service Workplane has no relationship with. Nothing was ever
// behind it — the numbers were explicitly "not connected" states — so no capability is lost.
//
// 404 rather than delete. The route is in upstream's history, and deleting a page answers a stale
// bookmark exactly the same way a page that never existed would, but notFound() is explicit about
// what happened and renders the real 404 page rather than an empty body. The route stays in the
// tree, so if a billing service is ever added later this is an obvious place to reinstate.
export default function Monetization() {
  notFound();
}