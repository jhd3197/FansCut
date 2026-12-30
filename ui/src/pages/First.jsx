// The first thing a new FansCut shows: where are your films? Then it reads them, and says
// whether they are enough for the cut someone came for.
import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import logoInk from '../brand/logo-ink.svg';
import sky from '../brand/sky.webp';
import { ConnectFilms } from '../components/ConnectFilms.jsx';
import { Crowd } from '../components/CrowdRow.jsx';
import { api } from '../lib/api.js';
import { useApi } from '../lib/store.js';
import { haveAll } from '../lib/words.js';
import { suggestionTo } from './Discover.jsx';
import './First.css';

// The cut they came for: the one in the address ("open it in your FansCut"), else the first
// one the community lists.
function cameFor(cuts, path) {
  const at = decodeURIComponent(path);
  return cuts.find((c) => at === `/discover/${c.id}`) || cuts[0] || null;
}

export function First({ onDone }) {
  const nav = useNavigate();
  const { pathname } = useLocation();
  const cat = useApi('/catalogue', { quiet: true });
  const cut = cameFor(cat.data?.cuts || [], pathname);
  const [step, setStep] = useState('ask'); // ask | reading | found
  const [read, setRead] = useState({ n: 0, what: 'film', where: '', error: '' });
  useEffect(() => { document.title = 'Where are your films? · FansCut'; }, []);

  const go = async (where) => {
    setStep('reading');
    try {
      const { movies = [], errors = {} } = await api('/library/movies');
      let n = movies.filter((m) => m.on_disk && !m.version_of).length;
      const what = n ? 'film' : 'show'; // a Sonarr, or a folder with shows only
      if (!n) n = ((await api('/library/series')).series || []).length;
      if (!n) throw new Error(Object.values(errors)[0] || `There are no films in ${where}. Pick another place.`);
      await cat.reload();
      setRead({ n, what, where, error: '' });
      setStep('found');
    } catch (e) {
      setRead({ n: 0, what: 'film', where, error: e.message });
      setStep('ask');
    }
  };
  const leave = (to) => { onDone(); nav(to); };
  const all = cut?.status === 'ready';

  return (
    <main className="first">
      <img className="first-sky" src={sky} alt="" width="1728" height="864" />
      <div className="first-in">
        <img src={logoInk} alt="FansCut" width="130" height="32" />
        <div className="first-cols">
          <div className="first-say" aria-live="polite">
            {step === 'ask' && (
              <>
                <h1>Where are your films?</h1>
                <p className="first-p">FansCut reads them. It never changes, moves or deletes a file.</p>
                {read.error && <p className="first-error" role="alert">{read.error}</p>}
                <ConnectFilms onDone={go} />
                <Link className="first-more" to="/settings?section=sources">Set it up by hand</Link>
              </>
            )}
            {step === 'reading' && (
              <>
                <h1>Reading your films</h1>
                <p className="first-p">A big library takes a minute.</p>
              </>
            )}
            {step === 'found' && (
              <>
                <h1>{all ? haveAll(cut.sources.length) : `That’s ${read.n.toLocaleString('en')} ${read.what}${read.n === 1 ? '' : 's'}.`}</h1>
                <p className="first-p">FansCut found {all ? `${read.n.toLocaleString('en')} films in ${read.where}.` : `${read.n === 1 ? 'it' : 'them'} in ${read.where}.`}</p>
                <div className="row wrap">
                  {all && <button type="button" className="cta big grow" onClick={() => leave(suggestionTo(cut))}>Go to {cut.name}</button>}
                  <button type="button" className={`cta big grow${all ? ' line' : ''}`} onClick={() => leave('/')}>{all ? 'Look around first' : 'See what they can make'}</button>
                </div>
              </>
            )}
          </div>
          {cut && (
            <aside className="first-for" aria-labelledby="first-for">
              {cut.poster && <img src={cut.poster} alt="" width="200" height="300" />}
              <div>
                <h2 id="first-for">{cut.name} is made from</h2>
                <ul>{cut.sources.map((s) => <li key={s.tmdb || s.tvdb || s.title}>{s.title}</li>)}</ul>
              </div>
            </aside>
          )}
        </div>
      </div>
      <div className="first-crowd"><Crowd mood={step === 'found' ? 'cheer' : 'sit'} /></div>
    </main>
  );
}
