import { Link } from 'react-router-dom';
import { useApp } from '../context';

// A player's name as a link. Uploaded players have no player page (they are never merged by name), so
// their name runs an exact-name search of uploaded games instead.
export function PlayerName({ name, uploaded, className = 'plink' }: { name: string; uploaded: boolean; className?: string }) {
  const { runSearch, closeGame } = useApp();
  if (uploaded) {
    return <button className={className} onClick={(e) => { e.stopPropagation(); runSearch({ player: name, uploaded: 'true', exact: 'true' }); }}>{name}</button>;
  }
  return <Link className={className} to={`/players/${encodeURIComponent(name)}`} onClick={(e) => { e.stopPropagation(); closeGame(); }}>{name}</Link>;
}
