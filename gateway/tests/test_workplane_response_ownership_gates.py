"""Phase 7, third pass: `/v1/responses/*` gates on ORG, never on the PERSON.

Every other Workplane resource resolves its owner and calls `wp_gate` with it. These four routes do
not. They ask `_resp_get(response_id)`, compare `rec["_org"]` to the caller's org, and stop there:

    GET    /v1/responses/{response_id}
    DELETE /v1/responses/{response_id}
    GET    /v1/responses/{response_id}/input_items
    POST   /v1/responses/{response_id}/cancel

`HR_WORKPLANE_ORG` is a single value for the whole instance. Every signed-in user therefore shares it,
so on a self-host deployment all four checks pass for all users and the routes are effectively
unauthenticated *within* the org. That is precisely the shape §58 forbids — "one user cannot
accidentally access another user's ... sessions" — and §67's rule that a new route is unauthorized
until proven otherwise.

Why the earlier passes missed it: they walked routes looking for a *missing* `wp_gate`. These routes
have one; it is four lines earlier, on a different resource, and it looks like ownership because it
is called "Ownership (LIVE-B)". The comment is about cross-ORG, which was the correct concern when it
was written, and it was never revisited once Workplane put several people in one org.

The response record stores no person. It stores `_org` and `_session_id`, and the session VERTEX
carries `member_id` — the person who owns the conversation. So the owner is one hop away and the
gate has a real value to compare against; nothing needs to be invented.

Read, delete and input_items take the owner's PERM_VIEW. Cancel takes PERM_RUN, because stopping
somebody else's in-flight turn is a mutation of their work, and a manager who cannot edit another
person's harness has no business cancelling one. Administrators keep access via `wp_gate`, which
already exempts them.

A refusal is a 404, not a 403, matching the routes' existing convention: a cross-user probe must not
be able to confirm the id exists. Each case asserts BOTH halves — refused for the stranger, allowed
for the owner — because a gate that refuses everyone satisfies the denial assertion on its own.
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

ORG = "wporg"
KEY = app.INTERNAL_KEY
ADA = "ada@example.com"
SAM = "sam@example.com"
ROOT = "root@example.com"

# The routes under test, with the permission each one should demand. Named as data so the
# permission is asserted per route rather than assumed identical for all four.
ROUTES = [
    ("GET", "/v1/responses/{rid}", "PERM_VIEW"),
    ("DELETE", "/v1/responses/{rid}", "PERM_VIEW"),
    ("GET", "/v1/responses/{rid}/input_items", "PERM_VIEW"),
    ("POST", "/v1/responses/{rid}/cancel", "PERM_RUN"),
]


def headers(user: str) -> dict:
    """Signed-in Workplane headers.

    `x-harness-member` is deliberately set to the CALLER's own address rather than the victim's, so
    a test cannot pass by accident through the member header the routes never consult.
    """
    return {
        "x-harness-internal": KEY,
        "x-harness-org": ORG,
        "x-harness-member": user,
        az.USER_HEADER: az.sign(user),
    }


@pytest.fixture(scope="module")
def client():
    with TestClient(app.app) as c:
        yield c


@pytest.fixture
def store(client, monkeypatch, tmp_path):
    monkeypatch.setenv("HR_USERS_STORE", str(tmp_path / "users.json"))
    monkeypatch.setenv("HR_WORKPLANE_USERS", "1")
    monkeypatch.setenv("HR_WORKPLANE_ORG", ORG)
    monkeypatch.setenv("HARNESS_INTERNAL_KEY", KEY)
    st = wu.UserStore()
    st.create(ADA, "pw-long-enough", wu.ROLE_MANAGER, display_name="Ada")
    st.create(SAM, "pw-long-enough", wu.ROLE_MANAGER, display_name="Sam")
    st.create(ROOT, "pw-long-enough", wu.ROLE_ADMIN, display_name="Root")
    return st


@pytest.fixture
def ada_response(client, store, monkeypatch):
    """A response record owned by Ada, reached through her own session vertex.

    The vertex is the owner of record: `member_id` is stamped on it at accept time, and the response
    keeps only `_session_id`. Stubbing the two stores is what makes the ownership chain real rather
    than asserted — if the fix reads the owner from anywhere else, these tests notice.
    """
    rid, sid = "resp_ada_1", "sess_ada_1"

    async def _resp_get(response_id, **_kw):
        if response_id != rid:
            return None
        return {"_org": ORG, "_session_id": sid, "status": "done"}

    async def _vertex_get(session_id, **_kw):
        if session_id != sid:
            return None
        return {"tenant": ORG, "member_id": ADA, "status": "done", "harness_id": "h1"}

    monkeypatch.setattr(app, "_resp_get", _resp_get)
    monkeypatch.setattr(app, "_vertex_get", _vertex_get)
    return rid, sid


def _call(client, method: str, path: str, user: str) -> int:
    url = path.format(rid="resp_ada_1")
    fn = getattr(client, method.lower())
    return fn(url, headers=headers(user)).status_code


@pytest.mark.parametrize("method,path,perm", ROUTES,
                         ids=[f"{m} {p.split('{rid}')[-1] or '/'}" for m, p, _ in ROUTES])
def test_a_stranger_cannot_reach_another_users_response(client, store, ada_response,
                                                         method, path, perm):
    """§58: a response is another person's work. Sam may not read, delete, list or cancel Ada's."""
    assert _call(client, method, path, SAM) == 404, (
        f"{method} {path} answered for another user's response. "
        f"Expected 404 (owner is {perm}-gated); the route is comparing org only.")


@pytest.mark.parametrize("method,path,perm", ROUTES,
                         ids=[f"{m} {p.split('{rid}')[-1] or '/'}" for m, p, _ in ROUTES])
def test_the_owner_may_reach_their_own_response(client, store, ada_response,
                                                 method, path, perm):
    """The other half. A gate that refuses everyone passes the test above on its own."""
    assert _call(client, method, path, ADA) != 404, (
        f"{method} {path} refused the OWNER. A refusal here means the gate ignores ownership "
        f"entirely rather than checking it.")


def test_an_administrator_may_reach_any_response(client, store, ada_response):
    """`wp_gate` exempts administrators; assert it, so the fix cannot be 'refuse everyone'."""
    assert _call(client, "GET", "/v1/responses/{rid}", ROOT) != 404
    assert _call(client, "POST", "/v1/responses/{rid}/cancel", ROOT) != 404


def test_the_ownership_chain_is_read_from_the_session_vertex(client, store, ada_response,
                                                             monkeypatch):
    """Pin WHERE the owner comes from, by re-stamping the vertex with a DIFFERENT person.

    The response record has no `member_id` of its own, so the gate can only learn the owner by
    following `_session_id` to the session vertex. Re-point that vertex at Sam and Ada must lose
    access to what was, a moment ago, her own response. If the gate were reading the owner from
    anywhere else, or ignoring ownership and passing some other check, Ada would still be allowed
    and this would not notice.

    Deliberately NOT asserted here: that an UNSTAMPED vertex refuses. It must not. An unstamped
    record is "shared", not "unowned" — `_wp_owner` returns "" and non-administrators may read
    shared resources, so records written before members were recorded do not vanish the moment
    scoping is switched on. The first draft asserted a refusal there and was wrong: it would have
    hidden legacy responses from exactly the people who can still name them.
    """
    async def _vertex_owned_by_sam(session_id, **_kw):
        if session_id != "sess_ada_1":
            return None
        return {"tenant": ORG, "member_id": SAM, "status": "done", "harness_id": "h1"}

    monkeypatch.setattr(app, "_vertex_get", _vertex_owned_by_sam)
    assert _call(client, "GET", "/v1/responses/{rid}", ADA) == 404, (
        "re-stamping the session vertex with another person did not change the decision, so the "
        "gate is not following the response -> session -> member chain at all")
    assert _call(client, "GET", "/v1/responses/{rid}", SAM) != 404, (
        "the new vertex owner was refused their own response")


def test_an_unstamped_vertex_is_hidden_from_an_ordinary_user(client, store, ada_response,
                                                             monkeypatch):
    """REVERSES `test_an_unstamped_vertex_stays_readable_by_any_user`.

    That test asserted the opposite on the same reasoning as the harness case: "a record
    nobody owns is readable by any signed-in user", so legacy resources do not disappear when
    scoping is switched on. Both parts of that reasoning still hold, but the balance has
    changed: the record is still REACHABLE (by an administrator, asserted below, and by
    assignment), and it is no longer readable by whoever asks.

    The response route is included here rather than only in the harness suite because this is
    where the old rule was most expensive: an unstamped /v1/responses record is a stored
    conversation, and reading somebody else's is the §58 leak.
    """
    async def _vertex_without_member(session_id, **_kw):
        if session_id != "sess_ada_1":
            return None
        return {"tenant": ORG, "status": "done", "harness_id": "h1"}   # no member_id

    monkeypatch.setattr(app, "_vertex_get", _vertex_without_member)
    assert _call(client, "GET", "/v1/responses/{rid}", SAM) == 404, (
        "an unstamped record is the operator's, not shared reading")


def test_an_unstamped_vertex_is_still_reachable_by_an_administrator(
        client, store, ada_response, monkeypatch):
    """The half of the reversed rule that is KEPT.

    If this ever fails, an unstamped record has become unreachable to everyone -- which is
    the erasure the old leniency rule existed to prevent, and the failure would look like a
    permissions bug rather than a deleted record.
    """
    async def _vertex_without_member(session_id, **_kw):
        if session_id != "sess_ada_1":
            return None
        return {"tenant": ORG, "status": "done", "harness_id": "h1"}   # no member_id

    monkeypatch.setattr(app, "_vertex_get", _vertex_without_member)
    assert _call(client, "GET", "/v1/responses/{rid}", ROOT) != 404


def test_cancel_is_not_gated_as_a_write(client, store, ada_response, monkeypatch):
    """Pin WHICH permission cancel demands, not merely that it demands one.

    A status-code assertion cannot tell PERM_RUN from PERM_EDIT. `can` resolves both view-class and
    run-class permissions through `is_owner or is_shared or not owner`, so on an OWNED response every
    manager holding either permission gets the same answer and the test cannot see the difference.
    The distinction only appears on a SHARED resource, where `not owner` is false and the answer
    turns entirely on whether the permission is in the owner-only class.

    So stamp the owner with the shared sentinel — `workplane_users.SHARED`, stored in the same
    `member` field as a real id — and check whether a manager who is neither the owner nor an
    administrator can still cancel. Gated as edit/delete, `can` returns `is_owner` alone and Sam is
    refused. Asserted in the permissive direction on purpose: this records that cancelling is a
    run-class action, not an edit of the conversation, and it is the mutation
    `test_response_ownership_sabotage.sh` uses to prove cancel's permission is load-bearing.

    The first draft of this test set `"shared": True` on the vertex and failed. There is no such
    flag: sharing is the sentinel VALUE in the owner field, and `require` takes no `shared=`
    argument from the gate path. Read the code rather than inventing a shape it does not have.

    If this ever fails because Sam IS refused, the fix is not to weaken the assertion. It is to
    decide whether cancelling a run on a shared harness requires ownership — a product question the
    contract does not settle.
    """
    async def _vertex_shared(session_id, **_kw):
        if session_id != "sess_ada_1":
            return None
        # The sentinel lives in `member`, which is where `_wp_owner` looks after `member_id`.
        return {"tenant": ORG, "member": wu.SHARED, "status": "done", "harness_id": "h_shared"}

    monkeypatch.setattr(app, "_vertex_get", _vertex_shared)
    assert _call(client, "POST", "/v1/responses/{rid}/cancel", SAM) != 404, (
        "cancel refused a manager on a SHARED response, so it is gated as edit/delete "
        "(owner-only). Cancel is a run-class action and must stay view/run-class.")


def test_responses_stay_reachable_when_workplane_is_off(client, store, ada_response, monkeypatch):
    """Compatibility. With scoping off there is exactly one identity, so the org check stands alone.

    A fix that gates on the vertex unconditionally would break upstream CE here, which is the shape
    of regression §66 warns about: the customized build must keep behaving like the pinned commit
    when the feature is disabled.
    """
    monkeypatch.setenv("HR_WORKPLANE_USERS", "0")
    assert _call(client, "GET", "/v1/responses/{rid}", SAM) != 404
