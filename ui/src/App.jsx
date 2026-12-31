import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, Navigate, Route, Routes, useLocation, useNavigationType, useParams } from 'react-router';
import { api, AUTH_EVENT } from './lib/api.js';
import { cheerFor } from './lib/crowd.js';
import { usePoll } from './lib/hooks.js';
import { GOING } from './lib/jobs.js';
import { sourceSummary } from './lib/labels.js';
import { useApi } from './lib/store.js';
import { CrowdMoment } from './components/Crowd.jsx';
import { Menu, PhoneMenu } from './components/Menu.jsx';
import { First } from './pages/First.jsx';
import { Home } from './pages/Home.jsx';
import { Discover } from './pages/Discover.jsx';
import { LibraryPage } from './pages/LibraryPage.jsx';
import { CollectionPage } from './pages/Collection.jsx';
import { SetDetail, Sets } from './pages/Sets.jsx';
import { CollectionScenesPage } from './pages/CollectionScenes.jsx';
import { LibraryTag, LibraryTags } from './pages/LibraryTags.jsx';
import { AskAI } from './pages/AskAI.jsx';
import { NewCutPage } from './pages/NewCut.jsx';
import { MatchPage } from './pages/Match.jsx';
import { MyCuts } from './pages/MyCuts.jsx';
import { Community, CommunityCut, SharePage } from './pages/Community.jsx';
import { Jobs } from './pages/Jobs.jsx';
import { Health } from './pages/Health.jsx';
import { Empty, Loading } from './components/ui.jsx';
import { ErrorBoundary, LoadingBar, StatusChecker, Toasts } from './components/shell.jsx';
import { Logs } from './pages/Logs.jsx';
import { t } from './i18n/index.js';

// Keep the editors, detail pages and settings out of the initial download.
const CutPage = lazy(() => import('./pages/Make.jsx').then((m) => ({ default: m.CutPage })));
const OfferPage = lazy(() => import('./pages/Make.jsx').then((m) => ({ default: m.OfferPage })));
const MovieCastRedirect = lazy(() => import('./pages/Movie.jsx').then((m) => ({ default: m.MovieCastRedirect })));
const MoviePage = lazy(() => import('./pages/Movie.jsx').then((m) => ({ default: m.MoviePage })));
const ScenesPage = lazy(() => import('./pages/Scenes.jsx').then((m) => ({ default: m.ScenesPage })));
const ShowPage = lazy(() => import('./pages/Show.jsx').then((m) => ({ default: m.ShowPage })));
const SeasonPage = lazy(() => import('./pages/Season.jsx').then((m) => ({ default: m.SeasonPage })));
const EpisodePage = lazy(() => import('./pages/Episode.jsx').then((m) => ({ default: m.EpisodePage })));
const CutDetail = lazy(() => import('./pages/CutDetail.jsx').then((m) => ({ default: m.CutDetail })));
const CutPosterRedirect = lazy(() => import('./pages/CutDetail.jsx').then((m) => ({ default: m.CutPosterRedirect })));
const CutScenes = lazy(() => import('./pages/CutScenes.jsx').then((m) => ({ default: m.CutScenes })));
const EffectCraftPage = lazy(() => import('./pages/EffectCraft.jsx').then((m) => ({ default: m.EffectCraftPage })));
const SettingsPage = lazy(() => import('./pages/SettingsHome.jsx').then((m) => ({ default: m.SettingsPage })));
const Build = lazy(() => import('./pages/Build.jsx').then((m) => ({ default: m.Build })));
const Arrange = lazy(() => import('./pages/Arrange.jsx').then((m) => ({ default: m.Arrange })));
const TimelineEdit = lazy(() => import('./pages/TimelineEdit.jsx').then((m) => ({ default: m.TimelineEdit })));
const VirtualPage = lazy(() => import('./pages/Virtual.jsx').then((m) => ({ default: m.VirtualPage })));
const VirtualLibrary = lazy(() => import('./pages/VirtualLibrary.jsx').then((m) => ({ default: m.VirtualLibrary })));
const VirtualCredits = lazy(() => import('./pages/Virtual.jsx').then((m) => ({ default: m.VirtualCredits })));
const VirtualStart = lazy(() => import('./pages/Virtual.jsx').then((m) => ({ default: m.VirtualStart })));
const VirtualPoints = lazy(() => import('./pages/VirtualShow.jsx').then((m) => ({ default: m.VirtualPoints })));
const JoinShow = lazy(() => import('./pages/VirtualShow.jsx').then((m) => ({ default: m.JoinShow })));
const VirtualJoins = lazy(() => import('./pages/VirtualJoins.jsx').then((m) => ({ default: m.VirtualJoins })));
const VirtualIntermission = lazy(() => import('./pages/VirtualIntermission.jsx').then((m) => ({ default: m.VirtualIntermission })));
const VirtualPicture = lazy(() => import('./pages/VirtualPicture.jsx').then((m) => ({ default: m.VirtualPicture })));
const VirtualPoster = lazy(() => import('./pages/PosterPage.jsx').then((m) => ({ default: m.VirtualPoster })));
const CollectionPosterPage = lazy(() => import('./pages/PosterPage.jsx').then((m) => ({ default: m.CollectionPosterPage })));
const CategoryPoster = lazy(() => import('./pages/PosterPage.jsx').then((m) => ({ default: m.CategoryPoster })));
const Categories = lazy(() => import('./pages/Categories.jsx').then((m) => ({ default: m.Categories })));
const CategoryPage = lazy(() => import('./pages/Categories.jsx').then((m) => ({ default: m.CategoryPage })));
const Find = lazy(() => import('./pages/Find.jsx').then((m) => ({ default: m.Find })));

// How much is being made, for the menu. The crowd cheers for what got done, whoever started it.
function useRunning() {
  const jobs = useApi('/jobs', { quiet: true });
  usePoll(jobs.reload, 5000, true);
  const list = jobs.data?.jobs;
  const opened = useRef(true);
  useEffect(() => {
    if (!list) return;
    cheerFor(list, opened.current);
    opened.current = false;
  }, [list]);
  return (list || []).filter((j) => GOING.includes(j.status)).length;
}

// A FansCut that has no films to read asks for them first, on the pages somebody new lands on.
// Its page stays until it says it is done: connecting the films is only its first step.
function useFirst(where) {
  const settings = useApi('/settings', { quiet: true });
  const [step, setStep] = useState(null); // 'open' | 'done'
  const asks = /^\/(discover|community|my-cuts|$)/.test(where);
  const none = sourceSummary(settings.data)?.on === 0;
  if (asks && none && !step) setStep('open');
  if (!asks && step === 'open') setStep(null); // off to the settings, to do it by hand
  return { wait: asks && !settings.data && !settings.error, first: asks && step === 'open', done: () => setStep('done') };
}

// Old bookmarks keep working.
function OldCut() {
  const { key } = useParams();
  return <Navigate to={`/series/${encodeURIComponent(key)}`} replace />;
}
function OldTimeline() {
  const { tid } = useParams();
  return <Navigate to={`/cuts/${encodeURIComponent(tid)}/arrange`} replace />;
}
// The old timeline editor's URL: Arrange is the editor now.
function OldEdit() {
  const { id } = useParams();
  return <Navigate to={`/cuts/${encodeURIComponent(id)}/arrange`} replace />;
}

// server.auth = "api_key": ask for the key once; the server keeps it in a cookie.
function KeyGate() {
  const [key, setKey] = useState('');
  const [err, setErr] = useState(null);
  const submit = async (e) => {
    e.preventDefault();
    try {
      await api('/auth/login', { method: 'POST', body: { key } });
      window.location.reload();
    } catch (x) {
      setErr(x.message);
    }
  };
  return (
    <main className="main" style={{ display: 'grid', placeItems: 'center', minHeight: '100vh' }}>
      <form onSubmit={submit} className="card" style={{ padding: 24, width: 'min(420px, 92vw)' }}>
        <h1 className="sh" style={{ marginTop: 0 }}>{t('auth.title')}</h1>
        <p className="muted tiny">{t('auth.hint')}</p>
        <input className="inp mono" type="password" autoComplete="current-password" aria-label="API key"
          value={key} onChange={(e) => setKey(e.target.value)} autoFocus style={{ width: '100%' }} />
        {err && <p role="alert" className="tiny" style={{ color: 'var(--danger, #b42318)' }}>{err}</p>}
        <button className="btn btn-primary" type="submit" style={{ marginTop: 12 }} disabled={!key}>{t('auth.unlock')}</button>
      </form>
    </main>
  );
}

// New pages start at the top. Leave filters, history and links into a page alone.
function usePageScroll() {
  const { pathname, search, hash } = useLocation();
  const navigation = useNavigationType();
  const section = pathname === '/settings' ? search : new URLSearchParams(search).get('extra');
  const page = `${pathname}:${section || ''}`;
  const previous = useRef(page);
  useLayoutEffect(() => {
    if (previous.current !== page && !hash && navigation !== 'POP') window.scrollTo(0, 0);
    previous.current = page;
  }, [page, navigation, hash]);
}

export function App() {
  usePageScroll();
  const [locked, setLocked] = useState(false);
  useEffect(() => {
    const on = () => setLocked(true);
    window.addEventListener(AUTH_EVENT, on);
    return () => window.removeEventListener(AUTH_EVENT, on);
  }, []);
  const running = useRunning();
  const where = useLocation().pathname;
  const { wait, first, done } = useFirst(where);
  useEffect(() => {
    // detail pages set their own (the movie or show name); these are the fixed ones
    const fixed = { '/': 'My cuts', '/discover': 'Ideas', '/library': 'Library', '/sets': 'Sets', '/categories': 'Categories', '/virtual': 'Join a series', '/my-cuts': 'My cuts', '/jobs': 'Activity',
      '/health': 'Health', '/settings': 'Settings', '/logs': 'Logs' };
    if (fixed[where] && !first) document.title = `${fixed[where]} · FansCut`;
  }, [where, first]);
  if (locked) return <KeyGate />;
  if (first) return <ErrorBoundary resetKey={where}><First onDone={done} /><Toasts /></ErrorBoundary>;
  // The editor is full screen, like an NLE: no app sidebar (its bar has a Home link).
  if (/^\/cuts\/[^/]+\/(arrange|find|advanced)\/?$/.test(where)) {
    return (
      <div className="shell-full">
        <LoadingBar />
        <main className="main main-full">
          <StatusChecker />
          <ErrorBoundary resetKey={where}>
            <Suspense fallback={<div className="page"><Loading /></div>}>
              <Routes><Route path="/cuts/:id/arrange" element={<Arrange />} /><Route path="/cuts/:id/find" element={<Find />} /><Route path="/cuts/:id/advanced" element={<TimelineEdit />} /></Routes>
            </Suspense>
          </ErrorBoundary>
        </main>
        <CrowdMoment />
        <Toasts />
      </div>
    );
  }
  return (
    <div className="shell">
      <LoadingBar />
      <Menu running={running} />
      <main className="main">
        <StatusChecker />
        <ErrorBoundary resetKey={where}>
        <Suspense fallback={<div className="page"><Loading /></div>}>
        {wait ? <div className="page"><Loading /></div> : <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/discover" element={<Discover />} />
          <Route path="/discover/:id" element={<OfferPage />} />
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/library/tags" element={<LibraryTags />} />
          <Route path="/library/tags/:tag" element={<LibraryTag />} />
          <Route path="/collections/:id" element={<CollectionPage />} />
          <Route path="/collections/:id/scenes" element={<CollectionScenesPage />} />
          <Route path="/movies/:key" element={<MoviePage />} />
          <Route path="/movies/:key/scenes" element={<ScenesPage />} />
          <Route path="/movies/:key/cast" element={<MovieCastRedirect />} />
          <Route path="/sets" element={<Sets />} />
          <Route path="/sets/:tag" element={<SetDetail />} />
          <Route path="/series/:key" element={<ShowPage />} />
          <Route path="/series/:key/match" element={<MatchPage />} />
          <Route path="/series/:key/season/:season" element={<SeasonPage />} />
          <Route path="/series/:key/episode/:eid" element={<EpisodePage />} />
          <Route path="/series/:key/join" element={<JoinShow />} />
          <Route path="/series/:key/cut" element={<OldCut />} />
          <Route path="/series/:key/timelines/:tid" element={<OldTimeline />} />
          <Route path="/cuts/:id" element={<CutPage />} />
          <Route path="/cuts/:id/change" element={<CutDetail />} />
          <Route path="/cuts/:id/build" element={<Build />} />
          <Route path="/cuts/:id/effectcraft" element={<EffectCraftPage />} />
          <Route path="/cuts/:id/poster" element={<CutPosterRedirect />} />
          <Route path="/cuts/:id/scenes" element={<CutScenes />} />
          <Route path="/cuts/:id/edit" element={<OldEdit />} />
          <Route path="/cuts/:id/share" element={<SharePage key="timeline" kind="timeline" />} />
          <Route path="/my-cuts" element={<MyCuts />} />
          <Route path="/community" element={<Community />} />
          <Route path="/community/:id" element={<CommunityCut />} />
          <Route path="/virtual" element={<VirtualLibrary />} />
          <Route path="/virtual/:id" element={<VirtualPage />} />
          <Route path="/virtual/:id/credits/:n" element={<VirtualCredits />} />
          <Route path="/virtual/:id/start/:n" element={<VirtualStart />} />
          <Route path="/virtual/:id/points" element={<VirtualPoints />} />
          <Route path="/virtual/:id/joins" element={<VirtualJoins />} />
          <Route path="/virtual/:id/intermission" element={<VirtualIntermission />} />
          <Route path="/virtual/:id/picture" element={<VirtualPicture />} />
          <Route path="/virtual/:id/cover" element={<VirtualPoster />} />
          <Route path="/virtual/:id/share" element={<SharePage key="virtual" kind="virtual" />} />
          <Route path="/collections/:id/poster" element={<CollectionPosterPage />} />
          <Route path="/categories" element={<Categories />} />
          <Route path="/categories/:id" element={<CategoryPage />} />
          <Route path="/categories/:id/cover" element={<CategoryPoster />} />
          <Route path="/new" element={<NewCutPage />} />
          <Route path="/ask-ai" element={<AskAI />} />
          <Route path="/jobs" element={<Jobs />} />
          <Route path="/health" element={<Health />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/logs" element={<Logs />} />
          <Route path="*" element={<Empty>{t('shell.notFound')} <Link to="/">{t('shell.backHome')}</Link></Empty>} />
        </Routes>}
        </Suspense>
        </ErrorBoundary>
      </main>
      <PhoneMenu running={running} />
      <CrowdMoment />
      <Toasts />
    </div>
  );
}
