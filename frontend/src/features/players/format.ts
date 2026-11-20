import { nf } from '../../components/bits';

// Text formats shared by the Players pages. Game dates stay in UTC, as in the rest of the app.

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const two = (n: number) => String(n).padStart(2, '0');

// '30 Jan' from an ISO instant or a 'YYYY-MM-DD' day
export function fday(iso: string | null | undefined): string {
  if (!iso) return '–';
  const d = new Date(iso);
  return isNaN(d.getTime()) ? '–' : `${d.getUTCDate()} ${MON[d.getUTCMonth()]}`;
}
export function fdayYear(iso: string | null | undefined): string {
  if (!iso) return '–';
  const d = new Date(iso);
  return isNaN(d.getTime()) ? '–' : `${fday(iso)} ${d.getUTCFullYear()}`;
}
// '30 Jan 17:11'
export function ftime(iso: string | null | undefined): string {
  if (!iso) return '–';
  const d = new Date(iso);
  return isNaN(d.getTime()) ? '–' : `${fday(iso)} ${two(d.getUTCHours())}:${two(d.getUTCMinutes())}`;
}
// '1 Jan to 30 Jan 2025', or one day when both are the same
export function fspan(from: string | null | undefined, to: string | null | undefined): string {
  if (!from || !to) return fdayYear(from ?? to);
  if (from.slice(0, 10) === to.slice(0, 10)) return fdayYear(to);
  return `${from.slice(0, 4) === to.slice(0, 4) ? fday(from) : fdayYear(from)} to ${fdayYear(to)}`;
}
export const dayKey = (iso: string) => iso.slice(0, 10);

// Signed whole number with a real minus sign
export const sgn = (n: number | null | undefined): string => (n == null ? '–' : n > 0 ? '+' + nf(n) : n < 0 ? '−' + nf(-n) : '0');
export const dash = (n: number | null | undefined): string => (n == null ? '–' : String(n));
// A percent the API already computed
export const pc = (x: number | null | undefined, dp = 1): string => (x == null || isNaN(x) ? '–' : x.toFixed(dp) + '%');
// A share of a total
export const share = (a: number, b: number, dp = 0): string => (b ? ((100 * a) / b).toFixed(dp) + '%' : '–');
export const fixed = (x: number | null | undefined, dp = 1): string => (x == null ? '–' : x.toFixed(dp));
export const rec = (r: { won: number; drew: number; lost: number }) => `${nf(r.won)}–${nf(r.drew)}–${nf(r.lost)}`;

// '1 game', '2,104 games'
export const games = (n: number): string => `${nf(n)} ${n === 1 ? 'game' : 'games'}`;

export const CLASS_SHORT: Record<string, string> = { ultrabullet: 'Ultra', bullet: 'Bullet', blitz: 'Blitz', rapid: 'Rapid', classical: 'Classical' };
