/**
 * Small, pure state helpers for Project resource associations.
 *
 * The picker receives only server-scoped resources. Existing references absent
 * from that list must be retained: dropping them during an unrelated edit would
 * turn a visibility boundary into a destructive browser-side filter.
 */
export function toggleResourceId(ids: readonly string[], id: string, checked: boolean): string[] {
  const clean = Array.from(new Set(ids.filter(Boolean)));
  if (checked) return clean.includes(id) ? clean : [...clean, id];
  return clean.filter((candidate) => candidate !== id);
}

export function unavailableResourceIds(ids: readonly string[], visibleIds: readonly string[]): string[] {
  const visible = new Set(visibleIds);
  return Array.from(new Set(ids.filter((id) => id && !visible.has(id))));
}
