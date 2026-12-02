"""A04 service registry foundation.

This registry names and authorizes external capabilities without owning their internals.  It
stores no credential material and deliberately performs no network I/O: service invocation,
health probes, usage collection and retry policy belong to later A04/A03 boundaries.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path


SCHEMA_VERSION = 1
CAPABILITIES = frozenset({"web_research", "browser", "inference", "isolated_workspace", "knowledge_retrieval"})
RESOURCE_MODES = frozenset({"managed", "customer_owned", "hybrid"})
BINDING_STATES = frozenset({"draft", "enabled", "disabled", "unknown"})
FIRECRAWL_DIRECT_ENDPOINT = "https://browser.scopefs.com"


class ServiceError(ValueError):
    pass


class ServiceNotFound(ServiceError):
    pass


def _now() -> int: return int(time.time())
def _clean(value: object, field: str, limit: int = 240, required: bool = True) -> str:
    out = str(value or "").strip()
    if required and not out: raise ServiceError(f"{field} is required")
    if len(out) > limit: raise ServiceError(f"{field} is too long")
    return out
def _choice(value: object, field: str, allowed: frozenset[str]) -> str:
    out = _clean(value, field)
    if out not in allowed: raise ServiceError(f"unknown {field}: {out}")
    return out
def _load(value: str) -> dict:
    try: return json.loads(value)
    except (TypeError, ValueError): return {}
def default_path() -> Path:
    return Path((os.environ.get("HR_WORKPLANE_SERVICES_STORE") or "/data/workplane-services.db").strip())


@dataclass(frozen=True)
class ServiceInstance:
    id: str; provider: str; name: str; capability: str; endpoint: str; interface_version: str; created_at: int
    def to_json(self) -> dict: return self.__dict__.copy()


class ServiceStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_path(); self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con: self._migrate(con)
    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None); con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL"); con.execute("PRAGMA foreign_keys=ON"); con.execute("PRAGMA busy_timeout=30000")
        return con
    def _migrate(self, con: sqlite3.Connection) -> None:
        version = int(con.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION: raise ServiceError("service store was created by a newer Workplane version")
        if version == 0:
            con.executescript("""
              CREATE TABLE service_instances (id TEXT PRIMARY KEY, provider TEXT NOT NULL, name TEXT NOT NULL,
                capability TEXT NOT NULL, endpoint TEXT NOT NULL, interface_version TEXT NOT NULL, created_at INTEGER NOT NULL);
              CREATE TABLE service_bindings (id TEXT PRIMARY KEY, org TEXT NOT NULL, workspace_id TEXT NOT NULL,
                owner_id TEXT NOT NULL, capability TEXT NOT NULL, service_id TEXT NOT NULL REFERENCES service_instances(id),
                resource_mode TEXT NOT NULL, state TEXT NOT NULL, credential_ref TEXT NOT NULL, policy_json TEXT NOT NULL,
                created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
              CREATE INDEX binding_scope ON service_bindings(org, workspace_id, capability);
            """)
            con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    def register_instance(self, *, provider: str, name: str, capability: str, endpoint: str,
                          interface_version: str = "v1") -> ServiceInstance:
        item = ServiceInstance(f"svc_{uuid.uuid4().hex}", _clean(provider, "provider"), _clean(name, "name"),
            _choice(capability, "capability", CAPABILITIES), _clean(endpoint, "endpoint", 2000),
            _clean(interface_version, "interface version"), _now())
        with self._connect() as con: con.execute("INSERT INTO service_instances VALUES (?,?,?,?,?,?,?)", tuple(item.__dict__.values()))
        return item
    def instance(self, service_id: str) -> ServiceInstance:
        with self._connect() as con: row = con.execute("SELECT * FROM service_instances WHERE id=?", (service_id,)).fetchone()
        if row is None: raise ServiceNotFound(service_id)
        return ServiceInstance(**dict(row))
    def bind(self, *, org: str, workspace_id: str, owner_id: str, capability: str, service_id: str,
             resource_mode: str, credential_ref: str = "", policy: dict | None = None) -> dict:
        instance = self.instance(service_id); cap = _choice(capability, "capability", CAPABILITIES)
        if instance.capability != cap: raise ServiceError("binding capability does not match the service instance")
        # References name a secret held elsewhere; plaintext credentials are rejected by shape.
        ref = _clean(credential_ref, "credential reference", required=False)
        if ref and not ref.startswith("secret:"): raise ServiceError("credential reference must name external secure storage")
        now = _now(); item = {"id": f"sbind_{uuid.uuid4().hex}", "org": _clean(org, "organization"),
          "workspace_id": _clean(workspace_id, "workspace"), "owner_id": _clean(owner_id, "owner"), "capability": cap,
          "service_id": service_id, "resource_mode": _choice(resource_mode, "resource mode", RESOURCE_MODES),
          "state": "draft", "credential_ref": ref, "policy": policy or {}, "created_at": now, "updated_at": now}
        with self._connect() as con:
            con.execute("INSERT INTO service_bindings VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (item["id"], item["org"], item["workspace_id"], item["owner_id"], item["capability"], item["service_id"], item["resource_mode"], item["state"], item["credential_ref"], json.dumps(item["policy"], sort_keys=True), now, now))
        return item
    def bindings(self, *, org: str, workspace_id: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM service_bindings WHERE org=?", [org]
        if workspace_id: sql += " AND workspace_id=?"; args.append(workspace_id)
        with self._connect() as con: rows = con.execute(sql + " ORDER BY created_at DESC", args).fetchall()
        return [{**dict(r), "policy": _load(r["policy_json"])} for r in rows]


def firecrawl_direct_spec() -> dict:
    """Configuration contract only; it never probes the owner-reported deployment."""
    return {"provider": "firecrawl", "capability": "web_research", "endpoint": os.environ.get("HR_FIRECRAWL_URL", FIRECRAWL_DIRECT_ENDPOINT), "interface_version": "v1", "credential_reference": "secret:firecrawl", "status": "unverified", "live_calls": False}
