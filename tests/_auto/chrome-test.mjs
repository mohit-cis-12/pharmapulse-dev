// App chrome + cross-cutting test: notifications bell, dark mode persistence,
// keyboard shortcuts, profile menu, report-an-issue, command palette, deep
// links, logout/login round trip. Read-and-render only — no mutations.
import { chromium } from '@playwright/test';
import fs from 'fs';

const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8000';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));
page.on('console', (m) => { if (m.type() === 'error') note('CONSOLE.ERR: ' + m.text().slice(0, 200)); });
page.on('response', (r) => { if (r.status() >= 400) note(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
const shot = async (n) => { await page.screenshot({ path: `${OUT}/${n}.png`, fullPage: false }); note('shot ' + n); };

const login = async () => {
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  const [resp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/auth/login'), { timeout: 30000 }).catch(() => null),
    page.getByRole('button', { name: /^Sign in$/ }).click(),
  ]);
  return resp ? resp.status() : null;
};

const activeTab = async () => page.evaluate(() => {
  const btns = Array.from(document.querySelectorAll('header nav button'));
  const a = btns.find((b) => b.className.includes('text-brand') && !b.className.includes('slate'));
  return a ? a.textContent.trim() : null;
});

try {
  // ── 1. Login ───────────────────────────────────────────────────────────
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  const loginStatus = await login();
  note('login status: ' + loginStatus);
  await page.waitForTimeout(2500);
  await shot('chrome-01-landing');
  note('landing active tab: ' + (await activeTab()));

  // ── 2. Notifications bell ──────────────────────────────────────────────
  const bell = page.getByRole('button', { name: /Notifications/i });
  note('bell visible: ' + (await bell.isVisible().catch(() => false)));
  const badgeText = await page.locator('span.bg-rose-500').first().textContent().catch(() => null);
  note('bell badge: ' + badgeText);
  const [nresp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes('/notifications') && r.request().method() === 'GET', { timeout: 20000 }).catch(() => null),
    bell.click({ timeout: 8000 }),
  ]);
  note('notifications GET status: ' + (nresp ? nresp.status() : 'no-response (already cached fetch)'));
  if (nresp) { try { const j = await nresp.json(); note(`notif payload: badge=${j.badge} pending=${j.pending_review} signals=${j.signal_count} items=${j.items.length}`); } catch {} }
  await page.waitForTimeout(800);
  const notifHeader = await page.getByText('Notifications', { exact: true }).isVisible().catch(() => false);
  const notifItems = await page.locator('div.divide-y > button').count().catch(() => 0);
  note(`notif dropdown header=${notifHeader} items=${notifItems}`);
  await shot('chrome-02-notifications');

  // click "awaiting review" item -> should jump to Pipeline console (read-only nav)
  const reviewItem = page.getByText(/awaiting review/i).first();
  if (await reviewItem.isVisible().catch(() => false)) {
    await reviewItem.click({ timeout: 8000 });
    await page.waitForTimeout(2000);
    const jumped = await page.getByRole('button', { name: /Review Queue/ }).first().isVisible().catch(() => false);
    note('notif review item -> Pipeline console: ' + jumped);
    await shot('chrome-03-notif-jump');
  } else {
    note('no "awaiting review" item — skipping jump');
    await page.keyboard.press('Escape');
  }

  // back to Brief
  await page.getByRole('button', { name: /^Brief$/ }).click({ timeout: 8000 });
  await page.waitForTimeout(1200);

  // ── 3. Dark mode toggle + persistence ──────────────────────────────────
  await page.getByRole('button', { name: /Toggle dark mode/i }).click({ timeout: 10000 });
  await page.waitForTimeout(500);
  const darkOn = await page.evaluate(() => document.documentElement.classList.contains('dark'));
  const persisted = await page.evaluate(() => localStorage.getItem('theme'));
  const bgDark = await page.evaluate(() => {
    const c = getComputedStyle(document.body).backgroundColor;
    const m = c.match(/\d+/g); if (!m) return false;
    const [r, g, b] = m.map(Number); return (r + g + b) / 3 < 80;
  });
  note(`dark toggle: htmlClass=${darkOn} localStorage=${persisted} bodyBgDark=${bgDark}`);
  await shot('chrome-04-dark');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(2000);
  const darkAfterReload = await page.evaluate(() => document.documentElement.classList.contains('dark'));
  note('dark persists after reload: ' + darkAfterReload);
  await shot('chrome-05-dark-reload');
  await page.getByRole('button', { name: /Toggle dark mode/i }).click({ timeout: 10000 });
  await page.waitForTimeout(400);
  const lightAgain = !(await page.evaluate(() => document.documentElement.classList.contains('dark')));
  note('back to light: ' + lightAgain);

  // ── 4. Density toggle (chrome extra) ───────────────────────────────────
  await page.getByRole('button', { name: /Toggle compact density/i }).click({ timeout: 8000 });
  await page.waitForTimeout(300);
  const compactOn = await page.evaluate(() => document.documentElement.classList.contains('compact'));
  const densityLS = await page.evaluate(() => localStorage.getItem('density'));
  note(`compact density: htmlClass=${compactOn} localStorage=${densityLS}`);
  await page.getByRole('button', { name: /Toggle compact density/i }).click({ timeout: 8000 });

  // ── 5. Keyboard shortcuts: ? overlay + g-chords ────────────────────────
  await page.locator('body').click({ position: { x: 720, y: 500 } }).catch(() => {});
  await page.keyboard.press('?');
  await page.waitForTimeout(500);
  const helpShown = await page.getByText('Keyboard shortcuts').first().isVisible().catch(() => false);
  note('"?" help overlay: ' + helpShown);
  await shot('chrome-06-help-overlay');
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);
  const helpClosed = !(await page.getByText('Keyboard shortcuts').first().isVisible().catch(() => false));
  note('Esc closes help: ' + helpClosed);

  const chord = async (k, want) => {
    await page.keyboard.press('g');
    await page.waitForTimeout(150);
    await page.keyboard.press(k);
    await page.waitForTimeout(1500);
    const tab = await activeTab();
    note(`g ${k} -> active tab "${tab}" (want ${want}) ${tab === want ? 'OK' : 'MISMATCH'}`);
    return tab === want;
  };
  const gi = await chord('i', 'Intelligence');
  await shot('chrome-07-g-i');
  const gc = await chord('c', 'Competitors');
  const gn = await chord('n', 'News');
  const gb = await chord('b', 'Brief');
  note(`chords: i=${gi} c=${gc} n=${gn} b=${gb}`);

  // ── 6. Command palette (Ctrl+K) ────────────────────────────────────────
  await page.keyboard.press('Control+k');
  await page.waitForTimeout(500);
  const palOpen = await page.locator('[data-testid="command-palette"]').isVisible().catch(() => false);
  note('palette opened (Ctrl+K): ' + palOpen);
  let cmdStatus = null, palRows = 0;
  if (palOpen) {
    const [cresp] = await Promise.all([
      page.waitForResponse((r) => r.url().includes('/search/command'), { timeout: 15000 }).catch(() => null),
      page.locator('[data-testid="command-palette"] input').fill('madrigal'),
    ]);
    cmdStatus = cresp ? cresp.status() : null;
    await page.waitForTimeout(1200);
    palRows = await page.locator('[data-testid="command-palette"] button').count().catch(() => 0);
    note(`palette: /search/command=${cmdStatus} rows=${palRows}`);
    await shot('chrome-08-palette');
    // Enter on first row (entity) -> Competitors
    await page.locator('[data-testid="command-palette"] input').press('Enter');
    await page.waitForTimeout(1800);
    const tabAfter = await activeTab();
    note('palette Enter -> active tab: ' + tabAfter);
    await shot('chrome-09-palette-enter');
    // reopen + Esc
    await page.keyboard.press('Control+k');
    await page.waitForTimeout(400);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(400);
    const escClosed = !(await page.locator('[data-testid="command-palette"]').isVisible().catch(() => false));
    note('Esc closes palette: ' + escClosed);
  }

  // ── 7. Profile menu ────────────────────────────────────────────────────
  // avatar: round button with the user's initial (D)
  await page.locator('header button.rounded-full').last().click({ timeout: 8000 });
  await page.waitForTimeout(500);
  const emailShown = await page.getByText(EMAIL).isVisible().catch(() => false);
  const roleBadge = await page.locator('header').getByText(/^(Admin|Member)$/).first().textContent().catch(() => null);
  const teamItem = await page.getByText('Team & Access').isVisible().catch(() => false);
  const pipelineItem = await page.getByText('Pipeline Console').isVisible().catch(() => false);
  const hubItem = await page.getByText('Summarize Hub').isVisible().catch(() => false);
  const signOut = await page.getByText('Sign out').isVisible().catch(() => false);
  note(`profile menu: email=${emailShown} role=${roleBadge} team=${teamItem} pipeline=${pipelineItem} hub=${hubItem} signout=${signOut}`);
  await shot('chrome-10-profile-menu');
  // close via backdrop
  await page.mouse.click(400, 500);
  await page.waitForTimeout(300);

  // ── 8. Report an issue (mailto) ────────────────────────────────────────
  const reportBtn = page.getByRole('button', { name: /Report an issue/i });
  const reportVisible = await reportBtn.isVisible().catch(() => false);
  note('report-an-issue visible: ' + reportVisible);
  const urlBefore = page.url();
  await reportBtn.click({ timeout: 8000 }).catch((e) => note('report click err: ' + e.message));
  await page.waitForTimeout(1200);
  const urlAfter = page.url();
  const stillAlive = await page.locator('header').isVisible().catch(() => false);
  note(`report click: urlBefore=${urlBefore} urlAfter=${urlAfter} appAlive=${stillAlive}`);
  await shot('chrome-11-after-report');

  // ── 9. Deep links: reload on a non-root route ──────────────────────────
  const dl = await page.goto(BASE + '/intelligence', { waitUntil: 'domcontentloaded', timeout: 30000 });
  note('GET /intelligence -> HTTP ' + (dl ? dl.status() : '?'));
  await page.waitForTimeout(2500);
  const dlTab = await activeTab();
  const dlLoggedIn = await page.locator('header').isVisible().catch(() => false);
  note(`deep link /intelligence: appShell=${dlLoggedIn} activeTab="${dlTab}" (route restored? ${dlTab === 'Intelligence'})`);
  await shot('chrome-12-deeplink');
  const dl2 = await page.goto(BASE + '/competitors/some/deep/path', { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.waitForTimeout(2000);
  note(`GET /competitors/some/deep/path -> HTTP ${dl2 ? dl2.status() : '?'} activeTab="${await activeTab()}"`);

  // ── 10. Logout / login round trip ──────────────────────────────────────
  await page.locator('header button.rounded-full').last().click({ timeout: 8000 });
  await page.waitForTimeout(400);
  await page.getByText('Sign out').click({ timeout: 8000 });
  await page.waitForTimeout(1500);
  const loginFormBack = await page.locator('input[type=email]').isVisible().catch(() => false);
  const tokenCleared = await page.evaluate(() => localStorage.getItem('pp_token') ?? localStorage.getItem('auth_token') ?? Object.keys(localStorage).filter(k => /token/i.test(k)).map(k => k + '=' + (localStorage.getItem(k) || '').slice(0, 8)).join(',') ?? null);
  note(`logout: loginForm=${loginFormBack} tokenKeysLeft="${tokenCleared}"`);
  await shot('chrome-13-logged-out');
  const relog = await login();
  note('re-login status: ' + relog);
  await page.waitForTimeout(2500);
  const backIn = await page.locator('header').isVisible().catch(() => false);
  note(`re-login: appShell=${backIn} activeTab="${await activeTab()}"`);
  await shot('chrome-14-relogin');

  note('DONE');
} catch (e) {
  note('FATAL: ' + e.message);
  await shot('chrome-99-fatal');
} finally {
  fs.writeFileSync(`${OUT}/chrome-log.txt`, log.join('\n'));
  await browser.close();
}
