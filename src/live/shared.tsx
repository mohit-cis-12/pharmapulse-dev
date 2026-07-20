// CI Scientists Live — primitives shared by the Studio (in-call) and Review (post-call)
// screens. Extracted so the two cannot drift: the Review screen previously rendered slide
// thumbnails with a plain <img src={thumb_url}>, which 401s on every image because the
// media route is bearer-authed and the path is API-relative. It needs exactly the same
// component the Studio already had.
import { useEffect, useState } from 'react';
import { getApiBase, getAuthToken } from '../pipeline/api';

/** `<img>` for the JWT-authed media proxy: fetches with the bearer token and shows the
 *  blob, because a plain `<img src>` cannot set an Authorization header. Also resolves
 *  the API base, so callers pass the API-relative path (`/live/media/{key}`) verbatim. */
export function AuthImg({ url, alt, className }: { url: string; alt: string; className?: string }) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let obj: string | null = null;
    let cancelled = false;
    setFailed(false);
    (async () => {
      try {
        const t = getAuthToken();
        const res = await fetch(`${getApiBase()}${url}`, { headers: t ? { Authorization: `Bearer ${t}` } : {} });
        if (!res.ok) { if (!cancelled) setFailed(true); return; }
        const blob = await res.blob();
        if (cancelled) return;
        obj = URL.createObjectURL(blob);
        setSrc(obj);
      } catch { if (!cancelled) setFailed(true); }
    })();
    return () => { cancelled = true; if (obj) URL.revokeObjectURL(obj); };
  }, [url]);
  if (src) return <img src={src} alt={alt} className={className} loading="lazy" />;
  // Visible failure beats a silently blank box — a broken thumbnail should look broken.
  return (
    <span className={`${className ?? ''} flex items-center justify-center bg-surface-raised text-text-muted text-micro`}>
      {failed ? 'image unavailable' : ''}
    </span>
  );
}

/** ms → `m:ss` (or `h:mm:ss` past an hour). Shared so transcript timestamps in the
 *  Studio and the Review screen are formatted identically. */
export function fmtClock(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  const mm = `${m}`.padStart(2, '0'), ss = `${sec}`.padStart(2, '0');
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}
