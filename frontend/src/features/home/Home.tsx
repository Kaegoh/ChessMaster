import { useEffect, useMemo, useRef, useState } from 'react';
import { Navigate, useSearchParams } from 'react-router-dom';
import type { GameQuery } from '../../api/types';
import { nf, pct, Reveal, ResultBar, Words } from '../../components/bits';
import { parseLine } from '../../chess/line';
import { useApp } from '../../context';
import { Explorer, explorerParams, NO_FILTERS, useExplorer, type Filters } from './Explorer';
import { GamesGrid } from './GamesGrid';
import { cleanQuery, explorerQuery, legacySearchPath } from '../games/filters';
import { SearchBox } from './SearchBox';

// Searches used to open in the home grid as /?s=...; those links now lead to the Games page
export function Home() {
  const [params] = useSearchParams();
  const s = params.get('s');
  return s !== null ? <Navigate replace to={legacySearchPath(s)} /> : <HomePage />;
}

function HomePage() {
  const { explore, openings } = useApp();
  const [params, setParams] = useSearchParams();
  const urlLine = params.get('line') ?? '';
  const [path, setPath] = useState<string[]>(() => parseLine(urlLine).path);
  const [cur, setCur] = useState(path.length);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const written = useRef(urlLine);

  // A line from the URL (shared link, back button, Open in explorer) replaces the explorer line
  useEffect(() => {
    if (urlLine === written.current) return;
    written.current = urlLine;
    const p = parseLine(urlLine).path;
    setPath(p);
    setCur(p.length);
  }, [urlLine]);

  const setLine = (p: string[], c: number) => {
    setPath(p);
    setCur(c);
    // Keep the shown position in the URL, without a history entry per move
    const shown = p.slice(0, c).join(' ');
    written.current = shown;
    const next = new URLSearchParams(params);
    if (shown) next.set('line', shown);
    else next.delete('line');
    setParams(next, { replace: true });
  };

  const shown = path.slice(0, cur);
  const shownKey = shown.join(' ');
  // The games the explorer counts for this position; at the start, a default worth studying
  const suggest = useMemo<GameQuery>(
    () => (shown.length ? explorerQuery(shown, filters) : cleanQuery({ ...explorerQuery([], filters), endedBy: 'checkmate' })),
    [shownKey, filters], // eslint-disable-line react-hooks/exhaustive-deps
  );

  const start = useExplorer(explorerParams(null, NO_FILTERS));
  const popular = start.data?.moves.slice(0, 4) ?? [];
  const popTotal = start.data?.moves.reduce((a, m) => a + m.games, 0) ?? 0;

  return (
    <div>
      <header className="hero wrap" id="top">
        <Reveal className="tile"><i className="p-bN" /></Reveal>
        <Words as="h1" text={'Every move, from millions\nof real games.'} base={120} />
        <Words as="p" className="sub" text="Type a move or a whole line and see what players actually played next." base={500} />
        <SearchBox />
      </header>

      <section className="wrap">
        <Reveal className="eyebrow">Openings</Reveal>
        <div className="sec-h">
          <Words text="Most popular first moves" />
          <Reveal className="aside" base={250}>
            <span className="legend">
              <span><i style={{ background: 'var(--res-w)' }} />White wins</span>
              <span><i style={{ background: 'var(--res-d)' }} />Draw</span>
              <span><i style={{ background: 'var(--res-b)' }} />Black wins</span>
            </span>
          </Reveal>
        </div>
        <div className="pop">
          {popular.map((m, i) => (
            <Reveal key={m.uci} i={i} className="card click pcard" onClick={() => explore([m.san])} role="button">
              <div className="mv">1. {m.san}<small className="tnum">{pct(m.games, popTotal)}</small></div>
              <div className="nm">{openings?.exact([m.san])?.name ?? ''}</div>
              <ResultBar t={m} />
              <div className="meta"><span className="tnum">{nf(m.games)} games</span><span>Explore →</span></div>
            </Reveal>
          ))}
        </div>
      </section>

      <Explorer path={path} cur={cur} setLine={setLine} filters={filters} setFilters={setFilters} />
      <GamesGrid suggest={suggest} line={shown} />
    </div>
  );
}
