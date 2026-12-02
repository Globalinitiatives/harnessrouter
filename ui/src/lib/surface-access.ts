// The console's gate for an administration surface, asked as a PERMISSION and answered by the
// gateway. Phase 9 step 7.
//
// WHY THIS EXISTS, IN ONE PARAGRAPH. Until step 7 the gateway let `role == administrator` bypass
// every gate, and the console matched that by asking the role question locally. Step 7 removed the
// bypass so an administrator is bounded by their grants like anyone else — and that made the
// console's local question wrong in both directions at once. A plain user granted `access_admin`
// is served by the gateway and shown nothing here; an administrator with no grants is refused by
// the gateway and would have been shown the page here. Both are the console inventing an answer.
//
// So this module asks `/permissions/self` and reads the gateway's answer. It carries no role logic
// at all: `role` appears in the type because the gateway sends it, and nothing here reads it.
import { allows, type MyPermissions } from '@/lib/workplane-permissions';

/**
 * The capability that opens an administration surface, named in this one place.
 *
 * It is a literal because the console must ask a question even before it has the catalog, and the
 * catalog is behind the very gate being asked about — a request for it would be circular. It is
 * exported rather than inlined at each call site so that a second copy cannot drift, and the suite
 * asserts no page names the capability itself.
 *
 * `access_admin` is grantable on purpose: the ability to reach a screen is configured the same
 * way as everything else on it, which is why the catalog is served as data at all.
 */
export const SURFACE_ACCESS_CAPABILITY = 'access_admin';

/**
 * Whether this payload authorizes reaching the administration surface.
 *
 * Three states collapse to two answers, deliberately:
 *
 *   - `null` (not loaded) and `allowed: false` both answer FALSE. Admitting the un-loaded state
 *     would flash the whole permission catalog at a caller who may not see it — the reason the
 *     old page rendered nothing until the identity was known.
 *   - an `allowed: true` that the instance DENIES also answers false, because `allows()` applies
 *     the gateway's deny-last-wins and a client reading only the flag would re-grant what the
 *     server takes away.
 *   - a payload that omits the capability answers false. `allows()` fails closed on an unknown
 *     name, so a gateway that stops reporting it makes the surface disappear rather than appear
 *     for everyone.
 *
 * The explicit-deny check is defense in depth, and the gateway does not currently produce the
 * state it guards: `can_instance()` applies the instance deny list before it returns, so
 * `allowed: true` and a matching `instance_denied` cannot arrive together today. It is here because
 * this seam's whole job is "never render a control the server would refuse", and a client that
 * reads only the `allowed` flag would grant exactly what the server takes away if that ordering
 * ever changed.
 */
export function mayReachAdministrationSurface(mine: MyPermissions | null): boolean {
  if (mine?.instance_denied?.includes(SURFACE_ACCESS_CAPABILITY)) return false;
  return allows(mine, SURFACE_ACCESS_CAPABILITY);
}
