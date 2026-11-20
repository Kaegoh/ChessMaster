import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from './client';
import { clearLog, getLog } from './log';
import { copyText, downloadText, pgnFileName } from './pgn';

const PGN = '[White "a"]\n[Black "b"]\n\n1. e4 e5 *\n';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  clearLog();
});

describe('api.gamePgn', () => {
  it('returns the text as sent and records the call in the API log', async () => {
    const fetchMock = vi.fn(async () => new Response(PGN, {
      headers: { 'Content-Type': 'application/x-chess-pgn; charset=utf-8', 'Server-Timing': 'pg;dur=1.5, mongo;dur=2.0, app;dur=4.0' },
    }));
    vi.stubGlobal('fetch', fetchMock);
    expect(await api.gamePgn('a b/c')).toBe(PGN);
    expect(fetchMock).toHaveBeenCalledWith('/api/games/a%20b%2Fc/pgn', expect.objectContaining({ method: 'GET', credentials: 'include' }));
    expect(getLog()[0]).toMatchObject({ method: 'GET', path: '/api/games/a%20b%2Fc/pgn', status: 200, res: PGN, timing: { pg: 1.5, mongo: 2, app: 4 } });
  });

  it('does not read a PGN that happens to be valid JSON as JSON', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('1')));
    expect(await api.gamePgn('x')).toBe('1');
  });

  it('turns the error body into an ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{"error":{"code":"not_found","message":"Game not found"}}', { status: 404 })));
    const err = await api.gamePgn('nope').catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 404, code: 'not_found', message: 'Game not found' });
    expect(getLog()[0]).toMatchObject({ status: 404, res: { error: { code: 'not_found', message: 'Game not found' } } });
  });

  it('reports an unreachable server', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('failed'); }));
    await expect(api.gamePgn('x')).rejects.toMatchObject({ status: 0, code: 'network' });
  });
});

describe('pgnFileName', () => {
  it('names the file after the game', () => {
    expect(pgnFileName('YXrmIso4')).toBe('YXrmIso4.pgn');
    expect(pgnFileName('up_12-a')).toBe('up_12-a.pgn');
  });
  it('replaces characters that do not belong in a file name', () => {
    expect(pgnFileName('a/b"c d.é')).toBe('a_b_c_d__.pgn');
  });
});

// A stand-in for the page: records what the fallback and the download do
function fakeDocument(execCommand: () => boolean) {
  const made: Array<Record<string, unknown>> = [];
  const attached: unknown[] = [];
  const doc = {
    createElement: (tag: string) => {
      const el: Record<string, unknown> = { tag, style: {}, setAttribute: vi.fn(), select: vi.fn(), click: vi.fn() };
      el.remove = () => { attached.splice(attached.indexOf(el), 1); };
      made.push(el);
      return el;
    },
    body: { appendChild: (el: unknown) => { attached.push(el); } },
    execCommand: vi.fn(execCommand),
  };
  vi.stubGlobal('document', doc);
  return { made, attached, doc };
}

describe('copyText', () => {
  it('uses the clipboard API when it works', async () => {
    const writeText = vi.fn(async () => {});
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    expect(await copyText(PGN)).toBe(true);
    expect(writeText).toHaveBeenCalledWith(PGN);
  });

  it('falls back to a hidden text box when the clipboard API is missing or refuses', async () => {
    for (const nav of [{}, { clipboard: { writeText: async () => { throw new Error('denied'); } } }]) {
      vi.stubGlobal('navigator', nav);
      const page = fakeDocument(() => true);
      expect(await copyText(PGN)).toBe(true);
      expect(page.made[0]).toMatchObject({ tag: 'textarea', value: PGN });
      expect(page.made[0].select).toHaveBeenCalled();
      expect(page.doc.execCommand).toHaveBeenCalledWith('copy');
      expect(page.attached).toEqual([]);
    }
  });

  it('says so when nothing worked', async () => {
    vi.stubGlobal('navigator', {});
    const refused = fakeDocument(() => false);
    expect(await copyText(PGN)).toBe(false);
    expect(refused.attached).toEqual([]);
    const broken = fakeDocument(() => { throw new Error('not supported'); });
    expect(await copyText(PGN)).toBe(false);
    expect(broken.attached).toEqual([]);
  });
});

describe('downloadText', () => {
  it('clicks a temporary link to a blob of the text, then frees it', async () => {
    vi.useFakeTimers();
    const page = fakeDocument(() => true);
    let blob: Blob | undefined;
    const createObjectURL = vi.fn((b: Blob) => { blob = b; return 'blob:x'; });
    const revokeObjectURL = vi.fn();
    vi.stubGlobal('URL', { createObjectURL, revokeObjectURL });
    downloadText('YXrmIso4.pgn', PGN);
    expect(page.made[0]).toMatchObject({ tag: 'a', href: 'blob:x', download: 'YXrmIso4.pgn' });
    expect(page.made[0].click).toHaveBeenCalledTimes(1);
    expect(page.attached).toEqual([]);
    expect(blob!.type).toBe('application/x-chess-pgn');
    expect(await blob!.text()).toBe(PGN);
    expect(revokeObjectURL).not.toHaveBeenCalled();
    vi.runAllTimers();
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:x');
  });
});
