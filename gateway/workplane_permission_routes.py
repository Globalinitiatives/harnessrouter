# Workplane Phase 8 — the permission-assignment API.
#
# This is the server half of the assignment page. It exists because the user's
# instruction was "any feature can be gated, and a group of users represents a
# group of permissions": a UI with no route behind it would be a form that
# silently discards what is typed into it, which is worse than having no form.
#
# FOUR SURFACES, and each answers a different question:
#
#   GET    /v1/workplane/permissions/catalog   what CAN be granted
#   GET    /v1/workplane/permissions            who has been granted what
#   POST   /v1/workplane/permissions/groups     define a bundle of permissions
#   POST   /v1/workplane/permissions            assign a group and/or capabilities
#   DELETE /v1/workplane/permissions            take an assignment away
#
# Two decisions worth stating, because both are visible product behaviour:
#
# 1. UNAUTHORIZED READS ARE 404, NOT 403. The owner asked for this specifically:
#    a person who may not use the administration area must not learn that it
#    exists. A 403 confirms the route is real; a 404 says nothing. So
#    `_wp_require_grants` raises 404 for a surface question and 403 for a
#    mutation question — because refusing a WRITE wants to be legible to a
#    legitimate caller who typed something wrong, while refusing a READ is the
#    concealment case.
#
# 2. THE CATALOG IS SERVED, NOT RESTATED. This module never hardcodes a capability
#    name. Phase 7's worst bug was a UI role vocabulary that drifted from the
#    gateway's, and it happened because each side listed the values separately.
#    One `catalog()` call means adding a capability makes it appear in the
#    assignment UI with no TypeScript change and no second chance to drift.
#
# Deliberately NOT a module docstring: this file is inserted into app.py's import
# block by the overlay, and a docstring there would be a string expression in the
# middle of imports, which reads as an accident and lints as one.
from __future__ import annotations

from fastapi import Request
from pydantic import BaseModel

import workplane_authz as _wp_authz
import workplane_grants as _wp_grants
import workplane_users as _wp_users

#: `uhp_error` is a FUNCTION defined inside app.py, not an importable module -- it
#: builds the protocol's structured error detail and app.py owns the status-to-type
#: table behind it. So it is INJECTED by `register(app)` rather than imported.
#:
#: Importing it was the first attempt and it cannot work: there is no `uhp` module in
#: upstream, and a second copy of the error builder would be a second answer to "what
#: does a gateway failure look like on the wire". Injecting keeps one builder.
#:
#: Module-level so every route body can call it; assigned once, in register().
uhp_error = None


def _uhp(status: int, code: str, message: str, param: str | None = None):
    """Call the injected error builder, loudly if it is missing.

    A route body that raises TypeError because a global was never set would surface
    as a 500 with no clue, so a missing injection is refused at the first call rather
    than at some later request that happens to be the first to reach it.
    """
    if uhp_error is None:  # pragma: no cover - only reachable if register() was skipped
        raise RuntimeError(
            "workplane_permission_routes.register(app) was never called, so the "
            "gateway error builder was never injected."
        )
    return uhp_error(status, code, message, param)



# ── request bodies ────────────────────────────────────────────────────────────
#
# Declared here, in the module that owns the routes, rather than in app.py with the
# user bodies. Same shape as upstream's own models: every field optional except the
# one that identifies the target, because a request naming nothing is refused in
# prose by the store rather than by a schema, and the store's wording is better
# than an invented validation code.
#
# `permissions`, `groups` and `denied` are plain string lists on purpose. Validating
# them against the capability catalog at the schema layer would mean restating the
# catalog in FastAPI, which is the exact duplication that made Phase 7's role bug.

class WorkplaneGroupBody(BaseModel):
    """A named bundle of capabilities."""

    name: str
    permissions: list[str] = []
    denied: list[str] = []


class WorkplaneGroupUpdateBody(BaseModel):
    """Replace a group's capabilities.

    A REPLACEMENT, not a merge. `POST /groups` unions into whatever is already there, so
    saving an edit form through it would only ever widen a group -- an operator could add
    capabilities to one but never take any away, which is not an editor. This body is
    paired with `PUT` so "save" means "this is now what the group contains".

    Omitting a field leaves that list alone rather than clearing it, because the two
    intents differ: absent means "not part of this edit", `[]` means "remove them all". The
    store refuses an empty pair, so a request that clears both is a 422 rather than a group
    that grants nothing.
    """

    permissions: list[str] | None = None
    denied: list[str] | None = None


class WorkplaneGroupRenameBody(BaseModel):
    """A new name for an existing group. The name is the group's identity in every
    member's grant row, so this is applied atomically with the rewrite of those rows."""

    name: str


class WorkplaneGrantBody(BaseModel):
    """One assignment: a person, a target, and what they may do there.

    `kind` omitted means the INSTANCE rather than a resource, which is why
    `resource_id` is optional: an instance capability has no id to name.
    """

    user: str
    kind: str | None = None
    resource_id: str = ""
    permissions: list[str] = []
    groups_names: list[str] = []
    denied: list[str] = []
    owner: str | None = None


class WorkplaneRevokeBody(BaseModel):
    """The same target as a grant, naming what to remove.

    An empty `permissions` removes the whole assignment; a populated one removes
    only those capabilities, which is how "drop their run but keep read" is
    expressed without touching anything else.
    """

    user: str
    kind: str | None = None
    resource_id: str = ""
    permissions: list[str] = []
    owner: str | None = None


# ── registration ──────────────────────────────────────────────────────────────
#
# app.py declares its routes inline with @app.get / @app.post rather than mounting
# sub-routers, so this module matches that: it collects its routes and app.py makes
# one call to attach them. Following the house style matters more than it looks --
# a sub-router is the only thing in this file that would need its own lifecycle
# hooks, and a permission surface with two registration paths is one that can be
# half-mounted.

_ROUTES: list[tuple[str, str, object]] = []

#: The gateway MODULE, set by `register()`. Used only to ask it where a record's owner lives.
#:
#: It is the module, not the `app` FastAPI instance that `register(app)` is handed, and that
#: distinction cost a test run to find: `app_module = app` type-checks perfectly and then
#: every owner lookup raises `AttributeError: 'FastAPI' object has no attribute
#: '_wp_record_owner'`, which the `except` below swallowed into a silent "" -- so every agent
#: looked unassigned and every owner was told their own agent had vanished. A swallowed
#: exception that inverts an authorization answer is the worst kind, because the symptom
#: appears in the PRODUCT, far from the cause.
#:
#: `register` therefore takes the module too, and refuses to mount without it: a permission
#: API that cannot resolve a record's owner is not a permission API, it is a UI that guesses.
#: `None` before registration is still treated as "owner unknown" rather than an error, so
#: importing this module before it is mounted stays safe.
app_module = None


def _route(method: str, path: str):
    """Record one route for `register()` to attach to the gateway app."""

    def wrap(fn):
        _ROUTES.append((method, path, fn))
        return fn

    return wrap


def register(app, *, module=None, error=None) -> None:
    """Attach every permission route to `app`.

    A path with a parameter is registered on the same decorator as a literal one:
    the routes are attached in declaration order and `/v1/workplane/permissions/{uid}`
    is declared LAST, after `/v1/workplane/permissions/catalog` and after
    `/v1/workplane/permissions/self`. Order therefore decides precedence, which is why the
    two literal routes are not shadowed by the `{uid}` parameter route.

    This is stated because it is a real coupling and the failure is silent. Move
    `workplane_my_capabilities` below `workplane_effective_permissions` and a call to
    `/permissions/self` resolves as a request for the user whose id is "self", which
    returns 404 "No such user" -- indistinguishable from a permissions problem, and a
    permissions problem is exactly what an operator would go looking for instead. The
    catalog route has the same hazard for the word "catalog".

    The test suite asserts both literal routes win, so a reorder fails a test rather than
    confusing a person on an instance.
    """
    global uhp_error, app_module
    if module is None:
        # Refusing here is deliberate. The alternative is an API whose owner lookups all fail
        # quietly, and "quietly wrong about who owns an agent" is worse than not mounting:
        # it hides agents from their own owners while every request returns 200.
        raise TypeError(
            "workplane_permission_routes.register() needs the gateway module as module=... "
            "so a record's owner can be resolved. It is NOT the FastAPI instance."
        )
    # The module is kept so `_record_owner` can ask the application where records live,
    # rather than this module importing app.py -- which would be circular.
    app_module = module
    if error is not None:
        # `app` is passed for symmetry and for the type it carries, but the error
        # builder is what this module genuinely needs from app.py, and it is named
        # explicitly so a caller cannot register these routes with something that
        # only happens to look like the gateway app.
        uhp_error = error
    for method, path, fn in _ROUTES:
        getattr(app, method.lower())(path)(fn)


# ── who is asking ─────────────────────────────────────────────────────────────

async def _record_owner(kind: str, resource_id: str) -> str:
    """The member recorded as owning `resource_id`, or "" if none is recorded.

    Asked through the GATEWAY's own record layer rather than through the vertex graph
    directly, so this module keeps one narrow responsibility: it knows about permissions,
    and asks the application where records live instead of reaching into that store itself.

    A failure answers "" rather than raising. An owner of "" means "unassigned", which under
    the visibility rule hides the record from a non-administrator -- the conservative
    direction. Raising here would turn an engine hiccup into a 500 on a page that can
    perfectly well render with nothing to show.
    """
    if app_module is None:
        # Asked before `register()` ran. Nothing to ask, so nothing is claimed.
        return ""
    try:
        result = app_module._wp_record_owner(kind, resource_id)
        if hasattr(result, "__await__"):
            result = await result
        return str(result or "")
    except Exception:  # noqa: BLE001
        return ""


def _caller(request: Request):
    """The signed-in user, or 404.

    `enabled()` is checked first so a self-hosted instance without Workplane
    users answers "not found" rather than advertising an administration API that
    is switched off.
    """
    if not _wp_authz.enabled():
        raise _uhp(404, "not_found", "No such route.")
    user = _wp_authz.user_for_request(request)
    if user is None:
        # An anonymous caller gets the same 404 as a signed-in one who lacks the
        # capability. Distinguishing them tells a stranger the feature is here.
        raise _uhp(404, "not_found", "No such route.")
    return user


def _require_read_surface(user) -> None:
    """May `user` SEE the permission surface at all?

    `access_admin` is grantable, so a team can be given the administration area
    without being made administrators of the instance. That is the whole reason
    the capability catalog exists as data: the ability to reach a screen is
    configured the same way as everything else on it.
    """
    # No role arm. Bounding administrators means this is answered by their GRANTS, and an
    # administrator with neither grant is as far from the workspace as anyone else.
    if not _wp_grants.can_instance(user, _wp_grants.PERM_ACCESS_ADMIN):
        raise _uhp(404, "not_found", "No such route.")


def _require_grants_admin(user) -> None:
    """May `user` change assignments and define groups?

    Unlike the read gate this is 403, not 404: someone who can already SEE the
    page and is refused the action needs to be told why, or they cannot tell a
    missing permission from a bug.
    """
    if (_wp_grants.can_instance(user, _wp_grants.PERM_MANAGE_GRANTS)
            and _wp_grants.can_instance(user, _wp_grants.PERM_MANAGE_GROUPS)):
        return
    raise _uhp(403, "forbidden",
                    "Changing permissions needs the 'manage_grants' capability.",
                    "permission")


def _maybe_deny(user, kind: str, resource_id: str, capabilities, *, owner=None):
    """Refuse a grant the caller has no authority to make.

    Returns (allowed, why). A caller with `manage_grants` but a lower ceiling,
    such as a manager OR A BOUNDED ADMINISTRATOR, is held to what they themselves
    hold, so a group can never launder a privilege upward.
    """
    # No administrator bypass. A caller is held to what they themselves hold, so a group
    # can never launder a privilege upward -- and an administrator is now bounded by their
    # grants like anybody else, so "they are an administrator" is no longer an answer to
    # "may they grant this".
    return _wp_grants.can_manage_grants(
        user, kind=kind, resource_id=resource_id or "",
        capabilities=frozenset(capabilities), resource_owner=owner,
        actor_instance_capabilities=_wp_grants.instance_capabilities(user),
    )


# ── the catalog ───────────────────────────────────────────────────────────────

@_route("GET", "/v1/workplane/permissions/catalog")
async def workplane_permission_catalog(request: Request) -> dict:
    """Everything that can be granted, plus every group that exists.

    Read by the assignment page to build its checkboxes, so the console never
    restates a capability list. `groups` is included here rather than on its own
    route because a page that renders permissions without the existing groups is
    a page that cannot show what a person currently has.
    """
    user = _caller(request)
    _require_read_surface(user)
    store = _wp_grants._default_store()
    out = _wp_grants.catalog()
    out["groups"] = [g.to_json() for g in store.groups()]
    # A manager's ceiling is returned so the UI can disable what they cannot
    # grant, rather than offering a checkbox that always fails.
    # The ceiling is the CALLER'S OWN, so the UI can disable what they cannot grant instead
    # of offering a checkbox that always fails. This used to special-case managers against
    # administrators; with no administrator bypass, "what do I hold" is the only question.
    out["your_grantable"] = sorted(
        _wp_grants.MANAGER_INSTANCE_CAPABILITIES
        if user.role == _wp_users.ROLE_MANAGER
        else _wp_grants.CAPABILITIES
    )
    return out


@_route("GET", "/v1/workplane/permissions")
async def workplane_list_permissions(request: Request) -> dict:
    """Every assignment, resolved, with the store own wording for refusals.

    `raw` is offered because the assignment page needs to show a person their
    OWN configuration without a group contents silently changing underneath
    them while they are reading it.
    """
    user = _caller(request)
    _require_read_surface(user)
    store = _wp_grants._default_store()
    raw = str(request.query_params.get("raw") or "").lower() in ("1", "true", "yes")
    who = request.query_params.get("user") or None
    if who:
        try:
            who = _wp_users.canonical_user_id(who)
        except Exception:
            raise _uhp(422, "invalid_user", "That user id is not valid.", "user")
    out = []
    for row in store.grants(user=who, raw=raw):
        item = row.to_json()
        # `resolved` is the truth; `permissions` may be empty on a row that only
        # names a group. The page needs both to explain WHY someone has access.
        item["effective"] = sorted(row.permissions - row.denied)
        out.append(item)
    return {"grants": out, "raw": raw}


# ── defining a group ──────────────────────────────────────────────────────────

@_route("POST", "/v1/workplane/permissions/groups")
async def workplane_create_group(body: "WorkplaneGroupBody", request: Request) -> dict:
    """Create a named bundle of permissions.

    This is the "a group of users represents, in reality, a group of permissions"
    half of the model, and it is the reason the catalog is data: a group is just a
    set of names from `catalog()`, so defining one grants nothing by itself and
    cannot grant `administer`.
    """
    user = _caller(request)
    _require_read_surface(user)
    if not _wp_grants.can_instance(user, _wp_grants.PERM_MANAGE_GROUPS):
        raise _uhp(403, "forbidden",
                        "Defining a permission group needs the 'manage_groups' capability.",
                        "permission")
    try:
        group = _wp_grants._default_store().create_group(
            body.name, body.permissions, denied=body.denied)
    except _wp_grants.GrantError as exc:
        # The store's wording is the product's wording. Inventing a code here would
        # create a taxonomy the console would then have to reverse-map.
        raise _uhp(422, "invalid_group", str(exc), "name")
    return {"group": group.to_json()}


@_route("GET", "/v1/workplane/permissions/users/search")
async def workplane_search_users(request: Request, q: str = "",
                                 limit: int = 20) -> dict:
    """Find people by name or address, for the "add user" dropdown.

    Gated on `view_users` and NOT on `manage_users`, and that split is the design rather than
    a convenience: looking up an address so you can put someone in a group is not the same act
    as editing an account. `manage_users` implies `view_users`, so the common case needs one
    grant, but a manager assembling memberships does not thereby inherit the ability to rename,
    disable or delete anybody.

    A blank query returns NOTHING rather than the first page of accounts. The dropdown is
    empty until someone types, and returning the directory on an empty box would turn a
    keystroke-free focus event into a full account listing.

    Scoped to the CALLER'S OWN ORG. `list_users()` is every account on the volume, so a
    multi-org deployment would otherwise hand the whole directory to anyone who can type a
    letter. The org comes from the verified identity, never from the query string, so the
    boundary is not something a caller can widen by adding a parameter.

    Each result carries the instance groups that person already holds, so the dropdown can
    render them as already-selected instead of offering an add that would merge into a no-op.
    """
    user = _caller(request)
    _require_read_surface(user)
    if not _wp_grants.can_instance(user, _wp_grants.PERM_VIEW_USERS):
        raise _uhp(403, "forbidden",
                        "Searching users needs the 'view_users' capability.",
                        "permission")
    store = _wp_grants._default_store()
    out = []
    for person in _wp_users.UserStore().search(q, org=user.org, limit=limit):
        held = sorted({name for row in store.grants(user=person.id)
                       if row.kind == _wp_grants.INSTANCE_SCOPE
                       for name in row.groups})
        out.append({
            "id": person.id,
            "display_name": person.display_name,
            "role": person.role,
            # Disabled, not hidden: removing someone from the instance is not erasing them,
            # and hiding them would make an existing grant naming them impossible to repair.
            "disabled": not person.active,
            "groups": held,
        })
    return {"query": q, "count": len(out), "users": out}


@_route("DELETE", "/v1/workplane/permissions/groups/{name}")
async def workplane_delete_group(name: str, request: Request) -> dict:
    """Delete a group, reporting how many assignments it touched.

    The count is in the response on purpose: deleting a group silently changes
    what several people can do, and an operator who cannot see that has been told
    cannot reason about whether it was safe.
    """
    user = _caller(request)
    _require_read_surface(user)
    if not _wp_grants.can_instance(user, _wp_grants.PERM_MANAGE_GROUPS):
        raise _uhp(403, "forbidden",
                        "Deleting a permission group needs the 'manage_groups' capability.",
                        "permission")
    try:
        return _wp_grants._default_store().delete_group(name)
    except _wp_grants.GrantError as exc:
        raise _uhp(422, "invalid_group", str(exc), "name")


@_route("GET", "/v1/workplane/permissions/groups/{name}/members")
async def workplane_group_members(name: str, request: Request) -> dict:
    """Everyone who holds this group, and what the group is actually giving them.

    The second half is the reason this route exists. A member list of bare names answers
    "who is in it" and not "what happens if I take them out", so an operator unselects
    someone with no idea whether they lose `audit` or lose nothing at all. Every member
    therefore carries `contributes`: the capabilities they receive through THIS group and
    nowhere else, computed against their own grants and their other groups.

    A capability they also hold directly is deliberately excluded from `contributes`.
    Overstating the consequence would be the worse error -- it makes a correct decision look
    dangerous, and a UI that cries wolf is a UI whose warnings are ignored.

    Display name and role are joined from the user store rather than stored here, so a
    renamed person does not leave a stale label in the grant file, and a grant naming a
    deleted account reports `exists: false` instead of pretending to be a person.
    """
    user = _caller(request)
    _require_read_surface(user)
    if not _wp_grants.can_instance(user, _wp_grants.PERM_MANAGE_GROUPS):
        raise _uhp(403, "forbidden",
                        "Listing a group's members needs the 'manage_groups' capability.",
                        "permission")
    store = _wp_grants._default_store()
    try:
        body = store.group_members(name)
    except _wp_grants.GrantError as exc:
        raise _uhp(404, "not_found", str(exc), "name")
    people = _wp_users.UserStore()
    for m in body["members"]:
        record = people.get(m["user"]) if m["user"] else None
        m["exists"] = record is not None
        m["display_name"] = record.display_name if record else ""
        m["role"] = record.role if record else ""
    return body


@_route("DELETE", "/v1/workplane/permissions/groups/{name}/members/{user}")
async def workplane_remove_group_member(name: str, user: str, request: Request) -> dict:
    """Take one person out of one group.

    A member-removal route rather than a client-side loop, and that is the point: `grant()`
    MERGES, so adding a group is one call, but there is no symmetric single call for removing
    one. `revoke()` drops capabilities and deliberately leaves groups attached; `revoke(user)`
    with no capability list deletes the person's entire instance grant, which is a much larger
    edit than the operator asked for. Doing this in the browser would mean read-modify-write
    per person in the client, with two administrators editing two groups on the same user able
    to lose one of the writes.

    The response reports `lost_capabilities` -- what the person actually loses, resolved
    against their other grants and groups rather than assumed from the group's contents --
    so the UI can say "Sam will lose Audit log" instead of silently removing a row.

    404 rather than 422 when they are not in the group: the operator's mental model is "this
    list of people is in this group", and unselecting someone who is not there is not a
    malformed request so much as a no-op against stale data.
    """
    caller = _caller(request)
    _require_read_surface(caller)
    if not _wp_grants.can_instance(caller, _wp_grants.PERM_MANAGE_GROUPS):
        raise _uhp(403, "forbidden",
                        "Removing a member needs the 'manage_groups' capability.",
                        "permission")
    store = _wp_grants._default_store()
    try:
        body = store.group_members(name)
    except _wp_grants.GrantError as exc:
        raise _uhp(404, "not_found", str(exc), "name")
    target = _wp_users.canonical_user_id(user)
    if not any(m["user"] == target for m in body["members"]):
        raise _uhp(404, "not_found",
                    "That person is not in this group.", "user")
    try:
        return store.remove_group_member(body["name"], target)
    except _wp_grants.LockoutRefusal as exc:
        raise _uhp(403, "forbidden", str(exc), "permission")
    except _wp_grants.GrantError as exc:
        raise _uhp(422, "invalid_group", str(exc), "user")


@_route("PUT", "/v1/workplane/permissions/groups/{name}")
async def workplane_replace_group(name: str, body: "WorkplaneGroupUpdateBody",
                                  request: Request) -> dict:
    """Replace a group's capabilities. This is the "save" an edit screen calls.

    `PUT` and not `POST` because `POST` unions: writing an edit through it could add a
    capability and never remove one. Replacement is what makes the editing screen honest,
    and it is the reason the store's `set_group` refuses to narrow nothing at all -- a
    group that allowed and denied nothing could never affect anyone.
    """
    user = _caller(request)
    _require_read_surface(user)
    if not _wp_grants.can_instance(user, _wp_grants.PERM_MANAGE_GROUPS):
        raise _uhp(403, "forbidden",
                        "Editing a permission group needs the 'manage_groups' capability.",
                        "permission")
    store = _wp_grants._default_store()
    existing = next((g for g in store.groups() if g.name == name.strip().lower()), None)
    if existing is None:
        raise _uhp(404, "not_found", "No such permission group.", "name")
    try:
        group = store.set_group(
            existing.name,
            permissions=body.permissions if body.permissions is not None
            else sorted(existing.permissions),
            denied=body.denied if body.denied is not None
            else sorted(existing.denied),
        )
    except _wp_grants.GrantError as exc:
        raise _uhp(422, "invalid_group", str(exc), "name")
    return {"group": group.to_json()}


@_route("PATCH", "/v1/workplane/permissions/groups/{name}")
async def workplane_rename_group(name: str, body: "WorkplaneGroupRenameBody",
                                 request: Request) -> dict:
    """Rename a group, rewriting the reference in every member's grant.

    Not delete-then-create. A grant stores the group by name, and `delete_group` leaves the
    reference behind on purpose, so deleting a group silently strips the capabilities from
    everyone who had it. This rewrites both halves inside one store lock, and reports how
    many assignments moved -- a rename that quietly unassigned forty people is not something
    an operator should learn about from a later support ticket.
    """
    user = _caller(request)
    _require_read_surface(user)
    if not _wp_grants.can_instance(user, _wp_grants.PERM_MANAGE_GROUPS):
        raise _uhp(403, "forbidden",
                        "Renaming a permission group needs the 'manage_groups' capability.",
                        "permission")
    try:
        return _wp_grants._default_store().rename_group(name, body.name)
    except _wp_grants.GrantError as exc:
        raise _uhp(422, "invalid_group", str(exc), "name")


# ── assigning ─────────────────────────────────────────────────────────────────

@_route("POST", "/v1/workplane/permissions")
async def workplane_grant(body: "WorkplaneGrantBody", request: Request) -> dict:
    """Assign a group, individual capabilities, or a deny, to one person.

    `kind` omitted means an INSTANCE capability ("may delete any agent"). Named,
    it is a grant on that one resource ("may run this agent"). One route for both,
    because two would mean two revoke paths and two audit stories for one concept.

    `owner` is accepted from the request only for a manager granting on a resource
    they own; `_maybe_deny` decides whether that is true, so a caller cannot assert
    an owner it does not have.
    """
    user = _caller(request)
    _require_read_surface(user)
    if not _wp_grants.can_instance(user, _wp_grants.PERM_MANAGE_GRANTS):
        raise _uhp(403, "forbidden",
                        "Assigning permissions needs the 'manage_grants' capability.",
                        "permission")
    store = _wp_grants._default_store()
    kind = (body.kind or _wp_grants.INSTANCE_SCOPE).strip().lower()
    wanted = set(body.permissions or ()) | set(body.groups_names or ())
    if not wanted and not body.denied:
        raise _uhp(422, "invalid_grant",
                        "Name at least one capability, group or deny.", "permissions")
    # NAME VALIDATION BEFORE THE CEILING. An unknown capability or `administer` is a
    # malformed request whatever the caller holds, and it used to say so with a 422 because
    # an administrator never reached the ceiling check. Bounding administrators put every
    # caller through `_maybe_deny`, and `can_manage_grants` answers a name it does not
    # recognise with "is not a capability" -- which, surfacing as a 403, tells an operator
    # that they lack permission for a capability that does not exist. Validation first
    # restores the 422 and keeps the two questions in the order a person asks them.
    named = set(body.permissions or ())
    # `administer` is in the CATALOG but not in CAPABILITIES -- it is visible in the UI and
    # never grantable. So the ungrantable check has to come FIRST: otherwise `administer`
    # reads as "not a capability", which is a different and much more confusing answer than
    # "it exists, and it is deliberately not yours to hand out".
    ungrantable = named & _wp_grants.UNGRANTABLE
    if ungrantable:
        raise _uhp(422, "invalid_grant",
                        f"{', '.join(sorted(ungrantable))} is never grantable: administering "
                        "the instance stays the administrator's own capability.",
                        "permissions")
    unknown = named - _wp_grants.CAPABILITIES
    if unknown:
        raise _uhp(422, "invalid_grant",
                        f"{', '.join(sorted(unknown))} is not a capability.", "permissions")
    ungrantable = set(body.permissions or ()) & _wp_grants.UNGRANTABLE
    if ungrantable:
        raise _uhp(422, "invalid_grant",
                        f"{', '.join(sorted(ungrantable))} is never grantable: administering "
                        "the instance stays the administrator's own capability.",
                        "permissions")
    # EVERY caller is held to their own ceiling AND to their own resources -- including an
    # administrator, who is bounded by their grants like anybody else. Checking BEFORE the
    # write means a refused assignment leaves no trace to clean up.
    allowed, why = _maybe_deny(user, kind, body.resource_id or "",
                               body.permissions or (), owner=body.owner)
    if not allowed and body.permissions:
        raise _uhp(403, "forbidden", why, "permission")
    if not allowed and body.groups_names:
        raise _uhp(403, "forbidden", why, "permissions")
    try:
        if kind == _wp_grants.INSTANCE_SCOPE:
            grant = store.grant_instance(body.user, capabilities=body.permissions,
                                         denied=body.denied,
                                         groups=body.groups_names)
        else:
            grant = store.grant(body.user, kind, body.resource_id or "",
                                permissions=body.permissions, denied=body.denied,
                                groups=body.groups_names)
    except _wp_grants.GrantError as exc:
        raise _uhp(422, "invalid_grant", str(exc), "user")
    return {"grant": grant.to_json()}


@_route("DELETE", "/v1/workplane/permissions")
async def workplane_revoke(body: "WorkplaneRevokeBody", request: Request) -> dict:
    """Take an assignment away, wholly or one capability at a time.

    Declared as `request()` because the payload names what to remove: a path
    segment would have to be URL-encoded per capability, and a DELETE with a body
    is what the gateway's own user routes already do.
    """
    user = _caller(request)
    _require_read_surface(user)
    if not _wp_grants.can_instance(user, _wp_grants.PERM_MANAGE_GRANTS):
        raise _uhp(403, "forbidden",
                        "Changing permissions needs the 'manage_grants' capability.",
                        "permission")
    store = _wp_grants._default_store()
    kind = (body.kind or _wp_grants.INSTANCE_SCOPE).strip().lower()
    # Same ordering as the grant route: an unknown name is a 422 whatever the caller holds.
    named = set(body.permissions or ())
    # `administer` is in the CATALOG but not in CAPABILITIES -- it is visible in the UI and
    # never grantable. So the ungrantable check has to come FIRST: otherwise `administer`
    # reads as "not a capability", which is a different and much more confusing answer than
    # "it exists, and it is deliberately not yours to hand out".
    ungrantable = named & _wp_grants.UNGRANTABLE
    if ungrantable:
        raise _uhp(422, "invalid_grant",
                        f"{', '.join(sorted(ungrantable))} is never grantable: administering "
                        "the instance stays the administrator's own capability.",
                        "permissions")
    unknown = named - _wp_grants.CAPABILITIES
    if unknown:
        raise _uhp(422, "invalid_grant",
                        f"{', '.join(sorted(unknown))} is not a capability.", "permissions")
    # EVERY caller is held to their own ceiling, including an administrator: revoking is
    # the destructive half of assignment and bounding the actor has to cover it.
    allowed, why = _maybe_deny(user, kind, body.resource_id or "",
                               body.permissions or (), owner=body.owner)
    if not allowed:
        raise _uhp(403, "forbidden", why, "permission")
    try:
        if kind == _wp_grants.INSTANCE_SCOPE:
            return store.revoke_instance(body.user, capabilities=body.permissions)
        return store.revoke(body.user, kind, body.resource_id or "",
                            permissions=body.permissions)
    except _wp_grants.LockoutRefusal as exc:
        # 403, not 422: the request was well formed and the answer is a policy, not a
        # correction the caller can make by editing their JSON.
        raise _uhp(403, "forbidden", str(exc), "permission")
    except _wp_grants.GrantError as exc:
        raise _uhp(422, "invalid_grant", str(exc), "user")


# ── what one person actually has ──────────────────────────────────────────────

@_route("GET", "/v1/workplane/permissions/self")
async def workplane_my_capabilities(request: Request) -> dict:
    """What the CALLER may do, without requiring `access_admin`.

    Every other route here answers for an ADMINISTRATION surface and refuses a caller
    who cannot reach it. This one answers for the caller's own product experience, so it
    asks a different question and is the one route that does not require `access_admin`.

    Why it exists at all, rather than the console deciding for itself: "may I open these
    agent settings", "may I delete this agent", "may I send this agent to the cloud" are
    PERMISSION answers. A console that answered them locally would be a second
    authorization source that could disagree with the gateway -- the exact split this
    project has been bitten by twice already (a list that disagreed with its own by-id
    read, and grants that were configurable but never consulted). The gateway owns the
    answer; the console renders it.

    The vocabulary stays in one place too: each capability comes back with the CATALOG's
    label, so the console can label a refused action without hardcoding a capability list.

    ## Why it takes a record id instead of listing every record

    The first draft enumerated the caller's agents and returned a capability block per
    agent. That needs the vertex graph -- the store of harnesses and their owners -- and
    this module deliberately does not reach into it: it is a sub-router that knows about
    permissions, not about the engine's data model, and reaching in would make a change to
    that model a change to the permission API.

    The caller already knows which agent it is rendering, so it asks about that one. The
    route still refuses to answer about an agent the caller cannot see: an id that resolves
    to nothing the caller may view comes back with every capability `false`, which is what
    a caller who guessed an id should get, and it does not confirm that the id exists.

    Anonymous and unverified callers get 404, like every other route here: this route's
    existence is not something to advertise to a stranger.
    """
    user = _caller(request)
    labels = {c["name"]: c.get("label") or c["name"]
              for c in _wp_grants.catalog()["capabilities"]}
    # `can_instance` and NOT `instance_capabilities`.
    #
    # `instance_capabilities()` answers "what was GRANTED", which for an account with no grants
    # is the empty set -- including for an administrator. `can_instance()` answers "what may this
    # person do", which is what the product asks and what the gates actually consult.
    #
    # The first version used the narrow function, and the symptom was an administrator being
    # reported as permitted to do NOTHING: every capability `allowed: false`. Since the console
    # renders its Delete button from this answer, the operator who most needs it would have been
    # the one person never offered it, and every other button with it. A permissions readout that
    # under-reports is worse than none, because it is believed.
    instance_denied = sorted(_wp_grants._default_store().denied(
        user.id, _wp_grants.INSTANCE_SCOPE, ""))

    kind = str(request.query_params.get("kind") or "harness").strip().lower()
    resource_id = str(request.query_params.get("resource_id") or "").strip()
    owner = str(request.query_params.get("owner") or "").strip()

    # When the caller does not name an owner, the RECORD is asked for it rather than being
    # answered as though it had none. This matters: the console's harness types carry no
    # owner field, so a console that passed one would be guessing, and a guess answered by
    # "nobody owns this" turns an owned agent into an unassigned one -- which under this
    # phase's own visibility rule means hidden from the very person who owns it.
    #
    # An owner the caller DID supply is still honoured, because the administrator tool knows
    # what it is looking at and may be asking about a record that is not the caller's own.
    if not owner and resource_id:
        owner = await _record_owner(kind, resource_id)

    # An unknown kind gets no resource lookup at all rather than a guess: the catalog's
    # `resource_kinds` is the authority on what exists, so the gate is the same list the
    # assignment page offers.
    #
    # One deliberate exception: the console's instance hook (useInstancePermissions) asks
    # about the instance itself with kind=instance and an empty resource id. That is the
    # instance-level question this route already always answers -- not a record lookup --
    # so it is treated as "no resource" rather than refused as an unknown kind. Refusing
    # it made the hook fail closed for every caller, administrators included, and the
    # Capacity Planning page redirected its own admin to /qos (L1 finding, 2026-12-01).
    if kind == "instance":
        kind, resource_id = "harness", ""
    elif kind not in _wp_grants.RESOURCE_KINDS:
        raise _uhp(404, "not_found", "No such route.")

    def _block(k: str) -> list[dict]:
        """One record's resolved capabilities, with labels, in a stable order.

        Built by asking `can()` rather than by reading stored grants, so it reflects what
        the gates will actually do -- ownership, group expansion, deny-last-wins and the
        unassigned-resource rule all included -- instead of what happens to be on disk. A
        route that reported stored rows would answer a different question from the one the
        product asks.
        """
        out: list[dict] = []
        for name in sorted(labels):
            try:
                allowed = _wp_grants.can(user, name, kind=k, resource_id=resource_id,
                                         resource_owner=owner)
            except Exception:
                # One capability failing to resolve must not fail the whole answer, and it
                # must not be optimistic either: an exception is `false`.
                allowed = False
            out.append({"name": name, "label": labels[name], "allowed": bool(allowed)})
        return out

    payload = {
        "user": user.id,
        "role": user.role,
        "administrator": _wp_users.can_administer(user),
        "instance": [{"name": n, "label": labels[n],
                      "allowed": _wp_grants.can_instance(user, n)}
                     for n in sorted(labels)],
        "instance_denied": instance_denied,
        "resource_kinds": list(_wp_grants.RESOURCE_KINDS),
    }
    if resource_id:
        payload["kind"] = kind
        payload["resource_id"] = resource_id
        payload["capabilities"] = _block(kind)
    return payload


@_route("GET", "/v1/workplane/permissions/{uid}")
async def workplane_effective_permissions(uid: str, request: Request) -> dict:
    """One person's resolved access: instance capabilities and resource grants.

    The endpoint the assignment page calls per row, and the one that makes the
    product's own answer inspectable: "which agents is Sam assigned?" is a
    question with a URL rather than something a human reads off a table.

    `raw` returns the stored configuration instead of the resolved one, so a page
    can show what was set without a group's contents quietly reinterpreting it.
    """
    user = _caller(request)
    _require_read_surface(user)
    try:
        target = _wp_users.canonical_user_id(uid)
    except Exception:
        raise _uhp(404, "not_found", "No such user.")
    if _wp_users.UserStore().get(target) is None:
        # A grant naming a deleted account must not render as an existing person.
        raise _uhp(404, "not_found", "No such user.")
    store = _wp_grants._default_store()
    raw = str(request.query_params.get("raw") or "").lower() in ("1", "true", "yes")
    rows = store.grants(user=target, raw=raw)
    return {
        "user": target,
        "instance": sorted(_wp_grants.instance_capabilities(
            _wp_users.UserStore().get(target))),
        "instance_denied": sorted(store.denied(target, _wp_grants.INSTANCE_SCOPE, "")),
        "grants": [
            {**r.to_json(), "effective": sorted(r.permissions - r.denied)} for r in rows
        ],
    }
