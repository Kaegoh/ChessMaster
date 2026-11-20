import { useMemo, useRef, useState, type ReactNode } from 'react';
import type { PlayerStats } from '../../api/types';
import { nf } from '../../components/bits';
import { Dither, useSize } from '../../components/Charts';
import { CLASS_SHORT, dash, fday, ftime, pc, rec, sgn } from './format';
import { Seg, tone } from './parts';
import {
  bestWinIndex, chartSeries, inView, longestRun, niceTicks, peakIndex, record, scoreOf, type Metric, type Range, type SeriesPoint,
} from './series';

const M = { l: 46, r: 18, t: 30, b: 50 };
const OUT_FILL = { won: '#2f6bf0', drew: '#b3b8c0', lost: 'rgba(16,24,48,.14)' };
const OUT_WORD = { won: 'Won', drew: 'Drew', lost: 'Lost' };
const METRICS: Array<[Metric, string]> = [['rating', 'Rating'], ['score', 'Score %'], ['net', 'Net wins']];
const RANGES: Array<[Range, string]> = [['all', 'All time'], ['14', '14 d'], ['7', '7 d']];

interface Props {
  s: PlayerStats;
  metric: Metric;
  // 'all' or one time class; never 'all' for the rating metric
  cls: string;
  range: Range;
  // Time classes with rated games, most played first
  classes: string[];
  onChange: (patch: { metric?: Metric; cls?: string; range?: Range }) => void;
}

// Rating, rolling score or net wins over the player's rated games, with the peak, the best win and the
// longest run of wins marked, and one result tick per game under the line
export function PerformanceChart({ s, metric, cls, range, classes, onChange }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const { w: W, h: H } = useSize(box);
  const [hover, setHover] = useState<number | null>(null);

  const view = useMemo(() => inView(s.ratingHistory, cls, range, s.lastPlayed), [s, cls, range]);
  const pts = useMemo(() => chartSeries(view, metric), [view, metric]);
  const n = pts.length;
  const tally = record(view.map((p) => p.outcome));
  const scope = `${cls === 'all' ? 'all time classes' : cls}, ${range === 'all' ? 'all time' : `last ${range} days`}`;
  const fmtY = (v: number) => (metric === 'score' ? Math.round(v) + '%' : metric === 'net' ? sgn(v) : String(v));

  const pw = W - M.l - M.r, ph = H - M.t - M.b;
  const geo = useMemo(() => {
    if (n < 2 || pw <= 0 || ph <= 0) return null;
    const ys = pts.map((q) => q.y);
    let lo = Math.min(...ys), hi = Math.max(...ys);
    if (metric === 'score') { lo = Math.min(lo, 40); hi = Math.max(hi, 60); }
    if (metric === 'net') { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    const pad = (hi - lo || 10) * 0.12;
    lo -= pad; hi += pad;
    const X = (i: number) => M.l + (i * pw) / (n - 1);
    const Y = (v: number) => M.t + ph * (1 - (v - lo) / (hi - lo));
    return { ys, lo, hi, X, Y };
  }, [pts, n, metric, pw, ph]);

  const drawn = useMemo(() => (geo ? drawChart(pts, geo, metric, W, H, fmtY) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [geo, pts, metric, W, H]);

  const hp = hover != null && geo && hover < n ? pts[hover] : null;
  const onMove = (e: React.MouseEvent) => {
    if (!box.current || n < 2) return;
    const mx = e.clientX - box.current.getBoundingClientRect().left;
    setHover(Math.max(0, Math.min(n - 1, Math.round(((mx - M.l) / pw) * (n - 1)))));
  };

  const first = pts[0], last = pts[n - 1];
  return (
    <div className="card chartcard">
      <div className="chead">
        <h3>Performance</h3>
        <Seg value={metric} options={METRICS} onChange={(v) => onChange({ metric: v })} />
        <Seg
          value={cls} onChange={(v) => onChange({ cls: v })}
          options={[
            ['all', 'All', metric === 'rating' ? { disabled: true, title: 'Lichess keeps a separate rating per time class, so a rating line never mixes them' } : undefined],
            ...classes.map((c): [string, string] => [c, CLASS_SHORT[c] ?? c]),
          ]}
        />
        <Seg value={range} options={RANGES} onChange={(v) => onChange({ range: v })} />
      </div>
      <div className="cline">
        {n < 2 ? <span>{nf(view.length)} rated {view.length === 1 ? 'game' : 'games'} in {scope}</span> : metric === 'rating' ? (
          <>
            <span><b>{nf(n)}</b> rated {cls} games</span>
            <span>{first.y} → <b>{last.y}</b> (<span className={tone(last.y - first.y)}>{sgn(last.y - first.y)}</span>)</span>
            <span>range {Math.min(...pts.map((q) => q.y))} to {Math.max(...pts.map((q) => q.y))}</span>
            <span>{rec(tally)}</span>
          </>
        ) : metric === 'score' ? (
          <>
            <span><b>{nf(view.length)}</b> rated games, {scope}</span>
            <span>score over the last 20 games, now <b>{Math.round(last.y)}%</b></span>
            <span>overall {pc(scoreOf(tally))}</span>
          </>
        ) : (
          <>
            <span><b>{nf(view.length)}</b> rated games, {scope}</span>
            <span>wins minus losses, now <b>{sgn(last.y)}</b></span>
            <span>{rec(tally)}</span>
          </>
        )}
      </div>
      <div className="chartbox" ref={box}>
        {W > 0 && H > 0 && (
          <svg width={W} height={H} fontFamily="inherit">
            {drawn ?? <text x={W / 2} y={H / 2} textAnchor="middle" fontSize="13" fill="#667085">Not enough rated games in {scope} to draw a line.</text>}
            {hp && geo && (
              <>
                <line x1={geo.X(hover!)} x2={geo.X(hover!)} y1={M.t} y2={M.t + ph} stroke="rgba(16,24,48,.3)" strokeWidth="1" />
                <circle cx={geo.X(hover!)} cy={geo.Y(hp.y)} r="4" fill="#fff" stroke="#2f6bf0" strokeWidth="2" />
              </>
            )}
            {geo && <rect x={M.l} y={M.t} width={pw} height={ph + 24} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHover(null)} />}
          </svg>
        )}
        {hp && geo && (
          <div className="tip" style={tipPlace(geo.X(hover!), geo.Y(hp.y), W)}>
            <b>{fmtY(hp.y)}</b> <span>· {ftime(hp.p.playedAt)}</span><br />
            {OUT_WORD[hp.p.outcome]} vs {hp.p.opponent} <span>({dash(hp.p.opponentRating)})</span>
            {hp.p.ratingDiff != null && <span> · rating {sgn(hp.p.ratingDiff)}</span>}
          </div>
        )}
      </div>
      <div className="cfoot">
        <span><i className="lg peak" />Peak</span>
        <span><i className="lg win" />Best win: highest rated opponent beaten</span>
        <span><i className="lg run" />Longest run of wins</span>
        <span className="ticks">One tick per game below the line: <i className="lg t" style={{ background: OUT_FILL.won }} />won <i className="lg t" style={{ background: OUT_FILL.drew }} />drew <i className="lg t" style={{ background: OUT_FILL.lost }} />lost</span>
      </div>
    </div>
  );
}

// Centred over the point, kept inside the chart
function tipPlace(x: number, y: number, W: number): React.CSSProperties {
  const half = 120;
  const style: React.CSSProperties = { top: Math.max(0, y - 58), opacity: 1 };
  if (x < half) style.left = 4;
  else if (x > W - half) style.right = 4;
  else { style.left = x; style.transform = 'translateX(-50%)'; }
  return style;
}

interface Geo {
  ys: number[];
  lo: number;
  hi: number;
  X: (i: number) => number;
  Y: (v: number) => number;
}

function drawChart(pts: SeriesPoint[], { ys, lo, hi, X, Y }: Geo, metric: Metric, W: number, H: number, fmtY: (v: number) => string): ReactNode {
  const n = pts.length, pw = W - M.l - M.r, ph = H - M.t - M.b, step = pw / (n - 1);
  const ref = metric === 'score' ? 50 : metric === 'net' ? 0 : null;
  const base = ref != null ? Y(ref) : M.t + ph;
  const py = ys.map(Y);
  const line = pts.map((_, i) => `${X(i).toFixed(1)},${py[i].toFixed(1)}`).join(' ');

  // Longest run of wins among the points drawn
  const run = longestRun(pts.map((q) => q.p.outcome));
  const showRun = run.n >= 3;
  const rx0 = Math.max(M.l, X(run.from) - step / 2), rx1 = Math.min(W - M.r, X(run.to) + step / 2);

  // Result strip
  const sy = H - M.b + 12, bw = Math.min(12, Math.max(1.5, step - 1.5));

  // Date labels, skipping repeats and any that would touch
  const dates: ReactNode[] = [];
  let lastLabel = '', lastX = -99;
  for (let k = 0; k <= 6; k++) {
    const i = Math.round((k * (n - 1)) / 6), label = fday(pts[i].p.playedAt), x = X(i);
    if (label === lastLabel || x - lastX < 52) continue;
    lastLabel = label; lastX = x;
    dates.push(<text key={k} x={x} y={H - 10} textAnchor={k === 0 ? 'start' : k === 6 ? 'end' : 'middle'} fontSize="11" fill="#98a1b0">{label}</text>);
  }

  // Markers: the peak above the line, the best win below it
  const marks: Array<{ i: number; label: string; kind: 'peak' | 'win'; up: boolean; dy: number }> = [];
  const pk = peakIndex(ys);
  marks.push({ i: pk, label: `${metric === 'rating' ? 'Peak' : 'High'} ${fmtY(ys[pk])} · ${fday(pts[pk].p.playedAt)}`, kind: 'peak', up: true, dy: 0 });
  const bw_ = bestWinIndex(pts.map((q) => q.p));
  if (bw_ >= 0) marks.push({ i: bw_, label: `Best win · ${pts[bw_].p.opponent} (${pts[bw_].p.opponentRating})`, kind: 'win', up: false, dy: 0 });
  if (marks.length === 2 && Math.abs(X(marks[0].i) - X(marks[1].i)) < 150 && py[marks[1].i] - py[marks[0].i] < 34) marks[1].dy = 30;

  return (
    <>
      {niceTicks(lo, hi, 5).map((v) => (
        <g key={v}>
          <line x1={M.l} x2={W - M.r} y1={Y(v)} y2={Y(v)} stroke="rgba(16,24,48,.07)" />
          <text x={M.l - 8} y={Y(v) + 4} textAnchor="end" fontSize="11" fill="#98a1b0" style={{ fontVariantNumeric: 'tabular-nums' }}>{fmtY(v)}</text>
        </g>
      ))}
      {ref != null && <line x1={M.l} x2={W - M.r} y1={base} y2={base} stroke="rgba(16,24,48,.32)" strokeDasharray="3 4" />}
      {showRun && <rect x={rx0} y={M.t} width={rx1 - rx0} height={ph} fill="rgba(47,107,240,.07)" rx="4" />}
      <Dither poly={`${X(0)},${base} ${line} ${X(n - 1)},${base}`} yMin={Math.min(base, ...py)} yMax={Math.max(base, ...py)} base={base} set="b" />
      <polyline points={line} fill="none" stroke="#2f6bf0" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
      {pts.map((q, i) => <rect key={i} x={(X(i) - bw / 2).toFixed(1)} y={sy} width={bw.toFixed(1)} height="7" rx="1.5" fill={OUT_FILL[q.p.outcome]} />)}
      {dates}
      {showRun && (
        <text
          x={Math.min(Math.max((X(run.from) + X(run.to)) / 2, M.l + 48), W - M.r - 48)} y={M.t + ph - 7} textAnchor="middle" fontSize="10.5" fontWeight="600"
          fill="#1d4fc4" stroke="#f3f6fd" strokeWidth="5" paintOrder="stroke" strokeLinejoin="round"
        >{run.n} wins in a row</text>
      )}
      {marks.map((k) => {
        const x = X(k.i), y = py[k.i], anchor = x < M.l + 110 ? 'start' : x > W - M.r - 110 ? 'end' : 'middle';
        let ty = k.up ? y - 12 : y + 20 + k.dy;
        if (ty < 13) ty = y + 20;
        if (ty > M.t + ph - 18) ty = y - 12;
        return (
          <g key={k.kind}>
            <line x1={x} x2={x} y1={y} y2={ty > y ? ty - 11 : ty + 4} stroke={k.kind === 'peak' ? '#2f6bf0' : '#101216'} strokeWidth="1" />
            {k.kind === 'peak'
              ? <circle cx={x} cy={y} r="5" fill="#2f6bf0" stroke="#fff" strokeWidth="2" />
              : <circle cx={x} cy={y} r="4.5" fill="#fff" stroke="#101216" strokeWidth="2" />}
            <text x={x} y={ty} textAnchor={anchor} fontSize="11.5" fontWeight="600" fill="#101216" stroke="#fff" strokeWidth="4" paintOrder="stroke" strokeLinejoin="round">{k.label}</text>
          </g>
        );
      })}
    </>
  );
}
