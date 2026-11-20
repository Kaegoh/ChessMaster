// Where a popover goes beside the button that opened it (all in viewport pixels)

export interface Box { left: number; top: number; right: number; bottom: number; width: number; height: number }
export interface Placement {
  left: number;
  top: number;
  // left: beside the button with an arrow pointing at it; above / below: over or under it
  side: 'left' | 'above' | 'below';
  // The arrow's offset from the popover's top, when it is beside the button
  arrow: number | null;
}

const GAP = 12;
const EDGE = 8;
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

export function place(anchor: Box, pop: { w: number; h: number }, view: { w: number; h: number }): Placement {
  const maxLeft = Math.max(EDGE, view.w - pop.w - EDGE);
  const maxTop = Math.max(EDGE, view.h - pop.h - EDGE);
  // A small button with room on its left (a bookmark at the end of a table row): beside it
  if (anchor.width <= 60 && anchor.left - GAP - pop.w >= EDGE) {
    const top = clamp(anchor.top - 10, EDGE, maxTop);
    const mid = anchor.top + anchor.height / 2 - top;
    return { left: anchor.left - GAP - pop.w, top, side: 'left', arrow: mid > 14 && mid < pop.h - 14 ? mid - 6 : null };
  }
  const left = clamp(anchor.left + anchor.width / 2 - pop.w / 2, EDGE, maxLeft);
  // Otherwise under the button, or over it when there is more room there
  const below = view.h - anchor.bottom - GAP;
  if (pop.h <= below || below >= anchor.top - GAP) return { left, top: clamp(anchor.bottom + 8, EDGE, maxTop), side: 'below', arrow: null };
  return { left, top: clamp(anchor.top - 8 - pop.h, EDGE, maxTop), side: 'above', arrow: null };
}
