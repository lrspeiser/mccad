// Render the private evaluation page offline and check every local model link.
const {chromium}=require('playwright');
const fs=require('fs');
const {pathToFileURL}=require('url');
const {join}=require('path');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||undefined});
 try{
   const page=await browser.newPage({viewport:{width:1780,height:1100}});
   const errors=[];
   page.on('pageerror',error=>errors.push(error.message));
   await page.goto(pathToFileURL(join(process.cwd(),'Review.html')).href);
   assert.equal(await page.locator('.case').count(),5);
   assert.equal(await page.locator('.twins').count(),15);
   for(const file of await page.locator('main a').evaluateAll(a=>a.map(el=>el.getAttribute('href')))){
     assert(fs.statSync(file).size>0,file);
   }
   await page.locator('#toggle').click();
   assert.equal(await page.locator('.details:visible').count(),15);
   assert(!/undefined|NaN/.test(await page.locator('main').innerText()));
   await page.locator('#toggle').click();
   await page.locator('#tools').evaluate(el=>el.style.display='none');
   await page.locator('#sheet').screenshot({path:'Before-after.png'});
   await page.pdf({path:'Before-after.pdf',width:'1780px',height:(await page.locator('#sheet').evaluate(el=>el.offsetHeight)+8)+'px',printBackground:true});
   assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
