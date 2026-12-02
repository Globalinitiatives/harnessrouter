"""HTTP-level contract tests for the A01 Mission API.

The persistence tests pin Mission state transitions.  These tests pin the boundary that makes
them a Workplane product capability: a signed-in person sees only their tenant/owned Missions,
and every mutation records the authenticated person rather than a caller-supplied authority.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import workplane_mission_routes as routes  # noqa: E402


def _error(status: int, _code: str, message: str, _param: str) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


class MissionRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = os.environ.get("HR_WORKPLANE_MISSIONS_STORE")
        os.environ["HR_WORKPLANE_MISSIONS_STORE"] = os.path.join(self.temp.name, "missions.db")
        self.old_enabled = routes._authz.enabled
        self.old_user_for_request = routes._authz.user_for_request
        self.current = SimpleNamespace(id="ada", org="acme", role="user", active=True)
        routes._authz.enabled = lambda: True
        routes._authz.user_for_request = lambda _request: self.current
        app = FastAPI()
        routes.register(app, error=_error)
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        routes._authz.enabled = self.old_enabled
        routes._authz.user_for_request = self.old_user_for_request
        if self.old_path is None:
            os.environ.pop("HR_WORKPLANE_MISSIONS_STORE", None)
        else:
            os.environ["HR_WORKPLANE_MISSIONS_STORE"] = self.old_path
        self.temp.cleanup()

    def create_mission(self) -> dict:
        response = self.client.post("/v1/workplane/missions", json={
            "workspace_id": "ws_acme", "agent_id": "agt_planner", "title": "Launch analysis",
            "objective": "Produce an evidence-backed launch recommendation.", "mode": "objective",
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["mission"]

    def test_owner_can_create_read_and_extend_a_mission(self) -> None:
        mission = self.create_mission()
        detail = self.client.get(f"/v1/workplane/missions/{mission['id']}")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["mission"]["owner_id"], "ada")

        revision = self.client.post(f"/v1/workplane/missions/{mission['id']}/msc", json={
            "reason": "Customer clarified the deliverable.", "body": {"objective": "Revised"},
        })
        self.assertEqual(revision.status_code, 200, revision.text)
        self.assertEqual(revision.json()["active_msc_version"], 2)

        task = self.client.post(f"/v1/workplane/missions/{mission['id']}/tasks", json={
            "title": "Gather sources", "instruction": "Find primary source evidence.",
        })
        self.assertEqual(task.status_code, 200, task.text)
        attempt = self.client.post(
            f"/v1/workplane/missions/{mission['id']}/tasks/{task.json()['task']['id']}/attempts",
            json={"policy_version": "policy-1", "idempotency_key": "attempt-1"},
        )
        self.assertEqual(attempt.status_code, 200, attempt.text)
        detail = self.client.get(f"/v1/workplane/missions/{mission['id']}").json()
        self.assertEqual(len(detail["tasks"]), 1)
        self.assertEqual(detail["tasks"][0]["state"], "ready")

    def test_cross_owner_mission_is_concealed(self) -> None:
        mission = self.create_mission()
        self.current = SimpleNamespace(id="sam", org="acme", role="user", active=True)
        listed = self.client.get("/v1/workplane/missions")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["missions"], [])
        self.assertEqual(self.client.get(f"/v1/workplane/missions/{mission['id']}").status_code, 404)

    def test_authority_is_the_authenticated_person_not_request_input(self) -> None:
        mission = self.create_mission()
        commitment = self.client.post(f"/v1/workplane/missions/{mission['id']}/commitments", json={
            "kind": "quality", "metric": "citation coverage", "unit": "percent",
            "comparator": ">=", "threshold": "95", "evaluation_window": "final",
        })
        self.assertEqual(commitment.status_code, 200, commitment.text)
        evaluation = self.client.post(
            f"/v1/workplane/missions/commitments/{commitment.json()['commitment']['id']}/evaluations",
            json={"outcome": "met", "evidence_refs": ["artifact://report"]},
        )
        self.assertEqual(evaluation.status_code, 200, evaluation.text)
        self.assertEqual(evaluation.json()["evaluation"]["authority"], "ada")


if __name__ == "__main__":
    unittest.main()
