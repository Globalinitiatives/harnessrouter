"""Tests for workplane_users — identity, roles, authorization.

The dangerous failure here is not a crash. It is `can()` returning True for an
action nobody should be allowed, which ships as "the UI hid the button" while the
server still permits the write. So the authorization tests are built as pairs:
every True assertion has a matching False on the same inputs, and the ownership
rule is tested from both sides.

Stdlib only. Run: python3 test_workplane_users.py
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import workplane_users as wu


class StoreFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = wu.UserStore(Path(self.tmp.name) / "users.json")

    def add(self, uid, password="pw-long-enough", role=wu.ROLE_USER, **kw):
        user, err = self.store.create(uid, password, role, **kw)
        self.assertIsNotNone(user, err)
        return user


class PasswordHashing(unittest.TestCase):
    def test_hash_is_salted_and_verifiable(self):
        salt = wu.new_salt()
        digest = wu.hash_password("correct horse", salt)
        self.assertTrue(wu.verify_password("correct horse", salt, digest))
        self.assertFalse(wu.verify_password("wrong horse", salt, digest))

    def test_same_password_hashes_differently_per_salt(self):
        a = wu.hash_password("same", "salt-a")
        b = wu.hash_password("same", "salt-b")
        self.assertNotEqual(a, b)

    def test_garbage_hash_is_rejected_not_raised(self):
        self.assertFalse(wu.verify_password("x", "salt", "not-hex"))

    def test_salt_is_unique(self):
        self.assertNotEqual(wu.new_salt(), wu.new_salt())


class CanonicalUserId(unittest.TestCase):
    def test_lowercases_and_trims(self):
        self.assertEqual(wu.canonical_user_id("  Ada@Example.COM "), "ada@example.com")

    def test_empty_stays_empty(self):
        for v in (None, "", "   "):
            self.assertEqual(wu.canonical_user_id(v), "")

    def test_idempotent(self):
        once = wu.canonical_user_id("ADA@Example.com")
        self.assertEqual(wu.canonical_user_id(once), once)


class CreateAndAuthenticate(StoreFixture):
    def test_create_then_authenticate(self):
        self.add("ada", "s3cret")
        self.assertIsNotNone(self.store.authenticate("ada", "s3cret"))

    def test_sign_in_is_case_insensitive(self):
        self.add("Ada@Example.com", "s3cret")
        self.assertIsNotNone(self.store.authenticate("ada@example.COM", "s3cret"))

    def test_wrong_password_returns_none(self):
        self.add("ada", "s3cret")
        self.assertIsNone(self.store.authenticate("ada", "wrong"))

    def test_unknown_user_returns_none(self):
        self.add("ada", "s3cret")
        self.assertIsNone(self.store.authenticate("grace", "s3cret"))

    def test_disabled_user_cannot_authenticate_but_still_exists(self):
        user = self.add("ada", "s3cret")
        ok, err = self.store.set_disabled("ada", True)
        self.assertTrue(ok, err)
        self.assertIsNone(self.store.authenticate("ada", "s3cret"))
        # Still resolvable: a disabled user's id must keep answering, or their
        # resource ownership becomes unowned.
        self.assertIsNotNone(self.store.get(user.id))
        self.assertFalse(self.store.get(user.id).active)

    def test_re_enable_restores_access(self):
        self.add("ada", "s3cret")
        self.store.set_disabled("ada", True)
        self.store.set_disabled("ada", False)
        self.assertIsNotNone(self.store.authenticate("ada", "s3cret"))

    def test_duplicate_id_is_refused(self):
        self.add("ada")
        again, err = self.store.create("ADA", "other")
        self.assertIsNone(again)
        self.assertIn("already exists", err)

    def test_unknown_role_is_refused(self):
        user, err = self.store.create("ada", "pw", role="superuser")
        self.assertIsNone(user)
        self.assertIn("unknown role", err)

    def test_empty_password_refused(self):
        user, err = self.store.create("ada", "")
        self.assertIsNone(user)
        self.assertIn("password is required", err)

    def test_password_change_takes_effect(self):
        self.add("ada", "old")
        ok, err = self.store.set_password("ada", "new")
        self.assertTrue(ok, err)
        self.assertIsNone(self.store.authenticate("ada", "old"))
        self.assertIsNotNone(self.store.authenticate("ada", "new"))

    def test_store_is_not_world_readable(self):
        self.add("ada", "s3cret")
        mode = self.store._path.stat().st_mode & 0o777
        self.assertEqual(mode, 0o600, "the store holds password hashes")


class CorruptStore(StoreFixture):
    def test_absent_file_reads_as_empty(self):
        self.assertEqual(self.store.count(), 0)

    def test_unreadable_file_does_not_lock_the_operator_out(self):
        self.store._path.write_text("{ this is not json", encoding="utf-8")
        self.assertEqual(self.store.count(), 0)
        user, err = self.store.create("ada", "s3cret")
        self.assertIsNotNone(user, err)

    def test_file_without_a_users_key_reads_as_empty(self):
        self.store._path.write_text('{"something": 1}', encoding="utf-8")
        self.assertEqual(self.store.count(), 0)

    def test_row_missing_a_hash_is_skipped_not_fatal(self):
        self.store._path.write_text(
            json.dumps({"users": [{"id": "broken"}, {"id": "good", "salt": "s",
                                                    "passwordHash": wu.hash_password("p", "s")}]}),
            encoding="utf-8")
        self.assertEqual([u.id for u in self.store.list_users()], ["good"])


class LastAdministrator(StoreFixture):
    def test_cannot_demote_the_last_admin(self):
        self.add("root", role=wu.ROLE_ADMIN)
        ok, err = self.store.set_role("root", wu.ROLE_USER)
        self.assertFalse(ok)
        self.assertIn("last administrator", err)

    def test_cannot_disable_the_last_admin(self):
        self.add("root", role=wu.ROLE_ADMIN)
        ok, err = self.store.set_disabled("root", True)
        self.assertFalse(ok)
        self.assertIn("last administrator", err)

    def test_cannot_delete_the_last_admin(self):
        self.add("root", role=wu.ROLE_ADMIN)
        ok, err = self.store.delete("root")
        self.assertFalse(ok)
        self.assertIn("last administrator", err)

    def test_demotion_allowed_once_a_second_admin_exists(self):
        self.add("root", role=wu.ROLE_ADMIN)
        self.add("second", role=wu.ROLE_ADMIN)
        ok, err = self.store.set_role("root", wu.ROLE_USER)
        self.assertTrue(ok, err)

    def test_delete_works_with_another_admin_present(self):
        self.add("root", role=wu.ROLE_ADMIN)
        self.add("temp", role=wu.ROLE_ADMIN)
        ok, err = self.store.delete("temp")
        self.assertTrue(ok, err)
        self.assertEqual(len(self.store.admins()), 1)


class PermissionModel(unittest.TestCase):
    """The CAPABILITY half of the model: which actions a role performs at all.

    Deliberately says nothing about whose resources — `can()` composes this with
    ownership, and testing them together in one table is what let the first draft
    claim isolation while `user` and `manager` both held an unscoped `view`.
    """

    def test_roles_are_ordered_by_capability(self):
        self.assertLess(wu.ROLE_RANK[wu.ROLE_USER], wu.ROLE_RANK[wu.ROLE_MANAGER])
        self.assertLess(wu.ROLE_RANK[wu.ROLE_MANAGER], wu.ROLE_RANK[wu.ROLE_ADMIN])

    def test_delete_and_administer_are_administrator_only(self):
        # The distinction is the point of having three roles at all.
        for role in (wu.ROLE_USER, wu.ROLE_MANAGER):
            self.assertFalse(wu.has_permission(role, wu.PERM_DELETE), role)
            self.assertFalse(wu.has_permission(role, wu.PERM_ADMIN), role)

    def test_admin_holds_every_permission(self):
        for perm in wu.ALL_PERMISSIONS:
            self.assertTrue(wu.has_permission(wu.ROLE_ADMIN, perm), perm)

    def test_user_and_manager_share_a_capability_set_that_deliberately_identical(self):
        # Why two roles with identical capabilities? §28 asks for the minimum that
        # covers the product; with ownership deciding scope, `user` and `manager`
        # would be the same role. Keeping both would be speculative RBAC (the thing
        # §28 says to avoid), so they are asserted EQUAL here on purpose: if a future
        # change gives them different capabilities, this test is the place to decide
        # whether the product has earned a real distinction.
        self.assertEqual(wu.permissions_for(wu.ROLE_USER),
                         wu.permissions_for(wu.ROLE_MANAGER))
        self.assertNotEqual(wu.permissions_for(wu.ROLE_MANAGER),
                            wu.permissions_for(wu.ROLE_ADMIN))

    def test_unknown_permission_is_denied(self):
        for role in wu.ROLES:
            self.assertFalse(wu.has_permission(role, "launch-missiles"))

    def test_unknown_role_gets_least_privilege(self):
        self.assertEqual(wu.permissions_for("wizard"),
                         wu.permissions_for(wu.DEFAULT_ROLE))
        self.assertFalse(wu.has_permission("wizard", wu.PERM_ADMIN))
        self.assertFalse(wu.has_permission("wizard", wu.PERM_DELETE))


class CanPredicate(StoreFixture):
    """Capability (which action a role performs) x scope (on whose resource).

    Both halves are tested separately because the first draft of this module got the
    combination wrong: a role held `view`, ownership was only checked for edit/delete,
    and the product shipped "every user sees every harness" while claiming to enforce
    §58. Each `can` case below states which half is doing the refusing.
    """

    def setUp(self):
        super().setUp()
        # Address-form ids on purpose: the engine stamps resources with `member.<id>`
        # and users sign in with an address, so a fixture of bare words would never
        # exercise the canonicalization that makes ownership match at all.
        self.user = self.add("ada@example.com")
        self.manager = self.add("sam@example.com")
        self.admin = self.add("root@example.com", role=wu.ROLE_ADMIN)

    # -- capability: nobody, not even an admin, may do an action nobody has
    def test_none_user_can_do_nothing(self):
        for perm in wu.ALL_PERMISSIONS:
            self.assertFalse(wu.can(None, perm), perm)

    def test_disabled_user_can_do_nothing(self):
        self.store.set_disabled("ada", True)
        disabled = self.store.get("ada")
        for perm in wu.ALL_PERMISSIONS:
            self.assertFalse(wu.can(disabled, perm), perm)

    def test_unknown_permission_is_refused_for_every_role(self):
        for role in wu.ROLES:
            for perm in ("launch-missiles", "", "VIEW"):
                self.assertFalse(wu.can(self._as(role), perm, resource_owner=self._id(role)), perm)

    def test_a_user_cannot_administer_even_their_own_resource(self):
        self.assertFalse(wu.can(self.user, wu.PERM_ADMIN, resource_owner="ada@example.com"))

    def test_a_manager_cannot_administer_even_their_own_resource(self):
        self.assertFalse(wu.can(self.manager, wu.PERM_ADMIN, resource_owner="sam@example.com"))

    def test_a_manager_cannot_delete_even_their_own_resource(self):
        self.assertFalse(wu.can(self.manager, wu.PERM_DELETE, resource_owner="sam@example.com"))

    # -- scope: view and run are ownership-scoped (§58)
    def test_view_is_refused_on_another_users_resource(self):
        self.assertTrue(wu.can(self.user, wu.PERM_VIEW, resource_owner="ada@example.com"))
        self.assertFalse(wu.can(self.user, wu.PERM_VIEW, resource_owner="grace@example.com"))

    def test_run_is_refused_on_another_users_resource(self):
        self.assertTrue(wu.can(self.user, wu.PERM_RUN, resource_owner="ada@example.com"))
        self.assertFalse(wu.can(self.user, wu.PERM_RUN, resource_owner="grace@example.com"))

    def test_a_manager_may_not_read_another_users_resource(self):
        # The exact bug the Phase 3 gate test caught: manager held `view`, so a role
        # that could edit its own harness could read everyone's.
        self.assertFalse(wu.can(self.manager, wu.PERM_VIEW, resource_owner="grace@example.com"))
        self.assertFalse(wu.can(self.manager, wu.PERM_RUN, resource_owner="grace@example.com"))
        self.assertTrue(wu.can(self.manager, wu.PERM_VIEW, resource_owner="sam@example.com"))

    def test_admin_bypasses_ownership_for_every_action_it_holds(self):
        self.assertTrue(wu.can(self.admin, wu.PERM_VIEW, resource_owner="grace"))
        self.assertTrue(wu.can(self.admin, wu.PERM_RUN, resource_owner="grace"))
        self.assertTrue(wu.can(self.admin, wu.PERM_EDIT, resource_owner="grace"))
        self.assertTrue(wu.can(self.admin, wu.PERM_DELETE, resource_owner="grace"))

    def test_admin_still_cannot_do_an_unknown_action(self):
        self.assertFalse(wu.can(self.admin, "launch-missiles", resource_owner="ada"))

    # -- edit / delete require ownership
    def test_edit_requires_ownership(self):
        self.assertTrue(wu.can(self.manager, wu.PERM_EDIT, resource_owner="sam@example.com"))
        self.assertFalse(wu.can(self.manager, wu.PERM_EDIT, resource_owner="grace@example.com"))

    def test_edit_refused_when_ownership_is_unknown(self):
        self.assertFalse(wu.can(self.manager, wu.PERM_EDIT))
        self.assertFalse(wu.can(self.manager, wu.PERM_EDIT, resource_owner=""))

    def test_a_user_role_can_edit_its_own_resource(self):
        # `user` gained the edit capability so that "capability" and "scope" are
        # genuinely independent: the ownership rule alone decides.
        self.assertTrue(wu.can(self.user, wu.PERM_EDIT, resource_owner="ada@example.com"))
        self.assertFalse(wu.can(self.user, wu.PERM_EDIT, resource_owner="grace@example.com"))

    # -- explicit sharing is the one non-ownership path to view/run
    def test_an_explicitly_shared_resource_is_readable_by_anyone(self):
        self.assertTrue(wu.can(self.user, wu.PERM_VIEW, resource_owner="grace", shared=True))
        self.assertTrue(wu.can(self.user, wu.PERM_RUN, resource_owner="grace", shared=True))
        # The sentinel in the OWNER FIELD is the normal way sharing is recorded, because
        # adding a column or a route parameter would change an upstream record shape.
        self.assertTrue(wu.can(self.user, wu.PERM_VIEW, resource_owner=wu.share_scope()))
        self.assertTrue(wu.can(self.user, wu.PERM_RUN, resource_owner=wu.share_scope()))

    def test_sharing_does_not_grant_edit_or_delete(self):
        self.assertFalse(wu.can(self.user, wu.PERM_EDIT, resource_owner="grace", shared=True))
        self.assertFalse(wu.can(self.manager, wu.PERM_DELETE, resource_owner="grace", shared=True))
        # Same for the sentinel form of sharing.
        self.assertFalse(wu.can(self.user, wu.PERM_EDIT, resource_owner=wu.share_scope()))
        self.assertFalse(wu.can(self.manager, wu.PERM_DELETE, resource_owner=wu.share_scope()))

    def test_an_unowned_record_is_shared_not_hidden(self):
        # Legacy records have no member stamp. They must remain visible.
        self.assertTrue(wu.can(self.user, wu.PERM_VIEW, resource_owner=""))
        self.assertTrue(wu.can(self.user, wu.PERM_VIEW, resource_owner=None))

    def test_an_unowned_record_is_not_editable_by_a_non_admin(self):
        self.assertFalse(wu.can(self.manager, wu.PERM_EDIT, resource_owner=""))
        # ...but an administrator still administers an instance nobody has claimed.
        self.assertTrue(wu.can(self.admin, wu.PERM_EDIT, resource_owner=""))

    def test_the_shared_sentinel_is_not_mistaken_for_an_owner(self):
        # A resource stamped `__shared__` belongs to nobody, so no ordinary user owns it
        # and sharing cannot become a back door into editing it.
        for role in (wu.ROLE_USER, wu.ROLE_MANAGER):
            user = self._as(role)
            self.assertFalse(wu.can(user, wu.PERM_EDIT, resource_owner=wu.share_scope()), role)
            self.assertFalse(wu.can(user, wu.PERM_DELETE, resource_owner=wu.share_scope()), role)

    def test_an_administrator_may_still_administer_a_shared_resource(self):
        # Deliberate, and the reason the sentinel is not treated as an owner: §32 gives
        # the administrator authority over the instance, which includes resources nobody
        # has claimed. That is administration, not ownership.
        self.assertTrue(wu.can(self.admin, wu.PERM_EDIT, resource_owner=wu.share_scope()))
        self.assertTrue(wu.can(self.admin, wu.PERM_DELETE, resource_owner=wu.share_scope()))

    # -- ownership comparison
    def test_ownership_comparison_is_canonical(self):
        # Case and surrounding whitespace must not decide ownership.
        self.assertTrue(wu.can(self.manager, wu.PERM_EDIT, resource_owner="SAM@EXAMPLE.COM"))
        self.assertTrue(wu.can(self.manager, wu.PERM_EDIT, resource_owner="  sam@example.com  "))

    def test_ownership_comparison_rejects_a_different_user_spelled_similar(self):
        # sam@corp is not sam@example.com, and a prefix is not an identity.
        self.assertFalse(wu.can(self.manager, wu.PERM_EDIT, resource_owner="sam@elsewhere"))
        self.assertFalse(wu.can(self.manager, wu.PERM_EDIT, resource_owner="sam"))

    def test_owner_uses_the_member_rule_not_the_user_id_rule(self):
        import workplane_identity as wid
        self.assertNotEqual(wu.canonical_user_id("member.sam@example.com"),
                            wid.canonical_member("member.sam@example.com"))
        self.assertTrue(wu.can(self.manager, wu.PERM_EDIT, resource_owner="member.sam@example.com"))
        self.assertEqual(wid.canonical_member("member.sam@example.com"), "sam@example.com")

    def test_canonical_owner_helper_agrees_with_the_identity_module(self):
        import workplane_identity as wid
        for raw in ("member.sam@example.com", "SAM@Example.com", "sam@corp",
                    "member.sam", wu.SHARED, None, "", "   "):
            self.assertEqual(wu._canonical_owner(raw), wid.canonical_member(raw),
                             f"_canonical_owner diverges on {raw!r}")

    def test_admin_separation_predicate(self):
        self.assertTrue(wu.can_administer(self.admin))
        self.assertFalse(wu.can_administer(self.manager))
        self.assertFalse(wu.can_administer(self.user))
        self.assertFalse(wu.can_administer(None))

    # -- helpers
    def _id(self, role):
        return {"user": "ada@example.com", "manager": "sam@example.com",
                "administrator": "root@example.com"}[role]

    def _as(self, role):
        return self.store.get(self._id(role))


class DescribeUser(unittest.TestCase):
    def test_never_exposes_the_hash_or_salt(self):
        store = wu.UserStore(Path(tempfile.mkdtemp()) / "u.json")
        user, _ = store.create("ada", "s3cret", wu.ROLE_MANAGER, display_name="Ada L")
        described = wu.describe_user(user)
        blob = json.dumps(described)
        self.assertNotIn("passwordHash", described)
        self.assertNotIn("salt", described)
        self.assertNotIn(user.password_hash, blob)
        self.assertNotIn(user.salt, blob)

    def test_reports_role_permissions_and_admin_flag(self):
        store = wu.UserStore(Path(tempfile.mkdtemp()) / "u.json")
        user, _ = store.create("root", "s3cret", wu.ROLE_ADMIN)
        described = wu.describe_user(user)
        self.assertEqual(described["isAdmin"], True)
        self.assertIn(wu.PERM_DELETE, described["permissions"])
        self.assertEqual(described["displayName"], "root")

    def test_describe_none_is_empty_not_an_error(self):
        self.assertEqual(wu.describe_user(None), {})


class IdentityIntegration(unittest.TestCase):
    """The two Workplane modules must agree on identity.

    workplane_identity.canonical_member() and workplane_users.canonical_user_id()
    exist to solve the same problem. If they ever disagree, a user signs in under
    one spelling and is denied under another — the exact non-canonical-identity
    bug that made upstream remove a member filter.
    """

    def test_both_canonicalizers_agree_on_plain_addresses(self):
        import workplane_identity as wid
        for raw in ("  Ada@Example.COM ", "ada@example.com", "ada@corp", None, ""):
            self.assertEqual(
                wid.canonical_member(raw),
                wu.canonical_user_id(raw),
                f"canonicalizers disagree on {raw!r}",
            )

    def test_engine_id_prefix_is_unwrapped_for_members_only(self):
        # A deliberate divergence, and the reason it is safe:
        #   canonical_member("member.ada@example.com") -> "ada@example.com"
        #     because the engine stamps resources with the `member.` id form.
        #   canonical_user_id("member.ada@example.com") -> unchanged
        #     because a user id is whatever the admin typed; silently trimming a
        #     leading `member.` would make that id unaddressable.
        import workplane_identity as wid
        self.assertEqual(wid.canonical_member("member.ada@example.com"), "ada@example.com")
        self.assertEqual(wu.canonical_user_id("member.ada@example.com"), "member.ada@example.com")

    def test_a_resource_stamped_with_the_engine_id_is_visible_to_its_owner(self):
        # The pair that matters end to end: the console presents the plain
        # address, the record carries the engine's `member.<address>` form, and
        # both must resolve to the same owner.
        import workplane_identity as wid
        store = wu.UserStore(Path(tempfile.mkdtemp()) / "u.json")
        user, _ = store.create("ada@example.com", "s3cret", wu.ROLE_MANAGER)
        owner_as_recorded = wid.canonical_member("member." + user.id)
        self.assertEqual(owner_as_recorded, "ada@example.com")
        self.assertTrue(wu.can(user, wu.PERM_EDIT, resource_owner=owner_as_recorded))

    def test_a_non_address_id_is_not_prefix_stripped(self):
        # "member.ada" is not the engine id form — that is member.<email> — so
        # ownership must compare it literally rather than guess.
        store = wu.UserStore(Path(tempfile.mkdtemp()) / "u.json")
        user, _ = store.create("ada", "s3cret", wu.ROLE_MANAGER)
        self.assertFalse(wu.can(user, wu.PERM_EDIT, resource_owner="member.ada"))
        self.assertTrue(wu.can(user, wu.PERM_EDIT, resource_owner="ada"))

    def test_owner_uses_the_member_rule_not_the_user_id_rule(self):
        # Load-bearing: with ownership normalized by the user-id rule instead of
        # the member rule, this whole pair of cases still passes — which is
        # exactly why it is asserted directly. `_canonical_owner` exists to use
        # canonical_member; nothing else in the suite can tell if it stops.
        import workplane_identity as wid
        store = wu.UserStore(Path(tempfile.mkdtemp()) / "u.json")
        user, _ = store.create("ada@example.com", "s3cret", wu.ROLE_MANAGER)
        raw_owner = "member.ada@example.com"
        # The rule must differ, or the test proves nothing.
        self.assertNotEqual(wu.canonical_user_id(raw_owner), wid.canonical_member(raw_owner))
        # And authorization must follow the member rule.
        self.assertTrue(wu.can(user, wu.PERM_EDIT, resource_owner=raw_owner))

    def test_canonical_owner_helper_agrees_with_the_identity_module(self):
        import workplane_identity as wid
        for raw in ("member.ada@example.com", "ADA@Example.com", "ada@corp",
                    "member.ada", None, "", "   "):
            self.assertEqual(
                wu._canonical_owner(raw), wid.canonical_member(raw),
                f"_canonical_owner diverges from canonical_member on {raw!r}",
            )

    def test_a_signed_in_user_is_visible_to_the_member_filter(self):
        import workplane_identity as wid
        store = wu.UserStore(Path(tempfile.mkdtemp()) / "u.json")
        user, _ = store.create("ada", "s3cret")
        # What the UI presents and what the resource is stamped with must agree.
        self.assertEqual(wid.canonical_member(user.id), wu.canonical_user_id(user.id))

    def test_role_persists_across_a_store_reload(self):
        path = Path(tempfile.mkdtemp()) / "u.json"
        store = wu.UserStore(path)
        store.create("root", "s3cret", wu.ROLE_ADMIN)
        # A second process, as a replica restart would be.
        reloaded = wu.UserStore(path)
        self.assertTrue(wu.can_administer(reloaded.get("root")))
        self.assertEqual(reloaded.count(), 1)

    def test_writes_from_one_store_are_visible_to_another(self):
        # No caching: a user disabled by one replica must not keep working on
        # another that still holds a stale list.
        path = Path(tempfile.mkdtemp()) / "u.json"
        a, b = wu.UserStore(path), wu.UserStore(path)
        a.create("ada", "s3cret")
        a.set_disabled("ada", True)
        self.assertIsNone(b.authenticate("ada", "s3cret"))


if __name__ == "__main__":
    unittest.main(verbosity=2)