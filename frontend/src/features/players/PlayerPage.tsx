import { useQuery } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { api, ApiError } from '../../api/client';
import type { PlayerStats } from '../../api/types';
import { ErrorBox, Loading, nf } from '../../components/bits';
import { useApp } from '../../context';
import { DitherDefs } from '../../components/Charts';
import { fspan } from './format';
import { TitlePill } from './parts';
import { PerformanceChart } from './PerformanceChart';
import { PlayerTabs } from './PlayerTabs';
import { Summary } from './Summary';
import { chartClass, parseProfile, profileSearch, type ProfileState } from './urlState';

export function PlayerPage() {
  const { username = '' } = useParams();
  const q = useQuery({ queryKey: ['player', username.toLowerCase()], queryFn: () => api.player(username) });
  return (
    <div className="wrap pwide page view">
      <DitherDefs />
      <Link className="back" to="/players">← All players</Link>
      {q.isLoading ? <Loading /> : q.error ? (
        q.error instanceof ApiError && q.error.status === 404
          ? <div className="card blank"><h3>No player called “{username}”</h3>This player has no games in the database. Uploaded players have no page; find their games through search.</div>
          : <ErrorBox error={q.error} retry={() => q.refetch()} />
      ) : q.data && <Profile key={q.data.username} s={q.data} />}
    </div>
  );
}

function Profile({ s }: { s: PlayerStats }) {
  const { runSearch } = useApp();
  const [params, setParams] = useSearchParams();
  const st = parseProfile(params);
  // Chart, tab and filter choices replace the URL rather than piling up in the history
  const set = (patch: Partial<ProfileState>) => setParams(new URLSearchParams(profileSearch({ ...st, ...patch })), { replace: true });

  // Time classes with rated games, most played first
  const rated = new Set(s.ratingHistory.map((p) => p.timeClass));
  const classes = s.byTimeClass.map((c) => c.timeClass).filter((c) => rated.has(c));
  const main = s.byTimeClass[0]?.timeClass;
  const cls = chartClass(st.cls, st.metric, classes);
  // exact and not uploaded: the same games the page counts, not similar names or uploaded namesakes
  const search = (extra: Record<string, string> = {}) => runSearch({ player: s.username, exact: 'true', uploaded: 'false', ...extra });

  return (
    <>
      <div className="phead">
        <div className="avatar">{s.username[0].toUpperCase()}</div>
        <div className="pid">
          <h1>{s.username}<TitlePill title={s.title} /></h1>
          <div className="idchips">
            <span><b>#{nf(s.rank)}</b> most active</span>
            <span><b>{nf(s.games)}</b> {s.games === 1 ? 'game' : 'games'}</span>
            {(s.firstPlayed || s.lastPlayed) && <span>{fspan(s.firstPlayed, s.lastPlayed)}</span>}
            {main && <span>mostly <b>{main}</b></span>}
            <span>active <b>{nf(s.summary.activeDays)}</b> {s.summary.activeDays === 1 ? 'day' : 'days'}</span>
          </div>
        </div>
        <button className="btn" onClick={() => search()}>Show all {nf(s.games)} games</button>
      </div>
      <div className="perf">
        <PerformanceChart
          s={s} metric={st.metric} cls={cls} range={st.range} classes={classes}
          onChange={(patch) => set(patch.metric === 'rating' && (patch.cls ?? st.cls) === 'all' ? { ...patch, cls: '' } : patch)}
        />
        <Summary s={s} cls={cls === 'all' ? classes[0] ?? '' : cls} />
      </div>
      <PlayerTabs s={s} st={st} set={set} search={search} />
    </>
  );
}
