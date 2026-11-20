import { useEffect, useRef, useState } from 'react';
import { api, ApiError } from '../api/client';
import { useApp } from '../context';

const USERNAME = /^[A-Za-z0-9_-]{3,20}$/;

// Sign in and registration (design 5.7); the session is an httpOnly cookie, nothing is stored here
export function AuthModal() {
  const { auth, closeAuth, setUser, toast } = useApp();
  const open = auth !== null;
  const [mode, setMode] = useState<'in' | 'up'>('in');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const userRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setMode('in');
    setPassword('');
    setConfirm('');
    setErr('');
    setTimeout(() => userRef.current?.focus(), 50);
  }, [open]);

  const submit = async () => {
    const u = username.trim();
    if (!USERNAME.test(u)) return setErr('Username must be 3 to 20 letters, numbers, _ or -.');
    if (password.length < 8) return setErr('Password must be at least 8 characters.');
    if (mode === 'up' && password !== confirm) return setErr('Passwords don’t match.');
    setBusy(true);
    try {
      const { user } = mode === 'up' ? await api.register(u, password) : await api.login(u, password);
      setPassword('');
      setConfirm('');
      setUser(user);
      toast(`Signed in as ${user.username}`);
      closeAuth(true);
    } catch (e) {
      if (e instanceof ApiError && e.code === 'username_taken') setErr('That username is taken. Sign in instead, or pick another.');
      else if (e instanceof ApiError && e.code === 'invalid_credentials') setErr('Wrong username or password. New here? Create an account.');
      else setErr(e instanceof Error ? e.message : 'Something went wrong');
    } finally {
      setBusy(false);
    }
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') closeAuth(false);
    if (e.key === 'Enter' && !busy && (e.target as HTMLElement).tagName === 'INPUT') submit();
  };
  const title = mode === 'up' ? 'Create account' : 'Sign in';
  return (
    <div className={`modal${open ? ' open' : ''}`} onClick={(e) => { if (e.target === e.currentTarget) closeAuth(false); }} onKeyDown={onKey}>
      <div className="sheet auth">
        <div className="bar">
          <span className="dots"><i style={{ background: '#ff5f57', cursor: 'pointer' }} onClick={() => closeAuth(false)} /><i style={{ background: '#febc2e' }} /><i style={{ background: '#28c840' }} /></span>
          <span className="t">{title}</span><span className="acts" />
        </div>
        <div className="body">
          <div className="tabs">
            <button className={mode === 'in' ? 'on' : ''} onClick={() => { setMode('in'); setErr(''); }}>Sign in</button>
            <button className={mode === 'up' ? 'on' : ''} onClick={() => { setMode('up'); setErr(''); }}>Create account</button>
          </div>
          {auth?.why && <div style={{ color: 'var(--muted)', marginBottom: 14 }}>{auth.why}</div>}
          <div className="f"><label>Username</label>
            <input ref={userRef} className="in" type="text" autoComplete="username" autoCapitalize="off" spellCheck={false} maxLength={20}
              placeholder="3 to 20 letters, numbers, _ or -" value={username} onChange={(e) => setUsername(e.target.value)} /></div>
          <div className="f"><label>Password</label>
            <input className="in" type="password" autoComplete={mode === 'up' ? 'new-password' : 'current-password'} placeholder="At least 8 characters"
              value={password} onChange={(e) => setPassword(e.target.value)} /></div>
          {mode === 'up' && (
            <div className="f"><label>Confirm password</label>
              <input className="in" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} /></div>
          )}
          <div className="err">{err}</div>
          <button className="btn dark" style={{ width: '100%', justifyContent: 'center', marginTop: 6 }} disabled={busy} onClick={submit}>{title}</button>
        </div>
      </div>
    </div>
  );
}
