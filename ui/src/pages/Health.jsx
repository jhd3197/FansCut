import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { api } from '../lib/api.js';
import { useAct, useLoad, useUrlState } from '../lib/hooks.js';
import { Dialog, Empty, ErrorBox, Loading, MoreMenu, Notice } from '../components/ui.jsx';
import { enc, KV, Search } from '../components/kit.jsx';
import { Top } from '../components/Top.jsx';
import { when } from './Jobs.jsx';
import { useApi } from '../lib/store.js';

const KIND = {
  incomplete: 'Broken?',
  languages: 'Language',
  missing: 'Missing',
  mismatch: 'Mismatch',
  edition: 'Edition',
  filename: 'Filename',
};
// What a build can live with, folded away under the files that need something.
const CALM = [
  ['mismatch', 'Films that differ'],
  ['languages', 'Sound and subtitles'],
  ['missing', 'Missing episodes'],
  ['edition', 'Editions'],
  ['filename', 'File names'],
];
const isUrgent = (f) => f.severity === 'error' || f.check === 'incomplete' || !CALM.some(([c]) => c === f.check);
const isDown = (f) => f.check === 'missing' && !f.file && / unreachable: /.test(f.message);
const COLOR = { error: 'var(--danger)', warn: 'var(--accent)', info: 'var(--info)' };

// Where "Inspect tracks" goes: the movie or show page the finding is about.
function refTo(ref) {
  if (!ref?.key) return null;
  return ref.kind === 'movie' ? `/movies/${enc(ref.key)}` : `/series/${enc(ref.key)}`;
}

const cropCheck = (f) => f.check === 'mismatch' && /picture shape|frame size/.test(f.message);

// "Preview crop": a frame of each odd file with the picture area FansCut detected drawn on it.
function CropPreview({ f, onClose }) {
  const files = f.files?.length ? f.files : [f.file].filter(Boolean);
  const [bad, setBad] = useState({});
  return (
    <Dialog title={`Picture area · ${f.title}`} onClose={onClose} wide>
      <p className="muted" style={{ margin: 0 }}>The blue box is the picture. Outside it are black bars.</p>
      {files.map((file) => (
        <figure key={file} style={{ margin: 0, display: 'flex', flexDirection: 'column', gap: 6 }}>
          {bad[file]
            ? <span className="tiny c-warn">No frame: run a whole-library check (no search) first, so this file is in the saved report.</span>
            : <img src={`/api/library/check/frame?file=${encodeURIComponent(file)}`} alt={`A frame of ${baseName(file)}`}
              onError={() => setBad((b) => ({ ...b, [file]: true }))} style={{ width: '100%', borderRadius: 6, background: 'var(--poster)' }} />}
          <figcaption className="file">{file}</figcaption>
        </figure>
      ))}
    </Dialog>
  );
}

function baseName(p) {
  return p ? p.split(/[\\/]/).pop() : '';
}

// Seconds since `running` turned on, for the "this can take a while" line.
function useElapsed(running) {
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    if (!running) return undefined;
    const started = Date.now();
    const t = setInterval(() => setSecs(Math.round((Date.now() - started) / 1000)), 1000);
    return () => { clearInterval(t); setSecs(0); };
  }, [running]);
  return secs;
}

const PAGE = 50;

// One closed line per kind; its rows are only drawn once it is open.
function Fold({ title, items, render }) {
  const [open, setOpen] = useState(false);
  const [more, setMore] = useState(1);
  const left = items.length - PAGE * more;
  return (
    <details className="fold" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary><span>{title}</span> <span className="n">{items.length}</span></summary>
      {open && (
        <div className="fold-in">
          {render(items.slice(0, PAGE * more))}
          {left > 0 && <button type="button" className="btn" onClick={() => setMore((m) => m + 1)}>Show {Math.min(PAGE, left)} more</button>}
        </div>
      )}
    </details>
  );
}

function System() {
  const doc = useApi('/doctor');
  const ver = useLoad(() => fetch('/healthz').then((r) => r.json()).catch(() => null));
  const d = doc.data;
  return (
    <section aria-labelledby="sys-h" className="section" style={{ gap: 12 }}>
      <div className="section-head">
        <h2 id="sys-h">System</h2>
        <span className="end"><button className="btn btn-sm" type="button" onClick={doc.reload}>Check again</button></span>
      </div>
      <ErrorBox error={doc.error} onRetry={doc.reload} />
      {doc.loading && !d && <Loading what="Checking" />}
      {d && (
        <div>
          <KV rows={[
            ver.data?.version && ['FansCut', ver.data.version],
            ...d.checks.map((c) => [c.name, (
              <span key={c.name}>
                {c.off ? <span className="muted">Off</span>
                  : <span className={c.ok ? 'c-ready' : 'c-danger'}>{c.ok ? 'OK' : 'Failed'}</span>}
                {c.detail && <span className="muted"> {c.detail.replace(/ Copyright.*/, '')}</span>}
                {c === d.checks.find((x) => !x.ok && /^ff/.test(x.name)) && <> <Link to="/settings?section=programs">Get it in Settings</Link></>}
              </span>
            )]),
          ]} />
        </div>
      )}
    </section>
  );
}

export function Health() {
  const last = useApi('/library/check/last');
  const [result, setResult] = useState(null); // a fresh run replaces the cached one
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState(null);
  const [q, setQ] = useUrlState('q');
  const [deepFor, setDeepFor] = useState({}); // title -> {busy, result, error}
  const [fixed, setFixed] = useState([]);
  const [confirm, setConfirm] = useState(null);
  const [open, setOpen] = useState({}); // finding -> its full list shown
  const [crop, setCrop] = useState(null);
  const { act, msg, busy, clear } = useAct();
  const elapsed = useElapsed(running);

  const data = result || (last.data?.summary ? last.data : null);

  const check = async (deep = false) => {
    setRunning(true);
    setRunError(null);
    try {
      setResult(await api(`/library/check?q=${encodeURIComponent(q.trim())}&deep=${deep}`));
      setOpen({});
      setDeepFor({});
    } catch (e) {
      setRunError(e);
    } finally {
      setRunning(false);
    }
  };

  const readToEnd = async (f) => {
    setDeepFor((m) => ({ ...m, [f.title]: { busy: true } }));
    try {
      const r = await api(`/library/check?deep=true&q=${encodeURIComponent(f.title)}`);
      setDeepFor((m) => ({ ...m, [f.title]: { result: r } }));
    } catch (e) {
      setDeepFor((m) => ({ ...m, [f.title]: { error: e.message } }));
    }
  };

  const rename = (r) => act(
    () => api('/library/rename', { method: 'POST', body: { file: r.file, to: r.to } }),
    () => {
      setConfirm(null);
      setFixed((x) => [...x, `Renamed ${baseName(r.file)} to ${baseName(r.to)}.`]);
      const drop = (d) => d && ({
        ...d,
        renames: d.renames.filter((x) => x.file !== r.file),
        findings: d.findings.filter((x) => !(x.check === 'filename' && x.file === r.file)),
      });
      setResult((d) => drop(d || last.data));
      return `Renamed to ${baseName(r.to)}`;
    });

  const renames = data?.renames || [];
  const renameFor = (f) => f.file && renames.find((r) => r.file === f.file);
  // a source that didn't answer during the check, but does now
  const found = data?.findings || [];
  const down = found.some(isDown);
  const series = useApi(down ? '/library/series' : null, { quiet: true }).data;
  const movies = useApi(down ? '/library/movies' : null, { quiet: true }).data;
  const back = (f) => series && movies && !series.errors?.[f.title] && !movies.errors?.[f.title];

  const needle = q.trim().toLowerCase();
  const has = (...xs) => !needle || xs.some((x) => x && x.toLowerCase().includes(needle));
  const hits = found.filter((f) => !(isDown(f) && back(f)) && has(f.title, baseName(f.file), ...(f.files || []).map(baseName)));
  const names = renames.filter((r) => has(baseName(r.file)));
  const urgent = hits.filter(isUrgent);
  const groups = CALM.map(([check, title]) => [check, title, hits.filter((f) => f.check === check && !isUrgent(f))])
    .filter(([, , list]) => list.length);

  const deepNote = (f) => {
    const s = deepFor[f.title];
    if (!s) return null;
    if (s.busy) return <p className="tiny">Reading the file to the end</p>;
    if (s.error) return <p className="tiny c-danger">{s.error}</p>;
    const still = (s.result.findings || []).filter((x) => x.check === 'incomplete' && (!f.file || x.file === f.file));
    return still.length
      ? <p className="tiny c-danger">Read to the end: {still[0].message}</p>
      : <p className="tiny c-ready">Read to the end: the file plays through. It looks complete.</p>;
  };

  const row = (f) => {
    const rn = renameFor(f);
    const id = `${f.check}|${f.title}|${f.file}|${f.message}`;
    return (
      <article key={id} className="finding" style={{ '--c': COLOR[f.severity] || 'var(--line)' }}>
        <div className="finding-say">
          <h3>{f.title} <span className="kind">{KIND[f.check] || f.check}</span></h3>
          <p>{f.message}</p>
          {f.file && <span className="file">{f.file}</span>}
          {f.files?.length > 0 && (
            <span className="file">{f.files.length} file(s): {f.files.slice(0, 4).map(baseName).join(' · ')}{f.files.length > 4 ? ' …' : ''}</span>
          )}
          {f.fix && <p>{f.fix}</p>}
          {rn && <p className="tiny" style={{ overflowWrap: 'anywhere' }}>Better: {baseName(rn.to)}</p>}
          {f.check === 'incomplete' && deepNote(f)}
          {open[id] && f.items?.length > 0 && (
            <ul className="tiny mono" style={{ margin: 0, paddingLeft: 18, columns: '8em auto' }}>
              {f.items.map((x) => <li key={x}>{x}</li>)}
            </ul>
          )}
        </div>
        <div className="row">
          {rn && <button className="btn" type="button" disabled={busy || rn.writable === false}
            title={rn.writable === false ? data?.rename_blocked : undefined} onClick={() => setConfirm(rn)}>Rename</button>}
          {f.check === 'incomplete' && (
            <button className="btn" type="button" disabled={deepFor[f.title]?.busy} onClick={() => readToEnd(f)}>Read to the end</button>
          )}
          {f.check === 'languages' && refTo(f.ref) && <Link className="btn" to={refTo(f.ref)}>Inspect tracks</Link>}
          {f.items?.length > 0 && (
            <button className="btn" type="button" aria-expanded={Boolean(open[id])}
              onClick={() => setOpen((o) => ({ ...o, [id]: !o[id] }))}>{open[id] ? 'Hide list' : 'Show list'}</button>
          )}
          {cropCheck(f) && <button className="btn" type="button" onClick={() => setCrop(f)}>Preview crop</button>}
        </div>
      </article>
    );
  };

  return (
    <div className="page page-narrow">
      <Top name="Health" tabs="activity">
        <form className="health-find" onSubmit={(e) => { e.preventDefault(); check(false); }}>
          <Search value={q} onChange={setQ} label="Search what was found, or check only this title" />
          <button className="btn btn-primary" type="submit" disabled={running}>{data ? 'Check again' : 'Check my files'}</button>
        </form>
        <MoreMenu items={[['Also play the end of every file', () => check(true), { disabled: running }]]} />
      </Top>
      <Notice msg={msg} onClose={clear} />
      {running && <p className="muted" role="status" style={{ margin: 0 }}>Checking{q.trim() ? ` “${q.trim()}”` : ' every file'}, {elapsed} s</p>}
      {runError && <ErrorBox error={runError} onRetry={() => check(false)} />}
      {last.error && !data && <ErrorBox error={last.error} onRetry={last.reload} />}
      {last.loading && !data && !running && <Loading />}
      {!last.loading && !data && !running && !runError && <Empty>Your files have not been checked yet.</Empty>}

      {data && <section aria-labelledby="find-h" className="section">
        <div className="section-head">
          <h2 id="find-h">{urgent.length ? `${urgent.length} to fix` : hits.length || names.length || !needle ? 'Nothing is broken' : 'Nothing here matches'}</h2>
          {data.checked_at && <span className="end muted">{when(data.checked_at)}</span>}
        </div>

        {urgent.length > 0 && <div className="findings">{urgent.map(row)}</div>}

        {(groups.length > 0 || names.length > 0) && (
          <div>
            {groups.map(([check, title, list]) => (
              <Fold key={check} title={title} items={list} render={(shown) => <div className="findings">{shown.map(row)}</div>} />
            ))}
            {names.length > 0 && <Fold title="Better file names" items={names} render={(shown) => (
              <>
                {data.rename_blocked && (
                  <p className="tiny" style={{ margin: '0 0 8px' }}><span className="c-warn">Can't rename</span> {data.rename_blocked}.</p>
                )}
                <table className="table">
                  <tbody>
                    {shown.map((r) => (
                      <tr key={r.file}>
                        <td className="mono tiny" style={{ overflowWrap: 'anywhere' }}>{baseName(r.file)}</td>
                        <td className="mono tiny" style={{ overflowWrap: 'anywhere' }}>{baseName(r.to)}
                          {r.reason && <div className="muted" style={{ fontFamily: 'var(--font)' }}>{r.reason}</div>}</td>
                        <td><button className="btn btn-sm" type="button" disabled={busy || r.writable === false}
                          title={r.writable === false ? data.rename_blocked : undefined} onClick={() => setConfirm(r)}>Rename</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )} />}
          </div>
        )}

        {fixed.map((t, i) => (
          <p key={i} className="c-ready" style={{ margin: 0 }}>{t}</p>
        ))}
      </section>}

      <System />

      {crop && <CropPreview f={crop} onClose={() => setCrop(null)} />}
      {confirm && (
        <Dialog title="Rename this file?" onClose={() => setConfirm(null)}>
          <p className="mono tiny" style={{ overflowWrap: 'anywhere', margin: 0 }}>{confirm.file}</p>
          <p style={{ margin: 0 }}>becomes</p>
          <p className="mono tiny" style={{ overflowWrap: 'anywhere', margin: 0 }}>{baseName(confirm.to)}</p>
          {confirm.reason && <p className="muted tiny" style={{ margin: 0 }}>{confirm.reason}</p>}
          <p className="muted tiny" style={{ margin: 0 }}>Plex sees the new name on its next scan.</p>
          <div className="row">
            <button className="btn btn-primary" type="button" disabled={busy} onClick={() => rename(confirm)}>Rename</button>
            <button className="btn" type="button" onClick={() => setConfirm(null)}>Cancel</button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
