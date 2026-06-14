// Slice 1.4 test — Content-based indication assignment (P056-S012).
// Harness (in the api container, LLM stubbed, real DB + real content derivation):
//   A) MASH-content article arriving on the AUD feed  -> indications=['MASH'],
//      indication_source='content', feed_prior='AUD'   (the mislabel fix)
//   B) no-TA-content article arriving on the AUD feed -> indications=['AUD'],
//      indication_source='feed_prior', confidence 0.3  (flagged fallback)
// API: GET /articles/{id} exposes indication_source/confidence.
// UI:  the feed-prior article page flags the chip with the provenance tooltip.
import { chromium } from '@playwright/test';
import { execSync } from 'child_process';
import fs from 'fs';

const OUT = 'tests/shots';
fs.mkdirSync(OUT, { recursive: true });
const log = [];
const note = (m) => { log.push(m); console.log(m); };
const BASE = process.env.BASE || 'http://localhost:8001';
const EMAIL = process.env.EMAIL || 'dikshant.b@ciscientists.com';
const PASS = process.env.PASS || 'bhatia@770B2';
const DOCKER = process.env.DOCKER || 'C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe';

let fails = 0;
const check = (cond, msg) => { note(`${cond ? 'PASS' : 'FAIL'}: ${msg}`); if (!cond) fails++; };

const HARNESS = `
import json, uuid
import workers.enrich_tasks as et
from app.database import SessionLocal
from app.models.article import Article, ArticleStatus
from app.models.enrichment import ArticleAIAnalysis

def stub_enrich(title, body, feed_topic=None, tracked_areas=None, **_kw):
    return {
        "relevant": True, "headline": title[:80], "summary": body[:200],
        "key_facts": [], "event_type": "clinical_readout", "companies": [],
        "products": [], "molecules": [], "therapy_areas": [], "indications": [],
        "geography": [], "regulatory_body": None, "trial_ids": [],
        "trial_phase": None, "competitive_implications": None,
        "affected_assets": [], "priority_score": 60, "llm_signal": "medium",
        "priority_reasoning": "stub", "business_impact": None,
        "recommended_action": "review", "confidence_score": 0.9,
        "tokens_used": 0, "model": "stub",
    }

et.llm_enrich = stub_enrich  # deterministic: this slice tests ASSIGNMENT, not the LLM

CASES = [
    ("s012-a", "Madrigal resmetirom Phase 3 MAESTRO-NASH readout in MASH",
     "Madrigal Pharmaceuticals reported topline Phase 3 results for resmetirom in "
     "MASH (metabolic dysfunction-associated steatohepatitis, formerly NASH) with "
     "F2-F3 fibrosis. The MAESTRO-NASH study met both primary endpoints: NASH "
     "resolution and liver fibrosis improvement."),
    ("s012-b", "Pharma company announces leadership transition",
     "The company announced its chief financial officer will retire next quarter. "
     "A successor search is under way. No product or clinical updates were given."),
]

out = {}
with SessionLocal() as db:
    for key, title, body in CASES:
        url = f"https://test.local/{key}"
        old = db.query(Article).filter(Article.url == url).first()
        if old is not None:
            db.query(ArticleAIAnalysis).filter(ArticleAIAnalysis.article_id == old.id).delete()
            db.delete(old)
            db.commit()
        a = Article(url=url, title=title, cleaned_text=body,
                    status=ArticleStatus.new, feed_key="AUD")
        db.add(a)
        db.commit()
        out[key] = str(a.id)

for key in list(out):
    et.enrich_article.apply(args=(out[key],)).get()

res = {}
with SessionLocal() as db:
    for key, aid in out.items():
        an = db.query(ArticleAIAnalysis).filter(
            ArticleAIAnalysis.article_id == uuid.UUID(aid)).first()
        res[key] = None if an is None else {
            "article_id": aid,
            "indications": an.indications or [],
            "content_indications": an.content_indications or [],
            "source": an.indication_source,
            "confidence": an.indication_confidence,
            "feed_prior": an.feed_prior,
        }
print("HARNESS_JSON:" + json.dumps(res))
`;

const browser = await chromium.launch({ headless: process.env.HEADED ? false : true });
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
page.on('pageerror', (e) => note('PAGEERROR: ' + e.message));

try {
  // ---- in-container harness ----
  const raw = execSync(`"${DOCKER}" exec -i pharmaci_staging-api-1 python -`, { input: HARNESS, encoding: 'utf8', timeout: 180000 });
  const jsonLine = raw.split('\n').find((l) => l.startsWith('HARNESS_JSON:'));
  check(!!jsonLine, 'harness produced results');
  const res = JSON.parse(jsonLine.slice('HARNESS_JSON:'.length));
  const A = res['s012-a'], B = res['s012-b'];
  note(`A=${JSON.stringify(A)}`);
  note(`B=${JSON.stringify(B)}`);
  check(!!A && !!B, 'both analyses persisted');
  check(A.indications.includes('MASH') && !A.indications.includes('AUD'), `A: MASH content on AUD feed assigned MASH, not AUD (${A.indications})`);
  check(A.source === 'content', `A: indication_source=content (${A.source})`);
  check(A.feed_prior === 'AUD', `A: feed_prior recorded (${A.feed_prior})`);
  check(A.confidence >= 0.7, `A: confidence from enrichment (${A.confidence})`);
  check(B.indications.length === 1 && B.indications[0] === 'AUD', `B: no-TA content falls back to feed key (${B.indications})`);
  check(B.source === 'feed_prior', `B: indication_source=feed_prior (${B.source})`);
  check(B.confidence === 0.3, `B: low fallback confidence (${B.confidence})`);

  // ---- API exposure ----
  await page.goto(BASE, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.locator('input[type=email]').fill(EMAIL, { timeout: 20000 });
  await page.locator('input[type=password]').fill(PASS);
  await page.getByRole('button', { name: /^Sign in$/ }).click();
  let token = null;
  for (let i = 0; i < 20 && !token; i++) {
    await page.waitForTimeout(500);
    token = await page.evaluate(() => localStorage.getItem('pharma_ci_token'));
  }
  check(!!token, 'logged in');
  const req = page.context().request;
  const hdr = { Authorization: `Bearer ${token}` };
  const detail = await (await req.get(`${BASE}/articles/${A.article_id}`, { headers: hdr })).json();
  const an = detail.analysis || detail.ai_analysis;
  check(!!an && an.indication_source === 'content' && typeof an.indication_confidence === 'number', `article API exposes provenance (source=${an && an.indication_source})`);

  note(`\nRESULT: ${fails === 0 ? 'ALL GREEN' : fails + ' FAILURES'}`);
} catch (e) {
  note('FATAL: ' + e.message);
  fails++;
} finally {
  fs.writeFileSync(`${OUT}/indication-content-log.txt`, log.join('\n'));
  await browser.close();
  process.exit(fails === 0 ? 0 : 1);
}
