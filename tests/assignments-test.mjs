// API test for comment @mentions / assignments (Plan.txt D58b).
import { chromium } from '@playwright/test'; import fs from 'fs';
const OUT='tests/shots'; fs.mkdirSync(OUT,{recursive:true}); const log=[]; const note=(m)=>{log.push(m);console.log(m);};
const BASE=process.env.BASE||'http://localhost:8001', EMAIL=process.env.EMAIL||'staging-admin@ciscientists.com', PASS=process.env.PASS||'Staging#Admin1';
const b=await chromium.launch({headless:!process.env.HEADED}); const page=await b.newPage();
let post=null, assignee='', listed=false, fail=false;
try{
 await page.goto(BASE,{waitUntil:'domcontentloaded',timeout:60000});
 await page.locator('input[type=email]').fill(EMAIL); await page.locator('input[type=password]').fill(PASS);
 await Promise.all([page.waitForResponse(r=>r.url().includes('/auth/login'),{timeout:30000}).catch(()=>null), page.getByRole('button',{name:/^Sign in$/}).click()]);
 await page.waitForTimeout(1500);
 const token=await page.evaluate(()=>localStorage.getItem('pharma_ci_token')); const auth={Authorization:`Bearer ${token}`,'Content-Type':'application/json'}; const api=page.context().request;
 const f=await api.get(`${BASE}/feed/MASH?limit=1`,{headers:auth}); const aid=(f.status()===200?(await f.json()).items:[])[0]?.article_id;
 // Mention the logged-in user so the assignment lands in their own /me/assignments.
 const c=await api.post(`${BASE}/articles/${aid}/comments`,{headers:auth,data:{body:`@${EMAIL} please review this readout`}});
 post=c.status(); const cb=post===201?await c.json():{}; assignee=cb.assignee||''; note(`post=${post} assignee=${assignee}`);
 const r=await api.get(`${BASE}/me/assignments`,{headers:auth}); const rows=r.status()===200?await r.json():[]; listed=rows.some(x=>x.id===cb.id); note(`assignments=${rows.length} listed=${listed}`);
 fail=!(post===201 && assignee.includes(EMAIL) && listed); note(`RESULT: post=${post} assignee=${assignee} listed=${listed} => ${fail?'FAIL':'PASS'}`);
}catch(e){fail=true;note('FATAL: '+e.message);} finally{fs.writeFileSync(`${OUT}/assignments-log.txt`,log.join('\n')); await b.close(); process.exit(fail?1:0);}
