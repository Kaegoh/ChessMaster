import { useNavigate } from 'react-router-dom';
import type { LeaderboardRow, LeaderboardSort } from '../../api/types';
import { cap, nf } from '../../components/bits';
import { Spark } from '../../components/Charts';
import { DataTable, type Col } from './DataTable';
import { dash, fday, pc, sgn } from './format';
import { Delta, playerPath, RecCell, Stack, Who } from './parts';

// Column keys are the API's sort names where the server can sort by them
const COLS: Col<LeaderboardRow>[] = [
  { k: 'rank', label: '#', w: 58, h: (r) => <span className={`rk${r.rank <= 3 ? ' top' : ''}`}>{nf(r.rank)}</span> },
  { k: 'username', label: 'Player', w: 164, sortable: true, h: (r) => <Who name={r.username} title={r.title} /> },
  { k: 'games', label: 'Games', num: true, w: 66, sortable: true, h: (r) => nf(r.games) },
  { k: 'rec', label: 'Won–drew–lost', w: 152, h: (r) => <RecCell r={r} /> },
  { k: 'score', label: 'Score', num: true, w: 64, sortable: true, tip: 'Wins plus half of draws',
    h: (r) => <b className={(r.score ?? 0) >= 50 ? 'hi' : 'dim lo'}>{pc(r.score)}</b> },
  { k: 'rating', label: 'Rating', num: true, w: 68, sortable: true, tip: 'Latest rating in the time class shown in the Plays column',
    h: (r) => (r.rating == null ? '–' : <b className="semi">{r.rating}</b>) },
  { k: 'peak', label: 'Peak', num: true, w: 58, sortable: true, tip: 'Highest rating in the period, same time class', h: (r) => dash(r.peak) },
  { k: 'change', label: '± Change', num: true, w: 78, sortable: true, tip: 'Latest minus first rating in the period, same time class',
    h: (r) => <Delta n={r.change} text={sgn(r.change)} /> },
  { k: 'avgRating', label: 'Avg', num: true, w: 54, sortable: true, tip: 'Average rating over the games counted',
    h: (r) => <span className="dim">{dash(r.avgRating)}</span> },
  { k: 'plays', label: 'Plays', w: 104, tip: 'Share of games per time class, most played first', h: (r) => {
    const total = r.mix.reduce((s, m) => s + m.games, 0);
    if (!total) return <span className="fnt">–</span>;
    return (
      <div className="mixcell">
        <span>{cap(r.mix[0].timeClass)} {Math.round((100 * r.mix[0].games) / total)}%</span>
        <Stack parts={r.mix.map((m) => ({ n: m.games, label: cap(m.timeClass) }))} />
      </div>
    );
  } },
  { k: 'opening', label: 'Favourite opening', cls: 'ell', tip: 'Most played opening family', h: (r) => r.favouriteOpening ?? '–' },
  { k: 'trend', label: 'Trend', w: 96, tip: 'Rating in the Plays time class, oldest to newest', h: (r) => <Spark vals={r.trend} w={82} h={22} /> },
  { k: 'lastPlayed', label: 'Last game', num: true, w: 84, sortable: true, h: (r) => <span className="dim">{fday(r.lastPlayed)}</span> },
];

export const columnLabel = (sort: LeaderboardSort) => (COLS.find((c) => c.k === sort)?.label ?? sort).replace('± ', '').toLowerCase();

export function LeaderboardTable({ rows, sort, order, onSort }: {
  rows: LeaderboardRow[]; sort: LeaderboardSort; order: 'asc' | 'desc'; onSort: (sort: LeaderboardSort) => void;
}) {
  const navigate = useNavigate();
  return (
    <DataTable
      cols={COLS} rows={rows} rowKey={(r) => r.username} minWidth={1200}
      sort={{ k: sort, dir: order === 'desc' ? -1 : 1 }} onSort={(c) => onSort(c.k as LeaderboardSort)}
      onRow={(r) => navigate(playerPath(r.username))} empty="No players match these filters."
    />
  );
}
