import { useEffect, useRef, useState } from 'react';

// A preview clip, fetched whole before it plays: then it can start anywhere and you can
// scrub in it. Straight from the app it can't be sought in when the app sends it in one go.
export function ClipVideo({ src, videoRef, onError, ...video }) {
  const [url, setUrl] = useState(null);
  const failed = useRef(onError);
  useEffect(() => { failed.current = onError; });
  useEffect(() => {
    let gone = false;
    let made = null;
    fetch(src).then((r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.blob();
    }).then((clip) => {
      if (gone) return;
      made = URL.createObjectURL(clip);
      setUrl(made);
    }).catch(() => { if (!gone) failed.current(); });
    return () => { gone = true; if (made) URL.revokeObjectURL(made); };
  }, [src]);
  if (!url) return <span role="status" style={{ color: '#777' }}>Getting the scene…</span>;
  return <video ref={videoRef} src={url} onError={onError} {...video} />;
}
