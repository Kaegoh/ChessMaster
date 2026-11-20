import { useMemo, useState, type ReactNode } from 'react';
import { nextSort, sortRows, type SortState, type SortValue } from './sorting';

export interface Col<R> {
  k: string;
  label: string;
  // Width in pixels; a column without one takes the space left over
  w?: number;
  num?: boolean;
  cls?: string;
  tip?: string;
  // Sort value. A column with one is sortable in the browser.
  v?: (r: R) => SortValue;
  // Sortable by the server (the leaderboard)
  sortable?: boolean;
  h: (r: R, i: number) => ReactNode;
}

interface Props<R> {
  cols: Col<R>[];
  rows: R[];
  rowKey: (r: R, i: number) => string;
  sort?: SortState;
  onSort?: (c: Col<R>) => void;
  onRow?: (r: R) => void;
  // The table scrolls sideways inside its card below this width
  minWidth: number;
  empty?: string;
}

// Wide enough for the header text, its sort arrow and the edge padding
function width<R>(c: Col<R>, edge: boolean): number | undefined {
  if (!c.w) return undefined;
  const canSort = !!(c.v || c.sortable);
  return Math.max(c.w, Math.ceil(c.label.length * 8.2) + 14 + (canSort ? 13 : 0) + (edge ? 9 : 0));
}

// The dense table of the Players pages. Sorting is the caller's: pass the rows already in order.
export function DataTable<R>({ cols, rows, rowKey, sort, onSort, onRow, minWidth, empty = 'Nothing matches these filters.' }: Props<R>) {
  return (
    <div className="tscroll">
      <div style={{ minWidth }}>
        <table className="tbl dense">
          <thead>
            <tr>
              {cols.map((c, ci) => {
                const canSort = !!(c.v || c.sortable) && !!onSort;
                const on = canSort && sort?.k === c.k;
                return (
                  <th
                    key={c.k} title={c.tip} style={{ width: width(c, ci === 0 || ci === cols.length - 1) }}
                    className={`${c.num ? 'num ' : ''}${canSort ? 'sort ' : ''}${on ? 'on' : ''}`}
                    aria-sort={on ? (sort!.dir < 0 ? 'descending' : 'ascending') : undefined}
                    onClick={canSort ? () => onSort!(c) : undefined}
                  >
                    {c.label}{on && <span className="ar">{sort!.dir < 0 ? '▼' : '▲'}</span>}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.length ? rows.map((r, i) => (
              <tr key={rowKey(r, i)} className={onRow ? 'click' : undefined} onClick={onRow ? () => onRow(r) : undefined}>
                {cols.map((c) => <td key={c.k} className={`${c.num ? 'num ' : ''}${c.cls ?? ''}`}>{c.h(r, i)}</td>)}
              </tr>
            )) : <tr><td colSpan={cols.length} className="empty">{empty}</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// Rows sorted in the browser by the clicked column
export function useSorted<R>(cols: Col<R>[], rows: R[], initial: SortState) {
  const [sort, setSort] = useState(initial);
  const sorted = useMemo(() => {
    const col = cols.find((c) => c.k === sort.k);
    return col?.v ? sortRows(rows, col.v, sort.dir) : rows;
  }, [cols, rows, sort]);
  const onSort = (c: Col<R>) => setSort((s) => nextSort(s, c.k, !!c.num));
  return { sorted, sort, onSort };
}
