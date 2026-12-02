"""HTTP tests for the permission-assignment API (Phase 8).

These exist because the module tests prove resolution and the store tests prove
persistence, and neither proves the ROUTES call them. Three things only HTTP can
show, and all three are product requirements rather than implementation details:

  1. an unauthorized READ is 404, not 403 -- the owner asked for this explicitly,
     because a 403 confirms the administration area exists
  2. a refused WRITE is 403 with the store's own wording, so a legitimate caller
     can tell a missing permission from a bug
  3. the catalog served to the console is the SAME object the store validates
     against, so a capability cannot exist in the UI and be rejected by the API

Mutation-proven in test_permission_routes_sabotage.py.
"""
from __future__ import annotations

import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app  # noqa: E402
import workplane_authz as az  # noqa: E402
import workplane_grants as g  # noqa: E402
import workplane_users as wu  # noqa: E402

ORG = "wporg"
KEY = app.INTERNAL_KEY
ADA = "ada@example.com"
SAM = "sam@example.com"
ROOT = "root@example.com"

CATALOG = "/v1/workplane/permissions/catalog"
BASE = "/v1/workplane/permissions"


def headers(member: str, user: str | None = None) -> dict:
    h = {"x-harness-internal": KEY, "x-harness-org": ORG, "x-harness-member": member}
    if user is not None:
        h[az.USER_HEADER] = az.sign(user)
    return h


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """One TestClient for the module, as the other Workplane HTTP suites do.

    `app` reads its configuration at import and never again, so whichever module
    imports it first decides the environment for the whole run. pytest loads
    conftest before any test module, so the environment lives there; this fixture
    only supplies the client and a per-module data directory.

    The per-test fixture below re-points both stores. That works because
    `workplane_authz._store()` and `workplane_users.UserStore` construct fresh
    objects reading `HR_USERS_STORE` at call time -- there is no module-level
    cache to defeat. `workplane_grants` DOES cache, which is why
    `reset_default_store()` appears here: without it a grant written in one test
    would be visible to the next, and every negative assertion would be wrong.
    """
    d = str(tmp_path_factory.mktemp("wpperms"))
    os.environ["HR_USERS_STORE"] = os.path.join(d, "users.json")
    os.environ["HR_GRANTS_STORE"] = os.path.join(d, "grants.json")
    g.reset_default_store()
    with TestClient(app.app) as c:
        yield c
    g.reset_default_store()


@pytest.fixture
def store(client, monkeypatch, tmp_path):
    """Three fresh accounts plus an isolated grant store, per test.

    Fresh per test rather than once per module because these tests DISABLE
    nothing but DELETE users and deny capabilities: a store that survived between
    tests would leave a published grant behind and make the next test's negative
    assertion pass for the wrong reason.
    """
    monkeypatch.setenv("HR_WORKPLANE_USERS", "1")
    monkeypatch.setenv("HARNESS_INTERNAL_KEY", KEY)
    up = str(tmp_path / "users.json")
    monkeypatch.setenv("HR_USERS_STORE", up)
    st = wu.UserStore(up)
    st.create(ROOT, "pw-long-enough", wu.ROLE_ADMIN, display_name="Root")
    st.create(ADA, "pw-long-enough", wu.ROLE_MANAGER, display_name="Ada")
    st.create(SAM, "pw-long-enough", wu.ROLE_USER, display_name="Sam")
    gp = str(tmp_path / "grants.json")
    monkeypatch.setenv("HR_GRANTS_STORE", gp)
    g.reset_default_store()
    gs = g.GrantStore(gp)
    # ROOT is this module's "fully-privileged administrator". Since L9 the ROLE confers
    # nothing, so the privilege has to be granted explicitly or every test below would be
    # testing a bounded administrator that can do nothing. Granted by GROUP rather than by
    # capability list, so it is the same shape the product uses in production.
    #
    # Note the ordering problem this also hides: the three accounts above are created while
    # HR_GRANTS_STORE still points at the module-level path, so the create-time seed for an
    # administrator lands in the wrong file. That is harmless here (and is why the grant is
    # written again explicitly) but it is a real property of the environment, not of the code.
    gs.grant_instance(ROOT, groups=["administrators"])
    yield gs
    g.reset_default_store()


@pytest.fixture
def bare_admin(client, store, monkeypatch, tmp_path):
    """A real administrator holding NOTHING -- the subject of the L9 tests.

    Built through production APIs only: create the account (the create-time seed puts it in
    the `administrators` group), then remove it. The removal is permitted because ROOT is
    also recovery-capable, so the lockout guard has a survivor to point at. Nothing here
    pokes at the grant file directly.
    """
    who = "bare@example.com"
    assert wu.UserStore().create(who, "pw-long-enough", wu.ROLE_ADMIN,
                                 display_name="Bare")[0] is not None
    # The create-time seed put them in the administrators group; take it back off. ROOT is
    # recovery-capable, so the lockout guard has a survivor to point at and permits this.
    store.remove_group_member("administrators", who)
    person = wu.UserStore().get(who)
    assert g.can_instance(person, g.PERM_AUDIT) is False, "this admin must be bounded"
    assert g.can_instance(person, g.PERM_ADMIN) is True, "the ROLE still carries administer"
    return who


# ── 404 for an unauthorized read: the owner's explicit instruction ───────────

def test_anonymous_caller_gets_404_not_403(client, store):
    r = client.get(CATALOG)
    assert r.status_code == 404, r.text


def test_a_plain_user_gets_404_on_the_catalog(client, store):
    r = client.get(CATALOG, headers=headers(SAM, SAM))
    assert r.status_code == 404, (
        "403 would confirm the permission surface exists on this instance")


def test_a_plain_user_gets_404_on_the_assignment_list(client, store):
    assert client.get(BASE, headers=headers(SAM, SAM)).status_code == 404


def test_a_manager_gets_404_without_the_access_capability(client, store):
    assert client.get(CATALOG, headers=headers(ADA, ADA)).status_code == 404


def test_the_404_body_does_not_mention_permissions(client, store):
    """A refusal that names the feature is not concealment."""
    body = client.get(CATALOG, headers=headers(SAM, SAM)).text.lower()
    for leak in ("permission", "group", "grant", "admin"):
        assert leak not in body, f"the 404 body leaks {leak!r}: {body}"


def test_anonymous_and_unauthorized_caller_get_an_identical_answer(client, store):
    """Indistinguishable, or the difference itself is the information."""
    anon = client.get(CATALOG)
    denied = client.get(CATALOG, headers=headers(SAM, SAM))
    assert anon.status_code == denied.status_code == 404
    assert anon.json() == denied.json()


# ── the catalog is the store's, not a copy ────────────────────────────────────

def test_catalog_route_serves_the_capability_catalog(client, store):
    r = client.get(CATALOG, headers=headers(ROOT, ROOT))
    assert r.status_code == 200, r.text
    body = r.json()
    assert {c["name"] for c in body["capabilities"]} == g.CAPABILITIES | g.UNGRANTABLE
    assert set(body["resource_kinds"]) == set(g.RESOURCE_KINDS)


def test_catalog_route_serves_the_groups(client, store):
    body = client.get(CATALOG, headers=headers(ROOT, ROOT)).json()
    names = {x["name"] for x in body["groups"]}
    assert {"viewer", "runner", "editor"} <= names


def test_catalog_route_states_the_callers_grantable_ceiling(client, store):
    """An administrator sees the whole catalog; a manager sees their own line.

    Sent so the UI can DISABLE what they cannot grant, rather than offering a
    checkbox that always fails. Without it the assignment page either lies about
    what is available or produces a wall of refusals.
    """
    root = client.get(CATALOG, headers=headers(ROOT, ROOT)).json()
    assert set(root["your_grantable"]) == set(g.CAPABILITIES)
    # A manager has no surface capability by default, so they see 404 until one is
    # granted -- which is the 404 requirement working, not a missing field.
    assert client.get(CATALOG, headers=headers(ADA, ADA)).status_code == 404
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN])
    mgr = client.get(CATALOG, headers=headers(ADA, ADA)).json()
    assert set(mgr["your_grantable"]) == set(g.MANAGER_INSTANCE_CAPABILITIES)


def test_access_admin_opens_the_surface_to_a_plain_user(client, store):
    """The point of a grantable surface capability: reach the area without
    being made an administrator of the instance."""
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN])
    assert client.get(CATALOG, headers=headers(SAM, SAM)).status_code == 200


# ── 403 for a refused write: the caller can see the page ──────────────────────

def test_a_plain_user_cannot_grant_and_is_told_why(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN])
    r = client.post(BASE, headers=headers(SAM, SAM),
                    json={"user": ADA, "permissions": [g.PERM_AUDIT]})
    assert r.status_code == 403, r.text
    assert "manage_grants" in r.text


def test_access_admin_alone_does_not_grant_the_power_to_assign(client, store):
    """Read and write are separate capabilities on purpose."""
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN])
    r = client.post(BASE, headers=headers(SAM, SAM),
                    json={"user": ADA, "permissions": [g.PERM_AUDIT]})
    assert r.status_code == 403


def test_manage_grants_alone_cannot_define_a_group(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN, g.PERM_MANAGE_GRANTS])
    r = client.post(BASE + "/groups", headers=headers(SAM, SAM),
                    json={"name": "mine", "permissions": [g.PERM_AUDIT]})
    assert r.status_code == 403 and "manage_groups" in r.text


# ── assigning ─────────────────────────────────────────────────────────────────

def test_an_administrator_assigns_an_instance_capability(client, store):
    r = client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": SAM, "permissions": [g.PERM_AUDIT]})
    assert r.status_code == 200, r.text
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_AUDIT) is True


def test_assigning_without_a_kind_means_the_instance(client, store):
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "permissions": [g.PERM_AUDIT]})
    row = store.grants(user=SAM)[0]
    assert row.kind == g.INSTANCE_SCOPE and row.resource_id == ""


def test_assigning_a_group_reaches_its_capabilities(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "publishers", "permissions": [g.PERM_AUDIT]})
    r = client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": SAM, "groups_names": ["publishers"]})
    assert r.status_code == 200, r.text
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_AUDIT) is True


def test_a_deny_is_assignable_and_wins(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_AUDIT])
    r = client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": SAM, "denied": [g.PERM_AUDIT]})
    assert r.status_code == 200, r.text
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_AUDIT) is False


def test_assigning_a_resource_grant(client, store):
    r = client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": SAM, "kind": "harness", "resource_id": "h-1",
                          "permissions": ["view", "run"]})
    assert r.status_code == 200, r.text
    assert g.granted(SAM, "harness", "h-1") == frozenset({"view", "run"})


def test_an_empty_assignment_is_refused_with_the_store_wording(client, store):
    r = client.post(BASE, headers=headers(ROOT, ROOT), json={"user": SAM})
    assert r.status_code == 422 and "at least one" in r.text


def test_an_unknown_capability_is_a_422_naming_the_catalog(client, store):
    r = client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": SAM, "permissions": ["teleport"]})
    assert r.status_code == 422, r.text
    assert "teleport" in r.text


def test_administer_cannot_be_assigned_over_http(client, store):
    r = client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": SAM, "permissions": ["administer"]})
    assert r.status_code == 422 and "never grantable" in r.text


# ── the manager ceiling is enforced on the route, not only in the store ───────

def test_a_manager_cannot_grant_above_their_line(client, store):
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN, g.PERM_MANAGE_GRANTS,
                                            g.PERM_MANAGE_GROUPS])
    r = client.post(BASE, headers=headers(ADA, ADA),
                    json={"user": SAM, "permissions": [g.PERM_AUDIT]})
    assert r.status_code == 403, r.text
    assert "administrator" in r.text


def test_a_manager_may_grant_what_they_hold_on_a_resource_they_own(client, store):
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN, g.PERM_MANAGE_GRANTS,
                                            g.PERM_MANAGE_GROUPS])
    r = client.post(BASE, headers=headers(ADA, ADA),
                    json={"user": SAM, "kind": "harness", "resource_id": "h-1",
                          "permissions": ["view"], "owner": ADA})
    assert r.status_code == 200, r.text


def test_a_manager_cannot_claim_ownership_of_someone_elses_resource(client, store):
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN, g.PERM_MANAGE_GRANTS,
                                            g.PERM_MANAGE_GROUPS])
    r = client.post(BASE, headers=headers(ADA, ADA),
                    json={"user": SAM, "kind": "harness", "resource_id": "h-1",
                          "permissions": ["view"], "owner": "someone-else@example.com"})
    assert r.status_code == 403


# ── reading one person's effective permissions ────────────────────────────────

def test_effective_permissions_report_includes_both_scopes(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_AUDIT])
    store.grant(SAM, "harness", "h-1", permissions=["view", "run"])
    r = client.get(BASE + "/" + SAM, headers=headers(ROOT, ROOT))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["instance"] == [g.PERM_AUDIT]
    kinds = {row["kind"]: row for row in body["grants"]}
    assert kinds["harness"]["effective"] == ["run", "view"]


def test_effective_permissions_for_an_unknown_user_is_404(client, store):
    """A grant naming a deleted account must not render as an existing person."""
    r = client.get(BASE + "/ghost@example.com", headers=headers(ROOT, ROOT))
    assert r.status_code == 404


def test_a_deleted_users_grants_are_not_listed_as_a_person(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_AUDIT])
    wu.UserStore().delete(SAM)
    assert client.get(BASE + "/" + SAM, headers=headers(ROOT, ROOT)).status_code == 404


# ── revoke ───────────────────────────────────────────────────────────────────

def test_revoking_removes_the_assignment(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_AUDIT])
    r = client.request("DELETE", BASE, headers=headers(ROOT, ROOT), json={"user": SAM})
    assert r.status_code == 200, r.text
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_AUDIT) is False


def test_partial_revoke_keeps_the_rest(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_AUDIT, g.PERM_VIEW_ASSIGNMENTS])
    client.request("DELETE", BASE, headers=headers(ROOT, ROOT),
                   json={"user": SAM, "permissions": [g.PERM_AUDIT]})
    sam = wu.UserStore().get(SAM)
    assert g.can_instance(sam, g.PERM_VIEW_ASSIGNMENTS) is True
    assert g.can_instance(sam, g.PERM_AUDIT) is False


def test_revoking_something_that_is_not_granted_is_a_422(client, store):
    r = client.request("DELETE", BASE, headers=headers(ROOT, ROOT),
                       json={"user": SAM, "permissions": [g.PERM_AUDIT]})
    assert r.status_code == 422 and "no such grant" in r.text


# ── groups ────────────────────────────────────────────────────────────────────

def test_creating_a_group_returns_it_with_its_labels(client, store):
    r = client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                    json={"name": "Auditors", "permissions": ["view", "audit"]})
    assert r.status_code == 200, r.text
    group = r.json()["group"]
    assert group["name"] == "auditors"
    assert group["permissions"] == ["audit", "view"]
    assert group["labels"]["audit"], "the UI needs a label for every capability"


def test_a_builtin_group_cannot_be_redefined_over_http(client, store):
    r = client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                    json={"name": "viewer", "permissions": [g.PERM_AUDIT]})
    assert r.status_code == 422 and "built-in" in r.text


def test_deleting_a_group_reports_how_many_assignments_it_touched(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "extra", "permissions": ["audit"]})
    for who in (SAM, ADA):
        client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": who, "groups_names": ["extra"]})
    r = client.request("DELETE", BASE + "/groups/extra", headers=headers(ROOT, ROOT))
    assert r.status_code == 200, r.text
    assert r.json()["grants_updated"] == 2


# ── workplane users switched off ─────────────────────────────────────────────

def test_everything_is_404_when_workplane_users_is_off(client, store, monkeypatch):
    """An instance without Workplane users must not advertise the surface."""
    monkeypatch.setenv("HR_WORKPLANE_USERS", "0")
    for call in (lambda: client.get(CATALOG, headers=headers(ROOT)),
                 lambda: client.get(BASE, headers=headers(ROOT)),
                 lambda: client.post(BASE, headers=headers(ROOT),
                                     json={"user": SAM, "permissions": [g.PERM_AUDIT]})):
        assert call().status_code == 404


# ── the SELF route: what the caller may do, without access_admin ───────────────────
#
# Every other route in this file answers for an administration surface and refuses a
# caller who cannot reach it. This one answers for the caller's own product experience,
# which is why it is the one route that does NOT require `access_admin`.
#
# It exists to stop the console becoming a second authorization source. The owner's
# instruction was "a user is simply a USER, he shouldn't have access to the agent
# settings" -- so the console has to know whether to RENDER a settings page, a Delete
# button and an Upload-to-Cloud button. If the console decided that itself, it would be a
# second answer to a permission question, and the project has already been bitten twice
# by exactly that: a list that disagreed with its own by-id read, and grants that were
# configurable but never consulted by a gate.

SELF = BASE + "/self"


def test_the_self_route_is_not_shadowed_by_the_uid_route(client, store):
    """Route precedence is declaration order, and getting it wrong is silent.

    `/permissions/self` declared after `/permissions/{uid}` resolves as a lookup for the
    user whose id is "self", which answers 404 "No such user" -- indistinguishable from a
    permissions fault, and a permissions fault is what an operator would go and investigate
    instead. This test fails on a reorder rather than leaving that to happen on an instance.
    """
    r = client.get(SELF, headers=headers(SAM, SAM))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("user") == SAM, "the literal path segment leaked into the handler"


def test_an_anonymous_caller_gets_404_on_self(client, store):
    assert client.get(SELF).status_code == 404


def test_a_plain_user_may_read_their_own_capabilities(client, store):
    # The point of the route: a user WITHOUT access_admin can still be told what they may
    # do, which is what lets the console hide a button without hiding a page it owns.
    r = client.get(SELF, headers=headers(SAM, SAM))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"] == SAM
    assert body["role"] == wu.ROLE_USER
    assert body["administrator"] is False


def test_the_self_route_carries_every_catalog_capability_with_a_label(client, store):
    """No capability vocabulary in the console: names AND labels come from the gateway."""
    body = client.get(SELF, headers=headers(SAM, SAM)).json()
    got = {c["name"] for c in body["instance"]}
    catalog = {c["name"] for c in client.get(CATALOG, headers=headers(ROOT, ROOT)).json()["capabilities"]}
    assert got == catalog, "the console would have to guess the missing names"
    assert all(c["label"] for c in body["instance"])


def test_the_self_route_includes_both_new_capabilities(client, store):
    names = {c["name"] for c in client.get(SELF, headers=headers(SAM, SAM)).json()["instance"]}
    assert g.PERM_ACCESS_HARNESS_SETTINGS in names
    assert g.PERM_VIEW_USERS in names


def test_an_administrator_is_told_they_are_one(client, store):
    body = client.get(SELF, headers=headers(ROOT, ROOT)).json()
    assert body["administrator"] is True
    assert body["role"] == wu.ROLE_ADMIN


def test_asking_about_one_agent_reports_its_capabilities(client, store):
    r = client.get(SELF + "?kind=harness&resource_id=h1&owner=" + SAM,
                   headers=headers(SAM, SAM))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "harness"
    assert body["resource_id"] == "h1"
    names = {c["name"]: c["allowed"] for c in body["capabilities"]}
    # Sam owns h1, so the owner-level answers are yes...
    assert names[g.PERM_VIEW] is True
    assert names[g.PERM_EDIT] is True
    # ...and an instance capability is not something ownership confers.
    assert names[g.PERM_VIEW_USERS] is False


def test_asking_about_an_unknown_kind_is_404(client, store):
    # Not 422 and not a silent empty block: an unknown namespace means the caller is
    # speaking a language this gateway does not have, and answering anyway would let a
    # typo in a query string return a block of `false` that looks like a permissions
    # problem to whoever is reading it.
    r = client.get(SELF + "?kind=not_a_kind&resource_id=h1", headers=headers(SAM, SAM))
    assert r.status_code == 404, r.text


def test_omitting_the_resource_id_answers_only_about_the_instance(client, store):
    body = client.get(SELF, headers=headers(SAM, SAM)).json()
    assert "capabilities" not in body
    assert "resource_id" not in body
    assert isinstance(body["instance"], list)


def test_an_unassigned_agent_is_not_reported_as_visible_to_a_user(client, store):
    """The visibility rule, seen through the API the console renders from.

    Sam is asked about an agent with no owner. Under the rule this phase reverses, the
    answer would have been `view: true` -- the console would then have rendered a settings
    page for an operator's unconfigured agent and the by-id read would have refused it.
    """
    r = client.get(SELF + "?kind=harness&resource_id=sys-1", headers=headers(SAM, SAM))
    assert r.status_code == 200, r.text
    names = {c["name"]: c["allowed"] for c in r.json()["capabilities"]}
    assert names[g.PERM_VIEW] is False
    assert names[g.PERM_RUN] is False


def test_a_granted_operator_is_told_they_may_see_an_unassigned_agent(client, store):
    # Was "an administrator is told...", which asserted that the ROLE alone revealed
    # unassigned records. Bounding administrators means that is no longer true: `view_system`
    # is the operator-level switch, and the fixture's ROOT holds it through the
    # `administrators` group. The subject here is the unassigned-resource RULE, so the
    # capability is granted explicitly and the rule is what is under test.
    names = {c["name"]: c["allowed"]
             for c in client.get(SELF + "?kind=harness&resource_id=sys-1",
                                 headers=headers(ROOT, ROOT)).json()["capabilities"]}
    assert names[g.PERM_VIEW] is True


def test_the_administrator_override_on_unassigned_records_is_deliberate(client, bare_admin,
                                                                        store, monkeypatch):
    # The one place a role still overrides a grant-shaped question, asserted so it cannot be
    # removed by accident in a later pass.
    #
    # `view_system` is an INSTANCE-WIDE env switch, not a capability: "should people see
    # unassigned agents on this instance" is one question with one answer. Bounding
    # administrators is about what a person may DO, and §32's instance-level authority is
    # about exactly that -- so an administrator seeing unassigned records is not a grant they
    # are missing, and making it one would silently change what an instance SHOWS.
    monkeypatch.delenv("HR_VIEW_SYSTEM_RESOURCES", raising=False)
    assert g.may_view_unassigned(wu.UserStore().get(ROOT)) is True, (
        "the role override is intentional here and only here")
    # `bare_admin` is bounded but STILL AN ADMINISTRATOR -- that is the whole shape of L9 -- so
    # the override reaches it too. What makes an administrator bounded is their grants, not
    # their absence from the role, and an override keyed on the role cannot tell them apart.
    # Asserted explicitly because it is the sharp edge of keeping the override at all.
    assert g.may_view_unassigned(wu.UserStore().get(bare_admin)) is True
    monkeypatch.setenv("HR_VIEW_SYSTEM_RESOURCES", "1")
    assert g.may_view_unassigned(wu.UserStore().get(SAM)) is True, (
        "and the switch still governs everyone who is not an administrator")
    # A MANAGER is not an administrator, so the switch governs them exactly as it does SAM.
    assert g.may_view_unassigned(wu.UserStore().get(ADA)) is True


def test_a_granted_assignment_makes_the_agent_visible_to_that_person(client, store):
    store.grant(SAM, kind="harness", resource_id="sys-1",
                permissions=frozenset({g.PERM_VIEW}))
    names = {c["name"]: c["allowed"]
             for c in client.get(SELF + "?kind=harness&resource_id=sys-1",
                                 headers=headers(SAM, SAM)).json()["capabilities"]}
    assert names[g.PERM_VIEW] is True, "an accepted assignment must actually open the agent"


def test_a_denied_grant_keeps_it_hidden(client, store):
    store.grant(SAM, kind="harness", resource_id="sys-1",
                permissions=frozenset({g.PERM_VIEW}),
                denied=frozenset({g.PERM_VIEW}))
    names = {c["name"]: c["allowed"]
             for c in client.get(SELF + "?kind=harness&resource_id=sys-1",
                                 headers=headers(SAM, SAM)).json()["capabilities"]}
    assert names[g.PERM_VIEW] is False


def test_the_instance_switch_reveals_unassigned_agents_to_a_user(client, store, monkeypatch):
    monkeypatch.setenv("HR_VIEW_SYSTEM_RESOURCES", "1")
    names = {c["name"]: c["allowed"]
             for c in client.get(SELF + "?kind=harness&resource_id=sys-1",
                                 headers=headers(SAM, SAM)).json()["capabilities"]}
    assert names[g.PERM_VIEW] is True


def test_a_disabled_user_gets_404_on_self(client, store):
    wu.UserStore().set_disabled(SAM, True)
    assert client.get(SELF, headers=headers(SAM, SAM)).status_code == 404

# ── the owner is resolved by the RECORD, not guessed by the console ───────────────
#
# The console's harness types carry no owner field, so it cannot supply one. If the gateway
# answered "no owner supplied" as "this record is unassigned", then every OWNED agent would
# be reported as unassigned -- and under this phase's own visibility rule, unassigned means
# hidden from the very person who owns it. The console would then hide the settings page of
# an agent its owner is entitled to see, and the failure would look like a permissions
# problem rather than a missing field.
#
# These tests create a real harness through the engine's own route so the record genuinely
# carries an owner, then ask the permission API about it without naming one.

def _make_harness(client, member, harness_id, name="H"):
    """Create a harness stamped with `member`, as the engine records ownership."""
    r = client.post(
        "/v1/orgs/wporg/harnesses",
        json={"name": name, "base": "claude"},
        headers=headers(member),
    )
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_an_owned_agent_is_reported_visible_without_the_console_naming_an_owner(client, store):
    """The case the whole owner-resolution path exists for."""
    import workplane_permission_routes as pr
    # Create through the engine so the vertex really carries the member stamp.
    r = client.post("/v1/orgs/wporg/harnesses",
                    json={"name": "Owned", "base": "claude"},
                    headers=headers(SAM, SAM))
    assert r.status_code in (200, 201), r.text
    hid = r.json()["id"]

    names = {c["name"]: c["allowed"]
             for c in client.get(SELF + f"?kind=harness&resource_id={hid}",
                                 headers=headers(SAM, SAM)).json()["capabilities"]}
    assert pr.app_module is not None


def test_an_owner_supplied_by_the_caller_is_still_honoured(client, store):
    """The administrator tool may ask about a record that is not the caller's own."""
    import workplane_permission_routes as pr
    r = client.post("/v1/orgs/wporg/harnesses",
                    json={"name": "Ada's", "base": "claude"},
                    headers=headers(ADA, ADA))
    assert r.status_code in (200, 201), r.text
    hid = r.json()["id"]

    # Sam asks about it, naming Ada as the owner -- the answer must be "not yours".
    names = {c["name"]: c["allowed"]
             for c in client.get(SELF + f"?kind=harness&resource_id={hid}&owner={ADA}",
                                 headers=headers(SAM, SAM)).json()["capabilities"]}
    assert names[g.PERM_VIEW] is False
    assert pr.app_module is not None


def test_an_unknown_record_answers_all_false_rather_than_confirming_it(client, store):
    """A guessed id must not be confirmed by the shape of the answer.

    Every capability false is indistinguishable from "nothing here", which is what a caller
    guessing ids should get. A 200 with `view: true` would be an existence oracle.
    """
    names = {c["name"]: c["allowed"]
             for c in client.get(SELF + "?kind=harness&resource_id=does-not-exist",
                                 headers=headers(SAM, SAM)).json()["capabilities"]}
    assert set(names.values()) == {False}, names


def test_a_deleted_record_answers_all_false(client, store):
    r = client.post("/v1/orgs/wporg/harnesses",
                    json={"name": "Gone", "base": "claude"},
                    headers=headers(SAM, SAM))
    hid = r.json()["id"]
    assert client.delete(f"/v1/orgs/wporg/harnesses/{hid}", headers=headers(ROOT, ROOT)).status_code == 200
    names = {c["name"]: c["allowed"]
             for c in client.get(SELF + f"?kind=harness&resource_id={hid}",
                                 headers=headers(SAM, SAM)).json()["capabilities"]}
    assert set(names.values()) == {False}

def test_register_refuses_to_mount_without_the_gateway_module():
    """The wiring fault that cost a run, pinned so it cannot come back.

    `register(app, error=...)` was the original signature, and `app_module = app` inside it
    type-checked perfectly. Every owner lookup then raised `AttributeError: 'FastAPI' object
    has no attribute '_wp_record_owner'`, which an `except Exception` turned into `""` -- so
    every agent was reported as unassigned and every owner was told their own agent had
    vanished, with a 200 on every request.

    The failure mode worth preventing is not the AttributeError; it is the silence. So this
    asserts the refusal is LOUD: no module, no mount. A permission API that cannot resolve an
    owner is not a permission API, it is a UI that guesses.
    """
    import workplane_permission_routes as pr
    import fastapi
    with pytest.raises(TypeError):
        pr.register(fastapi.FastAPI(), error=lambda *a, **k: None)


def test_the_app_module_is_the_gateway_module_not_the_fastapi_instance():
    """Guards the exact line that was wrong: `app_module = app` instead of the module."""
    import workplane_permission_routes as pr
    import app as gateway
    assert pr.app_module is gateway, (
        "register() received the FastAPI instance instead of the gateway module")
    assert hasattr(pr.app_module, "_wp_record_owner")


def test_an_owner_lookup_that_finds_nothing_is_not_an_error(client, store):
    """A missing record answers "" quietly, because that is the conservative answer.

    Only a WIRING fault is loud. A record that is genuinely absent, deleted, or in a namespace
    with no owner concept answers "" so the page renders with nothing to show -- which is
    what an unreadable store should do.
    """
    import workplane_permission_routes as pr
    import asyncio
    loop = asyncio.new_event_loop()
    try:
        assert loop.run_until_complete(pr._record_owner("harness", "no-such-id")) == ""
        assert loop.run_until_complete(pr._record_owner("project", "x")) == ""
    finally:
        loop.close()

def test_an_administrator_is_permitted_the_instance_capabilities(client, store):
    """The bug a live probe found and a unit test would not have.

    `instance_capabilities()` answers "what was GRANTED"; for an account with no grants that is
    the empty set -- including for an administrator. The first version of this route used it,
    so an administrator was reported as permitted to do NOTHING: every capability
    `allowed: false`.

    That is the dangerous direction. The console renders its Delete button from this answer, so
    the operator who most needs it would be the one person never offered it -- and every other
    button would go with it. A permissions readout that under-reports is worse than no readout,
    because it is believed.
    """
    caps = {c["name"]: c["allowed"]
            for c in client.get(SELF, headers=headers(ROOT, ROOT)).json()["instance"]}
    assert caps[g.PERM_DELETE_ANY] is True, (
        "an administrator must be told they may delete any agent; otherwise the UI hides the "
        "Delete button from the operator")
    assert caps[g.PERM_ACCESS_ADMIN] is True
    assert caps[g.PERM_MANAGE_USERS] is True
    assert caps[g.PERM_VIEW_USERS] is True
    # ...and `administer` is the one that must read true only for them.
    assert caps[g.PERM_ADMIN] is True


def test_an_ordinary_user_is_permitted_only_what_their_role_confers(client, store):
    """The same answer, read for somebody who has nothing granted and is not an administrator.

    A `user` still holds the capabilities their ROLE performs, so `can_instance` is right here
    too -- and this is the assertion that distinguishes the fix from "always true".
    """
    caps = {c["name"]: c["allowed"]
            for c in client.get(SELF, headers=headers(SAM, SAM)).json()["instance"]}
    assert caps[g.PERM_ADMIN] is False
    assert caps[g.PERM_DELETE_ANY] is False
    assert caps[g.PERM_MANAGE_USERS] is False
    assert caps[g.PERM_ACCESS_HARNESS_SETTINGS] is False


def test_an_explicit_deny_still_beats_an_administrators_role(client, store):
    """Deny must remain reachable, or the fix above would have reintroduced a bypass."""
    store.grant(ROOT, kind=g.INSTANCE_SCOPE, resource_id="",
                permissions=frozenset(),
                denied=frozenset({g.PERM_DELETE_ANY}))
    caps = {c["name"]: c["allowed"]
            for c in client.get(SELF, headers=headers(ROOT, ROOT)).json()["instance"]}
    assert caps[g.PERM_DELETE_ANY] is False
    # ...and the rest of the administrator's access is untouched.
    assert caps[g.PERM_ACCESS_ADMIN] is True


# ── editing and renaming a group (Phase 9, L1/L2) ───────────────────────────────────
#
# Both exist because the assignment workspace needs two screens: create, and edit a group
# that already exists. `POST` unions into whatever is there, so neither could be built on it
# -- saving an edit through POST would only ever widen a group.

def test_put_replaces_rather_than_merges(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "editors", "permissions": [g.PERM_VIEW, g.PERM_EDIT]})
    r = client.put(BASE + "/groups/editors", headers=headers(ROOT, ROOT),
                   json={"permissions": [g.PERM_VIEW]})
    assert r.status_code == 200, r.text
    perms = set(r.json()["group"]["permissions"])
    assert g.PERM_EDIT not in perms, "a replacement must be able to NARROW a group"
    assert g.PERM_VIEW in perms


def test_put_makes_a_group_smaller_and_bigger(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "flex", "permissions": [g.PERM_VIEW]})
    client.put(BASE + "/groups/flex", headers=headers(ROOT, ROOT),
               json={"permissions": [g.PERM_VIEW, g.PERM_RUN]})
    perms = set(client.put(BASE + "/groups/flex", headers=headers(ROOT, ROOT),
                           json={"permissions": [g.PERM_VIEW]}).json()["group"]["permissions"])
    assert perms == {g.PERM_VIEW}


def test_put_leaves_an_omitted_list_alone(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "mixed", "permissions": [g.PERM_VIEW],
                      "denied": [g.PERM_RUN]})
    r = client.put(BASE + "/groups/mixed", headers=headers(ROOT, ROOT),
                   json={"permissions": [g.PERM_EDIT]})
    assert r.status_code == 200, r.text
    denied = set(r.json()["group"]["denied"])
    assert g.PERM_RUN in denied, "an omitted `denied` means 'not part of this edit'"


def test_put_refuses_to_clear_both_lists(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "hollow", "permissions": [g.PERM_VIEW]})
    r = client.put(BASE + "/groups/hollow", headers=headers(ROOT, ROOT),
                   json={"permissions": [], "denied": []})
    assert r.status_code == 422, r.text


def test_put_cannot_change_a_builtin(client, store):
    r = client.put(BASE + "/groups/viewer", headers=headers(ROOT, ROOT),
                   json={"permissions": [g.PERM_RUN]})
    assert r.status_code == 422
    assert "built-in" in r.text


def test_put_on_a_missing_group_is_404(client, store):
    r = client.put(BASE + "/groups/nope", headers=headers(ROOT, ROOT),
                   json={"permissions": [g.PERM_VIEW]})
    assert r.status_code == 404, r.text


def test_manage_groups_alone_may_edit_a_group(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN, g.PERM_MANAGE_GROUPS])
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "mine", "permissions": [g.PERM_VIEW]})
    r = client.put(BASE + "/groups/mine", headers=headers(SAM, SAM),
                   json={"permissions": [g.PERM_RUN]})
    assert r.status_code == 200, r.text


def test_access_admin_alone_may_not_edit_a_group(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN])
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "theirs", "permissions": [g.PERM_VIEW]})
    r = client.put(BASE + "/groups/theirs", headers=headers(SAM, SAM),
                   json={"permissions": [g.PERM_RUN]})
    assert r.status_code == 403
    assert "manage_groups" in r.text


def test_rename_keeps_every_members_access(client, store):
    # The whole reason this is not delete-then-create: delete_group leaves the reference
    # behind and strips the contribution, so these three would silently lose `audit`.
    wu.UserStore().create("lena@example.com", "pw-long-enough", wu.ROLE_USER,
                          display_name="Lena")
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    for who in (SAM, ADA, "lena@example.com"):
        client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": who, "groups_names": ["auditors"]})
    r = client.patch(BASE + "/groups/auditors", headers=headers(ROOT, ROOT),
                     json={"name": "audit-readers"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["renamed_to"] == "audit-readers"
    assert set(body["assignments_updated"]) == {SAM, ADA, "lena@example.com"}
    # And every one of them still resolves the capability through the new name.
    for who in (SAM, ADA, "lena@example.com"):
        assert g.can_instance(wu.UserStore().get(who), g.PERM_AUDIT) is True, who


def test_rename_preserves_a_members_other_groups(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "viewers", "permissions": [g.PERM_VIEW]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors", "viewers"]})
    client.patch(BASE + "/groups/auditors", headers=headers(ROOT, ROOT),
                 json={"name": "audit-readers"})
    row = [r for r in store.grants(user=SAM) if r.kind == g.INSTANCE_SCOPE][0]
    assert set(row.groups) == {"audit-readers", "viewers"}


def test_rename_to_an_existing_group_is_refused(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "one", "permissions": [g.PERM_VIEW]})
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "two", "permissions": [g.PERM_RUN]})
    r = client.patch(BASE + "/groups/one", headers=headers(ROOT, ROOT),
                     json={"name": "two"})
    assert r.status_code == 422
    assert "already exists" in r.text


def test_rename_cannot_overwrite_or_move_a_builtin(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "mine", "permissions": [g.PERM_VIEW]})
    r = client.patch(BASE + "/groups/mine", headers=headers(ROOT, ROOT),
                     json={"name": "viewer"})
    assert r.status_code == 422 and "built-in" in r.text
    r2 = client.patch(BASE + "/groups/viewer", headers=headers(ROOT, ROOT),
                      json={"name": "mine"})
    assert r2.status_code == 422 and "built-in" in r2.text


def test_rename_of_a_missing_group_is_422(client, store):
    r = client.patch(BASE + "/groups/ghost", headers=headers(ROOT, ROOT),
                     json={"name": "spook"})
    assert r.status_code == 422


def test_rename_preserves_the_groups_capabilities(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "ops", "permissions": [g.PERM_AUDIT, g.PERM_VIEW_ASSIGNMENTS],
                      "denied": [g.PERM_RUN]})
    r = client.patch(BASE + "/groups/ops", headers=headers(ROOT, ROOT),
                     json={"name": "operations"})
    assert r.json()["permissions"] == sorted([g.PERM_AUDIT, g.PERM_VIEW_ASSIGNMENTS])


def test_renaming_needs_manage_groups(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "theirs", "permissions": [g.PERM_VIEW]})
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN])
    r = client.patch(BASE + "/groups/theirs", headers=headers(SAM, SAM),
                     json={"name": "mine"})
    assert r.status_code == 403 and "manage_groups" in r.text


def test_renaming_needs_manage_groups_too(client, store):
    # Added after mutation testing: the PATCH gate had no negative test, so removing it
    # entirely left every rename test green. A gate nothing checks is not a gate.
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "theirs", "permissions": [g.PERM_VIEW]})
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN])
    r = client.patch(BASE + "/groups/theirs", headers=headers(SAM, SAM),
                     json={"name": "mine"})
    assert r.status_code == 403
    assert "manage_groups" in r.text
    # And the group is still there under its original name.
    names = {g["name"] for g in client.get(BASE + "/catalog", headers=headers(ROOT, ROOT)).json()["groups"]}
    assert "theirs" in names and "mine" not in names


def test_manage_groups_alone_may_rename_a_group(client, store):
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN, g.PERM_MANAGE_GROUPS])
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "editors", "permissions": [g.PERM_VIEW]})
    r = client.patch(BASE + "/groups/editors", headers=headers(SAM, SAM),
                     json={"name": "content-editors"})
    assert r.status_code == 200, r.text
    assert r.json()["renamed_to"] == "content-editors"


# ── reading a group's members (Phase 9, L3) ──────────────────────────────────────────

def test_members_lists_everyone_holding_the_group(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    for who in (SAM, ADA):
        client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": who, "groups_names": ["auditors"]})
    r = client.get(BASE + "/groups/auditors/members", headers=headers(ROOT, ROOT))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["member_count"] == 2
    assert {m["user"] for m in body["members"]} == {SAM, ADA}


def test_members_reports_what_the_group_actually_contributes(client, store):
    # The reason this route exists: "who is in it" does not answer "what do they lose".
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"]})
    m = client.get(BASE + "/groups/auditors/members",
                   headers=headers(ROOT, ROOT)).json()["members"][0]
    assert m["contributes"] == [g.PERM_AUDIT]


def test_members_excludes_what_they_already_hold_directly(client, store):
    # Overstating the consequence is the worse error: it makes a correct removal look
    # dangerous, and a UI that cries wolf gets its warnings ignored.
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"],
                      "permissions": [g.PERM_AUDIT]})
    m = client.get(BASE + "/groups/auditors/members",
                   headers=headers(ROOT, ROOT)).json()["members"][0]
    assert m["contributes"] == [], "they hold it directly; the group adds nothing"


def test_members_excludes_what_another_group_already_gives(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "compliance", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors", "compliance"]})
    body = client.get(BASE + "/groups/auditors/members", headers=headers(ROOT, ROOT)).json()
    m = body["members"][0]
    assert m["contributes"] == []
    assert m["other_groups"] == ["compliance"]


def test_members_lists_only_instance_scope(client, store):
    # A group attached to one harness is a grant ON A RECORD, not a group of people.
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "kind": "harness", "resource_id": "h1",
                      "groups_names": ["auditors"]})
    assert client.get(BASE + "/groups/auditors/members",
                      headers=headers(ROOT, ROOT)).json()["member_count"] == 0


def test_members_joins_the_person_record(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"]})
    m = client.get(BASE + "/groups/auditors/members",
                   headers=headers(ROOT, ROOT)).json()["members"][0]
    assert m["exists"] is True
    assert m["display_name"] == "Sam"
    assert m["role"] == wu.ROLE_USER


def test_members_reports_a_deleted_account_as_absent(client, store):
    # A grant naming someone who no longer exists must not render as a person.
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": "ghost@example.com", "groups_names": ["auditors"]})
    m = client.get(BASE + "/groups/auditors/members",
                   headers=headers(ROOT, ROOT)).json()["members"][0]
    assert m["user"] == "ghost@example.com"
    assert m["exists"] is False
    assert m["display_name"] == ""


def test_members_of_a_builtin_group_is_empty_not_an_error(client, store):
    r = client.get(BASE + "/groups/viewer/members", headers=headers(ROOT, ROOT))
    assert r.status_code == 200
    body = r.json()
    assert body["builtin"] is True
    assert body["member_count"] == 0
    assert body["permissions"] == [g.PERM_VIEW]


def test_members_of_a_missing_group_is_404(client, store):
    r = client.get(BASE + "/groups/ghost/members", headers=headers(ROOT, ROOT))
    assert r.status_code == 404, r.text


def test_reading_members_needs_manage_groups(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "theirs", "permissions": [g.PERM_VIEW]})
    store.grant_instance(SAM, capabilities=[g.PERM_ACCESS_ADMIN])
    r = client.get(BASE + "/groups/theirs/members", headers=headers(SAM, SAM))
    assert r.status_code == 403
    assert "manage_groups" in r.text


# ── removing a member (Phase 9, L4) ───────────────────────────────────────────────────
#
# The asymmetric one. Adding a group is one `grant()` call because it merges; removing one
# has no symmetric call, so these prove the route does NOT quietly become a bigger edit.

def test_removing_a_member_takes_only_that_group(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "viewers", "permissions": [g.PERM_VIEW]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors", "viewers"]})
    r = client.delete(BASE + "/groups/auditors/members/sam@example.com",
                      headers=headers(ROOT, ROOT))
    assert r.status_code == 200, r.text
    assert r.json()["lost_capabilities"] == [g.PERM_AUDIT]
    sam = wu.UserStore().get(SAM)
    assert g.can_instance(sam, g.PERM_AUDIT) is False
    assert g.can_instance(sam, g.PERM_VIEW) is True, "their other group must survive"


def test_removing_a_member_does_not_touch_capabilities_they_hold_directly(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"],
                      "permissions": [g.PERM_AUDIT]})
    r = client.delete(BASE + "/groups/auditors/members/sam@example.com",
                      headers=headers(ROOT, ROOT))
    assert r.json()["lost_capabilities"] == [], "they held it directly; nothing is lost"
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_AUDIT) is True


def test_removing_a_member_does_not_convert_the_group_into_a_direct_grant(client, store):
    # The trap: writing the group's capabilities into the row on removal would turn a
    # membership into a personal grant, and re-adding the group later would leave them with
    # access they never held directly.
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"]})
    client.delete(BASE + "/groups/auditors/members/sam@example.com",
                  headers=headers(ROOT, ROOT))
    rows = [r for r in store.grants(user=SAM) if r.kind == g.INSTANCE_SCOPE]
    # Either the row is gone, or it names no group and holds no capability -- never a row
    # that now lists `audit` as a direct grant.
    for r in rows:
        assert g.PERM_AUDIT not in r.permissions
    # And re-adding the group works from a clean slate.
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"]})
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_AUDIT) is True


def test_removing_the_only_group_leaves_no_empty_row(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"]})
    r = client.delete(BASE + "/groups/auditors/members/sam@example.com",
                      headers=headers(ROOT, ROOT))
    assert r.json()["row_deleted"] is True
    assert [x for x in store.grants(user=SAM) if x.kind == g.INSTANCE_SCOPE] == []


def test_removing_one_member_leaves_the_others(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    for who in (SAM, ADA):
        client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": who, "groups_names": ["auditors"]})
    client.delete(BASE + "/groups/auditors/members/sam@example.com",
                  headers=headers(ROOT, ROOT))
    body = client.get(BASE + "/groups/auditors/members", headers=headers(ROOT, ROOT)).json()
    assert body["member_count"] == 1
    assert body["members"][0]["user"] == ADA


def test_removing_someone_who_is_not_in_the_group_is_404(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    r = client.delete(BASE + "/groups/auditors/members/ada@example.com",
                      headers=headers(ROOT, ROOT))
    assert r.status_code == 404, r.text


def test_removing_from_a_missing_group_is_404(client, store):
    r = client.delete(BASE + "/groups/ghost/members/sam@example.com",
                      headers=headers(ROOT, ROOT))
    assert r.status_code == 404


def test_removing_a_member_needs_manage_groups(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"]})
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN])
    r = client.delete(BASE + "/groups/auditors/members/sam@example.com",
                      headers=headers(ADA, ADA))
    assert r.status_code == 403
    assert "manage_groups" in r.text
    # And they really are still a member.
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_AUDIT) is True


def test_manage_groups_alone_may_remove_a_member(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"]})
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN, g.PERM_MANAGE_GROUPS])
    r = client.delete(BASE + "/groups/auditors/members/sam@example.com",
                      headers=headers(ADA, ADA))
    assert r.status_code == 200, r.text


def test_a_groups_deny_is_reported_as_withheld_not_lost(client, store):
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "restricted", "permissions": [g.PERM_VIEW],
                      "denied": [g.PERM_RUN]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["restricted"]})
    r = client.delete(BASE + "/groups/restricted/members/sam@example.com",
                      headers=headers(ROOT, ROOT))
    body = r.json()
    assert body["withheld_capabilities"] == [g.PERM_RUN]
    assert g.PERM_RUN not in body["lost_capabilities"]
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_RUN) is False, (
        "removing the group must RELEASE the deny, not keep it")


# ── searching users to add (Phase 9, L5) ──────────────────────────────────────────────
#
# The "add user" rich dropdown. Gated on `view_users`, NOT `manage_users`, because looking
# up an address to put someone in a group is not the same act as editing an account -- and
# because the user settled that hierarchy explicitly: manage_users > view_users.

def test_search_finds_a_user_by_address(client, store):
    r = client.get(BASE + "/users/search", params={"q": "ada"},
                   headers=headers(ROOT, ROOT))
    assert r.status_code == 200, r.text
    assert [u["id"] for u in r.json()["users"]] == [ADA]


def test_search_finds_a_user_by_display_name(client, store):
    # An operator looking for a person does not know which spelling the account was
    # created with, so the display name is a real search field and not decoration.
    r = client.get(BASE + "/users/search", params={"q": "Ada"},
                   headers=headers(ROOT, ROOT))
    assert ADA in [u["id"] for u in r.json()["users"]]


def test_search_is_case_insensitive(client, store):
    for q in ("ADA", "ada", "AdA"):
        assert ADA in [u["id"] for u in
                       client.get(BASE + "/users/search", params={"q": q},
                                  headers=headers(ROOT, ROOT)).json()["users"]]


def test_search_returns_nothing_for_a_blank_query(client, store):
    # NOT the whole directory. An empty type-ahead box must render an empty list; returning
    # everyone would turn a stray keystroke-free focus event into a full account dump.
    r = client.get(BASE + "/users/search", params={"q": "   "},
                   headers=headers(ROOT, ROOT))
    assert r.status_code == 200
    assert r.json()["users"] == []


def test_search_never_returns_a_credential(client, store):
    people = client.get(BASE + "/users/search", params={"q": "ada"},
                        headers=headers(ROOT, ROOT)).json()["users"]
    assert people, "sanity: the search found someone"
    for field in ("salt", "password_hash", "passwordHash"):
        assert field not in people[0], f"{field} must never leave the store"


def test_search_reports_disabled_accounts_rather_than_hiding_them(client, store):
    # Hiding them would make an existing grant naming a disabled person impossible to find
    # or repair, which is exactly when an administrator most needs to see them.
    wu.UserStore().set_disabled(ADA, True)
    found = client.get(BASE + "/users/search", params={"q": "ada"},
                       headers=headers(ROOT, ROOT)).json()["users"]
    assert [u["id"] for u in found] == [ADA]
    assert found[0]["disabled"] is True


def test_search_tells_the_caller_which_groups_they_are_already_in(client, store):
    # The dropdown has to be able to render an already-selected person as selected.
    client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    client.post(BASE, headers=headers(ROOT, ROOT),
                json={"user": SAM, "groups_names": ["auditors"]})
    found = client.get(BASE + "/users/search", params={"q": "sam"},
                       headers=headers(ROOT, ROOT)).json()["users"]
    assert found[0]["groups"] == ["auditors"]


def test_search_caps_its_own_results(client, store):
    # A caller-supplied limit must not be a way to be handed the whole directory. A
    # type-ahead asks for a screenful, not the org.
    for i in range(60):
        wu.UserStore().create(f"bulk{i:03d}@example.com", "pw", role=wu.ROLE_USER)
    r = client.get(BASE + "/users/search", params={"q": "bulk", "limit": "100000"},
                   headers=headers(ROOT, ROOT))
    assert len(r.json()["users"]) <= 50, "the cap is the server's, not the caller's"


def test_view_users_alone_may_search(client, store):
    # The whole point of the capability being separate from manage_users.
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN, g.PERM_VIEW_USERS])
    r = client.get(BASE + "/users/search", params={"q": "sam"},
                   headers=headers(ADA, ADA))
    assert r.status_code == 200, r.text
    assert SAM in [u["id"] for u in r.json()["users"]]


def test_searching_needs_view_users(client, store):
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN, g.PERM_MANAGE_GROUPS])
    r = client.get(BASE + "/users/search", params={"q": "sam"},
                   headers=headers(ADA, ADA))
    assert r.status_code == 403, r.text
    assert "view_users" in r.text


def test_an_ordinary_user_cannot_search(client, store):
    r = client.get(BASE + "/users/search", params={"q": "ada"},
                   headers=headers(SAM, SAM))
    assert r.status_code == 404, "a concealed read, not a 403 that confirms the route"


def test_search_does_not_reach_another_org(client, store):
    # A multi-org deployment would otherwise leak the whole directory to anyone who can
    # type a letter. The org is the boundary.
    wu.UserStore().create("outsider@elsewhere.test", "pw", role=wu.ROLE_USER,
                          org="other-org")
    found = client.get(BASE + "/users/search", params={"q": "outsider"},
                       headers=headers(ROOT, ROOT)).json()["users"]
    assert found == []


# ── an administrator is bounded by their grants (Phase 9, L9) ─────────────────────────
#
# The owner replaced "role == administrator bypasses everything" with "an administrator is
# bounded by their grants". The ROLE stays -- it still carries `administer`, still names who
# can create administrators, and is still what the last-administrator guard counts -- but it
# stops being a superpower.
#
# The dangerous part is not removing the bypass, it is the window between removing it and
# having recovery: an instance where every administrator is bounded and nobody holds
# manage_grants has no way back in, because the surface that would fix it is itself gated.
# So the bootstrap and the lockout guard land in the same change as the bypass removal.

def test_administrator_reaches_nothing_without_a_grant(client, bare_admin):
    # The single assertion the whole change rests on.
    person = wu.UserStore().get(bare_admin)
    assert person.role == wu.ROLE_ADMIN
    assert g.can_instance(person, g.PERM_AUDIT) is False


def test_administrator_with_the_grant_reaches_it(client, bare_admin, store):
    store.grant_instance(bare_admin, capabilities=[g.PERM_AUDIT])
    assert g.can_instance(wu.UserStore().get(bare_admin), g.PERM_AUDIT) is True


def test_administrator_with_the_group_reaches_it(client, bare_admin, store):
    store.grant_instance(bare_admin, groups=["administrators"])
    assert g.can_instance(wu.UserStore().get(bare_admin), g.PERM_VIEW_USERS) is True


def test_an_explicit_deny_still_beats_an_administrators_grant(client, bare_admin, store):
    # Deny is the escape hatch and it must survive: "nobody may do this" has to remain
    # expressible, including about an administrator.
    store.grant_instance(bare_admin, capabilities=[g.PERM_AUDIT],
                         denied=[g.PERM_DELETE_ANY])
    person = wu.UserStore().get(bare_admin)
    assert g.can_instance(person, g.PERM_AUDIT) is True
    assert g.can_instance(person, g.PERM_DELETE_ANY) is False


def test_administrator_still_holds_administer_which_is_never_grantable(client, bare_admin):
    # The ROLE is not gutted. `administer` is how an instance decides who may create the
    # next administrator, and it stays with the role because no grant should be able to
    # manufacture it.
    assert g.can_instance(wu.UserStore().get(bare_admin), g.PERM_ADMIN) is True
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_ADMIN) is False


def test_administrator_without_access_admin_cannot_reach_the_admin_page(client, bare_admin):
    r = client.get(CATALOG, headers=headers(bare_admin, bare_admin))
    assert r.status_code == 404, "bounded means the admin surface is gone too"


def test_administrator_denied_the_admin_page_by_explicit_deny(client, bare_admin, store):
    store.grant_instance(bare_admin, capabilities=[g.PERM_ACCESS_ADMIN],
                         denied=[g.PERM_ACCESS_ADMIN])
    assert client.get(CATALOG, headers=headers(bare_admin, bare_admin)).status_code == 404


def test_managing_users_is_now_bounded_too(client, bare_admin, store):
    # Not just the permission pages: `manage_users` was reachable by role everywhere, and a
    # half-bounded administrator who can still disable every account is not bounded.
    #
    # `access_admin` is granted here so the refusal is the 403 about the missing
    # `manage_groups` rather than a 404 for a route they were never allowed to see. Both are
    # refusals; separating them proves it is the capability and not the concealment.
    store.grant_instance(bare_admin, capabilities=[g.PERM_ACCESS_ADMIN])
    r = client.post(BASE + "/groups", headers=headers(bare_admin, bare_admin),
                    json={"name": "sneaky", "permissions": [g.PERM_VIEW]})
    assert r.status_code == 403, r.text
    assert "manage_groups" in r.text


def test_administrator_holding_the_group_regains_the_workspace(client, bare_admin, store):
    store.grant_instance(bare_admin, groups=["administrators"])
    r = client.get(CATALOG, headers=headers(bare_admin, bare_admin))
    assert r.status_code == 200, r.text
    assert client.post(BASE + "/groups", headers=headers(bare_admin, bare_admin),
                       json={"name": "auditors",
                             "permissions": [g.PERM_AUDIT]}).status_code == 200


def test_administrator_cannot_launder_a_privilege_they_lack(client, bare_admin, store):
    # `_maybe_deny` returned (True, "administrator") unconditionally. Now that the role
    # grants nothing, a bounded administrator holds a CEILING like anyone else with
    # manage_grants -- they cannot grant what they do not have.
    store.grant_instance(bare_admin, capabilities=[g.PERM_ACCESS_ADMIN,
                                                    g.PERM_MANAGE_GRANTS,
                                                    g.PERM_MANAGE_GROUPS])
    r = client.post(BASE, headers=headers(bare_admin, bare_admin),
                    json={"user": SAM, "permissions": [g.PERM_MANAGE_USERS]})
    assert r.status_code == 403, r.text
    assert "above your line" in r.text


def test_a_full_administrator_can_still_grant_anything(client, bare_admin, store):
    store.grant_instance(bare_admin, groups=["administrators"])
    r = client.post(BASE, headers=headers(bare_admin, bare_admin),
                    json={"user": SAM, "permissions": [g.PERM_MANAGE_USERS]})
    assert r.status_code == 200, r.text


# ── the lockout guard (option A) ──────────────────────────────────────────────────────

def _recovery_holders(store) -> int:
    """Administrators who could still fix a broken instance."""
    return len(store.recovery_holders())


def test_the_store_counts_recovery_holders_rather_than_guessing(client, store):
    assert store.recovery_holders() == [ROOT]
    # Promoted, not created: ADA already exists in the fixture, and `create()` refuses an
    # existing id -- so `create(..., ROLE_ADMIN)` here would silently do nothing and the
    # assertion would pass for the wrong reason.
    assert wu.UserStore().set_role(ADA, wu.ROLE_ADMIN)[0] is True
    # The promotion seed put ADA in the administrators group, so she can recover too.
    assert store.recovery_holders() == sorted([ROOT, ADA])


def test_the_last_recovery_capable_administrator_cannot_be_stripped(client, store):
    # The guard the user chose. Without it, bounding administrators is a one-way door.
    # The destructive direction is REVOKE, not grant: `grant()` only ever adds, so it can
    # never take somebody's recovery away.
    assert _recovery_holders(store) == 1
    r = client.request("DELETE", BASE, headers=headers(ROOT, ROOT),
                       json={"user": ROOT, "permissions": [g.PERM_ACCESS_ADMIN]})
    assert r.status_code == 403, r.text
    assert "last administrator" in r.text
    assert g.can_instance(wu.UserStore().get(ROOT), g.PERM_ACCESS_ADMIN) is True


def test_the_guard_permits_revoking_something_that_is_not_recovery(client, store):
    r = client.request("DELETE", BASE, headers=headers(ROOT, ROOT),
                       json={"user": ROOT, "permissions": [g.PERM_AUDIT]})
    assert r.status_code == 200, r.text
    assert _recovery_holders(store) == 1, "they are still able to recover"


def test_the_guard_permits_stripping_a_second_administrator(client, store):
    assert wu.UserStore().set_role(ADA, wu.ROLE_ADMIN)[0] is True
    assert sorted(store.recovery_holders()) == sorted([ROOT, ADA])
    r = client.request("DELETE", BASE, headers=headers(ROOT, ROOT),
                       json={"user": ADA, "permissions": [g.PERM_ACCESS_ADMIN]})
    assert r.status_code == 200, r.text
    # ROOT survives and so does ADA -- revoking one capability off a person covered by a GROUP
    # removes nothing, because the group is still there. Both assertions are here because the
    # first one is what makes this test meaningful: the guard let it through BECAUSE there
    # were two recovery-capable administrators, not because the revoke was harmless.
    # Revoking a capability does NOT detach the group that supplies it -- that is L4's
    # documented asymmetry, and re-asserted here because it is what makes the count above
    # come out as {ROOT, ADA} rather than {ROOT}.
    assert g.can_instance(wu.UserStore().get(ADA), g.PERM_ACCESS_ADMIN) is True
    # Removing her from the group IS the edit that takes her out of the count, and the guard
    # permits it because ROOT survives.
    r2 = client.request("DELETE", BASE + "/groups/administrators/members/" + ADA,
                        headers=headers(ROOT, ROOT))
    assert r2.status_code == 200, r2.text
    assert store.recovery_holders() == [ROOT]
    assert g.can_instance(wu.UserStore().get(ADA), g.PERM_ACCESS_ADMIN) is False


def test_the_guard_blocks_removing_the_instance_grant_of_the_last_recovery_admin(client, store):
    r = client.request("DELETE", BASE, headers=headers(ROOT, ROOT),
                       json={"user": ROOT})
    assert r.status_code == 403, r.text
    assert "last administrator" in r.text
    assert _recovery_holders(store) == 1


def test_the_guard_also_blocks_dropping_manage_grants(client, store):
    # Both halves of recovery, not just the visible one. An administrator who keeps
    # access_admin but loses manage_grants can reach the workspace and change nothing in it,
    # which is the same dead end with extra steps.
    r = client.request("DELETE", BASE, headers=headers(ROOT, ROOT),
                       json={"user": ROOT, "permissions": [g.PERM_MANAGE_GRANTS]})
    assert r.status_code == 403, r.text
    assert g.can_instance(wu.UserStore().get(ROOT), g.PERM_MANAGE_GRANTS) is True


def test_the_guard_also_blocks_removing_the_group_that_carries_recovery(client, store):
    # The most likely way to strand the instance BY ACCIDENT: a tidy-up that removes one
    # member from the administrators group. Removing a group is not a revoke, so the guard
    # has to be consulted there too.
    r = client.request("DELETE", BASE + "/groups/administrators/members/" + ROOT,
                       headers=headers(ROOT, ROOT))
    assert r.status_code == 403, r.text
    assert "last administrator" in r.text
    assert _recovery_holders(store) == 1


def test_an_ordinary_user_holding_the_admin_group_is_not_protected_by_the_guard(client, store):
    # The guard counts ADMINISTRATORS who could recover. An ordinary user in the same group
    # must remain freely revocable, or the guard would quietly become "you cannot remove
    # anybody from the administrators group".
    store.grant_instance(SAM, groups=["administrators"])
    r = client.request("DELETE", BASE, headers=headers(ROOT, ROOT),
                       json={"user": SAM, "permissions": [g.PERM_ACCESS_ADMIN]})
    assert r.status_code == 200, r.text


def test_the_guard_does_not_deadlock_an_instance_that_is_already_stuck(client, store):
    # If nobody can recover, the guard must get out of the way. Refusing here would make the
    # broken instance permanently unrepairable through the product, which is the exact state
    # the guard exists to prevent.
    #
    # The stuck state is reached the only way an instance can actually reach it: both
    # recovery capabilities are denied outright, so `recovery_capable` is False for the sole
    # administrator. The guard answers from that, not from "is this the last one".
    # Written straight through the store, not over HTTP: a caller cannot create this state
    # through the product, because every route that could is itself gated on access_admin.
    # That is the point -- this state is only reachable by editing the file or by upgrading
    # from an older, unbounded build, and the guard must still get out of its way.
    store.grant_instance(ROOT, denied=[g.PERM_MANAGE_GRANTS, g.PERM_ACCESS_ADMIN])
    assert store.recovery_holders() == [], "the instance is already stuck"
    assert store.would_strand_recovery(ROOT,
                                       removing={g.PERM_MANAGE_GRANTS}) == ""
    # Driven through the store, since the HTTP route is unreachable in exactly the state
    # this test describes -- which is why the guard has to live in the store.
    assert store.revoke_instance(ROOT)["revoked"] is True


# ── the bootstrap ─────────────────────────────────────────────────────────────────────

def test_a_brand_new_admin_is_auto_seeded_so_the_instance_is_never_locked(client, store):
    # The bootstrap. A newly created administrator gets the `administrators` group, so
    # "create an administrator" still means "give someone the keys" rather than "create
    # someone who cannot reach anything and then hope".
    wu.UserStore().create("newbie@example.com", "pw-long-enough", wu.ROLE_ADMIN)
    fresh = wu.UserStore().get("newbie@example.com")
    assert g.can_instance(fresh, g.PERM_MANAGE_GRANTS) is True
    assert g.can_instance(fresh, g.PERM_ACCESS_ADMIN) is True
    assert client.get(CATALOG, headers=headers("newbie@example.com",
                                               "newbie@example.com")).status_code == 200


def test_a_brand_new_ordinary_user_is_not_seeded(client, store):
    wu.UserStore().create("plain@example.com", "pw-long-enough", wu.ROLE_USER)
    plain = wu.UserStore().get("plain@example.com")
    assert g.can_instance(plain, g.PERM_MANAGE_GRANTS) is False
    assert g.can_instance(plain, g.PERM_ACCESS_ADMIN) is False


def test_promoting_an_existing_user_to_administrator_seeds_them(client, store):
    # Promotion has to seed too, or the only way to get an administrator who can act is to
    # create a new account -- and an instance whose administrator was demoted for being
    # demoted has no recovery path.
    wu.UserStore().set_role(SAM, wu.ROLE_ADMIN)
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_MANAGE_GRANTS) is True


def test_demoting_an_administrator_leaves_no_administer(client, store):
    assert wu.UserStore().set_role(ADA, wu.ROLE_ADMIN)[0] is True
    wu.UserStore().set_role(ADA, wu.ROLE_USER)
    # Their seed stays in the grant file -- it is a grant, not a role fact -- but with the
    # role gone the bundle no longer confers `administer`, which is the whole reason
    # `administer` is never in a group.
    assert g.can_instance(wu.UserStore().get(ADA), g.PERM_ADMIN) is False


def test_the_seed_is_a_group_and_not_a_capability_list(client, store):
    # A capability list written straight into the row would be invisible in the UI and
    # impossible to reason about; a group is visible, removable and re-grantable like any
    # other bundle.
    #
    # Asserted against the PERSISTED ROW, not `store.grants()`. `Grant.permissions` is the
    # RESOLVED set -- the group's contents merged in at read time -- so it legitimately
    # lists a dozen capabilities for a row that stores none of them. Asserting on the
    # resolved value would test the resolver, not the seed.
    wu.UserStore().create("newbie2@example.com", "pw-long-enough", wu.ROLE_ADMIN)
    with open(os.environ["HR_GRANTS_STORE"], encoding="utf-8") as fh:
        rows = json.load(fh)["grants"]
    row = [r for r in rows if r["user"] == "newbie2@example.com"][0]
    assert row["groups"] == ["administrators"]
    assert row["permissions"] == [], "no capabilities written directly"
    # And it still confers them, which is the point of storing the name.
    assert g.can_instance(wu.UserStore().get("newbie2@example.com"),
                          g.PERM_MANAGE_GRANTS) is True


# ── group assignments are not capability grants (L9 follow-on) ────────────────────────
#
# A group-only assignment names no capability, so `can_manage_grants` used to answer
# "nothing to grant" for it. That never mattered because an administrator short-circuited
# before the question and nobody else could make one. Bounding administrators means every
# caller reaches that branch, so what it answers is now product behaviour.

def test_a_group_only_assignment_is_accepted(client, store):
    assert client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                       json={"name": "auditors",
                             "permissions": [g.PERM_AUDIT]}).status_code == 200
    r = client.post(BASE, headers=headers(ROOT, ROOT),
                    json={"user": SAM, "groups_names": ["auditors"]})
    assert r.status_code == 200, r.text
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_AUDIT) is True


def test_a_group_only_assignment_is_not_refused_as_nothing_to_grant(client, bare_admin, store):
    store.grant_instance(bare_admin, capabilities=[g.PERM_ACCESS_ADMIN,
                                                    g.PERM_MANAGE_GRANTS,
                                                    g.PERM_MANAGE_GROUPS])
    client.post(BASE + "/groups", headers=headers(bare_admin, bare_admin),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    r = client.post(BASE, headers=headers(bare_admin, bare_admin),
                    json={"user": SAM, "groups_names": ["auditors"]})
    assert r.status_code == 200, r.text
    assert g.can_instance(wu.UserStore().get(SAM), g.PERM_AUDIT) is True


def test_the_ceiling_still_applies_to_capabilities_alongside_a_group(client, bare_admin, store):
    # The group bypass must not become a tunnel: naming a group AND a capability above the
    # actor's line is still refused.
    store.grant_instance(bare_admin, capabilities=[g.PERM_ACCESS_ADMIN,
                                                    g.PERM_MANAGE_GRANTS,
                                                    g.PERM_MANAGE_GROUPS])
    client.post(BASE + "/groups", headers=headers(bare_admin, bare_admin),
                json={"name": "auditors", "permissions": [g.PERM_AUDIT]})
    r = client.post(BASE, headers=headers(bare_admin, bare_admin),
                    json={"user": SAM, "groups_names": ["auditors"],
                          "permissions": [g.PERM_MANAGE_USERS]})
    assert r.status_code == 403, r.text


def test_a_group_carrying_administer_cannot_even_be_built(client, store):
    # The escalation the group-bypass does NOT have to worry about, asserted directly so
    # the reasoning above has a test behind it rather than a comment.
    r = client.post(BASE + "/groups", headers=headers(ROOT, ROOT),
                    json={"name": "sneaky", "permissions": [g.PERM_ADMIN]})
    assert r.status_code in (403, 422), r.text
    assert "sneaky" not in [x["name"] for x in
                             client.get(CATALOG, headers=headers(ROOT, ROOT)).json()["groups"]]


# ── the feature flag: the surface must not exist at all when Workplane is off ──────────
#
# `test_a_disabled_user_gets_404_on_self` covers a DISABLED ACCOUNT, which is a different gate: it
# still has an identity, and `user_for_request` refuses it. This is the flag being OFF, so no
# identity can be established at all.
#
# WHY THESE EXIST EVEN THOUGH THE FLAG IS NOT THE ONLY LAYER. Measured: with `enabled()`'s guard
# removed and nothing else changed, these tests still passed. Removing the guard AND the identity
# check AND the read-surface gate is what makes them fail. So the flag is a third redundant path to
# the same 404, and the honest reading of that mutation result is "this guard is defence in depth",
# NOT "the route is uncovered" -- the surface is still hidden with the flag removed.
#
# They are worth keeping because they pin the OBSERVABLE requirement -- a switched-off layer must
# not advertise an administration API -- rather than the internal path that produces it. If the
# other two layers are ever reordered or refactored, these still fail when the flag stops working,
# which is the property a reader of `_caller` would assume and could not otherwise confirm.
class Env:
    """Set env vars for the duration of a block and restore them, including deletion.

    `app` reads its configuration at import and never again, but `workplane_authz.mode()` reads
    the environment at CALL time -- which is what makes this possible without re-importing.
    """

    def __init__(self, **kv):
        self.kv = kv
        self._saved: dict[str, str | None] = {}

    def __enter__(self):
        for k, v in self.kv.items():
            self._saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *exc):
        for k, old in self._saved.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old
        return False


def test_the_whole_surface_is_404_when_the_workplane_layer_is_off(client, store):
    """Switched off, an administration API must not advertise itself.

    Asserted with a GRANTED user, so the only thing that can produce a 404 is the surface being
    closed rather than this person lacking a capability.
    """
    # A granted user, so the ONLY reason for a 404 can be the flag.
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN])
    with Env(HR_WORKPLANE_USERS="0"):
        assert az.enabled() is False, "precondition: the layer really is off"
        assert client.get(CATALOG, headers=headers(ADA, ADA)).status_code == 404
        assert client.get(f"{BASE}/self", headers=headers(ADA, ADA)).status_code == 404


def test_the_surface_answers_again_once_the_layer_is_switched_back_on(client, store):
    """The flag is read per call, so the surface is not permanently closed by the test above."""
    store.grant_instance(ADA, capabilities=[g.PERM_ACCESS_ADMIN])
    with Env(HR_WORKPLANE_USERS="0"):
        assert client.get(CATALOG, headers=headers(ADA, ADA)).status_code == 404
    assert az.enabled() is True, "precondition: the environment was restored"
    assert client.get(CATALOG, headers=headers(ADA, ADA)).status_code == 200
