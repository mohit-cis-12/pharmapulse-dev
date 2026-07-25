// The acceptance criterion, in the REAL UI: open a Breast Cancer article and the
// "Run CI Skill" dropdown offers ONLY the Stemline skills — no MASH skill anywhere.
// A MASH article must be unchanged (its six skills, no Stemline).
//
// Navigation is done through the SPA (click the nav, click the feed, click the item):
// the session lives in memory, so a page.goto() after login lands you back on Sign in.
//
//   node tests/_auto/skill-dropdown-bc-test.mjs
import { chromium } from 'playwright';

const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const SHOTS = process.env.SHOTS
  || 'C:/Users/Admin/AppData/Local/Temp/claude/c--Dikshant-Platform-pharmapulse-ci-v5/9cf4a268-7b3b-427e-a443-28988d1f5bb8/scratchpad/shots';

const failures = [];
const check = (name, cond, detail = '') => {
  console.log(`  [${cond ? 'PASS' : 'FAIL'}] ${name}${detail ? `  (${detail})` : ''}`);
  if (!cond) failures.push(name);
};

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1600, height: 1200 } });
const consoleErrors = [];
const skillCalls = [];
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text().slice(0, 160)); });
page.on('response', (r) => {
  if (r.url().includes('alert-skills')) skillCalls.push(`${r.status()} ${r.url().replace(BASE, '')}`);
});

// ---- login (once; never page.goto again — it drops the in-memory session) ----
await page.goto(BASE, { waitUntil: 'domcontentloaded' });
await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
await page.locator('input[type=password]').fill(PASS);
await Promise.all([
  page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
  page.locator('button[type=submit], button:has-text("Sign in")').first().click(),
]);
await page.waitForTimeout(2500);

/** Click News → the named feed → its first article; return {options, onFeed}.
 *  Waits on real signals (the rail populating, the scoped skills call landing) rather than
 *  fixed timeouts — a cold container makes the first feed load slow, and a fixed wait then
 *  clicks nothing and silently reports an empty dropdown. Retries the item click once. */
async function skillOptionsFor(feedName, tag) {
  for (let attempt = 1; attempt <= 3; attempt++) {
    await page.locator('nav a, header a, button, a').filter({ hasText: /^\s*news\s*$/i })
      .first().click().catch(() => {});
    await page.waitForTimeout(1500);

    // Click the feed card's TITLE (the <button> around it doesn't match on hasText).
    await page.getByText(feedName, { exact: true }).first()
      .click({ timeout: 20000 }).catch((e) => console.log(`  feed click: ${e.message.slice(0, 50)}`));

    // Wait for the article rail to actually populate.
    const items = page.locator('li').filter({ hasText: /.{30,}/ });
    await items.first().waitFor({ state: 'visible', timeout: 25000 }).catch(() => {});
    await page.waitForTimeout(1200);
    if (await items.count() === 0) { console.log(`  attempt ${attempt}: rail empty, retrying`); continue; }

    // Open the first article and wait for ITS scoped skills call to land.
    const [resp] = await Promise.all([
      page.waitForResponse((r) => /\/articles\/.+\/alert-skills/.test(r.url()), { timeout: 25000 })
        .catch(() => null),
      items.first().click({ timeout: 20000 }).catch((e) => console.log(`  item click: ${e.message.slice(0, 50)}`)),
    ]);
    if (!resp) { console.log(`  attempt ${attempt}: article never opened, retrying`); continue; }

    await page.locator('select').first().waitFor({ state: 'visible', timeout: 15000 }).catch(() => {});
    await page.screenshot({ path: `${SHOTS}/skill-dropdown-${tag}.png`, fullPage: false });

    const opts = [];
    const selects = page.locator('select');
    for (let i = 0; i < await selects.count(); i++) {
      const texts = (await selects.nth(i).locator('option').allTextContents()).map((t) => t.trim());
      if (texts.some((t) => /Stemline|MASH/i.test(t))) opts.push(...texts);
    }
    // Which article we actually landed on, straight from the scoped call the page made.
    // (Reading the feed name off the page is unreliable — the crumb/rail re-render — and
    // the article↔feed↔skills mapping is proven against the DB in live_scope.py anyway.
    // Here the article id is what guards against reading one feed's dropdown twice.)
    const articleId = resp.url().match(/\/articles\/([^/]+)\/alert-skills/)?.[1] || '';
    return { opts, articleId };
  }
  return { opts: [], articleId: '' };
}

// ── Breast cancer ────────────────────────────────────────────────────────────
console.log('\nBREAST CANCER article — "Run CI Skill" dropdown');
const { opts: bc, articleId: bcId } = await skillOptionsFor('Breast Cancer- HR+/HER2- Intelligence', 'bc');
console.log(`  article: ${bcId}`);
console.log(`  options: ${JSON.stringify(bc)}`);

check('opened an article from the BC feed', Boolean(bcId), bcId || 'none');
const bcMash = bc.filter((o) => /MASH/i.test(o));
check('BC article offers skills at all', bc.length > 0, `${bc.length} options`);
check('BC article offers NO MASH skill', bcMash.length === 0, bcMash.join(', ') || 'none');
// All SEVEN dedicated Stemline category skills, not just the four originally onboarded.
// (stemline-medium-priority-updates is deliberately NOT here: it is a multi-article
// date-range digest, so it has no meaning on a single article — see the plan.)
const WANT_BC = [
  'Stemline News Flash',
  'Stemline Regulatory Approvals',
  'Stemline Earnings Call Summary',
  'Stemline Clinical Data Readouts',
  'Stemline Conference Congress',
  'Stemline Partnerships Deals',
  'Stemline Social Media Alert',
];
for (const want of WANT_BC) {
  check(`BC dropdown contains "${want}"`, bc.includes(want));
}
check(`BC dropdown is EXACTLY the ${WANT_BC.length} Stemline skills`,
  bc.length === WANT_BC.length, `${bc.length}`);
check('BC dropdown offers no digest skill (wrong shape for one article)',
  !bc.some((o) => /Medium Priority/i.test(o)), bc.filter((o) => /Medium Priority/i.test(o)).join(', ') || 'none');

// ── MASH must be unchanged ───────────────────────────────────────────────────
console.log('\nMASH article — "Run CI Skill" dropdown (must be unchanged)');
const { opts: mash, articleId: mId } = await skillOptionsFor('MASH Intelligence', 'mash');
console.log(`  article: ${mId}`);
console.log(`  options: ${JSON.stringify(mash)}`);
check('opened an article from the MASH feed', Boolean(mId), mId || 'none');
check('the two feeds opened DIFFERENT articles (not the same dropdown twice)',
  Boolean(bcId) && Boolean(mId) && bcId !== mId, `${bcId} vs ${mId}`);
check('the two feeds produced DIFFERENT skill sets',
  JSON.stringify(bc) !== JSON.stringify(mash));
const mMash = mash.filter((o) => /MASH/i.test(o));
check('MASH article still offers its MASH skills', mMash.length >= 6, `${mMash.length}`);
check('MASH article offers NO Stemline skill', mash.filter((o) => /Stemline/i.test(o)).length === 0,
  mash.filter((o) => /Stemline/i.test(o)).join(', ') || 'none');

console.log(`\n  scoped API calls: ${JSON.stringify(skillCalls)}`);
check('the page uses the article-SCOPED skills endpoint',
  skillCalls.some((c) => /\/articles\/.+\/alert-skills/.test(c)), skillCalls.join(' | '));
check('no console errors', consoleErrors.length === 0, consoleErrors.slice(0, 2).join(' | '));

await browser.close();
console.log(`\n${failures.length ? `FAILURES: ${failures.join(', ')}` : 'ALL PASS'}\n`);
process.exit(failures.length ? 1 : 0);
