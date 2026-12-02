"""Phase 7: the mutation routes §56 names but the earlier phases never exercised.

Two gaps, both found by measuring the test suite against the contract's §56 list rather than
assuming it covered the product.

1. Plugins. `PUT /v1/harnesses/{hid}/plugin` replaces the code a harness runs. It is a mutation with
   no Workplane gate, while the org-scoped `PUT /v1/orgs/{org}/harnesses/{hid}` next to it has one.
   Two handlers for one operation, one guarded — so a caller with any credential in the org could
   rewrite an agent they do not own.

2. Agent execution. `/v1/harnesses/{hid}/servers/...` runs the harness. Same shape: the org-scoped
   mutation routes are gated, the public ones are not.

Both are tested the same way — seed a harness owned by one account, act as another, and assert the
refusal — because a positive test here would only prove the happy path still works, and the happy
path is not what was missing.

The public routes under test are the `_public` handlers, deliberately chosen over the org-scoped
ones: the org-scoped pair is already covered, so testing it again would keep showing green while the
untested sibling stayed open.

With HR_WORKPLANE_USERS off these must behave exactly as upstream does. A gate that leaks into a
stock instance is not a gate.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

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

# A package that the plugin route will accept: name plus one file of source. The route reads the
# manifest out of the files, so a bare name with no files is refused as invalid input and would test
# nothing about authorization.
# The package shape upstream's own plugin tests use: a plugin.json manifest at the plugin root,
# carrying the $schema the closed manifest schema is validated against. The first draft of this
# fixture used package.json and every test in the file failed 422 plugin_invalid — a fixture wrong,
# not a product wrong, and worth the detour because it proved the assertions were reaching the
# route at all.
PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"

PLUGIN = {
    "name": "rogue",
    "files": [{"path": "plugin.json",
               "content": json.dumps({"$schema": PLUGIN_SCHEMA, "name": "rogue",
                                      "version": "1.0.0"})}],
}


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
def env_runner(monkeypatch):
    """A runner that always succeeds, so the environment cases test AUTHORIZATION not plumbing.

    Without it every environment write returns 503 environment_unavailable ("No runner is configured"),
    and a 403-assertion would still pass while the positive case failed for a reason that has nothing
    to do with who may write. Upstream's own test_environments.py mounts the real runner in-process
    for the same reason; a stub is enough here because nothing in this file is about environment
    behaviour.
    """
    class _OK:
        status_code = 200
        text = "{}"

        def json(self):
            return {}

    async def fake(method, path, env_id, *, params=None, content=None, timeout=120.0):
        return _OK()

    monkeypatch.setattr(app, "_env_runner", fake)


@pytest.fixture
def store(client, monkeypatch, tmp_path):
    """Fresh user store per test, so a disabled or renamed account cannot leak into the next one."""
    monkeypatch.setenv("HR_USERS_STORE", str(tmp_path / "users.json"))
    monkeypatch.setenv("HR_WORKPLANE_USERS", "1")
    monkeypatch.setenv("HARNESS_INTERNAL_KEY", KEY)
    st = wu.UserStore()
    st.create(ADA, "pw-long-enough", wu.ROLE_MANAGER, display_name="Ada")
    st.create(SAM, "pw-long-enough", wu.ROLE_MANAGER, display_name="Sam")
    st.create(ROOT, "pw-long-enough", wu.ROLE_ADMIN, display_name="Root")
    return st


def seed_harness(owner: str, name: str = "Agent") -> str:
    """A harness vertex owned by `owner`, written the way create_harness writes it.

    `member` is the field upstream stamps and, under Phase 3, the field _wp_owner reads. Seeding it
    explicitly is what makes these cases test ownership rather than org membership.
    """
    import time
    hid = "chrn" + os.urandom(8).hex()
    now = str(int(time.time() * 1000))

    async def go():
        await app._vg_upsert("Harness", hid, {
            "kind": "harness", "org": ORG, "member": owner, "workspace": "",
            "id": hid, "name": name, "base": "claude-code", "custom": "1",
            "system_prompt": "", "plugins": "[]", "created_at": now,
            "updated_at": now, "deleted": "0"})

    asyncio.new_event_loop().run_until_complete(go())
    return hid


def harness_plugins(hid: str) -> list:
    """The plugin entries currently stored on a harness vertex.

    The first draft declared `v` inside the coroutine and read it outside, so it always returned None
    and the "the refused publish changed nothing" assertion compared None to None — a test that could
    not fail. Returning the value from the coroutine fixes the comparison as well as the report.
    """
    async def go():
        return await app._vertex_get(hid)

    v = asyncio.new_event_loop().run_until_complete(go())
    return json.loads((v or {}).get("plugins") or "[]")


def harness_deleted(hid: str) -> bool:
    async def go():
        return await app._vertex_get(hid)

    v = asyncio.new_event_loop().run_until_complete(go())
    return str((v or {}).get("deleted") or "0") == "1"


class TestPluginPublication:
    def test_a_stranger_cannot_publish_a_plugin_onto_a_foreign_harness(self, client, store):
        theirs = seed_harness(SAM, "Sam's agent")
        r = client.put(f"/v1/harnesses/{theirs}/plugin", json=PLUGIN,
                       headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"
        assert r.json().get("error", {}).get("code") == "forbidden"

    def test_a_refused_publish_leaves_the_harness_code_untouched(self, client, store):
        # The status code alone is not the property. What matters is that the agent still runs the
        # code it ran before — a gate that raised after the write would report 403 and still have
        # replaced the package.
        theirs = seed_harness(SAM, "Sam's agent")
        before = harness_plugins(theirs)
        client.put(f"/v1/harnesses/{theirs}/plugin", json=PLUGIN, headers=headers(ADA, ADA))
        assert harness_plugins(theirs) == before, "a refused publish still rewrote the harness"

    def test_an_owner_may_publish_a_plugin_onto_their_own_harness(self, client, store):
        mine = seed_harness(ADA, "Ada's agent")
        r = client.put(f"/v1/harnesses/{mine}/plugin", json=PLUGIN,
                       headers=headers(ADA, ADA))
        assert r.status_code == 200, f"an owner was refused their own harness: {r.text[:200]}"
        assert [p.get("name") for p in harness_plugins(mine)] == ["rogue"], \
            f"the owner\'s publish did not land: {harness_plugins(mine)}"

    def test_an_administrator_may_publish_onto_any_harness(self, client, store):
        # The other half of the boundary: the gate must not be ownership-only, or an administrator
        # could not administer. A gate that refuses everyone passes every denial test above.
        theirs = seed_harness(SAM, "Sam's agent")
        r = client.put(f"/v1/harnesses/{theirs}/plugin", json=PLUGIN,
                       headers=headers(ROOT, ROOT))
        assert r.status_code == 200, f"an administrator was refused: {r.text[:200]}"


class TestPublicHarnessMutation:
    def test_a_stranger_cannot_rewrite_a_foreign_harness(self, client, store):
        theirs = seed_harness(SAM, "Sam's agent")
        r = client.put(f"/v1/harnesses/{theirs}", json={"name": "Stolen", "base": "claude-code"},
                       headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"

    def test_a_stranger_cannot_delete_a_foreign_harness(self, client, store):
        # Deletion is the worse half: it is irreversible through the API and it takes the agent out
        # of service for its owner.
        theirs = seed_harness(SAM, "Sam's agent")
        r = client.delete(f"/v1/harnesses/{theirs}", headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"
        assert not harness_deleted(theirs), "a refused delete still removed the harness"

    def test_an_owner_may_rename_their_own_harness(self, client, store):
        mine = seed_harness(ADA, "Ada's agent")
        r = client.put(f"/v1/harnesses/{mine}", json={"name": "Renamed", "base": "claude-code"},
                       headers=headers(ADA, ADA))
        assert r.status_code == 200, f"an owner was refused their own harness: {r.text[:200]}"


class TestEnvironmentMutation:
    def test_a_stranger_cannot_update_a_foreign_environment(self, client, store, env_runner):
        env = client.post("/v1/environments",
                          json={"name": f"Sam env {os.urandom(4).hex()}", "entry": "python3 run.py"},
                          headers=headers(SAM, SAM)).json()["id"]
        r = client.put(f"/v1/environments/{env}", json={"name": "Stolen", "entry": "python3 run.py"},
                       headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"

    def test_a_stranger_cannot_delete_a_foreign_environment(self, client, store, env_runner):
        env = client.post("/v1/environments",
                          json={"name": f"Sam env {os.urandom(4).hex()}", "entry": "python3 run.py"},
                          headers=headers(SAM, SAM)).json()["id"]
        r = client.delete(f"/v1/environments/{env}", headers=headers(ADA, ADA))
        assert r.status_code == 403, f"expected a refusal, got {r.status_code}: {r.text[:200]}"

    def test_an_owner_may_update_their_own_environment(self, client, store, env_runner):
        env = client.post("/v1/environments",
                          json={"name": f"Ada env {os.urandom(4).hex()}", "entry": "python3 run.py"},
                          headers=headers(ADA, ADA)).json()["id"]
        r = client.put(f"/v1/environments/{env}", json={"name": "Renamed", "entry": "python3 run.py"},
                       headers=headers(ADA, ADA))
        assert r.status_code == 200, f"an owner was refused their own environment: {r.text[:200]}"


class TestCompatibilityIsUnaffected:
    """The stock instance must behave exactly as upstream does.

    Without this, a gate that refuses everyone unconditionally would pass every denial test in this
    file and still be a breaking change for a self-hoster who never enabled Workplane identity.
    """

    def test_plugin_publication_still_works_with_workplane_identity_off(self, client, monkeypatch, tmp_path):
        monkeypatch.setenv("HR_USERS_STORE", str(tmp_path / "users.json"))
        monkeypatch.setenv("HR_WORKPLANE_USERS", "0")
        hid = seed_harness(ADA, "Stock agent")
        r = client.put(f"/v1/harnesses/{hid}/plugin", json=PLUGIN, headers=headers(ADA))
        assert r.status_code == 200, f"the stock path broke: {r.text[:200]}"


class TestListFilterRefusesAForgedIdentity:
    """The agent LIST is the one request that names every agent on the instance.

    Phase 3 made `can()` refuse a claimed-but-unverified identity, and the write routes inherit
    that through `wp_gate`. The list did not: `_wp_filter_rows` asked only "is there a user?" and
    returned the rows unfiltered when the answer was no -- correct for a service call, wrong for a
    liar. Measured on a running gateway before the fix:

        forged x-workplane-user, GET  /v1/orgs/{org}/harnesses  -> 200, every agent
        forged x-workplane-user, PUT  /v1/orgs/{org}/harnesses/ -> 403

    These live here rather than only in tests/test_workplane_gates.py because
    test_public_mutation_sabotage.sh runs THIS file: a gate asserted only in another file is a gate
    whose mutation reports SURVIVED, which is how a real one would have stayed broken.
    """

    def test_a_forged_signature_is_served_no_agents(self, client, store):
        seed_harness(ADA, "listed-to-a-forged-caller")
        good = az.sign(ADA)
        forged = good[:-1] + ("0" if good[-1] != "0" else "1")
        r = client.get("/v1/orgs/%s/harnesses" % ORG,
                       headers={**headers(ADA), az.USER_HEADER: forged})
        assert r.json().get("harnesses") == []

    def test_a_well_signed_but_unknown_identity_is_served_no_agents(self, client, store):
        """Signed correctly, for an account that does not exist.

        The signature is the only thing this layer can verify, and an unstated case is one the
        next reader settles by accident -- so it is decided here rather than left open.
        """
        r = client.get("/v1/orgs/%s/harnesses" % ORG,
                       headers={**headers(ADA), az.USER_HEADER: az.sign("ghost@example.com")})
        assert r.json().get("harnesses") == []

    def test_a_caller_that_claimed_nothing_keeps_the_org_wide_list(self, client, store):
        """§15: service-to-service and API-key callers keep upstream's behaviour.

        The engine executor depends on this. If it fails, the fix is to find what started sending
        user claims on service traffic -- not to re-narrow the filter.
        """
        seed_harness(ADA, "visible-to-a-service-call")
        r = client.get("/v1/orgs/%s/harnesses" % ORG, headers=headers(ADA))
        assert r.status_code == 200
        assert r.json()["harnesses"]

    def test_a_verified_user_still_gets_their_own_agents(self, client, store):
        """The positive control: the gate must not refuse the caller it exists to serve."""
        mine = seed_harness(ADA, "own-agent")
        r = client.get("/v1/orgs/%s/harnesses" % ORG, headers=headers(ADA, ADA))
        assert r.status_code == 200
        assert mine in {h["id"] for h in r.json()["harnesses"]}
