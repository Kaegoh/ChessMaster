// Browser-side sorting for the small profile tables

export type SortValue = string | number | null | undefined;
export interface SortState {
  k: string;
  dir: 1 | -1;
}

// Missing values go last in either direction
export function cmpv(a: SortValue, b: SortValue, dir: 1 | -1): number {
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;
  if (typeof a === 'string' || typeof b === 'string') return String(a).localeCompare(String(b)) * dir;
  return (a < b ? -1 : a > b ? 1 : 0) * dir;
}

export function sortRows<R>(rows: R[], value: (r: R) => SortValue, dir: 1 | -1): R[] {
  // Array.sort is stable, so ties keep the order the API returned
  return [...rows].sort((a, b) => cmpv(value(a), value(b), dir));
}

// Sort value of a time control such as '180+2': base seconds, then the increment, so 60+0 comes before
// 180+0 and 1200+0 (as text, '1200+0' would sort first). Anything else ('-') has no value and goes last.
export function timeControlValue(tc: string): number | null {
  const m = /^(\d+)\+(\d+)$/.exec(tc);
  return m ? Number(m[1]) * 100000 + Number(m[2]) : null;
}

// A click on a column header: the same column flips; a new one starts high-to-low for numbers, A-Z for text
export function nextSort(cur: SortState, k: string, numeric: boolean): SortState {
  return cur.k === k ? { k, dir: cur.dir === 1 ? -1 : 1 } : { k, dir: numeric ? -1 : 1 };
}
