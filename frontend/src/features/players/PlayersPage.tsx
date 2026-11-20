import { useEffect, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '../../api/client';
import type { LeaderboardSort } from '../../api/types';
import { cap, ErrorBox, Loading, nf } from '../../components/bits';
import { DitherDefs } from '../../components/Charts';
import { Pager } from '../games/Pager';
import { fspan } from './format';
import { columnLabel, LeaderboardTable } from './LeaderboardTable';
import { Seg } from './parts';
import { Podium } from './Podium';
import type { Range } from './series';
import { defaultOrder, LB_MAX_PAGE, LB_PAGE, lbParams, lbSearch, lbSortClick, parseLb, parsePage, TIME_CLASSES, type LbState } from './urlState';

const TABS: Array<[LeaderboardSort, string]> = [['games', 'Most active'], ['rating', 'Highest rated'], ['score', 'Best score'], ['change', 'Biggest climb']];
const PERIODS: Array<[Range, string]> = [['all', 'All time'], ['14', 'Last 14 days'], ['7', 'Last 7 days']];
const MIN_OPTIONS = [5, 10, 25, 50, 100];

// Leaderboard: sorting, filtering and paging all happen on the server; the state lives in the URL
export function PlayersPage() {
  const [params, setParams] = useSearchParams();
  const st = parseLb(params);
  const page = parsePage(params);
  const key = lbSearch(st);
  // A change to sorting or filters starts again at page 1
  const go = (next: LbState, replace = false) => setParams(new URLSearchParams(lbSearch(next)), { replace });
  const goPage = (n: number, replace = false) => { setParams(new URLSearchParams(lbSearch(st, n)), { replace }); if (!replace) window.scrollTo({ top: 0 }); };

  // The search box updates the URL once typing pauses
  const [text, setText] = useState(st.q);
  useEffect(() => { setText((t) => (t.trim() === st.q ? t : st.q)); }, [st.q]);
  useEffect(() => {
    if (text.trim() === st.q) return;
    const t = setTimeout(() => go({ ...st, q: text.trim() }, true), 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, key]);

  const q = useQuery({
    queryKey: ['leaderboard', key, page],
    queryFn: () => api.leaderboard(lbParams(st, (page - 1) * LB_PAGE)),
    placeholderData: keepPreviousData,
  });
  const first = q.data;
  const rows = first?.items ?? [];
  const pages = first ? Math.max(1, Math.min(LB_MAX_PAGE, Math.ceil(first.total / LB_PAGE))) : null;
  // A page number past the end (an old link, or a list that shrank) lands on the last page
  useEffect(() => {
    if (pages != null && page > pages && !q.isPlaceholderData) goPage(pages, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pages, page, q.isPlaceholderData]);
  const from = (page - 1) * LB_PAGE;
  const periodLabel = PERIODS.find(([k]) => k === st.period)![1].toLowerCase();
  const minOptions = MIN_OPTIONS.includes(st.min) ? MIN_OPTIONS : [...MIN_OPTIONS, st.min].sort((a, b) => a - b);

  return (
    <div className="wrap pwide page view">
      <DitherDefs />
      <div className="lbhead">
        <div>
          <div className="eyebrow">Players</div>
          <h1>Player leaderboard</h1>
          <p>Who plays most, who is rated highest and who is climbing, among the Lichess games in the database. Click a player for their full profile.</p>
        </div>
        {first && (
          <div className="facts">
            <div><b>{nf(first.total)}</b><span>{first.total === 1 ? 'player matches' : 'players match'}</span></div>
            <div><b>{fspan(first.period.from, first.period.to)}</b><span>games counted, UTC</span></div>
          </div>
        )}
      </div>
      <div className="toolbar">
        <div className="ptabs">
          {TABS.map(([k, label]) => (
            <button key={k} className={st.sort === k && st.order === 'desc' ? 'on' : ''} onClick={() => go({ ...st, sort: k, order: defaultOrder(k) })}>{label}</button>
          ))}
        </div>
        <span className="sp" />
        <Seg value={st.period} options={PERIODS} onChange={(period) => go({ ...st, period })} />
        <label className="sfield">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"><circle cx="7" cy="7" r="4.5" /><path d="M10.5 10.5L14 14" /></svg>
          <input placeholder="Search players" autoComplete="off" spellCheck={false} maxLength={30} value={text} onChange={(e) => setText(e.target.value)} />
        </label>
      </div>
      <div className="toolbar">
        <label className="lab">Time class
          <select className="in" value={st.cls} onChange={(e) => go({ ...st, cls: e.target.value })}>
            <option value="all">All time classes</option>
            {TIME_CLASSES.map((c) => <option key={c} value={c}>{cap(c)}</option>)}
          </select>
        </label>
        <label className="lab">Minimum games
          <select className="in" value={st.min} onChange={(e) => go({ ...st, min: Number(e.target.value) })}>
            {minOptions.map((n) => <option key={n} value={n}>{n}+</option>)}
          </select>
        </label>
        <span className="sp" />
        <span className="hintline">
          {st.cls === 'all'
            ? 'Rating columns use each player’s most played time class, so ranks by rating compare across classes. Pick a time class for a like-for-like ranking.'
            : `Counting ${st.cls} games only. Ratings are ${st.cls} ratings.`}
        </span>
      </div>
      {q.isLoading ? <div className="card"><Loading /></div> : q.error && !q.data ? <div className="card"><ErrorBox error={q.error} retry={() => q.refetch()} /></div> : first && (
        <div className={q.isPlaceholderData ? 'spin' : ''}>
          {rows.length ? page === 1 && <Podium rows={rows.slice(0, 3)} sort={st.sort} periodLabel={periodLabel} /> : (pages == null || page <= pages) && (
            <div className="card blank lbnone"><h3>No players match</h3>{st.q ? `No player starts with “${st.q}” here. ` : ''}Loosen the time class, period or minimum games.</div>
          )}
          {rows.length > 0 && (
            <div className="card tcard">
              <LeaderboardTable rows={rows} sort={st.sort} order={st.order} onSort={(sort) => go(lbSortClick(st, sort))} />
              <div className="tfoot">
                <span>
                  Showing {nf(from + 1)}–{nf(from + rows.length)} of {nf(first.total)} {first.total === 1 ? 'player' : 'players'}{st.q ? ` starting with “${st.q}”` : ''} · ranked by {columnLabel(st.sort)}{st.order === defaultOrder(st.sort) ? '' : st.order === 'asc' ? ', lowest first' : ', highest first'}
                </span>
                <span className="legend">
                  <span><i className="w" />Won</span><span><i className="d" />Drew</span><span><i className="l" />Lost</span>
                  <span className="plays">Plays: share of games per time class, most played first</span>
                </span>
                {q.error ? <ErrorBox error={q.error} retry={() => q.refetch()} /> : (
                  <Pager page={page} pages={pages} hasNext={pages != null && page < pages} busy={q.isFetching} onPrev={() => goPage(page - 1)} onNext={() => goPage(page + 1)} />
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
