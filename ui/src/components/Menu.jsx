// The menu: five places. The side on a computer, the bottom of the screen on a phone.
import { Link, useLocation } from 'react-router';
import logoWhite from '../brand/logo-white.svg';
import { useApi } from '../lib/store.js';
import { REPO, starDone } from '../lib/star.js';
import { t } from '../i18n/index.js';

// [where it goes, its name, what else belongs to it, its icon]
const PLACES = [
  ['/', 'nav.myCuts', /^\/($|my-cuts|cuts\/|virtual|discover(?!\/repo)|new|ask-ai)/, 'M4 5h16v14H4zM9 5v14M4 12h5'],
  ['/community', 'nav.community', /^\/(community|discover\/repo)/, 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6M16 4.5a3.5 3.5 0 0 1 0 6.2M18 14.4c2.1.8 3.5 2.7 3.5 5.6'],
  ['/library', 'nav.library', /^\/(library|movies|series|collections|sets|categories)/, 'M4 4v16M9 4v16M14 4.5l5.5 15M4 4h5M4 20h5'],
  ['/jobs', 'nav.activity', /^\/(jobs|logs|health)/, 'M3 12h4l3-8 4 16 3-8h4'],
  ['/settings', 'nav.settings', /^\/settings/, 'M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5'],
];

// The newer version there is, or ''.
const useNewer = () => { const u = useApi('/update', { quiet: true }).data; return u?.newer ? u.latest : ''; };

function Places({ running, newer }) {
  const { pathname } = useLocation();
  return PLACES.map(([to, name, mine, icon]) => (
    <Link key={to} to={to} aria-current={mine.test(pathname) ? 'page' : undefined}>
      <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d={icon} /></svg>
      <span>{t(name)}</span>
      {to === '/jobs' && running > 0 && <span className="menu-n" aria-label={t('nav.running', { n: running })}>{running}</span>}
      {to === '/settings' && newer && <span className="menu-new" role="img" aria-label={t('nav.newer', { v: newer })} />}
    </Link>
  ));
}

export function Menu({ running }) {
  const status = useApi('/status', { quiet: true }).data;
  const newer = useNewer();
  return (
    <nav className="side menu" aria-label="Main">
      <Link to="/" className="menu-home" aria-label="FansCut home"><img src={logoWhite} alt="" width="110" height="27" /></Link>
      <div className="places"><Places running={running} /></div>
      <div className="menu-foot">
        <a href={REPO} target="_blank" rel="noreferrer" onClick={starDone}>
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1.1 5.9L12 16.8l-5.3 2.9 1.1-5.9L3.5 9.7l5.9-.8z" /></svg>
          {t('nav.star')}
        </a>
        {status && <Link to="/settings?part=about" className={newer ? 'is-new' : undefined}>{newer ? t('nav.newer', { v: newer }) : `FansCut ${status.version}`}</Link>}
      </div>
    </nav>
  );
}

export function PhoneMenu({ running }) {
  const newer = useNewer();
  return <nav className="tabbar" aria-label="Main"><Places running={running} newer={newer} /></nav>;
}
