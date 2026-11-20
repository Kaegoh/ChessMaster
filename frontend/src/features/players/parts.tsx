import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { RecordBar } from '../../components/bits';
import { rec } from './format';

// Small pieces shared by the leaderboard and the profile

export const playerPath = (username: string) => `/players/${encodeURIComponent(username)}`;

export function Avatar({ name, small }: { name: string; small?: boolean }) {
  return <span className={`av${small ? ' sm' : ''}`}>{(name[0] ?? '?').toUpperCase()}</span>;
}

// Lichess title (GM, IM, BOT, ...) beside a username
export function TitlePill({ title }: { title: string | null | undefined }) {
  return title ? <span className={`ttl${title === 'BOT' ? ' bot' : ''}`} title={title === 'BOT' ? 'Bot account' : `Lichess title: ${title}`}>{title}</span> : null;
}

// Avatar, name and title in a table cell
export function Who({ name, title, children }: { name: string; title?: string | null; children?: ReactNode }) {
  return <div className="who"><Avatar name={name} small />{children ?? <b>{name}</b>}<TitlePill title={title} /></div>;
}

// A name that opens that player's page without triggering the row's own click
export function PlayerLink({ name }: { name: string }) {
  return <Link className="plink2" to={playerPath(name)} onClick={(e) => e.stopPropagation()}>{name}</Link>;
}

// Record bar with the won–drew–lost figures beside it
export function RecCell({ r }: { r: { won: number; drew: number; lost: number } }) {
  return <div className="recc"><RecordBar r={r} /><span>{rec(r)}</span></div>;
}

export const SLATE = ['#2a2d33', '#6b7280', '#a3aab8', '#d3d7df', '#eceef2'];

// Shares of a whole as one segmented bar, darkest first
export function Stack({ parts, tall }: { parts: Array<{ n: number; label: string }>; tall?: boolean }) {
  const total = parts.reduce((s, p) => s + p.n, 0) || 1;
  return (
    <div className={`stack${tall ? ' tall' : ''}`}>
      {parts.map((p, i) => <i key={p.label} style={{ width: (100 * p.n) / total + '%', background: SLATE[i % SLATE.length] }} title={`${p.label} ${p.n}`} />)}
    </div>
  );
}

export function Swatch({ colour }: { colour: 'white' | 'black' }) {
  return <span className="sw" style={{ background: colour === 'white' ? '#fff' : '#2a2d33' }} />;
}

export function Seg<T extends string>({ value, options, onChange }: { value: T; options: Array<[T, string, { disabled?: boolean; title?: string }?]>; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map(([k, label, o]) => (
        <button key={k} className={k === value ? 'on' : ''} disabled={o?.disabled} title={o?.title} onClick={() => onChange(k)}>{label}</button>
      ))}
    </div>
  );
}

export function Kpi({ k, v, s, span, children }: { k: string; v?: ReactNode; s?: ReactNode; span?: number; children?: ReactNode }) {
  return (
    <div className="kpi" style={span ? { gridColumn: `span ${span}` } : undefined}>
      <div className="k">{k}</div>
      {children ?? <><div className="v">{v}</div><div className="s">{s || ' '}</div></>}
    </div>
  );
}

// Class for a signed figure: green for a gain, red for a loss, muted for no change
export const tone = (n: number | null | undefined): string => (n == null || n === 0 ? 'flat' : n > 0 ? 'gain' : 'loss');

// Signed figure: gains in green, losses in red
export function Delta({ n, text }: { n: number | null | undefined; text: string }) {
  return n == null ? <span className="fnt">–</span> : <span className={tone(n)}>{text}</span>;
}
