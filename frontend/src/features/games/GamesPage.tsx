import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { api, ApiError } from '../../api/client';
import type { GameQuery } from '../../api/types';
import { ErrorBox, Loading, nf } from '../../components/bits';
import { useApp } from '../../context';
import { endgamesPath } from '../endgames/endgames';
import { useExplorer } from '../home/Explorer';
import { fspan } from '../players/format';
import { FewResults } from './FewResults';
import { FilterRail, type RailCounts } from './FilterRail';
import { apiQuery, chips as chipsOf, gamesSearch, PAGE_SIZE, parseGames, patchQuery, SORT_WORD, SORTS, TIME_CLASSES, type GamesState, type Sort, type View } from './filters';
import { GamesBoards, GamesTable } from './GamesTable';
import { Pager } from './Pager';
import { cursorFor, pageCount, readTrail, rowRange, trailAfter, type PageTrail } from './paging';
import { QuickFind } from './QuickFind';

// Games: every game in the database behind a filter rail. Filters, sort, view and page live in the URL.
export function GamesPage() {
  const { user } = useApp();
  const loc = useLocation();
  const navigate = useNavigate();
  const st = useMemo(() => parseGames(new URLSearchParams(loc.search)), [loc.search]);
  const per = PAGE_SIZE[st.view];
  // The cursors of the pages visited belong to one set of filters, one sort and one page size
  const key = gamesSearch({ query: st.query, sort: st.sort });
  const trail = readTrail(loc.state, `${key} ${per}`);
  const cursor = cursorFor(st.page, trail);
  const go = (next: GamesState, o: { replace?: boolean; trail?: PageTrail } = {}) =>
    navigate('/games' + gamesSearch(next), { replace: o.replace, state: o.trail ? { trail: o.trail } : null });

  // A page whose cursor is not known here (a link pasted from elsewhere) cannot be opened: page 1 instead
  const lost = cursor === undefined;
  useEffect(() => { if (lost) go({ ...st, page: 1 }, { replace: true }); }, [lost, loc.search]); // eslint-disable-line react-hooks/exhaustive-deps

  const query = useMemo(() => apiQuery(st.query), [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const q = useQuery({
    queryKey: ['games', query, st.sort, per, cursor ?? null],
    queryFn: () => api.games(query, st.sort, per, cursor),
    enabled: !lost,
    placeholderData: keepPreviousData,
    // A search over the time limit is not run again by itself; the page offers "Try again"
    retry: false,
  });
  const items = q.data?.items ?? [];
  const fresh = !q.isPlaceholderData;
  // The API returns the exact total with page 1 only; later pages carry it along
  const total = st.page === 1 ? (fresh ? q.data?.total ?? null : null) : trail.total;
  const pages = total != null ? pageCount(total, per) : null;
  const hasNext = fresh && !!q.data?.nextCursor;

  const ids = items.map((g) => g.id);
  const saved = useQuery({
    queryKey: ['containing', ids.join(',')],
    queryFn: () => api.playlistsContaining(ids),
    enabled: !!user && ids.length > 0 && fresh,
    placeholderData: keepPreviousData,
  });

  // Page head and the totals beside the filter options
  const all = useExplorer({});
  const analysed = useExplorer({ analysed: 'true' });
  const perClass = [useExplorer({ timeClass: TIME_CLASSES[0] }), useExplorer({ timeClass: TIME_CLASSES[1] }), useExplorer({ timeClass: TIME_CLASSES[2] }), useExplorer({ timeClass: TIME_CLASSES[3] })];
  const period = useQuery({ queryKey: ['leaderboard', 'period'], queryFn: () => api.leaderboard({ limit: 1 }), staleTime: Infinity, retry: false }).data?.period ?? null;
  const covers = period ? fspan(period.from, period.to) : null;
  const active = chipsOf(st.query);
  const counts: RailCounts | null = active.length || Object.keys(st.query).length ? null : {
    timeClass: Object.fromEntries(TIME_CLASSES.map((c, i) => [c, perClass[i].data?.scopeGames])),
    result: all.data ? all.data.position : null,
    analysed: analysed.data?.scopeGames,
  };

  // Filter changes read the address as it is now, so two boxes that apply close together both count
  const current = () => parseGames(new URLSearchParams(window.location.search));
  const patch = (p: Record<string, string>, typed = false) => {
    const cur = current();
    go({ ...cur, query: patchQuery(cur.query, p), page: 1 }, { replace: typed });
  };
  const setQuery = (next: GameQuery) => go({ ...st, query: next, page: 1 });
  const [resets, setResets] = useState(0);
  const reset = () => { setResets((n) => n + 1); go({ ...st, query: {}, page: 1 }); };
  const setSort = (sort: Sort) => go({ ...st, sort, page: 1 });
  // The two views page differently (25 rows, 20 boards), so the other view starts at its page 1
  const setView = (view: View) => { if (view !== st.view) go({ ...st, view, page: 1 }); };
  const next = () => { if (q.data?.nextCursor) go({ ...st, page: st.page + 1 }, { trail: trailAfter(trail, st.page, q.data.nextCursor, total) }); };
  const prev = () => go({ ...st, page: st.page - 1 }, { trail: { ...trail, total } });

  const [railOpen, setRailOpen] = useState(false);
  const mainRef = useRef<HTMLDivElement>(null);
  const barRef = useRef<HTMLDivElement>(null);
  // Another page starts at the top of the results
  const lastPage = useRef(st.page);
  useEffect(() => {
    if (lastPage.current === st.page) return;
    lastPage.current = st.page;
    const el = mainRef.current;
    if (el && el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: 'start', behavior: 'instant' as ScrollBehavior });
  }, [st.page]);
  // The column headings stick just under the results bar, whatever its height
  useLayoutEffect(() => {
    const bar = barRef.current, main = mainRef.current;
    if (!bar || !main) return;
    const read = () => main.style.setProperty('--stick', `${bar.offsetHeight}px`);
    read();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(read);
    ro.observe(bar);
    return () => ro.disconnect();
  }, []);

  const pager = (compact: boolean) => (
    <Pager compact={compact} page={st.page} pages={pages} hasNext={hasNext} busy={q.isFetching} onPrev={prev} onNext={next} />
  );
  const [from, to] = rowRange(st.page, per, items.length);
  const filtered = Object.keys(st.query).length > 0;
  const few = fresh && !q.error && total != null && total < 5 && active.length > 0;

  return (
    <div className="wrap pwide page view gp">
      <div className="lbhead">
        <div>
          <h1>Games</h1>
          <p style={{ maxWidth: 800 }}>Every game in the database. Filter on the left, sort, then open any game to replay it. <Link className="lnk" to={endgamesPath()}>Browse by endgame type →</Link></p>
        </div>
        <div className="facts">
          {all.data && <div><b>{nf(all.data.scopeGames)}</b><span>games</span></div>}
          {covers && <div><b>{covers}</b><span>Lichess games, UTC</span></div>}
          {analysed.data && <div><b>{nf(analysed.data.scopeGames)}</b><span>with engine analysis</span></div>}
        </div>
      </div>
      <QuickFind query={st.query} onPick={(p) => patch(p)} />
      <div className="glayout">
        <FilterRail query={st.query} active={active.length} open={railOpen} onPatch={patch} onReset={reset} resets={resets} counts={counts} covers={covers} period={period} />
        <div className="gmain" ref={mainRef}>
          <div className="resbar" ref={barRef}>
            <button className={`btn sm fbtn${railOpen ? ' on' : ''}`} aria-expanded={railOpen} onClick={() => setRailOpen(!railOpen)}>Filters{active.length ? ` · ${active.length}` : ''}</button>
            <span className="cnt">
              {total == null ? (q.isFetching ? 'Searching…' : q.error ? '' : `Page ${nf(st.page)}`)
                : filtered ? <><b>{nf(total)}</b> {total === 1 ? 'game matches' : 'games match'}{all.data && <small> of {nf(all.data.scopeGames)}</small>}</>
                : <><b>{nf(total)}</b> games</>}
            </span>
            {active.map((c) => (
              <span key={c.k} className="fchip x">{c.label}<button title="Remove this filter" aria-label={`Remove filter: ${c.label}`} onClick={() => setQuery(c.without)}>×</button></span>
            ))}
            {filtered && <button className="link" onClick={reset}>Reset</button>}
            <span className="sp" />
            {items.length > 0 && pager(true)}
            <span className="seg" role="group" aria-label="View">
              <button className={st.view === 'table' ? 'on' : ''} aria-pressed={st.view === 'table'} onClick={() => setView('table')}>Table</button>
              <button className={st.view === 'boards' ? 'on' : ''} aria-pressed={st.view === 'boards'} onClick={() => setView('boards')}>Boards</button>
            </span>
            <select className="in" aria-label="Sort" value={st.sort} onChange={(e) => setSort(e.target.value as Sort)}>
              {SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </div>

          {q.error ? (
            <div className="card blank gerr">
              <h3>{q.error instanceof ApiError && q.error.status === 503 ? 'This search is too broad to finish in time' : 'The games could not be loaded'}</h3>
              <ErrorBox error={q.error} retry={() => q.refetch()} />
            </div>
          ) : !q.data || lost ? <div className="card"><Loading /></div> : !items.length ? (
            <div className={`card blank${fresh ? '' : ' spin'}`}>
              <h3>No games match</h3>
              {filtered ? <>Remove a filter chip above, or <button className="lnk" onClick={reset}>reset the filters</button>.</> : 'There are no games in the database yet.'}
            </div>
          ) : (
            <div className={fresh ? '' : 'spin'}>
              {st.view === 'table' ? (
                <div className="card tcard">
                  <GamesTable items={items} sort={st.sort} onSort={setSort} saved={user ? saved.data : undefined} />
                  <div className="tfoot stick">
                    <span>Showing <b className="tnum">{nf(from)}–{nf(to)}</b>{total != null && <> of {nf(total)}</>}, {SORT_WORD[st.sort]}. Click a row to open the game.</span>
                    {pager(false)}
                  </div>
                </div>
              ) : (
                <>
                  <GamesBoards items={items} saved={user ? saved.data : undefined} />
                  <div className="card tfoot stick solo">
                    <span>Showing <b className="tnum">{nf(from)}–{nf(to)}</b>{total != null && <> of {nf(total)}</>}, {SORT_WORD[st.sort]}.</span>
                    {pager(false)}
                  </div>
                </>
              )}
            </div>
          )}
          {few && <FewResults total={total} chips={active} first={st.view === 'table' && total === 1 ? items[0] ?? null : null} onShow={setQuery} />}
        </div>
      </div>
    </div>
  );
}
