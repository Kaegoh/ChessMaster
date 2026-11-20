// In-memory API log (design 5.10): latest 300 calls, never persisted, passwords masked
export interface LogEntry {
  id: number;
  at: Date;
  method: string;
  path: string;
  status: number;
  ms: number;
  timing: Record<string, number>; // Server-Timing: pg, mongo, app (milliseconds)
  req: unknown;
  res: unknown;
}

const MAX = 300;
let entries: LogEntry[] = [];
let seq = 0;
const listeners = new Set<() => void>();

export function record(e: Omit<LogEntry, 'id' | 'at'>): void {
  entries = [{ ...e, id: ++seq, at: new Date() }, ...entries].slice(0, MAX);
  listeners.forEach((l) => l());
}

export function clearLog(): void {
  entries = [];
  listeners.forEach((l) => l());
}

export function getLog(): LogEntry[] {
  return entries;
}

export function subscribeLog(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function parseServerTiming(header: string | null): Record<string, number> {
  const out: Record<string, number> = {};
  if (!header) return out;
  for (const part of header.split(',')) {
    const m = /^\s*([\w-]+)\s*;.*dur=([\d.]+)/.exec(part);
    if (m) out[m[1]] = Number(m[2]);
  }
  return out;
}

export function mask(body: unknown): unknown {
  if (body && typeof body === 'object' && 'password' in body) return { ...(body as object), password: '••••••••' };
  return body;
}
