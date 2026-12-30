/** The order of the apps on the Phone tab. A phone shows only a few rows, so the top ones matter most. */
export function forPhone<T extends { name: string; online: boolean }>(rows: T[], rank: (r: T) => number): T[] {
  const group = (r: T) => (r.online ? rank(r) : 0);  // an offline row's last state can't be trusted
  return [...rows].sort((a, b) => group(a) - group(b) || a.name.localeCompare(b.name));
}
