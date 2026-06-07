import { chromium } from '@playwright/test'; import fs from 'fs';
const OUT='tests/shots'; fs.mkdirSync(OUT,{recursive:true}); const log=[]; const note=(m)=>{log.push(m);console.log(m);};
const BASE=process.env.BASE||'http://localhost:8001', EMAIL=process.env.EMAIL||'staging-admin@ciscientists.com', PASS=process.env.PASS||'Staging#Admin1';
const b=await chromium.launch({headless:!process.env.HEADED}); const page=await b.newPage({viewport:{width:1440,height:950}});
const shot=async(n)=>{await page.screenshot({path:`${OUT}/${n}.png`,fullPage:true});};
let synStatus=null, rendered=false, fail=false;
try{
 await page.goto(BASE,{waitUntil:'domcontentloaded',timeout:60000});
 await page.locator('input[type=email]').fill(EMAIL); await page.locator('input[type=password]').fill(PASS);
 await Promise.all([page.waitForResponse(r=>r.url().includes('/auth/login'),{timeout:30000}).catch(()=>null), page.getByRole('button',{name:/^Sign in$/}).click()]);
 await page.waitForTimeout(1500);
 await page.getByRole('button',{name:/^Intelligence$/}).click({timeout:10000}); await page.waitForTimeout(1500);
 const [resp]=await Promise.all([
   page.waitForResponse(x=>x.url().includes('/synthesis')&&x.request().method()==='POST',{timeout:90000}).catch(()=>null),
   page.getByRole('button',{name:/Brief this view/i}).click({timeout:8000}),
 ]);
 synStatus=resp?resp.status():null; await page.waitForTimeout(1500);
 rendered=await page.getByText(/Key Developments|Implications for Us|Insufficient signal/i).first().isVisible().catch(()=>false);
 note(`brief synthesis=${synStatus} rendered=${rendered}`); await shot('brief-view-01');
 fail=!(synStatus===200 && rendered); note(`RESULT: syn=${synStatus} rendered=${rendered} => ${fail?'FAIL':'PASS'}`);
}catch(e){fail=true;note('FATAL: '+e.message);await shot('brief-view-99');} finally{fs.writeFileSync(`${OUT}/brief-view-log.txt`,log.join('\n')); await b.close(); process.exit(fail?1:0);}
