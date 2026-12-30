// The first row of every page: where you are on the left, search and buttons on the right.
// Where you are is a tab of the menu's place, or the way back with the page's own name as its
// last step. That is why pages have no title under it. A page about a film, a show or a cut
// ends its way back at the parent: its name is the title further down.
import { Link, useLocation } from 'react-router';
import { Crumbs } from './kit.jsx';
import './Top.css';

const TABS = {
  cuts: [['Cuts', '/', /^\/($|my-cuts)/], ['Join a series', '/virtual', /^\/virtual$/], ['Ideas', '/discover', /^\/discover$/]],
  library: [['All', '/library', /^\/library$/], ['Categories', '/categories', /^\/categories$/], ['Sets', '/sets', /^\/sets$/], ['Tags', '/library/tags', /^\/library\/tags$/]],
  activity: [['Jobs', '/jobs', /^\/jobs$/], ['Health', '/health', /^\/health$/], ['Logs', '/logs', /^\/logs$/]],
};

export function Tabs({ label, items }) {
  return (
    <nav className="top-tabs" aria-label={label}>
      {items.map(([name, to, on]) => <Link key={name} to={to} aria-current={on ? 'page' : undefined}>{name}</Link>)}
    </nav>
  );
}

// `name`: said to screen readers only. `tabs`: a place above, or [[name, to, on]]. `crumbs`: [[name, to?]].
export function Top({ name, tabs, crumbs, children }) {
  const { pathname } = useLocation();
  const items = typeof tabs === 'string' ? TABS[tabs].map(([n, to, mine]) => [n, to, mine.test(pathname)]) : tabs;
  return (
    <header className="top">
      {name && <h1 className="sr-only">{name}</h1>}
      {items && <Tabs label={name} items={items} />}
      {crumbs && <Crumbs items={crumbs} />}
      {children && <div className="top-tools">{children}</div>}
    </header>
  );
}

// The head of a page about one thing: its picture, its name, one line of facts, what you can do.
export function Hero({ art, title, meta, buttons, children }) {
  return (
    <header className="thing">
      {art && <div className="thing-art">{art}</div>}
      <div className="thing-body">
        <h1>{title}</h1>
        {meta && <p className="thing-meta">{meta}</p>}
        {buttons && <div className="thing-do">{buttons}</div>}
        {children}
      </div>
    </header>
  );
}
