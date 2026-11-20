import { useState, useSyncExternalStore } from 'react';
import { clearLog, getLog, subscribeLog, type LogEntry } from '../api/log';

const fm = (ms: number) => (ms < 0.01 ? '<0.01 ms' : ms < 1 ? ms.toFixed(2) + ' ms' : ms < 10 ? ms.toFixed(1) + ' ms' : Math.round(ms) + ' ms');

// Expected stores, used only when a response has no Server-Timing header
function expected(method: string, path: string): string {
  if (path.startsWith('/api/explorer')) return 'MongoDB + PostgreSQL';
  if (path.startsWith('/api/uploads') && method === 'POST') return 'PostgreSQL + MongoDB';
  return 'PostgreSQL';
}

// Which database served the call, from the backend's Server-Timing header (pg, mongo)
function dbLabel(e: LogEntry): string {
  const parts = [];
  if (e.timing.pg) parts.push(`PostgreSQL ${fm(e.timing.pg)}`);
  if (e.timing.mongo) parts.push(`MongoDB ${fm(e.timing.mongo)}`);
  if (parts.length) return parts.join(' · ');
  return 'app' in e.timing ? 'No database' : expected(e.method, e.path);
}

export function useLog(): LogEntry[] {
  return useSyncExternalStore(subscribeLog, getLog);
}

export function ApiLog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const log = useLog();
  const [filter, setFilter] = useState('ALL');
  const [openId, setOpenId] = useState<number | null>(null);
  const rows = log.filter((e) => filter === 'ALL' || e.method === filter);
  const n = rows.length;
  const avg = n ? rows.reduce((a, e) => a + e.ms, 0) / n : 0;
  const slow = n ? rows.reduce((a, e) => (e.ms > a.ms ? e : a)) : null;
  const j = (o: unknown) => (o == null ? '(none)' : typeof o === 'string' ? o : JSON.stringify(o, null, 1));
  return (
    <div className={`logd${open ? ' open' : ''}`}>
      <div className="logh">
        <b>API log</b>
        <span className="seg logf">
          {['ALL', 'GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map((m) => (
            <button key={m} className={filter === m ? 'on' : ''} onClick={() => setFilter(m)}>{m === 'ALL' ? 'All' : m}</button>
          ))}
        </span>
        <span className="sum">
          {slow && `${n} calls · average ${fm(avg)} · slowest ${fm(slow.ms)} (${slow.method} ${slow.path.split('?')[0]}) · live, timed in the browser; database times from Server-Timing`}
        </span>
        <button className="btn sm" onClick={() => { clearLog(); setOpenId(null); }}>Clear</button>
        <button className="btn sm" onClick={onClose}>Close</button>
      </div>
      <div className="logb">
        {open && (rows.length ? rows.map((e) => (
          <div key={e.id}>
            <div className="lrow" onClick={() => setOpenId(openId === e.id ? null : e.id)}>
              <span className="tm">{e.at.toTimeString().slice(0, 8)}</span>
              <span className={`meth ${e.method}`}>{e.method}</span>
              <span className="pa" title={e.path}>{e.path}</span>
              <span className="db" title={dbLabel(e)}>{dbLabel(e)}</span>
              <span className={`st${e.status >= 400 || e.status === 0 ? ' bad' : ''}`}>{e.status || 'ERR'}</span>
              <span className="ms">{fm(e.ms)}</span>
            </div>
            {openId === e.id && (
              <div className="ldet">
                <div><h5>Request</h5><pre>{`${e.method} ${e.path}`}{e.req != null ? '\n\n' + j(e.req) : ''}</pre></div>
                <div><h5>Response · {e.status} · {fm(e.ms)}{e.timing.app ? ` · server ${fm(e.timing.app)}` : ''}</h5><pre>{j(e.res)}</pre></div>
              </div>
            )}
          </div>
        )) : <div className="lempty">No calls yet. Use the page and they will appear here.</div>)}
      </div>
    </div>
  );
}
