import { useState } from 'react';
import { fmtTime } from '../lib/time.js';

const labels = { picture: 'Similar shots', audio: 'Repeated sound', dialogue: 'Repeated words', pause: 'Long gap between subtitles', freeze: 'Possible frozen picture' };

// A match is a place to look. Training, a flashback and a recap can all use the same frames.
export function ReplayReview({ review, busy, approve, action = 'Add to Plex after review' }) {
  const [read, setRead] = useState('');
  if (!review) return null;
  if (review.error) return <p role="alert">Plex update paused. {review.error} Check the file and try again.</p>;
  const count = review.parts.reduce((n, part) => n + part.matches.length, 0);
  const frozen = review.parts.some((part) => part.matches.some((m) => m.kind === 'freeze'));
  return (
    <details className="replay-review" style={{ marginTop: 10, maxWidth: '100%', fontSize: 14 }}>
      <summary className="c-warn" style={{ cursor: 'pointer' }}>Plex update paused · Review {count} {count === 1 ? 'moment' : 'moments'}{frozen && ' · Possible frozen video'}</summary>
      <p>Compare both times in the finished file. A later scene may repeat the question and add a new reply. Nothing has been trimmed.</p>
      {frozen && <p>Check the original picture and sound before shortening a still. The story may continue while the picture is frozen.</p>}
      <div style={{ maxHeight: '18rem', overflow: 'auto' }}>
        {review.parts.map((part, i) => (
          <div key={i}>
            {review.parts.length > 1 && <strong>Part {i + 1}</strong>}
            {part.audio === false && <p>No audio track was found.</p>}
            {!part.captions && <p>No usable subtitle file was found. Wording could not be compared.</p>}
            <ol style={{ paddingLeft: 24 }}>
              {part.matches.map((match, n) => (
                <li key={n} style={{ marginBottom: 8 }}>
                  {[match.kind, ...(match.also || [])].map((kind) => labels[kind]).join(' · ')}{' '}
                  <span className="mono">{fmtTime(match.start, 3)}–{fmtTime(match.end, 3)}</span>
                  {match.earlier != null && <> · compare with <span className="mono">{fmtTime(match.earlier, 3)}</span></>}
                  {match.join != null && <> · source changes at <span className="mono">{fmtTime(match.join, 3)}</span></>}
                </li>
              ))}
            </ol>
          </div>
        ))}
      </div>
      {approve && <>
        <label style={{ display: 'block', margin: '10px 0' }}>
          <input type="checkbox" checked={read === review.id} onChange={(e) => setRead(e.target.checked ? review.id : '')} /> I reviewed these moments and want to keep this build.
        </label>
        <button className="btn btn-primary" type="button" disabled={busy || read !== review.id} onClick={() => approve(review.id)}>{action}</button>
      </>}
    </details>
  );
}
