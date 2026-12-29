// "New cut from template" as a page (/new): pick a template, the films or show, preview
// what the cut will contain (and its estimated length), then create. Links can
// preselect: ?template=watch-order&movie=<key>&series=<key>.
import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useCrumbRoot, usePageTitle } from '../lib/hooks.js';
import { Top } from '../components/Top.jsx';
import { Search } from '../components/kit.jsx';
import { ErrorBox, Loading, Notice } from '../components/ui.jsx';
import { useApi } from '../lib/store.js';
import './NewCut.css';

// The address of this page with things preselected.
export function newCutTo({ movies = [], series = '', template = '' } = {}) {
  const q = new URLSearchParams();
  if (template) q.set('template', template);
  if (series) q.set('series', series);
  for (const m of movies) q.append('movie', m);
  const s = q.toString();
  return s ? `/new?${s}` : '/new';
}

export const KIND_BADGE = {
  merge: 'Joined films',
  order: 'Watch order',
  chronological: 'Chronological',
  canon: 'Canon cut',
  supercut: 'Supercut',
};

export function previewHeadline(p) {
  if (!p) return '';
  const bits = [p.runtime_label, p.segment_count != null && `${p.segment_count} scene${p.segment_count === 1 ? '' : 's'}`,
    p.part_count != null && `${p.part_count} part${p.part_count === 1 ? '' : 's'}`,
    p.source_count != null && `${p.source_count} source${p.source_count === 1 ? '' : 's'}`];
  return bits.filter(Boolean).join(' · ');
}

function PreviewCard({ preview }) {
  if (!preview) return null;
  return (
    <div className="nc-preview" data-testid="template-preview">
      <div className="nc-preview-head">
        <span className="lab">{KIND_BADGE[preview.kind] || preview.kind}</span>
        <h2 className="nc-preview-title">{preview.title}</h2>
        <p className="mono nc-preview-meta">{previewHeadline(preview)}</p>
        {preview.tagline && <p className="muted tiny">{preview.tagline}</p>}
      </div>
      <ol className="nc-preview-parts">
        {(preview.parts || []).map((part, i) => (
          <li key={`${part.title}-${i}`}>
            <div className="nc-part-head">
              <b>{part.title}</b>
              <span className="mono muted tiny">{part.runtime_label} · {part.segments} scene{part.segments === 1 ? '' : 's'}</span>
            </div>
            {(part.items || []).length > 0 && (
              <ul className="nc-preview-items">
                {part.items.slice(0, 8).map((item, j) => (
                  <li key={`${item.src}-${j}`}>
                    {item.desc || item.src}
                    <span className="muted"> {Math.round(item.end - item.start)}s</span>
                  </li>
                ))}
                {part.items.length < part.segments && (
                  <li className="muted">+{part.segments - part.items.length} more</li>
                )}
              </ul>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}

export function NewCutPage() {
  const [params] = useSearchParams();
  const preMovies = params.getAll('movie');
  const seriesKey = params.get('series') || '';
  const template = params.get('template') || '';
  const crumb = useCrumbRoot();
  usePageTitle('New cut');
  const nav = useNavigate();
  const tq = useApi('/templates');
  const mq = useApi('/library/movies');
  const sq = useApi('/library/series');
  const [tid, setTid] = useState(template || (seriesKey ? 'chronological' : 'trilogy-merge'));
  const [title, setTitle] = useState('');
  const [picked, setPicked] = useState(preMovies);
  const [q, setQ] = useState('');
  const [series, setSeries] = useState(seriesKey);
  const [push, setPush] = useState(false);
  const [repoName, setRepoName] = useState('');
  const [files, setFiles] = useState(null);
  const [preview, setPreview] = useState(null);
  const [previewErr, setPreviewErr] = useState('');
  const { act, msg, busy, clear } = useAct();

  const head = <Top crumbs={[crumb.root, ['New cut']]} />;
  const t = tq.data?.templates.find((x) => x.id === tid);
  const canPreview = t?.needs === 'movies' ? picked.length > 0 : Boolean(series);
  const sel = `${tid}|${title}|${picked.join('|')}|${series}`;
  const body = {
    title, movies: picked, series_key: series,
    push: push && repoName ? { name: repoName, private: true } : null,
  };
  const [previewSel, setPreviewSel] = useState('');
  const shownPreview = canPreview && preview && previewSel === sel;
  const shownFiles = canPreview && files && previewSel === sel;
  const shownErr = canPreview && previewErr && previewSel === sel;

  useEffect(() => {
    if (!tq.data || !canPreview) return undefined;
    let cancelled = false;
    const handle = setTimeout(async () => {
      try {
        const r = await api(`/templates/${tid}/preview`, {
          method: 'POST', read: true, body: { title, movies: picked, series_key: series },
        });
        if (cancelled) return;
        setPreview(r.preview || null);
        setFiles(r.files || null);
        setPreviewErr('');
        setPreviewSel(sel);
      } catch (e) {
        if (cancelled) return;
        setPreview(null);
        setFiles(null);
        setPreviewErr(e.message || 'Preview failed');
        setPreviewSel(sel);
      }
    }, 250);
    return () => { cancelled = true; clearTimeout(handle); };
    // picked is listed by join so a new array of the same keys does not retrigger.
  }, [tid, title, picked.join('|'), series, canPreview, tq.data, sel]); // eslint-disable-line react-hooks/exhaustive-deps

  if (tq.error) return <div className="page">{head}<ErrorBox error={tq.error} onRetry={tq.reload} /></div>;
  if (!tq.data) return <div className="page">{head}<Loading /></div>;
  const toggle = (k) => setPicked((p) => (p.includes(k) ? p.filter((x) => x !== k) : [...p, k]));
  const onDisk = (mq.data?.movies || []).filter((m) => m.on_disk);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const found = onDisk.filter((m) => words.every((w) => `${m.title} ${m.year || ''}`.toLowerCase().includes(w)));

  return (
    <div className="page page-narrow nc-page">
      {head}
      <Notice msg={msg} onClose={clear} />
      <fieldset>
        <legend>What kind?</legend>
        <div className="form-grid">
          {tq.data.templates.map((x) => (
            <label key={x.id} className="choice">
              <input type="radio" name="tpl" checked={tid === x.id} onChange={() => { setTid(x.id); setFiles(null); setPreview(null); setPreviewErr(''); }} />
              <span className="stack" style={{ gap: 2 }}>
                <b>{x.label}</b>
                <span className="muted tiny">{x.description}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      <label className="field">Title
        <input className="input" value={title} placeholder="FansCut picks one" onChange={(e) => setTitle(e.target.value)} />
      </label>
      {t?.needs === 'movies' ? (
        <fieldset>
          <legend>Films, in order{picked.length > 0 && ` (${picked.length})`}</legend>
          {picked.length > 0 && (
            <ol className="tiny" style={{ margin: 0, paddingLeft: 20 }}>
              {picked.map((k) => <li key={k}>{onDisk.find((m) => m.key === k)?.title || k}</li>)}
            </ol>
          )}
          <Search value={q} onChange={setQ} label="Search your films" placeholder="Search your films" />
          <div className="nc-films">
            {!mq.data && !mq.error && <Loading />}
            {mq.error && !mq.data && <ErrorBox error={mq.error} onRetry={mq.reload} />}
            {mq.data && found.length === 0 && <p className="muted tiny" style={{ margin: 0 }}>{onDisk.length ? 'No film with that name' : 'No films on disk yet'}</p>}
            {found.map((m) => (
              <label key={m.key} className="check tiny">
                <input type="checkbox" checked={picked.includes(m.key)} onChange={() => toggle(m.key)} />
                <span>{m.title} <span className="muted">{[m.year, m.edition].filter(Boolean).join(' · ')}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
      ) : (
        <label className="field">Show
          <select className="input" value={series} onChange={(e) => setSeries(e.target.value)}>
            <option value="">Pick a show</option>
            {(sq.data?.series || []).map((s) => <option key={s.key} value={s.key}>{s.title}</option>)}
          </select>
        </label>
      )}
      <label className="check">
        <input type="checkbox" checked={push} onChange={(e) => setPush(e.target.checked)} />
        Put it in a new private GitHub repo too
      </label>
      {push && (
        <label className="field">Its name
          <input className="input" value={repoName} placeholder="took" onChange={(e) => setRepoName(e.target.value)} />
          <span className="dim">Needs a GitHub token.</span>
        </label>
      )}
      {shownPreview && <PreviewCard preview={preview} />}
      {shownErr && <p className="nc-preview-err" role="status">{previewErr}</p>}
      {shownFiles && (
        <div className="stack" style={{ gap: 6 }}>
          {Object.entries(files).map(([name, text]) => (
            <details key={name}><summary className="mono tiny">{name}</summary><pre className="pre">{text}</pre></details>
          ))}
        </div>
      )}
      <div className="row wrap">
        <button className="btn btn-primary" disabled={busy || !canPreview}
          onClick={() => act(() => api(`/templates/${tid}/create`, { method: 'POST', body }))
            .then((r) => r && nav(`/cuts/${encodeURIComponent(r.id)}`))}>Create cut</button>
      </div>
    </div>
  );
}
