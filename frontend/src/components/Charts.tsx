import { useEffect, useId, useRef, useState, type RefObject } from 'react';
import {
  DITHER_COLORS, DMAX, DPX, TILE, ditherBands, patternCells, patternId, pointsAttr, sparkPoints, type DitherSet,
} from './dither';

// The dither patterns every chart on the page shares. Render once per page.
export function DitherDefs() {
  const levels = Array.from({ length: DMAX }, (_, i) => i + 1);
  return (
    <svg width="0" height="0" style={{ position: 'absolute' }} aria-hidden="true">
      <defs>
        {(Object.keys(DITHER_COLORS) as DitherSet[]).map((set) => levels.map((level) => (
          <pattern key={set + level} id={patternId(set, level)} patternUnits="userSpaceOnUse" width={TILE} height={TILE}>
            {patternCells(level).map((c) => <rect key={`${c.x} ${c.y}`} x={c.x} y={c.y} width={DPX} height={DPX} fill={DITHER_COLORS[set]} />)}
          </pattern>
        )))}
      </defs>
    </svg>
  );
}

// A dithered fill clipped to a polygon; `base` is the y of the baseline the dots thin out toward
export function Dither({ poly, yMin, yMax, base, set = 'b' }: { poly: string; yMin: number; yMax: number; base: number; set?: DitherSet }) {
  const id = 'dc' + useId().replace(/[^a-zA-Z0-9]/g, '');
  return (
    <>
      <clipPath id={id}><polygon points={poly} /></clipPath>
      <g clipPath={`url(#${id})`} shapeRendering="crispEdges">
        {ditherBands(yMin, yMax, base).map((b, i) => (
          <rect key={i} x={-9999} width={29999} y={b.y.toFixed(1)} height={b.h.toFixed(1)} fill={`url(#${patternId(set, b.level)})`} />
        ))}
      </g>
    </>
  );
}

interface SparkProps {
  vals: number[];
  w: number;
  h: number;
  set?: DitherSet;
  color?: string;
  sw?: number;
}

// A small rating line over a dithered fill, drawn at exactly w by h pixels so the dots stay square
export function Spark({ vals, w, h, set = 's', color = '#5b6577', sw = 1.4 }: SparkProps) {
  const pts = sparkPoints(vals, w, h);
  if (!pts.length) return <svg className="spark" width={w} height={h} />;
  const line = pointsAttr(pts);
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} width={w} height={h}>
      <Dither poly={`0,${h} ${line} ${w},${h}`} yMin={2} yMax={h} base={h} set={set} />
      <polyline points={line} fill="none" stroke={color} strokeWidth={sw} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

// The element's size in whole pixels, kept current as the layout changes
export function useSize(ref: RefObject<HTMLElement>): { w: number; h: number } {
  const [size, setSize] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const read = () => {
      const w = Math.round(el.clientWidth), h = Math.round(el.clientHeight);
      setSize((s) => (s.w === w && s.h === h ? s : { w, h }));
    };
    read();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', read);
      return () => window.removeEventListener('resize', read);
    }
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return size;
}

// A sparkline as wide as its container: measured, not stretched, so the dither is not distorted
export function FitSpark(rest: Omit<SparkProps, 'w'>) {
  const ref = useRef<HTMLDivElement>(null);
  const { w } = useSize(ref);
  return <div className="sparkfit" ref={ref} style={{ height: rest.h }}>{w > 20 && <Spark {...rest} w={w} />}</div>;
}
