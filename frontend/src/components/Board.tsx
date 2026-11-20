import { useEffect, useRef, useState } from 'react';
import { placementMap } from '../chess/line';

const FILES = 'abcdefgh';

export interface BoardProps {
  placement: string;
  flip?: boolean;
  last?: [string, string] | null;
  sel?: string | null;
  targets?: string[] | null;
  mate?: string | null;
  coords?: boolean;
  arrow?: [string, string] | null;
  onSquare?: (square: string) => void;
  className?: string;
  id?: string;
  onClick?: () => void;
}

// 8x8 CSS grid with SVG pieces, ported from the mockup: last move, selection, targets, mated king, arrow
export function Board({ placement, flip = false, last, sel, targets, mate, coords, arrow, onSquare, className, id, onClick }: BoardProps) {
  const map = placementMap(placement);
  const prev = useRef<Record<string, string> | null>(null);
  const prevFlip = useRef(flip);
  const before = prevFlip.current === flip ? prev.current : null;
  useEffect(() => {
    prev.current = map;
    prevFlip.current = flip;
  });

  const squares = [];
  for (let y = 0; y < 8; y++) {
    for (let x = 0; x < 8; x++) {
      const f = flip ? 7 - x : x;
      const r = flip ? 7 - y : y;
      const sq = FILES[f] + (8 - r);
      const pc = map[sq];
      let cls = 'sq ' + ((f + r) % 2 ? 'd' : 'l');
      if (last && last.includes(sq)) cls += ' last';
      if (sel === sq) cls += ' sel';
      if (mate === sq) cls += ' mate';
      squares.push(
        <div key={sq} className={cls} data-sq={sq} onClick={onSquare ? () => onSquare(sq) : undefined}>
          {pc && (
            <i className={`pc p-${pc === pc.toUpperCase() ? 'w' : 'b'}${pc.toUpperCase()}${before && before[sq] !== pc ? ' pop' : ''}`} />
          )}
          {targets && targets.includes(sq) && <b className={`tg${pc ? ' cap' : ''}`} />}
          {coords && y === 7 && <span className="coord f">{FILES[f]}</span>}
          {coords && x === 0 && <span className="coord r">{8 - r}</span>}
        </div>,
      );
    }
  }
  return (
    <div className={`board${className ? ' ' + className : ''}`} id={id} onClick={onClick}>
      {squares}
      {arrow !== undefined && <Arrow arrow={arrow} flip={flip} />}
    </div>
  );
}

// The arrow cross-fades when it moves
function Arrow({ arrow, flip }: { arrow: [string, string] | null; flip: boolean }) {
  const [shown, setShown] = useState(arrow);
  const [off, setOff] = useState(false);
  const key = arrow ? arrow.join('') : '';
  const shownKey = shown ? shown.join('') : '';
  useEffect(() => {
    if (key === shownKey) return;
    setOff(true);
    const t = setTimeout(() => {
      setShown(arrow);
      setOff(false);
    }, 110);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  let body = null;
  if (shown) {
    const c = (s: string): [number, number] => {
      let x = FILES.indexOf(s[0]);
      let y = 8 - Number(s[1]);
      if (flip) {
        x = 7 - x;
        y = 7 - y;
      }
      return [x + 0.5, y + 0.5];
    };
    const [x1, y1] = c(shown[0]);
    const [x2, y2] = c(shown[1]);
    const a = Math.atan2(y2 - y1, x2 - x1);
    const L = Math.hypot(x2 - x1, y2 - y1) - 0.32;
    const ex = x1 + Math.cos(a) * L;
    const ey = y1 + Math.sin(a) * L;
    const hx = ex + Math.cos(a) * 0.32;
    const hy = ey + Math.sin(a) * 0.32;
    const px = Math.cos(a + Math.PI / 2) * 0.22;
    const py = Math.sin(a + Math.PI / 2) * 0.22;
    const col = 'rgba(24,118,62,.78)';
    body = (
      <>
        <line x1={x1} y1={y1} x2={ex} y2={ey} stroke={col} strokeWidth={0.17} strokeLinecap="round" />
        <path d={`M${hx},${hy} L${ex + px},${ey + py} L${ex - px},${ey - py} Z`} fill={col} />
      </>
    );
  }
  return (
    <svg className={`arrows${off ? ' off' : ''}`} viewBox="0 0 8 8">
      {body}
    </svg>
  );
}

// Final position thumbnail for a game card
export function GameThumb({ fen, lastMove, mateColor, onClick }: { fen: string | null; lastMove: string | null; mateColor: 'w' | 'b' | null; onClick?: () => void }) {
  if (!fen) return <div className="thumb-empty">No moves</div>;
  const placement = fen.split(' ')[0];
  let mate: string | null = null;
  if (mateColor) {
    const map = placementMap(placement);
    const k = mateColor === 'w' ? 'K' : 'k';
    mate = Object.keys(map).find((s) => map[s] === k) ?? null;
  }
  return <Board placement={placement} last={lastMove ? [lastMove.slice(0, 2), lastMove.slice(2, 4)] : null} mate={mate} onClick={onClick} />;
}
