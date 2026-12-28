// The server log, newest first, filtered by level and text, a page at a time.
import { useSearchParams } from 'react-router';
import { useDebounced, usePageTitle } from '../lib/hooks.js';
import { useApi } from '../lib/store.js';
import { Search } from '../components/kit.jsx';
import { Top } from '../components/Top.jsx';
import { ErrorBox, Loading } from '../components/ui.jsx';
import { t } from '../i18n/index.js';

const LEVELS = ['DEBUG', 'INFO', 'WARNING', 'ERROR'];
const NAMES = { DEBUG: 'Everything', INFO: 'Normal', WARNING: 'Warnings', ERROR: 'Errors only' };
const TAKE = 100;

export function Logs() {
  usePageTitle(t('logs.title'));
  const [params, setParams] = useSearchParams();
  const level = params.get('level') || 'INFO';
  const search = params.get('q') || '';
  const page = Math.max(0, Number(params.get('page') || 0));
  const q = useDebounced(search, 300);
  const set = (k, v) => setParams((p) => {
    const n = new URLSearchParams(p);
    if (v) n.set(k, v); else n.delete(k);
    if (k !== 'page') n.delete('page');
    return n;
  }, { replace: true });
  const path = `/logs?level=${level}&search=${encodeURIComponent(q)}&skip=${page * TAKE}&take=${TAKE}`;
  const { data, error, loading, reload } = useApi(path);
  const info = data?.page_info;
  return (
    <div className="page">
      <Top name={t('logs.title')} tabs="activity">
        <Search value={search} onChange={(v) => set('q', v)} label="Search the log" />
        <select className="inp" aria-label="Lowest level" value={level} onChange={(e) => set('level', e.target.value)}>
          {LEVELS.map((l) => <option key={l} value={l}>{NAMES[l]}</option>)}
        </select>
        <button className="btn" type="button" onClick={reload}>{t('common.refresh')}</button>
      </Top>
      <ErrorBox error={error} onRetry={reload} />
      {loading && <Loading />}
      {data && (
        <div style={{ overflowX: 'auto' }}>
          <table className="table logs">
            <tbody>
              {data.results.map((e, i) => (
                <tr key={`${page}-${i}`} className={`log-${e.level.toLowerCase()}`}>
                  <td className="code tiny" style={{ whiteSpace: 'nowrap' }}>{e.ts.replace('T', ' ')}</td>
                  <td className="code tiny">{e.level}</td>
                  <td className="code tiny muted">{e.logger}</td>
                  <td className="code tiny" style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                    {e.message}{e.exc ? `\n${e.exc}` : ''}
                  </td>
                </tr>
              ))}
              {!data.results.length && <tr><td className="muted pad">{t('logs.empty')}</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      {info && info.pages > 1 && (
        <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
          <button className="btn" type="button" disabled={page === 0} onClick={() => set('page', String(page - 1))}>Newer</button>
          <span className="muted">Page {page + 1} of {info.pages}</span>
          <button className="btn" type="button" disabled={page + 1 >= info.pages} onClick={() => set('page', String(page + 1))}>Older</button>
        </div>
      )}
    </div>
  );
}
