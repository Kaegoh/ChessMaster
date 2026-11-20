// Lichess chess-openings table (CC0), shipped as public/openings.json: [eco, name, SAN moves]
export type OpeningRow = [string, string, string];
export interface Opening {
  eco: string;
  name: string;
}

export class Openings {
  private byMoves: Map<string, OpeningRow>;
  constructor(public rows: OpeningRow[]) {
    this.byMoves = new Map(rows.map((r) => [r[2], r]));
  }

  // Longest named prefix, so a line keeps its last name after an unnamed move
  forPath(path: string[]): Opening | null {
    for (let k = path.length; k > 0; k--) {
      const r = this.byMoves.get(path.slice(0, k).join(' '));
      if (r) return { eco: r[0], name: r[1] };
    }
    return null;
  }

  exact(path: string[]): Opening | null {
    const r = this.byMoves.get(path.join(' '));
    return r ? { eco: r[0], name: r[1] } : null;
  }

  // By name or ECO prefix, shortest line first
  search(text: string, limit = 5): OpeningRow[] {
    const t = text.toLowerCase();
    const rank = (r: OpeningRow) => (r[1].toLowerCase().startsWith(t) || r[0].toLowerCase().startsWith(t) ? 0 : 1);
    return this.rows
      .filter((r) => r[1].toLowerCase().includes(t) || r[0].toLowerCase().startsWith(t))
      // Names that start with the text first, then the shortest line
      .sort((a, b) => rank(a) - rank(b) || a[2].split(' ').length - b[2].split(' ').length || a[1].localeCompare(b[1]))
      .slice(0, limit);
  }
}

export async function loadOpenings(): Promise<Openings> {
  const res = await fetch('/openings.json');
  if (!res.ok) throw new Error('Could not load the openings table');
  return new Openings((await res.json()) as OpeningRow[]);
}
