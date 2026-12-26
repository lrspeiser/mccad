// Use only in the isolated GoalJourney test. All changes are performed by product controls.
const by=id=>document.getElementById(id), delay=ms=>new Promise(done=>setTimeout(done,ms));
let cursor=document.createElement('div');
cursor.style.cssText='width:40px;height:40px;border-radius:50%;position:fixed;z-index:9999;pointer-events:none;left:-100px;top:-100px;transform:translate(-50%,-50%);display:grid;place-items:center;background:#53eedf20;box-shadow:0 0 0 2px #51dfc577';
cursor.innerHTML='<svg viewBox="0 0 32 32" width="32" height="32" style="position:absolute;left:15px;top:14px"><path d="M5 4 L6 27 L12 21 L17 29 L22 26 L17 18 L26 17Z" fill="white" stroke="#031e21" stroke-width="1.8"/></svg>';
document.body.append(cursor);
let caption='',step=1;
async function snap(seconds,key=''){
  const error=by('error');if(error&&!error.hidden)throw Error(error.innerText);
  await window.webkit.messageHandlers.capture.postMessage({seconds,key,step,caption,height:document.documentElement.scrollHeight});
}
async function wait(fn,timeout=10000){
  const start=performance.now();
  while(!fn()){
    if(by('error')&&!by('error').hidden)throw Error(by('error').innerText);
    if(performance.now()-start>timeout)throw Error('Wait expired. '+String(fn));
    await delay(90)
  }
}
function position(x,y,press=false){
  Object.assign(cursor.style,{left:x+'px',top:y+'px',background:press?'#52e2c398':'#53eedf20',boxShadow:'0 0 0 '+(press?5:2)+'px #51dfc577'});
}
function rect(id){const node=by(id);if(!node)throw Error('Missing control '+id);return node.getBoundingClientRect()}
function at(id,press=false){const r=rect(id);position(r.left+r.width*.49,r.top+r.height*.52,press)}
function hide(){position(-120,-120)}
async function click(id){
  const node=by(id);if(node.disabled)throw Error('Disabled '+id);
  at(id);await snap(.32);at(id,true);await snap(.18);node.click();hide();await delay(90)
}
async function type(id,text,n=5){
 const field=by(id);field.focus();const r=rect(id);position(r.left+13,r.top+19);await snap(.24);hide();
 for(let i=1;i<=n;i++){
  field.value=text.slice(0,Math.ceil(text.length*i/n));
  field.dispatchEvent(new Event('input',{bubbles:true}));await snap(.115)
 }
 field.blur();
}
async function busy(){
 await delay(280);
 if(document.body.dataset.busy==='true'){await snap(.68);await delay(520);await snap(.45)}
 await wait(()=>document.body.dataset.busy!=='true',230000);
 await delay(170)
}
await wait(()=>document.body.dataset.ready==='yes');
caption='Check a STEP file for a leak path into the axle bore.';
await snap(2.3,'start');
await click('customize');
await type('mission','Keep lubricant inside the axle housing while preserving both mounting locations.',8);
caption='Rank the tradeoff. Bore isolation comes before fastener depth.';
await type('goal0','Keep the axle bore isolated',5);
await type('test0','No open path from the mounting holes into the bore',6);
await type('goal1','Keep as much fastener engagement as possible',6);
await type('test1','Compare the usable depth of both holes',4);
await snap(1.9,'goals');
caption='Choose the original STEP. The review has no reference CAD.';
await click('choose');await wait(()=>!by('inspect').disabled);await snap(1.35,'input');
await click('inspect');await busy();
await wait(()=>by('main').dataset.stage==='review');
if(!by('pickH2'))throw Error('Expected two actual openings.');
step=2;caption='The first check found two open paths into the main bore.';
await snap(3.2,'review');
const target=document.querySelector('[data-hole="H2"]'),r=target.getBoundingClientRect();
position(r.left+r.width/2,r.top+r.height/2,true);await snap(.38);target.click();hide();
caption='Select either marker to inspect its section. Both walls measure zero.';
await snap(2.35,'second');
await click('all');await snap(.8,'selected');
caption='Select both openings and compare the original with a blind-hole option.';
await click('compare');await busy();
await wait(()=>!!by('cutB'));step=3;
caption='A keeps both paths open. B leaves a 1 mm wall and shortens the holes.';
await snap(4,'options');
step=4;caption='Turn on the marker and circle the wall on option B.';
await click('pen');await snap(.9);
const canvas=by('cutB'),box=rect('cutB'),scale=Math.min(box.width/1200,box.height/558);
for(let i=0;i<=32;i++){
 const a=-.92+i/32*6.57,x=box.left+box.width/2+(208*Math.cos(a)+5*Math.sin(3*a))*scale,
 y=box.top+box.height/2+(104+66*Math.sin(a)+4*Math.sin(2*a))*scale;
 position(x,y,true);
 canvas.dispatchEvent(new PointerEvent(i===0?'pointerdown':i===32?'pointerup':'pointermove',{clientX:x,clientY:y,buttons:i===32?0:1,pointerId:1,bubbles:true}));
 await snap(.055)
}
hide();await snap(.85,'marked');
caption='Describe the change. Astra receives the marked section, goals and measured depths.';
await type('comment','Increase the wall to 1.50 mm at both H1 and H2. Keep the bore clear.',12);
await snap(1.8,'comment');
caption='Send to Astra. Outpace rebuilds the STEP and measures the saved geometry.';
await click('send');await busy();
if(!document.querySelector('.notice')||!by('main').textContent.includes('1.50 mm'))throw Error('Astra revision was not verified');
step=5;caption='The revised wall is 1.50 mm. Remaining depth is 7.45 mm at each hole.';
await snap(4,'revised');
const other=document.querySelector('[data-select="H1"]'), tr=other.getBoundingClientRect();
position(tr.left+tr.width/2,tr.top+tr.height/2,true);await snap(.3);other.click();hide();await delay(130);await snap(1.8,'verified');
caption='Choose B, check the tradeoff and confirm the exact revision.';
await click('chooseB');await wait(()=>by('confirmation').open);
by('confirmation').append(cursor);
await snap(2.1,'confirm');
await click('accept');await snap(.65);
await click('approve');document.body.append(cursor);await busy();
await wait(()=>by('main').dataset.stage==='decision');
step=6;caption='Approval saves a verified STEP, your markup and the decision. The source stays unchanged.';
await snap(3.25,'approved');at('reveal');await snap(1.7,'export');
return 'Approved as test user';
