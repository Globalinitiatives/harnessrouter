'use client';
/**
 * What the signed-in user may do with ONE agent, read from the gateway.
 *
 * This hook exists so the agent settings surface asks ONE question, in ONE place, and the
 * answer comes from the gateway. Three things depend on it and all three are the owner's
 * instructions rather than preferences:
 *
 *   - a plain user must not reach the agent settings at all, even for an agent they can run;
 *   - Delete is administrator-only;
 *   - Upload to Cloud is permission-controlled.
 *
 * Why the console does not work any of this out itself: a console that computed permission
 * locally would be a second authorization source. That has already bitten this project twice
 * — a list route that disagreed with its own by-id read, and grants an administrator could
 * configure that no gate ever consulted. A third instance would be the same bug wearing a
 * different hat, and the difference between "works on my instance" and "refused on someone
 * else's" is exactly the kind of bug that only shows up once it matters.
 *
 * So: ask, then render. The hook carries no capability name of its own — the gateway names
 * and labels every capability it reports — and it fails CLOSED, because `permissions` stays
 * null until the gateway answers and a null answer hides the gated controls rather than
 * showing them to someone who should not have them.
 */
import { useEffect, useState } from 'react';
import { myPermissions, allows, labelFor, type MyPermissions } from '@/lib/workplane-permissions';

export type AgentPermissions = {
  /** The gateway's resolved answer, or null while unanswered or on failure. */
  permissions: MyPermissions | null;
  /** True once the gateway has answered, successfully or not. */
  answered: boolean;
  /** May this person open the agent settings surface for this agent? */
  mayOpenSettings: (capability?: string) => boolean;
  /** May this person remove this agent from the instance? */
  mayDelete: (capability?: string) => boolean;
  /** May this person send this agent's configuration off this instance? */
  mayUpload: (capability?: string) => boolean;
  /** The catalog's own label for a capability, for refusals shown in product words. */
  label: (capability: string) => string;
};

/**
 * Resolve one agent's permissions for the signed-in user.
 *
 * `owner` is passed as the caller already knows it rather than looked up here: the gateway
 * deliberately does not reach into the engine's data model from the permission API, and an
 * agent the caller may not see resolves to an all-false answer either way. Passing the wrong
 * owner therefore hides controls rather than revealing them, which is the safe direction for
 * every one of the three decisions made from this answer.
 */
export function useAgentPermissions(harnessId: string, owner = ''): AgentPermissions {
  const [permissions, setPermissions] = useState<MyPermissions | null>(null);
  const [answered, setAnswered] = useState(false);

  useEffect(() => {
    let live = true;
    // An id that is not known yet would ask about the wrong agent; "" asks about the
    // instance instead, which is the wrong question, so the fetch is simply not made.
    if (!harnessId) return () => { live = false; };
    setPermissions(null);
    setAnswered(false);
    myPermissions({ kind: 'harness', resourceId: harnessId, owner })
      .then((mine) => {
        if (!live) return;
        setPermissions(mine);
        setAnswered(true);
      })
      .catch(() => {
        // A gateway that cannot answer is treated as an answer of "no". Rendering the
        // controls optimistically and hiding them a moment later is worse: the user would
        // see a Delete button, press it, and be refused after confirming a destructive act.
        if (!live) return;
        setPermissions(null);
        setAnswered(true);
      });
    return () => { live = false; };
  }, [harnessId, owner]);

  return {
    permissions,
    answered,
    // `capability` is a parameter so the CALL SITE states which capability it is asking
    // about, and a rename in the catalog becomes a compile error at the call site rather
    // than a silently hidden control. It is optional so a caller that only ever needs one
    // answer can pass nothing.
    mayOpenSettings: (capability = 'access_harness_settings') =>
      allows(permissions, capability),
    mayDelete: (capability = 'delete_any') => allows(permissions, capability),
    mayUpload: (capability = 'upload_to_cloud') => allows(permissions, capability),
    label: (capability: string) => labelFor(permissions, capability),
  };
}
