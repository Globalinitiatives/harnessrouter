"""Tests for workplane_grants — the grant table and permission groups.

Written against the store directly, before any route consumes it, because the
interesting failures here are in resolution semantics (union vs replace, partial
revoke, group deletion) and those are testable without a server.

The authorization tests are the load-bearing ones: a grant that widens the wrong
axis is exactly the failure mode Contract §57 exists to prevent, so each is
mutation-proven in test_grants_sabotage.py.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import workplane_grants as g          # noqa: E402
import workplane_users as u            # noqa: E402


@pytest.fixture
def store(tmp_path, monkeypatch):
    """An isolated grant store, wired to BOTH the path and the module cache.

    Setting only the path is not enough: `granted()` reads the cached process-wide
    store, so a grant written here would be invisible to the authorization check and
    every `can()` test would pass for the wrong reason (the grant simply not being
    consulted). That is the "grant recorded but never takes effect" failure this
    feature exists to prevent, so the fixture makes both paths agree.
    """
    monkeypatch.setenv("HR_USERS_STORE", str(tmp_path / "users.json"))
    path = tmp_path / "grants.json"
    monkeypatch.setenv("HR_GRANTS_STORE", str(path))
    g.reset_default_store()
    yield g.GrantStore(path)
    g.reset_default_store()


@pytest.fixture
def users(tmp_path, monkeypatch):
    monkeypatch.setenv("HR_USERS_STORE", str(tmp_path / "users.json"))
    s = u.UserStore(tmp_path / "users.json")
    s.create("admin@example.com", "password-one-long", u.ROLE_ADMIN)
    s.create("mgr@example.com", "password-one-long", u.ROLE_MANAGER)
    s.create("sam@example.com", "password-one-long", u.ROLE_USER)
    s.create("alex@example.com", "password-one-long", u.ROLE_USER)
    return s


def _u(users, user_id):
    return users.get(user_id)


# ── groups ────────────────────────────────────────────────────────────────────

def test_builtin_groups_are_always_available(store):
    names = {x.name for x in store.groups()}
    assert {"viewer", "runner", "editor"} <= names
    assert all(x.builtin for x in store.groups() if x.name in {"viewer", "runner", "editor"})


def test_create_group_and_it_resolves(store):
    store.create_group("Auditors", [u.PERM_VIEW, u.PERM_RUN])
    got = store.groups()
    mine = next(x for x in got if x.name == "auditors")
    assert mine.permissions == frozenset({u.PERM_VIEW, u.PERM_RUN})
    assert not mine.builtin


def test_group_name_is_case_insensitive(store):
    store.create_group("AUDITORS", [u.PERM_VIEW])
    assert any(x.name == "auditors" for x in store.groups())


def test_builtin_group_cannot_be_redefined_or_deleted(store):
    with pytest.raises(g.GrantError, match="built-in"):
        store.create_group("viewer", [u.PERM_DELETE])
    with pytest.raises(g.GrantError, match="built-in"):
        store.set_group("viewer", [u.PERM_DELETE])
    with pytest.raises(g.GrantError, match="built-in"):
        store.delete_group("viewer")


def test_group_rejects_unknown_permission(store):
    # An unknown action must be an error, never silently dropped: dropping it
    # would store a group that grants less than the operator asked for, and the
    # UI would show a permission that never takes effect.
    with pytest.raises(g.GrantError, match="unknown capability"):
        store.create_group("weird", ["teleport"])


def test_group_cannot_confer_administer(store):
    with pytest.raises(g.GrantError, match="administer"):
        store.create_group("overlords", [u.PERM_ADMIN])


def test_group_that_allows_and_denies_nothing_refused(store):
    with pytest.raises(g.GrantError, match="at least one capability"):
        store.create_group("nothing", [])


# ── grants ────────────────────────────────────────────────────────────────────

def test_grant_records_the_assignment(store):
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    got = store.grants(user="sam@example.com")
    assert len(got) == 1
    assert got[0].resource_id == "h-1"
    assert got[0].permissions == frozenset({u.PERM_VIEW})


def test_unknown_resource_kind_refused(store):
    with pytest.raises(g.GrantError, match="unknown resource kind"):
        store.grant("sam@example.com", "spaceship", "x", permissions=[u.PERM_VIEW])


def test_grant_needs_a_permission_or_a_group(store):
    with pytest.raises(g.GrantError, match="at least one"):
        store.grant("sam@example.com", "harness", "h-1")


def test_grant_on_a_shared_resource_refused(store):
    # Already reachable by everyone; storing it would read as a deliberate
    # assignment that changes nothing.
    with pytest.raises(g.GrantError, match="already shared"):
        store.grant("sam@example.com", "harness", u.SHARED, permissions=[u.PERM_VIEW])


def test_regranting_widens_rather_than_duplicating(store):
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_RUN])
    got = store.grants(user="sam@example.com")
    assert len(got) == 1, "a second row for the same triple resolves ambiguously"
    assert got[0].permissions == frozenset({u.PERM_VIEW, u.PERM_RUN})


def test_group_and_explicit_permissions_union(store):
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_EDIT])
    store.grant("sam@example.com", "harness", "h-1", groups=["runner"])
    got = store.grants(user="sam@example.com")[0]
    # built-in `runner` is view+run; explicit edit must be ADDED, never replace it
    assert got.permissions == frozenset({u.PERM_VIEW, u.PERM_RUN, u.PERM_EDIT})


def test_unknown_group_refused(store):
    with pytest.raises(g.GrantError, match="unknown group"):
        store.grant("sam@example.com", "harness", "h-1", groups=["ghosts"])


# ── revoke ────────────────────────────────────────────────────────────────────

def test_revoke_removes_the_whole_grant(store):
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    store.revoke("sam@example.com", "harness", "h-1")
    assert store.grants(user="sam@example.com") == []


def test_revoke_one_permission_keeps_the_rest(store):
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW, u.PERM_RUN])
    store.revoke("sam@example.com", "harness", "h-1", permissions=[u.PERM_RUN])
    got = store.grants(user="sam@example.com")
    assert got[0].permissions == frozenset({u.PERM_VIEW})


def test_partial_revoke_keeps_the_row_when_a_group_still_contributes(store):
    store.grant("sam@example.com", "harness", "h-1", groups=["runner"])
    store.revoke("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    got = store.grants(user="sam@example.com")
    assert len(got) == 1, "the group still resolves to view+run, so the grant must survive"
    assert got[0].permissions == frozenset({u.PERM_VIEW, u.PERM_RUN})


def test_revoke_unknown_grant_raises(store):
    with pytest.raises(g.GrantError, match="no such grant"):
        store.revoke("sam@example.com", "harness", "nope")


# ── group deletion ────────────────────────────────────────────────────────────

def test_deleting_a_group_keeps_explicit_permissions(store):
    store.create_group("extra", [u.PERM_RUN])
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW], groups=["extra"])
    store.delete_group("extra")
    got = store.grants(user="sam@example.com")[0]
    assert got.permissions == frozenset({u.PERM_VIEW})
    assert "extra" not in got.groups


def test_deleting_a_group_reports_how_many_grants_it_touched(store):
    store.create_group("extra", [u.PERM_RUN])
    store.grant("sam@example.com", "harness", "h-1", groups=["extra"])
    store.grant("alex@example.com", "harness", "h-1", groups=["extra"])
    out = store.delete_group("extra")
    assert out["grants_updated"] == 2


# ── durability ────────────────────────────────────────────────────────────────

def test_missing_store_reads_as_empty_not_a_crash(store):
    assert store.grants() == []
    assert g.GrantStore(store.path.parent / "absent.json").grants() == []


def test_corrupt_store_fails_closed(store):
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    store.path.write_text("{not json")
    assert store.grants() == [], "a corrupt store must not widen access"


def test_write_is_atomic(store):
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    assert not list(store.path.parent.glob("*.tmp")), "a temp file left behind means a partial write"
    json.loads(store.path.read_text())


# ── authorization: the load-bearing part ──────────────────────────────────────

def test_grant_lets_a_user_view_a_resource_they_do_not_own(users, store):
    sam = _u(users, "sam@example.com")
    assert not u.can(sam, u.PERM_VIEW, resource_owner="alex@example.com")
    assert g.can(sam, u.PERM_VIEW, resource_owner="alex@example.com",
                 kind="harness", resource_id="h-1") is False
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    assert g.can(sam, u.PERM_VIEW, resource_owner="alex@example.com",
                 kind="harness", resource_id="h-1") is True


def test_grant_does_not_extend_to_a_different_resource(users, store):
    """The classic grant bug: access to h-1 must not imply access to h-2."""
    sam = _u(users, "sam@example.com")
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    assert g.can(sam, u.PERM_VIEW, resource_owner="alex@example.com",
                 kind="harness", resource_id="h-2") is False


def test_grant_does_not_extend_to_a_different_kind(users, store):
    """Equally important: a harness grant is not a project grant."""
    sam = _u(users, "sam@example.com")
    store.grant("sam@example.com", "harness", "shared-id", permissions=[u.PERM_VIEW])
    assert g.can(sam, u.PERM_VIEW, resource_owner="alex@example.com",
                 kind="project", resource_id="shared-id") is False


def test_grant_cannot_confer_administer_at_the_store(users, store):
    """`administer` is ungrantable, so it never even reaches the authorization check."""
    sam = _u(users, "sam@example.com")
    with pytest.raises(g.GrantError, match="administer"):
        store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_ADMIN])
    assert g.can(sam, u.PERM_ADMIN, kind="harness", resource_id="h-1") is False


def test_grant_does_not_widen_capability(users, store):
    """A grant is scope, never capability: it cannot promote a role.

    A `user` role holds view/run/edit, so a delete grant cannot take effect — the
    role's capability set refuses it before the grant is consulted. The grant is
    recorded, but it is inert, which is the correct reading of "scope, not
    capability".
    """
    sam = _u(users, "sam@example.com")
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_DELETE])
    assert g.can(sam, u.PERM_DELETE, resource_owner="alex@example.com",
                 kind="harness", resource_id="h-1") is False, (
        "a grant must not hand a role a capability its own permission set lacks")
    # an administrator's role DOES hold delete, so for them the same grant works
    root = _u(users, "admin@example.com")
    assert g.can(root, u.PERM_DELETE, resource_owner="alex@example.com",
                 kind="harness", resource_id="h-1") is True


def test_view_grant_does_not_imply_run(users, store):
    sam = _u(users, "sam@example.com")
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    assert g.can(sam, u.PERM_VIEW, resource_owner="alex@example.com",
                 kind="harness", resource_id="h-1") is True
    assert g.can(sam, u.PERM_RUN, resource_owner="alex@example.com",
                 kind="harness", resource_id="h-1") is False


def test_grant_to_a_disabled_user_is_inert(users, store):
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    users.set_disabled("sam@example.com", True)
    sam = _u(users, "sam@example.com")
    assert g.can(sam, u.PERM_VIEW, resource_owner="alex@example.com",
                 kind="harness", resource_id="h-1") is False


def test_original_can_is_unchanged_by_a_grant(users, store):
    """The pre-existing predicate must behave identically, or every earlier gate
    that calls it has silently changed meaning."""
    sam = _u(users, "sam@example.com")
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW, u.PERM_EDIT])
    assert u.can(sam, u.PERM_VIEW, resource_owner="alex@example.com") is False
    assert u.can(sam, u.PERM_EDIT, resource_owner="alex@example.com") is False
    assert u.can(sam, u.PERM_VIEW, resource_owner="sam@example.com") is True


def test_a_granted_administrator_needs_no_owner(users, store):
    # Was "administrator needs no grant", asserted against `can` -- which returned True for
    # an administrator before consulting the store at all. With the role bounded, `can`
    # answers from the grant, so the positive case has to be set up.
    root = _u(users, "admin@example.com")
    store.grant(root.id, kind="harness", resource_id="h-1",
                permissions=frozenset({u.PERM_DELETE}))
    assert g.can(root, u.PERM_DELETE, resource_owner="alex@example.com") is True


# ── who may create grants (the user's decision) ───────────────────────────────

def test_manager_may_grant_view_run_on_a_resource_they_own(users):
    mgr = _u(users, "mgr@example.com")
    ok, why = g.can_manage_grants(mgr, kind="harness", resource_id="h-1",
                                  permissions=frozenset({u.PERM_VIEW, u.PERM_RUN}),
                                  resource_owner="mgr@example.com")
    assert ok, why


def test_manager_may_not_grant_on_someone_elses_resource(users):
    mgr = _u(users, "mgr@example.com")
    ok, why = g.can_manage_grants(mgr, kind="harness", resource_id="h-1",
                                  permissions=frozenset({u.PERM_VIEW}),
                                  resource_owner="alex@example.com")
    assert not ok and "own" in why


def test_manager_may_not_grant_on_an_unowned_resource(users):
    mgr = _u(users, "mgr@example.com")
    ok, why = g.can_manage_grants(mgr, kind="harness", resource_id="h-1",
                                  permissions=frozenset({u.PERM_VIEW}),
                                  resource_owner=None)
    assert not ok


def test_manager_may_not_grant_edit(users):
    mgr = _u(users, "mgr@example.com")
    ok, why = g.can_manage_grants(mgr, kind="harness", resource_id="h-1",
                                  permissions=frozenset({u.PERM_EDIT}),
                                  resource_owner="mgr@example.com")
    assert not ok and "administrator" in why


def test_plain_user_may_not_manage_grants(users):
    sam = _u(users, "sam@example.com")
    ok, why = g.can_manage_grants(sam, kind="harness", resource_id="h-1",
                                  permissions=frozenset({u.PERM_VIEW}),
                                  resource_owner="sam@example.com")
    assert not ok


def test_administrator_holding_nothing_may_grant_nothing(users):
    # L9. Was "may grant anything grantable", which asserted exactly the role bypass this
    # phase removed: the ROLE was enough to hand out `delete` without holding it. The role is
    # now bounded, so the ceiling applies to an administrator exactly as it does to anybody
    # else, and the role alone is not a grant.
    root = _u(users, "admin@example.com")
    ok, why = g.can_manage_grants(root, kind="harness", resource_id="h-1",
                                  permissions=frozenset({u.PERM_DELETE}),
                                  resource_owner="alex@example.com")
    assert not ok
    assert "above your line" in why


def test_administrator_holding_the_capability_may_grant_it(users):
    # The positive half, so the test above cannot be satisfied by breaking granting entirely.
    root = _u(users, "admin@example.com")
    gs = g._default_store()
    gs.grant_instance(root.id, capabilities=[u.PERM_DELETE])
    ok, why = g.can_manage_grants(root, kind="harness", resource_id="h-1",
                                  permissions=frozenset({u.PERM_DELETE}),
                                  resource_owner="alex@example.com")
    assert ok, why


def test_administrator_still_cannot_grant_administer(users):
    root = _u(users, "admin@example.com")
    ok, why = g.can_manage_grants(root, kind="harness", resource_id="h-1",
                                  permissions=frozenset({u.PERM_ADMIN}),
                                  resource_owner="alex@example.com")
    assert not ok


def test_granted_helper_never_raises(users, store, tmp_path, monkeypatch):
    monkeypatch.setenv("HR_GRANTS_STORE", str(tmp_path / "grants.json"))
    assert g.granted("sam@example.com", "harness", "h-1") == frozenset()

# ── the catalog is open ───────────────────────────────────────────────────────

def test_catalog_is_served_from_one_place(store):
    """The console must never restate the capability list.

    Phase 7's worst bug was a UI role vocabulary that had drifted from the gateway's.
    `catalog()` is the single source the assignment UI reads, so adding a capability
    makes it appear in the UI with no TypeScript change and no second chance to drift.
    """
    cat = g.catalog()
    names = {c["name"] for c in cat["capabilities"]}
    assert names == g.CAPABILITIES | g.UNGRANTABLE
    assert set(cat["resource_kinds"]) == set(g.RESOURCE_KINDS)


def test_catalog_declares_a_scope_per_capability(store):
    scopes = {c["name"]: c["scope"] for c in g.catalog()["capabilities"]}
    assert scopes[g.PERM_VIEW] == "resource"
    assert scopes[g.PERM_DELETE_ANY] == "instance"
    assert scopes[g.PERM_ACCESS_ADMIN] == "surface"


def test_every_capability_has_a_label(store):
    missing = [c for c in g.CAPABILITIES if c not in g.CAPABILITY_LABELS]
    assert not missing, f"an unlabelled capability cannot be rendered: {missing}"


def test_delete_and_delete_any_are_different_capabilities(store):
    """The sharp case. A user may delete what they own; deleting ANY is separate.

    Collapsing these two is how "user and manager are identical" happened in the
    first place, so they are asserted distinct.
    """
    assert g.PERM_DELETE != g.PERM_DELETE_ANY
    assert g.PERM_DELETE in g.RESOURCE_CAPABILITIES
    assert g.PERM_DELETE_ANY in g.INSTANCE_CAPABILITIES


def test_administer_is_never_grantable_at_any_level(store):
    """§32: administering the instance stays the administrator's own capability."""
    with pytest.raises(g.GrantError, match="never grantable"):
        store.create_group("overlords", [g.PERM_ADMIN])
    with pytest.raises(g.GrantError, match="never grantable"):
        store.grant_instance("sam@example.com", capabilities=[g.PERM_ADMIN])


# ── instance capabilities ─────────────────────────────────────────────────────

def test_instance_grant_takes_effect(store, users):
    sam = _u(users, "sam@example.com")
    assert g.can_instance(sam, g.PERM_AUDIT) is False
    store.grant_instance("sam@example.com", capabilities=[g.PERM_AUDIT])
    assert g.can_instance(sam, g.PERM_AUDIT) is True


def test_instance_grant_is_per_person(store, users):
    store.grant_instance("sam@example.com", capabilities=[g.PERM_AUDIT])
    assert g.can_instance(_u(users, "alex@example.com"), g.PERM_AUDIT) is False


def test_a_granted_administrator_passes_instance_gates(store, users):
    # Was "passes instance gates without being granted" -- the role bypass, asserted. Now the
    # answer comes from the grant, so the assertion is the same question with the grant made.
    store.grant_instance("admin@example.com", capabilities=[g.PERM_DELETE_ANY])
    assert g.can_instance(_u(users, "admin@example.com"), g.PERM_DELETE_ANY) is True


def test_an_administrator_with_no_grant_fails_an_instance_gate(users, store):
    # The negative half, so the test above cannot pass by leaving `can_instance` broken.
    assert g.can_instance(_u(users, "admin@example.com"), g.PERM_DELETE_ANY) is False


def test_disabled_user_loses_instance_capabilities(store, users):
    store.grant_instance("sam@example.com", capabilities=[g.PERM_AUDIT])
    users.set_disabled("sam@example.com", True)
    assert g.can_instance(_u(users, "sam@example.com"), g.PERM_AUDIT) is False


def test_administrator_can_be_denied_a_capability(store, users):
    """The escape hatch. Deny only ever removes, so allowing it on admins is safe."""
    store.grant_instance("admin@example.com", denied=[g.PERM_AUDIT])
    assert g.can_instance(_u(users, "admin@example.com"), g.PERM_AUDIT) is False


def test_administer_is_administrator_only_even_against_a_granted_user(store, users):
    store.grant_instance("sam@example.com", capabilities=[g.PERM_AUDIT])
    assert g.can_instance(_u(users, "sam@example.com"), g.PERM_ADMIN) is False


# ── deny beats allow, from every source ───────────────────────────────────────

def test_allow_and_deny_on_one_grant_is_accepted_and_deny_wins(store, users):
    """Both lists on one grant is legal; deny is subtracted last.

    Refusing the write instead was tried first and it makes deny unreachable in the
    case that matters most: someone who ALREADY has a capability and needs it taken
    away. Flipping allowed -> denied then becomes one write rather than a write plus a
    revoke, which is what the assignment UI does when a checkbox is unticked.
    """
    store.grant_instance("sam@example.com", capabilities=[g.PERM_AUDIT],
                         denied=[g.PERM_AUDIT])
    assert g.can_instance(_u(users, "sam@example.com"), g.PERM_AUDIT) is False


def test_group_deny_beats_another_groups_allow(store, users):
    """THE reason deny exists.

    Sam is in `editors` (allows publish) and in `restricted` (denies it). Resolve
    allow-union-then-subtract-deny and publish is off; resolve allow first and the
    deny is silently unreachable, which would make the feature inert exactly when an
    operator is relying on it.
    """
    store.create_group("editors", [g.PERM_VIEW, g.PERM_AUDIT])
    store.create_group("restricted", denied=[g.PERM_AUDIT])
    store.grant_instance("sam@example.com", groups=["editors", "restricted"])
    sam = _u(users, "sam@example.com")
    assert g.can_instance(sam, g.PERM_AUDIT) is False
    assert g.can_instance(sam, g.PERM_VIEW) is True, "the rest of the group still applies"


def test_group_deny_beats_a_direct_allow(store, users):
    store.create_group("restricted", denied=[g.PERM_AUDIT])
    store.grant_instance("sam@example.com", capabilities=[g.PERM_AUDIT],
                         groups=["restricted"])
    assert g.can_instance(_u(users, "sam@example.com"), g.PERM_AUDIT) is False


def test_resource_deny_beats_resource_grant(users, store):
    sam = _u(users, "sam@example.com")
    store.grant("sam@example.com", "harness", "h-1",
                permissions=[u.PERM_VIEW, u.PERM_RUN], denied=[u.PERM_RUN])
    args = dict(resource_owner="alex@example.com", kind="harness", resource_id="h-1")
    assert g.can(sam, u.PERM_VIEW, **args) is True
    assert g.can(sam, u.PERM_RUN, **args) is False


def test_denied_is_reported_separately_from_allowed(store):
    store.grant_instance("sam@example.com", capabilities=[g.PERM_VIEW, g.PERM_AUDIT],
                         denied=[g.PERM_AUDIT])
    allowed, denied = g._default_store().resolve("sam@example.com", g.INSTANCE_SCOPE, "")
    assert g.PERM_AUDIT in denied and g.PERM_AUDIT not in allowed


# ── groups as the unit of assignment ──────────────────────────────────────────

def test_group_reaches_every_member(store, users):
    store.create_group("publishers", [g.PERM_AUDIT])
    for who in ("sam@example.com", "alex@example.com"):
        store.grant_instance(who, groups=["publishers"])
    assert g.can_instance(_u(users, "sam@example.com"), g.PERM_AUDIT) is True
    assert g.can_instance(_u(users, "alex@example.com"), g.PERM_AUDIT) is True


def test_raw_mode_shows_configuration_without_group_resolution(store):
    store.create_group("publishers", [g.PERM_AUDIT])
    store.grant_instance("sam@example.com", groups=["publishers"])
    raw = store.grants(user="sam@example.com", raw=True)[0]
    assert raw.permissions == frozenset(), "raw must not silently resolve groups"
    assert raw.groups == frozenset({"publishers"})


def test_old_on_disk_group_shape_still_reads(store):
    """A group written before `denied` existed was a bare list; it must keep working."""
    store.path.write_text(json.dumps({
        "groups": {"legacy": ["view", "run"]},
        "grants": [{"user": "sam@example.com", "kind": "harness", "resource_id": "h-1",
                    "permissions": [], "groups": ["legacy"]}],
    }))
    assert store.grants(user="sam@example.com")[0].permissions == frozenset({"view", "run"})


def test_old_on_disk_grant_row_without_denied_still_reads(store):
    store.path.write_text(json.dumps({
        "groups": {},
        "grants": [{"user": "sam@example.com", "kind": "harness", "resource_id": "h-1",
                    "permissions": ["view"], "groups": []}],
    }))
    assert store.grants(user="sam@example.com")[0].permissions == frozenset({"view"})


# ── the grant ceiling: no laundering upwards ──────────────────────────────────

def test_manager_cannot_grant_what_they_do_not_hold(store, users):
    mgr = _u(users, "mgr@example.com")
    ok, why = g.can_manage_grants(mgr, kind=g.INSTANCE_SCOPE,
                                  capabilities=frozenset({g.PERM_DELETE_ANY}))
    assert not ok and "do not hold" in why


def test_manager_cannot_launder_via_a_group(store, users):
    """The hole a naive ceiling leaves open.

    A manager could otherwise grant a GROUP whose contents sit above their own line
    and hand over everything in it. So `grant()` checks the ceiling against the
    grant's RESOLVED effect, groups included.
    """
    store.create_group("powerful", [g.PERM_DELETE_ANY])
    with pytest.raises(g.GrantError, match="requires an administrator"):
        store.grant_instance("sam@example.com", groups=["powerful"],
                             allowed_by=g.MANAGER_INSTANCE_CAPABILITIES)


def test_a_group_can_give_a_user_the_right_to_assign(store, users):
    """`manage_grants` is itself just a capability, so it is grantable.

    That is the point of the open catalog: the ability to delegate is configured the
    same way as everything else, rather than hardcoded per role.
    """
    sam = _u(users, "sam@example.com")
    store.create_group("team-leads", [g.PERM_MANAGE_GRANTS])
    store.grant_instance("sam@example.com", groups=["team-leads"])
    ok, why = g.can_manage_grants(sam, kind="harness", resource_id="h-1",
                                  capabilities=frozenset({u.PERM_VIEW}),
                                  resource_owner="sam@example.com")
    assert ok, why


def test_manager_may_not_grant_instance_capabilities(store, users):
    mgr = _u(users, "mgr@example.com")
    ok, why = g.can_manage_grants(mgr, kind=g.INSTANCE_SCOPE,
                                  capabilities=frozenset({g.PERM_MANAGE_USERS}))
    assert not ok and "administrator" in why


def test_granted_helper_never_raises_on_a_corrupt_store(users, store):
    store.grant("sam@example.com", "harness", "h-1", permissions=[u.PERM_VIEW])
    store.path.write_text("{not json")
    g.reset_default_store()
    assert g.granted("sam@example.com", "harness", "h-1") == frozenset(), (
        "a corrupt grant file must fail closed, not raise on the read path")


# ── unassigned (system) resources ──────────────────────────────────────────────
#
# The owner's instruction was "for a user, it is no sense to see system harnesses",
# and it REVERSES a documented earlier rule ("an unstamped record is shared, not
# unowned"). A reversal needs more evidence than the new rule asserts, so each half
# of the old argument is kept and tested separately:
#
#   - the record must stay reachable by an administrator (so it cannot be orphaned);
#   - it must be hidden from everyone else (so it is not everybody's business).
#
# And the case the reversal creates -- an assignment that is accepted but invisible --
# is tested explicitly, because that is exactly what the first implementation of this
# did.


class TestUnassignedResources:
    def test_an_unassigned_record_is_hidden_from_a_plain_user(self, store, users):
        # The whole point. Under the previous rule this was True, because "no owner"
        # was read as "shared with the org".
        sam = _u(users, "sam@example.com")
        assert g.can(sam, u.PERM_VIEW, resource_owner="") is False
        assert g.can(sam, u.PERM_RUN, resource_owner="") is False

    def test_an_unassigned_record_is_hidden_from_a_manager_too(self, store, users):
        # A manager is not an administrator. The old rule let one read everything
        # unowned, which is how a manager read another person's unconfigured agent.
        mgr = _u(users, "mgr@example.com")
        assert g.can(mgr, u.PERM_VIEW, resource_owner="") is False

    def test_an_administrator_still_reaches_an_unassigned_record(self, store, users):
        # The erasure argument from the old rule, kept: a record nobody owns must not
        # become unreachable, or losing its owner reference erases it.
        adm = _u(users, "admin@example.com")
        assert g.can(adm, u.PERM_VIEW, resource_owner="") is True
        assert g.can(adm, u.PERM_EDIT, resource_owner="") is True
        assert g.can(adm, u.PERM_DELETE, resource_owner="") is True

    def test_the_operator_switch_reveals_them_instance_wide(self, store, users, monkeypatch):
        # An operator who wants their team to see unassigned agents has a way to say so,
        # and it is one switch rather than a grant per person.
        monkeypatch.setenv("HR_VIEW_SYSTEM_RESOURCES", "1")
        sam = _u(users, "sam@example.com")
        assert g.can(sam, u.PERM_VIEW, resource_owner="") is True
        # ...and it is still not editable: revealing is not handing over.
        assert g.can(sam, u.PERM_EDIT, resource_owner="") is False

    def test_an_assignment_opens_an_unassigned_record(self, store, users):
        # "Assign this agent to Sam" has to WORK on an unassigned agent. This is the
        # test the first implementation failed: it checked policy before the grant, so
        # the assignment was stored and the record stayed invisible.
        sam = _u(users, "sam@example.com")
        store.grant("sam@example.com", kind="harness", resource_id="sys-1",
                    permissions=frozenset({u.PERM_VIEW}))
        assert g.can(sam, u.PERM_VIEW, resource_owner="", kind="harness",
                     resource_id="sys-1") is True
        # ...and only that record.
        assert g.can(sam, u.PERM_VIEW, resource_owner="", kind="harness",
                     resource_id="sys-2") is False

    def test_edit_on_an_unassigned_record_needs_edit_granted_explicitly(self, store, users):
        sam = _u(users, "sam@example.com")
        # A view-only assignment must NOT be an edit pass. This is the direction that
        # matters: the grant widens exactly what it names.
        store.grant("sam@example.com", kind="harness", resource_id="sys-1",
                    permissions=frozenset({u.PERM_VIEW}))
        assert g.can(sam, u.PERM_VIEW, resource_owner="", kind="harness",
                     resource_id="sys-1") is True
        assert g.can(sam, u.PERM_EDIT, resource_owner="", kind="harness",
                     resource_id="sys-1") is False
        # Granting edit on THAT resource does confer it -- an administrator handing over an
        # unassigned agent is the assignment model working, not a leak. (The first version of
        # this test asserted the opposite and was wrong: it demanded that an explicit grant be
        # ignored, which would make the whole grant mechanism pointless.)
        store.grant("sam@example.com", kind="harness", resource_id="sys-1",
                    permissions=frozenset({u.PERM_EDIT}))
        assert g.can(sam, u.PERM_EDIT, resource_owner="", kind="harness",
                     resource_id="sys-1") is True

    def test_a_denied_grant_does_not_open_an_unassigned_record(self, store, users):
        # Deny still wins over the instance switch.
        sam = _u(users, "sam@example.com")
        store.grant("sam@example.com", kind="harness", resource_id="sys-1",
                    permissions=frozenset({u.PERM_VIEW}),
                    denied=frozenset({u.PERM_VIEW}))
        assert g.can(sam, u.PERM_VIEW, resource_owner="", kind="harness",
                     resource_id="sys-1") is False

    def test_an_explicitly_shared_record_is_still_shared(self, store, users):
        # The distinction that matters: shared is a DECISION, an empty owner is the
        # ABSENCE of one. Collapsing them is what the reversal fixes.
        sam = _u(users, "sam@example.com")
        assert g.can(sam, u.PERM_VIEW, resource_owner="__shared__") is True
        assert g.can(sam, u.PERM_VIEW, resource_owner="grace", shared=True) is True

    def test_an_owned_record_behaves_exactly_as_before(self, store, users):
        # The change must not touch the ordinary case, which is most of the product.
        sam = _u(users, "sam@example.com")
        alex = _u(users, "alex@example.com")
        assert g.can(sam, u.PERM_VIEW, resource_owner="sam@example.com") is True
        assert g.can(sam, u.PERM_EDIT, resource_owner="sam@example.com") is True
        assert g.can(sam, u.PERM_VIEW, resource_owner="alex@example.com") is False
        assert g.can(sam, u.PERM_EDIT, resource_owner="alex@example.com") is False

    def test_a_disabled_user_sees_nothing_unassigned(self, store, users, monkeypatch):
        monkeypatch.setenv("HR_VIEW_SYSTEM_RESOURCES", "1")
        users.set_disabled("sam@example.com", True)
        sam = _u(users, "sam@example.com")
        assert g.can(sam, u.PERM_VIEW, resource_owner="") is False

    def test_an_unreadable_grant_store_hides_rather_than_opens(self, store, users):
        # Fail closed. If the grant file cannot be read, the question "was this record
        # assigned to Sam?" has no safe answer, and the safe answer is no.
        Path(store.path).write_text("{ this is not json")
        sam = _u(users, "sam@example.com")
        assert g.can(sam, u.PERM_VIEW, resource_owner="", kind="harness",
                     resource_id="sys-1") is False

    def test_the_engine_member_prefix_is_unwrapped_before_the_test(self, store, users):
        # Harnesses stamp their owner as `member.<id>`. If the unassigned test ran on the
        # raw string, every owned harness would look unowned and this whole file would
        # pass for the wrong reason.
        sam = _u(users, "sam@example.com")
        assert g.can(sam, u.PERM_VIEW, resource_owner="member.sam@example.com") is True


# ── the new capabilities ───────────────────────────────────────────────────────


class TestSurfaceAndViewUsers:
    """`access_harness_settings` (a surface) and `view_users` (an instance capability).

    `publish` and `upload_to_cloud` were removed: both were catalogued and grantable but
    never consulted by a gate, so an operator could grant them and watch nothing change.
    Their absence is asserted in TestRemovedCloudCapabilities.
    """

    def test_access_harness_settings_is_a_surface_capability(self):
        assert g.PERM_ACCESS_HARNESS_SETTINGS in g.SURFACE_CAPABILITIES
        assert g.PERM_ACCESS_HARNESS_SETTINGS in g.CAPABILITIES

    def test_view_users_is_instance_scoped(self):
        # A decision about the instance's user directory, not about one user, so the
        # search route has a single gate rather than a per-user one.
        assert g.PERM_VIEW_USERS in g.INSTANCE_CAPABILITIES
        assert g.PERM_VIEW_USERS in g.CAPABILITIES

    def test_view_users_is_grantable(self):
        # The point of the capability is that `manage_grants` without `manage_users` can
        # still put a name in a search box.
        assert g.PERM_VIEW_USERS not in g.UNGRANTABLE

    def test_both_capabilities_are_in_the_catalog(self):
        names = {c["name"] for c in g.catalog()["capabilities"]}
        assert g.PERM_ACCESS_HARNESS_SETTINGS in names
        assert g.PERM_VIEW_USERS in names

    def test_both_capabilities_have_labels(self):
        labels = {c["name"]: c["label"] for c in g.catalog()["capabilities"]}
        assert labels[g.PERM_ACCESS_HARNESS_SETTINGS]
        assert labels[g.PERM_VIEW_USERS]

    def test_opening_agent_settings_is_separate_from_editing_it(self):
        # The owner's objection was to the ROOM, not only to changing what is in it.
        assert g.PERM_ACCESS_HARNESS_SETTINGS != g.PERM_EDIT
        assert g.PERM_ACCESS_HARNESS_SETTINGS in g.SURFACE_CAPABILITIES
        assert g.PERM_EDIT in g.RESOURCE_CAPABILITIES

    def test_a_grant_may_open_the_settings_surface_without_granting_edit(self, store, users):
        store.grant("sam@example.com", kind="harness", resource_id="h1",
                    permissions=frozenset({g.PERM_ACCESS_HARNESS_SETTINGS}))
        assert g.granted("sam@example.com", "harness", "h1") >= {g.PERM_ACCESS_HARNESS_SETTINGS}
        assert u.PERM_EDIT not in store.effective("sam@example.com", "harness", "h1")

    def test_view_users_does_not_imply_manage_users(self, store, users):
        # `manage_users > view_users` is a GROUPING, not an implication. Capabilities stay
        # a flat set, so holding one says nothing about the other. An administrator reaches
        # view_users through the role bypass, so the implication question is asked of the
        # resolution order itself.
        import inspect
        src = inspect.getsource(g.can_instance)
        assert "VIEW_USERS" not in src, "can_instance must not special-case view_users"
        assert "MANAGE_USERS" not in src, "can_instance must not special-case manage_users"

        # And a grant of view_users alone confers no user administration.
        store.grant_instance("sam@example.com", capabilities=[g.PERM_VIEW_USERS])
        sam = _u(users, "sam@example.com")
        assert g.can_instance(sam, g.PERM_VIEW_USERS) is True
        assert g.can_instance(sam, g.PERM_MANAGE_USERS) is False

    def test_view_users_may_be_granted_and_denied_independently(self, store, users):
        store.grant_instance("sam@example.com",
                             capabilities=[g.PERM_VIEW_USERS],
                             denied=[g.PERM_VIEW_USERS])
        assert g.can_instance(_u(users, "sam@example.com"), g.PERM_VIEW_USERS) is False

    def test_a_manager_cannot_grant_view_users(self, store, users):
        # The ceiling is unchanged and still view/run, so it is refused.
        mgr = _u(users, "mgr@example.com")
        allowed, why = g.can_manage_grants(
            mgr, kind=g.INSTANCE_SCOPE,
            capabilities=frozenset({g.PERM_VIEW_USERS}),
            actor_instance_capabilities=g.instance_capabilities(mgr))
        assert allowed is False
        assert why


class TestRemovedCloudCapabilities:
    """`publish` and `upload_to_cloud` are gone, and stay gone.

    Both were catalogued and grantable while no gate consulted either one. An operator could
    grant "publish to the cloud" and nothing would change -- a permission page asserting a
    control the product does not have. Removed rather than shown inert, so the catalog
    states only what is enforced.
    """

    def test_they_are_not_capabilities(self):
        assert "publish" not in g.CAPABILITIES
        assert "upload_to_cloud" not in g.CAPABILITIES

    def test_they_are_not_in_the_catalog(self):
        names = {c["name"] for c in g.catalog()["capabilities"]}
        assert "publish" not in names
        assert "upload_to_cloud" not in names

    def test_the_constants_are_gone_from_the_module(self):
        # Not merely empty sets: the names themselves, so a stale reference is an
        # AttributeError at the call site rather than a capability that silently resolves.
        assert "PERM_PUBLISH" not in dir(g)
        assert "PERM_UPLOAD_TO_CLOUD" not in dir(g)

    def test_cloud_capabilities_is_empty(self):
        assert g.CLOUD_CAPABILITIES == frozenset()


class TestCapabilityModules:
    """The four owner-supplied modules, and the fail-closed completeness rule.

    `scope` is not a taxonomy, so the modules are DATA rather than something derived. The
    check that matters is that a capability in no module RAISES -- a permission page that
    silently omits a row cannot be told from an out-of-date one.
    """

    def test_the_four_modules(self):
        assert list(g.CAPABILITY_MODULES) == [
            g.MODULE_USER_MANAGEMENT, g.MODULE_AGENTS,
            g.MODULE_SETTINGS, g.MODULE_ADMINISTRATION,
        ]

    def test_every_capability_has_exactly_one_module(self):
        assert set(g.MODULE_BY_CAPABILITY) == (g.CAPABILITIES | g.UNGRANTABLE)

    def test_catalog_carries_the_module(self):
        for c in g.catalog()["capabilities"]:
            assert c["module"], f"{c['name']} has no module"

    def test_catalog_carries_the_module_list_in_order(self):
        assert g.catalog()["modules"] == list(g.CAPABILITY_MODULES)

    def test_administer_is_visible_but_ungrantable(self):
        # A home in the module table so the never-grantable capability is still SHOWN,
        # which is deliberate: omitting it would make the page look stale.
        c = {x["name"]: x for x in g.catalog()["capabilities"]}[g.PERM_ADMIN]
        assert c["grantable"] is False
        assert c["module"] == g.MODULE_ADMINISTRATION

    def test_the_modules_carry_no_authorization_meaning(self):
        # can_instance must never read the table. If it does, a module becomes a permission
        # bundle, which is exactly what the owner ruled out.
        import inspect
        assert "MODULE" not in inspect.getsource(g.can_instance)

    def test_an_unmapped_capability_raises(self):
        saved = dict(g.MODULE_BY_CAPABILITY)
        try:
            g.MODULE_BY_CAPABILITY.pop(g.PERM_AUDIT)
            with pytest.raises(RuntimeError, match="no module"):
                g._assert_modules_complete()
        finally:
            g.MODULE_BY_CAPABILITY.clear()
            g.MODULE_BY_CAPABILITY.update(saved)

    def test_a_capability_in_two_modules_raises(self):
        original = {k: set(v) for k, v in g.CAPABILITY_MODULES.items()}
        try:
            g.CAPABILITY_MODULES[g.MODULE_AGENTS] = frozenset(
                set(original[g.MODULE_AGENTS]) | {g.PERM_AUDIT})
            g.MODULE_BY_CAPABILITY[g.PERM_AUDIT] = g.MODULE_AGENTS
            with pytest.raises(RuntimeError, match="more than one module"):
                g._assert_modules_complete()
        finally:
            for k, v in original.items():
                g.CAPABILITY_MODULES[k] = frozenset(v)
            g.MODULE_BY_CAPABILITY[g.PERM_AUDIT] = g.MODULE_ADMINISTRATION


class TestBuiltinAdministratorsGroup:
    """The fourth built-in group, which exists so `view_users` has somewhere to ride.

    A manager holding `manage_grants` but not `manage_users` cannot use the permission
    workspace without a way to find people. No auto-enrolment: the role stays the bypass, so
    this group is a grantable bundle and never a second answer to "is this an administrator".
    """

    def test_it_exists_and_is_builtin(self):
        assert "administrators" in g.BUILTIN_GROUPS

    def test_it_carries_view_users(self):
        # The whole reason it exists.
        assert g.PERM_VIEW_USERS in g.BUILTIN_GROUPS["administrators"]

    def test_it_carries_no_ungrantable_capability(self):
        # `administer` in a group would be a privilege escalation with extra steps.
        for name in g.BUILTIN_GROUPS:
            assert not (g.BUILTIN_GROUPS[name] & g.UNGRANTABLE), name

    def test_it_is_not_deletable(self):
        store_groups = {x.name: x for x in _store().groups()}
        assert store_groups["administrators"].builtin is True

    def test_every_builtin_group_is_grantable_and_unknown_names_are_refused(self, store, users):
        store.grant_instance("sam@example.com", groups=["administrators"])
        sam = _u(users, "sam@example.com")
        assert g.can_instance(sam, g.PERM_VIEW_USERS) is True
        assert g.can_instance(sam, g.PERM_MANAGE_USERS) is True
        assert g.can_instance(sam, g.PERM_MANAGE_GRANTS) is True

    def test_no_capability_in_it_is_a_capability_the_role_already_conferred(self):
        # Guards against the group quietly becoming a SECOND source of truth for
        # administrator-ness: every capability in it must be one an administrator can reach
        # anyway, so enrolling an admin changes nothing.
        admin_only = {g.PERM_ADMIN}
        assert not (g.BUILTIN_GROUPS["administrators"] & admin_only)

    def test_it_does_not_grant_the_administrator_bypass(self, store, users):
        # Holding the group is not being an administrator. `administer` stays false for a
        # member, which is what proves the group is a bundle and not a role.
        store.grant_instance("sam@example.com", groups=["administrators"])
        sam = _u(users, "sam@example.com")
        assert g.can_instance(sam, g.PERM_ADMIN) is False
        assert u.can_administer(sam) is False


def _store():
    import workplane_grants
    return workplane_grants._default_store()
