import { useMemo, useState, type ReactNode } from 'react';
import { keepPreviousData, useQuery, type UseQueryResult } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api } from '../../api/client';
import type { Breakdown, BreakdownBy, BreakdownRow, PlayerGameRow, PlayerStats } from '../../api/types';
import { cap, END_LABEL, ErrorBox, Loading, nf } from '../../components/bits';
import { useApp } from '../../context';
import { Spark } from '../../components/Charts';
import { Pager } from '../games/Pager';
import { AnalysisTab } from './AnalysisTab';
import { DataTable, useSorted, type Col } from './DataTable';
import { sample } from '../../components/dither';
import { dash, dayKey, fday, fixed, ftime, games as ngames, pc, rec, sgn, share } from './format';
import { Delta, Kpi, PlayerLink, playerPath, RecCell, Seg, Swatch, Who } from './parts';
import { scoreOf } from './series';
import { timeControlValue } from './sorting';
import { gamesParams, TIME_CLASSES, type ProfileState, type ProfileTab } from './urlState';

const PAGE = 20;
const RESULT_TEXT: Record<string, string> = { '1-0': '1–0', '0-1': '0–1', '1/2-1/2': '½–½', '*': '' };
const OUT_WORD = { won: 'Won', drew: 'Drew', lost: 'Lost' };
type BreakdownTab = Exclude<ProfileTab, 'games' | 'analysis'>;
const BY: Record<BreakdownTab, BreakdownBy> = { openings: 'opening', opponents: 'opponent', timeControls: 'timeControl', days: 'day' };
// The API returns at most this many groups
const GROUP_CAP = 1000;

interface TabProps {
  s: PlayerStats;
  st: ProfileState;
  set: (patch: Partial<ProfileState>) => void;
  search: (extra?: Record<string, string>) => void;
}

const score = (r: BreakdownRow) => <b className="semi">{pc(r.score, 0)}</b>;
const moves = (r: BreakdownRow) => fixed(r.avgMoves, 0);
const lastCol = (label: string): Col<BreakdownRow> => ({ k: 'last', label, num: true, w: 88, v: (r) => r.lastPlayed, h: (r) => <span className="dim">{fday(r.lastPlayed)}</span> });
const changeCol: Col<BreakdownRow> = {
  k: 'change', label: 'Rating ±', num: true, w: 80, tip: 'Sum of the rating changes over these games', v: (r) => r.ratingChange,
  h: (r) => <Delta n={r.ratingChange} text={sgn(r.ratingChange)} />,
};
const sumRec = (rows: BreakdownRow[]) => rows.reduce((a, r) => ({ won: a.won + r.won, drew: a.drew + r.drew, lost: a.lost + r.lost }), { won: 0, drew: 0, lost: 0 });
const finished = (r: BreakdownRow) => r.won + r.drew + r.lost;
const capped = (n: number) => (n >= GROUP_CAP ? `${nf(n)}+` : nf(n));

// Fetched when its tab is first opened, then kept
function useBreakdown(name: string, tab: BreakdownTab, active: ProfileTab) {
  return useQuery({ queryKey: ['playerBreakdown', name.toLowerCase(), BY[tab]], queryFn: () => api.playerBreakdown(name, BY[tab]), enabled: active === tab, staleTime: 60000 });
}

// Games, openings, opponents, time controls, days and analysis: a strip of figures above a table
export function PlayerTabs(props: TabProps) {
  const { s, st, set } = props;
  const name = s.username;
  const openings = useBreakdown(name, 'openings', st.tab), opponents = useBreakdown(name, 'opponents', st.tab);
  const timeControls = useBreakdown(name, 'timeControls', st.tab), days = useBreakdown(name, 'days', st.tab);
  // Move quality from the engine-analysed games, computed in MongoDB; fetched when the tab is first opened
  const analysis = useQuery({ queryKey: ['playerAnalysis', name.toLowerCase()], queryFn: () => api.playerAnalysis(name), enabled: st.tab === 'analysis', staleTime: 60000 });
  const count = (q: UseQueryResult<Breakdown>) => (q.data ? capped(q.data.items.length) : null);
  const tabs: Array<[ProfileTab, string, string | null]> = [
    ['games', 'Games', nf(s.games)], ['openings', 'Openings', count(openings)], ['opponents', 'Opponents', count(opponents)],
    ['timeControls', 'Time controls', count(timeControls)], ['days', 'Days', nf(s.summary.activeDays)],
    ['analysis', 'Analysis', analysis.data ? nf(analysis.data.overall.games) : null],
  ];
  const bar = (
    <div className="ptabs">
      {tabs.map(([k, label, n]) => (
        <button key={k} className={st.tab === k ? 'on' : ''} onClick={() => set({ tab: k })}>{label}{n != null && <span className="n">{n}</span>}</button>
      ))}
    </div>
  );
  const loaded = (q: UseQueryResult<Breakdown>, render: (rows: BreakdownRow[]) => ReactNode) =>
    q.data ? render(q.data.items) : <><div className="tabhead">{bar}</div>{q.error ? <ErrorBox error={q.error} retry={() => q.refetch()} /> : <Loading />}</>;
  return (
    <div className="card tabcard tcard">
      {st.tab === 'games' ? <GamesTab {...props} bar={bar} />
        : st.tab === 'openings' ? loaded(openings, (rows) => <OpeningsTab {...props} bar={bar} rows={rows} />)
        : st.tab === 'opponents' ? loaded(opponents, (rows) => <OpponentsTab {...props} bar={bar} rows={rows} />)
        : st.tab === 'timeControls' ? loaded(timeControls, (rows) => <TimeControlsTab {...props} bar={bar} rows={rows} />)
        : st.tab === 'days' ? loaded(days, (rows) => <DaysTab {...props} bar={bar} rows={rows} />)
        : analysis.data ? <AnalysisTab a={analysis.data} bar={bar} />
        : <><div className="tabhead">{bar}</div>{analysis.error ? <ErrorBox error={analysis.error} retry={() => analysis.refetch()} /> : <Loading />}</>}
    </div>
  );
}

function Head({ bar, children }: { bar: ReactNode; children?: ReactNode }) {
  return <div className="tabhead">{bar}<span className="sp" /><div className="tfilters">{children}</div></div>;
}

/* ---------- Games: filtered and paged by the server, newest first ---------- */

function GamesTab({ s, st, set, bar }: TabProps & { bar: ReactNode }) {
  const { openGame } = useApp();
  // The page restarts whenever the player or a filter changes
  const scope = [s.username.toLowerCase(), st.res, st.col, st.gcls].join('|');
  const [at, setAt] = useState({ scope, page: 1 });
  const page = at.scope === scope ? at.page : 1;
  const setPage = (n: number) => setAt({ scope, page: n });
  const q = useQuery({
    queryKey: ['playerGames', scope, page],
    queryFn: () => api.playerGames(s.username, gamesParams(st, (page - 1) * PAGE, PAGE)),
    placeholderData: keepPreviousData,
  });
  const first = q.data;
  const rows = first?.items ?? [];
  // The API pages up to offset 10,000
  const pages = first ? Math.max(1, Math.min(10000 / PAGE + 1, Math.ceil(first.total / PAGE))) : null;
  const from = (page - 1) * PAGE;
  const k = first?.summary;
  const cols: Col<PlayerGameRow>[] = [
    { k: 't', label: 'Played (UTC)', w: 126, h: (g) => <span className="dim">{ftime(g.playedAt)}</span> },
    { k: 'c', label: 'As', w: 70, h: (g) => <><Swatch colour={g.colour} /> {cap(g.colour)}</> },
    { k: 'opp', label: 'Opponent', w: 160, h: (g) => <PlayerLink name={g.opponent} /> },
    { k: 'or', label: 'Rated', num: true, w: 62, tip: 'Opponent’s rating', h: (g) => dash(g.opponentRating) },
    { k: 'out', label: 'Result', w: 104, h: (g) => (g.outcome
      ? <span className={`resp ${g.outcome[0]}`}><i />{OUT_WORD[g.outcome]} <small>{RESULT_TEXT[g.result]}</small></span>
      : <span className="fnt">Unfinished</span>) },
    { k: 'my', label: 'Own rating', num: true, w: 92, tip: 'Their rating going into the game', h: (g) => dash(g.rating) },
    { k: 'dl', label: '±', num: true, w: 54, tip: 'Rating change from this game', h: (g) => <Delta n={g.ratingDiff} text={sgn(g.ratingDiff)} /> },
    { k: 'op', label: 'Opening', cls: 'ell', h: (g) => (g.opening ? <>{g.eco && <span className="ecochip">{g.eco}</span>}{g.opening}</> : '–') },
    { k: 'tc', label: 'Time control', w: 128, h: (g) => (g.timeControl ? <>{g.timeControl} <span className="fnt">{g.timeClass ?? ''}</span></> : '–') },
    { k: 'pl', label: 'Moves', num: true, w: 68, h: (g) => dash(g.moves) },
    { k: 'end', label: 'Ended by', w: 104, h: (g) => <span className="dim">{g.outcome ? END_LABEL[g.endedBy] : '–'}</span> },
    { k: 'an', label: 'Engine', w: 72, tip: 'Has engine analysis', h: (g) => (g.hasAnalysis ? <span className="andot" title="Has engine analysis" /> : null) },
  ];
  return (
    <>
      <Head bar={bar}>
        <Seg value={st.res} options={[['all', 'All'], ['won', 'Won'], ['drew', 'Drew'], ['lost', 'Lost']]} onChange={(res) => set({ res })} />
        <Seg value={st.col} options={[['all', 'Either colour'], ['white', 'White'], ['black', 'Black']]} onChange={(col) => set({ col })} />
        <select className="in" value={st.gcls} onChange={(e) => set({ gcls: e.target.value })} aria-label="Time class">
          <option value="all">All time classes</option>
          {/* Only classes the server can filter by: a game without a time control ('unknown') has none */}
          {s.byTimeClass.filter((c) => TIME_CLASSES.includes(c.timeClass)).map((c) => <option key={c.timeClass} value={c.timeClass}>{cap(c.timeClass)} ({nf(c.games)})</option>)}
          {st.gcls !== 'all' && !s.byTimeClass.some((c) => c.timeClass === st.gcls) && <option value={st.gcls}>{cap(st.gcls)} (0)</option>}
        </select>
      </Head>
      {q.isLoading ? <Loading /> : q.error && !q.data ? <ErrorBox error={q.error} retry={() => q.refetch()} /> : first && k && (
        <div className={q.isPlaceholderData ? 'spin' : ''}>
          <div className="kpis">
            <Kpi k="Games shown" v={nf(first.total)} s={`of ${nf(s.games)}`} />
            <Kpi k="Record" v={rec(k)} s="won–drew–lost" />
            <Kpi k="Score" v={pc(k.score)} s="wins plus half of draws" />
            <Kpi k="Average opponent" v={dash(k.avgOpponent)} s="rating" />
            <Kpi k="Average length" v={fixed(k.avgMoves)} s="moves" />
            <Kpi k="Checkmates" v={`${nf(k.checkmatesGiven)} given`} s={`${nf(k.checkmatesTaken)} taken`} />
            <Kpi k="Wins over higher rated" v={nf(k.upsets)} s="upsets" />
          </div>
          <DataTable cols={cols} rows={rows} rowKey={(g) => g.id} minWidth={1200} onRow={(g) => openGame(g.id)} empty="No games match these filters." />
          <div className="tfoot">
            <span>{rows.length ? <>Showing {nf(from + 1)}–{nf(from + rows.length)} of </> : null}{nf(first.total)} {first.total === 1 ? 'game' : 'games'}, newest first. Click a game to open it. Own rating is the rating going into each game; the database is a sample of the player’s games, so the changes between rows do not add up.</span>
            {q.error ? <ErrorBox error={q.error} retry={() => q.refetch()} /> : pages != null && pages > 1 ? (
              <Pager page={page} pages={pages} hasNext={page < pages} busy={q.isFetching} onPrev={() => setPage(page - 1)} onNext={() => setPage(page + 1)} />
            ) : <span />}
          </div>
        </div>
      )}
    </>
  );
}

/* ---------- Breakdowns: every group arrives at once, sorted in the browser ---------- */

type BdProps = TabProps & { bar: ReactNode; rows: BreakdownRow[] };

function OpeningsTab({ search, bar, rows }: BdProps) {
  const cols: Col<BreakdownRow>[] = [
    { k: 'name', label: 'Opening family', cls: 'ell', v: (r) => r.key, h: (r) => <b className="semi">{r.key}</b> },
    { k: 'games', label: 'Games', num: true, w: 64, v: (r) => r.games, h: (r) => nf(r.games) },
    { k: 'white', label: 'As White', num: true, w: 84, v: (r) => r.asWhite, h: (r) => dash(r.asWhite) },
    { k: 'black', label: 'As Black', num: true, w: 84, v: (r) => r.asBlack, h: (r) => dash(r.asBlack) },
    { k: 'rec', label: 'Won–drew–lost', w: 210, h: (r) => <RecCell r={r} /> },
    { k: 'score', label: 'Score', num: true, w: 64, v: (r) => r.score, h: score },
    { k: 'opp', label: 'Avg opponent', num: true, w: 96, v: (r) => r.avgOpponent, h: (r) => dash(r.avgOpponent) },
    { k: 'len', label: 'Avg moves', num: true, w: 78, v: (r) => r.avgMoves, h: moves },
    changeCol,
    lastCol('Last played'),
  ];
  const { sorted, sort, onSort } = useSorted(cols, rows, { k: 'games', dir: -1 });
  const scored = rows.filter((r) => finished(r) >= 4 && r.score != null);
  const best = scored.reduce<BreakdownRow | null>((a, r) => (!a || r.score! > a.score! ? r : a), null);
  const worst = scored.reduce<BreakdownRow | null>((a, r) => (!a || r.score! < a.score! ? r : a), null);
  const byGames = [...rows].sort((a, b) => b.games - a.games);
  const total = rows.reduce((n, r) => n + r.games, 0);
  const top3 = byGames.slice(0, 3).reduce((n, r) => n + r.games, 0);
  const sub = (r: BreakdownRow | null, differs = true) => (r && differs ? `${r.key} · ${ngames(finished(r))}` : 'needs 4+ games');
  return (
    <>
      <Head bar={bar} />
      <div className="kpis">
        <Kpi k="Openings played" v={capped(rows.length)} s="opening families" />
        <Kpi k="Most played" v={byGames[0]?.key ?? '–'} s={byGames[0] ? ngames(byGames[0].games) : ''} />
        <Kpi k="Best score" v={best ? pc(best.score, 0) : '–'} s={sub(best)} />
        <Kpi k="Weakest" v={worst && worst !== best ? pc(worst.score, 0) : '–'} s={sub(worst, worst !== best)} />
        <Kpi k="Top 3 share" v={share(top3, total)} s="of games with an opening" />
      </div>
      <DataTable cols={cols} rows={sorted} rowKey={(r) => r.key} minWidth={980} sort={sort} onSort={onSort} onRow={(r) => search({ opening: r.key })} empty="No openings recorded." />
      <div className="tfoot"><span>{capped(rows.length)} opening {rows.length === 1 ? 'family' : 'families'}. Click one to search this player’s games in it.</span><span /></div>
    </>
  );
}

function OpponentsTab({ s, bar, rows }: BdProps) {
  const navigate = useNavigate();
  const [again, setAgain] = useState<'all' | '2'>('all');
  const [pageNo, setPageNo] = useState(1);
  const cols: Col<BreakdownRow>[] = [
    { k: 'name', label: 'Opponent', v: (r) => r.key.toLowerCase(), h: (r) => <Who name={r.key}><PlayerLink name={r.key} /></Who> },
    { k: 'games', label: 'Games', num: true, w: 64, v: (r) => r.games, h: (r) => nf(r.games) },
    { k: 'rec', label: 'Won–drew–lost', w: 210, h: (r) => <RecCell r={r} /> },
    { k: 'score', label: 'Score', num: true, w: 64, v: (r) => r.score, h: score },
    { k: 'rating', label: 'Their rating', num: true, w: 96, tip: 'Their rating at the latest game', v: (r) => r.opponentRating, h: (r) => dash(r.opponentRating) },
    changeCol,
    { k: 'len', label: 'Avg moves', num: true, w: 78, v: (r) => r.avgMoves, h: moves },
    lastCol('Last met'),
  ];
  const shown = useMemo(() => (again === '2' ? rows.filter((r) => r.games > 1) : rows), [rows, again]);
  const { sorted, sort, onSort } = useSorted(cols, shown, { k: 'games', dir: -1 });
  const repeat = rows.filter((r) => r.games > 1).length;
  const top = rows.reduce<BreakdownRow | null>((a, r) => (!a || r.games > a.games ? r : a), null);
  const vs = s.summary.vsHigher;
  const pages = Math.max(1, Math.ceil(sorted.length / PAGE));
  const at = Math.min(pageNo, pages);
  const page = sorted.slice((at - 1) * PAGE, at * PAGE);
  return (
    <>
      <Head bar={bar}>
        <Seg value={again} options={[['all', 'Everyone'], ['2', 'Met 2+ times']]} onChange={(v) => { setAgain(v); setPageNo(1); }} />
      </Head>
      <div className="kpis">
        <Kpi k="Different opponents" v={capped(rows.length)} s={`${nf(repeat)} met more than once`} />
        <Kpi k="Most faced" v={top?.key ?? '–'} s={top ? `${ngames(top.games)} · ${rec(top)}` : ''} />
        <Kpi k="Average opponent" v={dash(s.summary.avgOpponent)} s="rating" />
        <Kpi k="Against higher rated" v={share(vs.won, vs.games)} s={vs.games ? `won ${nf(vs.won)} of ${nf(vs.games)} games` : 'none faced'} />
        <Kpi k="Best win" v={dash(s.summary.bestWin?.rating)} s={s.summary.bestWin ? `beat ${s.summary.bestWin.opponent}` : ''} />
      </div>
      <DataTable cols={cols} rows={page} rowKey={(r) => r.key} minWidth={860} sort={sort} onSort={(k) => { onSort(k); setPageNo(1); }} onRow={(r) => navigate(playerPath(r.key))} empty="No opponents match." />
      <div className="tfoot">
        <span>Showing {page.length ? <>{nf((at - 1) * PAGE + 1)}–{nf((at - 1) * PAGE + page.length)}</> : 0} of {capped(sorted.length)} opponents{rows.length >= GROUP_CAP ? ' (the 1,000 met most often)' : ''}. Click one to open their page.</span>
        {pages > 1 ? <Pager page={at} pages={pages} hasNext={at < pages} busy={false} onPrev={() => setPageNo(at - 1)} onNext={() => setPageNo(at + 1)} /> : <span />}
      </div>
    </>
  );
}

function TimeControlsTab({ s, bar, rows }: BdProps) {
  const cols: Col<BreakdownRow>[] = [
    { k: 'name', label: 'Time control', v: (r) => timeControlValue(r.key), h: (r) => <b className="semi">{r.key === '-' ? 'None' : r.key}</b> },
    { k: 'cls', label: 'Time class', w: 110, v: (r) => r.timeClass, h: (r) => <span className="dim">{r.timeClass ? cap(r.timeClass) : '–'}</span> },
    { k: 'games', label: 'Games', num: true, w: 64, v: (r) => r.games, h: (r) => nf(r.games) },
    { k: 'rec', label: 'Won–drew–lost', w: 180, h: (r) => <RecCell r={r} /> },
    { k: 'score', label: 'Score', num: true, w: 64, v: (r) => r.score, h: score },
    { k: 'latest', label: 'Latest rating', num: true, w: 96, v: (r) => r.latestRating, h: (r) => dash(r.latestRating) },
    { k: 'peak', label: 'Peak', num: true, w: 60, v: (r) => r.peak, h: (r) => dash(r.peak) },
    changeCol,
    { k: 'opp', label: 'Avg opponent', num: true, w: 96, v: (r) => r.avgOpponent, h: (r) => dash(r.avgOpponent) },
    { k: 'len', label: 'Avg moves', num: true, w: 78, v: (r) => r.avgMoves, h: moves },
    { k: 'flag', label: 'Losses on time', num: true, w: 104, tip: 'Share of the losses that were on time', v: (r) => (r.lossesOnTime != null && r.lost ? r.lossesOnTime / r.lost : null),
      h: (r) => (r.lossesOnTime == null ? '–' : share(r.lossesOnTime, r.lost)) },
    lastCol('Last played'),
  ];
  const { sorted, sort, onSort } = useSorted(cols, rows, { k: 'games', dir: -1 });
  const top = rows.reduce<BreakdownRow | null>((a, r) => (!a || r.games > a.games ? r : a), null);
  // Records per time class, to name the one this player scores best in
  const byClass = new Map<string, BreakdownRow[]>();
  rows.forEach((r) => { if (r.timeClass) byClass.set(r.timeClass, [...(byClass.get(r.timeClass) ?? []), r]); });
  const classes = [...byClass].map(([cls, rs]) => { const r = sumRec(rs); return { cls, n: r.won + r.drew + r.lost, score: scoreOf(r) }; });
  const best = classes.filter((c) => c.n >= 5).reduce<(typeof classes)[number] | null>((a, c) => (!a || c.score! > a.score! ? c : a), null);
  const all = sumRec(rows);
  const flagged = rows.reduce((n, r) => n + (r.lossesOnTime ?? 0), 0);
  const won = s.summary.endings.won;
  const wins = won.checkmate + won.resignation + won.time + won.other;
  return (
    <>
      <Head bar={bar} />
      <div className="kpis">
        <Kpi k="Time controls" v={capped(rows.length)} s={`${classes.length} time ${classes.length === 1 ? 'class' : 'classes'}`} />
        <Kpi k="Most played" v={top ? (top.key === '-' ? 'None' : top.key) : '–'} s={top ? `${ngames(top.games)}${top.timeClass ? ` · ${top.timeClass}` : ''}` : ''} />
        <Kpi k="Best time class" v={best ? cap(best.cls) : '–'} s={best ? `${pc(best.score, 0)} over ${nf(best.n)} games` : 'needs 5+ games'} />
        <Kpi k="Lost on time" v={share(flagged, all.lost)} s="of all losses" />
        <Kpi k="Won on time" v={share(won.time, wins)} s="of all wins" />
      </div>
      <DataTable cols={cols} rows={sorted} rowKey={(r) => r.key} minWidth={1340} sort={sort} onSort={onSort} empty="No time controls recorded." />
      <div className="tfoot"><span>Ratings are per time class, shown on each time control of that class.</span><span /></div>
    </>
  );
}

const DAY_MS = 86400000;
const MAX_BARS = 62;

function DaysTab({ s, bar, rows }: BdProps) {
  const main = s.byTimeClass[0]?.timeClass;
  // Rating within each day, from the history of the player's main time class
  const ratings = useMemo(() => {
    const m = new Map<string, number[]>();
    s.ratingHistory.forEach((p) => {
      if (p.timeClass !== main) return;
      const k = dayKey(p.playedAt);
      m.set(k, [...(m.get(k) ?? []), p.rating]);
    });
    return m;
  }, [s, main]);
  const firstOf = (r: BreakdownRow) => ratings.get(r.key)?.[0] ?? null;
  const lastOf = (r: BreakdownRow) => { const ys = ratings.get(r.key); return ys?.length ? ys[ys.length - 1] : null; };
  const net = (r: BreakdownRow) => r.won - r.lost;
  const cols: Col<BreakdownRow>[] = [
    { k: 'day', label: 'Day (UTC)', w: 110, v: (r) => r.key, h: (r) => <b className="semi">{fday(r.key)}</b> },
    { k: 'games', label: 'Games', num: true, w: 64, v: (r) => r.games, h: (r) => nf(r.games) },
    { k: 'rec', label: 'Won–drew–lost', w: 170, h: (r) => <RecCell r={r} /> },
    { k: 'score', label: 'Score', num: true, w: 64, v: (r) => r.score, h: score },
    { k: 'net', label: 'Net wins', num: true, w: 76, v: net, h: (r) => <Delta n={net(r)} text={sgn(net(r))} /> },
    { k: 'from', label: 'First rating', num: true, w: 100, tip: main ? `${cap(main)} rating going into the first ${main} game of the day` : undefined, v: firstOf, h: (r) => dash(firstOf(r)) },
    { k: 'to', label: 'Last', num: true, w: 60, tip: main ? `${cap(main)} rating going into the last ${main} game of the day` : undefined, v: lastOf, h: (r) => dash(lastOf(r)) },
    { k: 'trend', label: 'Within the day', w: 110, h: (r) => <Spark vals={sample(ratings.get(r.key) ?? [], 46)} w={92} h={20} /> },
    changeCol,
    { k: 'cls', label: 'Played', w: 120, tip: 'Time classes played that day, most played first', v: (r) => r.timeClasses?.[0], h: (r) => <span className="dim">{r.timeClasses?.map(cap).join(', ') || '–'}</span> },
    { k: 'opp', label: 'Avg opponent', num: true, w: 96, v: (r) => r.avgOpponent, h: (r) => dash(r.avgOpponent) },
    { k: 'len', label: 'Avg moves', num: true, w: 78, v: (r) => r.avgMoves, h: moves },
  ];
  const { sorted, sort, onSort } = useSorted(cols, rows, { k: 'day', dir: -1 });
  const games = rows.reduce((n, r) => n + r.games, 0);
  const most = Math.max(0, ...rows.map((r) => r.games));
  const best = rows.reduce<BreakdownRow | null>((a, r) => (!a || net(r) > net(a) ? r : a), null);
  const worst = rows.reduce<BreakdownRow | null>((a, r) => (!a || net(r) < net(a) ? r : a), null);
  // One bar per calendar day from the first day played to the last
  const keys = rows.map((r) => r.key).sort();
  const perDay = new Map(rows.map((r) => [r.key, r.games]));
  const bars: Array<{ key: string; n: number }> = [];
  if (keys.length) {
    const end = Date.parse(keys[keys.length - 1]);
    const start = Math.max(Date.parse(keys[0]), end - (MAX_BARS - 1) * DAY_MS);
    for (let t = start; t <= end; t += DAY_MS) {
      const key = new Date(t).toISOString().slice(0, 10);
      bars.push({ key, n: perDay.get(key) ?? 0 });
    }
  }
  return (
    <>
      <Head bar={bar} />
      <div className="kpis">
        <Kpi k="Active days" v={capped(rows.length)} s={bars.length ? `of ${nf(Math.round((Date.parse(keys[keys.length - 1]) - Date.parse(keys[0])) / DAY_MS) + 1)}` : ''} />
        <Kpi k="Games per active day" v={rows.length ? fixed(games / rows.length) : '–'} s={`most ${nf(most)}`} />
        <Kpi k="Best day" v={best ? sgn(net(best)) : '–'} s={best ? `${fday(best.key)} · ${rec(best)}` : ''} />
        <Kpi k="Worst day" v={worst ? sgn(net(worst)) : '–'} s={worst ? `${fday(worst.key)} · ${rec(worst)}` : ''} />
        <Kpi k={bars.length ? `Games per day, ${fday(bars[0].key)} to ${fday(bars[bars.length - 1].key)}` : 'Games per day'} span={2}>
          <div className="daybars">
            {bars.map((b) => <i key={b.key} className={b.n ? 'has' : ''} style={{ height: b.n ? `${Math.max(8, (100 * b.n) / most)}%` : '3%' }} title={`${fday(b.key)}: ${nf(b.n)} games`} />)}
          </div>
        </Kpi>
      </div>
      <DataTable cols={cols} rows={sorted} rowKey={(r) => r.key} minWidth={1290} sort={sort} onSort={onSort} empty="No days recorded." />
      <div className="tfoot"><span>{capped(rows.length)} {rows.length === 1 ? 'day' : 'days'} with games.{main ? ` The first, last and within-the-day rating columns follow the ${main} rating only.` : ''}</span><span /></div>
    </>
  );
}
