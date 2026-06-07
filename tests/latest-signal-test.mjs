import { chromium } from '@playwright/test'; import fs from 'fs';
const OUT='tests/shots'; fs.mkdirSync(OUT,{recursive:true}); const log=[]; const note=(m)=>{log.push(m);console.log(m);};
const BASE=process.env.BASE||'http://localhost:8001', EMAIL=process.env.EMAIL||'staging-admin@ciscientists.com', PASS=process.env.PASS||'Staging#Admin1';
const b=await chromium.launch({headless:!process.env.HEADED}); const page=await b.newPage({viewport:{width:1440,height:950}});
const shot=async(n)=>{await page.screenshot({path:`${OUT}/${n}.png`,fullPage:true});};
let api200=null, sigCount=0, chip=false, ent='', fail=false;
try{
 await page.goto(BASE,{waitUntil:'domcontentloaded',timeout:60000});
 await page.locator('input[type=email]').fill(EMAIL); await page.locator('input[type=password]').fill(PASS);
 await Promise.all([page.waitForResponse(r=>r.url().includes('/auth/login'),{timeout:30000}).catch(()=>null), page.getByRole('button',{name:/^Sign in$/}).click()]);
 await page.waitForTimeout(1500);
 const token=await page.evaluate(()=>localStorage.getItem('pharma_ci_token')); const auth={Authorization:`Bearer ${token}`}; const api=page.context().request;
 // find a company entity with a signal
 const s=await api.get(`${BASE}/signals?days=180&limit=50`,{headers:auth}); const sigs=s.status()===200?await s.json():[];
 const cand=sigs.find(x=>x.entity_type==='company'&&x.entity_value); ent=cand?cand.entity_value:'';
 note('signal entity: '+ent);
 if(ent){ const r=await api.get(`${BASE}/entities/company/${encodeURIComponent(ent)}/latest-signal`,{headers:auth}); api200=r.status(); const rb=api200===200?await r.json():{}; sigCount=rb.signal_count||0; note(`latest-signal=${api200} count=${sigCount} title=${rb.latest_title}`);}
 if(ent){
  await page.getByRole('button',{name:/^Competitors$/}).click({timeout:10000}); await page.waitForTimeout(800);
  await page.locator('input[placeholder="Search…"]').fill(ent.slice(0,6)).catch(()=>{}); await page.waitForTimeout(1000);
  await page.getByText(ent,{exact:false}).first().click({timeout:8000}).catch(()=>{}); await page.waitForTimeout(1500);
  chip=await page.getByText(/^Latest signal$/).first().isVisible().catch(()=>false);
 }
 note('latest-signal chip visible: '+chip); await shot('latest-signal-01');
 fail=!(ent && api200===200 && sigCount>0 && chip);
 note(`RESULT: ent=${!!ent} api=${api200} count=${sigCount} chip=${chip} => ${fail?'FAIL':'PASS'}`);
}catch(e){fail=true;note('FATAL: '+e.message);await shot('latest-signal-99');} finally{fs.writeFileSync(`${OUT}/latest-signal-log.txt`,log.join('\n')); await b.close(); process.exit(fail?1:0);}
