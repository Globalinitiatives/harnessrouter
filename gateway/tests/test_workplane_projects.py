"""Tests for Workplane projects and the product activity trail (Phase 4; Contract 13/30/48).

The point of these tests is the authorization boundary, not the CRUD. A project store that
answers "yes" to everyone is a smaller bug than one that leaks a foreign project's name into a
list, so the cross-user cases are the ones worth writing by hand.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

import workplane_projects as P
import workplane_users as U


def _mkuser(uid: str, role: str = U.ROLE_USER) -> U.User:
    """A real User, via the store's own hashing, so a fixture cannot drift from the real shape."""
    return U.User(uid, "local", role, U.new_salt(), U.hash_password("x", U.new_salt()), 1000)


class ProjectBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        os.environ["HR_WORKPLANE_PROJECTS_STORE"] = str(root / "projects.json")
        os.environ["HR_WORKPLANE_ACTIVITY_STORE"] = str(root / "activity.json")
        # A fresh store per test: the stores hold module-level state only via the env path, so a
        # leaked path would let one test's project show up in another's list.
        self.projects = P.ProjectStore()
        self.activity = P.ActivityStore()
        self.ada = _mkuser("ada@workplane.test")
        self.bob = _mkuser("bob@workplane.test")
        self.admin = _mkuser("root@workplane.test", U.ROLE_ADMIN)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        os.environ.pop("HR_WORKPLANE_PROJECTS_STORE", None)
        os.environ.pop("HR_WORKPLANE_ACTIVITY_STORE", None)

    def _project(self, owner="ada@workplane.test", name="Alpha"):
        return self.projects.create("local", name, owner)


class TestProjectIdentity(ProjectBase):
    def test_a_project_needs_a_name(self):
        with self.assertRaises(ValueError):
            self.projects.create("local", "   ", "ada@workplane.test")

    def test_ids_are_slugs_and_cannot_be_injected(self):
        p = self.projects.create("local", "Client Work / 2026!", "ada@workplane.test")
        self.assertEqual(p.id, "client-work-2026")
        # A path-traversal or shell-shaped id must be neutralized by the slug, not stored raw.
        self.assertNotIn("/", p.id)
        # And a traversal attempt as a lookup must not reach a record outside the store.
        self.assertIsNone(self.projects.get("../../etc/passwd", "local"))

    def test_duplicate_names_get_distinct_ids(self):
        a = self._project(name="Alpha")
        b = self._project(owner="bob@workplane.test", name="Alpha")
        self.assertNotEqual(a.id, b.id)
        self.assertEqual(b.id, "alpha-2")

    def test_the_owner_is_canonicalized(self):
        # The engine's own spelling is `member.<email>`. If the stored owner is NOT collapsed to
        # the address, every ownership comparison in Phase 3 silently fails and the creator
        # cannot edit their own project. Case and whitespace must collapse too.
        self.assertEqual(
            P.Project("p", "local", "P", "member.ada@workplane.test", 1).member,
            "ada@workplane.test",
            "the member. prefix must be stripped so the creator still owns the project")
        self.assertEqual(
            P.Project("p", "local", "P", "  Ada@Workplane.TEST ", 1).member,
            "ada@workplane.test",
            "case and whitespace must collapse or ownership compares unequal to the signed-in id")

    def test_the_creator_owns_the_project_they_just_made(self):
        # End-to-end through the public API, with the id spelled the way the engine spells it.
        p = self.projects.create("local", "Alpha", "member.ada@workplane.test")
        self.assertTrue(self.projects.may_view(self.ada, p),
                        "a creator must see the project they created")
        self.assertTrue(self.projects.may_edit(self.ada, p),
                        "a creator must own the project they created")
        self.assertIn(p.id, [x.id for x in self.projects.visible_to(self.ada)])

    def test_deletion_is_administrator_only_and_not_merely_ownership(self):
        # Phase 3 grants `delete` to administrators alone. So "I own it" is NOT sufficient to
        # delete it, and this asserts that distinction rather than leaving it implied: if a later
        # change handed `delete` to the user role, an owner could remove a project outright and
        # the ownership rule would stop mattering for the strongest action in the product.
        p = self._project(owner="ada@workplane.test")
        self.assertTrue(self.projects.may_edit(self.ada, p), "the owner may still edit")
        self.assertFalse(self.projects.may_delete(self.ada, p),
                         "a plain user must not delete, even their own project")
        self.assertFalse(U.has_permission(U.ROLE_USER, U.PERM_DELETE))
        self.assertTrue(U.has_permission(U.ROLE_MANAGER, U.PERM_EDIT))
        # The administrator keeps both.
        self.assertTrue(self.projects.may_delete(self.admin, p))


class TestProjectAuthorization(ProjectBase):
    def test_an_owner_sees_their_project(self):
        p = self._project()
        self.assertTrue(self.projects.may_view(self.ada, p))
        self.assertIn(p.id, [x.id for x in self.projects.visible_to(self.ada)])

    def test_a_stranger_cannot_see_read_or_edit_it(self):
        p = self._project(owner="ada@workplane.test")
        self.assertFalse(self.projects.may_view(self.bob, p))
        self.assertFalse(self.projects.may_edit(self.bob, p))
        self.assertFalse(self.projects.may_delete(self.bob, p))
        # and it must not merely be absent from the list while still readable by id
        self.assertNotIn(p.id, [x.id for x in self.projects.visible_to(self.bob)])

    def test_a_manager_does_not_inherit_another_users_project(self):
        # Phase 3's rule: a manager may not read another user's harness. A project is the same
        # class of resource, so the same refusal must hold -- otherwise "manager" quietly becomes
        # "can read everyone's work".
        mgr = _mkuser("mgr@workplane.test", U.ROLE_MANAGER)
        p = self._project(owner="ada@workplane.test")
        self.assertFalse(self.projects.may_view(mgr, p))

    def test_an_administrator_may_act_across_projects(self):
        p = self._project(owner="ada@workplane.test")
        self.assertTrue(self.projects.may_view(self.admin, p))
        self.assertTrue(self.projects.may_edit(self.admin, p))
        self.assertTrue(self.projects.may_delete(self.admin, p))

    def test_a_disabled_account_loses_everything(self):
        p = self._project()
        self.ada.disabled_at = 1
        self.assertFalse(self.projects.may_view(self.ada, p))
        self.assertFalse(self.projects.may_edit(self.ada, p))

    def test_an_unowned_project_is_shared_not_hidden(self):
        # A project with no owner must not disappear, or a record could be erased by removing
        # the last owner reference. Shared grants read, never edit.
        p = P.Project("orphan", "local", "Orphan", "", 1000)
        self.assertTrue(p.shared)
        self.assertTrue(self.projects.may_view(self.bob, p))
        self.assertFalse(self.projects.may_edit(self.bob, p))

    def test_the_list_and_the_by_id_read_agree(self):
        # The Phase 3 harness list leaked because it used a second filter. This is the guard.
        p = self._project(owner="ada@workplane.test")
        for candidate in self.projects.list_projects("local"):
            listed = candidate.id in [x.id for x in self.projects.visible_to(self.bob)]
            self.assertEqual(
                listed, self.projects.may_view(self.bob, candidate),
                f"list and by-id disagree for {candidate.id}")


class TestProjectPersistence(ProjectBase):
    def test_projects_survive_a_reopen(self):
        p = self._project()
        again = P.ProjectStore().get(p.id, "local")
        self.assertIsNotNone(again, "a project must survive a reopen")
        assert again is not None
        self.assertEqual(again.name, p.name)
        self.assertEqual(again.member, p.member)

    def test_a_corrupt_file_does_not_raise(self):
        Path(os.environ["HR_WORKPLANE_PROJECTS_STORE"]).write_text("{not json", encoding="utf-8")
        self.assertEqual(self.projects.list_projects(), [])

    def test_a_truncated_write_never_replaces_the_file(self):
        p = self._project()
        # The atomic swap: a leftover .tmp must not be what the next read sees.
        Path(os.environ["HR_WORKPLANE_PROJECTS_STORE"]).with_suffix(".json.tmp").write_text("[]")
        self.assertIsNotNone(self.projects.get(p.id, "local"))

    def test_delete_removes_only_the_named_project(self):
        a = self._project(name="Alpha")
        b = self._project(name="Beta")
        self.projects.delete(a)
        self.assertIsNone(self.projects.get(a.id, "local"))
        self.assertIsNotNone(self.projects.get(b.id, "local"))

    def test_references_round_trip(self):
        p = self._project()
        self.projects.update(p, harness_ids=["h1", "h2"], environment_ids=["e1"], workspace_ids=["ws1"])
        again = P.ProjectStore().get(p.id, "local")
        self.assertIsNotNone(again)
        assert again is not None
        self.assertEqual(again.harness_ids, ["h1", "h2"])
        self.assertEqual(again.workspace_ids, ["ws1"])

    def test_describe_omits_the_organization(self):
        p = self._project()
        self.assertNotIn("org", p.describe(self.ada))

    def test_describe_reports_capabilities(self):
        p = self._project()
        own = p.describe(self.ada)
        self.assertTrue(own["canEdit"] and own["isOwner"])
        self.assertFalse(p.describe(self.bob)["canEdit"])


class TestActivityTrail(ProjectBase):
    def test_an_event_is_stored_with_its_actor(self):
        ev = self.activity.record(kind=P.EV_PROJECT_CREATED, actor="ada@workplane.test",
                                  summary="created Alpha", subject="p1")
        self.assertIsNotNone(ev)
        rows = P.ActivityStore()._read_raw()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["actor"], U.canonical_user_id("ada@workplane.test"))

    def test_a_malformed_event_is_dropped_not_raised(self):
        # An activity feed is a report; it must never fail the mutation that produced it.
        self.assertIsNone(self.activity.record(kind="", actor="ada@workplane.test"))
        self.assertIsNone(self.activity.record(kind=P.EV_PROJECT_UPDATED, actor=""))

    def test_a_user_sees_their_own_events(self):
        self.activity.record(kind=P.EV_PROJECT_CREATED, actor="ada@workplane.test", summary="mine")
        kinds = [e["kind"] for e in self.activity.recent(self.ada, "local")]
        self.assertIn(P.EV_PROJECT_CREATED, kinds)

    def test_a_user_does_not_see_another_users_private_events(self):
        self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test",
                             summary="ada's business")
        self.assertEqual(self.activity.recent(self.bob, "local"), [])

    def test_an_administrator_sees_the_trail(self):
        self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test", summary="x")
        self.assertTrue(self.activity.recent(self.admin, "local"))

    def test_an_event_on_a_foreign_project_is_omitted_entirely(self):
        # Not shown-without-its-project: the project_id itself would confirm the record exists.
        p = self._project(owner="ada@workplane.test")
        self.activity.record(kind=P.EV_PROJECT_MEMBER_ADDED, actor="ada@workplane.test",
                             project_id=p.id, summary="membership changed")
        self.assertEqual(self.activity.recent(self.bob, "local"), [])
        self.assertTrue(self.activity.recent(self.ada, "local"))

    def test_events_are_newest_first_and_capped(self):
        for i in range(8):
            self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test",
                                 summary=f"e{i}")
        rows = self.activity.recent(self.ada, "local", limit=3)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["summary"], "e7")
        self.assertEqual(rows[2]["summary"], "e5")

    def test_a_hostile_limit_is_clamped(self):
        # Write more events than the cap allows, so "clamped to EV_ACTIVITY_LIMIT_MAX" and
        # "returned the whole file" are different answers. A length assertion over a handful of
        # events cannot tell those apart, which is why this one is written at scale.
        for i in range(P.EV_ACTIVITY_LIMIT_MAX + 10):
            self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test",
                                 summary=f"e{i}")
        rows = self.activity.recent(self.ada, "local", limit=10 ** 9)
        self.assertEqual(len(rows), P.EV_ACTIVITY_LIMIT_MAX,
                         "a request must never be able to ask for more than the server cap")
        # The newest event is still the one returned: clamping trims the tail, not the head.
        self.assertEqual(rows[0]["summary"],
                         f"e{P.EV_ACTIVITY_LIMIT_MAX + 9}")

    def test_a_non_numeric_limit_falls_back_to_the_default(self):
        # The route passes a query value straight through, so a junk limit must not raise into
        # the handler; it degrades to the documented default.
        for i in range(3):
            self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test",
                                 summary=f"e{i}")
        self.assertEqual(len(self.activity.recent(self.ada, "local", limit="nonsense")), 3)  # type: ignore[arg-type]

    def test_the_trail_is_append_only(self):
        # Append-only is a property of the API, not a promise: the store exposes no update or
        # delete for an event, so the only way to rewrite history is to edit the file underneath.
        ev = self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test",
                                  summary="first")
        self.assertIsNotNone(ev)
        assert ev is not None
        self.assertTrue(ev["id"], "an event must carry a stable id")
        self.assertFalse([m for m in dir(self.activity) if m in ("update_event", "delete_event")],
                         "ActivityStore must offer no way to edit or remove an event")
        # Two events stay two events; recording never rewrites the earlier one.
        self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test", summary="second")
        self.assertEqual([e["summary"] for e in self.activity.recent(self.ada, "local")],
                         ["second", "first"])

    def test_the_trail_is_capped_on_disk(self):
        for i in range(P._ACTIVITY_CAP + 25):
            self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test",
                                 summary=f"e{i}")
        self.assertLessEqual(len(P.ActivityStore()._read_raw()), P._ACTIVITY_CAP)

    def test_another_organization_is_not_mixed_in(self):
        self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test", org="local")
        self.activity.record(kind=P.EV_PROJECT_UPDATED, actor="ada@workplane.test", org="other")
        self.assertEqual(len(self.activity.recent(self.ada, "local")), 1)

    def test_a_corrupt_trail_does_not_raise(self):
        Path(os.environ["HR_WORKPLANE_ACTIVITY_STORE"]).write_text("nope", encoding="utf-8")
        self.assertEqual(self.activity.recent(self.ada, "local"), [])


if __name__ == "__main__":
    unittest.main()
