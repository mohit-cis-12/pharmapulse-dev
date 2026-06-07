import { chromium } from '@playwright/test'; import fs from 'fs';
const OUT='tests/shots'; fs.mkdirSync(OUT,{recursive:true}); const log=[]; const note=(m)=>{log.push(m);console.log(m);};
const BASE=process.env.BASE||'http://localhost:8001', EMAIL=process.env.EMAIL||'staging-admin@ciscientists.com', PASS=process.env.PASS||'Staging#Admin1';
const b=await chromium.launch({headless:!process.env.HEADED}); const page=await b.newPage({viewport:{width:1440,height:950}});
const shot=async(n)=>{await page.screenshot({path:`${OUT}/${n}.png`,fullPage:true});};
let on=false, persisted='', afterReload=false, off=false, fail=false;
try{
 await page.goto(BASE,{waitUntil:'domcontentloaded',timeout:60000});
 await page.locator('input[type=email]').fill(EMAIL); await page.locator('input[type=password]').fill(PASS);
 await Promise.all([page.waitForResponse(r=>r.url().includes('/auth/login'),{timeout:30000}).catch(()=>null), page.getByRole('button',{name:/^Sign in$/}).click()]);
 await page.waitForTimeout(1500);
 await page.getByRole('button',{name:/Toggle compact density/i}).click({timeout:10000});
 await page.waitForTimeout(400);
 on=await page.evaluate(()=>document.documentElement.classList.contains('compact'));
 persisted=await page.evaluate(()=>localStorage.getItem('density')||'');
 await shot('compact-01');
 await page.reload({waitUntil:'domcontentloaded'}); await page.waitForTimeout(1200);
 afterReload=await page.evaluate(()=>document.documentElement.classList.contains('compact'));
 await page.getByRole('button',{name:/Toggle compact density/i}).click({timeout:10000});
 await page.waitForTimeout(300);
 off=!(await page.evaluate(()=>document.documentElement.classList.contains('compact')));
 note(`on=${on} persisted=${persisted} reload=${afterReload} off=${off}`);
 fail=!(on && persisted==='compact' && afterReload && off);
 note(`RESULT: on=${on} persist=${persisted} reload=${afterReload} off=${off} => ${fail?'FAIL':'PASS'}`);
}catch(e){fail=true;note('FATAL: '+e.message);await shot('compact-99');} finally{fs.writeFileSync(`${OUT}/compact-log.txt`,log.join('\n')); await b.close(); process.exit(fail?1:0);}
