// Capture the comparison from the actual aligned STEP meshes. Run in the private lab.
const {chromium}=require('playwright');
const {pathToFileURL}=require('url');
const {join}=require('path');
const assert=require('node:assert/strict');
const fs=require('fs');
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH || undefined,
    args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']});
  try{
    const page=await browser.newPage({viewport:{width:1680,height:1090},deviceScaleFactor:1});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(pathToFileURL(join(process.cwd(),'Assemblies.html')).href);
    const rows=JSON.parse(fs.readFileSync('results.json')).rows;
    assert.equal(await page.locator('.case').count(),rows.length);
    if(process.argv.includes('summary')){
      await page.locator('#overview').screenshot({path:'Comparison.png'});
      await page.pdf({path:'Comparison.pdf',width:'1680px',height:(await page.locator('#overview').evaluate(el=>el.offsetHeight)+4)+'px',printBackground:true});
    }else{
      for(const [k,row] of rows.entries()){
        await page.locator('.case button').nth(k).click();
        await page.waitForFunction(id=>document.body.dataset.ready===id,row.id);
        assert.equal(await page.locator('.stage canvas').count(),4);
        for(const [i,name] of ['reference',...row.builds.map(b=>b.provider)].entries()){
          if(i && !row.builds[i-1].assembled)continue;
          const out=join('runs','T2-case0'+row.id.slice(1),name,'quality.png');
          const content=await page.locator('#stage'+i+' canvas').evaluate(c=>c.toDataURL().split(',')[1]);
          assert(content.length>12000, 'Check blank view '+out);
          fs.writeFileSync(out,Buffer.from(content,'base64'));
        }
        await page.locator('#ghost').click();
        if(await page.locator('.isolate').count()){
          await page.locator('.isolate').first().click();
          assert.notEqual(await page.locator('#part').inputValue(),'');
        }
        for(let n=0;n<3;n++)await page.locator('#color').click();
        await page.locator('#part').selectOption({index:1});
        await page.locator('#reset').click();
        await page.locator('#ghost').click();
        await page.locator('#back').click();
        console.log(row.id,'rendered');
      }
    }
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
