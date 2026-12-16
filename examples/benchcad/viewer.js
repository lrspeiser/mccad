import * as THREE from 'three';
const $=id=>document.getElementById(id), data=JSON.parse($('data').textContent),rows=data.rows;
const names=['reference','stock','outpace'], labels=['Reference','Stock CadQuery','Outpace MCP'];
const fmt=(n,d=2)=>n==null?'—':Number(n).toFixed(d);
const dollars=v=>v==null?'—':'$'+fmt(v,2);
const time=v=>v==null?'—':Math.floor(Math.round(v)/60)+'m '+String(Math.round(v)%60).padStart(2,'0')+'s';
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const average=(r,arm,k)=>r.length?r.reduce((a,b)=>a+b[arm][k],0)/r.length:null;
const sum=(r,arm,k)=>r.length&&r.every(t=>t[arm][k]!=null)?r.reduce((a,b)=>a+b[arm][k],0):null;
const ready=rows.filter(r=>r.stock.score!=null&&r.outpace.score!=null);
const stats=[['Average part score',false,'score',fmt],['Average assembly score',true,'score',fmt],['Mean turn time',null,'seconds',time],['Total API estimate',null,'cost',dollars]];
$('stats').innerHTML=stats.map(([title,asm,k,fn])=>{
  const part=ready.filter(r=>asm==null||asm===r.asm);
  const calc=arm=>fn((k==='cost'?sum:average)(part,arm,k));
  return '<div class="stat"><small>'+title+'</small><strong><span class="stock">'+calc('stock')+'</span><i>/</i><span class="outpace">'+calc('outpace')+'</span></strong></div>';
}).join('');
$('subtitle').textContent=ready.length+' paired cases  ·  Same drawings and CAD kernel  ·  15 min and 24 CAD calls per attempt';
$('canary').textContent=data.canary;
const sel=$('case');
rows.forEach((r,i)=>sel.add(new Option(r.title,i)));
$('results').innerHTML='<thead><tr><th>Drawing</th><th class="stock">Stock / 100</th><th class="outpace">Outpace / 100</th><th>Δ points</th><th class="stock">Stock time</th><th class="outpace">Outpace time</th><th class="stock">Stock est.</th><th class="outpace">Outpace est.</th><th>Saves S / O</th></tr></thead><tbody>'+rows.map((r,i)=>{
 const a=r.stock,b=r.outpace,diff=a.score==null||b.score==null?null:b.score-a.score;
 return '<tr data-i="'+i+'"><td><strong>'+esc(r.title)+'</strong></td><td class="stock">'+fmt(a.score)+'</td><td class="outpace">'+fmt(b.score)+'</td><td>'+(diff>0.005?'+':'')+fmt(diff)+'</td><td>'+time(a.seconds)+'</td><td>'+time(b.seconds)+'</td><td>'+dollars(a.cost)+'</td><td>'+dollars(b.cost)+'</td><td>'+fmt(a.saves,0)+' / '+fmt(b.saves,0)+'</td></tr>';
}).join('')+'</tbody>';
const views=[],color=[0x9aafbb,0x81a8eb,0x47c9b6];
let focus=new THREE.Vector3(),spots=false;
let current=-1,theta=.68,phi=.48,zoom=1,pan=[0,0],ghost=false,edges=true,drag=null,epoch=0,extent=1,gl=true;
function setCamera(i){
 focus.set(0,0,0);
 const angle=({P01:[.88,.5],P02:[.65,.9],P03:[.55,.57],P04:[.44,1.11],P05:[.47,.55],A01:[-2.3,.6],A02:[-2.44,.4],A03:[-2.22,.4],A04:[.4,.27],A05:[.5,.56]})[rows[current].id]||[.68,.48];theta=[angle[0],0,0,Math.PI/2][i];phi=[angle[1],0,Math.PI/2,0][i];zoom=1;pan=[0,0];
 [...$('camera').children].forEach((b,j)=>b.classList.toggle('active',j===i));draw()
}
function draw(){
 if(current===-1)return;
 for(const v of views){
  const w=v.host.clientWidth,h=v.host.clientHeight;
  if(!w||!h||!v.renderer)continue;
  const half=extent*.49/zoom*Math.max(1,h/w),c=v.camera;
  Object.assign(c,{left:-half*w/h,right:half*w/h,top:half,bottom:-half,near:.01,far:extent*15});
  const radius=extent*4;
  c.position.set(Math.sin(theta)*Math.cos(phi)*radius,-Math.cos(theta)*Math.cos(phi)*radius,Math.sin(phi)*radius);
  c.up.set(-Math.sin(theta)*Math.sin(phi),Math.cos(theta)*Math.sin(phi),Math.cos(phi));c.lookAt(0,0,0);
  c.position.add(focus);c.translateX(-2*half*pan[0]/h);c.translateY(2*half*pan[1]/h);
  c.updateProjectionMatrix();
  for(const ob of v.group.children)if(ob.userData.spot)ob.quaternion.copy(c.quaternion);
  v.renderer.setSize(w,h,false);v.renderer.render(v.scene,c)
 }
}
function toggle(){
 for(const v of views){
  const part=$('parts').value;
  for (const child of v.group.children){
    if(child.userData.spot){child.visible=spots;continue}
    const visible=!part||child.userData.pid===part;
    child.visible=visible&&(child.userData.overlay?ghost:child.userData.edge?edges:true);
    if(child.isMesh&&!child.userData.overlay){
      child.material.transparent=ghost&&v.index>0;child.material.opacity=child.material.transparent?.74:1;
    }
  }
 }
 $('spots').classList.toggle('active',spots);$('ghost').classList.toggle('active',ghost);$('edges').classList.toggle('active',edges);draw()
}
async function unpack(obj){
 const bytes=Uint8Array.from(atob(obj.mesh),x=>x.charCodeAt(0));
 const buf=await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
 const [n,m]=new Uint32Array(buf,0,2),g=new THREE.BufferGeometry();
 g.setAttribute('position',new THREE.BufferAttribute(new Float32Array(buf,8,n*3),3));
 g.setIndex(new THREE.BufferAttribute(new Uint32Array(buf,8+n*12,m),1));g.computeBoundingSphere();
 return {name:obj.name,g};
}
function init(i){
 const card=document.createElement("div");card.className="card";
 card.innerHTML='<div class="bar"><span class="'+(i?names[i]:'ref')+'"><i class="dot"></i>'+labels[i]+'</span><b></b></div><div class="stage"><div class="tip"></div></div><div class="details"></div>';
 $('deck').append(card);
 const host=card.querySelector('.stage'), scene=new THREE.Scene(),camera=new THREE.OrthographicCamera(),group=new THREE.Group();
 let renderer;
 try{renderer=new THREE.WebGLRenderer({alpha:true,antialias:true,preserveDrawingBuffer:true});renderer.setPixelRatio(Math.min(devicePixelRatio,2));host.append(renderer.domElement)}
 catch(e){gl=false;const im=new Image();host.append(im)}
 scene.add(group,camera,new THREE.HemisphereLight(0xffffff,0xc8d7e1,.83));
 for (const [a,b,c,k] of [[-5,6,3,2.75],[3,1,2,.47],[3,-3,-5,.68]]){
  const l=new THREE.DirectionalLight(0xffffff,k);l.position.set(a,b,c);camera.add(l)
 }
 const view={index:i,scene,group,camera,renderer,card,host}; views.push(view);
 host.addEventListener('pointerdown',e=>{host.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY,e.shiftKey||e.button===1]});
 host.addEventListener('pointermove',e=>{
   if(!drag){
    if(!gl||!rows[current].asm)return;
    const r=host.getBoundingClientRect(),ray=new THREE.Raycaster();
    ray.setFromCamera({x:2*(e.clientX-r.left)/r.width-1,y:1-2*(e.clientY-r.top)/r.height},camera);
    const hit=ray.intersectObjects(group.children.filter(x=>x.visible&&x.isMesh&&!x.userData.overlay),false)[0];
    host.querySelector('.tip').textContent=hit?hit.object.name.replace('part_','Part ').replace('_i',' · copy '):'';return
   }
   const dx=e.clientX-drag[0],dy=e.clientY-drag[1];drag[0]=e.clientX;drag[1]=e.clientY;
   if(drag[2]){pan[0]+=dx;pan[1]+=dy}
   else{theta-=dx*.009;phi+=dy*.009;[...$('camera').children].forEach(b=>b.classList.remove("active"))}draw()
 });
 host.onlostpointercapture=host.onpointerup=()=>drag=null;
 host.onpointerleave=()=>host.querySelector('.tip').textContent='';
 host.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(.35,Math.min(20,zoom*Math.exp(-e.deltaY*.002)));draw()},{passive:false});
 host.ondblclick=()=>setCamera(0)
}
function layer(v,objects,ref){
 for(const {g,name} of objects){
   const pid=name.split('_i')[0],meta={pid,overlay:ref},base=new THREE.Color(color[v.index]);
   if(pid!=='Body')base.offsetHSL(0,0,((+pid.split('_')[1]*7)%5-2)*.042);
   if(!ref){
    const mesh=new THREE.Mesh(g,new THREE.MeshStandardMaterial({color:base,flatShading:true,roughness:.72,metalness:.16,side:THREE.DoubleSide}));
    mesh.name=name;mesh.userData=meta;v.group.add(mesh)
   }
   const edge=new THREE.LineSegments(new THREE.EdgesGeometry(g,27),new THREE.LineBasicMaterial({color:ref?0xd06515:0x102538,transparent:true,opacity:ref?.82:.44,depthTest:!ref}));
   edge.userData={...meta,edge:true};edge.renderOrder=ref?3:2;v.group.add(edge)
 }
}
function info(obj,i,r){
 let heading=i?time(obj.seconds)+' &nbsp;·&nbsp; '+dollars(obj.cost):r.asm?r.reference.instances+' placements':r.reference.dims.map(v=>+fmt(v,2)).join(' × ')+' mm';
 let fine=i?'First save '+time(obj.first)+' · '+(obj.saves??0)+ (obj.saves===1?' save · ':' saves · ')+(obj.calls??0)+' calls':r.asm?r.reference.dims.map(v=>+fmt(v,2)).join(' × ')+' mm':r.reference.faces+' faces · '+Math.round(r.reference.mm3).toLocaleString('en-US')+' mm³';
 return '<strong>'+heading+'</strong><p>'+esc(obj.note||'Awaiting evaluation')+'</p><div class="bar"><small>'+fine+'</small>' +(obj.drawing?'<a target="_blank" rel="noopener" href="'+esc(obj.drawing)+'">Drawing ↗</a>':'')+(obj.path?'<a href="'+esc(obj.path)+'">STEP ↗</a>':'')+'</div>';
}
function sectionView(s){
 const host=$('slice');host.hidden=!s;if(!s){host.innerHTML='';return}
 const colors=['#688493','#396bbf','#058778','#8145a6'];
 const views=s.views.map((v,j)=>{
  const thick=v.spans.reduce((n,item)=>n+item.thickness,0);
  const center=s.width/2,stop=v.spans[0]?.start??(s.height-1.7);
  const lineColor=thick?'#526775':'#c24d18';
  return '<div><b style="color:'+colors[j]+'">'+(labels[j]||'Isolation · unscored')+'</b>'+
    '<svg role="img" aria-label="STEP section, '+fmt(thick)+' millimeters of material" viewBox="0 0 '+s.width+' '+s.height+'">'+
    '<path d="'+v.path+'" fill="'+colors[j]+'" stroke="'+colors[j]+'" stroke-width=".015"/>'+
    '<path d="M'+center+' .4V'+stop+'" stroke="'+lineColor+'" stroke-width=".11" stroke-dasharray=".32 .22"/>'+
    v.spans.map(span=>'<path d="M'+center+' '+span.start+'V'+span.end+'" stroke="#ffac36" stroke-width=".5"/>').join('')+
    '</svg><b style="color:'+lineColor+'">'+(thick?fmt(thick)+' mm of material':'Open through the section')+'</b></div>'
 }).join('');
 host.innerHTML='<h2>'+esc(s.title)+'</h2><p>'+esc(s.subtitle)+'</p><div class="cutrow" style="--count:'+s.views.length+'">'+views+'</div><div class="stamp">STEP sections · '+s.width+' × '+s.height+' mm window · Private evaluation · '+esc(data.canary)+'</div>';
}
async function choose(i){
 focus.set(0,0,0);$('help').textContent='Drag to rotate all three · Scroll to zoom · Shift-drag to pan';const id=++epoch;document.body.dataset.rendered="";current=(i+rows.length)%rows.length;sel.value=current;
 const r=rows[current];sectionView(r.section);
 const h=$('trail');
 const link=(path,text)=>path?'<a target="_blank" rel="noopener" href="'+esc(path)+'">'+esc(text)+' ↗</a>':'';
 const events=r.outpace.history||[];
 h.hidden=!events.length;
 h.innerHTML='<summary>Outpace checks and revision notes · '+events.length+' saves</summary>'+events.map((v,k)=>
  '<article><b>Save '+(k+1)+' · '+time(v.seconds)+' · '+(v.overlaps!=null?v.overlaps+' overlapping pairs':v.flags+' flagged openings or walls')+'</b>'+
  '<p>'+esc(v.decision||'No revision note.')+'</p><div>'+[link(v.views,'Views'),link(v.report,'Measurements'),...v.overlays.map((x,n)=>link(x,'Overlay '+(n+1)))].join(' ')+'</div></article>').join('');
 if(r.section?.views.length===4){
   $('slice').insertAdjacentHTML('beforeend','<div class="altlinks">'+link('alternative/option.step','Unscored STEP')+link('alternative/option.json','Isolation measurements')+'</div>');
 }
$('num').textContent=(current+1)+' / '+rows.length;
 document.querySelectorAll('tr[data-i]').forEach(tr=>tr.classList.toggle('chosen',+tr.dataset.i===current));
 focus.set(0,0,0);spots=false;$('spots').hidden=r.asm||!names.some(a=>r[a].point);
 $('parts').hidden=!r.asm;$('parts').innerHTML='<option value="">All parts</option>';
 if(r.asm)for(const pid of new Set(r.reference.meshes.map(x=>x.name.split('_i')[0])))$('parts').add(new Option(pid.replace('part_','Part '),pid));
 extent=Math.hypot(...r.reference.dims);$('notes').innerHTML='';$('find').textContent=r.find||'';
 for(const v of views){
  const i=v.index,obj=r[names[i]];
  v.card.querySelector('.bar b').innerHTML=i?fmt(obj.score)+' <small>/ 100</small>':'<small>'+r.id+'</small>';
  v.card.querySelector('.details').innerHTML=info(obj,i,r);
  if(i)$('notes').innerHTML+='<div><b class="'+names[i]+'">'+labels[i]+'</b><p>'+esc(obj.detail||'')+'</p><br><b>Model’s own notes</b><p>'+esc(obj.reply||'No final reply')+'</p></div>';
  for(const x of v.group.children){x.geometry.dispose();x.material.dispose()}v.group.clear();
  if(!v.renderer){v.host.querySelector('img').src=obj.poster||''}
  v.host.querySelector('.tip').textContent=(obj.meshes||[]).length?'':'No model';
 }
 if(!gl){$('spots').hidden=true;$('ghost').hidden=true;$('edges').hidden=true;$('parts').hidden=true;$('help').textContent='Static previews · Enable WebGL for linked rotation';$('camera').style.display='none';return}
 setCamera(0);
 const decoded=await Promise.all(names.map(a=>Promise.all((r[a].meshes||[]).map(unpack))));
 if(id!==epoch)return;
 views.forEach((v,j)=>{layer(v,decoded[j],false);if(j)layer(v,decoded[0],true);
 const pt=r[names[j]].point;
 if(j&&pt){
    const path=new THREE.Path();path.absarc(0,0,.024*extent,0,Math.PI*2);
    const pts=path.getPoints(48).map(x=>new THREE.Vector3(x.x,x.y,0));
    const ring=new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts),new THREE.LineBasicMaterial({color:0xff6500,depthTest:false,transparent:true}));
    ring.userData={spot:true};ring.renderOrder=10;ring.position.fromArray(pt);v.group.add(ring);
    const cross=new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints([[-1,0],[1,0],[0,-1],[0,1]].map(([x,y])=>new THREE.Vector3(x*extent*.035,y*extent*.035,0))),ring.material);
    ring.add(cross);cross.renderOrder=11;
 }});
 toggle();document.body.dataset.rendered=r.id
}
names.forEach((_,i)=>init(i));
$('next').onclick=()=>choose(current+1);$('prev').onclick=()=>choose(current-1);
sel.onchange=()=>choose(+sel.value);$('parts').onchange=()=>{
 const pid=$('parts').value;pan=[0,0];zoom=1;focus.set(0,0,0);
 if(pid){
    const b=new THREE.Box3();
    for(const v of views)for(const ob of v.group.children)if(ob.isMesh&&ob.userData.pid===pid)b.expandByObject(ob);
    if(!b.isEmpty()){b.getCenter(focus);zoom=Math.min(18,.85*extent/b.getSize(new THREE.Vector3()).length())}
 }
 toggle()
};
$('spots').onclick=()=>{spots=!spots;toggle();$('help').textContent=spots?'Amber marks a sampled surface gap. It may lie behind a face.':'Drag to rotate all three · Scroll to zoom · Shift-drag to pan'};
$('ghost').onclick=()=>{ghost=!ghost;toggle();$('help').textContent=ghost?'Orange lines trace the reference, including hidden edges.':'Drag to rotate all three · Scroll to zoom · Shift-drag to pan'};
$('edges').onclick=()=>{edges=!edges;toggle()};
[...$('camera').children].forEach((b,i)=>b.onclick=()=>setCamera(i%4));
document.querySelectorAll('tr[data-i]').forEach(tr=>tr.onclick=()=>{choose(+tr.dataset.i);$('viewer').scrollIntoView({behavior:'smooth'})});
window.addEventListener('resize',draw);
window.addEventListener('error',e=>$('failure').textContent=e.message);
choose(Math.max(0,rows.findIndex(r=>r.id===data.initial)));
