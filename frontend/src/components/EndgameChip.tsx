import { useNavigate } from 'react-router-dom';
import type { EndgameLabel } from '../api/types';
import { useApp } from '../context';
import { endgamesPath, shortFamily } from '../features/endgames/endgames';

interface Props {
  endgame: EndgameLabel | null;
  // pill: on a game card; row: the short form in a table row; full: family and exact type, in the viewer
  as?: 'pill' | 'row' | 'full';
}

// The endgame a game finished in, as a quiet label that opens the games with the same material. Nothing is
// shown for a game that did not end in an endgame. It is a span, not a link, because cards are buttons.
export function EndgameChip({ endgame, as = 'pill' }: Props) {
  const navigate = useNavigate();
  const { closeGame } = useApp();
  if (!endgame) return null;
  const go = (e: React.SyntheticEvent) => {
    e.stopPropagation();
    e.preventDefault();
    closeGame();
    navigate(endgamesPath(endgame.family, as === 'full' ? endgame.type : null));
  };
  const text = as === 'row' ? shortFamily(endgame.family) : as === 'full' ? `${endgame.family} · ${endgame.type}` : endgame.family;
  return (
    <span className={as === 'row' ? 'egchip' : 'pill eg'} role="link" tabIndex={0}
      title={`${endgame.family}: ${endgame.type}. Show games that ended like this.`}
      onClick={go} onKeyDown={(e) => { if (e.key === 'Enter') go(e); }}>
      {text}
    </span>
  );
}
