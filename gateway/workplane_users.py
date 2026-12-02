"""workplane_users — multi-user identity, roles and authorization for Workplane.

Contract §24 (clear authenticated user identity), §25 (product-level users),
§26 (organizations/teams), §27 (permissions), §28 (permission model), §29
(resource ownership), §57 (no security by UI hiding), §58 (no accidental
cross-user visibility).

Why this exists. Upstream's self-hosted gate has exactly one credential pair:
HR_AUTH_USER / HR_AUTH_PASSWORD, with a session cookie that is an HMAC over
those credentials. There is no user table, no user id, and no way to be two
people on one box. That is a sound answer for a machine only its owner can
reach, and upstream says so — but it means a member filter is a tautology: every
request presents the same member value, so a filter excludes nobody.

Multi-user is confirmed as a Workplane requirement, so identity comes first and
scoping follows. This module is that identity layer.

Design constraints, and where each comes from:

- **§26 forbids speculative multi-tenancy.** One flat user list with an org field,
  not orgs/teams/permissions/inheritance as separate tables. The smallest model
  that provides the required behaviour.
- **§28 forbids speculative enterprise IAM.** Three roles — user, manager,
  administrator — with an explicit permission list per action. Not a generic
  RBAC framework, not policy composition, no wildcards.
- **§57: hiding a button is not authorization.** `can()` here is the server-side
  half. A UI that hides an action must call the same predicate; neither alone is
  sufficient and the docstrings say so.
- **§25: do not duplicate existing user/account state without a concrete
  reason.** The single existing credential store stays authoritative for the
  operator's own account. This store adds users; it does not re-implement it.

Stdlib only. This is imported by the gateway and by its tests, and must not drag
a dependency tree into either.

UHP note (Contract §34): nothing here touches UHP. Authorization is an
application-layer concern applied to existing records.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

# ── roles ────────────────────────────────────────────────────────────────────
# §28: the minimum that covers the product. Ordered by capability so a single
# integer comparison answers "at least manager" without a role table lookup.
ROLE_USER = "user"
ROLE_MANAGER = "manager"
ROLE_ADMIN = "administrator"

ROLE_RANK = {ROLE_USER: 0, ROLE_MANAGER: 1, ROLE_ADMIN: 2}
ROLES = tuple(ROLE_RANK)

#: The role given to a user created without one. §28's least privilege.
DEFAULT_ROLE = ROLE_USER

# ── permissions ─────────────────────────────────────────────────────────────
# §27's five questions, made explicit and enumerable so a caller cannot ask a
# permission this model has no answer for — an unknown action is denied rather
# than guessed at.
PERM_VIEW = "view"
PERM_RUN = "run"
PERM_EDIT = "edit"
PERM_DELETE = "delete"
PERM_ADMIN = "administer"

#: What each role may do. Deny is the default: a permission absent from a role's
#: set is not granted, so adding an action here cannot silently widen anyone's
#: access.
#: What each role may do — the CAPABILITY, which is the question "is this kind of
#: action something this role is allowed to perform at all". Whether they may perform it
#: ON THIS RESOURCE is `can()`'s second question, and for view/run it is ownership.
#:
#: §28 asked for the minimum that covers the product, and §29 asked for ownership
#: semantics on every resource. Reading them together: a role says what a person can
#: DO, ownership says to WHOM. Giving `user` the `view` capability is not a statement
#: that a user can read everyone's harnesses.
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    ROLE_USER: frozenset({PERM_VIEW, PERM_RUN, PERM_EDIT}),
    ROLE_MANAGER: frozenset({PERM_VIEW, PERM_RUN, PERM_EDIT}),
    ROLE_ADMIN: frozenset({PERM_VIEW, PERM_RUN, PERM_EDIT, PERM_DELETE, PERM_ADMIN}),
}

#: The one share that is deliberate rather than derived: a resource explicitly marked
#: org-wide is readable and runnable by everyone in the org, which is how a team shares
#: a harness without copying it. §58 requires that one user cannot reach another's
#: resources *accidentally*; an explicit share is not an accident.
SHARED = "__shared__"

ALL_PERMISSIONS = frozenset({PERM_VIEW, PERM_RUN, PERM_EDIT, PERM_DELETE, PERM_ADMIN})

#: The organization every local resource belongs to. Upstream already scopes
#: every record by org (LOCAL_ORG = "local" in the console); this module adopts
#: that value rather than inventing a tenancy model. §26.
DEFAULT_ORG = os.environ.get("HR_WORKPLANE_ORG", "local")

# Hard ceiling on a user type-ahead, independent of what the caller asks for.
MAX_SEARCH_RESULTS = 50


def _store_path() -> Path:
    """The user store lives on the data volume, beside the operator credential file.

    Same reasoning as upstream's credential store: a user list that does not
    survive `docker rm` is not a user list.
    """
    return Path(os.environ.get("HR_USERS_STORE", "/data/workplane-users.json"))


# ── hashing ──────────────────────────────────────────────────────────────────
# scrypt, matching the operator credential store's choice so there is one hash
# convention in the product rather than two. N=16384, r=8, p=1.
_SCRYPT_N = 16384


def hash_password(password: str, salt: str) -> str:
    """scrypt, hex encoded. Deterministic given the salt, so it is comparable."""
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=_SCRYPT_N,
        r=8,
        p=1,
        dklen=32,
    )
    return dk.hex()


def verify_password(password: str, salt: str, expected_hash: str) -> bool:
    """Constant-time password check. Never compares plaintext."""
    try:
        want = bytes.fromhex(expected_hash)
    except ValueError:
        return False
    got = bytes.fromhex(hash_password(password, salt))
    return hmac.compare_digest(want, got)


def new_salt() -> str:
    return secrets.token_hex(16)


# ── identity ─────────────────────────────────────────────────────────────────
def canonical_user_id(raw: str | None) -> str:
    """A user's stable id.

    Lowercased and whitespace-trimmed, because sign-in is case-insensitive for
    humans but must resolve to one id — the same failure mode as the non-canonical
    member identity upstream removed a filter over. A local part or address that
    merely *contains* the domain is untouched.
    """
    return (raw or "").strip().lower()


def _now() -> int:
    return int(time.time())


class User:
    """One account. Deliberately a plain record: no ORM, no inheritance."""

    __slots__ = ("id", "org", "role", "salt", "password_hash", "created_at", "disabled_at", "display_name")

    def __init__(self, user_id: str, org: str, role: str, salt: str, password_hash: str,
                 created_at: int, display_name: str = "",
                 disabled_at: int | None = None) -> None:
        self.id = user_id
        self.org = org
        self.role = role if role in ROLE_RANK else DEFAULT_ROLE
        self.salt = salt
        self.password_hash = password_hash
        self.created_at = created_at
        self.display_name = display_name or user_id
        self.disabled_at = disabled_at

    @property
    def active(self) -> bool:
        """A disabled account exists but cannot authenticate.

        Disabling rather than deleting is deliberate: a disabled user's id must
        keep resolving, or their existing resource ownership becomes unowned and
        §29's ownership questions get a worse answer than before.
        """
        return self.disabled_at is None

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "org": self.org,
            "role": self.role,
            "displayName": self.display_name,
            "createdAt": self.created_at,
            "disabledAt": self.disabled_at,
        }

    @classmethod
    def from_json(cls, doc: dict) -> "User | None":
        user_id = canonical_user_id(doc.get("id"))
        if not user_id:
            return None
        salt, digest = doc.get("salt"), doc.get("passwordHash")
        if not isinstance(salt, str) or not isinstance(digest, str):
            return None
        return cls(
            user_id=user_id,
            org=str(doc.get("org") or DEFAULT_ORG),
            role=str(doc.get("role") or DEFAULT_ROLE),
            salt=salt,
            password_hash=digest,
            created_at=int(doc.get("createdAt") or 0),
            display_name=str(doc.get("displayName") or ""),
            disabled_at=doc.get("disabledAt"),
        )


# ── the store ────────────────────────────────────────────────────────────────
class UserStore:
    """The user list, on the data volume.

    Reads are re-read from disk on every call rather than cached. This process
    is stateless by design — upstream's own premise, "this service is
    replaceable" — and a cached list would let a second replica serve a user a
    third replica has already disabled.
    """

    def __init__(self, path: Path | str | None = None) -> None:
        self._path = Path(path) if path is not None else _store_path()

    # -- persistence

    def _read_raw(self) -> dict:
        try:
            doc = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Absent is the normal case (no users created yet). Unreadable or
            # corrupt behaves the same rather than locking the operator out.
            return {"users": []}
        if not isinstance(doc, dict) or not isinstance(doc.get("users"), list):
            return {"users": []}
        return doc

    def _write(self, doc: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # Write-then-rename on the same filesystem so the swap is atomic. A
        # truncated user file must not read as "no users" and silently drop
        # every account on the instance.
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o600)  # the file holds password hashes
        os.replace(tmp, self._path)

    # -- reads

    def list_users(self) -> list[User]:
        out: list[User] = []
        for row in self._read_raw().get("users", []):
            if isinstance(row, dict):
                user = User.from_json(row)
                if user is not None:
                    out.append(user)
        out.sort(key=lambda u: (u.created_at, u.id))
        return out

    def get(self, user_id: str) -> User | None:
        wanted = canonical_user_id(user_id)
        if not wanted:
            return None
        for user in self.list_users():
            if user.id == wanted:
                return user
        return None

    def search(self, query: str, *, org: str | None = None,
               limit: int = 20) -> list[User]:
        """Accounts matching a query, inside one org.

        Three properties this has to have, each a consequence of what it is for:

        - ORG-SCOPED. `list_users()` is every account on the volume; a multi-org deployment
          would hand the whole directory to anyone who can type a letter. The org is passed in
          by the caller rather than read from the query, so the boundary cannot be widened by
          a parameter. When the caller does not say which org, that caller is a no-claim
          service caller and gets the single-org volume -- the same answer `list_users()` gives.
        - SUBSTRING, not prefix, over BOTH the id and the display name. An operator looking
          for a person does not know which spelling their account was created with.
        - RETURNS `User` OBJECTS, NOT DICTS. `to_json()` already excludes the salt and the
          hash, and a field added to `User` later is therefore invisible to a caller until
          someone explicitly serialises it. Handing out dicts would make every future field an
          accidental API-surface change.

        Disabled accounts ARE returned. Removing someone from the instance is not erasing
        them, and a search that hid them would make an existing grant naming a disabled person
        impossible to find or repair.
        """
        needle = str(query or "").strip().lower()
        if not needle:
            return []
        # The ceiling is the server's, not the caller's: this is a type-ahead, and
        # `?limit=100000` is a request to be handed the whole org.
        cap = max(1, min(int(limit or 20), MAX_SEARCH_RESULTS))
        scoped = self.list_users() if org is None else [u for u in self.list_users()
                                                       if u.org == org]
        hits = [u for u in scoped
                if needle in u.id.lower() or needle in (u.display_name or "").lower()]
        # Sorted by id, not by match quality: the caller wants a stable, scannable list, and a
        # relevance ranking over two fields is an ordering nobody asked for.
        hits.sort(key=lambda u: u.id)
        return hits[:cap]

    def count(self) -> int:
        return len(self.list_users())

    def _seed_administrator(self, user_id: str) -> None:
        """Give a new or promoted administrator the `administrators` group.

        This is the bootstrap that makes bounded administrators safe. Without it,
        `role == administrator` would confer nothing and "create an administrator" would
        hand you someone who cannot reach the permissions workspace at all -- and since the
        lockout guard refuses to strand the instance, an instance whose administrators were
        all bounded with no group behind them would have no way back in through the product.

        Deliberately a GROUP, not a set of capabilities written into the grant row: it is
        then visible, removable and re-grantable in the same UI as every other bundle, and
        it does not become a second source of truth for "is this person an administrator"
        that could disagree with `role`.

        Failure is swallowed on purpose. A user store that cannot write a grant must still
        be able to create an account -- refusing to create an administrator because the
        grant store is momentarily unwritable would be a worse outage than the one this
        prevents, and the promotion can be repeated.

        The import is deferred because `workplane_grants` imports THIS module; a
        module-level import would be circular.
        """
        if not user_id:
            return
        try:
            import workplane_grants as _grants
            _grants._default_store().grant_instance(user_id,
                                                   groups=["administrators"])
        except Exception:
            pass

    def admins(self) -> list[User]:
        """Every active administrator. The bootstrap path (§3) uses this."""
        return [u for u in self.list_users() if u.active and u.role == ROLE_ADMIN]

    # -- writes

    def create(self, user_id: str, password: str, role: str = DEFAULT_ROLE,
               display_name: str = "", org: str = DEFAULT_ORG) -> tuple[User | None, str]:
        """Create a user. Returns (user, "") or (None, reason).

        Reason is a plain string rather than an exception because every failure
        here is an expected outcome of an admin's action, not a bug.
        """
        uid = canonical_user_id(user_id)
        if not uid:
            return None, "a user id is required"
        if len(uid) > 254 or any(c.isspace() for c in uid):
            return None, "a user id may not contain whitespace and must be under 255 characters"
        if role not in ROLE_RANK:
            return None, f"unknown role: {role!r} (expected one of {', '.join(ROLES)})"
        if not password:
            return None, "a password is required"
        if self.get(uid) is not None:
            return None, f"user {uid!r} already exists"

        salt = new_salt()
        user = User(
            user_id=uid, org=org, role=role, salt=salt,
            password_hash=hash_password(password, salt), created_at=_now(),
            display_name=display_name,
        )
        doc = self._read_raw()
        doc.setdefault("users", []).append({
            "id": user.id, "org": user.org, "role": user.role, "salt": user.salt,
            "passwordHash": user.password_hash, "createdAt": user.created_at,
            "displayName": user.display_name, "disabledAt": None,
        })
        self._write(doc)
        # AFTER the write: seeding before the account exists would fail to resolve the user.
        if user.role == ROLE_ADMIN:
            self._seed_administrator(uid)
        return user, ""

    def set_role(self, user_id: str, role: str) -> tuple[bool, str]:
        if role not in ROLE_RANK:
            return False, f"unknown role: {role!r}"
        user = self.get(user_id)
        if user is None:
            return False, f"no such user: {canonical_user_id(user_id)!r}"
        if user.role == ROLE_ADMIN and role != ROLE_ADMIN and len(self.admins()) <= 1:
            # §28's minimum model still has to be able to administer itself. An
            # instance with no administrator cannot add one, which is a lockout.
            return False, "cannot demote the last administrator"
        doc = self._read_raw()
        for row in doc.get("users", []):
            if isinstance(row, dict) and canonical_user_id(row.get("id")) == user.id:
                row["role"] = role
        self._write(doc)
        # Promotion seeds too. It has to: an instance whose administrator was demoted for
        # being demoted would otherwise have no path back to a working one, because
        # creating a fresh account is the only route left and nobody thinks to.
        if role == ROLE_ADMIN and user.role != ROLE_ADMIN:
            self._seed_administrator(user.id)
        return True, ""

    def set_disabled(self, user_id: str, disabled: bool) -> tuple[bool, str]:
        user = self.get(user_id)
        if user is None:
            return False, f"no such user: {canonical_user_id(user_id)!r}"
        if disabled and user.role == ROLE_ADMIN and len(self.admins()) <= 1:
            return False, "cannot disable the last administrator"
        doc = self._read_raw()
        for row in doc.get("users", []):
            if isinstance(row, dict) and canonical_user_id(row.get("id")) == user.id:
                row["disabledAt"] = _now() if disabled else None
        self._write(doc)
        return True, ""

    def set_password(self, user_id: str, password: str) -> tuple[bool, str]:
        if not password:
            return False, "a password is required"
        user = self.get(user_id)
        if user is None:
            return False, f"no such user: {canonical_user_id(user_id)!r}"
        salt = new_salt()
        doc = self._read_raw()
        for row in doc.get("users", []):
            if isinstance(row, dict) and canonical_user_id(row.get("id")) == user.id:
                row["salt"] = salt
                row["passwordHash"] = hash_password(password, salt)
        self._write(doc)
        return True, ""

    def delete(self, user_id: str) -> tuple[bool, str]:
        """Remove a user. Refuses the last administrator, same reason as demotion."""
        user = self.get(user_id)
        if user is None:
            return False, f"no such user: {canonical_user_id(user_id)!r}"
        if user.role == ROLE_ADMIN and len(self.admins()) <= 1:
            return False, "cannot delete the last administrator"
        doc = self._read_raw()
        doc["users"] = [
            r for r in doc.get("users", [])
            if not (isinstance(r, dict) and canonical_user_id(r.get("id")) == user.id)
        ]
        self._write(doc)
        return True, ""

    # -- authentication

    def authenticate(self, user_id: str, password: str) -> User | None:
        """Return the user on success, None on any failure.

        Deliberately uniform: an unknown id, a wrong password and a disabled
        account are all `None`. Distinguishing them only helps someone who does
        not already know the answer.
        """
        user = self.get(user_id)
        if user is None or not user.active:
            # Hash anyway. An unknown id must not answer measurably faster than a
            # known one, or the response time enumerates accounts.
            verify_password(password, new_salt(), "00" * 32)
            return None
        return user if verify_password(password, user.salt, user.password_hash) else None


# ── authorization ────────────────────────────────────────────────────────────
def permissions_for(role: str) -> frozenset[str]:
    """The permission set for a role. Unknown role gets the least, not the most."""
    return ROLE_PERMISSIONS.get(role, ROLE_PERMISSIONS[DEFAULT_ROLE])


def has_permission(role: str, permission: str) -> bool:
    """Deny by default: an action nobody has thought about is not granted."""
    if permission not in ALL_PERMISSIONS:
        return False
    return permission in permissions_for(role)


def can(user: User | None, permission: str, *, resource_owner: str | None = None,
        shared: bool = False) -> bool:
    """May `user` do `permission` on the resource owned by `resource_owner`?

    §27 asks five questions about a resource. This answers each as TWO questions, and
    conflating them was the first draft's bug:

        capability — is this action one the role performs at all?
        scope     — on WHOSE resource?

    The scope rule, per action:

      - `administer`      : administrators only. §32.
      - `edit` / `delete` : the owner, or an administrator. §29 names both explicitly.
      - `view` / `run`    : the owner, an administrator, or anyone if the resource is
                            explicitly shared org-wide; a **manager may not** read another
                            user's harness, because §58 lists agents, sessions,
                            environments and files as things one user must not reach.
      - no owner recorded  : treated as shared. Records written before members were
                            recorded must not vanish the moment scoping is switched on,
                            and a resource nobody claims is not hiding from anyone.

    `resource_owner=None` means ownership was never established, so it is read as "no
    owner known" = shared, which grants view/run and refuses edit/delete. Refusing
    edit/delete on absent information is the §57-safe direction: the alternative is a
    filter that lets an unowned resource through to whoever asks.
    """
    if user is None or not user.active:
        return False
    if not has_permission(user.role, permission):
        return False
    if permission == PERM_ADMIN:
        # §32: administering the instance is the administrator's capability alone, and
        # only over resources, never the role table itself.
        return user.role == ROLE_ADMIN
    if user.role == ROLE_ADMIN:
        # An administrator may act on anything in the org — including a shared
        # resource. That is not ownership, and it is checked before ownership so it
        # cannot be read as such (test_the_shared_sentinel_is_not_mistaken_for_an_owner
        # pins the distinction on the non-admin side).
        return True

    # A resource's owner is recorded the way resources record identity: the engine's
    # `member.<id>` form. Normalizing it with the *user-id* rule would leave that prefix
    # in place, so an owner would never match their own record and every owned resource
    # would read as someone else's. canonical_user_id is deliberately not a substitute —
    # see test_engine_id_prefix_is_unwrapped_for_members_only.
    owner = _canonical_owner(resource_owner)
    # The sentinel means the owner field says "the org", not "nobody" — so a shared
    # resource is visible to everyone without a separate flag or a new record field.
    is_shared = shared or owner == SHARED
    is_owner = bool(owner) and not is_shared and owner == user.id

    if permission in (PERM_EDIT, PERM_DELETE):
        return is_owner

    # view / run: owned, explicitly shared with the org, or a legacy record with no
    # owner at all (which nobody is hiding, so nobody may be cut off from it).
    return is_owner or is_shared or not owner


def share_scope() -> str:
    """The sentinel an org-shared resource records as its owner.

    Stored in the same `member` field as a real id, so no upstream record shape changes —
    which matters because the resources being stamped are upstream's own vertices. A
    resource stamped with this value is visible to the whole org; anything else is
    scoped to its owner.
    """
    return SHARED


def _canonical_owner(raw: str | None) -> str:
    """Normalize a resource's recorded owner.

    Delegates to workplane_identity when it is importable, so there is exactly
    one definition of "the canonical spelling of a member" in the product. The
    import is local because this module is also loaded standalone by the tests,
    and a hard import would make the dependency circular (identity imports
    nothing; users needs identity).

    The fallback below is the same rule inlined: lowercase, trim, and unwrap a
    `member.` prefix when the remainder still looks like an address. If the two
    ever diverge, workplane_users remains correct on its own rather than
    silently authorizing the wrong owner.
    """
    # The shared sentinel is a marker, not an identity: it must survive normalization
    # unchanged or a shared resource starts looking like it belongs to a user whose id
    # happens to be `__shared__`.
    value = (raw or "").strip()
    if value == SHARED:
        return SHARED
    try:
        from workplane_identity import canonical_member  # noqa: PLC0415
        return canonical_member(value)
    except ImportError:
        value = value.lower()
        if value.startswith("member."):
            remainder = value[len("member."):]
            if "@" in remainder:
                value = remainder
        return value


def can_administer(user: User | None) -> bool:
    """The §3 admin/user separation, as one predicate so both halves agree."""
    return bool(user and user.active and user.role == ROLE_ADMIN)


def describe_user(user: User | None) -> dict:
    """What the console is allowed to know about the signed-in user.

    Never includes the salt or the hash: this is the shape a session carries and
    a client renders.
    """
    if user is None:
        return {}
    return {
        **user.to_json(),
        "permissions": sorted(permissions_for(user.role)),
        "isAdmin": can_administer(user),
    }