// Optional local screenshots and WebGL fallback. Requires Playwright and Chromium.
const {chromium} = require('playwright');
const {pathToFileURL} = require('node:url');
const {resolve} = require('node:path');
const fs = require('node:fs');
const arms = ['reference', 'stock', 'outpace'];
const colors = ['#4c6577', '#2d5fbd', '#007769'];
const escape = s => s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
function folder(row, arm) {
  return 'runs/T' + (row.asm ? 2 : 1) + '-case0' + row.id.slice(1) + '/' + arm;
}
function cell(row, arm, index) {
  const a = row[arm], t = Math.round(a.seconds);
  const time = Math.floor(t/60)+'m '+String(t%60).padStart(2,'0')+'s';
  const cost = a.cost == null ? 'unavailable' : '$'+a.cost.toFixed(2);
  const title = index ? a.score.toFixed(2)+' pts &nbsp; · &nbsp; '+time+' &nbsp; · &nbsp; '+cost : row.id+' &nbsp; '+escape(row.title.split('·').at(-1).trim());
  const note = index ? a.note : row.find || a.note;
  const src = pathToFileURL(resolve(folder(row,arm), 'poster.png')).href;
  return '<div><img src="'+src+'"><b style="color:'+colors[index]+'">'+title+'</b><p>'+escape(note)+'</p></div>';
}
async function sheet(browser, rows, asm, canary) {
  const p = await browser.newPage({viewport:{width:1340,height:1000}});
  await p.goto(pathToFileURL(resolve('Comparison.html')).href);
  const title = asm?'Assembly placement':'Drawing to part';
  const name = asm?'Assemblies':'Parts';
  const cards = rows.filter(r=>r.asm===asm).map(row=>'<article>'+arms.map((a,i)=>cell(row,a,i)).join('')+'</article>').join('');
  await p.setContent(`<!DOCTYPE html><meta charset="utf-8"><style>
  * {box-sizing:border-box}body{background:#f2f6f8;margin:0;font:16px -apple-system,BlinkMacSystemFont,Arial;color:#243746}
  header{background:#112330;color:white;display:flex;justify-content:space-between;align-items:center;padding:22px 34px}
  h1{margin:0;letter-spacing:-1px;font-size:29px}header b{color:#4cdbbd}header span{color:#ccdee5;font-size:15px}
  main{padding:0 22px}section,article{display:grid;grid-template-columns: 1fr 1fr 1fr;text-align:center}section{font-size:20px;font-weight:700;padding:18px 0 13px}
  article{margin-bottom:12px;background:white;border:1px solid #dce4e9;border-radius:13px;overflow:hidden}
  article>div{padding:6px 16px 12px}article>div+div{border-left:1px solid #dce4e9}
  img{display:block;width:100%;height:177px;object-fit:contain;margin-bottom:5px}b{font-size:18px}
  p{font-size:15px;line-height:1.36;margin:6px 0 1px}footer{padding:4px 28px 22px;font-size:14px;color:#425b6a}
  small{display:block;overflow-wrap:anywhere;margin-top:6px;font-size:10px}
  </style><header><h1><b>OUTPACE</b> &nbsp; / &nbsp; ${title}</h1><span>BenchCAD Public &nbsp; · &nbsp; GPT-6.3 Astra &nbsp; · &nbsp; Extra high &nbsp; · &nbsp; 15 minutes and 24 calls each</span></header>
  <main><section><span style="color:${colors[0]}">Reference</span><span style="color:${colors[1]}">Stock CadQuery</span><span style="color:${colors[2]}">Outpace MCP</span></section>${cards}</main>
  <footer>Score out of 100 &nbsp; · &nbsp; Time through final reply &nbsp; · &nbsp; Estimated API equivalent from recorded tokens &nbsp; · &nbsp; Private evaluation only
  <small>${escape(canary)}</small></footer>`);
  await p.evaluate(()=>Promise.all(Array.from(document.images,im=>im.decode())));
  await p.screenshot({path:name+'.png',fullPage:true});
  await p.close();
}
async function main() {
 const browser = await chromium.launch({executablePath:process.env.CHROMIUM || undefined,args:['--enable-unsafe-swiftshader','--use-gl=angle','--use-angle=swiftshader']});
 try {
  const p = await browser.newPage({viewport:{width:1480,height:1000}});
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.goto(pathToFileURL(resolve('Comparison.html')).href);
  const {rows,canary} = await p.evaluate(()=>{
    const data=JSON.parse(document.getElementById('data').textContent);
    for (const r of data.rows) for (const a of ['reference','stock','outpace']) {
      delete r[a].meshes;delete r[a].poster;
    }
    return data;
  });
  for (const [i,r] of rows.entries()) {
    await p.selectOption('#case',String(i));
    await p.waitForFunction(id=>document.body.dataset.rendered===id,r.id,{timeout:30000});
    if(await p.locator('#failure').innerText()) throw new Error('Viewer error in '+r.id);
    await p.screenshot({path:'frames/'+r.id+'.png'});
    if(await p.locator('#slice').isVisible()){
      await p.locator('#slice').screenshot({path:'frames/'+r.id+'-section.png'});
      await p.evaluate(()=>window.scrollTo(0,0));
    }
    const imgs = await p.evaluate(()=>Array.from(document.querySelectorAll('canvas'),x=>x.toDataURL()));
    if(imgs.length!==3)throw new Error('Need a browser with WebGL 2');
    for(const [j,a] of arms.entries()) {
      const dir=folder(r,a);
      if(!fs.existsSync(dir+'/mesh.json'))throw new Error('Missing geometry '+dir);
      fs.writeFileSync(dir+'/poster.png',Buffer.from(imgs[j].split(',')[1],'base64'));
    }
    console.log(r.id,r.title);
  }
  await p.selectOption('#parts',{index:1});await p.click('#ghost');await p.click('#edges');
  await p.click('#camera button:nth-child(2)');
  await p.selectOption('#case','0'); await p.waitForFunction(()=>document.body.dataset.rendered==='P01');
  await p.click('#spots');
  await p.screenshot({path:'frames/overlay.png'});
  if(errors.length)throw new Error(errors.join('\n'));
  await p.close();
  for (const asm of [false,true]) await sheet(browser,rows,asm,canary);
 } finally { await browser.close(); }
}
main().catch(e=>{console.error(e);process.exit(1)});
