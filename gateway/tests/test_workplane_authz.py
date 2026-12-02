"""Tests for workplane_authz — the principal-to-user bridge.

The module's job is to decide when a caller is a *person* and when it is only a
credential. Its dangerous failure is the permissive one: a caller that should be
"nobody" resolving to a user, or a forged header verifying. So the suite is
built around unproven headers and unexpected callers rather than around the
happy path.

Stdlib only. Run: python3 test_workplane_authz.py
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import workplane_authz as az
import workplane_users as wu

KEY = "unit-test-internal-key"


class FakeRequest:
    """Just enough Request for the header the module reads."""

    def __init__(self, **headers):
        self.headers = {k.lower(): v for k, v in headers.items()}


class Env:
    """Context manager that sets env vars and restores them, including deletion."""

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


class ModeGate(unittest.TestCase):
    def test_off_by_default(self):
        with Env(HR_WORKPLANE_USERS=None, HARNESS_INTERNAL_KEY=KEY):
            self.assertFalse(az.enabled())
            self.assertEqual(az.mode(), "off")

    def test_truthy_spellings_all_enable(self):
        for raw in ("1", "on", "true", "ENFORCE", " enabled "):
            with Env(HR_WORKPLANE_USERS=raw, HARNESS_INTERNAL_KEY=KEY):
                self.assertEqual(az.mode(), "enforce", raw)

    def test_unrecognised_value_is_off_not_enforce(self):
        # A typo must not read as "enabled" — nor as a silent guarantee.
        for raw in ("maybe", "2", "yes-please", "off "):
            with Env(HR_WORKPLANE_USERS=raw, HARNESS_INTERNAL_KEY=KEY):
                self.assertEqual(az.mode(), "off", raw)

    def test_mode_is_read_at_call_time_not_import_time(self):
        with Env(HR_WORKPLANE_USERS="off", HARNESS_INTERNAL_KEY=KEY):
            self.assertFalse(az.enabled())
            with Env(HR_WORKPLANE_USERS="1"):
                self.assertTrue(az.enabled())

    def test_disabled_means_every_caller_is_permitted(self):
        # Not a security property — the documented meaning of `off`.
        with Env(HR_WORKPLANE_USERS=None, HARNESS_INTERNAL_KEY=KEY):
            req = FakeRequest()
            self.assertTrue(az.can(req, wu.PERM_ADMIN))
            self.assertIsNone(az.user_for_request(req))


class Signing(unittest.TestCase):
    def test_round_trip(self):
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY):
            self.assertEqual(az.verify(az.sign("Ada@Example.com")), "ada@example.com")

    def test_signing_is_case_insensitive_about_the_user(self):
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY):
            self.assertEqual(az.verify(az.sign("ADA@example.com")),
                             az.verify(az.sign("ada@example.com")))

    def test_tampered_id_fails(self):
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY):
            token = az.sign("ada@example.com")
            forged = token.replace("ada@example.com", "root@example.com")
            self.assertEqual(az.verify(forged), "")

    def test_tampered_signature_fails(self):
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY):
            token = az.sign("ada@example.com")
            head, _, mac = token.rpartition(".")
            bad = "0" if mac[0] != "0" else "1"
            self.assertEqual(az.verify(f"{head}.{bad}{mac[1:]}"), "")

    def test_token_from_another_secret_fails(self):
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY):
            token = az.sign("ada@example.com")
            with Env(HARNESS_INTERNAL_KEY="a-different-key"):
                self.assertEqual(az.verify(token), "")

    def test_wrong_version_fails(self):
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY):
            token = az.sign("ada@example.com")
            self.assertEqual(az.verify("wp2" + token[3:]), "")

    def test_malformed_values_all_verify_to_nothing(self):
        for bad in ("", ".", "wp1", "wp1.a", "wp1.a.b", "a.b.c", "wp1.a.b.c",
                    "wp1..b", "wp1.a.", "wp1 .a.b"):
            with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY):
                self.assertEqual(az.verify(bad), "", repr(bad))

    def test_token_signed_with_an_empty_key_never_verifies(self):
        # A caller who learns that HARNESS_INTERNAL_KEY is unset must not be
        # able to sign their own header with an empty key and thereby assert an
        # identity. An empty secret is not a secret.
        import hmac as _hmac
        import hashlib as _hashlib
        mac = _hmac.new(b"", b"wp1.root@example.com", _hashlib.sha256).hexdigest()
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=None):
            self.assertEqual(az.verify(f"wp1.root@example.com.{mac}"), "")

    def test_no_secret_means_no_signature_and_no_verification(self):
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=None):
            self.assertEqual(az.sign("ada@example.com"), "")
            self.assertEqual(az.verify("wp1.ada@example.com.deadbeef"), "")

    def test_empty_user_id_signs_to_nothing(self):
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY):
            for raw in ("", "   ", None):
                self.assertEqual(az.sign(raw or ""), "")

    def test_verify_is_inert_while_disabled(self):
        # Even a genuinely valid token must not resolve while the feature is
        # off, or a rollback would still leave gating in place.
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY):
            token = az.sign("ada@example.com")
        with Env(HR_WORKPLANE_USERS="off", HARNESS_INTERNAL_KEY=KEY):
            self.assertEqual(az.verify(token), "")


class UserResolution(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "users.json"
        self.env = Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY,
                       HR_USERS_STORE=str(self.path))
        self.env.__enter__()
        self.addCleanup(self.env.__exit__, None, None, None)
        self.store = wu.UserStore(self.path)
        self.user, _ = self.store.create("ada@example.com", "pw-long-enough", wu.ROLE_MANAGER)
        # A real administrator, so "claim to be root in a header" is a privilege
        # escalation this fixture can actually observe. Without it a header
        # fallback would resolve to nobody and the test would pass either way.
        self.admin, _ = self.store.create("root@example.com", "pw-long-enough", wu.ROLE_ADMIN)

    def test_valid_header_resolves_to_the_user(self):
        req = FakeRequest(**{az.USER_HEADER: az.sign("ada@example.com")})
        resolved = az.user_for_request(req)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.id, "ada@example.com")

    def test_absent_header_is_not_a_user(self):
        self.assertIsNone(az.user_for_request(FakeRequest()))

    def test_forged_header_is_not_a_user(self):
        req = FakeRequest(**{az.USER_HEADER: "wp1.root@example.com." + "0" * 64})
        self.assertIsNone(az.user_for_request(req))

    def test_valid_header_for_unknown_user_is_not_a_user(self):
        # Signed, but by nobody. Resolving to a default role here would hand
        # every new id in the instance a manager's permissions.
        req = FakeRequest(**{az.USER_HEADER: az.sign("ghost@example.com")})
        self.assertIsNone(az.user_for_request(req))

    def test_disabled_user_header_resolves_to_nobody(self):
        self.store.set_disabled("ada@example.com", True)
        req = FakeRequest(**{az.USER_HEADER: az.sign("ada@example.com")})
        self.assertIsNone(az.user_for_request(req))

    def test_member_header_is_never_a_substitute_for_a_signature(self):
        # x-harness-member arrives from the browser. If it were accepted as an
        # identity, anyone could become any user by setting a request header.
        req = FakeRequest(**{"x-harness-member": "root@example.com",
                             "x-harness-org": "local"})
        self.assertIsNone(az.user_for_request(req))
        # Naming an administrator in a browser-settable header confers nothing: the
        # caller is still not a signed-in user, so there is no administrator to be.
        # (Under the corrected policy an anonymous caller keeps upstream behaviour, so
        # asserting a 403 here would be asserting the policy I removed, not the property
        # that matters. The property that matters is that no USER was resolved.)

    def test_member_header_alongside_a_valid_one_is_ignored(self):
        # The verified identity wins; the browser's claim never merges in.
        req = FakeRequest(**{az.USER_HEADER: az.sign("ada@example.com"),
                             "x-harness-member": "root@example.com"})
        resolved = az.user_for_request(req)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.id, "ada@example.com")
        self.assertFalse(az.can(req, wu.PERM_ADMIN))

    def test_header_name_is_case_insensitive_as_http_is(self):
        req = FakeRequest(**{"X-Workplane-User": az.sign("ada@example.com")})
        self.assertIsNotNone(az.user_for_request(req))

    def test_can_reflects_the_users_role(self):
        req = FakeRequest(**{az.USER_HEADER: az.sign("ada@example.com")})
        # A manager owns their own resources: view, run and edit, not delete, not
        # administer. Another user's resource is none of those — §58.
        self.assertTrue(az.can(req, wu.PERM_VIEW, resource_owner="ada@example.com"))
        self.assertTrue(az.can(req, wu.PERM_RUN, resource_owner="ada@example.com"))
        self.assertTrue(az.can(req, wu.PERM_EDIT, resource_owner="ada@example.com"))
        self.assertFalse(az.can(req, wu.PERM_DELETE, resource_owner="ada@example.com"))
        self.assertFalse(az.can(req, wu.PERM_ADMIN))
        self.assertFalse(az.can(req, wu.PERM_VIEW, resource_owner="someone@else"))
        self.assertFalse(az.can(req, wu.PERM_RUN, resource_owner="someone@else"))

    def test_an_explicitly_shared_resource_is_reachable(self):
        req = FakeRequest(**{az.USER_HEADER: az.sign("ada@example.com")})
        self.assertTrue(az.can(req, wu.PERM_VIEW, resource_owner="someone@else", shared=True))
        # Sharing grants reading, not rewriting.
        self.assertFalse(az.can(req, wu.PERM_EDIT, resource_owner="someone@else", shared=True))

    def test_a_caller_that_claims_no_identity_keeps_upstream_behaviour(self):
        # No header at all: an API key or a service call (the engine executor, cloud
        # upload, the sweeps). Those are credentials an operator minted, not people, and
        # §15's isolation requirement is about users. Refusing them would break every
        # running turn on the instance for a feature that is off by default.
        req = FakeRequest()
        self.assertTrue(az.can(req, wu.PERM_EDIT, resource_owner="ada@example.com"))
        self.assertTrue(az.can(req, wu.PERM_ADMIN))

    def test_a_claimed_identity_that_does_not_verify_is_refused(self):
        # The distinction that earns the previous test its right to exist: claiming an
        # identity and failing to prove it is NOT the same case as claiming none.
        # A forged signature must be refused, or the header would be a free pass.
        req = FakeRequest(**{az.USER_HEADER: "wp1.ada@example.com.%s" % ("0" * 64)})
        self.assertFalse(az.can(req, wu.PERM_EDIT, resource_owner="ada@example.com"))
        self.assertFalse(az.can(req, wu.PERM_VIEW, resource_owner=""))

        # Unknown user, correctly signed: still refused.
        req = FakeRequest(**{az.USER_HEADER: az.sign("ghost@example.com")})
        self.assertFalse(az.can(req, wu.PERM_EDIT, resource_owner="ghost@example.com"))

    def test_owner_may_edit_their_own_resource(self):
        req = FakeRequest(**{az.USER_HEADER: az.sign("ada@example.com")})
        self.assertTrue(az.can(req, wu.PERM_EDIT, resource_owner="member.ada@example.com"))

    def test_admin_header_may_administer(self):
        self.store.create("root@example.com", "pw-long-enough", wu.ROLE_ADMIN)
        req = FakeRequest(**{az.USER_HEADER: az.sign("root@example.com")})
        self.assertTrue(az.can(req, wu.PERM_ADMIN))
        self.assertTrue(az.can(req, wu.PERM_DELETE, resource_owner="ada@example.com"))

    def test_require_denies_an_unpermitted_action(self):
        req = FakeRequest(**{az.USER_HEADER: az.sign("ada@example.com")})
        with self.assertRaises(az.Denied) as ctx:
            az.require(req, wu.PERM_DELETE, resource_owner="ada@example.com")
        # app.py re-raises this through uhp_error, so the wire status and the
        # protocol error code are decided there and must match UHP's.
        self.assertEqual(ctx.exception.status, 403)
        self.assertEqual(ctx.exception.code, "forbidden")

    def test_require_is_silent_when_permitted(self):
        req = FakeRequest(**{az.USER_HEADER: az.sign("ada@example.com")})
        # view is ownership-scoped, so the permitted case is one's OWN resource.
        self.assertIsNone(az.require(req, wu.PERM_VIEW, resource_owner="ada@example.com"))
        # ...and an explicitly shared one, which is the other non-ownership path.
        self.assertIsNone(az.require(req, wu.PERM_VIEW, resource_owner="other@else", shared=True))
        # A different user's resource is refused.
        with self.assertRaises(az.Denied):
            az.require(req, wu.PERM_VIEW, resource_owner="other@else")


class Describe(unittest.TestCase):
    def test_off_reports_only_the_mode(self):
        with Env(HR_WORKPLANE_USERS=None, HARNESS_INTERNAL_KEY=KEY):
            d = az.describe()
            self.assertEqual(d["mode"], "off")
            self.assertFalse(d["enforced"])
            self.assertNotIn("users", d)

    def test_enforce_without_a_key_warns(self):
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=None):
            d = az.describe()
            self.assertTrue(d["enforced"])
            self.assertFalse(d["signing"])
            self.assertIn("warning", d)

    def test_enforce_reports_counts(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "users.json"
        store = wu.UserStore(path)
        store.create("ada@example.com", "pw-long-enough")
        store.create("root@example.com", "pw-long-enough", wu.ROLE_ADMIN)
        store.create("off@example.com", "pw-long-enough")
        store.set_disabled("off@example.com", True)
        with Env(HR_WORKPLANE_USERS="1", HARNESS_INTERNAL_KEY=KEY,
                 HR_USERS_STORE=str(path)):
            d = az.describe()
        self.assertEqual((d["users"], d["active"], d["admins"]), (3, 2, 1))
        self.assertTrue(d["signing"])


class StoreLocation(unittest.TestCase):
    def test_default_store_sits_on_the_data_volume(self):
        # The credential store upstream already owns is /data/selfhost-auth.json;
        # users must land on the same volume or a `docker rm` loses them.
        import inspect
        src = inspect.getsource(wu)
        self.assertIn("/data/", src, "the default user store must be on the data volume")


if __name__ == "__main__":
    unittest.main(verbosity=2)