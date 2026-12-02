import { notFound } from 'next/navigation';

// WORKPLANE (Phase 5, audit row 25 — REMOVE).
//
// A fifteen-line stub reading "Usage-based pricing. Details coming soon." with a "Get API key"
// button.
//
// Removed for a sharper reason than the other two stubs: this one makes a commercial promise.
// "Usage-based pricing" is a claim about how a customer will be charged, and Workplane has made no
// such commitment — a stub page that states one is worse than no page at all, because it can be
// read as published terms. 404 rather than delete, so the URL is honestly absent and the route
// stays available if pricing is ever genuinely published.
export default function Pricing() {
  notFound();
}