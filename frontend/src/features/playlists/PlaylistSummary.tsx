import { ResultBar, cap, END_LABEL, nf } from '../../components/bits';
import { FitSpark } from '../../components/Charts';
import type { EndedBy } from '../../api/types';
import { fday } from '../players/format';
import { Kpi, SLATE, Stack } from '../players/parts';
import type { Count, Summary } from './summary';

function Legend({ parts }: { parts: Count[] }) {
  return (
    <div className="mleg">
      {parts.slice(0, 4).map(([name, n], i) => <span key={name}><i style={{ background: SLATE[Math.min(i, SLATE.length - 1)] }} />{name} {n}</span>)}
      {parts.length > 4 && <span>+{parts.length - 4} more</span>}
    </div>
  );
}

const stackParts = (parts: Count[]) => parts.map(([label, n]) => ({ label, n }));

// What the saved games add up to, worked out in the browser from the playlist itself
export function PlaylistSummary({ s }: { s: Summary }) {
  const n = s.games;
  const years = [s.from, s.to].filter((x): x is string => !!x).map((x) => x.slice(0, 4));
  const classes: Count[] = s.classes.map(([c, k]) => [cap(c), k]);
  return (
    <div className="card tabcard sumcard2">
      <div className="tabhead">
        <h3>Summary</h3>
        <span className="sp" />
        <span className="dim small">computed from the {n} {n === 1 ? 'game' : 'games'} in this playlist</span>
      </div>
      <div className="kpis">
        <Kpi k="Games" v={nf(n)} s={`${s.notes} with a note`} />
        <Kpi k="Average rating" v={s.avgRating != null ? nf(s.avgRating) : '–'} s={s.lowRating != null && s.highRating != null ? `${nf(s.lowRating)} to ${nf(s.highRating)}` : 'no ratings'} />
        <Kpi k="White / draw / Black" v={`${s.white}–${s.draws}–${s.black}`} s={`${Math.round((100 * s.white) / n)}% white wins`} />
        <Kpi k="Average length" v={s.avgMoves != null ? s.avgMoves.toFixed(1) : '–'} s="moves" />
        <Kpi k="Played" v={s.from && s.to ? (s.from.slice(0, 10) === s.to.slice(0, 10) ? fday(s.to) : `${fday(s.from)} – ${fday(s.to)}`) : '–'}
          s={years.length ? `${[...new Set(years)].join('–')} · UTC` : 'no dates'} />
        <Kpi k="Engine analysis" v={`${s.analysed} of ${n}`} s={s.analysed === 1 ? 'game analysed' : 'games analysed'} />
      </div>
      <div className="sumrow">
        <div className="mgroup">
          <h4>Results</h4>
          <ResultBar t={s} />
          <div className="line"><span>White <b>{s.white}</b></span><span>Draw <b>{s.draws}</b></span><span>Black <b>{s.black}</b></span></div>
        </div>
        <div className="mgroup">
          <h4>Openings <em>{s.families.length} {s.families.length === 1 ? 'family' : 'families'}</em></h4>
          <Stack tall parts={stackParts(s.families)} />
          <Legend parts={s.families} />
        </div>
        <div className="mgroup">
          <h4>Time classes &amp; endings</h4>
          <Stack tall parts={stackParts(classes)} />
          <Legend parts={classes} />
          <div className="line start"><span>Ended by: {s.endings.map(([e, k], i) => <span key={e}>{i > 0 && ', '}{END_LABEL[e as EndedBy].toLowerCase()} <b>{k}</b></span>)}</span></div>
        </div>
        <div className="mgroup">
          <h4>Rating spread <em>game average, low to high</em></h4>
          {s.spread.length >= 2 ? (
            <>
              <FitSpark vals={s.spread} h={44} set="b" color="#2f6bf0" sw={1.5} />
              <div className="line"><span>{nf(Math.round(s.spread[0]))}</span><span>{nf(Math.round(s.spread[s.spread.length - 1]))}</span></div>
            </>
          ) : <div className="line start"><span>{s.spread.length ? `One rated game: ${nf(Math.round(s.spread[0]))}` : 'No rated games'}</span></div>}
        </div>
      </div>
    </div>
  );
}
