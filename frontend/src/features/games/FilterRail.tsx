import { useEffect, useRef, useState } from 'react';
import type { GameQuery } from '../../api/types';
import { nf, ResultBar } from '../../components/bits';
import { useDraft } from '../../components/hooks';
import { parseLine } from '../../chess/line';
import { ecoCode, ENDINGS, ENDING_LABEL, lineText, RESULT_LABEL, TIME_CLASSES } from './filters';

// Unfiltered totals shown beside the options while no filter is set
export interface RailCounts {
  timeClass: Record<string, number | undefined>;
  result: { white: number; draws: number; black: number } | null;
  analysed: number | undefined;
}

interface Props {
  query: GameQuery;
  active: number;
  open: boolean;
  // Typed text replaces the history entry; a click adds one
  onPatch: (patch: Record<string, string>, typed?: boolean) => void;
  onReset: () => void;
  // Goes up on every reset, which also clears the choices kept here
  resets: number;
  counts: RailCounts | null;
  // What the Lichess games in the database cover, e.g. "1 Jan to 31 Jan 2025"
  covers: string | null;
  period: { from: string | null; to: string | null } | null;
}

const onlyDigits = (n: number) => (t: string) => t.replace(/\D/g, '').slice(0, n).replace(/^0+(?=\d)/, '');
const cap = (s: string) => s[0].toUpperCase() + s.slice(1);
// A date box reports half-typed years (0002, 0020, ...): only a whole date is applied
const fullDay = (t: string) => (/^[12]\d{3}-\d{2}-\d{2}$/.test(t) ? t : '');

interface TextProps {
  value: string;
  onCommit: (v: string) => void;
  norm?: (t: string) => string;
  // Applied to each keystroke (digits only, for example)
  mask?: (t: string) => string;
  placeholder?: string;
  label: string;
  maxLength?: number;
  numeric?: boolean;
  type?: 'text' | 'date';
  min?: string;
  max?: string;
  disabled?: boolean;
  style?: React.CSSProperties;
  onText?: (t: string) => void;
}

// A filter text box: applies once typing pauses, or at once on Enter
function Text({ value, onCommit, norm, mask, placeholder, label, maxLength, numeric, type = 'text', min, max, disabled, style, onText }: TextProps) {
  const d = useDraft(value, onCommit, norm);
  return (
    <input
      className={`in${value ? ' set' : ''}`} type={type} min={min} max={max} placeholder={placeholder} aria-label={label} maxLength={maxLength} disabled={disabled} style={style}
      inputMode={numeric ? 'numeric' : undefined} autoComplete="off" spellCheck={false} value={d.text}
      onChange={(e) => { const t = mask ? mask(e.target.value) : e.target.value; d.setText(t); onText?.(t); }}
      onKeyDown={(e) => { if (e.key === 'Enter') d.flush(); }}
    />
  );
}

function Seg({ value, options, onChange, wide, label }: { value: string; options: Array<[string, string]>; onChange: (v: string) => void; wide?: boolean; label: string }) {
  return (
    <span className={`seg${wide ? ' wide' : ''}`} role="group" aria-label={label}>
      {options.map(([k, l]) => <button key={k} className={k === value ? 'on' : ''} aria-pressed={k === value} onClick={() => onChange(k)}>{l}</button>)}
    </span>
  );
}

// "A move on a given turn" needs its three parts together, so they are kept here until both boxes are filled
function TurnFilter({ query, onPatch }: Pick<Props, 'query' | 'onPatch'>) {
  const url = `${query.turn ?? ''}|${query.turnColor ?? ''}|${query.turnMove ?? ''}`;
  const [turn, setTurn] = useState(query.turn ?? '');
  const [color, setColor] = useState(query.turnColor ?? 'white');
  const [move, setMove] = useState(query.turnMove ?? '');
  const [sent, setSent] = useState(url);
  // Filters changed from outside (a chip removed, the back button)
  useEffect(() => {
    if (url === sent) return;
    setSent(url);
    setTurn(query.turn ?? '');
    setColor(query.turnColor ?? 'white');
    setMove(query.turnMove ?? '');
  }, [url]); // eslint-disable-line react-hooks/exhaustive-deps
  const full = turn && move.trim() ? `${turn}|${color}|${move.trim()}` : '||';
  useEffect(() => {
    if (full === sent) return;
    const t = setTimeout(() => {
      setSent(full);
      const [a, b, c] = full.split('|');
      onPatch({ turn: a, turnColor: b, turnMove: c }, true);
    }, 400);
    return () => clearTimeout(t);
  }, [full, sent]); // eslint-disable-line react-hooks/exhaustive-deps
  const half = (turn && !move.trim()) || (!turn && move.trim());
  return (
    <>
      <div className="row">
        <input className={`in${query.turn ? ' set' : ''}`} style={{ width: 52, flex: 'none' }} placeholder="Turn" aria-label="Turn number" inputMode="numeric"
          value={turn} onChange={(e) => setTurn(onlyDigits(3)(e.target.value))} />
        <Seg label="Side to move" value={color} options={[['white', 'W'], ['black', 'B']]} onChange={setColor} />
        <input className={`in${query.turnMove ? ' set' : ''}`} placeholder="e.g. O-O" aria-label="Move played on that turn" maxLength={10} spellCheck={false} autoComplete="off"
          value={move} onChange={(e) => setMove(e.target.value)} />
      </div>
      {half && <div className="sub">Fill in both the turn and the move.</div>}
    </>
  );
}

// The filter rail of the Games page: every group visible, each change applied as it is made
export function FilterRail({ query: q, active, open, onPatch, onReset, resets, counts, covers, period }: Props) {
  const typed = (k: string) => (v: string) => onPatch({ [k]: v }, true);
  const has = (k: string, v: string) => (q[k] ?? '').split(',').includes(v);
  const toggle = (k: string, v: string) => onPatch({ [k]: has(k, v) ? q[k].split(',').filter((x) => x !== v).join(',') : [q[k], v].filter(Boolean).join(',') });
  const chk = (k: string, v: string, label: string, n?: number) => (
    <button key={v} className={`chk${has(k, v) ? ' on' : ''}`} aria-pressed={has(k, v)} onClick={() => toggle(k, v)}>
      {label}{n != null && <small>{nf(n)}</small>}
    </button>
  );
  const flag = (k: string, label: string, n?: number) => (
    <button className={`chk${q[k] === 'true' ? ' on' : ''}`} aria-pressed={q[k] === 'true'} onClick={() => onPatch({ [k]: q[k] === 'true' ? '' : 'true' })}>
      {label}{n != null && <small>{nf(n)}</small>}
    </button>
  );

  // Choices that only mean something beside another filter are kept here until that filter is set
  const [side, setSide] = useState(q.side ?? 'either');
  useEffect(() => { if (q.player) setSide(q.side ?? 'either'); }, [q.player, q.side]);
  const [rof, setRof] = useState(q.ratingOf ?? 'avg');
  useEffect(() => { if (q.ratingMin || q.ratingMax) setRof(q.ratingOf ?? 'avg'); }, [q.ratingMin, q.ratingMax, q.ratingOf]);
  const seenResets = useRef(resets);
  useEffect(() => {
    if (seenResets.current === resets) return;
    seenResets.current = resets;
    setSide('either');
    setRof('avg');
  }, [resets]);
  const [ecoText, setEcoText] = useState('');
  useEffect(() => { setEcoText(''); }, [q.ecoFrom]);
  const [lineBad, setLineBad] = useState<string | null>(null);
  useEffect(() => { if (!q.line) setLineBad(null); }, [q.line]);
  const sideOf = side === 'either' ? '' : side;
  const rofOf = rof === 'avg' ? '' : rof;
  const day = (iso: string | null | undefined) => iso?.slice(0, 10);

  return (
    <aside className={`card rail${open ? ' open' : ''}`} aria-label="Filters">
      <div className="rh">
        <b>Filters</b>{active > 0 && <span className="n">{active}</span>}
        <button className="link" disabled={!active && !Object.keys(q).length} onClick={onReset}>Reset</button>
      </div>

      <div className="fg">
        <h4>Players</h4>
        <div className="lbl">Player</div>
        <Text label="Player" placeholder="Username starts with…" maxLength={50} value={q.player ?? ''} onCommit={(v) => onPatch({ player: v, side: sideOf }, true)} />
        <div className="row">
          <Seg wide label="Player's colour" value={side} options={[['either', 'Either colour'], ['white', 'White'], ['black', 'Black']]}
            onChange={(v) => { setSide(v); if (q.player) onPatch({ side: v === 'either' ? '' : v }); }} />
        </div>
        <div className="lbl">Opponent</div>
        <Text label="Opponent" placeholder="Username starts with… (optional)" maxLength={50} value={q.opponent ?? ''} onCommit={typed('opponent')} />
        {(q.player || q.opponent) && (
          <div className="chips" style={{ marginTop: 6 }}>
            <button className={`chk${q.exact === 'true' ? ' on' : ''}`} aria-pressed={q.exact === 'true'} title="Match the whole username instead of its start"
              onClick={() => onPatch({ exact: q.exact === 'true' ? '' : 'true' })}>Whole usernames only</button>
          </div>
        )}
      </div>

      <div className="fg">
        <h4>Opening</h4>
        <Text label="Opening name" placeholder="Name contains, e.g. Sicilian" maxLength={100} value={q.opening ?? ''} onCommit={typed('opening')} />
        <div className="row">
          <Text label="ECO code, or the start of a range" placeholder="ECO, e.g. C50" maxLength={3} value={q.ecoFrom ?? ''} norm={ecoCode} onText={setEcoText}
            onCommit={(v) => onPatch(v ? { ecoFrom: v } : { ecoFrom: '', ecoTo: '' }, true)} />
          <span className="dash">to</span>
          <Text label="End of the ECO range" placeholder="optional" maxLength={3} value={q.ecoTo ?? ''} norm={ecoCode} disabled={!q.ecoFrom} onCommit={typed('ecoTo')} />
        </div>
        {ecoText.trim() && !ecoCode(ecoText) && <div className="sub bad">ECO codes run from A00 to E99.</div>}
      </div>

      <div className="fg">
        <h4>Moves</h4>
        <div className="lbl">Game starts with</div>
        <Text label="Game starts with these moves" placeholder="1. e4 e5 2. Nf3 Nc6" value={q.line ?? ''} norm={lineText}
          onText={(t) => setLineBad(t.trim() ? parseLine(t).bad : null)} onCommit={typed('line')} />
        {lineBad && <div className="sub bad">“{lineBad}” isn’t a legal move there. Using the line up to that point.</div>}
        <div className="lbl">A move on a given turn</div>
        <TurnFilter query={q} onPatch={onPatch} />
      </div>

      <div className="fg">
        <h4>Rating</h4>
        <div className="row">
          <Text label="Minimum rating" placeholder="Min" numeric mask={onlyDigits(4)} value={q.ratingMin ?? ''} onCommit={(v) => onPatch({ ratingMin: v, ratingOf: rofOf }, true)} />
          <span className="dash">–</span>
          <Text label="Maximum rating" placeholder="Max" numeric mask={onlyDigits(4)} value={q.ratingMax ?? ''} onCommit={(v) => onPatch({ ratingMax: v, ratingOf: rofOf }, true)} />
          <Seg label="Whose rating" value={rof} options={[['avg', 'Avg'], ['white', 'W'], ['black', 'B']]}
            onChange={(v) => { setRof(v); if (q.ratingMin || q.ratingMax) onPatch({ ratingOf: v === 'avg' ? '' : v }); }} />
        </div>
      </div>

      <div className="fg">
        <h4>Date played{!q.dateFrom && !q.dateTo && <em>All time</em>}</h4>
        <div className="row">
          <Text type="date" label="Played from" value={q.dateFrom ?? ''} norm={fullDay} min={day(period?.from)} max={q.dateTo || day(period?.to)} onCommit={typed('dateFrom')} />
          <span className="dash">–</span>
          <Text type="date" label="Played until" value={q.dateTo ?? ''} norm={fullDay} min={q.dateFrom || day(period?.from)} max={day(period?.to)} onCommit={typed('dateTo')} />
        </div>
        {covers && <div className="sub">The Lichess games here run from {covers} (UTC).</div>}
      </div>

      <div className="fg">
        <h4>Time control</h4>
        <div className="chips">{TIME_CLASSES.map((c) => chk('timeClass', c, cap(c), counts?.timeClass[c]))}</div>
        <Text label="Exact time control" placeholder="Exact, e.g. 180+0" maxLength={20} value={q.timeControl ?? ''} onCommit={typed('timeControl')} />
      </div>

      <div className="fg">
        <h4>Result</h4>
        {counts?.result && <div className="thinbar"><ResultBar t={counts.result} /></div>}
        <div className="chips">
          {chk('result', '1-0', RESULT_LABEL['1-0'], counts?.result?.white)}
          {chk('result', '1/2-1/2', RESULT_LABEL['1/2-1/2'], counts?.result?.draws)}
          {chk('result', '0-1', RESULT_LABEL['0-1'], counts?.result?.black)}
        </div>
      </div>

      <div className="fg">
        <h4>Ended by</h4>
        <div className="chips">{ENDINGS.map((e) => chk('endedBy', e, ENDING_LABEL[e]))}</div>
      </div>

      <div className="fg">
        <h4>Game length<em>full moves</em></h4>
        <div className="row">
          <Text label="Fewest moves" placeholder="Min" numeric mask={onlyDigits(4)} value={q.movesMin ?? ''} onCommit={typed('movesMin')} />
          <span className="dash">–</span>
          <Text label="Most moves" placeholder="Max" numeric mask={onlyDigits(4)} value={q.movesMax ?? ''} onCommit={typed('movesMax')} />
        </div>
      </div>

      <div className="fg">
        <h4>Extras</h4>
        <div className="chips">
          {flag('analysed', 'Has engine analysis', counts?.analysed)}
          {flag('uploaded', 'Uploaded games only')}
        </div>
      </div>
    </aside>
  );
}
