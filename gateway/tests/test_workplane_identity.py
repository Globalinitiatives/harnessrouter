"""Tests for workplane_identity.

The dangerous failure for this module is not a crash. It is `member_visible`
returning True for everything while the operator believes scoping is active.
So every test that asserts "visible" is paired with one that asserts the
opposite on the same input shape — a check that cannot go red is an assumption.

Stdlib only (unittest): this runs in the gateway's pytest suite and in CI
without a virtualenv.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import workplane_identity as wid  # noqa: E402


class CanonicalMember(unittest.TestCase):
    def test_strips_and_lowercases(self):
        self.assertEqual(wid.canonical_member("  Ada@Example.COM "), "ada@example.com")

    def test_unwraps_engine_internal_id(self):
        self.assertEqual(wid.canonical_member("member.ada@example.com"), "ada@example.com")
        self.assertEqual(wid.canonical_member("MEMBER.Ada@Example.com"), "ada@example.com")

    def test_leaves_a_local_part_named_member_alone(self):
        # "member@corp" is an address whose LOCAL part is "member" — it has no
        # "member." prefix, so it must survive untouched.
        self.assertEqual(wid.canonical_member("member@corp.example"), "member@corp.example")

    def test_non_address_after_prefix_is_not_stripped(self):
        # A member id with no email in it keeps its own shape rather than
        # becoming empty (which would read as "no identity").
        self.assertEqual(wid.canonical_member("member.12345"), "member.12345")

    def test_empty_means_unresolved(self):
        for value in (None, "", "   "):
            self.assertEqual(wid.canonical_member(value), "")

    def test_idempotent(self):
        once = wid.canonical_member("MEMBER.Ada@Example.com")
        self.assertEqual(wid.canonical_member(once), once)


class ModeGating(unittest.TestCase):
    def setUp(self):
        self._saved = os.environ.get("HR_MEMBER_SCOPE")
        self.addCleanup(self._restore)

    def _restore(self):
        if self._saved is None:
            os.environ.pop("HR_MEMBER_SCOPE", None)
        else:
            os.environ["HR_MEMBER_SCOPE"] = self._saved

    def test_default_is_off_and_cannot_exclude(self):
        os.environ.pop("HR_MEMBER_SCOPE", None)
        self.assertEqual(wid.member_scope(), "off")
        # A different member must still be visible while the mode is off.
        self.assertTrue(wid.member_visible("alice@example.com", "bob@example.com"))

    def test_unknown_mode_is_off_not_enforce(self):
        # A typo must not start hiding resources.
        os.environ["HR_MEMBER_SCOPE"] = "enfrce"
        self.assertEqual(wid.member_scope(), "enfrce")
        self.assertTrue(wid.member_visible("alice@example.com", "bob@example.com"))

    def test_enforce_excludes_a_different_member(self):
        os.environ["HR_MEMBER_SCOPE"] = "enforce"
        self.assertFalse(wid.member_visible("alice@example.com", "bob@example.com"))
        self.assertTrue(wid.member_visible("alice@example.com", "alice@example.com"))

    def test_enforce_matches_across_spellings(self):
        os.environ["HR_MEMBER_SCOPE"] = "enforce"
        # The record was stamped with the engine id form, the caller presents
        # the plain email. Canonicalisation is what makes this a match; without
        # it this pair would disagree and the resource would vanish.
        self.assertTrue(wid.member_visible("member.ada@example.com", "ADA@example.com"))


class UnstampedAndNameless(unittest.TestCase):
    def setUp(self):
        os.environ["HR_MEMBER_SCOPE"] = "enforce"
        self.addCleanup(lambda: os.environ.pop("HR_MEMBER_SCOPE", None))

    def test_unstamped_record_is_shared_not_orphaned(self):
        # Legacy records and org-scoped writes carry no member. Scoping must
        # not make them disappear.
        for stamped in (None, "", "   "):
            self.assertTrue(wid.member_visible(stamped, "bob@example.com"))

    def test_nameless_caller_sees_only_shared_resources(self):
        # An org API key has no person behind it. It keeps working on shared
        # resources and is refused on one person's — rather than being refused
        # everywhere, which would break every non-human caller.
        self.assertTrue(wid.member_visible("", ""))
        self.assertTrue(wid.member_visible(None, None))
        self.assertFalse(wid.member_visible("alice@example.com", ""))

    def test_single_member_instance_is_unaffected_under_enforce(self):
        # The self-hosted reality: one value on both sides. Filtering is on and
        # still nothing is hidden. This is the case that must not regress.
        self.assertTrue(wid.member_visible("local@localhost", "local@localhost"))


class Describe(unittest.TestCase):
    def test_reports_the_mode(self):
        os.environ["HR_MEMBER_SCOPE"] = "enforce"
        self.addCleanup(lambda: os.environ.pop("HR_MEMBER_SCOPE", None))
        self.assertEqual(wid.describe(), {"scope": "enforce", "filtering": True})

    def test_reports_off_as_not_filtering(self):
        os.environ["HR_MEMBER_SCOPE"] = "off"
        self.addCleanup(lambda: os.environ.pop("HR_MEMBER_SCOPE", None))
        self.assertEqual(wid.describe(), {"scope": "off", "filtering": False})


if __name__ == "__main__":
    unittest.main(verbosity=2)
