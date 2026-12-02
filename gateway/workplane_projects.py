"""Workplane projects and the product activity trail (Phase 4; Contract 13/30/48).

Two things live here, and they live together deliberately.

**Projects** are a Workplane product concept, NOT a renamed HarnessRouter workspace. Contract 48
says so in as many words: "A Project is a product concept. A Workspace is an
execution/infrastructure concept. Do not assume they are inherently one-to-one." So a project
references upstream resources -- harnesses, environments, workspaces -- and never copies them. A
project that duplicated execution objects would leave two records to keep in step, and the copy
would drift the first time a harness was renamed.

**Activity** is a product event trail, not a log tail. Contract 30 forbids the shortcut ("Do not
simply expose raw runtime logs as the Activity feed") and names events that only a record of intent
can express: "Project membership changed", "Agent configuration changed". Deriving activity from
`updated_at` on harnesses cannot produce either, and cannot say *who* acted, because the upstream
records carry no actor field.

Authorization is NOT re-implemented here. Every project question is answered by asking
`workplane_grants.can()` -- the same policy predicate that filters the harness and environment
lists: role capability, then deny, then a grant made on this exact project, then ownership. A
second answer to "who may do this" is how cross-user isolation quietly stops being true, and this
module exists so that a project can never become a way around the Phase 3 policy.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import workplane_identity as _identity
import workplane_users as _users
import workplane_grants as _grants  # WORKPLANE: the grant-aware policy predicate (Phase 9)

DEFAULT_ORG = "local"

# How an event is shaped. Kept as constants because the UI switches on them; a free-text event name
# would put a typo in the feed that no test can catch.
EV_PROJECT_CREATED = "project.created"
EV_PROJECT_UPDATED = "project.updated"
EV_PROJECT_DELETED = "project.deleted"
EV_PROJECT_MEMBER_ADDED = "project.member.added"
EV_PROJECT_MEMBER_REMOVED = "project.member.removed"
EV_ACTIVITY_LIMIT_DEFAULT = 50
EV_ACTIVITY_LIMIT_MAX = 200

_LOCK = threading.RLock()


def _now() -> int:
    return int(time.time() * 1000)


def _store_path() -> Path:
    """Where the project and event files live.

    Reads the environment on every call rather than capturing it at import: the Phase 3 tests point
    `HR_USERS_STORE` at a per-test temporary path, and a module-level capture would make the store
    outlive the test that configured it.
    """
    raw = os.environ.get("HR_WORKPLANE_PROJECTS_STORE") or os.environ.get("HR_USERS_STORE")
    if raw:
        p = Path(raw)
        return p.with_name(p.name + ".projects.json") if not raw.endswith(".projects.json") else p
    return Path("/data/workplane-projects.json")


def _events_path() -> Path:
    raw = os.environ.get("HR_WORKPLANE_ACTIVITY_STORE") or os.environ.get("HR_USERS_STORE")
    if raw:
        p = Path(raw)
        return p.with_name(p.name + ".activity.json") if not raw.endswith(".activity.json") else p
    return Path("/data/workplane-activity.json")


def canonical_project_id(raw: str | None) -> str:
    """A project id is a slug: lowercase, dash-separated, bounded.

    Ids end up in URLs and in record keys, so the character set is narrowed here rather than trusted
    from a request body.
    """
    base = re.sub(r"[^a-z0-9-]+", "-", str(raw or "").strip().lower()).strip("-")
    return base[:64].strip("-")


def _slug_from_name(name: str, taken: set[str]) -> str:
    base = canonical_project_id(name) or "project"
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


class Project:
    """One Workplane project.

    A plain record, like `workplane_users.User`: no ORM, no inheritance, and JSON is the only
    serialization. `member` is the owner/creator, canonicalized through `workplane_identity` so it
    is the same string the rest of Phase 3 compares against -- an uncanonicalized owner here would
    silently fail every ownership check.
    """

    __slots__ = ("id", "org", "name", "description", "member", "created_at", "updated_at",
                 "harness_ids", "environment_ids", "workspace_ids")

    def __init__(self, project_id: str, org: str, name: str, member: str, created_at: int,
                 description: str = "", updated_at: int | None = None,
                 harness_ids: list[str] | None = None, environment_ids: list[str] | None = None,
                 workspace_ids: list[str] | None = None) -> None:
        self.id = project_id
        self.org = org
        self.name = name
        self.member = _identity.canonical_member(member)
        self.created_at = created_at
        self.description = description
        self.updated_at = updated_at if updated_at is not None else created_at
        self.harness_ids = list(harness_ids or [])
        self.environment_ids = list(environment_ids or [])
        self.workspace_ids = list(workspace_ids or [])

    @property
    def shared(self) -> bool:
        """A project with no recorded owner is shared, not invisible.

        Same rule as an unowned harness: refusing to show a resource nobody has claimed would let
        anyone erase it by removing the last owner reference.
        """
        return not self.member

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "org": self.org,
            "name": self.name,
            "description": self.description,
            "member": self.member,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "harnessIds": self.harness_ids,
            "environmentIds": self.environment_ids,
            "workspaceIds": self.workspace_ids,
        }

    @classmethod
    def from_json(cls, doc: dict) -> "Project | None":
        pid = canonical_project_id(doc.get("id"))
        if not pid or not isinstance(doc.get("name"), str):
            return None
        return cls(
            pid,
            str(doc.get("org") or DEFAULT_ORG),
            str(doc.get("name")),
            str(doc.get("member") or ""),
            int(doc.get("createdAt") or 0),
            description=str(doc.get("description") or ""),
            updated_at=doc.get("updatedAt"),
            harness_ids=[str(x) for x in (doc.get("harnessIds") or []) if isinstance(x, str)],
            environment_ids=[str(x) for x in (doc.get("environmentIds") or []) if isinstance(x, str)],
            workspace_ids=[str(x) for x in (doc.get("workspaceIds") or []) if isinstance(x, str)],
        )

    def describe(self, user=None) -> dict:
        """The public shape. Only references go out -- the referenced resources are resolved and
        authorized separately, so a project can never be used to smuggle an id the user may not
        otherwise see.
        """
        doc = self.to_json()
        doc.pop("org", None)
        doc["owner"] = self.member
        if user is not None:
            doc["canEdit"] = _grants.can(user, _users.PERM_EDIT, resource_owner=self.member,
                                         shared=self.shared, kind="project", resource_id=self.id)
            doc["canDelete"] = _grants.can(user, _users.PERM_DELETE, resource_owner=self.member,
                                           shared=self.shared, kind="project", resource_id=self.id)
            doc["canRun"] = _grants.can(user, _users.PERM_RUN, resource_owner=self.member,
                                        shared=self.shared, kind="project", resource_id=self.id)
            doc["isOwner"] = bool(self.member) and user.id == self.member
        return doc


class ProjectStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or _store_path()

    # -- persistence

    def _read_raw(self) -> dict:
        try:
            doc = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Absent is the normal first-run case. Unreadable behaves the same rather than
            # crashing the console; a corrupt project file must not take down sign-in.
            return {"projects": []}
        if not isinstance(doc, dict) or not isinstance(doc.get("projects"), list):
            return {"projects": []}
        return doc

    def _write(self, doc: dict) -> None:
        with _LOCK:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            # Write-then-rename, same as the user store: a truncated file must not read as
            # "no projects" and make every project vanish from the list.
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            os.replace(tmp, self._path)

    # -- reads

    def list_projects(self, org: str | None = None) -> list[Project]:
        out: list[Project] = []
        for row in self._read_raw().get("projects", []):
            if isinstance(row, dict):
                p = Project.from_json(row)
                if p is not None and (org is None or p.org == org):
                    out.append(p)
        out.sort(key=lambda p: (p.created_at, p.id))
        return out

    def get(self, project_id: str, org: str | None = None) -> Project | None:
        wanted = canonical_project_id(project_id)
        if not wanted:
            return None
        for p in self.list_projects(org):
            if p.id == wanted:
                return p
        return None

    def visible_to(self, user, org: str | None = None) -> list[Project]:
        """Projects this user may see -- the same list/by-id agreement the harness list has.

        Narrowing with one predicate (`workplane_users.can`) rather than a second filter is
        deliberate: the first draft of the Phase 3 harness list used a separate helper and leaked
        names, so the list and the by-id read now share a single answer.
        """
        out: list[Project] = []
        for p in self.list_projects(org):
            if _grants.can(user, _users.PERM_VIEW, resource_owner=p.member, shared=p.shared,
                           kind="project", resource_id=p.id):
                out.append(p)
        return out

    def may_view(self, user, project: Project | None) -> bool:
        return project is not None and _grants.can(
            user, _users.PERM_VIEW, resource_owner=project.member, shared=project.shared,
            kind="project", resource_id=project.id)

    def may_edit(self, user, project: Project | None) -> bool:
        return project is not None and _grants.can(
            user, _users.PERM_EDIT, resource_owner=project.member, shared=project.shared,
            kind="project", resource_id=project.id)

    def may_delete(self, user, project: Project | None) -> bool:
        return project is not None and _grants.can(
            user, _users.PERM_DELETE, resource_owner=project.member, shared=project.shared,
            kind="project", resource_id=project.id)

    # -- writes

    def create(self, org: str, name: str, member: str, description: str = "") -> Project:
        clean = (name or "").strip()
        if not clean:
            raise ValueError("a project needs a name")
        with _LOCK:
            taken = {p.id for p in self.list_projects(org)}
            project = Project(_slug_from_name(clean, taken), org, clean, member, _now(),
                              description=(description or "").strip())
            doc = self._read_raw()
            doc.setdefault("projects", []).append(project.to_json())
            self._write(doc)
        return project

    def update(self, project: Project, *, name: str | None = None, description: str | None = None,
               harness_ids: list[str] | None = None, environment_ids: list[str] | None = None,
               workspace_ids: list[str] | None = None) -> Project:
        with _LOCK:
            if name is not None and name.strip():
                project.name = name.strip()
            if description is not None:
                project.description = description.strip()
            if harness_ids is not None:
                project.harness_ids = [str(x) for x in harness_ids]
            if environment_ids is not None:
                project.environment_ids = [str(x) for x in environment_ids]
            if workspace_ids is not None:
                project.workspace_ids = [str(x) for x in workspace_ids]
            project.updated_at = _now()
            self._replace(project)
        return project

    def delete(self, project: Project) -> None:
        with _LOCK:
            doc = self._read_raw()
            doc["projects"] = [r for r in doc.get("projects", [])
                               if not (isinstance(r, dict)
                                       and canonical_project_id(r.get("id")) == project.id)]
            self._write(doc)

    def _replace(self, project: Project) -> None:
        doc = self._read_raw()
        rows = doc.get("projects", [])
        for i, row in enumerate(rows):
            if isinstance(row, dict) and canonical_project_id(row.get("id")) == project.id:
                rows[i] = project.to_json()
                break
        else:
            # Never happened through the public API, but writing the row is the safe direction:
            # a lost edit is worse than a resurrected project.
            rows.append(project.to_json())
        doc["projects"] = rows
        self._write(doc)


# ---------------------------------------------------------------------------------------------
# Activity (Contract 30)
#
# A product event trail. Append-only, because an event that can be edited is not evidence of
# anything. Capped per file so a long-lived instance cannot fill its data volume from one chatty
# automation loop.
# ---------------------------------------------------------------------------------------------

_ACTIVITY_CAP = 2000


class ActivityStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or _events_path()

    def _read_raw(self) -> list[dict]:
        try:
            doc = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if isinstance(doc, dict):
            rows = doc.get("events")
        else:
            rows = doc
        return [r for r in (rows or []) if isinstance(r, dict)] if isinstance(rows, list) else []

    def _write(self, rows: list[dict]) -> None:
        with _LOCK:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(self._path.suffix + ".tmp")
            tmp.write_text(json.dumps({"events": rows[-_ACTIVITY_CAP:]}, indent=2), encoding="utf-8")
            os.replace(tmp, self._path)

    def record(self, *, kind: str, actor: str, org: str = DEFAULT_ORG, summary: str = "",
               subject: str = "", project_id: str = "") -> dict | None:
        """Write one product event.

        Returns the stored event, or None when the event is not well formed. Silently dropping a
        malformed event is the right direction: an activity feed is a report, and a bad event must
        never fail the mutation that produced it. The write is deliberately best-effort --
        a user renaming a project must succeed even if the feed is unwritable.
        """
        if not kind or not actor:
            return None
        event = {
            "id": f"ev_{_now()}_{abs(hash((kind, actor, subject, project_id, _now()))) % 100000}",
            "kind": kind,
            "actor": _identity.canonical_member(actor),
            "org": org,
            "summary": (summary or "").strip()[:280],
            "subject": str(subject or ""),
            "projectId": canonical_project_id(project_id) if project_id else "",
            "at": _now(),
        }
        with _LOCK:
            rows = self._read_raw()
            rows.append(event)
            self._write(rows)
        return event

    def recent(self, user, org: str | None = None, *, project_id: str = "",
               limit: int = EV_ACTIVITY_LIMIT_DEFAULT) -> list[dict]:
        """This user's activity: their own actions, plus events on projects they can open.

        A feed that showed every user's actions would be a cross-user leak wearing a product
        surface, so visibility is resolved with the same project predicate as everywhere else --
        an event about a foreign project is omitted entirely rather than shown without its project.
        """
        try:
            cap = max(1, min(int(limit), EV_ACTIVITY_LIMIT_MAX))
        except (TypeError, ValueError):
            cap = EV_ACTIVITY_LIMIT_DEFAULT
        uid = getattr(user, "id", "") if user is not None else ""
        projects = ProjectStore().visible_to(user, org) if user is not None else []
        mine = {p.id for p in projects}
        out: list[dict] = []
        for row in reversed(self._read_raw()):
            if org is not None and str(row.get("org") or "") != org:
                continue
            actor = str(row.get("actor") or "")
            pid = canonical_project_id(row.get("projectId")) if row.get("projectId") else ""
            if pid:
                if pid not in mine:
                    continue
            elif uid and actor != uid and not _users.can_administer(user):
                # An event with no project is a personal event, so it belongs to its actor.
                continue
            out.append(row)
            if len(out) >= cap:
                break
        return out

    def for_project(self, user, project: Project, *, limit: int = EV_ACTIVITY_LIMIT_DEFAULT) -> list[dict]:
        return self.recent(user, project.org, project_id=project.id, limit=limit)
