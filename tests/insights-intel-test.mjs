import { chromium } from '@playwright/test'; import fs from 'fs';
const OUT='tests/shots'; fs.mkdirSync(OUT,{recursive:true}); const log=[]; const note=(m)=>{log.push(m);console.log(m);};
const BASE=process.env.BASE||'http://localhost:8001', EMAIL=process.env.EMAIL||'staging-admin@ciscientists.com', PASS=process.env.PASS||'Staging#Admin1';
const b=await chromium.launch({headless:!process.env.HEADED}); const page=await b.newPage({viewport:{width:1440,height:950}});
const shot=async(n)=>{await page.screenshot({path:`${OUT}/${n}.png`,fullPage:true});};
let mom=null, cq=null, cqPanel=false, momPanel=false, explain=false, fail=false;
try{
 await page.goto(BASE,{waitUntil:'domcontentloaded',timeout:60000});
 await page.locator('input[type=email]').fill(EMAIL); await page.locator('input[type=password]').fill(PASS);
 await Promise.all([page.waitForResponse(r=>r.url().includes('/auth/login'),{timeout:30000}).catch(()=>null), page.getByRole('button',{name:/^Sign in$/}).click()]);
 await page.waitForTimeout(1500);
 const token=await page.evaluate(()=>localStorage.getItem('pharma_ci_token')); const auth={Authorization:`Bearer ${token}`}; const api=page.context().request;
 const m=await api.get(`${BASE}/analytics/momentum?days=365`,{headers:auth}); mom=m.status(); const mb=mom===200?await m.json():{}; note(`momentum=${mom} rising=${(mb.rising||[]).length} falling=${(mb.falling||[]).length}`);
 const q=await api.get(`${BASE}/analytics/coverage-quality`,{headers:auth}); cq=q.status(); const qb=cq===200?await q.json():{}; note(`coverage-quality=${cq} total=${qb.total_articles} dedup=${qb.dedup_rate}%`);
 await page.getByRole('button',{name:/^Competitors$/}).click({timeout:10000}); await page.waitForTimeout(800);
 await page.getByRole('button',{name:/^Insights$/}).click({timeout:8000}).catch(()=>{}); await page.waitForTimeout(2000);
 cqPanel=await page.getByText(/^Coverage quality$/).first().isVisible().catch(()=>false);
 momPanel=await page.getByText(/^Competitive momentum$/).first().isVisible().catch(()=>false);
 // E78 explain popover: click an Info button, expect popover text.
 await page.getByTitle('Explain this number').first().click({timeout:6000}).catch(()=>{}); await page.waitForTimeout(400);
 explain=await page.getByText(/were collapsed as duplicates|carry structured AI enrichment|Total articles ingested|dropped by the 3-stage/i).first().isVisible().catch(()=>false);
 note(`cqPanel=${cqPanel} momPanel=${momPanel} explain=${explain}`); await shot('insights-intel-01');
 fail=!(cq===200 && (qb.total_articles>0) && cqPanel && momPanel && explain);
 note(`RESULT: cq=${cq} cqPanel=${cqPanel} momPanel=${momPanel} explain=${explain} => ${fail?'FAIL':'PASS'}`);
}catch(e){fail=true;note('FATAL: '+e.message);await shot('insights-intel-99');} finally{fs.writeFileSync(`${OUT}/insights-intel-log.txt`,log.join('\n')); await b.close(); process.exit(fail?1:0);}
