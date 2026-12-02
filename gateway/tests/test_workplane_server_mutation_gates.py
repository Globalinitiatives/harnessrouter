"""Phase 7, second pass: the remaining public mutation routes §56 and §67 name.

The first pass closed plugin publish and the public harness PUT/DELETE. This file covers the rest
of the same defect class. The pattern is identical and worth stating once: an org-scoped route got a
Workplane gate in Phase 3, its public twin did not, and the public twin is the one the console calls.
`_pub_org_member` and `_principal` answer WHICH org; neither answers WHO the caller is, so on a
single-org self-host instance every signed-in user passed.

Routes covered, and what each one is:

  * `POST /v1/harnesses/{hid}/servers/{sid}/query` and the two `.../servers/plugs` routes resolve
    their harness through `_harness_for_route`, which binds org and deleted-state and nothing else.
    Attaching a plug grants a harness a new capability — a GitHub token, a browser — so this is an
    edit of that harness, not a read of it.
  * `.../sessions/{sid}/scene|export|media` resolve through `_media_route`, which upstream hardened
    carefully against cross-harness and cross-session confusion. It binds resource to resource; it
    does not bind any of it to a person.

Deliberately NOT gated here, and why:

  * `POST /v1/harnesses`, `POST /v1/environments`, `POST /v1/hr/workspaces`,
    `POST /v1/kits/{kit_id}/launch`, the two upload routes. Creating a resource has no existing owner
    to check, so there is nothing for a gate to compare the caller against; upstream stamps the
    creator as `member`, which is what makes the resource ownable afterwards. `workspaces_create`
    already refuses anonymous callers explicitly, and inventing a permission for "make something new"
    would gate a path the contract does not ask to be gated.
  * `POST /internal/backfill-workspace` is `Depends(_internal_only)` already.

Every case pairs a refusal for a stranger with success for the owner, because a gate that refuses
everyone passes the denial half on its own. Each route that reaches a runner carries a stubbed one,
so a 403 assertion cannot pass on a 503.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app  # noqa: E402
import workplane_authz as az  # noqa: E402
import workplane_users as wu  # noqa: E402

ORG = "wporg"
KEY = app.INTERNAL_KEY
ADA = "ada@example.com"
SAM = "sam@example.com"
ROOT = "root@example.com"


def headers(member: str, user: str | None = None) -> dict:
    h = {"x-harness-internal": KEY, "x-harness-org": ORG, "x-harness-member": member}
    if user is not None:
        h[az.USER_HEADER] = az.sign(user)
    return h


@pytest.fixture(scope="module")
def client():
    with TestClient(app.app) as c:
        yield c


@pytest.fixture
def store(client, monkeypatch, tmp_path):
    monkeypatch.setenv("HR_USERS_STORE", str(tmp_path / "users.json"))
    monkeypatch.setenv("HR_WORKPLANE_USERS", "1")
    monkeypatch.setenv("HARNESS_INTERNAL_KEY", KEY)
    st = wu.UserStore()
    st.create(ADA, "pw-long-enough", wu.ROLE_MANAGER, display_name="Ada")
    st.create(SAM, "pw-long-enough", wu.ROLE_MANAGER, display_name="Sam")
    st.create(ROOT, "pw-long-enough", wu.ROLE_ADMIN, display_name="Root")
    return st


@pytest.fixture
def no_runner(monkeypatch):
    """Stub the hosted-resource layer, returning each helper's REAL shape.

    Two lessons, both from a first draft that stubbed everything to one `_OK` object:

    * `_hosted_resolve` returns the tuple `(entry, record)`, and the routes unpack it. A single
      response object raised `TypeError: cannot unpack non-iterable _OK` inside app.py, so every
      case failed on plumbing and none of them reached an authorization decision.
    * `TestClient.delete()` takes no `json=` argument; the body goes in `content=`.

    The stubs are deliberately minimal: nothing here is under test except who may call the route,
    and returning plausible shapes is what lets the route reach its own gate.
    """
    class _Resp:
        status_code = 200
        text = "{}"
        content = b"{}"
        headers: dict = {}

        def json(self):
            return {"status": {"browser": "connected"}, "tools": [], "plugs": ["browser"]}

    async def fake_resolve(server, hid, org, servers, **kw):
        # (entry, record). `rec` must carry `engine` and `dsn`: run_server_query passes them
        # straight to sql_plane, and a record without them raises KeyError('engine') inside the
        # route — which the first draft did, failing every case on plumbing.
        return ({"id": kw.get("entry_id") or "db1", "server": server},
                {"id": "rec", "server": server, "connected": True,
                 "engine": "sqlite", "dsn": ":memory:", "name": "db1"})

    async def fake_none(*a, **kw):
        return None

    monkeypatch.setattr(app, "_hosted_resolve", fake_resolve, raising=False)
    for name in ("_plugs_attach", "_plugs_detach", "_mcp_write", "_hosted_scrub_removed",
                 "_plugs_ensure_required", "_plugs_server_out"):
        if hasattr(app, name):
            monkeypatch.setattr(app, name, fake_none, raising=False)
    # `_plugs_server_out` is AWAITED. A sync lambda here raised
    # "TypeError: object dict can't be used in 'await' expression" inside the route, failing every
    # plug case on plumbing before any authorization decision was reached.
    async def fake_plugs_out(org, entry, rec):
        return {"status": {"browser": "connected"}, "tools": [], "plugs": ["browser"]}

    monkeypatch.setattr(app, "_plugs_server_out", fake_plugs_out, raising=False)

    # sql_plane would open a real connection. Refused on a foreign harness the answer must come from
    # the gate, so a stub that always succeeds is safe: it can only be reached once a caller is
    # already allowed.
    async def fake_query(engine, dsn, sql, max_rows):
        return {"columns": ["n"], "rows": [[1]], "rowCount": 1, "truncated": False}

    monkeypatch.setattr(app.sql_plane, "run_query", fake_query, raising=False)
    # The real method is `introspect`, not `inspect_schema`, and it takes sample_rows as a keyword.
    # A stub named after the wrong method left the real one in place, which opened a real
    # connection and then failed on an unexpected `timeout` kwarg.
    async def fake_introspect(engine, dsn, *, sample_rows=0, timeout=None):
        return {"tables": [], "sampled": False, "engine": engine}

    monkeypatch.setattr(app.sql_plane, "introspect", fake_introspect, raising=False)

    # post_media_export answers 501 export_unavailable when ffmpeg is absent, which would be the
    # wrong reason for a refusal. Reported present so the route reaches its authorization check.
    if hasattr(app, "media_plane"):
        monkeypatch.setattr(app.media_plane, "have_ffmpeg", lambda: True, raising=False)
    return _Resp


def seed_harness(owner: str, name: str = "Agent", workspace: str = "",
                 mcp_servers: list | None = None) -> str:
    """A harness vertex owned by `owner`, written the way create_harness writes it.

    `member` is the field upstream stamps and the field `_wp_owner` reads, so seeding it explicitly
    is what makes these cases test ownership rather than org membership.
    """
    hid = "chrn" + os.urandom(8).hex()
    now = str(int(time.time() * 1000))

    async def go():
        await app._vg_upsert("Harness", hid, {
            "kind": "harness", "org": ORG, "member": owner, "workspace": workspace,
            "id": hid, "name": name, "base": "claude-code", "custom": "1",
            "system_prompt": "", "plugins": "[]",
            "mcp_servers": json.dumps(mcp_servers or []),
            "created_at": now, "updated_at": now, "deleted": "0"})

    asyncio.new_event_loop().run_until_complete(go())
    return hid


def seed_harness_with_plugs(owner: str, name: str = "Agent") -> str:
    """A harness that already has a plug entry attached.

    `detach_plugs` refuses 404 plugs_not_connected when the harness carries no such entry, so a
    detach case seeded with a bare harness would assert 403 against a route that never reached its
    authorization check. The entry id is read from the app's own table rather than hardcoded, so this
    keeps working if upstream renames it.
    """
    entry_id = (app._PLUGS_ENTRY or {}).get("id") or "mcp.plugs"
    return seed_harness(owner, name, mcp_servers=[{"id": entry_id, "server": "plugs", "managed": True}])


def seed_harness_with_session(owner: str, name: str = "Agent") -> tuple[str, str]:
    """A harness plus a real session bound to it, the way the session-create path writes one.

    `_media_route` requires the session to exist AND to name this harness; `_owned_session` requires
    it to carry the org as `tenant`. A made-up session id would 404 before either check, so the
    authorization case would never be reached.
    """
    hid = seed_harness(owner, name)
    sid = "sess" + os.urandom(8).hex()
    now = str(int(time.time() * 1000))

    async def go():
        await app._vg_upsert("Session", sid, {
            "kind": "session", "id": sid, "tenant": ORG, "harness_id": hid,
            "member": owner, "status": "active", "title": "A session",
            "created_at": now, "updated_at": now})

    asyncio.new_event_loop().run_until_complete(go())
    return hid, sid


def harness_mcp(hid: str) -> list:
    async def go():
        return await app._vertex_get(hid)

    v = asyncio.new_event_loop().run_until_complete(go())
    try:
        return json.loads((v or {}).get("mcp_servers") or "[]")
    except Exception:  # noqa: BLE001
        return []


def harness_deleted(hid: str) -> bool:
    async def go():
        return await app._vertex_get(hid)

    v = asyncio.new_event_loop().run_until_complete(go())
    return str((v or {}).get("deleted") or "0") == "1"


# ── servers: plug attach/detach grants a harness a capability ────────────────────────────────

class TestServerPlugMutation:
    def test_a_stranger_cannot_attach_a_plug_to_a_foreign_harness(self, client, store, no_runner):
        # A plug is a capability grant: attaching `github` gives this harness a token with whatever
        # scope the org configured. Read access to a harness must not imply the power to arm it.
        theirs = seed_harness(SAM, "Sam's agent")
        r = client.post(f"/v1/harnesses/{theirs}/servers/plugs", json={"plugs": ["browser"]},
                        headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"

    def test_a_stranger_cannot_detach_plugs_from_a_foreign_harness(self, client, store, no_runner):
        # Detaching is a denial-of-service against someone else's agent: the tools its turns depend
        # on stop resolving, and the owner sees failures they cannot explain.
        theirs = seed_harness_with_plugs(SAM, "Sam's agent")
        r = client.request("DELETE", f"/v1/harnesses/{theirs}/servers/plugs",
                           json={"plugs": ["browser"]}, headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"

    def test_an_owner_may_attach_a_plug_to_their_own_harness(self, client, store, no_runner):
        mine = seed_harness(ADA, "Ada's agent")
        r = client.post(f"/v1/harnesses/{mine}/servers/plugs", json={"plugs": ["browser"]},
                        headers=headers(ADA, ADA))
        assert r.status_code == 200, f"an owner was refused their own harness: {r.text[:200]}"

    def test_an_administrator_may_attach_a_plug_to_any_harness(self, client, store, no_runner):
        theirs = seed_harness(SAM, "Sam's agent")
        r = client.post(f"/v1/harnesses/{theirs}/servers/plugs", json={"plugs": ["browser"]},
                        headers=headers(ROOT, ROOT))
        assert r.status_code == 200, f"an administrator was refused: {r.text[:200]}"


class TestServerQuery:
    def test_a_stranger_cannot_query_a_foreign_harness_database(self, client, store, no_runner):
        # This is the route the console's data view uses. Reading someone else's agent's rows is the
        # isolation failure §58 exists to prevent, and the org binding is satisfied here by anyone.
        theirs = seed_harness(SAM, "Sam's agent")
        r = client.post(f"/v1/harnesses/{theirs}/servers/db1/query",
                        json={"sql": "select 1"}, headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"

    def test_an_owner_may_query_their_own_harness_database(self, client, store, no_runner):
        mine = seed_harness(ADA, "Ada's agent")
        r = client.post(f"/v1/harnesses/{mine}/servers/db1/query",
                        json={"sql": "select 1"}, headers=headers(ADA, ADA))
        assert r.status_code == 200, f"an owner was refused their own harness: {r.text[:200]}"


# ── media: upstream bound these to the harness and session, not to a person ──────────────────

class TestMediaRoutes:
    """These reach `_media_route`, which calls the Phase 3 chokepoint `_owned_session`.

    Recorded here because the answer is counter-intuitive and worth pinning: the media routes look
    ungated from the route list, and they are not. Upstream hardened `_media_route` against
    cross-harness and cross-session confusion (org -> harness -> entry -> session) and Phase 3 added
    the person-level check inside `_owned_session`, so all three media routes inherit it. Seeding a
    real session rather than a fake id is what makes the assertion meaningful — with a nonexistent
    session the route answers 404 for the wrong reason and the case proves nothing.
    """

    def test_a_stranger_cannot_read_a_foreign_sessions_scene(self, client, store, no_runner):
        theirs, sid = seed_harness_with_session(SAM, "Sam's agent")
        r = client.get(f"/v1/harnesses/{theirs}/servers/media/sessions/{sid}/scene",
                       headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"

    def test_the_owner_may_read_their_own_sessions_scene(self, client, store, no_runner):
        mine, sid = seed_harness_with_session(ADA, "Ada's agent")
        r = client.get(f"/v1/harnesses/{mine}/servers/media/sessions/{sid}/scene",
                       headers=headers(ADA, ADA))
        assert r.status_code == 200, f"an owner was refused their own session: {r.text[:200]}"

    def test_a_stranger_cannot_export_a_foreign_sessions_renders(self, client, store, no_runner):
        theirs, sid = seed_harness_with_session(SAM, "Sam's agent")
        r = client.post(f"/v1/harnesses/{theirs}/servers/media/sessions/{sid}/export", json={},
                        headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"


class TestServerReadRoutes:
    """The two GET siblings of the query route: server detail and database schema.

    Added after the sabotage run reported SURVIVED for both gates. They were ungated, I gated them,
    and the suite stayed green — which means the gates were untested, not unnecessary. A gate that no
    test can fail is indistinguishable from no gate at all.

    `get_harness_server` describes each bound server including what it is connected to;
    `get_server_schema` returns tables, columns and — when the owner left sample rows on — actual
    rows from their database. The second is a read of user data, not metadata.
    """

    def test_a_stranger_cannot_read_a_foreign_harness_server_detail(self, client, store, no_runner):
        theirs = seed_harness(SAM, "Sam's agent")
        r = client.get(f"/v1/harnesses/{theirs}/servers/db1", headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"

    def test_an_owner_may_read_their_own_harness_server_detail(self, client, store, no_runner):
        mine = seed_harness(ADA, "Ada's agent")
        r = client.get(f"/v1/harnesses/{mine}/servers/db1", headers=headers(ADA, ADA))
        assert r.status_code == 200, f"an owner was refused their own harness: {r.text[:200]}"

    def test_a_stranger_cannot_read_a_foreign_harness_database_schema(self, client, store, no_runner):
        # Sample rows are the owner's data. Reading them is the same isolation failure as running a
        # SELECT, and it is easier to trigger because it needs no query.
        theirs = seed_harness(SAM, "Sam's agent")
        r = client.get(f"/v1/harnesses/{theirs}/servers/db1/schema", headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"

    def test_an_owner_may_read_their_own_database_schema(self, client, store, no_runner):
        mine = seed_harness(ADA, "Ada's agent")
        r = client.get(f"/v1/harnesses/{mine}/servers/db1/schema", headers=headers(ADA, ADA))
        assert r.status_code == 200, f"an owner was refused their own database: {r.text[:200]}"


# ── a refused mutation must leave the resource alone ─────────────────────────────────────────

class TestRefusalHasNoEffect:
    def test_a_refused_plug_detach_leaves_the_harness_intact(self, client, store, no_runner):
        # A gate that raised after the write would still answer 403 with the capability already
        # removed. Assert the resource, not just the status.
        theirs = seed_harness_with_plugs(SAM, "Sam's agent")
        before = harness_mcp(theirs)
        client.request("DELETE", f"/v1/harnesses/{theirs}/servers/plugs",
                       json={"plugs": ["browser"]}, headers=headers(ADA, ADA))
        assert harness_mcp(theirs) == before, "a refused detach still rewrote the harness"

    def test_a_refused_query_left_no_trace_on_a_foreign_harness(self, client, store, no_runner):
        theirs = seed_harness(SAM, "Sam's agent")
        before = harness_mcp(theirs)
        client.post(f"/v1/harnesses/{theirs}/servers/db1/query",
                    json={"sql": "select 1"}, headers=headers(ADA, ADA))
        assert harness_mcp(theirs) == before


# ── the stock instance must be unaffected ─────────────────────────────────────────────────────

class TestCompatibilityIsUnaffected:
    def test_plug_attachment_still_works_with_workplane_identity_off(self, client, monkeypatch, tmp_path, no_runner):
        monkeypatch.setenv("HR_USERS_STORE", str(tmp_path / "users.json"))
        monkeypatch.setenv("HR_WORKPLANE_USERS", "0")
        mine = seed_harness(ADA, "Stock agent")
        r = client.post(f"/v1/harnesses/{mine}/servers/plugs", json={"plugs": ["browser"]},
                        headers=headers(ADA))
        assert r.status_code == 200, f"the stock path broke: {r.text[:200]}"

    def test_a_service_caller_with_no_user_claim_is_still_served(self, client, store, no_runner):
        # The runner and the engine call these routes with the internal key and no user claim at
        # all. `can()` treats "no claim" as a service call and permits it, so gating these must not
        # break agent execution. This is the test that would catch an over-broad gate.
        mine = seed_harness(ADA, "Ada's agent")
        r = client.post(f"/v1/harnesses/{mine}/servers/plugs", json={"plugs": ["browser"]},
                        headers=headers(ADA))
        assert r.status_code == 200, f"a service caller was refused: {r.text[:200]}"
