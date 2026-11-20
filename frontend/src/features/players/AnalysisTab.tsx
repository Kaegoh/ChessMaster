import { useMemo, useRef, useState, type ReactNode } from 'react';
import type { AnalysedGame, PlayerAnalysis, QualityGroup } from '../../api/types';
import { cap, nf } from '../../components/bits';
import { Dither, useSize } from '../../components/Charts';
import { useApp } from '../../context';
import { Pager } from '../games/Pager';
import { axisFloor, nearestIndex, shares } from './analysis';
import { DataTable, useSorted, type Col } from './DataTable';
import { fday, fixed, ftime, pc, share } from './format';
import { Kpi, PlayerLink, Swatch } from './parts';

const PAGE = 20;
// Above this many games the per-game dots would run together
const DOTS_UP_TO = 60;
const M = { l: 40, r: 14, t: 14, b: 26 };
const QUALITY_WORD = { best: 'Best', good: 'Good', inaccuracy: 'Inaccuracy', mistake: 'Mistake', blunder: 'Blunder' };
const QUALITY_TIP = {
  best: 'Lost under 2 win-chance points', good: 'Lost 2 to 5 points', inaccuracy: 'Lost 5 to 10 points',
  mistake: 'Lost 10 to 15 points', blunder: 'Lost 15 points or more',
};
const PHASE_TIP = { opening: 'Plies 1 to 20 (the first 10 moves)', middlegame: 'Plies 21 to 60 (moves 11 to 30)', endgame: 'Ply 61 onward (from move 31)' };
const OUT_WORD = { won: 'Won', drew: 'Drew', lost: 'Lost' };
const RESULT_TEXT: Record<string, string> = { '1-0': '1–0', '0-1': '0–1', '1/2-1/2': '½–½', '*': '' };

// One labelled bar: a share or an accuracy out of 100
function Meter({ label, value, text, tip, bad }: { label: ReactNode; value: number | null; text: string; tip?: string; bad?: boolean }) {
  return (
    <div className="meter" title={tip}>
      <span className="lb">{label}</span>
      <div className="abar"><i className={bad ? 'bad' : ''} style={{ width: `${Math.max(0, Math.min(100, value ?? 0))}%` }} /></div>
      <span className="rt">{text}</span>
    </div>
  );
}

const groupTip = (g: QualityGroup) => `${nf(g.games)} ${g.games === 1 ? 'game' : 'games'} · average centipawn loss ${fixed(g.acpl, 0)} · ${fixed(g.blunders, 2)} blunders per game`;

// The Analysis tab of a player page: move quality over the games that carry engine scores (design 5.6)
export function AnalysisTab({ a, bar }: { a: PlayerAnalysis; bar: ReactNode }) {
  const { openGame } = useApp();
  const o = a.overall;
  const [pageNo, setPageNo] = useState(1);
  const cols: Col<AnalysedGame>[] = [
    { k: 't', label: 'Played (UTC)', w: 126, v: (g) => g.playedAt, h: (g) => <span className="dim">{ftime(g.playedAt)}</span> },
    { k: 'c', label: 'As', w: 70, v: (g) => g.colour, h: (g) => <><Swatch colour={g.colour} /> {cap(g.colour)}</> },
    { k: 'opp', label: 'Opponent', v: (g) => g.opponent.toLowerCase(), h: (g) => <PlayerLink name={g.opponent} /> },
    { k: 'out', label: 'Result', w: 104, v: (g) => g.outcome, h: (g) => (g.outcome
      ? <span className={`resp ${g.outcome[0]}`}><i />{OUT_WORD[g.outcome]} <small>{RESULT_TEXT[g.result]}</small></span>
      : <span className="fnt">Unfinished</span>) },
    { k: 'cls', label: 'Time class', w: 100, v: (g) => g.timeClass, h: (g) => <span className="dim">{g.timeClass ? cap(g.timeClass) : '–'}</span> },
    { k: 'acc', label: 'Accuracy', num: true, w: 84, v: (g) => g.accuracy, h: (g) => <b className="semi">{pc(g.accuracy)}</b> },
    { k: 'acpl', label: 'ACPL', num: true, w: 64, tip: 'Average centipawn loss', v: (g) => g.acpl, h: (g) => fixed(g.acpl, 0) },
    { k: 'in', label: '?!', num: true, w: 48, tip: 'Inaccuracies', v: (g) => g.inaccuracies, h: (g) => g.inaccuracies },
    { k: 'mi', label: '?', num: true, w: 48, tip: 'Mistakes', v: (g) => g.mistakes, h: (g) => g.mistakes },
    { k: 'bl', label: '??', num: true, w: 48, tip: 'Blunders', v: (g) => g.blunders, h: (g) => (g.blunders ? <span className="loss">{g.blunders}</span> : 0) },
    { k: 'mv', label: 'Judged moves', num: true, w: 104, tip: 'This player’s moves with an engine score before and after', v: (g) => g.moves, h: (g) => g.moves },
  ];
  const { sorted, sort, onSort } = useSorted(cols, a.series, { k: 't', dir: -1 });
  const pages = Math.max(1, Math.ceil(sorted.length / PAGE));
  const at = Math.min(pageNo, pages);
  const page = sorted.slice((at - 1) * PAGE, at * PAGE);

  if (!o.games) {
    return (
      <>
        <div className="tabhead">{bar}</div>
        <div className="blank">
          <h3>No engine analysis for {a.username}</h3>
          None of this player’s {nf(a.totalGames)} {a.totalGames === 1 ? 'game' : 'games'} carries engine scores, so there is nothing to judge.
          About one game in ten in the dataset has them.
        </div>
      </>
    );
  }
  const judged = a.quality.reduce((n, q) => n + q.moves, 0);
  const pcts = shares(a.quality.map((q) => q.moves));
  const extreme = (g: AnalysedGame | null) => (g
    ? <button className="slink" title="Open this game" onClick={() => openGame(g.gameId)}>vs {g.opponent} · {fday(g.playedAt)}</button>
    : 'needs a game with 10+ judged moves');
  return (
    <>
      <div className="tabhead">{bar}</div>
      <div className="kpis">
        <Kpi k="Accuracy" v={pc(o.accuracy)} s={`mean of ${nf(o.games)} ${o.games === 1 ? 'game' : 'games'}`} />
        <Kpi k="Average centipawn loss" v={fixed(o.acpl, 0)} s="per move, lower is better" />
        <Kpi k="Blunders per game" v={fixed(o.blunders, 2)} s={`mistakes ${fixed(o.mistakes, 2)} · inaccuracies ${fixed(o.inaccuracies, 2)}`} />
        <Kpi k="Engine-analysed games" v={`${nf(a.analysedGames)} of ${nf(a.totalGames)}`} s={`${share(a.analysedGames, a.totalGames, 1)} of this player’s games`} />
        <Kpi k="Best game" v={a.best ? pc(a.best.accuracy) : '–'} s={extreme(a.best)} />
        <Kpi k="Worst game" v={a.worst && a.worst.gameId !== a.best?.gameId ? pc(a.worst.accuracy) : '–'} s={a.worst && a.worst.gameId !== a.best?.gameId ? extreme(a.worst) : extreme(null)} />
      </div>
      <div className="anagrid">
        <Trend games={a.series} />
        <div className="anaside">
          <div className="mgroup">
            <h4>Move quality<em>share of {nf(judged)} judged moves</em></h4>
            {a.quality.map((q, i) => (
              <Meter key={q.label} label={QUALITY_WORD[q.label]} value={pcts[i]} text={pcts[i].toFixed(pcts[i] < 10 ? 1 : 0) + '%'} bad={q.label === 'blunder'}
                tip={`${QUALITY_TIP[q.label]}: ${nf(q.moves)} moves`} />
            ))}
          </div>
          <div className="mgroup">
            <h4>By colour<em>accuracy</em></h4>
            {(['white', 'black'] as const).map((c) => (
              <Meter key={c} label={<><Swatch colour={c} /> {cap(c)}</>} value={a.byColour[c].accuracy} text={pc(a.byColour[c].accuracy)} tip={groupTip(a.byColour[c])} />
            ))}
          </div>
          <div className="mgroup">
            <h4>By game phase<em>accuracy</em></h4>
            {a.byPhase.map((p) => (
              <Meter key={p.phase} label={cap(p.phase)} value={p.accuracy} text={pc(p.accuracy)}
                tip={`${PHASE_TIP[p.phase]}: ${nf(p.moves)} moves · average centipawn loss ${fixed(p.acpl, 0)} · ${nf(p.blunders)} blunders`} />
            ))}
          </div>
          {a.byTimeClass.length > 1 && (
            <div className="mgroup">
              <h4>By time class<em>accuracy</em></h4>
              {a.byTimeClass.map((c) => (
                <Meter key={c.timeClass ?? '-'} label={c.timeClass ? cap(c.timeClass) : 'No clock'} value={c.accuracy} text={pc(c.accuracy)} tip={groupTip(c)} />
              ))}
            </div>
          )}
        </div>
      </div>
      <DataTable cols={cols} rows={page} rowKey={(g) => g.gameId} minWidth={980} sort={sort} onSort={(c) => { onSort(c); setPageNo(1); }} onRow={(g) => openGame(g.gameId)} empty="No analysed games." />
      <div className="tfoot">
        <span>
          {nf(a.analysedGames)} of {nf(a.totalGames)} games have engine analysis{a.limited ? `; the figures cover the newest ${nf(a.gamesLimit)}` : ''}.
          {' '}Judgements and accuracy use Lichess’s win-chance formulas; a game’s accuracy here is the plain mean of its moves, so lichess.org shows slightly different figures.
          {' '}Phases: opening to move 10, middlegame to move 30, then endgame. Click a game to open it.
        </span>
        {pages > 1 ? <Pager page={at} pages={pages} hasNext={at < pages} busy={false} onPrev={() => setPageNo(at - 1)} onNext={() => setPageNo(at + 1)} /> : <span />}
      </div>
    </>
  );
}

// Accuracy game by game, oldest first: one point per game, joined, with the player's mean as a reference line
function Trend({ games }: { games: AnalysedGame[] }) {
  const { openGame } = useApp();
  const box = useRef<HTMLDivElement>(null);
  const { w: W, h: H } = useSize(box);
  const [hover, setHover] = useState<number | null>(null);
  const n = games.length;
  const ys = useMemo(() => games.map((g) => g.accuracy), [games]);
  const mean = n ? ys.reduce((a, b) => a + b, 0) / n : 0;
  const lo = axisFloor(ys);
  const pw = W - M.l - M.r, ph = H - M.t - M.b;
  const ok = n >= 2 && pw > 0 && ph > 0;
  const X = (i: number) => M.l + (i * pw) / (n - 1);
  const Y = (v: number) => M.t + ph * (1 - (v - lo) / (100 - lo));
  const at = (e: React.MouseEvent) => (box.current ? nearestIndex(e.clientX - box.current.getBoundingClientRect().left - M.l, pw, n) : 0);
  const hg = hover != null && hover < n ? games[hover] : null;
  const path = ok ? ys.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(' ') : '';
  const ticks = [lo, lo + (100 - lo) / 2, 100];
  const dates: ReactNode[] = [];
  if (ok) {
    let lastLabel = '', lastX = -99;
    for (let k = 0; k <= 4; k++) {
      const i = Math.round((k * (n - 1)) / 4), label = fday(games[i].playedAt), x = X(i);
      if (label === lastLabel || x - lastX < 52) continue;
      lastLabel = label; lastX = x;
      dates.push(<text key={k} x={x} y={H - 7} textAnchor={k === 0 ? 'start' : k === 4 ? 'end' : 'middle'} fontSize="11" fill="#98a1b0">{label}</text>);
    }
  }
  return (
    <div className="anatrend">
      <div className="cline">
        <span><b>Accuracy by game</b></span>
        {ok ? <><span>{nf(n)} games, oldest first</span><span>one point per game · dashed line: mean <b>{pc(mean)}</b></span></>
          : <span>{n === 1 ? `one analysed game, ${pc(ys[0])}` : 'no analysed games'}</span>}
      </div>
      <div className="chartbox" ref={box}>
        {W > 0 && H > 0 && (
          <svg width={W} height={H} fontFamily="inherit">
            {!ok ? <text x={W / 2} y={H / 2} textAnchor="middle" fontSize="13" fill="#667085">A trend needs at least two analysed games.</text> : (
              <>
                {ticks.map((v) => (
                  <g key={v}>
                    <line x1={M.l} x2={W - M.r} y1={Y(v)} y2={Y(v)} stroke="rgba(16,24,48,.07)" />
                    <text x={M.l - 8} y={Y(v) + 4} textAnchor="end" fontSize="11" fill="#98a1b0" style={{ fontVariantNumeric: 'tabular-nums' }}>{Math.round(v)}%</text>
                  </g>
                ))}
                <Dither poly={`${X(0)},${M.t + ph} ${path} ${X(n - 1)},${M.t + ph}`} yMin={Math.min(...ys.map(Y))} yMax={M.t + ph} base={M.t + ph} set="b" />
                <line x1={M.l} x2={W - M.r} y1={Y(mean)} y2={Y(mean)} stroke="rgba(16,24,48,.38)" strokeWidth="1" strokeDasharray="4 4" />
                <polyline points={path} fill="none" stroke="#2f6bf0" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
                {n <= DOTS_UP_TO && games.map((g, i) => <circle key={g.gameId} cx={X(i)} cy={Y(g.accuracy)} r="3" fill="#fff" stroke="#2f6bf0" strokeWidth="1.8" />)}
                {dates}
                {hg && (
                  <>
                    <line x1={X(hover!)} x2={X(hover!)} y1={M.t} y2={M.t + ph} stroke="rgba(16,24,48,.3)" strokeWidth="1" />
                    <circle cx={X(hover!)} cy={Y(Math.max(lo, hg.accuracy))} r="4" fill="#fff" stroke="#2f6bf0" strokeWidth="2" />
                  </>
                )}
                <rect x={M.l} y={M.t} width={pw} height={ph} fill="transparent" style={{ cursor: 'pointer' }}
                  onMouseMove={(e) => setHover(at(e))} onMouseLeave={() => setHover(null)} onClick={(e) => openGame(games[at(e)].gameId)} />
              </>
            )}
          </svg>
        )}
        {hg && ok && (
          <div className="tip" style={tipPlace(X(hover!), Y(Math.max(lo, hg.accuracy)), W)}>
            <b>{pc(hg.accuracy)}</b> <span>· {ftime(hg.playedAt)}</span><br />
            {hg.outcome ? OUT_WORD[hg.outcome] : 'Unfinished'} vs {hg.opponent} as {cap(hg.colour)} <span>· ACPL {fixed(hg.acpl, 0)} · {hg.blunders} {hg.blunders === 1 ? 'blunder' : 'blunders'}</span>
          </div>
        )}
      </div>
    </div>
  );
}

// Centred over the point, kept inside the chart
function tipPlace(x: number, y: number, W: number): React.CSSProperties {
  const half = 150;
  const style: React.CSSProperties = { top: Math.max(0, y - 58), opacity: 1 };
  if (x < half) style.left = 4;
  else if (x > W - half) style.right = 4;
  else { style.left = x; style.transform = 'translateX(-50%)'; }
  return style;
}
