import { useRef, useState } from 'react';
import type { GameSummary } from '../../api/types';
import { BookmarkIcon } from '../../components/icons';
import { useApp } from '../../context';
import { SavePopover } from './SavePopover';

interface Props {
  game: Pick<GameSummary, 'id' | 'white' | 'black' | 'result' | 'opening'>;
  // How many of the user's playlists hold the game
  saved: number;
  className?: string;
  // The viewer's wide button with a label; otherwise a small icon
  labelled?: boolean;
}

// The bookmark on a game: filled when the game is in a playlist, opens the save popover. Signed out, it
// asks to sign in first and then carries on.
export function BookmarkButton({ game, saved, className = '', labelled }: Props) {
  const { needUser } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  const click = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (open) setOpen(false);
    else needUser('Sign in to save games to a playlist.', () => setOpen(true));
  };
  const title = saved ? `Saved in ${saved} ${saved === 1 ? 'playlist' : 'playlists'}` : 'Save to a playlist';
  return (
    <>
      {labelled ? (
        <button ref={ref} className={`btn savebtn${saved ? ' on' : ''} ${className}`} aria-expanded={open} onClick={click}>
          <BookmarkIcon on={saved > 0} /> {saved ? `Saved in ${saved}` : 'Save to playlist'}
        </button>
      ) : (
        <button ref={ref} className={`ico${saved ? ' on' : ''} ${className}`} title={title} aria-label={title} aria-expanded={open} onClick={click}>
          <BookmarkIcon on={saved > 0} />
        </button>
      )}
      {open && ref.current && <SavePopover game={game} anchor={ref.current} onClose={() => setOpen(false)} />}
    </>
  );
}
