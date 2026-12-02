// Pure view helpers shared by /admin/groups (the list) and /admin/groups/[name] (the detail).
//
// WHY A SHARED MODULE, AND WHY THAT MATTERS. The module label reads `Engineering (3/8)` and the
// count beside it reads `3`. Both are computed from the same two numbers. When those computations
// lived in one page they could not disagree, because there was only one copy. Splitting the
// surface into two routes means two components each holding their own copy — and the first
// defect that introduces is a trigger label saying `3` above a list showing `3/8`. So the
// arithmetic lives here once and both routes import it.
//
// Nothing in this module touches the network or React state: it is all sorting and formatting, so
// it stays testable without a browser and cannot introduce a hook-order failure of its own.

// §4/§18 — ONE alphabetical sort, applied everywhere groups are rendered: the group list, both
// transfer columns, and the inspection sections. Defined once because the contract makes the
// ordering universal, and a helper that exists but is not called at a site is exactly how
// "alphabetical everywhere" quietly stops being true.
//
// Case-insensitive, because two groups differing only in case are indistinguishable to an operator
// reading a list, and the gateway's uniqueness rule is on the name as written.
export const byName = (xs: readonly string[]): string[] => [...xs].sort((a, b) =>
  a.localeCompare(b, undefined, { sensitivity: 'base' }));

/** Sort AND drop repeats. Membership rows are one row PER GROUP, so a person in four groups
 *  arrives four times; rendering that list as `<option key={u}>` gives React duplicate keys, which
 *  silently drops and duplicates rows. Group names are unique in the gateway, but user ids reach
 *  these routes through group membership, so only the user list needs this. */
export const uniqueNames = (xs: readonly string[]): string[] => byName([...new Set(xs)]);

/** §6 — an identity mark derived ONLY from the address already on screen. No avatar exists in the
 *  data and none is invented. Falls back to a neutral dot, because initials for nobody would be a
 *  fact the product does not have. */
export function initialsOf(subject: string): string {
  const local = subject.split('@')[0]?.trim() ?? '';
  if (!local) return '·';
  const parts = local.split(/[._-]+/).filter(Boolean);
  const letters = (parts.length > 1 ? [parts[0], parts[1]] : [parts[0] ?? ''])
    .map((p) => p[0] ?? '')
    .join('')
    .toUpperCase();
  return letters || '·';
}

/** §10 — a module's label carries how many of ITS permissions this group enables: `n` while it is
 *  partial, and `n/total` once every one is on, so "3 of 8" and "all 8" can never be mistaken for
 *  the same state.
 *
 *  Used by BOTH the trigger and every option, because the trigger and the list it opens are read as
 *  one control: if they disagreed, an operator would see `3` in the closed label and `3/8` in the
 *  open list and have no way to tell which is current. */
export function moduleLabel(module: string, on: number, total: number): string {
  return `${module} (${total && on === total ? `${on}/${total}` : on})`;
}

/**
 * The module list, in the CATALOG's order — with anything the capabilities mention but
 * `catalog.modules` omits APPENDED rather than dropped.
 *
 * The gateway asserts every catalogued capability has a module, so on a current gateway this is the
 * catalog's list verbatim and the appended entries are always empty. It exists because the FAILURE
 * DIRECTION matters: an older or partially-updated gateway could send a capability whose module is
 * not in the list, and a capability that cannot be reached in the editor is a permission an
 * administrator cannot grant or revoke at all. Collecting it under an invented category name would
 * be worse than using its real one, so its real module is used — and §13's no-invented-taxonomy
 * rule still holds, because nothing here is fabricated.
 */
export function moduleListFor(
  catalogModules: readonly string[],
  caps: readonly { module?: string }[],
): string[] {
  const order = [...catalogModules];
  const extra: string[] = [];
  for (const c of caps) {
    if (c.module && !order.includes(c.module) && !extra.includes(c.module)) extra.push(c.module);
  }
  return extra.length ? [...order, ...extra] : order;
}

/** The capabilities of each module, in the CATALOG's order. §12 forbids alphabetizing them: the
 *  catalog is the order, because it is the order the gateway presents the instance's permissions
 *  in. A `filter` over `caps` preserves that order, so nothing here sorts. */
export function capsByModuleFor<T extends { module?: string }>(
  moduleList: readonly string[],
  caps: readonly T[],
): Record<string, T[]> {
  const out: Record<string, T[]> = {};
  for (const m of moduleList) out[m] = caps.filter((c) => c.module === m);
  return out;
}