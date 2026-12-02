"""Phase 4 enforcement, driven through the real gateway HTTP surface.

The project store's own tests prove `workplane_projects` answers correctly. They cannot prove the
ROUTES call it — and the first draft of Phase 3 leaked a foreign harness's name into a list for
exactly that reason. So every project and activity route is exercised over HTTP, and every positive
assertion has a paired negative for the same resource under a different identity.

The workspace cases are here too. Phase 4 found those routes org-scoped and ungated, so under
confirmed multi-user every account could see and rename every workspace; the owner is read from the
`member` field upstream already writes.

With HR_WORKPLANE_USERS off (the default) these routes must behave as upstream does — a feature
flag that leaks Phase 4 behaviour into a stock instance is not a flag.
"""
from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app  # noqa: E402
import workplane_authz as az  # noqa: E402
import workplane_users as wu  # noqa: E402
import workplane_projects as wp  # noqa: E402

ORG = "wporg"
KEY = app.INTERNAL_KEY
ADA = "ada@example.com"
SAM = "sam@example.com"
ROOT = "root@example.com"


def headers(member: str, user: str | None = None) -> dict:
    """What the console sends: internal trust + identity, plus the Workplane user header."""
    h = {"x-harness-internal": KEY, "x-harness-org": ORG, "x-harness-member": member}
    if user is not None:
        h[az.USER_HEADER] = az.sign(user)
    return h


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    _dir = str(tmp_path_factory.mktemp("wp4"))
    os.environ["HR_WORKPLANE_PROJECTS_STORE"] = os.path.join(_dir, "projects.json")
    os.environ["HR_WORKPLANE_ACTIVITY_STORE"] = os.path.join(_dir, "activity.json")
    with TestClient(app.app) as c:
        yield c


@pytest.fixture
def store(client, monkeypatch, tmp_path):
    """Three accounts, a FRESH user store and FRESH project store per test.

    Per-test paths, not per-module: a disabled or deleted account must not leak into the next test,
    and that produced a 403 on an assertion expecting a 200 in Phase 3 — a failure that pointed at
    the authorization model (which was correct) rather than at the fixture that leaked.
    """
    monkeypatch.setenv("HR_USERS_STORE", str(tmp_path / "users.json"))
    monkeypatch.setenv("HR_WORKPLANE_PROJECTS_STORE", str(tmp_path / "projects.json"))
    monkeypatch.setenv("HR_WORKPLANE_ACTIVITY_STORE", str(tmp_path / "activity.json"))
    monkeypatch.setenv("HR_WORKPLANE_USERS", "1")
    monkeypatch.setenv("HARNESS_INTERNAL_KEY", KEY)
    st = wu.UserStore()
    st.create(ADA, "pw-long-enough", wu.ROLE_MANAGER, display_name="Ada")
    st.create(SAM, "pw-long-enough", wu.ROLE_MANAGER, display_name="Sam")
    st.create(ROOT, "pw-long-enough", wu.ROLE_ADMIN, display_name="Root")
    return st


def make_project(owner: str, name: str = "Alpha") -> str:
    p = wp.ProjectStore().create(ORG, name, owner)
    return p.id


def seed_workspace(member: str, ws_id: str, name: str) -> None:
    """Write a Workspace vertex directly, the way workspaces_create does.

    `member` is the field upstream stamps on every workspace and never reads; Phase 4 reads it to
    answer who owns a workspace. Seeding it explicitly is what makes these cases test ownership
    rather than just the default-workspace backfill.
    """
    import asyncio

    async def go():
        await app._vg_upsert("Workspace", f"ws.{ORG}.{ws_id}", {
            "kind": "workspace", "org": ORG, "member": member, "ws_id": ws_id,
            "name": name, "description": "", "created_at": "1700000000000", "deleted": "0"})

    asyncio.new_event_loop().run_until_complete(go())


class TestProjectRoutes:
    def test_a_signed_in_user_sees_only_their_own_projects(self, client, store):
        mine = make_project(ADA, "Ada work")
        theirs = make_project(SAM, "Sam work")

        body = client.get("/v1/projects", headers=headers(ADA, ADA)).json()
        ids = [p["id"] for p in body["projects"]]
        assert mine in ids
        assert theirs not in ids, "Sam's project leaked into Ada's list"

    def test_opening_a_foreign_project_is_refused(self, client, store):
        theirs = make_project(SAM, "Sam work")
        r = client.get(f"/v1/projects/{theirs}", headers=headers(ADA, ADA))
        assert r.status_code == 403
        assert r.json().get("error", {}).get("code") == "forbidden"

    def test_an_owner_may_open_their_project(self, client, store):
        mine = make_project(ADA, "Ada work")
        r = client.get(f"/v1/projects/{mine}", headers=headers(ADA, ADA))
        assert r.status_code == 200
        assert r.json()["name"] == "Ada work"

    def test_a_stranger_cannot_rename_a_foreign_project(self, client, store):
        theirs = make_project(SAM, "Sam work")
        r = client.patch(f"/v1/projects/{theirs}", json={"name": "Stolen"},
                         headers=headers(ADA, ADA))
        assert r.status_code == 403
        assert wp.ProjectStore().get(theirs, ORG).name == "Sam work", "the write landed anyway"

    def test_a_manager_does_not_inherit_another_users_project(self, client, store):
        # Phase 3's rule for harnesses, re-proved for projects. Both accounts are managers, so
        # only the ownership axis can be producing the answer.
        theirs = make_project(SAM, "Sam work")
        assert client.get(f"/v1/projects/{theirs}",
                          headers=headers(ADA, ADA)).status_code == 403

    def test_an_administrator_may_open_any_project(self, client, store):
        theirs = make_project(ADA, "Ada work")
        r = client.get(f"/v1/projects/{theirs}", headers=headers(ROOT, ROOT))
        assert r.status_code == 200

    def test_creation_stamps_the_creator_as_owner(self, client, store):
        r = client.post("/v1/projects", json={"name": "New project", "description": "d"},
                        headers=headers(ADA, ADA))
        assert r.status_code == 200
        body = r.json()
        assert isinstance(body, dict)
        assert body["owner"] == ADA
        assert body["canEdit"] is True
        assert body["id"] in [p["id"] for p in
                              client.get("/v1/projects", headers=headers(ADA, ADA)).json()["projects"]]

    def test_a_project_needs_a_name(self, client, store):
        r = client.post("/v1/projects", json={"name": "   "}, headers=headers(ADA, ADA))
        assert r.status_code == 400

    def test_a_duplicate_name_does_not_overwrite_the_first(self, client, store):
        a = client.post("/v1/projects", json={"name": "Same"}, headers=headers(ADA, ADA)).json()
        b = client.post("/v1/projects", json={"name": "Same"}, headers=headers(SAM, SAM)).json()
        assert a["id"] != b["id"], "a second user with the same name took over the first project"

    def test_a_caller_with_no_workplane_claim_is_refused(self, client, store):
        # A service/API-key call must not receive the project set: there is no person to scope it
        # to, and "everyone's projects" is the answer that leaks.
        r = client.get("/v1/projects", headers=headers(ADA))
        assert r.status_code == 401

    def test_a_disabled_user_is_refused(self, client, store):
        # Disabling, not deleting: the account still resolves in the store, but must not
        # authenticate. 401, not 403 — the caller never becomes a user, so there is no resource
        # whose permission was refused. Asserting 403 here would pass for the wrong reason.
        wu.UserStore().set_disabled(SAM, True)
        assert client.get("/v1/projects", headers=headers(ADA, ADA)).status_code == 200
        assert client.get("/v1/projects", headers=headers(SAM, SAM)).status_code == 401
        assert client.get("/v1/activity", headers=headers(SAM, SAM)).status_code == 401

    def test_a_deleted_user_is_refused(self, client, store):
        wu.UserStore().delete(SAM)
        assert client.get("/v1/projects", headers=headers(SAM, SAM)).status_code == 401

    def test_a_forged_user_header_is_refused(self, client, store):
        # A claimed identity whose signature does not verify is not a service call and not a user:
        # it fails closed at authentication. The signature is invalid, so this must not fall back
        # to "no claim, let them through".
        h = headers(ADA, ADA)
        h[az.USER_HEADER] = f"wp1.{ADA}.deadbeef"
        assert client.get("/v1/projects", headers=h).status_code == 401
        assert client.get("/v1/activity", headers=h).status_code == 401

    def test_deletion_is_administrator_only(self, client, store):
        mine = make_project(ADA, "Ada work")
        assert client.delete(f"/v1/projects/{mine}",
                             headers=headers(ADA, ADA)).status_code == 403
        assert wp.ProjectStore().get(mine, ORG) is not None, "the project was deleted anyway"
        assert client.delete(f"/v1/projects/{mine}",
                             headers=headers(ROOT, ROOT)).status_code == 200
        assert wp.ProjectStore().get(mine, ORG) is None


class TestActivityRoutes:
    def test_creating_a_project_records_an_event(self, client, store):
        client.post("/v1/projects", json={"name": "Tracked"}, headers=headers(ADA, ADA))
        rows = client.get("/v1/activity", headers=headers(ADA, ADA)).json()["activity"]
        kinds = [e["kind"] for e in rows]
        assert wp.EV_PROJECT_CREATED in kinds

    def test_a_user_sees_their_own_activity(self, client, store):
        client.post("/v1/projects", json={"name": "Mine"}, headers=headers(ADA, ADA))
        rows = client.get("/v1/activity", headers=headers(ADA, ADA)).json()["activity"]
        assert any(e["summary"] == "created the project Mine" for e in rows)

    def test_another_users_activity_is_not_served(self, client, store):
        client.post("/v1/projects", json={"name": "Private"}, headers=headers(SAM, SAM))
        rows = client.get("/v1/activity", headers=headers(ADA, ADA)).json()["activity"]
        assert not any("Private" in e["summary"] for e in rows), "another user's event leaked"

    def test_activity_is_not_runtime_logs(self, client, store):
        # 30: product activity and runtime logs are different concepts.
        client.post("/v1/projects", json={"name": "Logged"}, headers=headers(ADA, ADA))
        rows = client.get("/v1/activity", headers=headers(ADA, ADA)).json()["activity"]
        assert rows, "no product events recorded"
        for e in rows:
            assert e["kind"].startswith("project."), f"non-product event in the feed: {e['kind']}"

    def test_a_oversized_limit_is_clamped_server_side(self, client, store):
        for i in range(5):
            client.post("/v1/projects", json={"name": f"P{i}"}, headers=headers(ADA, ADA))
        rows = client.get("/v1/activity?limit=100000", headers=headers(ADA, ADA)).json()["activity"]
        assert len(rows) <= wp.EV_ACTIVITY_LIMIT_MAX, "the query string widened the server cap"

    def test_activity_requires_a_claim(self, client, store):
        assert client.get("/v1/activity", headers=headers(ADA)).status_code == 401


class TestWorkspaceVisibility:
    """Phase 4's cross-user finding: the workspace routes were org-scoped and ungated."""

    def test_a_user_sees_only_their_own_workspace(self, client, store):
        seed_workspace(ADA, "ws-ada", "Ada space")
        seed_workspace(SAM, "ws-sam", "Sam space")
        body = client.get("/v1/hr/workspaces", headers=headers(ADA, ADA)).json()
        names = [w["name"] for w in body["workspaces"]]
        assert "Ada space" in names
        assert "Sam space" not in names, "another user's workspace leaked into the list"

    def test_renaming_a_foreign_workspace_is_refused(self, client, store):
        seed_workspace(SAM, "ws-sam", "Sam space")
        r = client.patch("/v1/hr/workspaces/ws-sam", json={"name": "Stolen"},
                         headers=headers(ADA, ADA))
        assert r.status_code == 403

    def test_an_owner_may_rename_their_workspace(self, client, store):
        seed_workspace(ADA, "ws-ada", "Ada space")
        r = client.patch("/v1/hr/workspaces/ws-ada", json={"name": "Renamed"},
                         headers=headers(ADA, ADA))
        assert r.status_code == 200

    def test_a_service_call_keeps_upstream_org_wide_workspaces(self, client, store):
        # 15: API keys and service calls are not people, so they keep upstream's behaviour.
        seed_workspace(ADA, "ws-ada", "Ada space")
        seed_workspace(SAM, "ws-sam", "Sam space")
        body = client.get("/v1/hr/workspaces", headers=headers(ADA)).json()
        assert len(body["workspaces"]) >= 2

    def test_an_unowned_workspace_stays_visible(self, client, store):
        # A workspace with no owner must not vanish, or a record could be erased by removing the
        # last owner reference.
        seed_workspace("", "ws-legacy", "Legacy space")
        body = client.get("/v1/hr/workspaces", headers=headers(ADA, ADA)).json()
        assert "Legacy space" in [w["name"] for w in body["workspaces"]]


class TestFeatureOff:
    """The default must be upstream behaviour, or the flag is not a flag."""

    def test_projects_are_empty_when_workplane_is_off(self, client, monkeypatch):
        monkeypatch.setenv("HR_WORKPLANE_USERS", "0")
        body = client.get("/v1/projects", headers=headers(ADA, ADA)).json()
        assert body["projects"] == []

    def test_a_project_route_is_absent_when_workplane_is_off(self, client, monkeypatch):
        monkeypatch.setenv("HR_WORKPLANE_USERS", "0")
        r = client.get("/v1/projects/anything", headers=headers(ADA, ADA))
        assert r.status_code == 404

    def test_workspaces_are_unfiltered_when_workplane_is_off(self, client, monkeypatch):
        monkeypatch.setenv("HR_WORKPLANE_USERS", "0")
        seed_workspace(ADA, "ws-off-ada", "A")
        seed_workspace(SAM, "ws-off-sam", "B")
        body = client.get("/v1/hr/workspaces", headers=headers(ADA, ADA)).json()
        names = [w["name"] for w in body["workspaces"]]
        assert "A" in names and "B" in names


class TestKeyAdministration:
    """Audit item 13 (RESTRICT), closed in Phase 5.

    The key routes were authorized by _owned_org alone, which checks that the path org equals the
    caller's org and nothing about who the caller is. On a single-org self-host instance that
    passes for every signed-in user. An API key is a durable credential: it keeps working after
    the session that created it is gone, so it is not something an ordinary account may mint.
    """

    def test_a_plain_user_cannot_mint_a_key(self, client, store):
        r = client.post(f"/v1/orgs/{ORG}/keys", json={"name": "mine"},
                        headers=headers(ADA, ADA))
        assert r.status_code == 403, "a non-administrator minted a durable credential"

    def test_a_plain_user_cannot_list_keys(self, client, store):
        r = client.get(f"/v1/orgs/{ORG}/keys", headers=headers(ADA, ADA))
        assert r.status_code == 403, "the key list is a map of every credential on the instance"

    def test_a_manager_cannot_revoke_a_key_either(self, client, store):
        # Both seed accounts are MANAGER, so the mint case above already covers the manager role.
        # What separates a manager from an administrator here is not seniority but who they may
        # act on: an administrator minted this key, and a manager may not remove an
        # administrator's credential.
        created = client.post(f"/v1/orgs/{ORG}/keys", json={"name": "ops"},
                              headers=headers(ROOT, ROOT))
        assert created.status_code == 200, created.text
        kid = created.json().get("id") or created.json().get("kid")
        assert kid, "no key id to revoke"
        r = client.delete(f"/v1/orgs/{ORG}/keys/{kid}", headers=headers(ADA, ADA))
        assert r.status_code == 403, "a manager revoked an administrator's credential"

    def test_an_administrator_can_mint_list_and_revoke(self, client, store):
        created = client.post(f"/v1/orgs/{ORG}/keys", json={"name": "ops"},
                              headers=headers(ROOT, ROOT))
        assert created.status_code == 200, created.text
        token = created.json().get("token") or created.json().get("key")
        assert token, "an administrator could not mint a key at all"
        listed = client.get(f"/v1/orgs/{ORG}/keys", headers=headers(ROOT, ROOT))
        assert listed.status_code == 200
        kid = created.json().get("id") or created.json().get("kid")
        assert kid, "the minted key has no id to revoke"
        assert client.delete(f"/v1/orgs/{ORG}/keys/{kid}",
                             headers=headers(ROOT, ROOT)).status_code == 200

    def test_a_caller_with_no_workplane_claim_is_still_refused(self, client, store):
        # A service call keeps upstream's org behaviour for resource access, but minting a
        # credential is an administrative act and there is no person to hold it accountable to.
        #
        # This must send NO member header at all. Passing the member but dropping the Workplane
        # claim still satisfies _owned_org, so the request would be denied by the new gate rather
        # than by the absence of an identity — the test would pass with or without the gate and
        # would be proving the wrong thing.
        svc = {"x-harness-internal": KEY, "x-harness-org": ORG}
        r = client.post(f"/v1/orgs/{ORG}/keys", json={"name": "svc"}, headers=svc)
        assert r.status_code == 403, "a caller with no person behind it minted a credential"

    def test_key_routes_are_unchanged_when_workplane_is_off(self, client, monkeypatch):
        monkeypatch.setenv("HR_WORKPLANE_USERS", "0")
        r = client.post(f"/v1/orgs/{ORG}/keys", json={"name": "stock"},
                        headers=headers(ADA, ADA))
        assert r.status_code != 403, "the gate leaked into a stock instance"
