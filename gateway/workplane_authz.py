"""workplane_authz — the bridge between a gateway principal and a Workplane user.

Phase 3 requires authorization enforced at the server (§27, §57) answering
five questions about a resource:

    Can this user see / run / edit / delete / administer this resource?

`workplane_users` answers those from a user and a role. This module answers the
part a role table cannot: **who is this caller?**

## Why a separate signed header, and not the login JWT

Upstream's `_verify_login_jwt` verifies with `AUTH_JWT_SECRET`, which nothing in
the self-hosted image ever sets — the gateway only reads it at app.py:7719, and
it is absent from `docker/entrypoint.sh`. So on self-host every JWT verify
returns None and `HR_IDENTITY_MODE` defaults to `off`: the gateway trusts the
`x-harness-org` / `x-harness-member` headers and nothing else. Wiring Workplane
into that path would mean changing upstream's identity mode, which also governs
the hosted deployment, and minting a token nothing upstream can verify.

So the console signs a small token of its own and sends it as
`x-workplane-user`. The signature is an HMAC over the canonical user id keyed by
the same secret the console already holds server-side (`HARNESS_INTERNAL_KEY`,
injected by the entrypoint and never present in the browser). The gateway
verifies it and only then resolves a role.

Consequences worth stating plainly:

  - **A caller with no header is not a user.** API keys, the engine executor,
    cloud upload and every sweep keep upstream's exact behaviour. §15's
    "do not expose every agent to every user" is about users, not about a
    credential the operator minted.
  - **A forged header fails closed.** The signature is checked before the id is
    read, and an unknown-but-valid id resolves to no user, which denies.
  - **Nothing upstream changes.** No upstream route contract, no identity mode,
    no UHP surface (§34).

`HR_WORKPLANE_USERS` (default `off`) is the one switch. Off, every route behaves
exactly as it did before Phase 3, so the phase is revertible by removing an
environment variable rather than by a revert.
"""
from __future__ import annotations

import hashlib
import hmac
import os

import workplane_users as _users

#: Token version, so a future change of shape is a version bump rather than an
#: ambiguous token that some old verifier happens to accept.
_TOKEN_VERSION = "wp1"

#: `off` (default) or `enforce`. Read at call time, never cached: changing it
#: must not require a restart, and a test must be able to flip it.
DEFAULT_MODE = "off"

#: Header carrying the signed-in user. Deliberately not `x-harness-*`: those
#: are upstream's, and claiming one would make this look like an identity-mode
#: change rather than an additive one.
USER_HEADER = "x-workplane-user"

_TRUTHY = ("1", "on", "true", "enforce", "enabled")


def mode() -> str:
    """The configured authorization mode. Anything unrecognised is `off`.

    Failing closed would be the wrong instinct, for the same reason as in
    `workplane_identity`: a typo that denied every legitimate user is a worse
    outcome than one that reports itself as inactive. `describe()` makes the
    effective mode visible in `/readyz`, so `off` is stated rather than silent.
    """
    raw = (os.environ.get("HR_WORKPLANE_USERS") or "").strip().lower()
    return "enforce" if raw in _TRUTHY else DEFAULT_MODE


def enabled() -> bool:
    return mode() == "enforce"


def secret() -> str:
    """Key material for the user header.

    `HARNESS_INTERNAL_KEY` is the right key for a structural reason rather than
    a convenient one: it is the credential the console and gateway already
    share, the entrypoint generates it per container, and it never leaves the
    server side. Empty means Workplane cannot verify anyone, so the header is
    ignored and every caller keeps upstream behaviour — never the inverse.
    """
    return os.environ.get("HARNESS_INTERNAL_KEY", "")


def sign(user_id: str) -> str:
    """Sign a canonical user id into a header value.

    Lives here rather than in the console because the test suite needs to
    produce valid tokens without the UI, and a second copy of this signing rule
    in TypeScript would be a second thing to remember to keep in step.
    """
    key = secret()
    uid = _users.canonical_user_id(user_id)
    if not key or not uid:
        return ""
    mac = hmac.new(key.encode("utf-8"), f"{_TOKEN_VERSION}.{uid}".encode("utf-8"),
                   hashlib.sha256).hexdigest()
    return f"{_TOKEN_VERSION}.{uid}.{mac}"


def verify(token: str | None) -> str:
    """The canonical user id a header value proves, or "".

    Empty means unproven. Every failure returns the same thing: a wrong
    signature, a malformed token, a missing secret and a disabled feature are
    indistinguishable to a caller, and none of them is a user.
    """
    if not enabled():
        return ""
    key = secret()
    if not key or not token:
        return ""
    # Split from the ENDS, not with token.split("."). A user id is an email, so it
    # contains dots of its own: `wp1.ada@example.com.<mac>` is five dot-parts,
    # and a naive three-part split rejects every real address — which fails
    # closed, so the symptom would be "sign-in works, nobody is ever a user".
    version, sep, rest = token.partition(".")
    if sep != ".":
        return ""
    uid, sep, mac = rest.rpartition(".")
    if not sep or not uid or not mac:
        return ""
    if version != _TOKEN_VERSION:
        return ""
    want = hmac.new(key.encode("utf-8"), f"{_TOKEN_VERSION}.{uid}".encode("utf-8"),
                    hashlib.sha256).hexdigest()
    # Constant-time: a signature is exactly the kind of secret whose comparison
    # must not leak how much of it was right.
    if not hmac.compare_digest(mac, want):
        return ""
    return _users.canonical_user_id(uid)


def _store():
    return _users.UserStore()


def user_for_request(request) -> "_users.User | None":
    """The user a request speaks for, or None.

    None is the answer for every caller that is not a signed-in person with an
    active user record: an API key, a service call, a calibration credential, a
    missing or forged header, or a valid header naming someone who no longer
    exists or has been disabled. No caller may treat None as an administrator.
    """
    if not enabled():
        return None
    # The ONLY identity this function will accept is a signature it verified
    # itself. There is deliberately no fallback to x-harness-member or any other
    # header: those arrive from the browser, so a fallback there would let
    # anyone assert any identity by setting a request header, which is the exact
    # escalation §57 exists to prevent. `Denied` below is why the only two
    # outcomes are "a user we verified" and "not a user".
    uid = verify(request.headers.get(USER_HEADER))
    if not uid:
        return None
    user = _store().get(uid)
    if user is None or not user.active:
        return None
    return user


def can(request, permission: str, *, resource_owner: str | None = None,
        shared: bool = False, kind: str | None = None,
        resource_id: str | None = None) -> bool:
    """May this request's user do `permission` on the resource owned by `resource_owner`?

    `shared=True` says the resource is deliberately published to the org, the one
    non-ownership route to view/run. It is passed by the caller rather than inferred
    here, because only the route knows whether sharing is on for that record.

    `kind` and `resource_id` name the GRANT NAMESPACE and the record within it, so a
    direct or group grant can be consulted for this specific resource. They are optional
    and default to None, which is correct for instance-scoped permissions and for callers
    that genuinely do not know which record they are talking about -- an unknown target
    consults instance grants only, and ownership then decides the rest.

    WHY this module consults the grant store at all: it is the one function every gate
    passes through. Until now it answered from the ROLE table alone via
    `workplane_users.can`, so a grant an administrator had carefully configured through
    /admin/permissions had no effect on any real route: the permission API could see the
    grant, and the resource it was meant to open stayed shut. That is the same
    list-disagrees-with-read failure as elsewhere in this file, one level down -- two
    sources of truth, and the one the user touches being the one that did nothing.

    Two callers are not people and are not gated as people:
      * service-to-service (internal key, no session) — §15;
      * an API key, which has no user header at all and is an operator-minted credential.

    An unrecognized caller with no user header is therefore permitted exactly as it was
    before Phase 3, which is the conservative direction for a feature that is OFF by
    default: the enforcement it adds is on the paths a signed-in person uses.

    When Workplane is off this is True for every caller, which is precisely upstream's
    behaviour and precisely why `off` must not be described as "enforced" anywhere.
    """
    if not enabled():
        return True

    claimed = (request.headers.get(USER_HEADER) or "").strip()
    user = user_for_request(request)
    if user is None:
        if claimed:
            # A Workplane identity was CLAIMED and did not verify: bad signature, unknown
            # user, or a disabled account. This is the fail-open direction and the one that
            # matters. Refuse it: the caller proved it is not a signed-in user, so it does not
            # get the courtesy given to callers that never claimed to be one.
            #
            # The first draft returned True here, reasoning that "no verified user is
            # upstream behaviour". That is wrong in a way the unit tests could not see: a
            # forger sets the header to garbage, gets None, and is waved through. Anonymous
            # callers and liars are not the same case and must not share an answer.
            return False
        # No claim at all: a service call, an API key, or a plain BFF request. Upstream
        # behaviour, deliberately — see the docstring.
        return True
    # The grant store owns AUTHORIZATION; workplane_users owns IDENTITY and ownership.
    # Falling back to the role table when no grant store is configured keeps a stock
    # instance working, and a grant store that cannot be read falls closed inside
    # workplane_grants.can rather than here, so there is one place that decides.
    try:
        import workplane_grants as _grants
    except Exception:  # noqa: BLE001
        _grants = None
    if _grants is not None:
        return _grants.can(user, permission, resource_owner=resource_owner,
                           shared=shared, kind=kind, resource_id=resource_id)
    return _users.can(user, permission, resource_owner=resource_owner, shared=shared)


class Denied(Exception):
    """A caller that is not allowed to do something.

    Deliberately not FastAPI's HTTPException: this module is stdlib-only so it
    can be imported by app.py, by the unit tests, and by any future tooling
    without dragging in the gateway's dependency tree. app.py catches this and
    re-raises through `uhp_error`, so the wire answer is still the protocol's
    own `forbidden` error rather than a framework default.

    `forbidden` and not `not_found`: answering 404 would hide the resource's
    existence from someone who already holds a valid id for it, which is a
    different leak than the one being closed.
    """

    status = 403
    code = "forbidden"
    message = "You do not have permission to do that."

    def __init__(self, permission: str = "", detail: str | None = None):
        self.permission = permission
        super().__init__(detail or self.message)


def require(request, permission: str, *, resource_owner: str | None = None,
            shared: bool = False, kind: str | None = None,
            resource_id: str | None = None):
    """Return None if the caller may proceed, else raise `Denied`."""
    if can(request, permission, resource_owner=resource_owner, shared=shared,
           kind=kind, resource_id=resource_id):
        return None
    raise Denied(permission)


def describe() -> dict:
    """What an operator needs to tell "on" from "on and doing something".

    A deployment with one user, or with none at all, cannot express any
    difference between the two modes. Reporting the counts is what keeps a
    permission claim from being a claim with nothing behind it.
    """
    out: dict = {"mode": mode(), "enforced": enabled()}
    if not enabled():
        return out
    out["signing"] = bool(secret())
    if not out["signing"]:
        # Worth surfacing loudly: the header cannot be verified, so no request
        # will ever be gated, and an operator who believes otherwise is wrong.
        out["warning"] = "HARNESS_INTERNAL_KEY is empty; no user can be verified"
        return out
    try:
        store = _store()
        users = store.list_users()
        out.update({
            "users": len(users),
            "active": sum(1 for u in users if u.active),
            "admins": len(store.admins()),
        })
    except Exception:  # noqa: BLE001 — a describe must never raise into a probe
        out["error"] = "the user store could not be read"
    return out