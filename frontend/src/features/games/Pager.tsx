import { nf } from '../../components/bits';

interface Props {
  page: number;
  // null when the total is not known
  pages: number | null;
  hasNext: boolean;
  busy: boolean;
  onPrev: () => void;
  onNext: () => void;
  compact?: boolean;
}

// Previous / Next over a cursor-paged list: one page at a time, no jump
export function Pager({ page, pages, hasNext, busy, onPrev, onNext, compact }: Props) {
  const label = <>Page <b className="tnum">{nf(page)}</b>{pages != null && <> of <span className="tnum">{nf(pages)}</span></>}</>;
  if (compact) {
    return (
      <span className="pager compact">
        <button className="ico" title="Previous page" aria-label="Previous page" disabled={page <= 1 || busy} onClick={onPrev}>‹</button>
        <span className="pg">{label}</span>
        <button className="ico" title="Next page" aria-label="Next page" disabled={!hasNext || busy} onClick={onNext}>›</button>
      </span>
    );
  }
  return (
    <span className="pager">
      <button className="btn sm" disabled={page <= 1 || busy} onClick={onPrev}>← Previous</button>
      <span className="pg">{label}</span>
      <button className="btn sm dark" disabled={!hasNext || busy} onClick={onNext}>Next →</button>
    </span>
  );
}
