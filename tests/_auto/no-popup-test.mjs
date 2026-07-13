// Verify running a skill on a News article shows NO "Generated Alert" popup —
// the row just gets a "Download .docx" button + "Last generated" line.
import { chromium } from '@playwright/test';
import fs from 'fs';

const BASE = process.env.BASE || 'http://localhost:8000';
const OUT = 'tests/_auto/shots';
fs.mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
const out = {};

try {
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2000);
  const emailBox = page.locator('input[type="email"]').first();
  if (await emailBox.isVisible({ timeout: 5000 }).catch(() => false)) {
    await emailBox.fill('dikshant.b@ciscientists.com');
    await page.locator('input[type="password"]').first().fill('bhatia@770B2');
    await page.locator('button[type="submit"]').first().click();
    await page.waitForTimeout(3500);
  }
  await page.getByText(/^News$/).first().click({ timeout: 8000 });
  await page.waitForTimeout(2500);
  await page.getByText(/\bMASH\b/i).first().click({ timeout: 9000 }).catch(() => {});
  await page.waitForTimeout(3500);
  await page.locator('button[class*="text-left"]').first().click({ timeout: 8000 });
  await page.waitForTimeout(3500);

  const runBtn = page.locator('button:has-text("Run Skill")').first();
  out.foundRunSkill = await runBtn.isVisible({ timeout: 8000 }).catch(() => false);
  if (out.foundRunSkill) {
    await runBtn.click({ timeout: 6000 });
    // Wait for the run to finish: button text returns from "Running…" OR the
    // Download .docx link appears. Give the LLM up to 90s.
    await page.waitForFunction(() => {
      const txt = document.body.innerText;
      return /Download \.docx/.test(txt) || /Last generated with/.test(txt);
    }, { timeout: 90000 }).catch(() => {});
    await page.waitForTimeout(1500);
    await page.screenshot({ path: `${OUT}/73-no-popup.png` });
    const body = await page.evaluate(() => document.body.innerText);
    // The popup would contain "Generated Alert"; the row would NOT.
    out.popup_GeneratedAlert = /Generated Alert/.test(body);
    out.row_DownloadDocx = /Download \.docx/.test(body);
    out.row_LastGenerated = /Last generated with/.test(body);
    // A modal is a fixed-inset overlay; assert none is present.
    out.hasModalOverlay = await page.locator('div.fixed.inset-0').count() > 0;
  }
  console.log(JSON.stringify(out, null, 1));
} catch (e) {
  console.log('FATAL: ' + e.message + '\n' + JSON.stringify(out, null, 1));
} finally {
  await browser.close();
}
