"""Dependency-free A01 Mission persistence tests.

They use unittest so the foundational store can be verified in the supplied dev image before the
existing pytest-based gateway suite is made runnable. These are store tests, not a claim that an
HTTP Mission API or orchestration loop exists yet.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workplane_missions import (  # noqa: E402
    MissionConflict, MissionError, MissionStore,
)


class MissionStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "missions.db"
        self.store = MissionStore(self.path)
        self.mission = self.store.create_mission(
            org="acme", workspace_id="ws-sales", agent_id="agent-research", owner_id="ada",
            title="Qualify Q1 leads", objective="Produce approved qualified lead briefings.",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_mission_identity_and_baseline_survive_store_reopen(self) -> None:
        reopened = MissionStore(self.path).get_mission(self.mission.id, org="acme")
        self.assertEqual(reopened.id, self.mission.id)
        self.assertEqual(reopened.active_msc_version, 1)
        baseline = self.store.msc_versions(self.mission.id)
        self.assertEqual(baseline[0]["body"]["objective"], self.mission.objective)

    def test_msc_revision_is_append_only_and_preserves_prior_version(self) -> None:
        second = self.store.revise_msc(
            self.mission.id, author_id="ada", approved_by="manager-1", reason="Add required deck",
            body={"objective": self.mission.objective, "deliverables": ["lead deck"]},
        )
        versions = self.store.msc_versions(self.mission.id)
        self.assertEqual(second, 2)
        self.assertEqual([row["version"] for row in versions], [1, 2])
        self.assertEqual(versions[0]["body"]["deliverables"], [])
        self.assertEqual(versions[1]["body"]["deliverables"], ["lead deck"])

    def test_tasks_and_attempts_are_distinct_and_idempotent(self) -> None:
        discovery = self.store.create_task(self.mission.id, title="Research", instruction="Find sources")
        brief = self.store.create_task(self.mission.id, title="Brief", instruction="Write briefing", dependencies=[discovery["id"]])
        attempt = self.store.start_attempt(
            brief["id"], runtime_session_id="ses_upstream_1", policy_version="policy-1",
            resolved_config={"agent": "agent-research"}, idempotency_key="attempt-brief-1",
        )
        self.assertEqual(attempt["task_id"], brief["id"])
        self.assertEqual(attempt["runtime_session_id"], "ses_upstream_1")
        self.assertEqual(attempt["sequence"], 1)
        with self.assertRaises(MissionConflict):
            self.store.start_attempt(brief["id"], policy_version="policy-1", idempotency_key="attempt-brief-1")

    def test_evidence_is_required_for_success_and_acceptance(self) -> None:
        commitment = self.store.create_commitment(
            self.mission.id, kind="completion", metric="briefs", unit="count", comparator=">=",
            threshold="1", evaluation_window="mission", mandatory=True,
        )
        with self.assertRaises(MissionError):
            self.store.evaluate_commitment(commitment["id"], outcome="met", authority="validator")
        unknown = self.store.evaluate_commitment(commitment["id"], outcome="unknown", authority="validator")
        self.assertEqual(unknown["outcome"], "unknown")
        with self.assertRaises(MissionError):
            self.store.decide_acceptance(self.mission.id, state="accepted", authority="reviewer", evidence_refs=[], rationale="looks good")
        accepted = self.store.decide_acceptance(self.mission.id, state="accepted", authority="reviewer", evidence_refs=["artifact:brief-1"], rationale="criteria met")
        self.assertEqual(accepted["state"], "accepted")

    def test_operating_mode_is_constrained(self) -> None:
        with self.assertRaises(MissionError):
            self.store.create_mission(org="acme", workspace_id="w", agent_id="a", owner_id="ada", title="Bad", objective="Bad", mode="always-on")


if __name__ == "__main__":
    unittest.main()
