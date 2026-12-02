"""Durable Workplane Mission records — A01 foundation.

This module deliberately owns product responsibility, not execution. A Mission remains
identifiable when a HarnessRouter session ends, a worker restarts, or an execution is retried.
HarnessRouter stays the execution foundation; `runtime_session_id` is only a binding on a Task
attempt. The store uses the gateway's existing SQLite/WAL pattern rather than inventing a service.

The HTTP boundary is separately mounted by `workplane_mission_routes`; this module never decides
who may see or change a Mission. Keeping persistence authorization-free makes that boundary
auditable and prevents a runtime/session identifier from becoming an accidental product identity.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
MISSION_MODES = frozenset({"interactive", "objective", "scheduled", "continuous", "event"})
AUTONOMY_PROFILES = frozenset({"advisory", "supervised", "bounded", "delegated"})
MISSION_LIFECYCLES = frozenset({"draft", "active", "paused", "completed", "terminated"})
ACTIVITY_STATES = frozenset({"idle", "planning", "running", "waiting", "recovering", "blocked"})
TASK_STATES = frozenset({"queued", "ready", "running", "waiting", "succeeded", "failed", "cancelled"})
ACCEPTANCE_STATES = frozenset({"not_submitted", "submitted", "evaluating", "accepted", "revision_required", "rejected"})
EVALUATION_OUTCOMES = frozenset({"met", "breached", "unknown", "not_applicable"})


class MissionError(ValueError):
    """Invalid product state or caller input; route code maps this to its normal error shape."""


class MissionNotFound(MissionError):
    pass


class MissionConflict(MissionError):
    pass


def _now() -> int:
    return int(time.time())


def _clean(value: object, field: str, limit: int = 240, *, required: bool = True) -> str:
    out = str(value or "").strip()
    if required and not out:
        raise MissionError(f"{field} is required")
    if len(out) > limit:
        raise MissionError(f"{field} is too long")
    return out


def _choice(value: object, field: str, allowed: frozenset[str]) -> str:
    out = _clean(value, field)
    if out not in allowed:
        raise MissionError(f"unknown {field}: {out}")
    return out


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _load(value: str | None, default: Any) -> Any:
    try:
        return json.loads(value or "")
    except (TypeError, ValueError):
        return default


def default_path() -> Path:
    raw = (os.environ.get("HR_WORKPLANE_MISSIONS_STORE") or "").strip()
    return Path(raw) if raw else Path("/data/workplane-missions.db")


@dataclass(frozen=True)
class Mission:
    id: str
    org: str
    workspace_id: str
    agent_id: str
    project_id: str
    owner_id: str
    title: str
    objective: str
    mode: str
    autonomy_profile: str
    lifecycle: str
    activity_state: str
    acceptance_state: str
    active_msc_version: int
    created_at: int
    updated_at: int

    def to_json(self) -> dict[str, object]:
        return self.__dict__.copy()


class MissionStore:
    """SQLite/WAL Mission store with explicit transaction boundaries.

    SQLite is a deliberately small first durable backend: the gateway already uses it for local
    graph/control state. `BEGIN IMMEDIATE` serializes writers, which prevents two concurrent
    Task/Commitment mutations from silently overwriting each other. It is not a claim of exactly
    once external execution; that belongs to A03's action reconciliation contract.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            self._migrate(con)

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=30000")
        con.execute("PRAGMA foreign_keys=ON")
        return con

    def _migrate(self, con: sqlite3.Connection) -> None:
        version = int(con.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            raise MissionError("Mission store was created by a newer Workplane version")
        if version == 0:
            con.executescript("""
                CREATE TABLE missions (
                  id TEXT PRIMARY KEY, org TEXT NOT NULL, workspace_id TEXT NOT NULL,
                  agent_id TEXT NOT NULL, project_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                  title TEXT NOT NULL, objective TEXT NOT NULL, mode TEXT NOT NULL,
                  autonomy_profile TEXT NOT NULL, lifecycle TEXT NOT NULL,
                  activity_state TEXT NOT NULL, acceptance_state TEXT NOT NULL,
                  active_msc_version INTEGER NOT NULL, created_at INTEGER NOT NULL,
                  updated_at INTEGER NOT NULL
                );
                CREATE INDEX missions_scope ON missions(org, workspace_id, owner_id, updated_at);
                CREATE TABLE msc_versions (
                  mission_id TEXT NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
                  version INTEGER NOT NULL, profile TEXT NOT NULL, body_json TEXT NOT NULL,
                  author_id TEXT NOT NULL, reason TEXT NOT NULL, approved_by TEXT NOT NULL,
                  created_at INTEGER NOT NULL, PRIMARY KEY(mission_id, version)
                );
                CREATE TABLE tasks (
                  id TEXT PRIMARY KEY, mission_id TEXT NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
                  title TEXT NOT NULL, instruction TEXT NOT NULL, state TEXT NOT NULL,
                  assignee_agent_id TEXT NOT NULL, dependencies_json TEXT NOT NULL,
                  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
                );
                CREATE INDEX tasks_mission ON tasks(mission_id, created_at);
                CREATE TABLE task_attempts (
                  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                  sequence INTEGER NOT NULL, state TEXT NOT NULL, runtime_session_id TEXT NOT NULL,
                  resolved_config_json TEXT NOT NULL, policy_version TEXT NOT NULL,
                  idempotency_key TEXT NOT NULL, created_at INTEGER NOT NULL,
                  UNIQUE(task_id, sequence), UNIQUE(idempotency_key)
                );
                CREATE TABLE commitments (
                  id TEXT PRIMARY KEY, mission_id TEXT NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
                  msc_version INTEGER NOT NULL, kind TEXT NOT NULL, metric TEXT NOT NULL,
                  unit TEXT NOT NULL, comparator TEXT NOT NULL, threshold TEXT NOT NULL,
                  evaluation_window TEXT NOT NULL, mandatory INTEGER NOT NULL,
                  evidence_schema_json TEXT NOT NULL, created_at INTEGER NOT NULL
                );
                CREATE TABLE commitment_evaluations (
                  id TEXT PRIMARY KEY, commitment_id TEXT NOT NULL REFERENCES commitments(id) ON DELETE CASCADE,
                  msc_version INTEGER NOT NULL, outcome TEXT NOT NULL, evidence_refs_json TEXT NOT NULL,
                  authority TEXT NOT NULL, evaluated_at INTEGER NOT NULL
                );
                CREATE TABLE acceptance_decisions (
                  id TEXT PRIMARY KEY, mission_id TEXT NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
                  msc_version INTEGER NOT NULL, state TEXT NOT NULL, authority TEXT NOT NULL,
                  evidence_refs_json TEXT NOT NULL, rationale TEXT NOT NULL, decided_at INTEGER NOT NULL
                );
            """)
            con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    @staticmethod
    def _mission(row: sqlite3.Row) -> Mission:
        return Mission(**dict(row))

    def create_mission(self, *, org: str, workspace_id: str, agent_id: str, owner_id: str,
                       title: str, objective: str, mode: str = "interactive",
                       autonomy_profile: str = "supervised", project_id: str = "",
                       msc_profile: str = "lightweight", msc_body: dict | None = None,
                       approved_by: str = "") -> Mission:
        """Create a draft Mission and immutable baseline MSC version 1 atomically."""
        now = _now()
        mission = Mission(
            id=f"mis_{uuid.uuid4().hex}", org=_clean(org, "organization"),
            workspace_id=_clean(workspace_id, "workspace"), agent_id=_clean(agent_id, "agent"),
            project_id=_clean(project_id, "project", required=False), owner_id=_clean(owner_id, "owner"),
            title=_clean(title, "title"), objective=_clean(objective, "objective", 4000),
            mode=_choice(mode, "mode", MISSION_MODES),
            autonomy_profile=_choice(autonomy_profile, "autonomy profile", AUTONOMY_PROFILES),
            lifecycle="draft", activity_state="idle", acceptance_state="not_submitted",
            active_msc_version=1, created_at=now, updated_at=now,
        )
        body = {"objective": mission.objective, "scope": [], "deliverables": [],
                "acceptance_criteria": [], "resources": {}, "budget": {}, **(msc_body or {})}
        with self._connect() as con:
            try:
                con.execute("BEGIN IMMEDIATE")
                con.execute("""INSERT INTO missions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            tuple(mission.__dict__.values()))
                con.execute("INSERT INTO msc_versions VALUES (?,?,?,?,?,?,?,?)",
                            (mission.id, 1, _clean(msc_profile, "MSC profile"), _json(body),
                             mission.owner_id, "initial baseline", approved_by, now))
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
        return mission

    def get_mission(self, mission_id: str, *, org: str | None = None) -> Mission:
        with self._connect() as con:
            row = con.execute("SELECT * FROM missions WHERE id=?" + (" AND org=?" if org else ""),
                              (mission_id, org) if org else (mission_id,)).fetchone()
        if row is None:
            raise MissionNotFound(mission_id)
        return self._mission(row)

    def list_missions(self, *, org: str, workspace_id: str | None = None) -> list[Mission]:
        sql, args = "SELECT * FROM missions WHERE org=?", [org]
        if workspace_id:
            sql += " AND workspace_id=?"; args.append(workspace_id)
        sql += " ORDER BY updated_at DESC, id DESC"
        with self._connect() as con:
            return [self._mission(row) for row in con.execute(sql, args).fetchall()]

    def msc_versions(self, mission_id: str) -> list[dict[str, object]]:
        with self._connect() as con:
            rows = con.execute("SELECT * FROM msc_versions WHERE mission_id=? ORDER BY version", (mission_id,)).fetchall()
        return [{**dict(row), "body": _load(row["body_json"], {})} for row in rows]

    def revise_msc(self, mission_id: str, *, author_id: str, reason: str, body: dict,
                   approved_by: str, profile: str | None = None) -> int:
        """Append, never overwrite, an approved baseline revision."""
        if not approved_by:
            raise MissionError("MSC revision needs an approving authority")
        with self._connect() as con:
            try:
                con.execute("BEGIN IMMEDIATE")
                mission = con.execute("SELECT * FROM missions WHERE id=?", (mission_id,)).fetchone()
                if mission is None:
                    raise MissionNotFound(mission_id)
                prior = con.execute("SELECT profile FROM msc_versions WHERE mission_id=? ORDER BY version DESC LIMIT 1", (mission_id,)).fetchone()
                version = int(mission["active_msc_version"]) + 1
                con.execute("INSERT INTO msc_versions VALUES (?,?,?,?,?,?,?,?)",
                            (mission_id, version, profile or prior["profile"], _json(body),
                             _clean(author_id, "author"), _clean(reason, "reason", 1000), approved_by, _now()))
                con.execute("UPDATE missions SET active_msc_version=?, updated_at=? WHERE id=?",
                            (version, _now(), mission_id))
                con.execute("COMMIT")
                return version
            except Exception:
                con.execute("ROLLBACK")
                raise

    def create_task(self, mission_id: str, *, title: str, instruction: str,
                    dependencies: list[str] | None = None, assignee_agent_id: str = "") -> dict[str, object]:
        deps = list(dict.fromkeys(dependencies or []))
        task_id, now = f"tsk_{uuid.uuid4().hex}", _now()
        with self._connect() as con:
            try:
                con.execute("BEGIN IMMEDIATE")
                if con.execute("SELECT 1 FROM missions WHERE id=?", (mission_id,)).fetchone() is None:
                    raise MissionNotFound(mission_id)
                if deps:
                    marks = ",".join("?" for _ in deps)
                    found = con.execute(f"SELECT id FROM tasks WHERE mission_id=? AND id IN ({marks})", [mission_id, *deps]).fetchall()
                    if {row["id"] for row in found} != set(deps):
                        raise MissionError("Task dependencies must already exist in this Mission")
                row = {"id": task_id, "mission_id": mission_id, "title": _clean(title, "Task title"),
                       "instruction": _clean(instruction, "Task instruction", 8000), "state": "queued",
                       "assignee_agent_id": _clean(assignee_agent_id, "Task Agent", required=False),
                       "dependencies": deps, "created_at": now, "updated_at": now}
                con.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?)",
                            (row["id"], row["mission_id"], row["title"], row["instruction"], row["state"],
                             row["assignee_agent_id"], _json(deps), now, now))
                con.execute("COMMIT")
                return row
            except Exception:
                con.execute("ROLLBACK")
                raise

    def task(self, task_id: str, mission_id: str) -> dict[str, object]:
        """Return a Task only when it belongs to the named Mission.

        The route supplies the Mission resolved through the caller's tenant.  This additional
        relation check prevents a valid Task identifier from being re-used through another
        Mission URL when an execution attempt is created.
        """
        with self._connect() as con:
            row = con.execute("SELECT * FROM tasks WHERE id=? AND mission_id=?",
                              (task_id, mission_id)).fetchone()
        if row is None:
            raise MissionNotFound(task_id)
        item = dict(row)
        item["dependencies"] = _load(item.pop("dependencies_json"), [])
        return item

    def tasks(self, mission_id: str) -> list[dict[str, object]]:
        with self._connect() as con:
            rows = con.execute("SELECT * FROM tasks WHERE mission_id=? ORDER BY created_at, id",
                               (mission_id,)).fetchall()
        items: list[dict[str, object]] = []
        for row in rows:
            item = dict(row)
            item["dependencies"] = _load(item.pop("dependencies_json"), [])
            items.append(item)
        return items

    def start_attempt(self, task_id: str, *, runtime_session_id: str = "",
                      resolved_config: dict | None = None, policy_version: str,
                      idempotency_key: str) -> dict[str, object]:
        """Record one execution attempt without treating a runtime session as the Task itself."""
        key = _clean(idempotency_key, "idempotency key")
        with self._connect() as con:
            try:
                con.execute("BEGIN IMMEDIATE")
                task = con.execute("SELECT id FROM tasks WHERE id=?", (task_id,)).fetchone()
                if task is None:
                    raise MissionNotFound(task_id)
                duplicate = con.execute("SELECT id FROM task_attempts WHERE idempotency_key=?", (key,)).fetchone()
                if duplicate is not None:
                    raise MissionConflict("An attempt already uses that idempotency key")
                sequence = int(con.execute("SELECT COALESCE(MAX(sequence), 0) FROM task_attempts WHERE task_id=?", (task_id,)).fetchone()[0]) + 1
                item = {"id": f"att_{uuid.uuid4().hex}", "task_id": task_id, "sequence": sequence,
                        "state": "created", "runtime_session_id": _clean(runtime_session_id, "runtime session", required=False),
                        "resolved_config": resolved_config or {}, "policy_version": _clean(policy_version, "policy version"),
                        "idempotency_key": key, "created_at": _now()}
                con.execute("INSERT INTO task_attempts VALUES (?,?,?,?,?,?,?,?,?)",
                            (item["id"], item["task_id"], item["sequence"], item["state"], item["runtime_session_id"],
                             _json(item["resolved_config"]), item["policy_version"], item["idempotency_key"], item["created_at"]))
                con.execute("UPDATE tasks SET state=?, updated_at=? WHERE id=?", ("ready", item["created_at"], task_id))
                con.execute("COMMIT")
                return item
            except Exception:
                con.execute("ROLLBACK")
                raise

    def create_commitment(self, mission_id: str, *, kind: str, metric: str, unit: str,
                          comparator: str, threshold: str, evaluation_window: str,
                          mandatory: bool, evidence_schema: dict | None = None) -> dict[str, object]:
        item = {"id": f"com_{uuid.uuid4().hex}", "mission_id": mission_id, "kind": _clean(kind, "commitment kind"),
                "metric": _clean(metric, "metric"), "unit": _clean(unit, "unit"),
                "comparator": _clean(comparator, "comparator"), "threshold": _clean(threshold, "threshold"),
                "evaluation_window": _clean(evaluation_window, "evaluation window"), "mandatory": bool(mandatory),
                "evidence_schema": evidence_schema or {}, "created_at": _now()}
        with self._connect() as con:
            mission = con.execute("SELECT active_msc_version FROM missions WHERE id=?", (mission_id,)).fetchone()
            if mission is None:
                raise MissionNotFound(mission_id)
            item["msc_version"] = int(mission["active_msc_version"])
            con.execute("INSERT INTO commitments VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (item["id"], mission_id, item["msc_version"], item["kind"], item["metric"], item["unit"],
                         item["comparator"], item["threshold"], item["evaluation_window"], int(item["mandatory"]),
                         _json(item["evidence_schema"]), item["created_at"]))
        return item

    def commitment(self, commitment_id: str) -> dict[str, object]:
        """Resolve a Commitment to its Mission before an evaluation is accepted."""
        with self._connect() as con:
            row = con.execute("SELECT * FROM commitments WHERE id=?", (commitment_id,)).fetchone()
        if row is None:
            raise MissionNotFound(commitment_id)
        item = dict(row)
        item["mandatory"] = bool(item["mandatory"])
        item["evidence_schema"] = _load(item.pop("evidence_schema_json"), {})
        return item

    def commitments(self, mission_id: str) -> list[dict[str, object]]:
        with self._connect() as con:
            rows = con.execute("SELECT * FROM commitments WHERE mission_id=? ORDER BY created_at, id",
                               (mission_id,)).fetchall()
            evaluations = con.execute(
                "SELECT * FROM commitment_evaluations WHERE commitment_id IN "
                "(SELECT id FROM commitments WHERE mission_id=?) ORDER BY evaluated_at, id",
                (mission_id,)).fetchall()
        by_commitment: dict[str, list[dict[str, object]]] = {}
        for evaluation in evaluations:
            value = dict(evaluation)
            value["evidence_refs"] = _load(value.pop("evidence_refs_json"), [])
            by_commitment.setdefault(str(value["commitment_id"]), []).append(value)
        items: list[dict[str, object]] = []
        for row in rows:
            item = dict(row)
            item["mandatory"] = bool(item["mandatory"])
            item["evidence_schema"] = _load(item.pop("evidence_schema_json"), {})
            item["evaluations"] = by_commitment.get(str(item["id"]), [])
            items.append(item)
        return items

    def acceptance_decisions(self, mission_id: str) -> list[dict[str, object]]:
        with self._connect() as con:
            rows = con.execute("SELECT * FROM acceptance_decisions WHERE mission_id=? "
                               "ORDER BY decided_at DESC, id DESC", (mission_id,)).fetchall()
        result: list[dict[str, object]] = []
        for row in rows:
            item = dict(row)
            item["evidence_refs"] = _load(item.pop("evidence_refs_json"), [])
            result.append(item)
        return result

    def evaluate_commitment(self, commitment_id: str, *, outcome: str, authority: str,
                            evidence_refs: list[str] | None = None) -> dict[str, object]:
        result = _choice(outcome, "evaluation outcome", EVALUATION_OUTCOMES)
        refs = list(dict.fromkeys(evidence_refs or []))
        if result == "met" and not refs:
            raise MissionError("A met commitment needs evidence")
        with self._connect() as con:
            row = con.execute("SELECT msc_version FROM commitments WHERE id=?", (commitment_id,)).fetchone()
            if row is None:
                raise MissionNotFound(commitment_id)
            item = {"id": f"cev_{uuid.uuid4().hex}", "commitment_id": commitment_id,
                    "msc_version": int(row["msc_version"]), "outcome": result, "authority": _clean(authority, "authority"),
                    "evidence_refs": refs, "evaluated_at": _now()}
            con.execute("INSERT INTO commitment_evaluations VALUES (?,?,?,?,?,?,?)",
                        (item["id"], item["commitment_id"], item["msc_version"], item["outcome"],
                         _json(refs), item["authority"], item["evaluated_at"]))
        return item

    def decide_acceptance(self, mission_id: str, *, state: str, authority: str,
                          evidence_refs: list[str], rationale: str) -> dict[str, object]:
        decision = _choice(state, "acceptance state", ACCEPTANCE_STATES)
        refs = list(dict.fromkeys(evidence_refs))
        if decision == "accepted" and not refs:
            raise MissionError("Acceptance needs evidence")
        with self._connect() as con:
            try:
                con.execute("BEGIN IMMEDIATE")
                mission = con.execute("SELECT active_msc_version FROM missions WHERE id=?", (mission_id,)).fetchone()
                if mission is None:
                    raise MissionNotFound(mission_id)
                item = {"id": f"acc_{uuid.uuid4().hex}", "mission_id": mission_id,
                        "msc_version": int(mission["active_msc_version"]), "state": decision,
                        "authority": _clean(authority, "authority"), "evidence_refs": refs,
                        "rationale": _clean(rationale, "rationale", 4000), "decided_at": _now()}
                con.execute("INSERT INTO acceptance_decisions VALUES (?,?,?,?,?,?,?,?)",
                            (item["id"], mission_id, item["msc_version"], item["state"], item["authority"],
                             _json(refs), item["rationale"], item["decided_at"]))
                con.execute("UPDATE missions SET acceptance_state=?, updated_at=? WHERE id=?",
                            (decision, item["decided_at"], mission_id))
                con.execute("COMMIT")
                return item
            except Exception:
                con.execute("ROLLBACK")
                raise
