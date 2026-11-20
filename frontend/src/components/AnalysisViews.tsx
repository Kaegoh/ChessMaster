import { useRef } from 'react';
import type { GameAnalysis, SideAnalysis } from '../api/types';
import { evalLabel } from '../chess/evals';
import { judgementTitle, lossLabel, MARK, maxSeconds, plyAt, secondsLabel, timeSteps } from '../chess/judgements';
import { Dither, DitherDefs, useSize } from './Charts';

// Views of GET /games/{id}/analysis in the game viewer (design 5.5). The figures come from MongoDB.

const H = 56;
const MID = H / 2;
const HALF = MID - 4;
const LINE = { white: '#98a1b0', black: '#2a2d33' };
const NAME = { white: 'White', black: 'Black' };

// Seconds spent on every move. The player at the top of the board is drawn above the middle line and the
// other below it, so the chart turns with the board like the evaluation bar. Click or drag to jump to a move.
export function MoveTimes({ a, ply, flip, label, onPick }: { a: GameAnalysis; ply: number; flip: boolean; label: string; onPick: (ply: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const { w: W } = useSize(box);
  const n = a.plies.length;
  const max = maxSeconds(a.plies);
  const top = flip ? 'white' : 'black', bottom = flip ? 'black' : 'white';
  const up = timeSteps(a.plies, top, W, HALF, max).map(([x, h]): [number, number] => [x, MID - h]);
  const down = timeSteps(a.plies, bottom, W, HALF, max).map(([x, h]): [number, number] => [x, MID + h]);
  const pts = (steps: Array<[number, number]>) => steps.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  const cur = ply > 0 ? a.plies[ply - 1] : null;
  const cx = n ? (ply / n) * W : 0;
  const pick = (clientX: number) => {
    const r = box.current?.getBoundingClientRect();
    if (r && r.width) onPick(plyAt((clientX - r.left) / r.width, n));
  };
  return (
    <>
    <DitherDefs />
    <div className="evgraph mtimes">
      <div className="evhead">
        <span>Time per move</span>
        <span className="one">{cur ? <><b className="tnum">{secondsLabel(cur.seconds)}</b>{cur.seconds == null ? ' recorded' : ''} on {label}</> : 'Step through the game to see the time'}</span>
      </div>
      <div className="mtbox" ref={box} role="img" aria-label="Time spent on each move"
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); pick(e.clientX); }}
        onPointerMove={(e) => { if (e.buttons & 1) pick(e.clientX); }}>
        {W > 0 && (
          <svg width={W} height={H}>
            {up.length > 0 && <Dither poly={`0,${MID} ${pts(up)} ${W},${MID}`} yMin={MID - HALF} yMax={MID} base={MID} set="s" />}
            {down.length > 0 && <Dither poly={`0,${MID} ${pts(down)} ${W},${MID}`} yMin={MID} yMax={MID + HALF} base={MID} set="s" />}
            {up.length > 0 && <polyline points={pts(up)} fill="none" stroke={LINE[top]} strokeWidth="1.2" strokeLinejoin="round" />}
            {down.length > 0 && <polyline points={pts(down)} fill="none" stroke={LINE[bottom]} strokeWidth="1.2" strokeLinejoin="round" />}
            <line className="mid" x1="0" x2={W} y1={MID} y2={MID} />
            <line className="cur" x1={cx} x2={cx} y1="0" y2={H} />
            {cur && cur.seconds != null && max > 0 && (
              <circle className="dot" cx={cx} cy={cur.colour === top ? MID - (cur.seconds / max) * HALF : MID + (cur.seconds / max) * HALF} r="3.2" />
            )}
          </svg>
        )}
      </div>
      <div className="evfoot"><span>Start</span><span className="one">{NAME[top]} above the line, {NAME[bottom]} below · tallest {secondsLabel(max)} · click to jump</span><span>End</span></div>
    </div>
    </>
  );
}

type Row = [label: string, tip: string, value: (s: SideAnalysis) => string | null, jump?: (s: SideAnalysis) => { ply: number; san: string } | undefined];

const QUALITY: Row[] = [
  ['Accuracy', 'Mean accuracy of the judged moves (Lichess formula per move)', (s) => s.quality && `${s.quality.accuracy.toFixed(1)}%`],
  ['Avg centipawn loss', 'Average centipawns lost per move, scores capped at 10 pawns', (s) => s.quality && String(Math.round(s.quality.acpl))],
  ['Inaccuracies ?!', 'Moves that lost 5 or more win-chance points', (s) => s.quality && String(s.quality.inaccuracies)],
  ['Mistakes ?', 'Moves that lost 10 or more win-chance points', (s) => s.quality && String(s.quality.mistakes)],
  ['Blunders ??', 'Moves that lost 15 or more win-chance points', (s) => s.quality && String(s.quality.blunders)],
];
const CLOCK: Row[] = [
  ['Avg time per move', 'Mean seconds spent per move', (s) => s.clock && secondsLabel(s.clock.avgMoveSeconds)],
  ['Longest think', 'The move the player spent the most time on; click to go to it', (s) => s.clock && secondsLabel(s.clock.longestThink.seconds), (s) => s.clock?.longestThink],
  ['Short of time', 'Moves made with under 10% of the starting time left on the clock', (s) => s.clock && `${s.clock.timeTroubleMoves} ${s.clock.timeTroubleMoves === 1 ? 'move' : 'moves'}`],
];

// White beside Black. `a` is undefined while loading: the rows are already there, so nothing moves when the
// figures arrive.
export function SideSummary({ a, quality, clock, onPick }: { a: GameAnalysis | undefined; quality: boolean; clock: boolean; onPick: (ply: number) => void }) {
  const rows = [...(quality ? QUALITY : []), ...(clock ? CLOCK : [])];
  if (!rows.length) return null;
  const cell = (row: Row, side: SideAnalysis | undefined) => {
    const text = side ? row[2](side) : null;
    const to = side && row[3]?.(side);
    if (text == null) return <span className="fnt">{a ? '–' : '·'}</span>;
    return to ? <button title={`${to.san}: go to this move`} onClick={() => onPick(to.ply)}>{text}</button> : <b>{text}</b>;
  };
  return (
    <div className="vsum">
      <b className="h"><i className="sw" style={{ background: '#fff' }} />White</b><span /><b className="h r">Black<i className="sw" style={{ background: '#2a2d33' }} /></b>
      {rows.map((row) => (
        <div key={row[0]} className="row" title={row[1]}>
          <span className="tnum">{cell(row, a?.white)}</span><span className="k">{row[0]}</span><span className="tnum r">{cell(row, a?.black)}</span>
        </div>
      ))}
    </div>
  );
}

// The game's three biggest win-chance swings; a click shows the position after the move. Three rows are
// always laid out (also while loading), so the list never changes the height of the pane.
export function CriticalMoments({ a, labelOf, ply, onPick }: { a: GameAnalysis | undefined; labelOf: (ply: number, san: string) => string; ply: number; onPick: (ply: number) => void }) {
  const moments = a?.criticalMoments ?? [];
  return (
    <div className="vcrit">
      <div className="h"><b>Critical moments</b><span>biggest win-chance swings</span></div>
      <div className="rows">
        {a && !moments.length && <span className="none">No move lost 5 or more win-chance points.</span>}
        {moments.map((m) => (
          <button key={m.ply} className={ply === m.ply ? 'on' : ''} onClick={() => onPick(m.ply)}
            title={`${judgementTitle(m)}. Engine score ${evalLabel(m.before)} before, ${evalLabel(m.after)} after. Click to see the position`}>
            <span className="mv">{labelOf(m.ply, m.san)}<i className={`jm ${m.judgement}`}>{MARK[m.judgement]}</i></span>
            <span className="sc tnum">{evalLabel(m.before)} → {evalLabel(m.after)}</span>
            <span className="ls tnum">{lossLabel(m.winLoss)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
