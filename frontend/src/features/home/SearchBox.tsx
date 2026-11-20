import { useEffect, useMemo, useRef, useState } from 'react';
import { useDebounced } from '../../components/hooks';
import { classify } from '../games/classify';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api } from '../../api/client';
import type { GameQuery, Tally } from '../../api/types';
import { nf, pct, Reveal, ResultBar } from '../../components/bits';
import { fmtLine, parseLine, plyLabel, positionKey } from '../../chess/line';
import { useApp } from '../../context';
import { useExplorer } from './Explorer';

interface Item {
  sec: string;
  label: string;
  sub?: string;
  hint?: string;
  n?: number;
  pct?: string;
  tally?: Tally;
  go: () => void;
}

// Hero search (design 5.1) with the advanced form (5.3) in the same growing box
export function SearchBox() {
  const { explore, runSearch, openings } = useApp();
  const navigate = useNavigate();
  const [text, setText] = useState('');
  const [active, setActive] = useState(0);
  const [focus, setFocus] = useState(false);
  const [adv, setAdv] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const t = text.trim();
  const parsed = useMemo(() => (t ? parseLine(t) : null), [t]);
  // The same reading of the text as the quick-find box on the Games page
  const isLine = classify(t).kind === 'line';
  const dt = useDebounced(t, 200);
  const dParsed = useMemo(() => (dt ? parseLine(dt) : null), [dt]);

  const lineQ = useQuery({
    queryKey: ['explorer', { fen: dParsed && dParsed.path.length ? positionKey(dParsed.ch) : '' }],
    queryFn: () => api.explorer({ fen: positionKey(dParsed!.ch) }),
    enabled: !!dParsed && dParsed.path.length > 0,
    staleTime: 5 * 60_000,
  });
  const playersQ = useQuery({
    queryKey: ['suggest', dt.toLowerCase()],
    queryFn: () => api.suggest(dt),
    enabled: !isLine && dt.length >= 2 && dt.length <= 30,
    staleTime: 5 * 60_000,
  });
  const top = useQuery({ queryKey: ['players', '', 1], queryFn: () => api.players('', 1), staleTime: Infinity });

  const items: Item[] = [];
  if (parsed && isLine) {
    const path = parsed.path;
    const op = openings?.forPath(path);
    const data = dParsed && dParsed.path.join(' ') === path.join(' ') ? lineQ.data : undefined;
    items.push({
      sec: 'Line', label: fmtLine(path), hint: 'Explore', go: () => explore(path),
      sub: [op && `${op.eco} ${op.name}`, data ? `${nf(data.position.games)} games` : 'counting…', parsed.bad && `stopped at “${parsed.bad}”`].filter(Boolean).join(' · '),
    });
    if (data) {
      const cont = data.moves.reduce((a, m) => a + m.games, 0);
      data.moves.slice(0, 5).forEach((m) => items.push({
        sec: 'Most played next', label: plyLabel(path.length, m.san), sub: openings?.forPath(path.concat(m.san))?.name ?? '',
        pct: pct(m.games, cont), n: m.games, tally: m, go: () => explore(path.concat(m.san)),
      }));
    }
  } else if ([...t].length >= 2) {
    openings?.search(t, 5).forEach((o) => items.push({
      sec: 'Openings', label: `${o[0]} · ${o[1]}`, sub: fmtLine(o[2].split(' ')), go: () => explore(o[2].split(' ')),
    }));
    if (dt === t) playersQ.data?.players.forEach((p) => items.push({
      sec: 'Players', label: p.username, sub: `${nf(p.games)} ${p.games === 1 ? 'game' : 'games'}`, hint: 'Open profile',
      go: () => navigate(`/players/${encodeURIComponent(p.username)}`),
    }));
    if ([...t].length <= 100) items.push({
      sec: 'Games', label: `Search all games for “${t}”`, sub: 'Player name starts with, or opening name contains, this text',
      hint: 'Opens on the Games page', go: () => runSearch({ text: t }),
    });
  }
  const dropOpen = focus && items.length > 0 && !adv;
  const idx = Math.min(active, Math.max(0, items.length - 1));

  useEffect(() => {
    const onDown = (e: MouseEvent) => { if (!boxRef.current?.contains(e.target as Node)) setFocus(false); };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, []);

  const choose = (it: Item | undefined) => {
    if (!it) return;
    setFocus(false);
    inputRef.current?.blur();
    it.go();
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (items.length) setActive((idx + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length);
    } else if (e.key === 'Enter') choose(items[idx]);
    else if (e.key === 'Escape') { setFocus(false); setAdv(false); inputRef.current?.blur(); }
  };
  const hints = ['e4 e5 Nf3 Nc6', 'd4 d5 c4', 'Sicilian Defense', 'C50', ...(top.data?.[0] ? [top.data[0].username] : [])];

  let sec = '';
  return (
    <>
      <Reveal className="sbox" base={850}>
        <div ref={boxRef}>
          <div className="srow">
            <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"><circle cx="8" cy="8" r="5.2" /><path d="M12 12l3.6 3.6" /></svg>
            <input ref={inputRef} autoComplete="off" spellCheck={false} placeholder="Try  e4 e5 Nf3,  Sicilian,  C50,  or a player name" aria-label="Search"
              value={text} onChange={(e) => { setText(e.target.value); setActive(0); setFocus(true); }} onFocus={() => setFocus(true)} onKeyDown={onKey} />
            <button className={`btn sm${adv ? ' on' : ''}`} id="advBtn" onClick={() => setAdv(!adv)}>Advanced <span className="caret">▾</span></button>
            <button className="btn dark" onClick={() => (t ? choose(items[idx]) : inputRef.current?.focus())}>Search</button>
          </div>
          <div className={`fold${dropOpen ? ' open' : ''}`}><div><div style={{ padding: '0 8px 8px' }}>
            {items.map((it, i) => {
              const head = it.sec !== sec ? <div className="dsec">{(sec = it.sec)}</div> : null;
              return (
                <div key={i}>
                  {head}
                  <div className={`ditem${i === idx ? ' on' : ''}`} onMouseMove={() => i !== idx && setActive(i)} onMouseDown={(e) => { e.preventDefault(); choose(it); }}>
                    <span className="lb">{it.label}</span>
                    <span className="sb">{it.sub ?? ''}</span>
                    <span className="rt">
                      {it.tally && <ResultBar t={it.tally} />}
                      {it.n != null && <span className="tnum">{nf(it.n)}{it.pct ? '' : ' games'}</span>}
                      {it.pct && <span className="pct tnum">{it.pct}</span>}
                      {it.hint && i === idx && <span className="kbd">↵ {it.hint}</span>}
                    </span>
                  </div>
                </div>
              );
            })}
          </div></div></div>
          <div className={`fold${adv ? ' open' : ''}`}><div><div className="pad">
            {adv && <AdvancedForm onRun={(qy) => { setAdv(false); runSearch(qy); }} />}
          </div></div></div>
        </div>
      </Reveal>
      <Reveal className="hints" base={1000}>
        {hints.map((h) => (
          <button key={h} className="hint" onClick={() => { setText(h); setActive(0); setFocus(true); inputRef.current?.focus(); }}>{h}</button>
        ))}
      </Reveal>
    </>
  );
}

const CLS = [['bullet', 'Bullet'], ['blitz', 'Blitz'], ['rapid', 'Rapid'], ['classical', 'Classical']];
const RES = [['1-0', 'White wins'], ['1/2-1/2', 'Draw'], ['0-1', 'Black wins']];
const END = [['checkmate', 'Checkmate'], ['resignation', 'Resignation'], ['time', 'Time']];

interface Form {
  player: string; side: string; opponent: string; opening: string; eco1: string; eco2: string; line: string;
  turn: string; turnColor: string; turnMove: string; r1: string; r2: string; rb: string; d1: string; d2: string;
  cls: string[]; tc: string; res: string[]; end: string[]; l1: string; l2: string; ev: boolean; up: boolean;
}
const EMPTY: Form = {
  player: '', side: 'either', opponent: '', opening: '', eco1: '', eco2: '', line: '', turn: '', turnColor: 'white', turnMove: '',
  r1: '', r2: '', rb: 'avg', d1: '', d2: '', cls: [], tc: '', res: [], end: [], l1: '', l2: '', ev: false, up: false,
};

function toQuery(f: Form): { query: GameQuery; lineBad: string | null } {
  const q: GameQuery = {};
  const set = (k: string, v: string) => { if (v.trim()) q[k] = v.trim(); };
  set('player', f.player);
  if (f.player.trim() && f.side !== 'either') q.side = f.side;
  set('opponent', f.opponent);
  set('opening', f.opening);
  set('ecoFrom', f.eco1.toUpperCase());
  set('ecoTo', f.eco1.trim() ? f.eco2.toUpperCase() : '');
  let lineBad: string | null = null;
  if (f.line.trim()) {
    const r = parseLine(f.line);
    lineBad = r.bad;
    if (r.path.length) q.line = r.path.join(' ');
  }
  if (f.turn.trim() && f.turnMove.trim()) {
    q.turn = f.turn.trim();
    q.turnColor = f.turnColor;
    q.turnMove = f.turnMove.trim();
  }
  set('ratingMin', f.r1);
  set('ratingMax', f.r2);
  if (f.r1.trim() || f.r2.trim()) q.ratingOf = f.rb;
  set('dateFrom', f.d1);
  set('dateTo', f.d2);
  if (f.cls.length) q.timeClass = f.cls.join(',');
  set('timeControl', f.tc);
  if (f.res.length) q.result = f.res.join(',');
  if (f.end.length) q.endedBy = f.end.join(',');
  set('movesMin', f.l1);
  set('movesMax', f.l2);
  if (f.ev) q.analysed = 'true';
  if (f.up) q.uploaded = 'true';
  return { query: q, lineBad };
}

function AdvancedForm({ onRun }: { onRun: (q: GameQuery) => void }) {
  const [f, setF] = useState<Form>(EMPTY);
  const up = (patch: Partial<Form>) => setF({ ...f, ...patch });
  const toggle = (k: 'cls' | 'res' | 'end', v: string) => up({ [k]: f[k].includes(v) ? f[k].filter((x) => x !== v) : [...f[k], v] });
  const { query, lineBad } = toQuery(f);
  const key = useDebounced(JSON.stringify(query), 400);
  const count = useQuery({ queryKey: ['count', key], queryFn: () => api.gameCount(JSON.parse(key)), staleTime: 60_000, retry: false });
  // The count endpoint caps at 10,000; the explorer start position counts every game
  const allQ = useExplorer({});
  const all = { data: allQ.data?.scopeGames };
  const seg = (k: 'side' | 'turnColor' | 'rb', opts: string[][]) => (
    <span className="seg">{opts.map(([v, l]) => <button key={v} className={f[k] === v ? 'on' : ''} onClick={() => up({ [k]: v })}>{l}</button>)}</span>
  );
  const chips = (k: 'cls' | 'res' | 'end', opts: string[][]) =>
    opts.map(([v, l]) => <button key={v} className={`chk${f[k].includes(v) ? ' on' : ''}`} onClick={() => toggle(k, v)}>{l}</button>);
  const digits = (v: string, n: number) => v.replace(/\D/g, '').slice(0, n);
  return (
    <>
      <div className="grid">
        <div className="f"><label>Player</label>
          <div className="row"><input className="in" placeholder="Username starts with…" value={f.player} maxLength={50} onChange={(e) => up({ player: e.target.value })} />
            {seg('side', [['either', 'Either'], ['white', 'White'], ['black', 'Black']])}</div></div>
        <div className="f"><label>Opponent</label><input className="in" placeholder="Username starts with… (optional)" maxLength={50} value={f.opponent} onChange={(e) => up({ opponent: e.target.value })} /></div>
        <div className="f"><label>Opening name</label><input className="in" placeholder="e.g. Sicilian Defense" maxLength={100} value={f.opening} onChange={(e) => up({ opening: e.target.value })} /></div>
        <div className="f"><label>ECO code or range</label>
          <div className="row"><input className="in" placeholder="C50" maxLength={3} value={f.eco1} onChange={(e) => up({ eco1: e.target.value })} /><span className="dash">to</span>
            <input className="in" placeholder="optional" maxLength={3} value={f.eco2} onChange={(e) => up({ eco2: e.target.value })} /></div></div>
        <div className="f full"><label>Game starts with these moves</label><input className="in" placeholder="e.g. 1. e4 e5 2. Nf3 Nc6" spellCheck={false} value={f.line} onChange={(e) => up({ line: e.target.value })} /></div>
        <div className="f full"><label>A specific move on a specific turn</label>
          <div className="row"><span style={{ color: 'var(--muted)' }}>Turn</span>
            <input className="in sm" inputMode="numeric" placeholder="9" value={f.turn} onChange={(e) => up({ turn: digits(e.target.value, 4) })} />
            {seg('turnColor', [['white', 'White'], ['black', 'Black']])}
            <input className="in" placeholder="Move, e.g. O-O or Nf6" spellCheck={false} maxLength={10} value={f.turnMove} onChange={(e) => up({ turnMove: e.target.value })} /></div></div>
        <div className="f"><label>Rating</label>
          <div className="row"><input className="in" inputMode="numeric" placeholder="Min" value={f.r1} onChange={(e) => up({ r1: digits(e.target.value, 4) })} /><span className="dash">–</span>
            <input className="in" inputMode="numeric" placeholder="Max" value={f.r2} onChange={(e) => up({ r2: digits(e.target.value, 4) })} />
            {seg('rb', [['avg', 'Avg'], ['white', 'W'], ['black', 'B']])}</div></div>
        <div className="f"><label>Date played</label>
          <div className="row"><input className="in" type="date" value={f.d1} onChange={(e) => up({ d1: e.target.value })} /><span className="dash">–</span>
            <input className="in" type="date" value={f.d2} onChange={(e) => up({ d2: e.target.value })} /></div></div>
        <div className="f full"><label>Time control</label>
          <div className="chips">{chips('cls', CLS)}<input className="in" style={{ width: 150 }} placeholder="Exact, e.g. 180+0" maxLength={20} value={f.tc} onChange={(e) => up({ tc: e.target.value })} /></div></div>
        <div className="f"><label>Result</label><div className="chips">{chips('res', RES)}</div></div>
        <div className="f"><label>Ended by</label><div className="chips">{chips('end', END)}</div></div>
        <div className="f"><label>Game length (moves)</label>
          <div className="row"><input className="in" inputMode="numeric" placeholder="Min" value={f.l1} onChange={(e) => up({ l1: digits(e.target.value, 4) })} /><span className="dash">–</span>
            <input className="in" inputMode="numeric" placeholder="Max" value={f.l2} onChange={(e) => up({ l2: digits(e.target.value, 4) })} /></div></div>
        <div className="f"><label>Extras</label><div className="chips">
          <button className={`chk${f.ev ? ' on' : ''}`} onClick={() => up({ ev: !f.ev })}>Has engine analysis</button>
          <button className={`chk${f.up ? ' on' : ''}`} onClick={() => up({ up: !f.up })}>Uploaded games only</button></div></div>
      </div>
      <div className="adv-foot">
        <span className="cnt">
          {lineBad ? <span style={{ color: 'var(--bad)' }}>“{lineBad}” isn’t a legal move in that line</span>
            : count.error ? <span style={{ color: 'var(--bad)' }}>{(count.error as Error).message}</span>
            : count.data ? <><b className="tnum">{count.data.capped ? 'More than ' : ''}{nf(count.data.total)}</b> of {all.data != null ? nf(all.data) : '…'} games match</>
            : 'Counting…'}
        </span>
        <div className="row">
          <button className="btn" onClick={() => setF(EMPTY)}>Reset</button>
          <button className="btn dark" disabled={!!lineBad} onClick={() => onRun(query)}>Show games</button>
        </div>
      </div>
    </>
  );
}
