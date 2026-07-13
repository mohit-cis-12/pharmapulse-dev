// Feed category-filter API test.
//   1. login -> token
//   2. pick an indication that has items (via /feed/home)
//   3. baseline GET /feed/{ind}           -> total_all, every item carries feed_category
//   4. GET /feed/{ind}?categories=regulatory,filing -> subset, only those buckets
//   5. GET /feed/{ind}?categories=news    -> only 'news' (incl. NULL fallback)
//   6. sum of per-bucket totals >= total_all is NOT required, but each bucket <= all
//   7. unknown categories are ignored (behaves like "all")
//
// Doubles as a deploy gate: if items lack `feed_category`, the backend build
// predates this feature — reported as PENDING, not PASS.
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const log = []; const note = (m) => { log.push(m); console.log(m); };
let fail = false; const bad = (m) => { fail = true; note('FAIL: ' + m); };

const LEAVES = ['news', 'company_pr', 'newswire', 'regulatory', 'filing', 'pubmed', 'clinical_trial', 'conference'];

const login = await fetch(`${BASE}/auth/login`, {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ email: EMAIL, password: PASS }),
});
note(`login status=${login.status}`);
const lb = await login.json().catch(() => ({}));
const token = lb.access_token || lb.token;
if (!token) { note('no token: ' + JSON.stringify(lb).slice(0, 300)); process.exit(1); }
const H = { Authorization: `Bearer ${token}` };
const getFeed = async (ind, qs = '') => {
  const r = await fetch(`${BASE}/feed/${encodeURIComponent(ind)}${qs}`, { headers: H });
  if (r.status !== 200) { bad(`GET /feed/${ind}${qs} -> ${r.status}`); return null; }
  return r.json();
};

try {
  // pick an indication with the most items
  const home = await fetch(`${BASE}/feed/home`, { headers: H }).then((r) => r.json()).catch(() => null);
  const feeds = (home && home.feeds) || [];
  const pick = feeds.slice().sort((a, b) => (b.total || 0) - (a.total || 0))[0];
  if (!pick) { bad('no feeds on /feed/home'); throw new Error('no feeds'); }
  const ind = pick.indication;
  note(`indication=${ind} home.total=${pick.total}`);

  const all = await getFeed(ind, '?limit=200');
  if (!all) throw new Error('no baseline');
  note(`baseline items=${all.items.length} total=${all.total}`);

  // deploy gate — is feed_category present on items?
  const hasCat = all.items.length === 0 || all.items.every((it) => 'feed_category' in it && it.feed_category);
  if (!hasCat) {
    note('PENDING: items have no feed_category — backend build predates this feature. Deploy, then re-run.');
    note('RESULT: PENDING');
    process.exit(2);
  }

  // distribution across the baseline page
  const dist = {};
  for (const it of all.items) dist[it.feed_category] = (dist[it.feed_category] || 0) + 1;
  note('baseline distribution: ' + JSON.stringify(dist));
  for (const k of Object.keys(dist)) if (!LEAVES.includes(k)) bad(`unknown feed_category value "${k}"`);

  // 1) categories=regulatory,filing -> only those buckets, total <= all
  const reg = await getFeed(ind, '?limit=200&categories=regulatory,filing');
  if (reg) {
    const okBucket = reg.items.every((it) => it.feed_category === 'regulatory' || it.feed_category === 'filing');
    if (!okBucket) bad('regulatory,filing returned an out-of-bucket item');
    if (reg.total > all.total) bad(`regulatory,filing total ${reg.total} > all ${all.total}`);
    note(`categories=regulatory,filing: items=${reg.items.length} total=${reg.total} bucketPure=${okBucket}`);
  }

  // 2) categories=news -> only 'news' (NULL fallback would also read as news, but
  //    every item already carries a non-null value post-backfill)
  const news = await getFeed(ind, '?limit=200&categories=news');
  if (news) {
    const okNews = news.items.every((it) => it.feed_category === 'news');
    if (!okNews) bad('categories=news returned a non-news item');
    note(`categories=news: items=${news.items.length} total=${news.total} pure=${okNews}`);
  }

  // 3) single leaf that exists in the distribution, if any beyond news
  const other = Object.keys(dist).find((k) => k !== 'news');
  if (other) {
    const one = await getFeed(ind, `?limit=200&categories=${other}`);
    if (one) {
      const pure = one.items.every((it) => it.feed_category === other);
      if (!pure) bad(`categories=${other} returned an out-of-bucket item`);
      if (one.total < 1) bad(`categories=${other} returned 0 though baseline had ${dist[other]}`);
      note(`categories=${other}: items=${one.items.length} total=${one.total} pure=${pure}`);
    }
  }

  // 4) unknown category value is ignored -> behaves like "all"
  const junk = await getFeed(ind, '?limit=200&categories=__nope__');
  if (junk) {
    if (junk.total !== all.total) bad(`unknown category changed total: ${junk.total} vs all ${all.total}`);
    note(`categories=__nope__ (ignored): total=${junk.total} (== all ${all.total})`);
  }

  note('RESULT: ' + (fail ? 'FAIL' : 'PASS'));
} catch (e) {
  bad('FATAL: ' + e.message);
  note('RESULT: FAIL');
} finally {
  const fs = await import('fs');
  fs.writeFileSync('tests/_auto/category-filter-log.txt', log.join('\n'));
  process.exit(fail ? 1 : 0);
}
