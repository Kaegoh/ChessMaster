import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import { copyText, downloadText, pgnFileName } from '../api/pgn';
import type { GameDetail } from '../api/types';
import { place, type Placement } from '../features/playlists/place';
import { ErrorBox, Loading } from './bits';

type Game = Pick<GameDetail, 'id' | 'white' | 'black' | 'uploadedBy'>;

// The viewer's PGN button: opens a popover with the game's PGN, to copy or download
export function PgnButton({ game }: { game: Game }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button ref={ref} className="btn sm" aria-expanded={open} title="Show this game's PGN" onClick={() => setOpen(!open)}>PGN</button>
      {open && ref.current && <PgnPopover game={game} anchor={ref.current} onClose={() => setOpen(false)} />}
    </>
  );
}

function PgnPopover({ game, anchor, onClose }: { game: Game; anchor: HTMLElement; onClose: () => void }) {
  // Fetched when the popover first opens. The stored PGN never changes, so it is not fetched again
  const q = useQuery({ queryKey: ['gamePgn', game.id], queryFn: () => api.gamePgn(game.id), staleTime: Infinity });
  const box = useRef<HTMLPreElement>(null);
  const [copied, setCopied] = useState(false);
  const [note, setNote] = useState('');
  const file = pgnFileName(game.id);

  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), 1600);
    return () => clearTimeout(t);
  }, [copied]);
  const copy = async () => {
    if (q.data === undefined) return;
    if (await copyText(q.data)) { setCopied(true); setNote(''); return; }
    // The browser refused: select the text so it can be copied by hand
    if (box.current) window.getSelection()?.selectAllChildren(box.current);
    setNote('Not copied. The text is selected: press Ctrl+C or ⌘C.');
  };

  // Placed beside its button and kept there, as the save popover is
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<Placement | null>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    let frame = 0;
    const read = () => {
      const a = anchor.getBoundingClientRect();
      if (!anchor.isConnected || (!a.width && !a.height)) { closeRef.current(); return; }
      const next = place(a, { w: el.offsetWidth, h: el.offsetHeight }, { w: window.innerWidth, h: window.innerHeight });
      setPos((p) => (p && p.left === next.left && p.top === next.top && p.side === next.side && p.arrow === next.arrow ? p : next));
      frame = requestAnimationFrame(read);
    };
    read();
    return () => cancelAnimationFrame(frame);
  }, [anchor]);
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      const t = e.target as Element;
      if (!ref.current?.contains(t) && !anchor.contains(t)) closeRef.current();
    };
    // Before the game viewer's own Escape handler, so Escape closes only the popover
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); closeRef.current(); } };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey, true);
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey, true); };
  }, [anchor]);

  return createPortal(
    <div ref={ref} className={`pop2 pgn float${pos ? ' ' + pos.side : ''}`} role="dialog" aria-label="Game PGN"
      style={pos ? { left: pos.left, top: pos.top } : { left: 0, top: 0, visibility: 'hidden' }}
      onClick={(e) => e.stopPropagation()}>
      <div className="ph">
        <b>PGN</b>
        <span>{game.white} – {game.black} · {game.uploadedBy ? 'as submitted' : 'as imported'}</span>
      </div>
      {q.isLoading ? <Loading /> : q.error ? <ErrorBox error={q.error} retry={() => q.refetch()} />
        : <pre ref={box} className="pgnbox" tabIndex={0} aria-label="PGN text">{q.data}</pre>}
      <div className="pf">
        <span>{note || file}</span>
        <span className="inline">
          <button className="btn sm" disabled={q.data === undefined} onClick={copy}>{copied ? 'Copied' : 'Copy'}</button>
          <button className="btn sm dark" disabled={q.data === undefined} onClick={() => downloadText(file, q.data!)}>Download</button>
        </span>
      </div>
      {pos?.arrow != null && <i className="arr" style={{ top: pos.arrow }} />}
    </div>,
    document.body,
  );
}
