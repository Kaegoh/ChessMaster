import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { api } from '../../api/client';
import type { EndgameFamilies, EndgameFamily } from '../../api/types';
import { ErrorBox, Loading, nf } from '../../components/bits';
import { DitherDefs } from '../../components/Charts';
import { DMAX, patternId } from '../../components/dither';
import { useApp } from '../../context';
import { PAGE_SIZE, type View } from '../games/filters';
import { GamesBoards, GamesTable } from '../games/GamesTable';
import { Pager } from '../games/Pager';
import { cursorFor, pageCount, readTrail, rowRange, trailAfter, type PageTrail } from '../games/paging';
import { useExplorer } from '../home/Explorer';
import { barWidth, DEFINITION, endgamesPath, endgamesSearch, parseEndgames, railTypes, share, type EndgameState } from './endgames';

// Endgames (design 5.3a): games grouped by the material left in their final position. The overview lists the
// families; a family or one exact type lists its games in the table and boards of the Games page. The
// labels, counts and lists come from MongoDB; the selection, view and page live in the URL.
export function EndgamesPage() {
  const loc = useLocation();
  const st = useMemo(() => parseEndgames(new URLSearchParams(loc.search)), [loc.search]);
  const fams = useQuery({ queryKey: ['endgames'], queryFn: () => api.endgames(), staleTime: 60_000 });
  const all = useExplorer({});
  const data = fams.data;
  return (
    <div className="wrap pwide page view gp egp">
      <DitherDefs />
      <Link className="back" to="/games">← All games</Link>
      <div className="lbhead">
        <div>
          <h1>Endgames</h1>
          <p>{DEFINITION} They are grouped here by the material left on the board.</p>
        </div>
        <div className="facts">
          {data && <div><b>{nf(data.total)}</b><span>games ended in an endgame</span></div>}
          {data && all.data && <div><b>{share(data.total, all.data.scopeGames)}</b><span>of {nf(all.data.scopeGames)} games</span></div>}
        </div>
      </div>
      {data && data.unlabelled > 0 && (
        <p className="egnote">{nf(data.unlabelled)} {data.unlabelled === 1 ? 'game has' : 'games have'} not been labelled yet, so the counts below are still growing.</p>
      )}
      {fams.error ? <div className="card blank gerr"><h3>The endgame types could not be loaded</h3><ErrorBox error={fams.error} retry={() => fams.refetch()} /></div>
        : !data ? <div className="card"><Loading /></div>
        : st.family ? <FamilyGames st={st} data={data} />
        : <Overview data={data} />}
    </div>
  );
}

// A bar in the dither of the charts: slate, or the accent blue for the selected row
function Bar({ pct, on = false }: { pct: number; on?: boolean }) {
  return (
    <svg className="egbar" height="10" aria-hidden="true">
      <rect width={`${pct}%`} height="10" fill={`url(#${patternId(on ? 'b' : 's', DMAX)})`} />
    </svg>
  );
}

// Every family with its share of the endgames and its three most common exact types
function Overview({ data }: { data: EndgameFamilies }) {
  const max = Math.max(1, ...data.families.map((f) => f.games));
  if (!data.total) {
    return <div className="card blank"><h3>No endgames yet</h3>{data.unlabelled ? 'The games in this database have not been labelled yet.' : 'No game in the database ended in an endgame.'}</div>;
  }
  return (
    <div className="card egov">
      <div className="eghead"><span>Family</span><span>Share of endgames</span><span className="num">Games</span><span className="egtop">Most common</span></div>
      {data.families.map((f, i) => (
        <div key={f.family} className={`egrow${f.games ? '' : ' none'}`} style={{ '--i': i } as React.CSSProperties}>
          <Link className="egmain" to={endgamesPath(f.family)} title={`${f.family}: ${nf(f.games)} games in ${nf(f.typeCount)} exact types`}>
            <b>{f.family}</b>
            <span className="egmeter"><Bar pct={barWidth(f.games, max)} /><em className="tnum">{share(f.games, data.total)}</em></span>
            <span className="num tnum">{nf(f.games)}</span>
          </Link>
          <span className="egtop">
            {f.types.slice(0, 3).map((t) => (
              <Link key={t.type} className="ecochip" to={endgamesPath(f.family, t.type)} title={`${t.type}: ${nf(t.games)} games`}>{t.type}</Link>
            ))}
          </span>
        </div>
      ))}
      <div className="tfoot"><span>Click a family for its games, or one of its common types. Bars are relative to the largest family.</span></div>
    </div>
  );
}

// The families as a rail, the selected one opened into its exact types
function FamilyRail({ data, st, open, total }: { data: EndgameFamilies; st: EndgameState; open: boolean; total: number | null }) {
  const max = Math.max(1, ...data.families.map((f) => f.games));
  const types = (f: EndgameFamily) => {
    const rows = railTypes(f, st.type);
    const top = Math.max(1, ...f.types.map((t) => t.games));
    const rarer = f.typeCount - f.types.length;
    return (
      <div className="egtypes">
        <Link className={`egt${st.type ? '' : ' on'}`} to={endgamesPath(f.family)}><span>All {nf(f.typeCount)} types</span><em className="tnum">{nf(f.games)}</em></Link>
        {rows.map((t) => {
          const on = st.type === t.type;
          const n = t.games ?? (on ? total : null);
          return (
            <Link key={t.type} className={`egt${on ? ' on' : ''}`} to={endgamesPath(f.family, t.type)}>
              <span className="mono">{t.type}</span><em className="tnum">{n == null ? '' : nf(n)}</em>
              <i className="tr"><i style={{ width: `${barWidth(n ?? 0, top)}%` }} /></i>
            </Link>
          );
        })}
        {rarer > 0 && <div className="sub">and {nf(rarer)} rarer {rarer === 1 ? 'type' : 'types'}, reached from a game's endgame label</div>}
      </div>
    );
  };
  return (
    <aside className={`card rail egrail${open ? ' open' : ''}`} aria-label="Endgame families">
      <div className="rh"><b>Endgame families</b><Link className="link" to={endgamesPath()}>Overview</Link></div>
      <div className="egfams">
        {data.families.map((f) => {
          const on = f.family === st.family;
          return (
            <div key={f.family}>
              <Link className={`egf${on ? ' on' : ''}${f.games ? '' : ' none'}`} to={endgamesPath(f.family)} aria-current={on ? 'true' : undefined}>
                <span>{f.family}</span><em className="tnum">{nf(f.games)}</em>
                <i className="tr"><i style={{ width: `${barWidth(f.games, max)}%` }} /></i>
              </Link>
              {on && types(f)}
            </div>
          );
        })}
      </div>
    </aside>
  );
}

// The games of one family or exact type, paged like the Games page
function FamilyGames({ st, data }: { st: EndgameState; data: EndgameFamilies }) {
  const { user } = useApp();
  const loc = useLocation();
  const navigate = useNavigate();
  const family = st.family!;
  const per = PAGE_SIZE[st.view];
  const trail = readTrail(loc.state, `${family}|${st.type ?? ''}|${per}`);
  const cursor = cursorFor(st.page, trail);
  const go = (next: EndgameState, o: { replace?: boolean; trail?: PageTrail } = {}) =>
    navigate('/games/endgames' + endgamesSearch(next), { replace: o.replace, state: o.trail ? { trail: o.trail } : null });
  // A page whose cursor is not known here (a pasted link) cannot be opened: page 1 instead
  const lost = cursor === undefined;
  useEffect(() => { if (lost) go({ ...st, page: 1 }, { replace: true }); }, [lost, loc.search]); // eslint-disable-line react-hooks/exhaustive-deps

  const q = useQuery({
    queryKey: ['endgameGames', family, st.type, per, cursor ?? null],
    queryFn: () => api.endgameGames(family, st.type, per, cursor),
    enabled: !lost,
    placeholderData: keepPreviousData,
  });
  const items = q.data?.items ?? [];
  const fresh = !q.isPlaceholderData;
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

  const setView = (view: View) => { if (view !== st.view) go({ ...st, view, page: 1 }); };
  const next = () => { if (q.data?.nextCursor) go({ ...st, page: st.page + 1 }, { trail: trailAfter(trail, st.page, q.data.nextCursor, total) }); };
  const prev = () => go({ ...st, page: st.page - 1 }, { trail: { ...trail, total } });

  const [railOpen, setRailOpen] = useState(false);
  useEffect(() => { setRailOpen(false); }, [family, st.type]);
  const mainRef = useRef<HTMLDivElement>(null);
  const barRef = useRef<HTMLDivElement>(null);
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
  const order = st.type ? 'in game id order' : 'grouped by exact type';
  const foot = (click: boolean) => (
    <span>Showing <b className="tnum">{nf(from)}–{nf(to)}</b>{total != null && <> of {nf(total)}</>}, {order}.{click && ' Click a row to open the game.'} The Games filters do not apply to this list.</span>
  );
  return (
    <div className="glayout">
      <FamilyRail data={data} st={st} open={railOpen} total={total} />
      <div className="gmain" ref={mainRef}>
        <div className="resbar" ref={barRef}>
          <button className={`btn sm fbtn${railOpen ? ' on' : ''}`} aria-expanded={railOpen} onClick={() => setRailOpen(!railOpen)}>Families</button>
          <span className="cnt">
            {total == null ? (q.isFetching ? 'Loading…' : q.error ? '' : `Page ${nf(st.page)}`) : <><b>{nf(total)}</b> {total === 1 ? 'game' : 'games'}</>}
          </span>
          <span className="fchip x">{family}<Link to={endgamesPath()} title="Back to all families" aria-label={`Remove: ${family}`}>×</Link></span>
          {st.type && <span className="fchip x mono">{st.type}<Link to={endgamesPath(family)} title="Show the whole family" aria-label={`Remove: ${st.type}`}>×</Link></span>}
          <span className="sp" />
          {items.length > 0 && pager(true)}
          <span className="seg" role="group" aria-label="View">
            <button className={st.view === 'table' ? 'on' : ''} aria-pressed={st.view === 'table'} onClick={() => setView('table')}>Table</button>
            <button className={st.view === 'boards' ? 'on' : ''} aria-pressed={st.view === 'boards'} onClick={() => setView('boards')}>Boards</button>
          </span>
        </div>
        {q.error ? (
          <div className="card blank gerr"><h3>The games could not be loaded</h3><ErrorBox error={q.error} retry={() => q.refetch()} /></div>
        ) : !q.data || lost ? <div className="card"><Loading /></div> : !items.length ? (
          <div className={`card blank${fresh ? '' : ' spin'}`}>
            <h3>No games here</h3>
            {st.type ? <>No game ended with {st.type} in this family. <Link className="lnk" to={endgamesPath(family)}>Show the whole family</Link>.</>
              : <>No game ended in this kind of endgame. <Link className="lnk" to={endgamesPath()}>See all families</Link>.</>}
          </div>
        ) : (
          <div className={fresh ? '' : 'spin'}>
            {st.view === 'table' ? (
              <div className="card tcard">
                <GamesTable items={items} saved={user ? saved.data : undefined} />
                <div className="tfoot stick">{foot(true)}{pager(false)}</div>
              </div>
            ) : (
              <>
                <GamesBoards items={items} saved={user ? saved.data : undefined} />
                <div className="card tfoot stick solo">{foot(false)}{pager(false)}</div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
