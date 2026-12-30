import '@fontsource-variable/instrument-sans/wdth.css';
import '@fontsource-variable/anek-bangla';
import './app.css';
import { LogOut } from 'lucide-react';
import { StrictMode, useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, NavLink, Outlet, Route, Routes, useLocation } from 'react-router';
import { call, useApi, type Alert, type Me } from './api';
import type { Lang } from './messages';
import { Alerts } from './pages/Alerts';
import { Brand, Landing, Login } from './pages/Doors';
import { MachinePage } from './pages/Machine';
import { Machines } from './pages/Machines';
import { ModelPage } from './pages/Model';
import { Settings } from './pages/Settings';
import { Preferences, recall, remember } from './Preferences';
import { AppContext, useMe, useWords, words } from './ui';

function Shell({ signOut }: { signOut: () => void }) {
  const w = useWords();
  const me = useMe();
  const { pathname } = useLocation();
  const alerts = useApi<Alert[]>('/alerts');
  const open = alerts.data?.filter((a) => !a.endedAt && !a.seenBy).length ?? 0;
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return <><a className="skip" href="#main">{w.t('nav.skip')}</a>
    <header className="bar"><div className="wrap top"><Brand to="/machines" /><nav aria-label={w.t('nav.menu')}><NavLink to="/machines">{w.t('nav.machines')}</NavLink><NavLink to="/alerts">{w.t('nav.alerts')}{open > 0 && <span className="n">{w.n(open)}</span>}</NavLink><NavLink to="/model">{w.t('nav.model')}</NavLink><NavLink to="/settings">{w.t('nav.settings')}</NavLink></nav><span className="gap" /><Preferences /><button className="btn quiet" onClick={signOut} title={me.name}><LogOut /><span className="wide-only">{w.t('nav.signOut')}</span></button></div></header>
    <main id="main" className="wrap page"><Outlet /></main></>;
}

function App() {
  const [lang, change] = useState<Lang>(() => (recall('lang') ?? (navigator.language.startsWith('bn') ? 'bn' : 'en')) === 'bn' ? 'bn' : 'en');
  const [me, setMe] = useState<Me | null>();
  const [demo, setDemo] = useState(false);
  const w = useMemo(() => words(lang), [lang]);
  const setLang = (l: Lang) => { remember('lang', l); change(l); };
  useEffect(() => { document.documentElement.lang = lang; document.title = w.t('app.name'); }, [lang, w]);
  useEffect(() => {
    call<Me | null>('GET', '/auth/me').then(setMe, () => setMe(null));
    call<{ demo: boolean }>('GET', '/status').then((s) => setDemo(s.demo), () => undefined);
    const out = () => setMe(null);
    window.addEventListener('signed-out', out);
    return () => window.removeEventListener('signed-out', out);
  }, []);
  if (me === undefined) return null;
  const signOut = () => { void call('POST', '/auth/logout').catch(() => undefined).finally(() => setMe(null)); };
  return <AppContext value={{ w, me, setLang }}><Routes>
    <Route index element={<Landing />} />
    <Route path="login" element={me ? <Navigate to="/machines" replace /> : <Login onDone={setMe} demo={demo} />} />
    <Route element={me ? <Shell signOut={signOut} /> : <Navigate to="/login" replace />}>
      <Route path="machines" element={<Machines />} /><Route path="machines/:id" element={<MachinePage />} /><Route path="alerts" element={<Alerts />} /><Route path="model" element={<ModelPage />} /><Route path="settings" element={<Settings />} />
    </Route>
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes></AppContext>;
}

const theme = recall('theme');
if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme;
createRoot(document.getElementById('root')!).render(<StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>);
