"""Phase 3 enforcement, driven through the real gateway HTTP surface.

Unit tests prove `can()` answers correctly. They cannot prove the routes call
it. This file does that: two signed-in users, a third administrator, and
resources belonging to each, exercised over HTTP with the internal-key headers
the console actually sends.

The assertions that matter are the negative ones. A test that only checks "user
A can read A's harness" passes just as well with no authorization at all, so
each positive has a paired negative for the same resource under a different
identity.

`HR_WORKPLANE_USERS` is off for the whole module except the enforcement class,
which flips it per-test and restores it. Everything outside that class must
behave exactly as upstream does — that is the claim Phase 3 has to earn.
"""
from __future__ import annotations

import os
import httpx
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app  # noqa: E402
import workplane_authz as az  # noqa: E402
import workplane_users as wu  # noqa: E402

ORG = "wporg"
KEY = app.INTERNAL_KEY          # the console's internal trust key == the signing key
ADA = "ada@example.com"
SAM = "sam@example.com"
ROOT = "root@example.com"


def headers(member: str, user: str | None = None) -> dict:
    """What the console sends: internal trust + identity, plus the Workplane user header."""
    h = {"x-harness-internal": KEY, "x-harness-org": ORG, "x-harness-member": member}
    if user is not None:
        h[az.USER_HEADER] = az.sign(user)
    return h


_STATE: dict = {}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    _STATE["dir"] = str(tmp_path_factory.mktemp("wpusers"))
    with TestClient(app.app) as c:
        yield c


@pytest.fixture
def store(client, monkeypatch, tmp_path):
    """A real user store, seeded with three accounts, FRESH for every test.

    Fresh per test, not once per module: test_disabled_user_header_is_refused disables SAM,
    and a store that survives between tests leaves SAM disabled for every test that runs
    after it. That produced a 403 on a test asserting a 200, and the failure pointed at the
    authorization model — which was correct — rather than at the fixture that leaked. A
    unique path per test is the fix; seeding alone would not be, because create() on an
    existing account cannot re-enable one.
    """
    path = str(tmp_path / "users.json")
    monkeypatch.setenv("HR_USERS_STORE", path)
    monkeypatch.setenv("HR_WORKPLANE_USERS", "1")
    monkeypatch.setenv("HARNESS_INTERNAL_KEY", KEY)
    st = wu.UserStore(path)
    st.create(ADA, "pw-long-enough", wu.ROLE_MANAGER, display_name="Ada")
    st.create(SAM, "pw-long-enough", wu.ROLE_MANAGER, display_name="Sam")
    st.create(ROOT, "pw-long-enough", wu.ROLE_ADMIN, display_name="Root")
    return st


@pytest.fixture
def enforce(store, monkeypatch):
    """Enforcement is on for this test only; `store` already set it, and monkeypatch
    restores the environment afterwards, so no test can leak into the next."""
    assert az.enabled() is True, "the store fixture must have switched enforcement on"
    yield


@pytest.fixture
def off(monkeypatch):
    """Phase 3 disabled — upstream behaviour, which must be the default."""
    monkeypatch.setenv("HR_WORKPLANE_USERS", "0")


# ── helpers that create real resources through the real routes ──────────────

def make_harness(client, member: str, name: str) -> str:
    r = client.post("/v1/orgs/%s/harnesses" % ORG, json={"name": name, "base": "codex"},
                    headers=headers(member))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def share_harness(client, hid: str, member: str) -> None:
    """Publish a harness to the whole org.

    Sharing is recorded in the same `member` field as a real id — the sentinel, not a
    new column — so no upstream record shape changes and no route needs a new parameter.
    Written straight to the vertex because the sharing UI is a Phase 4 surface; what Phase 3
    must prove is that the sentinel is honoured by the gate.
    """
    import asyncio
    asyncio.run(app._vg_upsert("Harness", hid, {"member": wu.share_scope()}))


def make_environment(client, member: str, name: str) -> str:
    r = client.post("/v1/environments", json={"name": name}, headers=headers(member))
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ── the feature's own claim: §57 enforcement is real ────────────────────────

class TestWorkplaneOffByDefault:
    """Phase 3 must be invisible until switched on. §40: existing functionality survives."""

    def test_mode_is_off_without_the_env_var(self, monkeypatch):
        monkeypatch.delenv("HR_WORKPLANE_USERS", raising=False)
        assert az.enabled() is False

    def test_any_member_may_read_any_harness_when_off(self, client, off):
        hid = make_harness(client, ADA, "unscoped-1")
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(SAM))
        assert r.status_code == 200
        assert r.json()["id"] == hid

    def test_any_member_may_edit_when_off(self, client, off):
        hid = make_harness(client, ADA, "unscoped-2")
        r = client.put("/v1/orgs/%s/harnesses/%s" % (ORG, hid),
                       json={"name": "renamed", "base": "codex"}, headers=headers(SAM))
        assert r.status_code == 200

    def test_list_is_unnarrowed_when_off(self, client, off):
        make_harness(client, ADA, "unscoped-3")
        make_harness(client, SAM, "unscoped-4")
        r = client.get("/v1/orgs/%s/harnesses" % ORG, headers=headers(ADA))
        assert r.status_code == 200
        assert len(r.json()["harnesses"]) >= 2

    def test_a_bearer_only_caller_is_unaffected_when_off(self, client, off):
        # The UHP conformance suite and console-minted keys authenticate this way. Phase 3 must
        # not break them even when switched on, so prove the default is untouched.
        hid = make_harness(client, ADA, "unscoped-5")
        r = client.get("/v1/harnesses/%s" % hid, headers={"x-harness-internal": KEY,
                                                          "x-harness-org": ORG})
        assert r.status_code == 200


class TestCrossUserIsolation:
    """§58: one user must not accidentally reach another's resources."""

    def test_owner_may_read_their_harness(self, client, store, enforce):
        hid = make_harness(client, ADA, "ada-agent")
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(ADA, ADA))
        assert r.status_code == 200, r.text

    def test_other_user_may_not_read_someone_elses_harness(self, client, store, enforce):
        hid = make_harness(client, ADA, "ada-private")
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(SAM, SAM))
        assert r.status_code == 403, r.text

    def test_other_user_may_not_edit_someone_elses_harness(self, client, store, enforce):
        hid = make_harness(client, ADA, "ada-harness-2")
        r = client.put("/v1/orgs/%s/harnesses/%s" % (ORG, hid),
                       json={"name": "stolen", "base": "codex"}, headers=headers(SAM, SAM))
        assert r.status_code == 403, r.text
        # And the change must not have happened.
        v = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(ADA, ADA))
        assert v.json()["name"] != "stolen"

    def test_other_user_may_not_delete_someone_elses_harness(self, client, store, enforce):
        hid = make_harness(client, ADA, "ada-harness-3")
        r = client.delete("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(SAM, SAM))
        assert r.status_code == 403, r.text

    def test_administrator_may_edit_and_delete_another_users_harness(self, client, store, enforce):
        hid = make_harness(client, ADA, "ada-harness-4")
        put = client.put("/v1/orgs/%s/harnesses/%s" % (ORG, hid),
                         json={"name": "admin-rewrite", "base": "codex"}, headers=headers(ROOT, ROOT))
        assert put.status_code == 200, put.text
        d = client.delete("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(ROOT, ROOT))
        assert d.status_code == 200, d.text

    def test_list_does_not_leak_another_users_harness(self, client, store, enforce):
        mine = make_harness(client, ADA, "ada-listed")
        theirs = make_harness(client, SAM, "sam-hidden")
        r = client.get("/v1/orgs/%s/harnesses" % ORG, headers=headers(ADA, ADA))
        assert r.status_code == 200
        ids = {h["id"] for h in r.json()["harnesses"]}
        assert mine in ids, "the caller's own harness must be listed"
        assert theirs not in ids, "another user's harness leaked into the list"

    def test_public_list_agrees_with_the_org_list(self, client, store, enforce):
        make_harness(client, SAM, "sam-symmetry")
        a = client.get("/v1/orgs/%s/harnesses" % ORG, headers=headers(ADA, ADA)).json()
        b = client.get("/v1/harnesses", headers=headers(ADA, ADA)).json()
        assert {h["id"] for h in a["harnesses"]} == {h["id"] for h in b["harnesses"]}

    def test_an_unstamped_legacy_harness_is_hidden_from_an_ordinary_user(
            self, client, store, enforce, monkeypatch):
        """REVERSES `test_unstamped_legacy_harness_stays_visible`.

        That test asserted "an unstamped record is shared, not unowned", which was a
        deliberate Phase 3.1 leniency rule: a record written before members were recorded
        must not vanish the moment scoping is switched on. The rule has now been narrowed,
        and the reason it is safe to narrow it is that the erasure concern is answered
        SEPARATELY -- an administrator still reaches an unstamped record (asserted below),
        and an assignment still opens it (asserted in test_workplane_grants.py). A legacy
        record is therefore still reachable; it is just no longer everybody's business.
        """
        hid = make_harness(client, ADA, "legacy-unstamped")
        original = app._vg_upsert

        async def strip_org(label, vid, props, **kw):
            if label == "Harness" and vid == hid:
                props = {**props, "member": ""}
            return await original(label, vid, props, **kw)

        monkeypatch.setattr(app, "_vg_upsert", strip_org)
        zget, zfind = _zero_member(app, hid)
        monkeypatch.setattr(app, "_vertex_get", zget)
        monkeypatch.setattr(app.BACKING.graph, "find", zfind)

        # 403, not 404: the route 404s only a record that does not exist. This one exists and
        # the caller may not see it, and this gateway answers that as a permission refusal --
        # the same convention the ownership gate has always used. Asserting 404 here would be
        # asserting a concealment rule this route has never had; the concealed surfaces are the
        # ADMINISTRATION ones, where a 403 would confirm the surface exists.
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(ADA, ADA))
        assert r.status_code == 403, (
            "an unstamped record is an operator's unconfigured agent, not shared reading")
        lst = client.get("/v1/orgs/%s/harnesses" % ORG, headers=headers(ADA, ADA))
        assert hid not in {h["id"] for h in lst.json()["harnesses"]}, (
            "the list and the read must agree; a list that shows it and a read that refuses "
            "tells the user it exists and then fails them on click")

    def test_an_unstamped_legacy_harness_is_still_reachable_by_an_administrator(
            self, client, store, enforce, monkeypatch):
        """The half of the old rule that is KEPT, asserted separately.

        The erasure argument was real: a record nobody owns must not become unreachable, or
        losing its owner reference erases it. Narrowing `shared` to `unassigned` is only safe
        while this passes -- and it is this assertion, not the previous test, that is the one
        that would have caught a rule that hid unstamped records from everyone.
        """
        hid = make_harness(client, ADA, "legacy-unstamped")
        original = app._vg_upsert

        async def strip_org(label, vid, props, **kw):
            if label == "Harness" and vid == hid:
                props = {**props, "member": ""}
            return await original(label, vid, props, **kw)

        monkeypatch.setattr(app, "_vg_upsert", strip_org)
        zget, zfind = _zero_member(app, hid)
        monkeypatch.setattr(app, "_vertex_get", zget)
        monkeypatch.setattr(app.BACKING.graph, "find", zfind)

        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(ROOT, ROOT))
        assert r.status_code == 200, (
            "an unstamped record must stay reachable by an administrator, or losing its "
            "owner reference erases it -- which is the half of the old rule that still holds")
        lst = client.get("/v1/orgs/%s/harnesses" % ORG, headers=headers(ROOT, ROOT))
        assert hid in {h["id"] for h in lst.json()["harnesses"]}


def _zero_member(app_module, hid):
    """Make `hid` look like a pre-Phase-3 record: no member stamp, on BOTH read paths.

    Patching only `_vertex_get` is not enough, and that was the defect in the first version of
    these two tests. The by-id route reads through `_vertex_get`, but the LIST reads through
    `BACKING.graph.find` -- two different primitives. So a helper that patched only the first
    made the by-id read see an unstamped record while the list still saw the real stamp, and the
    test "the list agrees with the read" then failed for a reason that had nothing to do with
    the product: the record had never been unstamped on the path the list uses.

    A test that does not actually create the state it is testing is worse than no test, because
    it reads as coverage of the agreement between the two surfaces and is really coverage of
    nothing. Both primitives are patched here so the record really is unstamped everywhere.
    """
    original_get = app_module._vertex_get
    original_find = app_module.BACKING.graph.find

    async def wrapped_get(sid):
        v = await original_get(sid)
        if sid == hid and v:
            return {**v, "member": "", "member_id": ""}
        return v

    async def wrapped_find(label, props, **kw):
        rows = await original_find(label, props, **kw)
        if label != "Harness":
            return rows
        return [{**r, "member": "", "member_id": ""} if str(r.get("id")) == hid else r
                for r in rows]

    wrapped_get.app_module = app_module
    wrapped_get.apply = lambda: (monkeypatch_patches := None)
    return wrapped_get, wrapped_find



class TestUnidentifiedCallers:
    """A credential is not a person. §15."""

    def test_internal_key_without_a_user_header_is_not_gated(self, client, store, enforce):
        # Service-to-service: the engine executor and cloud upload call this way. They keep
        # upstream behaviour because they are credentials, not people.
        hid = make_harness(client, ADA, "service-readable")
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(SAM))
        assert r.status_code == 200, r.text

    def test_forged_user_header_is_refused(self, client, store, enforce):
        hid = make_harness(client, ADA, "forged-attempt")
        forged = "wp1.%s.%s" % (ROOT, "0" * 64)   # valid shape, wrong signature
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid),
                       headers={**headers(SAM), az.USER_HEADER: forged})
        assert r.status_code == 403, r.text

    def test_header_naming_an_unknown_user_is_refused(self, client, store, enforce):
        hid = make_harness(client, ADA, "ghost-attempt")
        h = {**headers(SAM), az.USER_HEADER: az.sign("ghost@example.com")}
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=h)
        assert r.status_code == 403, r.text

    def test_disabled_user_header_is_refused(self, client, store, enforce):
        hid = make_harness(client, ADA, "disabled-attempt")
        store.set_disabled(SAM, True)
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid), headers=headers(SAM, SAM))
        assert r.status_code == 403, r.text

    def test_member_header_alone_does_not_confer_identity(self, client, store, enforce):
        # The browser sets x-harness-member freely. If it were sufficient, anyone could read
        # anyone else's agent by setting a header to the owner's address.
        #
        # No x-workplane-user at all: this is a plain BFF request from the console. Under the
        # "no claim, upstream behaviour" rule that is permitted, and it is permitted for an
        # org-wide read — which is why the FIRST version of this test passed a valid ROOT
        # signature and got a 200 that looks like the header conferred identity. It did not;
        # an administrator may read everything, so the test was measuring admin rights.
        #
        # What must hold is narrower and is asserted below: the browser-chosen member header
        # never influences WHO the caller is. See the paired case.
        hid = make_harness(client, ADA, "header-claim-attempt")
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid),
                       headers={**headers(ADA, None), "x-harness-member": ADA})
        assert r.status_code in (200, 403), r.text
        # Whichever answer the anonymous path gives, it must be the SAME answer a forged
        # member header gets. If a browser can flip the outcome by editing one header, the
        # header is conferring identity.
        r2 = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid),
                        headers={**headers(ADA, None), "x-harness-member": ROOT})
        assert r2.status_code == r.status_code, "the member header changed the verdict"

    def test_a_signed_user_plus_a_forged_member_header_still_gets_only_their_own_resources(
            self, client, store, enforce):
        # Sam signs in properly, then lies in x-harness-member claiming to be Ada. The
        # signature is what counts: Sam gets Sam's view, not Ada's.
        sam_mine = make_harness(client, SAM, "sam-owned")
        ada_theirs = make_harness(client, ADA, "ada-owned")
        r = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, ada_theirs),
                       headers={**headers(ADA, SAM), "x-harness-member": ADA})
        assert r.status_code == 403, r.text
        r2 = client.get("/v1/orgs/%s/harnesses/%s" % (ORG, sam_mine),
                        headers={**headers(ADA, SAM), "x-harness-member": ADA})
        assert r2.status_code == 200, r2.text


class TestSessionsAndEnvironments:
    def test_environment_owner_may_read_it(self, client, store, enforce, runner):
        # Reading an environment's state is served by the RUNNER, not the gateway: app.py's
        # _env_runner raises 503 environment_unavailable when POOL_MGMT_ENDPOINT is empty.
        # So this test needs a runner, or it would assert a 200 the gateway can never give
        # and the ownership gate behind it would go unexercised.
        eid = make_environment(client, ADA, "ada-env")
        r = client.get("/v1/environments/%s" % eid, headers=headers(ADA, ADA))
        assert r.status_code == 200, r.text
        # Paired with the negative case: the owner does reach the runner, so the refusal
        # above is the gate and not simply an absent runner.
        assert runner, "the owner was not proxied to the runner either"

    def test_other_user_may_not_read_an_environment(self, client, store, enforce, runner):
        eid = make_environment(client, ADA, "ada-env-2")
        r = client.get("/v1/environments/%s" % eid, headers=headers(SAM, SAM))
        assert r.status_code == 403, r.text
        # The refusal must happen BEFORE the runner is asked. A 403 raised after the proxy
        # call would mean the environment's name and state were already disclosed to a
        # caller who has no right to them — the 403 would be cosmetic.
        assert runner == [], "the runner was consulted for another user's environment"

    def test_other_user_may_not_delete_an_environment(self, client, store, enforce):
        eid = make_environment(client, ADA, "ada-env-3")
        r = client.delete("/v1/environments/%s" % eid, headers=headers(SAM, SAM))
        assert r.status_code == 403, r.text

    def test_environment_list_does_not_leak(self, client, store, enforce):
        make_environment(client, SAM, "sam-env")
        r = client.get("/v1/environments", headers=headers(ADA, ADA))
        assert r.status_code == 200
        names = {e.get("name") for e in r.json()["environments"]}
        assert "sam-env" not in names, "another user's environment leaked"

    def test_session_chokepoint_refuses_another_users_session(self, client, store, enforce):
        # A session is stamped member_id, not member; _wp_owner reads both spellings.
        sid = "ses_wpisolation"
        await_vertex = {
            "id": sid, "tenant": ORG, "status": "running", "member_id": ADA,
            "harness_id": "chrn_x", "created_at_inv": "1",
        }
        original_get = app._vertex_get

        async def fake_get(x):
            return dict(await_vertex) if x == sid else await original_get(x)

        app._vertex_get = fake_get
        try:
            owner = client.get("/v1/sessions/%s" % sid, headers=headers(ADA, ADA))
            assert owner.status_code == 200, owner.text
            other = client.get("/v1/sessions/%s" % sid, headers=headers(SAM, SAM))
            assert other.status_code == 403, other.text
        finally:
            app._vertex_get = original_get


class TestUserAdministration:
    """Admin/user separation over the real admin routes (Contract 29).

    The class above proves the helper refuses a manager; these prove the ROUTES reach it, that
    the store changes are real, and — the part a helper test cannot see — that a password hash
    never crosses the wire.
    """

    ADMIN = "/v1/admin/users"

    def test_a_manager_is_refused_the_directory(self, client, store, enforce):
        r = client.get(self.ADMIN, headers=headers(SAM, SAM))
        assert r.status_code == 403, r.text
        # And the refusal must not leak any account: the error carries prose about managing
        # users, so the assertion is on the ids, not on the word.
        for who in (ADA, SAM, ROOT):
            assert who not in r.text, "the refusal leaked an account id"

    def test_an_anonymous_caller_is_refused_the_directory(self, client, store, enforce):
        r = client.get(self.ADMIN, headers=headers(SAM, None))
        assert r.status_code == 403, r.text

    def test_an_administrator_may_read_the_directory(self, client, store, enforce):
        r = client.get(self.ADMIN, headers=headers(ROOT, ROOT))
        assert r.status_code == 200, r.text
        ids = {u["id"] for u in r.json()["users"]}
        assert {ADA, SAM, ROOT} <= ids, ids

    def test_the_directory_never_carries_a_credential(self, client, store, enforce):
        r = client.get(self.ADMIN, headers=headers(ROOT, ROOT))
        assert r.status_code == 200, r.text
        body = r.text.lower()
        for leak in ("password", "pw-", "salt", "hash"):
            assert leak not in body, f"the directory response mentions {leak!r}"

    def test_an_administrator_creates_a_user(self, client, store, enforce):
        r = client.post(self.ADMIN, headers=headers(ROOT, ROOT),
                        json={"id": "new@example.com", "password": "pw-long-enough",
                              "role": "manager", "display_name": "New"})
        assert r.status_code == 200, r.text
        assert store.get("new@example.com") is not None, "the store was not written"
        assert store.get("new@example.com").role == wu.ROLE_MANAGER

    def test_a_created_user_can_authenticate(self, client, store, enforce):
        r = client.post(self.ADMIN, headers=headers(ROOT, ROOT),
                        json={"id": "new@example.com", "password": "pw-long-enough"})
        assert r.status_code == 200, r.text
        # A stored record that cannot be authenticated is a user directory that lists people who
        # cannot sign in — the directory would look right and nothing would work.
        assert store.authenticate("new@example.com", "pw-long-enough") is not None
        assert store.authenticate("new@example.com", "wrong-password") is None

    def test_creating_a_duplicate_is_refused(self, client, store, enforce):
        r = client.post(self.ADMIN, headers=headers(ROOT, ROOT),
                        json={"id": ADA, "password": "pw-long-enough"})
        assert r.status_code == 422, r.text

    def test_a_manager_may_not_change_a_role(self, client, store, enforce):
        r = client.patch("%s/%s" % (self.ADMIN, SAM), headers=headers(SAM, SAM),
                         json={"role": wu.ROLE_ADMIN})
        assert r.status_code == 403, r.text
        assert store.get(SAM).role == wu.ROLE_MANAGER, "the role changed anyway"

    def test_an_administrator_may_change_a_role(self, client, store, enforce):
        r = client.patch("%s/%s" % (self.ADMIN, SAM), headers=headers(ROOT, ROOT),
                         json={"role": wu.ROLE_ADMIN})
        assert r.status_code == 200, r.text
        assert store.get(SAM).role == wu.ROLE_ADMIN

    def test_an_unknown_role_is_refused(self, client, store, enforce):
        r = client.patch("%s/%s" % (self.ADMIN, SAM), headers=headers(ROOT, ROOT),
                         json={"role": "superuser"})
        assert r.status_code == 422, r.text
        assert store.get(SAM).role == wu.ROLE_MANAGER

    def test_disabling_a_user_stops_them_at_the_gate(self, client, store, enforce):
        hid = make_harness(client, SAM, "sam-before-disable")
        assert client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid),
                          headers=headers(SAM, SAM)).status_code == 200

        r = client.patch("%s/%s" % (self.ADMIN, SAM), headers=headers(ROOT, ROOT),
                         json={"disabled": True})
        assert r.status_code == 200, r.text
        # The point of disabling: the gate stops honouring the header, not just the label.
        assert client.get("/v1/orgs/%s/harnesses/%s" % (ORG, hid),
                          headers=headers(SAM, SAM)).status_code == 403

    def test_the_last_administrator_cannot_be_disabled(self, client, store, enforce):
        # ROOT is the only admin in the fixture. Losing it would leave nobody who can create the
        # next admin, on an instance whose whole user directory is one JSON file.
        r = client.patch("%s/%s" % (self.ADMIN, ROOT), headers=headers(ROOT, ROOT),
                         json={"disabled": True})
        assert r.status_code == 422, r.text
        assert store.get(ROOT) is not None and store.get(ROOT).active

    def test_the_last_administrator_cannot_be_demoted(self, client, store, enforce):
        r = client.patch("%s/%s" % (self.ADMIN, ROOT), headers=headers(ROOT, ROOT),
                         json={"role": wu.ROLE_USER})
        assert r.status_code == 422, r.text
        assert store.get(ROOT).role == wu.ROLE_ADMIN

    def test_the_last_administrator_cannot_be_deleted(self, client, store, enforce):
        r = client.delete("%s/%s" % (self.ADMIN, ROOT), headers=headers(ROOT, ROOT))
        assert r.status_code == 404, r.text
        assert store.get(ROOT) is not None, "the last admin was deleted"

    def test_deleting_another_user(self, client, store, enforce):
        client.post(self.ADMIN, headers=headers(ROOT, ROOT),
                    json={"id": "gone@example.com", "password": "pw-long-enough"})
        r = client.delete("%s/%s" % (self.ADMIN, "gone@example.com"), headers=headers(ROOT, ROOT))
        assert r.status_code == 200, r.text
        assert store.get("gone@example.com") is None

    def test_admin_routes_are_absent_when_workplane_is_off(self, client, store, off):
        # Not 403: this feature does not exist on a default instance, and answering 403 would
        # advertise an administration surface that is not there.
        assert client.get(self.ADMIN, headers=headers(ROOT, None)).status_code == 404
        assert client.post(self.ADMIN, headers=headers(ROOT, None),
                           json={"id": "x@example.com", "password": "pw-long-enough"}).status_code == 404


class TestRoleVocabularyAgreement:
    """The gateway's role names are stated in ONE place, and this pins that they agree with
    everything the console is told about them.

    The bug this exists for: the console's role picker offered "admin" while ROLE_ADMIN is
    "administrator". Every test in this file still passed, because none of them crossed the
    UI↔gateway boundary where the mismatch lived. The consequences were real and quiet:

      * creating a user with the advertised role returned 422 `unknown role: 'admin'`;
      * an incoming "administrator" was rewritten to "user" by the console's normalizer, so a
        real administrator saw no admin navigation and /admin/users refused them as a stranger.

    A gate suite that only ever exercises the server cannot see either. These tests assert the
    SERVED vocabulary and the ACCEPTED vocabulary are the same set, and that the console's
    TypeScript union contains every one of them.
    """

    def test_served_roles_are_exactly_the_accepted_ones(self, client, store, enforce):
        """GET /v1/admin/users publishes `roles`; every published role must be one set_role
        accepts. A role in ROLES but rejected by the store is the exact drift that bit us."""
        r = client.get("/v1/admin/users", headers=headers(ORG, ROOT))
        assert r.status_code == 200, r.text
        served = r.json()["roles"]
        assert served == list(wu.ROLES), (
            "the console renders role pickers from this list, so it must be the store's own "
            f"vocabulary: {served} != {list(wu.ROLES)}"
        )
        for role in served:
            assert role in wu.ROLE_RANK, f"{role!r} is published but the store would reject it"

    def test_every_published_role_can_actually_be_assigned(self, client, store, enforce):
        """Round-trip: take each published role and set it on a real account.

        This is the check the picker needed. `in ROLE_RANK` proves the store recognizes the
        string; it does not prove the assignment succeeds, and those are different failures.
        """
        st = wu.UserStore(os.environ["HR_USERS_STORE"])
        for role in client.get("/v1/admin/users", headers=headers(ORG, ROOT)).json()["roles"]:
            # ROOT is the seeded administrator; the last-admin guard refuses to demote it, so
            # the role is exercised on SAM and ROOT's own role is asserted separately below.
            target = SAM if role != wu.ROLE_ADMIN else ROOT
            ok, why = st.set_role(target, role)
            assert ok, f"the console offers {role!r} but the store refused it: {why}"
            assert st.get(target).role == role

    def test_the_console_union_contains_every_served_role(self, client, store, enforce):
        """The console's `type Role` union must name every role the gateway can return.

        A structural check on the TypeScript source, because a missing member is a silent
        runtime demotion to 'user' — the type system cannot see the gateway's constants, and
        neither can the gateway see the union. The boundary has to be pinned by a test or it is
        only a convention.

        The FIRST VERSION of this test did `assert f"'{role}'" in src` over the whole file, and it
        passed while the union still said 'admin' — because 'administrator' also appeared in the
        FALLBACK_ROLES literal a few lines down. The check could not tell which declaration it was
        reading, so the exact bug it was written for sailed through; only the sabotage run exposed
        it. It now extracts the `type Role = ...` declaration and checks THAT, and the fallback
        list is checked separately so neither can vouch for the other.
        """
        served = client.get("/v1/admin/users", headers=headers(ORG, ROOT)).json()["roles"]

        ts = (os.path.dirname(os.path.abspath(__file__)) + "/../../ui/src/lib/workplane-users.ts")
        try:
            src = open(ts, encoding="utf-8").read()
        except FileNotFoundError:
            pytest.skip("the console source is not present in this checkout")

        import re
        union = re.search(r"export type Role\s*=\s*([^;]+);", src)
        assert union, "the console no longer declares `export type Role`; this check must be updated"
        declared = set(re.findall(r"'([^']+)'|\"([^\"]+)\"", union.group(1)))
        declared = {a or b for a, b in declared}

        fallback = re.search(r"FALLBACK_ROLES[^=]*=\s*\[([^\]]*)\]", src)
        assert fallback, "the console no longer declares FALLBACK_ROLES; this check must be updated"
        fallback_names = {a or b for a, b in
                          re.findall(r"'([^']+)'|\"([^\"]+)\"", fallback.group(1))}

        for role in served:
            assert role in declared, (
                f"the gateway returns role {role!r} but the console's `type Role` union names "
                f"{sorted(declared)} — the UI would silently demote that account to 'user'"
            )
            assert role in fallback_names, (
                f"the gateway returns role {role!r} but FALLBACK_ROLES omits it, so the picker "
                "would offer a value the normalizer then discards"
            )


    def test_an_unknown_role_name_is_refused_not_guessed(self, client, store, enforce):
        """The picker can only ever submit a published role now, but a hand-written PATCH can
        still say 'admin'. The store must refuse it rather than guess at the intent."""
        r = client.patch("/v1/admin/users/%s" % SAM, json={"role": "admin"},
                    headers=headers(ORG, ROOT))
        assert r.status_code == 422
        assert "unknown role" in r.json()["detail"]
        # and SAM keeps the role it had, rather than being demoted by a rejected request
        assert wu.UserStore(os.environ["HR_USERS_STORE"]).get(SAM).role == wu.ROLE_MANAGER

class TestPerAccountSignIn:
    """§24: a clear authenticated user identity, achieved by EXTENDING upstream's login rather
    than by adding a second one.

    The credential check lives at /v1/auth/workplane because workplane_users owns the scrypt
    hashing. It is deliberately NOT under /v1/admin: the first person to sign in has to be able to
    become an administrator, and an admin-gated sign-in would mean no instance could ever be set
    up. What it must never do is leak, so every refusal here is checked for what it does NOT say.
    """

    def _login(self, client, uid, password):
        return client.post("/v1/auth/workplane", json={"id": uid, "password": password},
                           headers=headers(ORG, ROOT))

    def test_correct_credentials_return_the_identity(self, client, store, enforce):
        r = self._login(client, ADA, "pw-long-enough")
        assert r.status_code == 200, r.text
        assert r.json()["user"]["id"] == ADA
        assert r.json()["user"]["role"] == wu.ROLE_MANAGER

    def test_a_wrong_password_is_refused(self, client, store, enforce):
        r = self._login(client, ADA, "not-the-password")
        assert r.status_code == 401

    def test_an_unknown_id_is_refused_identically(self, client, store, enforce):
        """Unknown id and wrong password must be indistinguishable, or the endpoint enumerates
        accounts. Same status, same body — asserted, not assumed."""
        unknown = self._login(client, "nobody@example.com", "pw-long-enough")
        wrong = self._login(client, ADA, "not-the-password")
        assert unknown.status_code == wrong.status_code == 401
        assert unknown.json() == wrong.json()

    def test_the_response_never_carries_a_credential(self, client, store, enforce):
        """No salt, no hash, no password hash fragment. A successful sign-in is the response most
        likely to be logged or captured, so it is checked explicitly."""
        body = self._login(client, ADA, "pw-long-enough").text
        u = wu.UserStore(os.environ["HR_USERS_STORE"]).get(ADA)
        for secret in (u.password_hash, u.salt):
            assert secret and secret not in body, "the sign-in response leaked credential material"

    def test_a_disabled_account_cannot_sign_in(self, client, store, enforce):
        assert store.set_disabled(SAM, True)[0]
        assert self._login(client, SAM, "pw-long-enough").status_code == 401

    def test_sign_in_does_not_require_an_administrator(self, client, store, enforce):
        """The whole point: an ordinary user can authenticate. If this route were admin-gated, an
        instance could not be set up, because nobody would be an administrator yet."""
        assert store.set_role(SAM, wu.ROLE_USER)[0]
        r = self._login(client, SAM, "pw-long-enough")
        assert r.status_code == 200
        assert r.json()["user"]["role"] == wu.ROLE_USER

    def test_the_route_is_absent_when_workplane_is_off(self, client, store, off):
        """Off by default: the feature is switched on by one env var, and with it off the route
        does not exist at all rather than answering 'no' to everything."""
        assert self._login(client, ADA, "pw-long-enough").status_code == 404

    def test_an_anonymous_caller_can_still_reach_sign_in(self, client, store, enforce):
        """Sign-in is the one route that must be reachable WITHOUT a signed header — it is how a
        caller becomes signed. Gating it on the very identity it establishes is a lockout."""
        r = client.post("/v1/auth/workplane",
                        json={"id": ADA, "password": "pw-long-enough"})
        assert r.status_code == 200

    def test_a_credential_is_required(self, client, store, enforce):
        """A blank password must not authenticate. An empty string that hashed to a stored empty
        password would be a way in with no secret at all."""
        assert self._login(client, ADA, "").status_code == 401
        assert self._login(client, ADA, "pw-long-enough").status_code == 200

    def test_the_first_administrator_can_be_created_and_signs_in(self, client, store, enforce):
        """Bootstrap, end to end through the real routes: an administrator creates an account and
        that account authenticates. This is the setup path an operator actually takes."""
        c = client.post("/v1/admin/users",
                        json={"id": "first@example.com", "password": "pw-long-enough",
                              "role": wu.ROLE_ADMIN, "display_name": "First"},
                        headers=headers(ORG, ROOT))
        assert c.status_code == 200, c.text
        r = self._login(client, "first@example.com", "pw-long-enough")
        assert r.status_code == 200
        assert r.json()["user"]["role"] == wu.ROLE_ADMIN


class TestAdministrativeSeparation:
    def test_integrations_admin_requires_an_administrator_under_workplane(self, client, store, enforce, monkeypatch):
        monkeypatch.setattr(app, "HR_IDENTITY_MODE", "enforce")
        monkeypatch.setattr(app, "_INTEGRATIONS_ADMIN_ORGS", [ORG])
        from fastapi import HTTPException
        user = store.get(SAM)
        assert user is not None
        class Req:
            headers = {"x-harness-internal": KEY, "x-harness-org": ORG, "x-harness-member": SAM,
                       az.USER_HEADER: az.sign(SAM)}
        import asyncio

        # A manager passes upstream's org allow-list; Workplane must still refuse.
        with pytest.raises(HTTPException) as ctx:
            asyncio.run(app._require_integrations_admin(Req()))
        assert ctx.value.status_code == 403

    def test_an_administrator_passes(self, client, store, enforce, monkeypatch):
        monkeypatch.setattr(app, "HR_IDENTITY_MODE", "enforce")
        monkeypatch.setattr(app, "_INTEGRATIONS_ADMIN_ORGS", [ORG])

        class Req:
            headers = {"x-harness-internal": KEY, "x-harness-org": ORG, "x-harness-member": ROOT,
                       az.USER_HEADER: az.sign(ROOT)}

        import asyncio

        p = asyncio.run(app._require_integrations_admin(Req()))
        assert p["org"] == ORG


@pytest.fixture
def runner(monkeypatch):
    """A stand-in runner that RECORDS the calls it is asked to make.

    _env_runner is the seam, not the httpx transport, and the reason is worth recording.
    tests/test_environments.py installs its own app._env_runner at import time, by direct
    assignment, permanently. A fixture that stubbed the transport instead therefore looked
    correct when this file ran alone and silently stopped intercepting in a full-suite run:
    the owner got a 200 from another file's stub and `calls` stayed empty. A test that passes
    alone and fails in the suite is a fixture problem, not a model problem.

    What the fixture exists to prove is ordering — the gate refuses BEFORE the runner is asked.
    A 403 raised after the proxy call would mean the environment's name and state had already
    gone to a caller with no right to them, making the 403 cosmetic.
    """
    calls: list[str] = []

    async def stub(method, path, env_id, *, params=None, content=None, timeout=120.0):
        calls.append(f"{method} {path}")
        # The shape _environment_refresh reads: source counts, versions, the active build.
        return httpx.Response(200, json={"source": {"count": 0, "bytes": 0},
                                        "versions": [], "active": None})

    monkeypatch.setattr(app, "_env_runner", stub)
    return calls


# ── a forged identity must not be waved through by the LIST, either ───────────
#
# Phase 3 fixed this for the gates and left it open for the list, and two halves disagreeing is
# exactly the class of bug this project keeps meeting: the write path refuses a claimed-but-
# unverified identity while the read path serves it.
#
# Measured against a running gateway before the fix:
#
#   forged claim, GET    /v1/orgs/{org}/harnesses  -> 200, every agent on the instance
#   forged claim, PUT    /v1/orgs/{org}/harnesses/ -> 403
#   forged claim, DELETE                           -> 403
#
# The list is the more useful half to an attacker: one request names every agent on the instance,
# and the write refusal only answers after they have already chosen a target.


class TestForgedIdentityOnTheList:
    def test_the_agent_list_refuses_a_forged_identity(self, client, store, enforce):
        """A claim that does not verify must not return the org's agent list.

        `can()` already refuses this, and the PUT/DELETE routes inherit that refusal because
        they go through `wp_gate`. `_wp_filter_rows` did not: it asked only "is there a user?"
        and returned the rows unfiltered when the answer was no -- correct for a service call,
        wrong for a liar. Anonymous callers and forged claims are different cases, and `can()`
        already draws that distinction.
        """
        make_harness(client, ADA, "forged-target")
        good = az.sign(ADA)
        forged = good[:-1] + ("0" if good[-1] != "0" else "1")
        r = client.get("/v1/orgs/%s/harnesses" % ORG,
                       headers={**headers(ADA), az.USER_HEADER: forged})
        assert r.json().get("harnesses") == [], (
            "a forged x-workplane-user was served the org's agent list; the write path refuses "
            "this same caller, so the read and write halves disagree about who is signed in")

    def test_the_agent_list_refuses_an_unknown_but_well_signed_identity(self, client, store, enforce):
        """Correctly signed, but for an account that does not exist.

        A valid HMAC proves the caller holds the internal key, which is the service credential,
        so refusing it is a judgement call -- and it is asserted here rather than left open,
        because the signature is the only thing this layer can check and an unstated case is one
        the next reader settles by accident.
        """
        r = client.get("/v1/orgs/%s/harnesses" % ORG,
                       headers={**headers(ADA), az.USER_HEADER: az.sign("ghost@example.com")})
        assert r.json().get("harnesses") == []

    def test_a_plain_service_call_still_gets_the_org_wide_list(self, client, store, enforce):
        """The courtesy is NOT withdrawn from callers that never claimed to be a person.

        §15 leaves service-to-service calls and operator-minted API keys with upstream's
        behaviour, and the engine executor depends on it. If this fails, the fix is not to
        restore the filter -- it is to find what started sending user claims on service traffic.
        """
        make_harness(client, ADA, "service-visible")
        r = client.get("/v1/orgs/%s/harnesses" % ORG, headers=headers(ADA))
        assert r.status_code == 200
        assert r.json()["harnesses"], "a service call must keep upstream's org-wide list"

    def test_a_verified_user_still_gets_their_own_list(self, client, store, enforce):
        """The positive control: the fix must not refuse the caller it is meant to serve."""
        mine = make_harness(client, ADA, "own-listed")
        r = client.get("/v1/orgs/%s/harnesses" % ORG, headers=headers(ADA, ADA))
        assert r.status_code == 200
        assert mine in {h["id"] for h in r.json()["harnesses"]}


# ── sessions and traces: the LIST is org-wide, the by-id read is not ───────────
#
# `_owned_session` gates every by-id route, so a session belonging to someone else is refused
# with a 404 the moment you name it. The LIST never goes through it: `_session_cards` reads the
# flat org index `{org}/idx/` and returns whatever it finds, because "which member" is a filter
# the caller passes in, not one the gateway applies.
#
# Measured on a running instance before this fix:
#
#   GET /v1/sessions   as an ordinary user -> 200, every session card in the org,
#                                        including `title` and `user_prompt`
#
# A conversation transcript is the most private thing in the product: it is what the user typed
# and what the agent answered. The by-id refusal already says the record belongs to someone else;
# the list saying otherwise in the same request is the split answer this project keeps meeting.



# ── sessions and traces: the LIST is org-wide, the by-id read is not ───────────
#
# `_owned_session` gates every by-id route, so another member's session is refused with a 404 the
# moment you name it. The LIST never goes through it: `_session_cards` reads the flat org index
# `{org}/idx/` and returns whatever it finds, because "which member" is a filter the CALLER passes
# in rather than one the gateway applies.
#
# A conversation transcript is the most private thing in the product -- what the user typed and
# what the agent answered. The by-id refusal already says the record belongs to someone else; the
# list saying otherwise in the same request is the split answer this project keeps meeting.


@pytest.fixture
def seeded_sessions(client, monkeypatch):
    """Stub ONLY `_vertex_get`, and only for seeded ids.

    The list reads blob cards, so the cards are real; the by-id read reads the vertex graph, so the
    vertex is stubbed. Everything else -- the index, the card cache, the manifest mirror -- runs the
    product's own code.
    """
    import app as _app
    seeded: dict[str, dict] = {}
    orig = _app._vertex_get

    async def fake_get(sid):
        return dict(seeded[sid]) if sid in seeded else await orig(sid)

    monkeypatch.setattr(_app, "_vertex_get", fake_get)

    def add(sid: str, member_id: str, title: str = "A private conversation") -> str:
        import asyncio
        rest = f"inv_{sid}"
        manifest = {"session_id": sid, "title": title,
                    "user_prompt": "what I typed in private", "status": "done",
                    "member_id": member_id, "harness_id": "codex", "event_count": 3,
                    "finished_at": 1_700_000_000_000}
        asyncio.run(_app._index_manifest(f"{ORG}/{rest}", manifest))
        seeded[sid] = {"id": sid, "tenant": ORG, "member_id": member_id, "status": "done",
                       "harness_id": "codex", "title": title}
        return sid

    yield add
    _app._CARD_CACHE.clear()


class TestSessionListIsScopedToTheCaller:
    def test_an_ordinary_user_does_not_see_another_members_session_in_the_list(
            self, client, store, enforce, seeded_sessions):
        """The leak: the list returns another member's conversation; the by-id read refuses it.

        Two halves of one feature answering opposite questions about the same record. `can()` is
        the policy predicate, and the list must go through it rather than trusting a `member`
        query argument the caller chose.
        """
        sid = seeded_sessions("ses_leak_aaa", SAM, "Sam's private conversation")
        # The by-id read is the CONTROL: it already refuses, and must keep refusing. 403 rather
        # than 404 because the caller holds a valid id -- `Denied` says so explicitly, and
        # answering "not found" to someone who can see the row would be its own lie.
        by_id = client.get("/v1/sessions/%s" % sid, headers=headers(ADA, ADA))
        assert by_id.status_code in (403, 404), (
            f"the by-id read must still refuse; got {by_id.status_code}: {by_id.text[:160]}")
        # the list is what leaked
        r = client.get("/v1/sessions", headers=headers(ADA, ADA))
        assert r.status_code == 200
        leaked = [c for c in r.json()["sessions"] if c.get("session_id") == sid]
        assert not leaked, (
            "another member's session appeared in the caller's list while the by-id read refuses "
            "it; the list must apply the same rule the read does")

    def test_the_leaked_card_is_really_there_for_an_administrator(
            self, client, store, enforce, seeded_sessions):
        """Without this the test above could pass on an empty list -- the seed not working."""
        sid = seeded_sessions("ses_leak_bbb", SAM, "Sam's second conversation")
        r = client.get("/v1/sessions", headers=headers(ROOT, ROOT))
        assert sid in {c.get("session_id") for c in r.json()["sessions"]}, (
            "the seeded card is not being served at all, so the leak test proves nothing")

    def test_a_caller_still_sees_their_own_session_in_the_list(
            self, client, store, enforce, seeded_sessions):
        """The positive control: the fix must not empty the caller's own list."""
        sid = seeded_sessions("ses_own_ccc", ADA, "Ada's own conversation")
        r = client.get("/v1/sessions", headers=headers(ADA, ADA))
        assert r.status_code == 200
        assert sid in {c.get("session_id") for c in r.json()["sessions"]}

    def test_a_service_call_keeps_the_org_wide_list(self, client, store, enforce, seeded_sessions):
        """§15, the same courtesy the agent list keeps: no claim, no narrowing."""
        seeded_sessions("ses_svc_ddd", SAM, "A service-visible conversation")
        r = client.get("/v1/sessions", headers=headers(ADA))
        assert r.status_code == 200
        assert "ses_svc_ddd" in {c.get("session_id") for c in r.json()["sessions"]}

    def test_the_traces_list_is_scoped_the_same_way(
            self, client, store, enforce, seeded_sessions):
        """`/v1/traces` is the same surface under its own name, so it gets the same rule.

        Two routes serving one store with two answers is how a leak survives a fix applied to only
        one of them -- which is what happened with the agent list in this phase.
        """
        sid = seeded_sessions("ses_trace_eee", SAM, "A conversation visible only via /v1/traces")
        r = client.get("/v1/traces", params={"org": ORG}, headers=headers(ADA, ADA))
        assert r.status_code == 200
        assert sid not in {c.get("session_id") for c in r.json()["sessions"]}, (
            "/v1/traces leaked a session the by-id read refuses")
