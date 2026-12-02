'use client';
/**
 * What the signed-in user may do at the INSTANCE level.
 *
 * This hook queries the gateway for the caller's instance-wide permissions, which is needed
 * for surfaces like QoS Dashboard, Capacity Planning, and Budget Management that are not
 * tied to a specific resource.
 *
 * Why this exists: the harnesses page needs to check `view_sys_agents`, `clone_agents`, etc.
 * which are instance-level capabilities. Rather than each page fetching this independently,
 * this hook provides a single source of truth.
 *
 * Fails CLOSED: permissions stays null until the gateway answers, and a null answer hides
 * gated controls rather than showing them to someone who should not have them.
 */
import { useEffect, useState } from 'react';
import { myPermissions, allows, labelFor, type MyPermissions } from '@/lib/workplane-permissions';

export type InstancePermissions = {
  /** The gateway's resolved answer, or null while unanswered or on failure. */
  permissions: MyPermissions | null;
  /** True once the gateway has answered, successfully or not. */
  answered: boolean;
  /** Whether this person has the administrator role. */
  isAdministrator: boolean;
  /** Check if the caller may `capability`. */
  may: (capability: string) => boolean;
  /** The catalog's own label for a capability. */
  label: (capability: string) => string;
};

/**
 * Resolve instance-level permissions for the signed-in user.
 *
 * Uses kind='instance' with empty resourceId to ask about the instance itself.
 */
export function useInstancePermissions(): InstancePermissions {
  const [permissions, setPermissions] = useState<MyPermissions | null>(null);
  const [answered, setAnswered] = useState(false);

  useEffect(() => {
    let live = true;
    setPermissions(null);
    setAnswered(false);
    
    // Ask about instance-level permissions
    myPermissions({ kind: 'instance', resourceId: '', owner: '' })
      .then((mine) => {
        if (!live) return;
        setPermissions(mine);
        setAnswered(true);
      })
      .catch(() => {
        // Treat failure as "no permissions" - fail closed
        if (!live) return;
        setPermissions(null);
        setAnswered(true);
      });
    
    return () => { live = false; };
  }, []);

  const isAdministrator = answered && !!permissions?.administrator;

  return {
    permissions,
    answered,
    isAdministrator,
    may: (capability: string) => allows(permissions, capability),
    label: (capability: string) => labelFor(permissions, capability),
  };
}
