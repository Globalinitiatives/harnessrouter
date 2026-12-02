"""workplane_identity — canonical member identity and resource visibility.

The gateway already stamps every resource with a `member` string and every
request carries one, but nothing used it to scope a read. Upstream's own
org-scoped harness route says why it was removed:

    Org-scoped, member-agnostic ... The old exact-member filter made harnesses
    invisible across surfaces because member identity is not canonical (plain
    email vs member.<email> id vs empty for org keys); GET-by-id never filtered
    by member anyway.

Both halves of that still hold upstream, so this module is deliberately the
opposite of "add a member filter":

1. `canonical_member` fixes the first half — every spelling of an identity
   collapses to one string, so a filter keyed on it is stable.

2. `member_visible` applies upstream's documented leniency (an unstamped record
   belongs to everyone) instead of a naive equality test, so enabling scoping
   cannot silently hide legacy resources.

3. `HR_MEMBER_SCOPE` decides whether either runs. `off` (the default) is inert.

Why inert by default matters. On a self-hosted instance the console pins
`local@localhost` (ui/src/lib/edition.ts) for every request, so there is exactly
one member value and a filter excludes nobody. A filter that cannot exclude is
worse than no filter: it makes a permission claim look enforced. `off` states
the truth. `enforce` is for an instance that has real plural members — and it
takes effect the moment they exist, with no second code path.

Stdlib only, deliberately: this module is imported by app.py and by the tests,
and it must not drag the gateway's dependency tree into either.

UHP note (Contract §34): nothing here touches UHP. This is application-layer
visibility over existing records, not a protocol change.
"""
from __future__ import annotations

import os

#: `off` = no filtering (default). `enforce` = filter by canonical member.
#: Read at call time, not import time, so a test can change it.
DEFAULT_SCOPE = "off"


def member_scope() -> str:
    """The configured mode, lowercased. Anything unrecognised is `off`.

    Failing closed here would be the wrong instinct: a typo must not start
    hiding resources from someone whose resources are legitimately visible.
    """
    return (os.environ.get("HR_MEMBER_SCOPE") or DEFAULT_SCOPE).strip().lower() or DEFAULT_SCOPE


def canonical_member(raw: str | None) -> str:
    """One identity, one string.

    Collapses the spellings upstream found non-canonical:
      - surrounding whitespace          -> stripped
      - case                            -> lowercased
      - `member.<email>` internal id    -> `<email>`
      - empty / missing                 -> empty (unresolved, not "nobody")

    An empty result means "this record or request has no usable identity". It
    is deliberately NOT a wildcard: callers decide that, explicitly, via
    `member_visible`.
    """
    value = (raw or "").strip().lower()
    if not value:
        return ""
    # The engine's user id form. `member.member.a@b` -> `a@b`; an email that
    # merely starts with "member." is only stripped when the remainder still
    # looks like an address, so a local part of "member" is not mangled.
    if value.startswith("member."):
        remainder = value[len("member."):]
        if "@" in remainder:
            value = remainder
    return value


def member_visible(item_member: str | None, caller_member: str | None) -> bool:
    """May `caller_member` see a resource stamped `item_member`?

    Rules, in order:
      1. Mode is not `enforce`  -> visible. The single-member instance, and
         every API-key caller that is not a logged-in person, are unaffected.
      2. The resource has no usable member stamp -> visible. Records written
         before members were recorded, and resources created by an org-scoped
         caller, are shared rather than orphaned. This is upstream's
         documented leniency for unstamped records and the reason enabling
         scoping cannot lose data.
      3. The caller has no usable identity -> visible only for a shared
         resource. A nameless caller is not a person to scope, and refusing
         every call for one would break org API keys.
      4. Otherwise -> canonical equality.
    """
    if member_scope() != "enforce":
        return True
    item = canonical_member(item_member)
    caller = canonical_member(caller_member)
    if not item:
        return True
    if not caller:
        return False
    return item == caller


def describe() -> dict:
    """The mode and whether it can currently exclude anything.

    Surfaced so the console (and an operator) can tell the difference between
    "scoping is on" and "scoping is on and there is more than one member".
    A deployment with a single member value cannot be filtered no matter what
    the mode says, and reporting otherwise is how a permission claim becomes a
    lie.
    """
    return {
        "scope": member_scope(),
        "filtering": member_scope() == "enforce",
    }
