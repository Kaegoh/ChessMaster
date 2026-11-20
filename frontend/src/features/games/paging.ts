// GET /api/games pages by cursor: a page can only be opened once the page before it has been loaded. The
// cursors of the pages visited are kept (in the browser history entry, so reload and back/forward keep
// them); Next adds the current page's nextCursor, Previous drops the last one. There is no jump to a page.

export interface PageTrail {
  // The filters and sort the cursors belong to
  key: string;
  // cursors[i] opens page i + 2
  cursors: string[];
  // The exact total, which the API only returns with page 1
  total: number | null;
}

export const emptyTrail = (key: string): PageTrail => ({ key, cursors: [], total: null });

// The trail stored in a history entry, if it is one and belongs to these filters
export function readTrail(state: unknown, key: string): PageTrail {
  const t = (state as { trail?: Partial<PageTrail> } | null)?.trail;
  if (!t || t.key !== key || !Array.isArray(t.cursors) || !t.cursors.every((c) => typeof c === 'string' && c)) return emptyTrail(key);
  return { key, cursors: t.cursors, total: typeof t.total === 'number' ? t.total : null };
}

// null: page 1 needs no cursor. undefined: the page cannot be opened from here (a pasted link, for example).
export function cursorFor(page: number, trail: PageTrail): string | null | undefined {
  if (page <= 1) return null;
  return trail.cursors[page - 2];
}

// Moving on from `page` with the cursor the API returned for it
export function trailAfter(trail: PageTrail, page: number, nextCursor: string, total: number | null): PageTrail {
  return { key: trail.key, cursors: [...trail.cursors.slice(0, page - 1), nextCursor], total: total ?? trail.total };
}

export const pageCount = (total: number, per: number): number => Math.max(1, Math.ceil(total / per));

// First and last row numbers on a page
export function rowRange(page: number, per: number, rows: number): [number, number] {
  const first = (page - 1) * per + 1;
  return [first, first + Math.max(0, rows - 1)];
}
