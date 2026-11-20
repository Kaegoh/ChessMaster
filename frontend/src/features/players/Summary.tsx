import type { Endings, PlayerStats } from '../../api/types';
import { cap, nf, RecordBar } from '../../components/bits';
import { useApp } from '../../context';
import { dash, dayKey, fday, fixed, pc, share, sgn } from './format';
import { SLATE, Stack, Swatch, tone } from './parts';
import { scoreOf } from './series';

const ENDS: Array<[keyof Endings, string]> = [['checkmate', 'Checkmate'], ['resignation', 'Resignation'], ['time', 'On time'], ['other', 'Other']];
const mean = (a: number[]) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);

// Whole-career figures beside the chart. The headline rating follows the chart's time class.
export function Summary({ s, cls }: { s: PlayerStats; cls: string }) {
  const { openGame } = useApp();
  const sum = s.summary;
  const rated = s.ratingHistory.filter((p) => p.timeClass === cls);
  const ys = rated.map((p) => p.rating);
  const latest = ys.length ? ys[ys.length - 1] : null;
  const peak = ys.length ? Math.max(...ys) : null;
  const low = ys.length ? Math.min(...ys) : null;
  const change = ys.length > 1 ? ys[ys.length - 1] - ys[0] : null;
  const peakAt = rated.find((p) => p.rating === peak)?.playedAt;
  const fin = s.won + s.drew + s.lost;
  // Opponent's rating minus the player's own, over the rated games in the history
  const gapRaw = mean(s.ratingHistory.filter((p) => p.opponentRating != null).map((p) => (p.opponentRating as number) - p.rating));
  const gap = gapRaw == null ? null : Math.round(gapRaw);
  const streak = sum.longestWinStreak;
  const ends = (e: Endings) => ENDS.map(([k, label]) => ({ label, n: e[k] }));
  const total = (e: Endings) => e.checkmate + e.resignation + e.time + e.other;
  const mix = s.byTimeClass.map((c) => ({ n: c.games, label: cap(c.timeClass) }));
  const mixTotal = mix.reduce((n, m) => n + m.n, 0);
  const truncated = s.ratingHistory.length >= 2000;
  return (
    <div className="card sumcard">
      <h3>Summary <span>{s.games === 1 ? 'the 1 game' : `all ${nf(s.games)} games`}, all time</span></h3>
      <div className="headline">
        <div>
          <div className="k">{cls ? `${cap(cls)} rating, latest` : 'Rating, latest'}</div>
          <div className="v">{dash(latest ?? (cls ? null : s.latestRating))}</div>
          <div className="dl">{change != null && <><b className={tone(change)}>{change > 0 ? '▲ ' : change < 0 ? '▼ ' : ''}{sgn(change)}</b> over {truncated ? 'the newest ' : ''}{nf(ys.length)} rated games</>}</div>
        </div>
        <div className="side2">
          <div><b>{dash(peak ?? (cls ? null : s.peakRating))}</b>Peak{peakAt ? ` · ${fday(peakAt)}` : ''}</div>
          <div><b>{dash(low)}</b>Lowest</div>
        </div>
      </div>
      <div className="winrate">
        <div className="ends"><span>Won <b>{nf(s.won)}</b> · {share(s.won, fin, 1)}</span><span>{share(s.lost, fin, 1)} · <b>{nf(s.lost)}</b> lost</span></div>
        <RecordBar r={s} />
        <div className="mid">{nf(s.drew)} drawn · score {pc(scoreOf(s))}</div>
      </div>
      <div className="sgrid">
        <div><div className="k">Average opponent</div><div className="v">{dash(sum.avgOpponent)}</div>
          <div className="s">{gap == null ? ' ' : gap === 0 ? 'level with own rating' : `${Math.abs(gap)} ${gap > 0 ? 'above' : 'below'} own rating`}</div></div>
        <div><div className="k">Longest win streak</div><div className="v">{streak ? `${nf(streak.games)} ${streak.games === 1 ? 'game' : 'games'}` : '–'}</div>
          <div className="s">{streak ? fday(streak.from) + (dayKey(streak.from) !== dayKey(streak.to) ? ` to ${fday(streak.to)}` : '') : 'no wins yet'}</div></div>
        <div><div className="k">Best win</div><div className="v">{sum.bestWin ? sum.bestWin.rating : '–'}</div>
          <div className="s">{sum.bestWin
            ? <button className="slink" title="Open this game" onClick={() => openGame(sum.bestWin!.gameId)}>beat {sum.bestWin.opponent}{sum.bestWin.timeClass ? `, ${sum.bestWin.timeClass}` : ''}</button>
            : 'no rated opponent beaten'}</div></div>
        <div><div className="k">Against higher rated</div><div className="v">{nf(sum.vsHigher.won)} of {nf(sum.vsHigher.games)}</div>
          <div className="s">{sum.vsHigher.games ? `${share(sum.vsHigher.won, sum.vsHigher.games)} won` : 'none faced'}</div></div>
        <div><div className="k">Average game length</div><div className="v">{sum.avgMoves.all == null ? '–' : `${fixed(sum.avgMoves.all)} moves`}</div>
          <div className="s">{[sum.avgMoves.won != null && `wins ${fixed(sum.avgMoves.won, 0)}`, sum.avgMoves.lost != null && `losses ${fixed(sum.avgMoves.lost, 0)}`].filter(Boolean).join(' · ') || ' '}</div></div>
        <div><div className="k">Busiest day</div><div className="v">{sum.busiestDay ? `${nf(sum.busiestDay.games)} ${sum.busiestDay.games === 1 ? 'game' : 'games'}` : '–'}</div>
          <div className="s">{sum.busiestDay ? fday(sum.busiestDay.day) : ' '}</div></div>
      </div>
      <div className="mgroup">
        <h4>How games ended<em>share by checkmate</em></h4>
        {([['wins', sum.endings.won], ['losses', sum.endings.lost]] as const).map(([word, e]) => (
          <div key={word} className="meter"><span className="lb">{nf(total(e))} {word}</span><Stack parts={ends(e)} tall /><span className="rt">{share(e.checkmate, total(e))}</span></div>
        ))}
        <div className="mleg">{ENDS.map(([k, label], i) => <span key={k}><i style={{ background: SLATE[i] }} />{label}</span>)}</div>
      </div>
      <div className="mgroup">
        <h4>By colour<em>score</em></h4>
        {(['white', 'black'] as const).map((c) => (
          <div key={c} className="meter" title={`${nf(s.byColour[c].games)} games as ${cap(c)}`}>
            <span className="lb"><Swatch colour={c} /> {cap(c)}</span><RecordBar r={s.byColour[c]} /><span className="rt">{pc(scoreOf(s.byColour[c]), 0)}</span>
          </div>
        ))}
      </div>
      <div className="mgroup">
        <h4>Time-class mix</h4>
        <Stack parts={mix} tall />
        <div className="mleg">{mix.map((m, i) => <span key={m.label}><i style={{ background: SLATE[i % SLATE.length] }} />{m.label} {share(m.n, mixTotal)}</span>)}</div>
      </div>
    </div>
  );
}
