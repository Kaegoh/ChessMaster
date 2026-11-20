// Copy and download for the viewer's PGN panel

// Game ids are letters and digits; anything else is replaced, as the backend does for its own file name
export function pgnFileName(gameId: string): string {
  return gameId.replace(/[^A-Za-z0-9_-]/g, '_') + '.pgn';
}

// True when the text reached the clipboard
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // No clipboard API (a page not served over HTTPS or localhost) or permission refused: the older way
  }
  try {
    const box = document.createElement('textarea');
    box.value = text;
    box.setAttribute('readonly', '');
    box.style.position = 'fixed';
    box.style.opacity = '0';
    document.body.appendChild(box);
    box.select();
    try {
      return document.execCommand('copy');
    } finally {
      box.remove();
    }
  } catch {
    return false;
  }
}

export function downloadText(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/x-chess-pgn' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  a.remove();
  // After the browser has started the download
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
