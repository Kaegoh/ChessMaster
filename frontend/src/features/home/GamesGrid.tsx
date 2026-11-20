import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import type { GameQuery } from '../../api/types';
import { GameCard } from '../../components/GameCard';
import { ErrorBox, Loading, nf } from '../../components/bits';
import { fmtLine } from '../../chess/line';
import { apiQuery, gamesPath, SORTS, type Sort } from '../games/filters';

const SHOWN = 8;
// Highest rated first here, as these are games to study
const GRID_SORTS = [...SORTS].sort((a, b) => Number(b[0] === 'rating') - Number(a[0] === 'rating'));

interface Props {
  // The games suggested for the explorer position, as Games page filters
  suggest: GameQuery;
  line: string[];
}

// Games grid (design 5.4): the top games for the explorer position, with a link to all of them on the Games page
export function GamesGrid({ suggest, line }: Props) {
  const [sort, setSort] = useState<Sort>('rating');
  const query = apiQuery(suggest);
  const q = useQuery({ queryKey: ['games', query, sort, SHOWN, null], queryFn: () => api.games(query, sort, SHOWN) });
  const items = q.data?.items ?? [];
  const total = q.data?.total ?? null;
  const sub = line.length ? `Top games that reached the position after ${fmtLine(line)}`
    : 'Top-rated games that ended in checkmate. Explore a line above and this list follows it.';
  return (
    <section className="wrap" id="games">
      <div className="eyebrow">Suggested</div>
      <div className="sec-h">
        <div>
          <h2>Games to study</h2>
          <div style={{ color: 'var(--muted)', marginTop: 4 }}>{sub}</div>
        </div>
        <div className="aside">
          <select className="in" aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
            {GRID_SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
      </div>
      {q.isLoading ? <Loading /> : q.error ? <ErrorBox error={q.error} retry={() => q.refetch()} /> : (
        <div className="games">
          {items.length ? items.map((g, i) => <GameCard key={g.id} g={g} i={i} />)
            : <div className="empty card" style={{ gridColumn: '1/-1', padding: 40 }}>No games match. Try removing a filter.</div>}
        </div>
      )}
      <div className="morebtn">
        {total != null && total > 0 && (
          <Link className="btn dark" to={gamesPath(suggest, sort)}>{total === 1 ? 'See this game on the Games page →' : `See all ${nf(total)} games →`}</Link>
        )}
      </div>
    </section>
  );
}
