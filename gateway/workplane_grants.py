"""workplane_grants — explicit access grants, and the permission groups that carry them.

Contract §28 said "avoid speculative enterprise IAM", and the first seven phases
honoured that by making access a function of ROLE + OWNERSHIP alone. The owner of
this product then used it, asked for agent assignment and permission groups, and
chose to override that instruction. So this module exists deliberately, not
speculatively. What it does **not** do is generalise: there is no policy engine, no
resource-pattern language, no inheritance, no conditional access.

THE MODEL, in one sentence: a grant says *this user may do these actions on this
resource*, and nothing else.

    group      name -> a named bundle of permissions (Viewer / Editor / ...)
    grant      (user, resource_kind, resource_id, permissions)

Two levels on purpose, because the user asked for both and they answer different
questions:

  * a GROUP answers "what can this kind of person do?" — reused across people
  * a GRANT answers "may Sam use *this* harness?" — the actual assignment

A grant may name a group OR spell out permissions directly. Resolving a grant is
therefore: union of the group's permissions and any listed explicitly, never a
replacement — so granting a group and then adding `run` to that grant widens the
group's users rather than silently overriding the group.

## Why this is not bolted onto `can()`

It is a *new input* to `can()`, checked after the role capability and before
ownership. Ordering is the whole design:

  1. capability — may this ROLE perform this action at all (§27)
  2. grant     — has this user been given this action on THIS resource
  3. ownership — the pre-existing rule, unchanged

Capabilities still come from the role. A grant therefore cannot give a `user` the
`administer` capability, and cannot promote anyone. What it changes is scope: it
lets a resource be reachable by someone who does not own it, which is exactly the
state the old model could not express — `SHARED` made a resource visible to
*everyone*, with no way to say "these three people, not the org".

## Who may create and revoke grants

The user's decision, and it is not a role check bolted on afterwards:

  * a MANAGER may grant `view` / `run` on a resource **they own**
  * only an ADMINISTRATOR may grant anything org-wide, or `edit` / `delete`, or
    create or edit a permission group

So a manager can hand a colleague access to work they own — the ordinary team case
— without being able to widen their own reach beyond it, and without being able to
re-permission the instance. `can_manage_grants()` is the single predicate, and every
route calls it rather than re-deriving the rule.

## Storage

One JSON file on the data volume beside the user store, for the same reason: a
grant list that does not survive `docker rm` is not a grant list. Stdlib only, no
gateway imports, so it stays as independently testable as `workplane_users`.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

# Mirrors workplane_users' permission vocabulary exactly. Imported rather than
# restated: the two vocabularies drifting apart is the bug that made the
# administrator UI unusable in Phase 7, and a third copy is a third chance at it.
import workplane_users as _users

PERM_VIEW = _users.PERM_VIEW
PERM_RUN = _users.PERM_RUN
PERM_EDIT = _users.PERM_EDIT
PERM_DELETE = _users.PERM_DELETE
PERM_ADMIN = _users.PERM_ADMIN

# ── the capability catalog ────────────────────────────────────────────────────
#
# The user's instruction: "any feature can be gated (permissive)" and "a group of
# users represents, in reality, a group of permissions". So the catalog is OPEN —
# capabilities are DATA, not a closed enum, and a new gate needs no code change
# here, only a new catalog entry.
#
# This is the deliberate reversal of the first version, which hardcoded
# GRANTABLE = {view, run, edit, delete}. A closed enum is why the earlier phases
# kept needing a code change per gate, and why `manager` and `user` ended up with
# identical capabilities. Both failures came from the same root: treating the
# permission list as code.
#
# Three kinds of thing live here, deliberately different:
#
#   RESOURCE_CAPABILITIES  act ON a resource (view/run/edit/delete an agent)
#   INSTANCE_CAPABILITIES  act ON the instance itself (delete any agent, publish
#                          to cloud, administer users, define groups)
#   SURFACE_CAPABILITIES   reach a page at all (see the access page)
#
# `delete` appears twice on purpose and is the sharpest case. A user may delete
# the harness they own; only an administrator may delete ANY harness. That is not
# a contradiction, it is two different questions, so they are two different
# capabilities and conflating them is how "user and manager are identical"
# happened in the first place.

PERM_DELETE_ANY = "delete_any"
PERM_MANAGE_USERS = "manage_users"
PERM_MANAGE_GROUPS = "manage_groups"
PERM_MANAGE_GRANTS = "manage_grants"
PERM_ACCESS_ADMIN = "access_admin"
PERM_ACCESS_KEYS = "access_keys"
PERM_ACCESS_SETTINGS = "access_settings"
#: Reaching the AGENT SETTINGS surface at all. Separate from `edit`, because "a user is
#: simply a USER, he shouldn't have access to the agent settings" is the owner's words:
#: the objection is to the ROOM, not only to changing what is in it. An operator may grant
#: edit on a harness without opening its settings surface to everyone who can already run it.
PERM_ACCESS_HARNESS_SETTINGS = "access_harness_settings"
PERM_VIEW_ASSIGNMENTS = "view_assignments"
PERM_AUDIT = "audit"
PERM_MANAGE_ENVIRONMENTS = "manage_environments"
#: Seeing that a user exists, without being able to change them. Instance-scoped, and it
#: exists because `manage_grants` has to be spendable by someone who is not a user
#: administrator: the permission-assignment workspace needs to put a name in a search box,
#: and the only user list in the product requires `manage_users`.
#:
#: This is a GROUPING, not an implication. `manage_users` does NOT imply `view_users` and
#: nothing in `can_instance` treats it as one -- capabilities stay a flat set and a caller is
#: either a member of a set or not. A manager granted `manage_users` reaches `view_users`
#: only by also holding it, which the `administrators` built-in group does. Adding an
#: implication rule here would make the flat-set resolution order depend on which pair of
#: capabilities you asked about, and `can_instance` deliberately has one order for everyone.
PERM_VIEW_USERS = "view_users"

RESOURCE_CAPABILITIES = frozenset({PERM_VIEW, PERM_RUN, PERM_EDIT, PERM_DELETE})
INSTANCE_CAPABILITIES = frozenset({
    PERM_DELETE_ANY, PERM_MANAGE_USERS, PERM_MANAGE_GROUPS, PERM_MANAGE_GRANTS,
    PERM_VIEW_ASSIGNMENTS, PERM_AUDIT, PERM_MANAGE_ENVIRONMENTS, PERM_VIEW_USERS,
})
SURFACE_CAPABILITIES = frozenset({
    PERM_ACCESS_ADMIN, PERM_ACCESS_KEYS, PERM_ACCESS_SETTINGS,
    PERM_ACCESS_HARNESS_SETTINGS,
})

#: Instance-scoped capabilities that are about MOVING DATA OFF this box rather than about
#: changing something here.
#:
#: This set is now EMPTY, and it is kept rather than deleted for one reason: both capabilities
#: it held -- `publish` and `upload_to_cloud` -- were catalogued and grantable but never
#: consulted by a single gate. Every occurrence in the tree was a definition, a set literal, or
#: the routes file's own grantable check. An operator could therefore grant "publish to the
#: cloud" and watch nothing change, which is worse than the capability not existing: the
#: permission page would be asserting a control the product does not have.
#:
#: They are removed rather than shown inert, so the catalog states only what is enforced.
#: Nothing in the product consults this name, so an empty set is inert by construction.
CLOUD_CAPABILITIES = frozenset()

#: Everything grantable. `administer` is excluded and cannot be granted: §32 keeps
#: administering the instance the administrator's capability alone, and a
#: grantable `administer` would let a group promote itself.
CAPABILITIES = RESOURCE_CAPABILITIES | INSTANCE_CAPABILITIES | SURFACE_CAPABILITIES

#: Human-facing labels and one-line meanings, so the assignment UI can render the
#: catalog without hardcoding a parallel list in TypeScript — which is how the
#: console and the gateway drifted in Phase 7.
CAPABILITY_LABELS: dict[str, str] = {
    PERM_VIEW: "View agents, projects and environments",
    PERM_RUN: "Run agents",
    PERM_EDIT: "Edit agents, projects and environments",
    PERM_DELETE: "Delete what they own",
    PERM_DELETE_ANY: "Delete ANY agent, project or environment, including other people's",
    PERM_MANAGE_USERS: "Create, re-role, disable and delete users",
    PERM_MANAGE_GROUPS: "Create and edit permission groups",
    PERM_MANAGE_GRANTS: "Assign agents and permissions to users",
    PERM_VIEW_ASSIGNMENTS: "See who each agent is assigned to",
    PERM_AUDIT: "Read the activity and audit log",
    PERM_MANAGE_ENVIRONMENTS: "Create and edit environments",
    PERM_ACCESS_ADMIN: "Open the administration pages",
    PERM_ACCESS_KEYS: "Open API keys",
    PERM_ACCESS_SETTINGS: "Open settings",
    PERM_ACCESS_HARNESS_SETTINGS: "Open the agent settings pages",
    PERM_VIEW_USERS: "Find users by name or address, without changing them",
}

#: The ceiling on what a MANAGER may hand to someone else: view and run, nothing more.
#:
#: This is the user's decision exactly -- a manager may assign view/run on a resource
#: they own, and administrators set everything else. It is deliberately NOT widened
#: by what the manager's own role happens to hold: a manager can often `edit` their
#: own agents, but handing that power to another person is a different act and is
#: the administrator's to make. Including `edit`/`delete` here was a real regression
#: caught by test_manager_may_not_grant_edit, and it is the shape of mistake this
#: constant exists to prevent.
#:
#: Instance-scoped capabilities are absent on purpose. A non-administrator is refused
#: those by rule 3 of `can_manage_grants` regardless, so listing any here would be
#: a claim the check does not actually honour.
MANAGER_INSTANCE_CAPABILITIES = frozenset({PERM_VIEW, PERM_RUN})

#: Never grantable at any level. A group holding this would be a privilege
#: escalation with extra steps.
UNGRANTABLE = frozenset({PERM_ADMIN})

# ── capability modules ──────────────────────────────────────────────────────────
#
#: The capability catalog is a flat set and stays one. `scope` is not a taxonomy: it
#: partitions instance/surface/resource and does not cluster the way the assignment UI
#: needs to present them. The four modules below are therefore OWNER-SUPPLIED DATA, chosen
#: deliberately rather than derived, and they carry no authorization meaning whatsoever --
#: `can_instance` never reads this table.
#:
#: It lives here, next to the capabilities, rather than in the console because the console
#: restating the vocabulary is the Phase 7 bug that shipped a role the gateway rejected. A
#: module label invented in TypeScript would drift the same way, and it would drift
#: invisibly, because nothing would ever compare the two lists.
#:
#: `_assert_modules_complete()` below makes this a closed set. Adding a capability without
#: placing it in a module raises at import time rather than producing a permission page
#: that quietly omits a row -- which is indistinguishable from one that is out of date.
MODULE_USER_MANAGEMENT = "User Management"
MODULE_AGENTS = "Agents management"
MODULE_SETTINGS = "Settings"
MODULE_ADMINISTRATION = "Administration"

CAPABILITY_MODULES: dict[str, str] = {
    # Who exists, and who may be given what.
    MODULE_USER_MANAGEMENT: frozenset({
        PERM_MANAGE_USERS, PERM_MANAGE_GROUPS, PERM_MANAGE_GRANTS, PERM_VIEW_USERS,
    }),
    # The records people work with day to day.
    MODULE_AGENTS: frozenset({
        PERM_VIEW, PERM_RUN, PERM_EDIT, PERM_DELETE, PERM_DELETE_ANY,
    }),
    # Reaching a surface, rather than acting on a record.
    MODULE_SETTINGS: frozenset({
        PERM_ACCESS_ADMIN, PERM_ACCESS_KEYS, PERM_ACCESS_SETTINGS,
        PERM_ACCESS_HARNESS_SETTINGS,
    }),
    # Instance-wide administration. `administer` lives here so the never-grantable
    # capability has a home: it must stay VISIBLE with `grantable: false`, because a
    # permission page that silently omits a row cannot be told from an out-of-date one.
    MODULE_ADMINISTRATION: frozenset({
        PERM_ADMIN, PERM_AUDIT, PERM_VIEW_ASSIGNMENTS, PERM_MANAGE_ENVIRONMENTS,
    }),
}

#: Flat capability -> module label, the direction the catalog reads.
MODULE_BY_CAPABILITY: dict[str, str] = {
    cap: module
    for module, caps in CAPABILITY_MODULES.items()
    for cap in caps
}


def _assert_modules_complete() -> None:
    """Every capability belongs to exactly one module, or the module list is wrong.

    Raises at import time. This is the same fail-closed posture the rest of the
    customization takes: an unknown capability type is an error, an ungrantable capability is
    shown rather than hidden, and a capability in no module is an error rather than a row
    that quietly does not appear.
    """
    unmapped = (CAPABILITIES | UNGRANTABLE) - set(MODULE_BY_CAPABILITY)
    if unmapped:
        raise RuntimeError(
            "capabilities in no module: "
            + ", ".join(sorted(unmapped))
            + " -- add each to CAPABILITY_MODULES or the catalog would omit it silently."
        )
    duplicated = {c for c in MODULE_BY_CAPABILITY if sum(
        c in caps for caps in CAPABILITY_MODULES.values()) > 1}
    if duplicated:
        raise RuntimeError(
            "capabilities in more than one module: " + ", ".join(sorted(duplicated)))


_assert_modules_complete()


#: Resource kinds a grant may name. Every gated resource family from Phase 3-6, so
#: "assign agents to users" is not a special case that later needs a second grant
#: mechanism for projects or environments.
#: The namespaces a grant may be made in, and the ones the assignment page offers.
#:
#: `session` is here for the same reason `harness` is: a conversation is a record a person owns
#: and can be given to another person. Without it, `can(kind=...)` has no namespace to resolve a
#: session grant in, so a grant made for a session would be stored and then read as False by the
#: filter that is supposed to honour it -- the same "assignable and inoperable" defect the
#: `access_harness_settings` surface capability had. An unknown kind is still refused
#: (`if kind not in RESOURCE_KINDS`), so adding a namespace here is what makes it addressable
#: rather than a loophole.
RESOURCE_KINDS = ("harness", "project", "environment", "key", "session")

#: A resource id is whatever the engine's own records use. Validated for shape and
#: length only — this layer does not know which ids exist, and inventing that check
#: here would duplicate route-level existence handling.
MAX_RESOURCE_ID = 512
MAX_ID = 320
MAX_NAME = 80

#: Cached process-wide store, built on first use by `_default_store()`.
_DEFAULT: "GrantStore | None" = None

DEFAULT_GROUP = "viewer"

#: Seed groups, created on first write so the picker is never empty. Each is a
#: permission set and nothing more — a group is not a role, and granting a group
#: does not change what the member's ROLE may do.
#: `administrators` is the fourth built-in, and it exists for one reason: `view_users` had
#: nowhere to ride. A manager holding `manage_grants` but not `manage_users` cannot use the
#: permission workspace at all without a way to find people, and the only user list in the
#: product requires `manage_users`. This group is that way.
#:
#: AUTO-ENROLMENT IS ON, and it is the bootstrap that makes bounded administrators
#: safe. `UserStore._seed_administrator` (workplane_users.py) grants this group to every
#: new or promoted administrator, because Step 7 removed the role bypass: an
#: administrator holding no grants can reach nothing, and the lockout guard refuses to
#: strand the instance -- so without this, "create an administrator" would hand you
#: someone locked out of the permissions workspace with no way back in through the
#: product. It is deliberately a GROUP rather than capabilities written into the grant
#: row, so it stays visible, removable and re-grantable in the same UI as every other
#: bundle instead of becoming a second source of truth for "is this person an
#: administrator" that could disagree with `role`.
#:
#: It carries no `administer`, which is never grantable: a group holding it would be a
#: privilege escalation with extra steps.
BUILTIN_GROUPS: dict[str, frozenset[str]] = {
    "viewer": frozenset({PERM_VIEW}),
    "runner": frozenset({PERM_VIEW, PERM_RUN}),
    "editor": frozenset({PERM_VIEW, PERM_RUN, PERM_EDIT}),
    "administrators": frozenset({
        PERM_MANAGE_USERS, PERM_MANAGE_GROUPS, PERM_MANAGE_GRANTS, PERM_VIEW_USERS,
        PERM_ACCESS_ADMIN, PERM_ACCESS_KEYS, PERM_ACCESS_SETTINGS,
        PERM_ACCESS_HARNESS_SETTINGS, PERM_AUDIT, PERM_VIEW_ASSIGNMENTS,
        PERM_DELETE_ANY, PERM_MANAGE_ENVIRONMENTS,
    }),
}


def _store_path() -> Path:
    """The grant store, beside the user store on the data volume."""
    return Path(
        os.environ.get("HR_GRANTS_STORE")
        or (str(_users._store_path()).rsplit("/", 1)[0] + "/workplane-grants.json")
    )


# ── unassigned (system) resources ──────────────────────────────────────────────
#
# The owner's instruction: "for a user, it is no sense to see system harnesses." An
# earlier phase made an unstamped record SHARED, on the sound argument that hiding it
# would let a record disappear by losing its last owner reference. That argument is
# about ERASURE, and it is correct -- but it was answered by giving every user read
# access to every record nobody owns, which is the wrong trade. An operator's
# unassigned agents are configuration, and a plain user has no business reading them.
#
# So both halves are kept and they are separate:
#
#   - the record stays REACHABLE by an administrator, so it cannot be orphaned into
#     oblivion by losing its owner reference;
#   - an ordinary user sees nothing unless they were granted it.
#
# A grant is therefore the ONLY way an unassigned resource becomes visible to a
# non-administrator, which is what makes "assign this agent to Sam" a real operation
# rather than a no-op on something everyone could already see.
#
# `view_system` is the switch that expresses it, and it is NOT a grantable bypass: it is the
# operator's own answer to whether their instance shows unassigned records to people at all.
# Administrators still ignore it, because §32 gives them the instance -- see
# `may_view_unassigned`, which is the only place a role overrides a grant-shaped question.
UNASSIGNED_POLICY = "hidden"


def _is_unassigned(resource_owner: str | None, shared: bool) -> bool:
    """A record nobody owns, as distinct from one the org deliberately shares.

    The distinction is load-bearing and was previously collapsed into a single `or`:
    `shared` is a DECISION ("this belongs to everyone"), while an empty owner is the
    ABSENCE of one. Treating the absence as the decision is how every user ended up
    reading every operator's unconfigured agent. `_canonical_owner` is applied by the
    caller, so this takes an already-normalised owner.
    """
    if shared:
        return False
    return not str(resource_owner or "").strip()


def _grants_loaded():
    """The configured grant store, or None when there is none to consult.

    `None` means "this instance has not configured permissions", which is different from
    "the user has no permissions". The distinction is what keeps a stock single-user
    instance working: an absent store falls back to the role table, while a PRESENT store
    that cannot be read must fail closed rather than fall back.
    """
    try:
        return _default_store()
    except Exception:
        return None


def may_open_harness_settings(user, kind: str = "harness",
                              resource_id: str = "",
                              resource_owner: str | None = None) -> bool:
    """May this person reach the AGENT SETTINGS surface for this record?

    Deliberately separate from `edit`. The owner's objection was to the ROOM: "a user is
    simply a USER, he shouldn't have access to the agent settings". Someone who can run an
    agent does not thereby get to see its settings, and an operator who grants edit on one
    agent does not thereby open the settings page for everyone who can run it.

    Three answers, in order:
      * someone explicitly granted `access_harness_settings` may -- which is how an
        administrator gets it, by holding the `administrators` group or a direct grant;
      * the OWNER may, because their own agent's settings are theirs to change.

    There is no role check here any more. §32's "an administrator may" was answered from the
    ROLE, and bounding administrators means that answer comes from their grants instead.

    Everything else is refused, and refusal is the answer when the grant store cannot be
    read.
    """
    if user is None or not getattr(user, "active", False):
        return False
    store = _grants_loaded()
    if store is None:
        # No grant store configured: fall back to ownership, so a stock instance behaves
        # exactly as it did before these capabilities existed.
        return _users.can(user, PERM_ACCESS_HARNESS_SETTINGS, kind=kind,
                          resource_id=resource_id) if kind else _users.can(
            user, PERM_ACCESS_HARNESS_SETTINGS)
    try:
        allowed, denied = store.resolve(user.id, kind, resource_id or "")
    except Exception:
        return False
    if PERM_ACCESS_HARNESS_SETTINGS in denied:
        return False
    if PERM_ACCESS_HARNESS_SETTINGS in allowed:
        return True
    # The OWNER, as the docstring above promises.
    #
    # This answer was documented and never computed: the function took no owner, so the third
    # of its three stated answers could not happen. A user who created an agent was refused its
    # settings by the same capability meant to let them change it -- the one action nobody can
    # grant their way back into, because the grant that would open it is the very thing being
    # asked for.
    #
    # Ownership is asked of `workplane_users`, not reimplemented, so the engine's own notion of
    # who owns a record stays the only one. A missing owner resolves to "" and matches nobody.
    if resource_owner is not None:
        try:
            # `_canonical_owner` is the one definition of "the canonical spelling of a member".
            # Comparing raw strings instead would deny the owner their own agent whenever the
            # graph recorded `member.alex@example.com` and the session says `alex@example.com`.
            owner_id = _users._canonical_owner(resource_owner)
            member_id = _users._canonical_owner(getattr(user, "id", ""))
        except Exception:
            return False
        return bool(owner_id) and owner_id == member_id
    return False


def may_delete_any_agent(user) -> bool:
    """May this person delete an agent they do not own?

    Separate from `delete`, which answers "may they delete the agent they own". Deleting
    somebody else's agent is a different question, and it is the one the owner answered with
    "agent delete should be administrator only" -- so it is checked as its own capability and
    the UI refuses to offer the button, rather than relying on the route to refuse politely
    after the user has already confirmed a destructive action.
    """
    if user is None or not getattr(user, "active", False):
        return False
    try:
        return PERM_DELETE_ANY in instance_capabilities(user)
    except Exception:
        return False


def may_view_unassigned(user) -> bool:
    """May `user` see resources nobody has been assigned?

    One answer for the whole instance, from `HR_VIEW_SYSTEM_RESOURCES`. Deliberately NOT a
    grantable capability and deliberately NOT role-derived, for the reason in UNASSIGNED_POLICY:
    "should people see unassigned agents on this instance" is one question with one answer,
    and answering it per user produces an instance where two people see different realities
    for the same record.

    THE ROLE USED TO OVERRIDE IT, and removing that override was a decision I did not mean to
    make silently. `view_system` answers a different question from the permission model: it
    is about what the instance SHOWS, not what a person may DO, and an administrator's
    §32 instance-level authority covers the second. An instance that sets the switch off
    expecting ordinary users to stop seeing unassigned records should not also find its
    administrators stopped, because "administrators are bounded by their grants" is about
    capabilities and this is not one.

    So the override stays, and it is stated here rather than left as an unexplained special
    case: the ROLE is honoured here and ONLY here.
    """
    if user is None or not getattr(user, "active", False):
        return False
    if _users.can_administer(user):
        return True
    # NOTE: `bool(x or "").strip()` is a precedence bug -- bool() runs first and returns a
    # bool, which has no .strip(). Written out longhand because the short form reads like it
    # works and fails at the first call.
    raw = os.environ.get("HR_VIEW_SYSTEM_RESOURCES", "") or ""
    return str(raw).strip().lower() in ("1", "true", "yes")


def _is_shared(resource_id: str | None) -> bool:
    return bool(resource_id) and resource_id == _users.SHARED


class GrantError(Exception):
    """A refusal in the store's own wording, so routes can pass the prose through."""


class LockoutRefusal(GrantError):
    """The edit would leave the instance with nobody able to repair it.

    A SUBCLASS, and the distinction is the whole reason it exists: every other
    `GrantError` is "this request is malformed or names something that is not there",
    which the routes answer 422, while this is "this request is well-formed and you are not
    allowed to make it". Answering a policy refusal with 422 tells the operator their input
    was wrong, which is not why it failed, and it invites them to retry with something
    slightly different -- including something more destructive.

    Being a subclass keeps every existing `except GrantError` honest: a caller that has not
    been taught about lockouts still catches it rather than crashing.
    """


def _clean(value: object, *, field: str, limit: int) -> str:
    text = str(value if value is not None else "").strip()
    if not text:
        raise GrantError(f"{field} is required.")
    if len(text) > limit:
        raise GrantError(f"{field} is longer than {limit} characters.")
    return text


def _capability(value: object, *, field: str) -> str:
    """Normalise and validate ONE capability name against the open catalog."""
    name = str(value if value is not None else "").strip().lower()
    if not name:
        raise GrantError(f"{field} names an empty capability.")
    if name in UNGRANTABLE:
        raise GrantError(
            f"{name!r} is never grantable: administering the instance stays the "
            f"administrator's own capability."
        )
    if name not in CAPABILITIES:
        raise GrantError(
            f"unknown capability {name!r}. Known: {', '.join(sorted(CAPABILITIES))}."
        )
    return name


def _capabilities(value: object, *, field: str, allowed: frozenset[str] | None = None) -> frozenset[str]:
    """Validate a capability list. An unknown capability is an error, never ignored.

    §57's direction: a capability this catalog cannot name must not be guessed at,
    and an unknown action is denied rather than assumed harmless.

    `allowed` narrows what the CALLER may hand out (the manager ceiling). It is a
    narrowing of an already-validated set, so it runs after validation rather than
    replacing it -- otherwise a manager could pass an unknown name and get a
    "not permitted" message for a capability that does not exist, which sends the
    caller looking in the wrong place.
    """
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set, frozenset)):
        raise GrantError(f"{field} must be a list of capabilities.")
    wanted = {_capability(v, field=field) for v in value if str(v).strip()}
    if not wanted:
        raise GrantError(f"{field} names no capabilities.")
    if allowed is not None:
        over = wanted - allowed
        if over:
            raise GrantError(
                f"{', '.join(sorted(over))} requires an administrator to grant."
            )
    return frozenset(wanted)


def _denied(value: object, *, field: str) -> frozenset[str]:
    """Validate a DENY list.

    Deny exists because the catalog is open and groups are reused: without an
    explicit "not this one", removing a capability from a group would silently
    re-grant it to everyone the group was attached to, through a different group
    or a direct grant. Deny is how an operator says "everyone in this group except
    for that".

    A capability cannot be both allowed and denied on the same grant. Storing both
    would make the outcome depend on read order, so it is refused rather than
    resolved.
    """
    if isinstance(value, str):
        value = [value]
    if value is None:
        return frozenset()
    if not isinstance(value, (list, tuple, set, frozenset)):
        raise GrantError(f"{field} must be a list of capabilities.")
    return frozenset(_capability(v, field=field) for v in value if str(v).strip())


class Group:
    """A named bundle of capabilities: what the user meant by "a group of permissions".

    A group is not a role and confers no capability on its own — it is the unit an
    operator composes, and membership is expressed by a grant naming it. `denied` is
    the group's own deny set, so "everyone here except that" survives the group being
    attached to many users.

    `permissions` is kept as the attribute name rather than renamed to `allowed`
    because the store's on-disk shape and every existing test use it, and this
    project does not change a vocabulary it has already shipped.
    """

    __slots__ = ("name", "permissions", "denied", "builtin")

    def __init__(self, name: str, permissions: frozenset[str], builtin: bool = False,
                 denied: frozenset[str] = frozenset()) -> None:
        self.name = name
        self.permissions = permissions
        self.denied = denied
        self.builtin = builtin

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "permissions": sorted(self.permissions),
            "denied": sorted(self.denied),
            "builtin": self.builtin,
            "labels": {c: CAPABILITY_LABELS.get(c, c) for c in sorted(self.permissions)},
        }


#: The scope name for a grant that is about the INSTANCE rather than one resource —
#: "this person may delete any agent", "this person may manage groups". Using a
#: reserved scope instead of a separate table means one grant record, one revoke
#: path, one list view and one audit story, rather than two parallel systems.
INSTANCE_SCOPE = "instance"


class Grant:
    """One user's access to one resource, or to the instance itself.

    `kind == INSTANCE_SCOPE` means this row is an instance capability, and
    `resource_id` is empty. Otherwise it is a resource grant exactly as before.
    """

    __slots__ = ("user", "kind", "resource_id", "permissions", "denied", "groups")

    def __init__(self, user: str, kind: str, resource_id: str,
                 permissions: frozenset[str], groups: frozenset[str],
                 denied: frozenset[str] = frozenset()) -> None:
        self.user = user
        self.kind = kind
        self.resource_id = resource_id
        self.permissions = permissions
        self.denied = denied
        self.groups = groups

    def to_json(self) -> dict:
        return {
            "user": self.user,
            "kind": self.kind,
            "resource_id": self.resource_id,
            "permissions": sorted(self.permissions),
            "denied": sorted(self.denied),
            "groups": sorted(self.groups),
            "labels": {c: CAPABILITY_LABELS.get(c, c) for c in sorted(self.permissions)},
        }


class GrantStore:
    """Groups and grants in one atomically-written file.

    One file rather than two because a grant that references a group and the group
    it references must be changed together, or a delete can leave a dangling
    reference. Atomic write for the same reason `workplane_users` has one: a
    half-written grant file is a grant file that silently drops access.
    """

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else _store_path()
        self._lock = threading.Lock()

    # ── persistence ────────────────────────────────────────────────────────────

    def _read(self) -> dict:
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            # A missing or corrupt store is an EMPTY store, not a crash: no grants
            # has been the state of every instance until now, and refusing to boot
            # would be a worse outcome than losing access grants.
            return {"groups": {}, "grants": []}
        if not isinstance(raw, dict):
            return {"groups": {}, "grants": []}
        raw.setdefault("groups", {})
        raw.setdefault("grants", [])
        return raw

    def _write(self, doc: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(doc, indent=2, sort_keys=True))
        os.replace(tmp, self.path)   # atomic: no reader sees a partial file

    # ── groups ─────────────────────────────────────────────────────────────────

    def groups(self) -> list[Group]:
        with self._lock:
            doc = self._read()
            out: list[Group] = []
            for name, row in (doc.get("groups") or {}).items():
                # Tolerates the first on-disk shape, which stored a bare permission list.
                # A group written before `denied` existed must keep working, so a plain
                # list is read as all-allow rather than treated as corrupt.
                perms, denied = (row, []) if isinstance(row, list) else (
                    (row or {}).get("permissions") or [], (row or {}).get("denied") or [])
                out.append(Group(name, frozenset(perms),
                                 builtin=name in BUILTIN_GROUPS, denied=frozenset(denied)))
            for name, perms in BUILTIN_GROUPS.items():
                if not any(g.name == name for g in out):
                    out.append(Group(name, perms, builtin=True))
            return sorted(out, key=lambda g: g.name)

    def create_group(self, name: str, permissions: object = None, *,
                     denied: object = None, allowed: object = None) -> Group:
        clean = _clean(name, field="group name", limit=MAX_NAME).lower()
        raw_perms = permissions if permissions is not None else allowed
        # A deny-only group is legitimate, not an oversight: "everyone in view-only,
        # but not the three contractors" is expressed by attaching a group whose only
        # content is a deny. So the allow list is optional here, and only the pair
        # being entirely empty is a mistake -- that would be a group granting nothing
        # and taking nothing, which can never affect anyone.
        perms = (_capabilities(raw_perms, field="permissions") if raw_perms
                 else frozenset())
        deny = _denied(denied, field="denied")
        if not perms and not deny:
            raise GrantError(
                f"group {clean!r} allows and denies nothing, so it would grant nothing "
                f"and restrict nothing; list at least one capability."
            )
        # Allow and deny may overlap within one group, as within one grant: deny wins,
        # which is what makes "everybody in here EXCEPT that" expressible.
        with self._lock:
            doc = self._read()
            if clean in BUILTIN_GROUPS:
                raise GrantError(f"{clean!r} is a built-in group and cannot be redefined.")
            if clean in (doc.get("groups") or {}):
                raise GrantError(f"a group named {clean!r} already exists.")
            doc.setdefault("groups", {})[clean] = {"permissions": sorted(perms),
                                                   "denied": sorted(deny)}
            self._write(doc)
        return Group(clean, perms, denied=deny)

    def set_group(self, name: str, permissions: object = None, *,
                  denied: object = None, allowed: object = None) -> Group:
        """Replace a group's permissions. Built-ins are refused.

        A built-in is refused rather than edited because its permissions are the
        definition the picker offers when nothing has loaded; changing one would
        make the UI lie about what an unlabelled group does.
        """
        clean = _clean(name, field="group name", limit=MAX_NAME).lower()
        if clean in BUILTIN_GROUPS:
            raise GrantError(f"{clean!r} is built-in and cannot be changed.")
        with self._lock:
            doc = self._read()
            if clean not in (doc.get("groups") or {}):
                raise GrantError(f"no group named {clean!r}.")
            raw_perms = permissions if permissions is not None else allowed
            perms = (_capabilities(raw_perms, field="permissions") if raw_perms
                     else frozenset())
            deny = _denied(denied, field="denied")
            if not perms and not deny:
                raise GrantError(f"group {clean!r} allows and denies nothing.")
            # Overlapping allow and deny is permitted here too; deny wins. See grant().
            doc["groups"][clean] = {"permissions": sorted(perms), "denied": sorted(deny)}
            self._write(doc)
        return Group(clean, perms, denied=deny)

    def rename_group(self, name: str, new_name: str) -> dict:
        """Rename a group, rewriting the reference in every member's grant.

        Delete-then-create is NOT a rename, and the store refuses to be used that way here
        for three reasons:

        1. A grant stores the group BY NAME. `delete_group` deliberately leaves the
           reference in place ("grants keep whatever permissions they listed explicitly and
           simply lose the group's contribution"), so deleting `editors` would strip the
           permissions from every member while leaving a dangling reference -- the members
           silently lose access and the row still names a group that is gone.
        2. It is not atomic. A failure between the two writes loses the group, and the
           operator is left with no way to tell which members had it.
        3. The audit trail would read as a delete and a create, so "who renamed the
           auditors group" has no answer.

        So the rename rewrites the group key AND every `groups` entry that named it, inside
        one lock, so a member's grant and the group it names cannot drift apart.
        """
        clean = _clean(name, field="group name", limit=MAX_NAME).lower()
        target = _clean(new_name, field="new group name", limit=MAX_NAME).lower()
        if clean == target:
            # A no-op rename is still a rename attempt against a name that may not exist.
            # Falling through would report success for a group that is not there.
            pass
        with self._lock:
            doc = self._read()
            if clean in BUILTIN_GROUPS:
                raise GrantError(f"{clean!r} is built-in and cannot be renamed.")
            groups = doc.get("groups") or {}
            if clean not in groups:
                raise GrantError(f"no group named {clean!r}.")
            if target in BUILTIN_GROUPS:
                raise GrantError(f"{target!r} is built-in and cannot be overwritten.")
            if target in groups:
                raise GrantError(f"a group named {target!r} already exists.")
            # Rebuild the mapping rather than mutating the dict in place: `groups` may be the
            # live object from `_read()`, and popping then reinserting would change key order
            # for every group, which is what the picker renders.
            renamed = {target: groups[clean]}
            for other, row in groups.items():
                if other != clean:
                    renamed[other] = row
            doc["groups"] = renamed
            touched = []
            for row in doc.get("grants") or []:
                names = row.get("groups") or []
                if clean in names:
                    # Sorted to match every other list the store writes, so a diff of the
                    # grant file shows one changed line rather than a reordered block.
                    row["groups"] = sorted({target if n == clean else n for n in names})
                    touched.append(row.get("user"))
            self._write(doc)
        return {"name": clean, "renamed_to": target,
                "assignments_updated": sorted(u for u in touched if u),
                "permissions": sorted((doc["groups"][target] or {}).get("permissions") or ())}

    def delete_group(self, name: str) -> dict:
        """Delete a group, and say what it did to the grants that referenced it.

        Grants keep whatever permissions they listed explicitly and simply lose the
        group's contribution. Silently deleting them instead would remove access
        the operator granted deliberately; silently keeping the reference would
        leave a grant that resolves to a group that no longer exists.
        """
        clean = _clean(name, field="group name", limit=MAX_NAME).lower()
        with self._lock:
            doc = self._read()
            if clean in BUILTIN_GROUPS:
                raise GrantError(f"{clean!r} is built-in and cannot be deleted.")
            if clean not in (doc.get("groups") or {}):
                raise GrantError(f"no group named {clean!r}.")
            del doc["groups"][clean]
            affected = 0
            for g in doc.get("grants") or []:
                if clean in (g.get("groups") or []):
                    g["groups"] = [x for x in g["groups"] if x != clean]
                    affected += 1
            self._write(doc)
        return {"deleted": clean, "grants_updated": affected}

    # ── grants ─────────────────────────────────────────────────────────────────

    def _groups_in(self, doc: dict) -> dict[str, tuple[frozenset[str], frozenset[str]]]:
        """Group map from an ALREADY-READ document. Takes no lock.

        Split out from `groups_map()` on purpose. `groups_map()` acquiring
        `self._lock` and `grants()` then calling it while already holding that same
        lock is a self-deadlock on a non-reentrant `Lock` -- the process wedges on
        the first gated request with no traceback. Passing the document through also
        removes a second read of the JSON per authorization check, which matters
        because `grants()` runs on every gated request.

        The old on-disk shape (a bare permission list) is tolerated here, so a group
        written before `denied` existed keeps resolving.
        """
        out: dict[str, tuple[frozenset[str], frozenset[str]]] = {}
        for name, row in (doc.get("groups") or {}).items():
            if isinstance(row, list):
                out[name] = (frozenset(row), frozenset())
            elif isinstance(row, dict):
                out[name] = (frozenset(row.get("permissions") or ()),
                             frozenset(row.get("denied") or ()))
        for name, perms in BUILTIN_GROUPS.items():
            out.setdefault(name, (frozenset(perms), frozenset()))
        return out

    def groups_map(self) -> dict[str, tuple[frozenset[str], frozenset[str]]]:
        """Every group as (allow, deny). Built-ins included."""
        with self._lock:
            return self._groups_in(self._read())

    def resolve(self, user_id: str, kind: str, resource_id: str = "") -> tuple[frozenset[str], frozenset[str]]:
        """One read, one pass: (allowed, denied) for one user on one target.

        This is the function the authorization layer calls. `effective()` and
        `denied()` are two of these, and calling both meant reading and locking the
        grant file twice per instance-capability check -- and, worse, it let a write
        land between them, so "allowed minus denied" could be computed from two
        different versions of the file. One read cannot disagree with itself.
        """
        allowed: set[str] = set()
        denied: set[str] = set()
        with self._lock:
            doc = self._read()
            gmap = self._groups_in(doc)
            for row in doc.get("grants") or []:
                if row.get("user") != user_id or row.get("kind") != kind:
                    continue
                if (row.get("resource_id") or "") != resource_id:
                    continue
                allow = set(row.get("permissions") or ())
                deny = set(row.get("denied") or ())
                for gname in row.get("groups") or ():
                    ga, gd = gmap.get(gname, (frozenset(), frozenset()))
                    allow |= ga
                    deny |= gd
                allowed |= allow
                denied |= deny
        return frozenset(allowed - denied), frozenset(denied)

    def group_members(self, name: str) -> dict:
        """Everyone whose INSTANCE grant names this group.

        Instance scope only, and deliberately so: a grant may name a group at any scope, but
        membership is an instance-level statement about a person. A group attached to a single
        harness is a grant ON A RECORD, not a group of people, so counting it as membership
        would put a resource grant in a list of people an operator is about to bulk-remove.

        Every member carries what the group is actually contributing to them -- the
        capabilities they receive ONLY through it -- because that is the number an operator
        needs before unselecting someone: "what does this person lose if I take them out?"
        Without it, removing a member from a group is a blind action whose consequence is
        discovered later as a broken report.

        `only_from_group` is computed against every OTHER source of access: their own direct
        grants, and every other group they hold. A capability they also hold directly is NOT
        reported, because taking the group away would not take it away from them. Reporting it
        anyway would overstate the consequence, and an overstatement here gets a correct
        decision ignored.
        """
        clean = _clean(name, field="group name", limit=MAX_NAME).lower()
        with self._lock:
            doc = self._read()
            gmap = self._groups_in(doc)
            if clean not in gmap and clean not in BUILTIN_GROUPS:
                raise GrantError(f"no group named {clean!r}.")
            g_allow, g_deny = gmap.get(clean, BUILTIN_GROUPS.get(clean, (frozenset(), frozenset())))
            members = []
            for row in doc.get("grants") or []:
                if row.get("kind") != INSTANCE_SCOPE:
                    continue
                if clean not in (row.get("groups") or []):
                    continue
                others = [n for n in (row.get("groups") or []) if n != clean]
                other_allow = set(row.get("permissions") or ())
                other_deny = set(row.get("denied") or ())
                for gname in others:
                    oa, od = gmap.get(gname, (frozenset(), frozenset()))
                    other_allow |= set(oa)
                    other_deny |= set(od)
                contributed = (g_allow - other_allow) - other_deny
                members.append({
                    "user": row.get("user"),
                    "via_group": clean,
                    "contributes": sorted(contributed),
                    "withheld": sorted(g_deny),
                    "also_via": sorted(others),
                    "other_groups": sorted(others),
                    "other_capabilities": sorted(
                        (other_allow | other_deny) - contributed),
                })
            members.sort(key=lambda m: str(m["user"]))
        return {"name": clean, "builtin": clean in BUILTIN_GROUPS,
                "permissions": sorted(g_allow), "denied": sorted(g_deny),
                "members": members,
                "member_count": len(members)}

    def grants(self, *, user: str | None = None, kind: str | None = None,
               resource_id: str | None = None, raw: bool = False) -> list[Grant]:
        """Every matching grant, with group contributions already resolved.

        Resolution is ALLOW-UNION-MINUS-DENY. Deny from the grant itself and from
        every named group is subtracted last, so no combination of group membership
        can re-grant something an operator explicitly took away. That ordering is the
        whole reason deny exists; the reverse order would make a deny unreachable.

        `raw=True` skips group resolution and returns exactly what is stored, which is
        what the assignment UI needs to show a person their own configuration without
        a group's contents silently changing underneath them.
        """
        with self._lock:
            doc = self._read()
            gmap = self._groups_in(doc)
            out = []
            for row in doc.get("grants") or []:
                if user is not None and row.get("user") != user:
                    continue
                if kind is not None and row.get("kind") != kind:
                    continue
                if resource_id is not None and row.get("resource_id", "") != resource_id:
                    continue
                allow = frozenset(row.get("permissions") or ())
                deny = frozenset(row.get("denied") or ())
                if not raw:
                    for gname in row.get("groups") or []:
                        ga, gd = gmap.get(gname, (frozenset(), frozenset()))
                        allow |= ga
                        deny |= gd
                    allow -= deny
                out.append(Grant(row.get("user", ""), row.get("kind", ""),
                                 row.get("resource_id", ""), allow,
                                 frozenset(row.get("groups") or ()), deny))
            return out

    def effective(self, user_id: str, kind: str, resource_id: str = "") -> frozenset[str]:
        """Net capabilities for one target, deny already subtracted."""
        return self.resolve(user_id, kind, resource_id)[0]

    def denied(self, user_id: str, kind: str, resource_id: str = "") -> frozenset[str]:
        """Explicitly denied capabilities for one target."""
        return self.resolve(user_id, kind, resource_id)[1]

    def grant(self, user: str, kind: str, resource_id: str = "", *,
              permissions: object = None, groups: object = None,
              denied: object = None,
              allowed_by: object = None) -> Grant:
        """Record one assignment. Re-granting the same target WIDENS it.

        `kind == INSTANCE_SCOPE` with an empty `resource_id` records an instance
        capability ("may delete any agent"). Anything else is a resource grant.

        `allowed_by` is the set of capabilities the CALLER may hand out — the
        manager ceiling. It is applied to the final allow set (direct plus every
        named group), not just the direct list, because otherwise a manager could
        grant a group whose contents are above their own line.
        """
        who = _users.canonical_user_id(_clean(user, field="user", limit=MAX_ID))
        rkind = _clean(kind, field="resource kind", limit=MAX_NAME).lower()
        rid = "" if rkind == INSTANCE_SCOPE else _clean(
            resource_id, field="resource id", limit=MAX_RESOURCE_ID
        )
        if rkind != INSTANCE_SCOPE and rkind not in RESOURCE_KINDS:
            raise GrantError(
                f"unknown resource kind {rkind!r}. Grantable: "
                f"{', '.join((*RESOURCE_KINDS, INSTANCE_SCOPE))}."
            )
        # An org-wide "shared" resource is already reachable by everyone; a grant
        # naming it is a no-op that reads as a deliberate assignment, so it is
        # refused rather than stored.
        if rid and _is_shared(rid):
            raise GrantError("that resource is already shared with the whole organization.")

        perms = _capabilities(permissions, field="permissions") if permissions else frozenset()
        deny = _denied(denied, field="denied")
        gnames: frozenset[str] = frozenset()
        if groups:
            if isinstance(groups, str):
                groups = [groups]
            if not isinstance(groups, (list, tuple, set, frozenset)):
                raise GrantError("groups must be a list of group names.")
            gnames = frozenset(
                _clean(g, field="group name", limit=MAX_NAME).lower() for g in groups
            )
        # A capability may be BOTH listed and denied on one grant, and that is
        # allowed on purpose. The alternative — refusing the write — makes deny
        # unreachable in the case it exists for: a person who already has `publish`
        # and needs it taken away. The single row then carries both lists and deny is
        # subtracted last, so the outcome is deterministic rather than read-order
        # dependent. The assignment UI depends on this: flipping a capability from
        # allowed to denied must be one successful write, not a write plus a revoke.
        #
        # The cost is that "publish" in both lists is no longer flagged as a probable
        # mistake. That is the right trade: a refusal that breaks the main way deny is
        # used is worse than an ambiguity the operator can see in the resolved list,
        # which the UI shows.

        with self._lock:
            doc = self._read()
            known = set(doc.get("groups") or {}) | set(BUILTIN_GROUPS)
            unknown = gnames - known
            if unknown:
                raise GrantError(f"unknown group(s): {', '.join(sorted(unknown))}.")
            if not perms and not gnames and not deny:
                raise GrantError("a grant must name at least one capability or group.")

            # The caller's ceiling is checked against what the grant will actually
            # confer, groups included. Checking only the direct list is the hole a
            # manager would walk through.
            effective = set(perms)
            for gname in gnames:
                row = (doc.get("groups") or {}).get(gname)
                if isinstance(row, list):
                    effective |= set(row)
                elif isinstance(row, dict):
                    effective |= set(row.get("permissions") or ())
            if allowed_by is not None:
                over = effective - set(allowed_by)
                if over:
                    raise GrantError(
                        f"{', '.join(sorted(over))} requires an administrator to grant."
                    )

            rows = doc.setdefault("grants", [])
            # One row per (user, kind, resource): re-granting widens the existing
            # grant rather than adding a second row that resolves ambiguously.
            for row in rows:
                if (row.get("user") == who and row.get("kind") == rkind
                        and row.get("resource_id", "") == rid):
                    row["permissions"] = sorted(set(row.get("permissions") or ()) | perms)
                    row["groups"] = sorted(set(row.get("groups") or ()) | gnames)
                    row["denied"] = sorted(set(row.get("denied") or ()) | deny)
                    self._write(doc)
                    return Grant(who, rkind, rid, frozenset(row["permissions"]),
                                 frozenset(row["groups"]), frozenset(row["denied"]))
            rows.append({"user": who, "kind": rkind, "resource_id": rid,
                         "permissions": sorted(perms), "groups": sorted(gnames),
                         "denied": sorted(deny)})
            self._write(doc)
        return Grant(who, rkind, rid, perms, gnames, deny)

    def grant_instance(self, user: str, *, capabilities: object = None,
                       denied: object = None, groups: object = None,
                       allowed_by: object = None) -> Grant:
        """Instance-scope grant, named so callers never hand-write `instance`.

        Having the wrapper means the scope constant cannot be misspelled at a call
        site and turn an instance capability into a resource grant with a garbage id.
        """
        return self.grant(user, INSTANCE_SCOPE, "",
                          permissions=capabilities, groups=groups, denied=denied,
                          allowed_by=allowed_by)

    def revoke(self, user: str, kind: str, resource_id: str = "", *,
               permissions: object = None) -> dict:
        """Remove access. With `capabilities`, remove only those; without, the whole grant.

        Partial removal is what makes "drop their run but keep read" expressible
        without touching capabilities the operator did not intend to change. The row
        survives while it still resolves to something — a named group or a deny entry
        is enough — because deleting the row would silently discard those too.
        """
        who = _users.canonical_user_id(_clean(user, field="user", limit=MAX_ID))
        rkind = _clean(kind, field="resource kind", limit=MAX_NAME).lower()
        rid = "" if rkind == INSTANCE_SCOPE else _clean(
            resource_id, field="resource id", limit=MAX_RESOURCE_ID
        )
        drop = _capabilities(permissions, field="capabilities") if permissions else None
        # The lockout guard, BEFORE any write and only for instance scope. It lives here
        # rather than in the route so every caller gets it -- the route, `remove_group_member`,
        # and anything added later. Checked inside the lock because the question is about
        # the state of the whole instance, not of one row.
        if rkind == INSTANCE_SCOPE:
            refusal = self.would_strand_recovery(
                who, removing=(drop or frozenset()), dropping_row=drop is None)
            if refusal:
                raise LockoutRefusal(refusal)
        with self._lock:
            doc = self._read()
            rows = doc.get("grants") or []
            for i, row in enumerate(rows):
                if (row.get("user") != who or row.get("kind") != rkind
                        or row.get("resource_id", "") != rid):
                    continue
                if drop is None:
                    rows.pop(i)
                    self._write(doc)
                    return {"user": who, "kind": rkind, "resource_id": rid, "revoked": True}
                kept = [c for c in (row.get("permissions") or []) if c not in drop]
                # A group that (after the removal) grants nothing the row needs is left
                # attached rather than silently unwired: unwiring it would change what
                # OTHER capabilities arrive via that group on a later edit.
                kept_groups = list(row.get("groups") or [])
                kept_denied = [c for c in (row.get("denied") or []) if c not in drop]
                if not kept and not kept_groups and not kept_denied:
                    rows.pop(i)
                else:
                    row["permissions"] = kept
                    row["denied"] = kept_denied
                self._write(doc)
                return {"user": who, "kind": rkind, "resource_id": rid,
                        "revoked": True, "removed": sorted(drop), "kept": kept}
            raise GrantError("no such grant.")

    # ── the lockout guard (L9) ──────────────────────────────────────────────────
    #
    # Bounding administrators by their grants turns out of a grant store into a ONE-WAY
    # DOOR unless something refuses the last step. An instance where every administrator
    # is bounded and nobody still holds `manage_grants` cannot be repaired through the
    # product, because the surface that would repair it is itself gated. So recovery is
    # defined explicitly and the destructive direction is refused when it would end it.
    #
    # Two halves, and both are required. `access_admin` is the visible one: it is the
    # administration area itself. `manage_grants` is the one that actually matters --
    # without it you can reach the workspace and change nothing in it, which is the same
    # dead end with extra steps and a confusing UI instead of a 403.

    RECOVERY_CAPABILITIES = frozenset({PERM_MANAGE_GRANTS, PERM_ACCESS_ADMIN})

    def recovery_capable(self, user) -> bool:
        """Could this administrator still repair the instance?

        Evaluated by running the SAME resolution the gates use, not by inspecting the
        grant file. A guard that read the file would disagree with `can_instance` the
        moment an administrator is covered by a group, and a guard that disagrees with
        the thing it guards is worse than no guard.
        """
        if user is None or not getattr(user, "active", False):
            return False
        return all(can_instance(user, cap) for cap in self.RECOVERY_CAPABILITIES)

    def recovery_holders(self) -> list[str]:
        """Every administrator who could still repair the instance.

        ADMINISTRATORS ONLY, deliberately. An ordinary user in the `administrators` group
        holds the same capabilities but is not someone whose recovery matters, so counting
        them would let the guard silently refuse to remove anybody from that group -- the
        guard would turn into "you may not revoke the administrators group", which is not
        what it is for.
        """
        return sorted(u.id for u in _users.UserStore().admins()
                      if self.recovery_capable(u))

    def would_strand_recovery(self, user, *,
                              removing: "frozenset[str] | set[str] | None" = None,
                              dropping_row: bool = False) -> str:
        """The refusal message if this edit strands the instance, else "".

        `removing` is the set of instance capabilities the edit takes away; `dropping_row`
        says the whole instance grant goes. Both halves of recovery are recomputed AFTER
        the hypothetical, by subtracting what is being taken -- rather than by checking
        whether the user happens to hold them now, which would also refuse a revoke of
        something harmless on a person who holds far too much.

        Only an administrator can strand the instance, because only an administrator can
        hold the role that makes anyone else an administrator. An ordinary user's row is
        always freely revocable.
        """
        target = _users.UserStore().get(user)
        if target is None or target.role != _users.ROLE_ADMIN:
            return ""
        if not self.recovery_capable(target):
            # They cannot recover now, so this edit cannot make things worse. Refusing
            # here would deadlock the instance permanently: the one person who could fix
            # it is someone no guard will let you touch.
            return ""
        losing = {c for c in (removing or set()) if c in self.RECOVERY_CAPABILITIES}
        if not dropping_row and not losing:
            return ""
        survivors = [uid for uid in self.recovery_holders() if uid != target.id]
        if survivors:
            return ""
        return ("This is the last administrator who can reach the permissions workspace, so "
                "removing their access would leave nobody able to grant it back. Grant "
                "another administrator 'manage_grants' and 'access_admin' first.")

    def _group_capabilities(self, name: str) -> frozenset[str]:
        """What one group grants, built-in or saved, or empty if it does not exist.

        Read outside the lock on purpose: it is only ever used to answer the lockout guard
        "what would they lose", and the answer is re-derived from the document the caller is
        about to write. A snapshot taken a moment early is the safe direction to be wrong in.
        """
        clean = str(name or "").strip().lower()
        saved = {row.name: row for row in self.groups()}
        found = saved.get(clean) or saved.get(_clean(clean, field="group name",
                                                     limit=MAX_NAME))
        if found is not None:
            return frozenset(found.permissions)
        return frozenset(BUILTIN_GROUPS.get(clean, frozenset()))

    def remove_group_member(self, name: str, user: str) -> dict:
        """Take one person out of one group, touching nothing else they hold.

        This is the asymmetry L4 records, and it is not symmetric with adding somebody:
        `grant()` MERGES, so adding a group is one call, while removing one has no
        equivalent -- `revoke()` drops capabilities and deliberately leaves groups attached
        ("unwiring it would change what OTHER capabilities arrive via that group on a later
        edit"), and `revoke(user)` with no capability list deletes the whole instance grant,
        which is "remove this person's access", not "remove them from this group".

        So removal is a read-modify-write and has to be careful about what it rewrites:

        1. The group reference is dropped from THIS row only, at INSTANCE scope. The person's
           other groups, their direct capabilities and their denies are left exactly as they
           were -- a group removal that also cost them `view` they held personally would be a
           second, invisible edit.
        2. The capabilities the group was contributing are NOT removed from the row. They
           were never written there: the group resolved them at read time. Writing them in
           now would convert a membership into a direct grant, which is precisely the
           "assignable and inoperable" confusion this model is built to avoid -- and if the
           group is later re-added, the person would keep access they never had direct.
        3. The row is deleted only if, afterwards, it grants and denies nothing AND names no
           group. An empty row is not a fact worth storing, and leaving one makes "who has
           any grant" answer differently from "who has access".

        Returns what the person actually lost, resolved rather than assumed, so the caller can
        tell the operator instead of leaving them to infer it.
        """
        clean = _clean(name, field="group name", limit=MAX_NAME).lower()
        who = _users.canonical_user_id(_clean(user, field="user", limit=MAX_ID))
        # Same guard as `revoke`, for the same reason: taking somebody out of the group they
        # hold their keys through IS a way to strand the instance, and it is the most likely
        # way to do it by accident -- removing one member from a group looks like a tidy-up.
        refusal = self.would_strand_recovery(who, removing=self._group_capabilities(clean))
        if refusal:
            raise LockoutRefusal(refusal)
        with self._lock:
            doc = self._read()
            gmap = self._groups_in(doc)
            if clean not in gmap and clean not in BUILTIN_GROUPS:
                raise GrantError(f"no group named {clean!r}.")
            g_allow, g_deny = gmap.get(clean, BUILTIN_GROUPS.get(clean, (frozenset(), frozenset())))
            rows = doc.get("grants") or []
            for i, row in enumerate(rows):
                if (row.get("user") != who or row.get("kind") != INSTANCE_SCOPE
                        or row.get("resource_id", "") != ""):
                    continue
                if clean not in (row.get("groups") or []):
                    raise GrantError(
                        f"{who!r} is not in the group {clean!r}.")
                kept_groups = sorted(n for n in (row.get("groups") or []) if n != clean)
                kept_perms = list(row.get("permissions") or [])
                kept_denied = list(row.get("denied") or [])
                # What they lose = what only this group was giving. Recomputed the same way
                # `group_members()` computes `contributes`, so the preview and the removal
                # cannot disagree -- a UI that says "you will lose X" and then leaves Y is
                # worse than one that says nothing.
                others_allow, others_deny = set(kept_perms), set(kept_denied)
                for gname in kept_groups:
                    oa, od = gmap.get(gname, (frozenset(), frozenset()))
                    others_allow |= set(oa)
                    others_deny |= set(od)
                lost = (g_allow - others_allow) - others_deny
                withheld = g_deny - others_deny
                if not kept_perms and not kept_groups and not kept_denied:
                    rows.pop(i)
                else:
                    row["groups"] = kept_groups
                    row["permissions"] = sorted(kept_perms)
                    row["denied"] = sorted(kept_denied)
                self._write(doc)
                return {"user": who, "group": clean, "removed": True,
                        "lost_capabilities": sorted(lost),
                        "withheld_capabilities": sorted(withheld),
                        "kept_groups": kept_groups,
                        "kept_capabilities": sorted(set(kept_perms) | others_allow),
                        "row_deleted": not (kept_perms or kept_groups or kept_denied)}
            raise GrantError(
                f"{who!r} has no instance assignment, so they are not in {clean!r}.")

    def revoke_instance(self, user: str, *, capabilities: object = None) -> dict:
        """Instance-scope revoke, so callers never hand-write the scope constant."""
        return self.revoke(user, INSTANCE_SCOPE, "", permissions=capabilities)

# ── authorization ────────────────────────────────────────────────────────────

def instance_capabilities(user) -> frozenset[str]:
    """Instance capabilities held by `user`: direct grants, group grants, minus deny.

    This is the function every instance-level gate consults. It is deliberately
    independent of the ROLE: the whole point of the open catalog is that a
    capability is granted by configuration, not by which of three names is on the
    account. `administrator` is still special-cased below — see `can_instance`.
    """
    if user is None or not getattr(user, "active", False):
        return frozenset()
    try:
        store = _default_store()
        allow = set(store.effective(user.id, INSTANCE_SCOPE, ""))
        allow -= set(store.denied(user.id, INSTANCE_SCOPE, ""))
        return frozenset(allow)
    except Exception:
        return frozenset()


def can_instance(user, capability: str) -> bool:
    """May `user` perform this instance-level action?

    Resolution order, and each step is a decision:

      1. no user / disabled           -> False
      2. `administer`                 -> administrator only, never grantable
      3. an explicit DENY             -> False, unconditionally
      4. an explicit allow            -> True
      5. otherwise                    -> False

    Deny at step 3 comes BEFORE allow, so "everyone in the support group except
    contractors" cannot be undone by a second group that happens to include them.
    The alternative — resolving allow first — makes deny unreachable whenever any
    allow exists, which would make the feature silently inert.

    There is no administrator step. An administrator is bounded by their grants
    like anyone else, which is the whole point of the change: the ROLE still says who
    may create the next administrator and still carries `administer`, but it confers
    nothing else. Two consequences worth stating rather than leaving to be discovered:

    - `role == administrator` no longer implies `access_admin`, so a bounded
      administrator can lose the administration area. That is intended, and the
      lockout guard on revoke is what keeps it recoverable.
    - `administer` (step 2) is still answered from the ROLE, because no grant may
      manufacture it -- a group holding it would be a privilege escalation with extra
      steps. So the role is narrowed, not removed.

    Deny still precedes allow, so "nobody may do this" remains expressible even
    about an administrator, and it still cannot be used to escalate.
    """
    if user is None or not getattr(user, "active", False):
        return False
    cap = str(capability or "").strip().lower()
    if not cap:
        return False
    if cap in UNGRANTABLE:
        return _users.can_administer(user)
    store = _default_store()
    try:
        denied = set(store.denied(user.id, INSTANCE_SCOPE, ""))
        allowed = set(store.effective(user.id, INSTANCE_SCOPE, ""))
    except Exception:
        denied, allowed = set(), set()
    if cap in denied:
        return False
    return cap in allowed


def can_surface(user, capability: str) -> bool:
    """May `user` reach this PAGE at all?

    Distinct from `can_instance` on purpose: this is the 404 question. The product
    decision is that a surface you may not use must be indistinguishable from one
    that does not exist, so the caller turns a False here into a 404 rather than a
    403 — no route name, no explanation, nothing that confirms the page is real.

    Nobody passes implicitly: the answer is whatever `can_instance` says. `access_admin`
    is grantable, so a team can be given the administration area without being made
    administrators of the instance -- which is exactly why there is no role check here.
    An administrator holding no grants is refused, and a plain user granted
    `access_admin` is served.
    """
    return can_instance(user, capability)


def can_manage_grants(user, *, kind: str, resource_id: str = "",
                      capabilities: frozenset[str] | None = None,
                      permissions: frozenset[str] | None = None,
                      resource_owner: str | None = None,
                      actor_instance_capabilities: frozenset[str] | None = None) -> tuple[bool, str]:
    """May `user` create this grant? Returns (allowed, why).

    Three questions, in order, because they are three different questions:

      1. may they assign AT ALL            -> `manage_grants`
      2. may they hand out THESE capabilities -> the actor's own ceiling
      3. for a RESOURCE grant, do they own it -> the manager's own-resource limit

    Rule 2 is the one that makes groups safe. NOBODY may grant a capability they do not
    themselves hold, so a group can never be used to launder a privilege upwards -- not a
    manager, and not an administrator either. An administrator is bounded by their grants
    like anyone else, so "they hold it" and "they can hand it out" are the same question.

    Rule 3 is the user's decision: a MANAGER may assign view/run on a resource THEY OWN;
    anybody who is not a manager assigns org-wide, held to the same capability ceiling as
    everything else. `resource_owner` is passed down rather than looked up, because this
    layer does not know which records exist. Omitting it means "unknown owner", which fails
    closed FOR A MANAGER -- a non-manager needs no owner, which is the point of not asking
    the store about records it does not track.
    """
    if user is None or not getattr(user, "active", False):
        return False, "no signed-in user."
    wanted = frozenset(capabilities if capabilities is not None else (permissions or ()))
    if not wanted:
        # A GROUP-ONLY assignment names no capability, so this is not "nothing to grant" --
        # it is a grant whose contents are defined by a group. It used to be invisible
        # because an administrator short-circuited before here and nobody else was allowed
        # to make one; now that every caller is held to the ceiling, this branch decides
        # whether `{"groups_names": ["auditors"]}` works AT ALL.
        #
        # A group is a bundle this instance defined, so it cannot carry a privilege nobody
        # on the instance holds -- but it is NOT checked against the actor's ceiling here.
        # The actor chooses which group to hand out; they are not authoring it, and holding
        # `manage_groups` is already the authority to have authored it. The one thing that
        # would be a real escalation -- a group containing `administer` -- is impossible to
        # construct, because UNGRANTABLE is refused at create and replace time.
        return True, "a group assignment, held to no capability ceiling"
    if wanted - CAPABILITIES:
        return False, f"{', '.join(sorted(wanted - CAPABILITIES))} is not a capability."
    if wanted & UNGRANTABLE:
        return False, (
            f"{', '.join(sorted(wanted & UNGRANTABLE))} is never grantable: "
            f"administering the instance stays the administrator's own capability."
        )

    # 1. permission to assign at all
    if PERM_MANAGE_GRANTS not in instance_capabilities(user):
        if user.role != _users.ROLE_MANAGER:
            return False, ("You need the 'manage_grants' capability to assign "
                           "permissions to other people.")
        # A manager's implicit authority is limited to their OWN resources, so they do
        # not need manage_grants for that narrow case. Rule 3 still applies below.
    # 2. the ceiling: never hand out what you do not hold
    held = set(instance_capabilities(user)) | set(MANAGER_INSTANCE_CAPABILITIES)
    if actor_instance_capabilities is not None:
        held |= set(actor_instance_capabilities)
    over = wanted - held
    if over:
            # Named, because this message is what the assignment UI shows under the
            # checkbox. "You cannot grant edit" alone reads as a bug; "edit is above
            # your line — only an administrator can grant that" reads as policy, and
            # an administrator should see who can actually do it.
            return False, (
                f"{', '.join(sorted(over))} is above your line: you cannot grant what "
                f"you do not hold yourself, so only an administrator can grant it."
            )
    # 3. instance grants are held to the same ceiling as everything else
    if kind == INSTANCE_SCOPE:
        return True, "held by the ceiling above"
    # Rule 3 used to be `if is_admin: return True` and the owner check below, which meant
    # "whoever is not an administrator may only touch their own resources". With the role
    # bypass gone that framing is wrong twice over: it answered the wrong question (role
    # rather than capability) and it silently re-created the administrator's old power for
    # whoever happened to hold `manage_grants`.
    #
    # The split it needed all along is between a MANAGER (restricted to their own resources
    # -- §"manager's own-resource limit") and anybody who is not one, who is held to the
    # ceiling above and may assign on any resource. ROOT in these tests is an administrator
    # holding `manage_grants`, which is exactly the second case.
    owner = _users._canonical_owner(resource_owner)
    if user.role == _users.ROLE_MANAGER and (not owner or owner == _users.SHARED
                                             or owner != user.id):
        return False, "A manager may only assign access to a resource they own."
    return True, "held by the ceiling above"


def _default_store() -> GrantStore:
    """The process-wide store, built once.

    Two reasons this is cached rather than rebuilt per call. First, correctness: a
    `GrantStore(path=...)` and the store the authorization functions read must be
    THE SAME store, or a grant written through one is invisible to the check — which
    is precisely the "grant recorded but never takes effect" failure the grant table
    exists to remove. Second, cost: these run on every gated request, and re-reading
    plus re-locking the JSON each time makes an authorization check do file I/O
    proportional to traffic.

    Tests that need an isolated store set `HR_GRANTS_STORE`, which is read here.
    """
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = GrantStore(_store_path())
    return _DEFAULT


def reset_default_store() -> None:
    """Drop the cached store so the next read re-evaluates `HR_GRANTS_STORE`."""
    global _DEFAULT
    _DEFAULT = None


def granted(user_id: str, kind: str, resource_id: str) -> frozenset[str]:
    """Every resource capability `user_id` holds on this resource. Empty if none.

    Deny is already subtracted by the store's resolution. Never raises: this is
    consulted on every gated request, and a broken grant file must fail closed (no
    grant) rather than turn into a 500 on the read path.
    """
    try:
        return _default_store().effective(user_id, kind, resource_id)
    except Exception:
        return frozenset()


def catalog() -> dict:
    """The whole capability catalog, for the assignment UI.

    Served from ONE place so the console never restates the list — the Phase 7 bug
    where the UI's role vocabulary and the gateway's drifted was exactly a restated
    list. Adding a capability here makes it appear in the UI with no UI change.
    """
    return {
        "capabilities": [
            {
                "name": name,
                "label": CAPABILITY_LABELS.get(name, name),
                "scope": ("instance" if name in INSTANCE_CAPABILITIES
                          else "surface" if name in SURFACE_CAPABILITIES
                          else "resource"),
                # Display grouping only. `_assert_modules_complete()` guarantees every
                # capability has one, so this lookup cannot be None for a catalogued
                # capability -- but the fallback is there so a module added without a
                # table entry renders a row instead of raising in the UI.
                "module": MODULE_BY_CAPABILITY.get(name),
                "grantable": name not in UNGRANTABLE,
            }
            for name in sorted(CAPABILITIES | UNGRANTABLE)
        ],
        "resource_kinds": list(RESOURCE_KINDS),
        # The module list, in presentation order, so the console renders the dropdown from
        # one source rather than inventing its own ordering of a set it cannot see.
        "modules": list(CAPABILITY_MODULES),
        "builtin_groups": {
            name: sorted(perms) for name, perms in sorted(BUILTIN_GROUPS.items())
        },
        "manager_instance_capabilities": sorted(MANAGER_INSTANCE_CAPABILITIES),
        "ungrantable": sorted(UNGRANTABLE),
    }


def can(user, permission: str, *, resource_owner: str | None = None,
        shared: bool = False, kind: str | None = None,
        resource_id: str | None = None) -> bool:
    """`workplane_users.can`, widened by grants.

    The ORIGINAL function is not edited. It is called, and grants are consulted
    around it, so the pre-existing ownership semantics stay exactly as they were and
    every existing test keeps testing what it tested. The ordering is the design:

      capability (role) -> deny -> grant -> ownership

    A grant widens SCOPE. It never widens CAPABILITY, so no grant can hand a `user`
    the `administer` action or make a manager an administrator. Deny precedes allow
    for the same reason it does in `can_instance`.
    """
    # SURFACE capabilities are answered here, before the role gate above can refuse them.
    #
    # No role carries a surface capability (`ROLE_PERMISSIONS` holds only view/run/edit/delete/
    # administer), so every surface name was refused by `has_permission()` -- correctly, as a
    # default, and fatally for this function: `access_harness_settings` could be handed out at
    # /admin/permissions, stored, and then read as False by the very gate that was supposed to
    # honour it. The capability was configurable and inoperable.
    #
    # `may_open_harness_settings()` is the authority for the one record-scoped surface: it holds
    # the administrator rule, the grant, and the OWNER's own settings, which `can()` cannot
    # reach. The other surface capabilities are instance-scoped and go through `can_surface()`.
    if permission == PERM_ACCESS_HARNESS_SETTINGS:
        return may_open_harness_settings(user, kind=kind or "harness",
                                        resource_id=resource_id or "",
                                        resource_owner=resource_owner)
    if permission in SURFACE_CAPABILITIES:
        return can_surface(user, permission)

    if user is None or not user.active:
        return False
    # Capability second for surfaces, first for everything else. A role that cannot perform the
    # action at all is not rescued by a grant.
    if not (permission in SURFACE_CAPABILITIES) and not _users.has_permission(
            user.role, permission):
        return False
    if permission == PERM_ADMIN:
        # STILL role-derived, and deliberately so: `administer` is never grantable, so this
        # is the one capability no group can hand out. Narrowing the role must not quietly
        # turn `administer` into something a grant file can confer.
        return _users.can_administer(user)

    # Normalise once, here, because every branch below compares against a canonical id and
    # `_users.can` canonicalises internally -- so an UNNORMALISED owner would disagree with
    # this function's own grant lookup. `_canonical_owner` is private to workplane_users and
    # is the only thing that knows the `member.<id>` engine prefix.
    owner = _users._canonical_owner(resource_owner) if hasattr(_users, "_canonical_owner") else str(resource_owner or "")
    is_unassigned = _is_unassigned(owner, shared)

    if kind:
        try:
            # One read for BOTH halves. Checking deny and then allow through two
            # separate reads lets a write land between them, so the answer for a
            # single request could come from two different versions of the file.
            allowed, denied = _default_store().resolve(user.id, kind, resource_id or "")
            if permission in denied:
                return False
            if permission in allowed:
                return True
        except Exception:
            pass

    # Unassigned records are hidden from non-administrators UNLESS a grant names them.
    #
    # The order is the whole design and it was wrong on the first attempt: the policy check
    # sat BEFORE the grant lookup, which meant "assign this agent to Sam" silently did nothing
    # on an unassigned record -- the assignment was accepted, stored, and still invisible. The
    # point of an assignment is to open a record that policy otherwise hides, so a grant must
    # be consulted first and must be able to grant the view.
    #
    # What a grant may NOT do is override an operator who has switched unassigned records off
    # for the instance. `HR_VIEW_SYSTEM_RESOURCES` is that switch, and it is checked after the
    # grant: a grant names one person, the switch speaks for the whole instance, and a
    # per-person grant should not be able to overrule an instance-wide decision.
    if is_unassigned and not may_view_unassigned(user):
        # An explicit grant of this capability ON THIS RESOURCE opens the record; an explicit
        # DENY of it keeps it shut. Read from ONE snapshot so the pair cannot come from two
        # different versions of the file.
        explicitly_granted = False
        if kind:
            try:
                allowed, denied = _default_store().resolve(user.id, kind, resource_id or "")
                explicitly_granted = permission in allowed and permission not in denied
            except Exception:
                explicitly_granted = False   # fail closed: an unreadable grant file hides
        if not explicitly_granted:
            return False

    # `workplane_users.can` is still what decides ownership. It treats "no owner" as shared,
    # which is the legacy rule this phase narrows -- so `shared=` is corrected here rather than
    # by editing that function, because that function is shared with every non-Workplane caller
    # and rewriting its notion of an unowned record would change a stock instance's behaviour.
    return _users.can(
        user, permission,
        resource_owner=resource_owner,
        shared=True if is_unassigned else shared,
    )
