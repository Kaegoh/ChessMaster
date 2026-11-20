// Small line icons, drawn at the size the tables use

export const SearchIcon = ({ size = 16 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true"><circle cx="8" cy="8" r="5.2" /><path d="M12 12l3.6 3.6" /></svg>
);
export const BookmarkIcon = ({ on = false }: { on?: boolean }) => (
  <svg width="14" height="14" viewBox="0 0 14 14" fill={on ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" aria-hidden="true"><path d="M3.2 1.8h7.6v10.6L7 9.6l-3.8 2.8z" /></svg>
);
export const PenIcon = () => (
  <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9.3 2.3l2.4 2.4-6.9 6.9-3 .6.6-3z" /></svg>
);
export const BinIcon = () => (
  <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M2.5 4h9M5.5 4V2.5h3V4M3.6 4l.6 7.5h5.6l.6-7.5" /></svg>
);
export const PlusIcon = () => (
  <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true"><path d="M6 1.5v9M1.5 6h9" /></svg>
);
