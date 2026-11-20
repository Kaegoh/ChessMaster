import { useRef } from 'react';
import type { Evaluation, PlyAnalysis } from '../api/types';
import { judgementTitle } from '../chess/judgements';
import { evalAt, evalLabel, evalWords, whiteShare, type Shown } from '../chess/evals';

// Vertical bar beside the board: the light part is White's share, on White's side of the board
export function EvalBar({ value, flip }: { value: Shown; flip: boolean }) {
  const share = whiteShare(value);
  return (
    <div className={`evbar${flip ? ' flip' : ''}`} title={value ? `${evalLabel(value)} · ${evalWords(value)}` : 'No engine score yet'}>
      <i style={{ height: `${share}%` }} />
      <b />
    </div>
  );
}

const W = 440;
const H = 72;

// Engine score across the whole game. Light area above the middle line means White is better.
// Click or drag to jump to a move. `marks` (the per-ply analysis) puts a small dot on each mistake and blunder;
// inaccuracies are marked in the move list only, to keep the graph quiet.
export function EvalGraph({ evals, ply, shown, label, marks, onPick }: { evals: Array<Evaluation | null>; ply: number; shown: Shown; label: string; marks?: PlyAnalysis[]; onPick: (ply: number) => void }) {
  const ref = useRef<SVGSVGElement>(null);
  const n = evals.length;
  // Ply 0 (the start) sits at the left edge, the last ply at the right edge
  const x = (p: number) => (n ? (p / n) * W : 0);
  const y = (e: Shown) => H - (whiteShare(e) / 100) * H;
  let line = `M0,${H / 2}`;
  for (let p = 1; p <= n; p++) line += ` L${x(p).toFixed(1)},${y(evalAt(evals, p)).toFixed(1)}`;
  const current = shown;
  const errors = (marks ?? []).filter((m) => m.judgement === 'mistake' || m.judgement === 'blunder');
  const pick = (clientX: number) => {
    const box = ref.current?.getBoundingClientRect();
    if (!box || !box.width) return;
    onPick(Math.round(Math.max(0, Math.min(1, (clientX - box.left) / box.width)) * n));
  };
  return (
    <div className="evgraph">
      <div className="evhead">
        <span>Engine evaluation</span>
        <span>{current ? <><b className="tnum">{evalLabel(current)}</b>{label && ` after ${label}`} · {evalWords(current)}</> : 'Step through the game to see the score'}</span>
      </div>
      <svg ref={ref} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="Engine evaluation over the game"
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); pick(e.clientX); }}
        onPointerMove={(e) => { if (e.buttons & 1) pick(e.clientX); }}>
        <path className="w" d={`${line} L${W},${H} L0,${H} Z`} />
        <line className="mid" x1="0" x2={W} y1={H / 2} y2={H / 2} />
        {errors.map((m) => (
          <circle key={m.ply} className={`jd ${m.judgement}`} cx={x(m.ply)} cy={Math.max(4, Math.min(H - 4, y(evalAt(evals, m.ply))))} r={m.judgement === 'blunder' ? 2.6 : 2}>
            <title>{judgementTitle(m)}</title>
          </circle>
        ))}
        <line className="cur" x1={x(ply)} x2={x(ply)} y1="0" y2={H} />
        {current && <circle className="dot" cx={x(ply)} cy={y(current)} r="3.2" />}
      </svg>
      <div className="evfoot"><span>Start</span><span className="one">{errors.length > 0 ? 'Light: White is better' : 'Light above the line: White is better'}{errors.length > 0 && <> · <i className="jl" />mistake <i className="jl b" />blunder</>} · click to jump</span><span>End</span></div>
    </div>
  );
}
