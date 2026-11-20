import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import type { GameQuery } from '../../api/types';
import { nf } from '../../components/bits';
import { useDebounced } from '../../components/hooks';
import { SearchIcon } from '../../components/icons';
import { fmtLine } from '../../chess/line';
import { useApp } from '../../context';
import { classify, foundPatch } from './classify';

interface Item {
  sec: string;
  label: string;
  sub: string;
  patch: Record<string, string>;
  profile?: string;
}

const EXAMPLES: Array<[string, string]> = [['Ediz_Gurel', 'player'], ['Sicilian', 'opening name'], ['B90', 'ECO code'], ['e4 c5 Nf3', 'games starting with these moves']];

// The quick-find box of the Games page: works out whether the text is a move line, an ECO code, an opening
// or a player, and turns the choice into filters
export function QuickFind({ query, onPick }: { query: GameQuery; onPick: (patch: Record<string, string>) => void }) {
  const { openings, gameId, auth } = useApp();
  const [text, setText] = useState('');
  const [active, setActive] = useState(0);
  const [focus, setFocus] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const found = useMemo(() => classify(text), [text]);
  const t = text.trim();
  const dt = useDebounced(t, 200);
  const players = useQuery({
    queryKey: ['suggest', dt.toLowerCase()],
    queryFn: () => api.suggest(dt),
    enabled: found.kind === 'text' && dt.length >= 2 && dt.length <= 30,
    staleTime: 5 * 60_000,
  });

  const items: Item[] = [];
  if (found.kind === 'line') {
    const line = fmtLine(found.path);
    const op = openings?.forPath(found.path);
    const stopped = found.bad ? ` · stopped at “${found.bad}”` : '';
    items.push({ sec: 'Moves', label: `Games starting with ${line}`, sub: (op ? `${op.eco} ${op.name}` : 'This exact move order') + stopped, patch: foundPatch(found)! });
    items.push({ sec: 'Moves', label: `Games reaching the position after ${line}`, sub: 'Any move order, as the explorer counts them', patch: { pos: found.path.join(' ') } });
  } else if (found.kind === 'eco') {
    const name = openings?.rows.find((r) => r[0] === found.eco)?.[1].split(':')[0];
    items.push({ sec: 'Opening', label: `ECO ${found.eco}`, sub: name ?? 'Games with this ECO code', patch: foundPatch(found)! });
    items.push({ sec: 'Games', label: `Player or opening “${t}”`, sub: 'Player name starts with, or opening name contains, this text', patch: { text: t } });
  } else if (found.kind === 'text') {
    const ops = openings?.search(t, 3) ?? [];
    if (ops.length) items.push({ sec: 'Openings', label: `Opening name contains “${t}”`, sub: `Such as ${ops[0][1]}`, patch: { opening: t } });
    ops.forEach((o) => items.push({ sec: 'Openings', label: `${o[0]} · ${o[1]}`, sub: fmtLine(o[2].split(' ')), patch: { opening: o[1] } }));
    // With one player already chosen, a second name is their opponent
    const versus = query.player && !query.opponent ? query.player : null;
    if (dt === t) players.data?.players.forEach((p) => {
      const opp = versus !== null && versus.toLowerCase() !== p.username.toLowerCase();
      items.push({
        sec: 'Players', label: p.username, sub: `${nf(p.games)} ${p.games === 1 ? 'game' : 'games'}${opp ? ` · as the opponent of ${versus}` : ''}`,
        patch: opp ? { opponent: p.username } : { player: p.username }, profile: p.username,
      });
    });
    items.push({ sec: 'Games', label: `Player or opening “${found.text}”`, sub: 'Player name starts with, or opening name contains, this text', patch: foundPatch(found)! });
  }
  const open = focus && items.length > 0;
  const idx = Math.min(active, Math.max(0, items.length - 1));

  useEffect(() => {
    const onDown = (e: MouseEvent) => { if (!boxRef.current?.contains(e.target as Node)) setFocus(false); };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, []);
  // "/" jumps to the box, as the hint beside it says
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey || gameId || auth) return;
      if (/INPUT|SELECT|TEXTAREA/.test((document.activeElement as HTMLElement)?.tagName)) return;
      e.preventDefault();
      inputRef.current?.focus();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [gameId, auth]);

  const choose = (it: Item | undefined) => {
    if (!it) { inputRef.current?.focus(); return; }
    setText('');
    setActive(0);
    setFocus(false);
    inputRef.current?.blur();
    onPick(it.patch);
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (items.length) setActive((idx + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length);
    } else if (e.key === 'Enter') choose(items[idx]);
    else if (e.key === 'Escape') { setFocus(false); inputRef.current?.blur(); }
  };

  let sec = '';
  return (
    <>
      <div className="qfwrap" ref={boxRef}>
        <div className="qf">
          <SearchIcon />
          <input ref={inputRef} placeholder="Quick find: a player, an opening, an ECO code or a move line" aria-label="Quick find" autoComplete="off" spellCheck={false} maxLength={200}
            value={text} onChange={(e) => { setText(e.target.value); setActive(0); setFocus(true); }} onFocus={() => setFocus(true)} onKeyDown={onKey} />
          <kbd>/</kbd>
          <button className="btn dark" onClick={() => choose(items[idx])}>Find</button>
        </div>
        {open && (
          <div className="qfdrop" role="listbox">
            {items.map((it, i) => {
              const head = it.sec !== sec ? <div className="dsec">{(sec = it.sec)}</div> : null;
              return (
                <div key={i}>
                  {head}
                  <div className={`ditem${i === idx ? ' on' : ''}`} role="option" aria-selected={i === idx} onMouseMove={() => i !== idx && setActive(i)}
                    onMouseDown={(e) => { if ((e.target as HTMLElement).closest('a')) return; e.preventDefault(); choose(it); }}>
                    <span className="lb">{it.label}</span>
                    <span className="sb">{it.sub}</span>
                    <span className="rt">
                      {it.profile && <Link className="link" to={`/players/${encodeURIComponent(it.profile)}`}>Profile →</Link>}
                      {i === idx && <span className="kbd">↵ Filter</span>}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
      <div className="qfhints">
        <span>It works out what you typed:</span>
        {EXAMPLES.map(([ex, what]) => (
          <span key={ex}><button onClick={() => { setText(ex); setActive(0); setFocus(true); inputRef.current?.focus(); }}>{ex}</button>{what}</span>
        ))}
      </div>
    </>
  );
}
