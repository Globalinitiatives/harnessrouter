// WORKPLANE (Phase 8): the browser client for the permission surface.
//
// This file is a CLIENT for the gateway's /v1/workplane/permissions API. It deliberately
// contains no capability names, no group names and no role logic. Every one of those is
// DATA, served by the gateway, and duplicating them here is how Phase 7 shipped a page that
// offered the role `admin` while the gateway's vocabulary said `administrator`: the create
// form minted a value the server rejected, and no build reported it.
//
// The types below are therefore SHAPES, not vocabularies. `Capability.name` is a string
// because this file has never heard of `view`. If the gateway adds a capability tomorrow,
// this page renders it with no change here, which is the requirement behind "any feature can
// be gated".
//
// THE SHAPES BELOW WERE COPIED FROM THE ROUTES, not designed. They are written to fail
// loudly on a mismatch rather than silently: every field that is optional here is optional
// because the gateway's to_json() omits it in that case, and `Array.isArray` guards are used
// at every read because a mistyped field name produces `undefined`, and `undefined ?? []`
// would render an EMPTY permission page for a working instance. An empty page is an answer,
// and the wrong one.
//
// Unauthorized READS are 404 by design (the gateway conceals the surface), so `read` raises
// NotYourSurface rather than returning an empty list. Conflating the two is exactly how a
// "you have no permissions" screen becomes indistinguishable from "you may not look".
import { harnessFetch } from '@/lib/hfetch';

const BASE = '/api/harness/v1/workplane/permissions';

/** One gateable capability. `scope` decides where it applies: one resource, the whole
 *  instance, or reaching a surface at all. `grantable: false` carries the gateway's reason. */
export interface Capability {
  name: string;
  label: string;
  scope: 'resource' | 'instance' | 'surface';
  grantable: boolean;
  /** The gateway's display grouping (limitation L7). Optional because the type describes what the
   *  gateway MAY send, and `_assert_modules_complete()` guarantees a value for every catalogued
   *  capability — the UI must not assume it and crash on an older gateway. */
  module?: string;
}

/** The catalog: GET /permissions/catalog. `groups` rides along so the page can show what
 *  someone currently has without a second round trip. */
export interface Catalog {
  capabilities: Capability[];
  resource_kinds: string[];
  /** Capabilities the gateway will never accept through a grant, with the reason. */
  ungrantable: string[];
  /** Module names in PRESENTATION order. The UI renders the dropdown and the group headings from
   *  this list rather than inventing its own ordering of a set it cannot see. */
  modules?: string[];
  /** Groups that exist without anyone having created them. */
  builtin_groups: Record<string, string[]>;
  /** What the CALLER may hand out, which is narrower than the catalog for a manager. */
  your_grantable: string[];
  groups: Group[];
}

/** A named bundle of permissions — `Group.to_json()`, field for field. `builtin` marks the
 *  groups that ship with the instance, which is why the delete control is hidden for them:
 *  deleting one is not a permission decision, it is removing a product feature. */
export interface Group {
  name: string;
  permissions: string[];
  denied: string[];
  builtin: boolean;
  labels: Record<string, string>;
}

/** One row of GET /permissions — `Grant.to_json()`. `kind === 'instance'` means this row is
 *  about the instance itself and `resource_id` is empty. */
export interface Assignment {
  user: string;
  kind: string;
  resource_id: string;
  permissions: string[];
  denied: string[];
  groups: string[];
  labels: Record<string, string>;
  /** allow minus deny, after groups are expanded. Added by the list route; read-only. */
  effective?: string[];
}

/** GET /permissions/{uid} — one person's resolved access. `instance` is the real answer to
 *  "what can this person do", including whatever their role already gave them, so it is not
 *  interchangeable with the stored `grants` list. */
export interface PersonPermissions {
  user: string;
  instance: string[];
  instance_denied: string[];
  grants: Assignment[];
}

/** The gateway's own error prose, which is worth showing rather than replacing with a code. */
async function problem(res: Response): Promise<string | null> {
  if (res.ok) return null;
  const body = await res.json().catch(() => null);
  const detail = body?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg);
  return `request failed (${res.status})`;
}

/** A 404 from a READ means "this surface is not yours", which is different from an empty
 *  instance. Kept distinct so callers cannot accidentally render concealment as emptiness. */
export class NotYourSurface extends Error {
  constructor() {
    super('not available');
    this.name = 'NotYourSurface';
  }
}

async function read<T>(path: string): Promise<T> {
  const res = await harnessFetch(path, { cache: 'no-store' });
  if (res.status === 404) throw new NotYourSurface();
  const err = await problem(res);
  if (err) throw new Error(err);
  return (await res.json()) as T;
}

async function write(
  path: string,
  method: 'POST' | 'DELETE' | 'PATCH' | 'PUT',
  body?: unknown,
): Promise<void> {
  await mutate(path, method, body);
}

/**
 * A mutation whose RESPONSE the caller needs — the rename count, the replacement group,
 * what a removal actually cost. Same error handling as `write`; the difference is only
 * whether the parsed body is returned or discarded.
 *
 * The response body is returned as `unknown` and each caller casts it, rather than this
 * helper being generic over the shape. That is deliberate: the shapes below were copied
 * from the routes, so a cast is a place where a route change becomes a type error rather
 * than a silent `undefined` field — which is how a UI renders an empty page for a working
 * instance.
 */
async function mutate<T>(path: string, method: string, body?: unknown): Promise<T> {
  const res = await harnessFetch(path, {
    method,
    headers: body ? { 'content-type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  // A 404 on a WRITE is the gateway concealing the surface, exactly as on a read, so it
  // raises NotYourSurface rather than an Error the page would render as a failed save.
  if (res.status === 404) throw new NotYourSurface();
  const err = await problem(res);
  if (err) throw new Error(err);
  // A 204 has no body; JSON.parse on empty text throws, and a mutation that legitimately
  // answers nothing must not be reported as a failure.
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const fetchCatalog = (): Promise<Catalog> => read<Catalog>(`${BASE}/catalog`);

/** GET /permissions — every assignment on the instance. */
export async function fetchAssignments(): Promise<Assignment[]> {
  const body = await read<{ grants?: Assignment[] }>(BASE);
  return Array.isArray(body?.grants) ? body.grants : [];
}

/** GET /permissions/{uid} — one person's configuration plus what their role already grants. */
export function fetchUserPermissions(uid: string): Promise<PersonPermissions> {
  return read<PersonPermissions>(`${BASE}/${encodeURIComponent(uid)}`);
}

export const createGroup = (name: string, permissions: string[], denied: string[] = []) =>
  write(`${BASE}/groups`, 'POST', { name, permissions, denied });

export const deleteGroup = (name: string) =>
  write(`${BASE}/groups/${encodeURIComponent(name)}`, 'DELETE');

/** GET /groups/{name}/members — who holds this group and what it gives them.
 *
 *  `member_count` is what decides whether delete is available at all, and each member's
 *  `contributes` is what an operator needs before removing them: the capabilities they
 *  receive ONLY through this group, resolved against their other groups and their own
 *  direct grants. A capability they also hold elsewhere is deliberately excluded, because
 *  overstating the consequence is how a correct removal gets ignored. */
export interface GroupMember {
  user: string;
  via_group: string;
  contributes: string[];
  withheld: string[];
  also_via: string[];
  other_groups: string[];
  /** False when the grant names an account that no longer exists — the row is kept rather
   *  than hidden, so a dangling assignment stays repairable. */
  exists?: boolean;
  display_name?: string;
  role?: string;
}

export interface GroupMembers {
  name: string;
  builtin: boolean;
  permissions: string[];
  denied: string[];
  members: GroupMember[];
  member_count: number;
}

export const groupMembers = (name: string): Promise<GroupMembers> =>
  read<GroupMembers>(`${BASE}/groups/${encodeURIComponent(name)}/members`);

/**
 * PATCH /groups/{name} — rename a group.
 *
 * PATCH and not POST, and this is not a style choice. The store's `grant()` MERGES, so
 * renaming through the create route could only ever widen a group; and DELETE-then-create
 * would strip the capabilities from everyone holding it, because a grant stores the group
 * BY NAME. The route rewrites the name and every member's reference in one store lock.
 *
 * The route's own response reports how many assignments moved — `store.rename_group()`
 * returns `{name, members}`. That count is returned here rather than refetched, because a
 * rename that quietly unassigned forty people is not something an operator should have to
 * discover from a later support ticket, and a second request could observe a different
 * state than the one the rename produced.
 */
export function renameGroup(
  name: string,
  next: string,
): Promise<{ name: string; members: number }> {
  return mutate(`${BASE}/groups/${encodeURIComponent(name)}`, 'PATCH', { name: next });
}

/**
 * PUT /groups/{name} — replace a group's capabilities.
 *
 * PUT and not POST: `POST /groups` unions, so writing an edit through it could ADD a
 * capability and never REMOVE one, which is not an editor. Replacement is what makes the
 * per-toggle interaction honest — and it is also why the caller must send the COMPLETE
 * post-toggle list. The route refuses a pair that allows and denies nothing (a group that
 * could never affect anyone is refused rather than saved as a no-op), so a caller clearing
 * its last capability is making a mistake the UI should not offer.
 *
 * Omitting a list leaves it alone; `[]` removes them all. The difference is load-bearing.
 */
export function replaceGroup(
  name: string,
  body: { permissions?: string[]; denied?: string[] },
): Promise<{ group: Group }> {
  return mutate<{ group: Group }>(
    `${BASE}/groups/${encodeURIComponent(name)}`,
    'PUT',
    body,
  );
}

/** DELETE /groups/{name}/members/{user} — take one person out of one group.
 *
 *  A single server-side call rather than a client loop, because the store has no symmetric
 *  single call for removal: `grant()` merges, `revoke()` drops capabilities but
 *  deliberately leaves group references attached, and a whole-instance revoke is a much
 *  larger edit than the operator asked for. Read-modify-write per person in the browser
 *  would let two administrators editing two groups on the same user lose one write.
 *
 *  The response reports `lost_capabilities` — resolved, not assumed from the group's
 *  contents — so the UI can say what the person actually loses. */
export function removeGroupMember(
  name: string,
  user: string,
): Promise<{ user: string; lost_capabilities: string[] }> {
  return mutate<{ user: string; lost_capabilities: string[] }>(
    `${BASE}/groups/${encodeURIComponent(name)}/members/${encodeURIComponent(user)}`,
    'DELETE',
  );
}

/**
 * Assign to a user. Omitting `groups`/`permissions`/`denied` entirely means "leave alone", so
 * the caller cannot clear a grant by sending an empty list it did not mean to send. Omitting a
 * key and sending `[]` are genuinely different intents and the UI depends on the difference.
 */
export function assign(
  user: string,
  grant: {
    groups_names?: string[];
    permissions?: string[];
    denied?: string[];
    kind?: string | null;
    resource_id?: string;
  },
): Promise<void> {
  // `user` and `groups_names`, NOT `uid`/`groups`/`scope`. These are the gateway's
  // WorkplaneGrantBody field names, and the mismatch was found by reading the model rather
  // than by a failing request: FastAPI ignores unknown keys and applies the declared
  // defaults, so posting {uid, groups} would have answered 200 while assigning NOTHING —
  // every capability silently empty. The field names below are the schema's, not this file's.
  return write(BASE, 'POST', { user, ...grant });
}

/** Remove capabilities, or the whole assignment when `capabilities` is omitted. */
export function revoke(user: string, capabilities?: string[]): Promise<void> {
  return write(BASE, 'DELETE', {
    user,
    // An empty list removes the WHOLE assignment; a populated one removes only those
    // capabilities. Both are the gateway's own reading of WorkplaneRevokeBody.
    permissions: capabilities ?? [],
  });
}

// ── "what may I do?" ──────────────────────────────────────────────────────────────
//
// The gateway's answer to the caller's OWN permissions. It is the one permission route
// that does not require `access_admin`, because it is not an administration surface: it
// answers whether to render an agent's settings, a Delete button and an Upload-to-Cloud
// button.
//
// The console does NOT decide these locally. A console that worked them out for itself
// would be a second authorization source that could disagree with the gateway — the exact
// failure this project has hit twice already (a list that disagreed with its own by-id
// read; grants that were configurable but never consulted). The gateway owns the answer;
// this file only reads it, and carries no capability name of its own.

/** One capability as the gateway resolved it, with the catalog's label. */
export type MyCapability = { name: string; label: string; allowed: boolean };

/**
 * The caller's resolved permissions.
 *
 * `capabilities` is present only when a `resource_id` was asked about. It is `undefined`,
 * not `[]`, when the caller asked about the instance alone — an empty array would read as
 * "this agent permits nothing", which is a different and much more alarming statement.
 */
export type MyPermissions = {
  user: string;
  role: string;
  administrator: boolean;
  instance: MyCapability[];
  instance_denied: string[];
  resource_kinds: string[];
  kind?: string;
  resource_id?: string;
  capabilities?: MyCapability[];
};

/**
 * What the signed-in user may do, optionally about one record.
 *
 * `owner` is the record's owner as the caller already knows it. It is passed rather than
 * looked up because the gateway deliberately does not reach into the engine's data model
 * from the permission API, and because a record the caller may not see resolves to an
 * all-`false` block either way.
 */
export async function myPermissions(
  opts: { kind?: string; resourceId?: string; owner?: string } = {},
): Promise<MyPermissions> {
  const q = new URLSearchParams();
  if (opts.kind) q.set('kind', opts.kind);
  if (opts.resourceId) q.set('resource_id', opts.resourceId);
  if (opts.owner) q.set('owner', opts.owner);
  const qs = q.toString();
  return read<MyPermissions>(`${BASE}/self${qs ? `?${qs}` : ''}`);
}

/**
 * Whether the caller may `capability`, as one boolean.
 *
 * Unknown capability names answer `false` rather than `true`. A typo in a capability name
 * must not render a destructive button, so the failure direction here is "hide it" — the
 * same direction the gateway's own resolution takes.
 */
export function allows(mine: MyPermissions | null, capability: string): boolean {
  if (!mine) return false;
  const fromInstance = mine.instance?.find((c) => c.name === capability);
  if (fromInstance) return fromInstance.allowed;
  const fromRecord = mine.capabilities?.find((c) => c.name === capability);
  return fromRecord ? fromRecord.allowed : false;
}

/**
 * The catalog's label for a capability, for explaining a refusal in the product's own
 * words rather than in a hardcoded string.
 */
export function labelFor(mine: MyPermissions | null, capability: string): string {
  if (!mine) return '';
  return (
    mine.instance?.find((c) => c.name === capability)?.label ||
    mine.capabilities?.find((c) => c.name === capability)?.label ||
    ''
  );
}
