import { useCallback, useEffect, useRef, useState } from 'react';

// The value, once it has stopped changing for `ms`
export function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

// A text box over a value kept elsewhere (the URL): typing is local and committed once it pauses; a change
// of the outside value that the box did not cause replaces the text. `norm` gives the value a text stands
// for, so text that only differs in spelling ("b90", "B90") is not committed twice.
export function useDraft(value: string, commit: (v: string) => void, norm: (text: string) => string = (t) => t.trim(), ms = 400) {
  const [text, setText] = useState(value);
  const sent = useRef(value);
  const commitRef = useRef(commit);
  commitRef.current = commit;
  const normRef = useRef(norm);
  normRef.current = norm;
  useEffect(() => {
    if (value !== sent.current) {
      sent.current = value;
      setText(value);
    }
  }, [value]);
  const flush = useCallback((t: string) => {
    const v = normRef.current(t);
    if (v === sent.current) return;
    sent.current = v;
    commitRef.current(v);
  }, []);
  useEffect(() => {
    if (normRef.current(text) === sent.current) return;
    const timer = setTimeout(() => flush(text), ms);
    return () => clearTimeout(timer);
  }, [text, ms, flush]);
  return { text, setText, flush: () => flush(text) };
}
