import { useEffect, useRef, type ReactNode } from 'react';
import type { EndedBy, GameSummary, Rec, Tally } from '../api/types';

export const nf = (n: number) => n.toLocaleString('en-US');
export const pct = (a: number, b: number) => (b ? (100 * a / b < 1 && a ? '<1' : Math.round(100 * a / b)) + '%' : '–');
export const cap = (s: string) => s[0].toUpperCase() + s.slice(1);
// Game dates stay in UTC, as recorded in the PGN
export const day = (iso: string | null) => (iso ? iso.slice(0, 10) : '–');
// Account timestamps (playlists) in the viewer's local time zone
export const localDay = (iso: string) => new Date(iso).toLocaleDateString('en-CA');

export const END_LABEL: Record<EndedBy, string> = {
  checkmate: 'Checkmate', resignation: 'Resignation', time: 'Out of time', draw: 'Draw', other: 'Other',
};

// White wins / draw / black wins segments
export function ResultBar({ t }: { t: Pick<Tally, 'white' | 'draws' | 'black'> }) {
  const n = t.white + t.draws + t.black;
  if (!n) return <div className="wdb" />;
  const p = (x: number) => (100 * x) / n;
  const l = (x: number) => (p(x) >= 20 ? Math.round(p(x)) + '%' : '');
  return (
    <div className="wdb" title={`White ${t.white} · Draw ${t.draws} · Black ${t.black}`}>
      <span className="w" style={{ width: p(t.white) + '%' }}>{l(t.white)}</span>
      <span className="d" style={{ width: p(t.draws) + '%' }}>{l(t.draws)}</span>
      <span className="b" style={{ width: p(t.black) + '%' }}>{l(t.black)}</span>
    </div>
  );
}

// A player's own record: won / drew / lost
export function RecordBar({ r }: { r: Pick<Rec, 'won' | 'drew' | 'lost'> }) {
  const n = r.won + r.drew + r.lost || 1;
  return (
    <div className="wdl" title={`Won ${r.won} · Drew ${r.drew} · Lost ${r.lost}`}>
      <i className="w" style={{ width: (100 * r.won) / n + '%' }} />
      <i className="d" style={{ width: (100 * r.drew) / n + '%' }} />
      <i className="l" style={{ width: (100 * r.lost) / n + '%' }} />
    </div>
  );
}

export const score = (r: Pick<Rec, 'won' | 'drew' | 'lost'>) => {
  const n = r.won + r.drew + r.lost;
  return n ? Math.round((100 * (r.won + r.drew / 2)) / n) + '%' : '–';
};

export function mateColor(g: GameSummary): 'w' | 'b' | null {
  if (g.endedBy !== 'checkmate') return null;
  return g.result === '1-0' ? 'b' : g.result === '0-1' ? 'w' : null;
}

export function Loading({ text = 'Loading…' }: { text?: string }) {
  return <div className="loading">{text}</div>;
}

export function ErrorBox({ error, retry }: { error: unknown; retry?: () => void }) {
  const message = error instanceof Error ? error.message : 'Something went wrong';
  return (
    <div className="errbox">
      {message}
      {retry && <button className="btn sm" onClick={retry}>Try again</button>}
    </div>
  );
}

// Headings reveal word by word, panels fade and de-blur in when scrolled into view
const observer =
  typeof IntersectionObserver !== 'undefined'
    ? new IntersectionObserver(
        (es) => es.forEach((e) => {
          if (e.isIntersecting) {
            e.target.classList.add('vis');
            observer?.unobserve(e.target);
          }
        }),
        { threshold: 0.12, rootMargin: '0px 0px -5% 0px' },
      )
    : null;

export function useReveal<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (!observer) el.classList.add('vis');
    else observer.observe(el);
    return () => observer?.unobserve(el);
  }, []);
  return ref;
}

export function Words({ text, as = 'h2', base, className }: { text: string; as?: 'h1' | 'h2' | 'p'; base?: number; className?: string }) {
  const ref = useReveal<HTMLHeadingElement>();
  const Tag = as;
  let i = 0;
  const lines = text.split('\n');
  return (
    <Tag ref={ref} className={`words${className ? ' ' + className : ''}`} style={base ? ({ '--base': `${base}ms` } as React.CSSProperties) : undefined}>
      {lines.map((line, li) => (
        <span key={li}>
          {li > 0 && <br />}
          {line.split(/(\s+)/).map((w, wi) =>
            !w || /^\s+$/.test(w) ? w : <span key={wi} className="w8" style={{ '--i': i++ } as React.CSSProperties}>{w}</span>,
          )}
        </span>
      ))}
    </Tag>
  );
}

export function Reveal({ children, className = '', base, i, as = 'div', ...rest }: { children: ReactNode; className?: string; base?: number; i?: number; as?: 'div' | 'section' } & React.HTMLAttributes<HTMLDivElement>) {
  const ref = useReveal<HTMLDivElement>();
  const style = { ...(base ? { '--base': `${base}ms` } : {}), ...(i !== undefined ? { '--i': i } : {}) } as React.CSSProperties;
  const Tag = as;
  return (
    <Tag ref={ref} className={`rv ${className}`} style={style} onTransitionEnd={(e) => { if (e.propertyName === 'opacity') e.currentTarget.classList.add('done'); }} {...rest}>
      {children}
    </Tag>
  );
}
