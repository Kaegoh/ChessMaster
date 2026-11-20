import { useQueries } from '@tanstack/react-query';
import { api } from '../../api/client';
import type { GameQuery, GameSummary } from '../../api/types';
import { nf } from '../../components/bits';
import { GameCard } from '../../components/GameCard';
import { apiQuery, type Chip } from './filters';

interface Props {
  total: number;
  chips: Chip[];
  // The only game found, shown as a board beside the list
  first: GameSummary | null;
  onShow: (query: GameQuery) => void;
}

// Shown when a search finds fewer than five games: how many there would be without each filter
export function FewResults({ total, chips, first, onShow }: Props) {
  const shown = chips.slice(0, 8);
  const counts = useQueries({
    queries: shown.map((c) => {
      const q = apiQuery(c.without);
      return { queryKey: ['count', JSON.stringify(q)], queryFn: () => api.gameCount(q), staleTime: 60_000, retry: false };
    }),
  });
  if (!shown.length) return null;
  return (
    <div className={`fewbox${first ? '' : ' nocard'}`}>
      {first && <GameCard g={first} />}
      <div className="card">
        <h3>{total === 0 ? 'No games match all of these' : `Only ${total} ${total === 1 ? 'game matches' : 'games match'}`}</h3>
        <p>What each filter is costing you: the number of games without it.</p>
        {shown.map((c, i) => {
          const r = counts[i];
          const n = r.data?.total;
          return (
            <div className="loose" key={c.k}>
              <span>Without <b>{c.label}</b></span>
              <span>
                {r.isLoading ? <span className="fnt">counting…</span> : r.error || n == null ? <span className="fnt">not counted</span>
                  : <><b>{nf(n)}{r.data!.capped ? '+' : ''}</b> {n === 1 ? 'game' : 'games'}</>}
                {n != null && n > total && <button className="lnk" onClick={() => onShow(c.without)}>Show</button>}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
