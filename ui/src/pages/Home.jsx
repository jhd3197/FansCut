// / : what this library can make, as long as nothing is made yet; your cuts after that.
import { Link } from 'react-router';
import { longTime } from '../lib/jobs.js';
import { titleSize } from '../lib/making.js';
import { useApi } from '../lib/store.js';
import { filmsInWords, haveAll, sentence } from '../lib/words.js';
import { enc } from '../components/kit.jsx';
import { ErrorBox, Loading } from '../components/ui.jsx';
import { suggestionTo } from './Discover.jsx';
import { JoinShelf } from './JoinShelf.jsx';
import { MyCuts } from './MyCuts.jsx';
import { NeedsFFmpeg } from './Start.jsx';
import './Home.css';

// The cut on top of the start page: one this library has every film for, else the first one.
const pickHero = (cuts) => {
  const open = cuts.filter((c) => !c.installed);
  return open.find((c) => c.status === 'ready') || open[0] || null;
};

function Hero({ cut }) {
  const look = useApi(`/cuts/look?url=${enc(cut.repo)}`, { quiet: true }).data;
  const n = cut.sources.length;
  return (
    <section className="hero-cut" aria-labelledby="hero-cut">
      <div className="hero-cut-in">
        <div className="hero-cut-say">
          <h1 id="hero-cut" className={`is-${titleSize(cut.name)}`}>{cut.name}</h1>
          <p>{sentence(cut.tagline)}{!/\d/.test(cut.tagline || '') && ` ${filmsInWords(n)}${n > 1 ? ' as one movie' : ''}${look ? ` of ${longTime(look.runtime)}` : ''}.`} {cut.status === 'ready' ? haveAll(n) : sentence(cut.needs)}</p>
          <Link className="cta big grow" to={suggestionTo(cut)}>{cut.status === 'ready' ? 'Make this movie' : 'See what it needs'}</Link>
        </div>
        {cut.poster && <div className="hero-cut-art"><img src={cut.poster} alt="" width="270" height="405" fetchPriority="high" /></div>}
      </div>
    </section>
  );
}

function StartPage() {
  const cat = useApi('/catalogue', { quiet: true });
  const cut = pickHero(cat.data?.cuts || []);
  if (cat.loading) return <div className="page"><Loading /></div>;
  return (
    <div className="bleed start">
      <NeedsFFmpeg className="start-needs" />
      {cut && <Hero cut={cut} />}
      <div className="start-in">
        <JoinShelf title="Watch a whole series as one movie" first={!cut} />
        <section aria-labelledby="start-own">
          <h2 id="start-own" className="big-h2">Or make your own</h2>
          <ul className="start-ways">
            <li><Link to="/ask-ai">Ask your AI for it</Link></li>
            <li><Link to="/library?join=1">Join films from your library</Link></li>
            <li><Link to="/new">Cut scenes together</Link></li>
            <li><Link to="/discover">See ideas for your films</Link></li>
          </ul>
        </section>
      </div>
    </div>
  );
}

export function Home() {
  const cuts = useApi('/cuts');
  if (cuts.error && !cuts.data) return <div className="page"><ErrorBox error={cuts.error} onRetry={cuts.reload} /></div>;
  if (!cuts.data) return <div className="page"><Loading /></div>;
  return cuts.data.cuts.length ? <MyCuts /> : <StartPage />;
}
