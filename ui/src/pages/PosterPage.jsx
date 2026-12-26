// Designing a poster (/virtual/:id/cover, /collections/:id/poster and /categories/:id/cover):
// one editor, for what the page belongs to.
import { useNavigate, useParams } from 'react-router';
import { api } from '../lib/api.js';
import { marathonLines } from '../lib/collectionPoster.js';
import { useAct, useCrumbRoot, usePageTitle } from '../lib/hooks.js';
import { CollectionPoster } from '../components/CollectionPoster.jsx';
import { Crumbs, enc } from '../components/kit.jsx';
import { ErrorBox, Loading, Notice } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';

// What the editor needs of a film. Its `file` would be a picture to it, not the film's own path.
const forPoster = (films) => films.map(({ key, title, year, art }) => ({ key, title, year, art }));

function PosterPage({ q, root, name, to, of, note, put }) {
  const nav = useNavigate();
  const { act, msg, clear } = useAct();
  usePageTitle(name ? `Poster of ${name}` : null);
  if (!q.data) return <div className="page">{q.error ? <><Crumbs items={[root, ['Not found']]} /><ErrorBox error={q.error} onRetry={q.reload} /></> : <Loading />}</div>;
  const use = put && {
    label: 'Use this poster', note,
    onUse: (picture) => act(async () => { await api(put, { method: 'PUT', body: picture }); nav(to); window.scrollTo(0, 0); }),
  };
  return (
    <div className="page">
      <Crumbs items={[root, [name, to], ['Design a poster']]} />
      <h1 style={{ margin: 0 }}>Design a poster</h1>
      <Notice msg={msg} onClose={clear} />
      {of.films.length > 0
        ? <CollectionPoster key={of.films.map((f) => f.key).join('|')} collection={of} use={use} />
        : <p className="muted">There are no films to make it from yet.</p>}
    </div>
  );
}

export function VirtualPoster() {
  const { id } = useParams();
  const q = useApi(`/virtual/${enc(id)}`);
  const { root } = useCrumbRoot(['Virtual movies', '/virtual']);
  const v = q.data;
  return (
    <PosterPage q={q} root={root} name={v?.title} to={`/virtual/${enc(id)}`} put={`/virtual/${enc(id)}/cover`}
      of={v && { name: v.title, style: 'midnight', ...marathonLines(v.films.length),
        // a show has one poster, not one for each episode
        ...(v.series ? { films: forPoster([{ ...v.films[0], title: v.title }]), span: `${v.films.length} EPISODES` } : { films: forPoster(v.films) }) }}
      note="Plex and Jellyfin show it once they scan the library again." />
  );
}

export function CollectionPosterPage() {
  const { id } = useParams();
  const q = useApi(`/library/collections/${enc(id)}`);
  return <PosterPage q={q} root={['Library', '/library']} name={q.data?.name} to={`/collections/${enc(id)}`} of={q.data} />;
}

export function CategoryPoster() {
  const { id } = useParams();
  const q = useApi(`/categories/${enc(id)}`);
  const c = q.data;
  return (
    <PosterPage q={q} root={['Categories', '/categories']} name={c?.name} to={`/categories/${enc(id)}`} put={`/categories/${enc(id)}/cover`}
      of={c && { name: c.name, films: forPoster(c.films) }} note="It goes to Plex and Jellyfin with the next update." />
  );
}
