import { useNavigate } from 'react-router-dom';
import type { LeaderboardRow, LeaderboardSort } from '../../api/types';
import { cap, nf, RecordBar } from '../../components/bits';
import { FitSpark } from '../../components/Charts';
import { dash, fday, pc, rec, sgn } from './format';
import { Avatar, playerPath, TitlePill, tone } from './parts';

// The big figure on a podium card follows what the list is ranked by
function headline(r: LeaderboardRow, sort: LeaderboardSort): [string, string] {
  const cls = r.ratingClass ?? 'rating';
  switch (sort) {
    case 'rating': return [dash(r.rating), r.ratingClass ? `${cls} rating` : 'rating'];
    case 'score': return [pc(r.score), 'score'];
    case 'change': return [sgn(r.change), 'rating change'];
    case 'peak': return [dash(r.peak), r.ratingClass ? `peak ${cls}` : 'peak'];
    case 'avgRating': return [dash(r.avgRating), 'average rating'];
    case 'lastPlayed': return [fday(r.lastPlayed), 'last game'];
    default: return [nf(r.games), r.games === 1 ? 'game' : 'games'];
  }
}

// The first three players of the current ranking, each with their rating line
export function Podium({ rows, sort, periodLabel }: { rows: LeaderboardRow[]; sort: LeaderboardSort; periodLabel: string }) {
  const navigate = useNavigate();
  return (
    <div className="podium">
      {rows.map((r, i) => {
        const [big, label] = headline(r, sort);
        const cls = r.ratingClass ?? r.mix[0]?.timeClass;
        return (
          <div key={r.username} className="card click pod" onClick={() => navigate(playerPath(r.username))}>
            <div className="top">
              <span className={`medal m${i + 1}`}>{i + 1}</span>
              <Avatar name={r.username} />
              <div className="id">
                <div className="nm"><span>{r.username}</span><TitlePill title={r.title} /></div>
                <div className="mt">{cls ? `${cap(cls)} · ` : ''}{nf(r.games)} {r.games === 1 ? 'game' : 'games'}</div>
              </div>
              <div className="big"><b className={sort === 'change' ? tone(r.change) : undefined}>{big}</b><span>{label}</span></div>
            </div>
            <div className="sparkbox">
              {r.trend.length > 1 ? (
                <>
                  <div className="caprow">
                    <span>{cls ? `${cap(cls)} rating` : 'Rating'} · {periodLabel}</span>
                    <span>low {Math.min(...r.trend)} · high {Math.max(...r.trend, r.peak ?? -Infinity)}</span>
                  </div>
                  <FitSpark vals={r.trend} h={56} set="b" color="#2f6bf0" sw={1.8} />
                </>
              ) : <div className="caprow none"><span>Not enough rated games for a line</span></div>}
            </div>
            <div className="rec"><RecordBar r={r} /><span>{rec(r)}</span></div>
            <div className="trio">
              <div><b>{dash(r.rating)}</b>Rating</div>
              <div><b>{dash(r.peak)}</b>Peak</div>
              <div><b className={tone(r.change)}>{sgn(r.change)}</b>± period</div>
              <div><b>{pc(r.score)}</b>Score</div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
