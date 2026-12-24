import * as THREE from 'three';
import { unpack } from './mesh.js';

const $ = id => document.getElementById(id);
const {rows,summary} = JSON.parse($('data').textContent);
const time = t => t == null ? '—' : Math.floor(Math.round(t)/60)+'m '+String(Math.round(t)%60).padStart(2,'0')+'s';
const score = s => s == null ? '—' : (100*s).toFixed(2);
const usd = c => c == null ? 'Unpriced' : '$'+c.toFixed(2);
const part = s => s.split('_i')[0].replace('part_', 'Part ');
const img = (row,i) => row.posters[i] ? `<img alt="Assembly preview" src="data:image/png;base64,${row.posters[i]}">` : '';
const line = (a,b) => `<div class="line"><span>${a}</span><span>${b}</span></div>`;
const stat = b => `<div class="stat">${line(score(b.score)+' / 100',time(b.seconds)+' &nbsp; '+(b.partial_usd?'≥'+usd(b.partial_usd):usd(b.usd)))}</div>`;
const note = b => `<div class="${b.wrong.length || !b.assembled || b.misses.length || b.extra.length ? 'down':'sub'}">${b.note}${b.timeout?' · time limit':''}</div>`;
const cell = (s,cls='') => `<div class="cell ${cls}">${s}</div>`;
const titles = summary.map((s,i)=> s.name.replace(/^Gemini /,'')+' · '+rows[0].builds[i].effort.toUpperCase());
const clean = s => String(s).replace(/[&<>"']/g, a=>'&#'+a.charCodeAt(0)+';');

$('table').innerHTML='<div class="grid">'+cell('<h3>Reference assembly</h3><p>Open a row in the HTML report for 3D.</p><p>Score · elapsed time · API estimate</p>','ref')+
  summary.map((s,i)=>cell(`<h3>${s.title} &nbsp; <small>${titles[i]}</small></h3>`+
  line(`<b>${score(s.avg)}</b> mean`,time(s.seconds)+' mean')+
  line(s.count+'/'+rows.length+' saved',(s.partial ? '≥'+usd((s.cost||0)+s.partial)+' partial' : usd(s.cost)+' for '+s.priced+'/'+rows.length)),'head')).join('')+'</div>'+
  rows.map((r,k)=>'<div class="case grid">'+
    cell(line(`<h3><span class="a">${r.id}</span> &nbsp;${clean(r.name)}</h3>`,'')+
      '<div class="thumb">'+img(r,0)+'</div>'+line(r.count+' instances', '<button>Inspect 3D →</button>'),'ref')+
    r.builds.map((b,i)=>cell(stat(b)+'<div class="thumb">'+(b.assembled ? img(r,i+1) : '<span class="muted">No STEP export</span>')+'</div>'+note(b))).join('')+'</div>').join('');
let views, row, serial=0, drag, theta, phi, size, zoom, overlay=false, highlight='worst';
const center=new THREE.Vector3();
function view(i){
  const scene=new THREE.Scene(), camera=new THREE.OrthographicCamera(), group=new THREE.Group();
  scene.add(camera,group,new THREE.HemisphereLight(0xffffff,0xd7f2ff,1.3));
  for(const [x,y,z,k] of [[-3,5,4,2.25],[4,1,2,.78],[-2,-4,-4,.9]]){
    const l=new THREE.DirectionalLight(0xffffff,k);
    l.position.set(x,y,z);
    camera.add(l);
  }
  const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio,2));
  const host=$('stage'+i);
  host.append(renderer.domElement);
  host.onpointerdown=e=>{host.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY];};
  host.onpointermove=e=>{
    if(!drag)return;
    theta-=(e.clientX-drag[0])*.009;phi+=(e.clientY-drag[1])*.009;
    drag=[e.clientX,e.clientY]; paint();
  };
  host.onpointerup=host.onlostpointercapture=()=>drag=null;
  host.onwheel=e=>{e.preventDefault();zoom=THREE.MathUtils.clamp(zoom*Math.exp(-.002*e.deltaY),.25,50);paint();};
  return {group,camera,scene,renderer,host};
}
function paint(){
  if(!views || !size)return;
  for(const {camera,scene,renderer,host} of views){
    const w=host.clientWidth,h=host.clientHeight;
    if(!w||!h)continue;
    const r=size*.53/zoom,x=r*Math.max(1,w/h),y=r*Math.max(1,h/w);
    Object.assign(camera,{left:-x,right:x,top:y,bottom:-y,near:.01,far:size*12});
    camera.position.set(Math.sin(theta)*Math.cos(phi),-Math.cos(theta)*Math.cos(phi),Math.sin(phi)).multiplyScalar(4*size).add(center);
    camera.up.set(-Math.sin(theta)*Math.sin(phi),Math.cos(theta)*Math.sin(phi),Math.cos(phi));
    camera.lookAt(center);camera.updateProjectionMatrix();
    renderer.setSize(w,h,false);renderer.render(scene,camera);
  }
}
function inspect(reset=true){
  const box=new THREE.Box3(), filter=$('part').value;
  for(const {group} of views || []){
    for(const m of group.children){
      m.visible=(!filter || filter===part(m.name)) && (!m.userData.ghost || overlay);
      if(!m.userData.ghost && m.visible){
        box.expandByObject(m);
        m.material.color.set((highlight==='all' && m.userData.diff || highlight==='worst' && m.userData.worst) ? 0xff785f : m.userData.tint);
      }
    }
  }
  if(reset && !box.isEmpty()){
    box.getCenter(center);
    size=box.getSize(new THREE.Vector3()).length();
    theta=(row.spans[1]>row.spans[0]?1.57:0)+.53;phi=.48;zoom=1;
    // Fit the actual projected vertices from all four panes to one shared scale.
    const horizontal=new THREE.Vector3(Math.cos(theta), Math.sin(theta),0);
    const vertical=new THREE.Vector3(-Math.sin(theta)*Math.sin(phi), Math.cos(theta)*Math.sin(phi), Math.cos(phi));
    const point=new THREE.Vector3(), span=new THREE.Vector2();
    for(const {group} of views){
      for(const m of group.children){
        if(!m.visible || m.userData.ghost) continue;
        const v=m.geometry.attributes.position;
        for(let i=0;i<v.count;i++){
          point.fromBufferAttribute(v,i).sub(center);
          span.x=Math.max(span.x, Math.abs(point.dot(horizontal)));
          span.y=Math.max(span.y, Math.abs(point.dot(vertical)));
        }
      }
    }
    const host=views[0].host, ratio=host.clientWidth/host.clientHeight || 1;
    zoom=.48*size/Math.max(span.x/Math.max(1,ratio),span.y/Math.max(1,1/ratio));
  }
  paint();
}
const colors=[0x93b2c8,0x5ec6bc,0xe8ede6,0x7d96ab,0xdcc39b,0xbacfe3,0x63a4af];
function overlaps(b){
  if(b.overlaps!=null) return b.overlaps+' overlapping pairs';
  const ids=b.overlap_error?.match(/part_\d+/g);
  return '<span class="down">Overlap unresolved'+(ids?' · '+ids.map(part).join(' and '):'')+'</span>';
}
function details(b){
  const differences=b.wrong.map(p=>`<p class="gap"><span class="down">${part(p.ref)} · instance ${p.ref.split('_i')[1]}</span> <button class="isolate" data-part="${part(p.ref)}">Isolate</button><br>${p.mm.toFixed(2)} mm center shift · ${p.angle.toFixed(1)}° rotation<br>${p.gap.toFixed(2)} mm sampled gap</p>`).join('');
  return stat(b)+note(b)+
    `<p class="gap">First save ${time(b.first)} · ${b.saved} saves<br>${b.calls} CAD calls · ${b.effort.toUpperCase()} effort</p>`+
    (b.assembled?`<p>${b.count} instances · ${overlaps(b)}<br>${b.valid?'Valid solids':'Check geometry'} · ${b.wrong.length} flagged<br>Largest sampled gap ${b.max_gap_mm.toFixed(4)} mm</p><a href="${b.path}">Open STEP</a>`:'')+differences;
}
async function show(k){
  const version=++serial;
  document.body.dataset.ready='';
  row=rows[k];
  $('overview').hidden=true;$('review').hidden=false;window.scrollTo(0,0);
  $('title').textContent=row.id+' · '+row.name;
  [...$('tabs').children].forEach((b,i)=>b.setAttribute('aria-pressed',i===k));
  $('part').innerHTML='<option value="">All parts</option>'+[...new Set(row.meshes.flat().map(m=>part(m.name)))].sort().map(p=>'<option>'+clean(p)+'</option>').join('');
  if(!$('board').children.length){
    $('board').innerHTML=['Reference',...titles].map((t,i)=>cell(`<h3>${t}</h3><div class="stage" id="stage${i}"></div><div id="info${i}"></div>`,i?'':'ref')).join('');
    try{views=[0,1,2,3].map(view);}catch{
      $('hint').textContent='Static preview · Enable WebGL to rotate';
      for(const el of document.querySelectorAll('.bar button,.bar select'))el.disabled=true;
    }
  }
  $('info0').innerHTML=`<h3>${row.count} instances</h3><p>${row.spans.join(' × ')} mm<br>${overlaps(row)}</p><a href="${row.drawing}">Drawing</a><a href="${row.path}">Reference STEP</a>`;
  row.builds.forEach((b,i)=>$('info'+(i+1)).innerHTML=details(b));
  for(const b of document.querySelectorAll('.isolate')){
    b.disabled=!views;
    b.onclick=()=>{$('part').value=b.dataset.part;inspect();window.scrollTo(0,0);};
  }
  for(const [i,b] of row.builds.entries()){
    $('stage'+(i+1)).classList.toggle('empty',!b.assembled);
  }
  if(views){
    const objects=await Promise.all(row.meshes.map(a=>Promise.all(a.map(unpack))));
    if(serial!==version)return;
    for(const [i,{group}] of views.entries()){
      group.children.forEach(o=>{o.geometry.dispose();o.material.dispose();});
      group.clear();
      const diff=new Set(i ? row.builds[i-1].wrong.map(w=>w.model) : []);
      function add({name,g},ghost){
        const mat=ghost ? new THREE.MeshBasicMaterial({color:0x65ffe0,wireframe:true,transparent:true,opacity:.13,depthWrite:false}) :
          new THREE.MeshStandardMaterial({flatShading:true,side:THREE.DoubleSide,roughness:.68,metalness:.13});
        const mesh=new THREE.Mesh(g,mat);
        mesh.name=name;
        mesh.userData={ghost,diff:diff.has(name),worst:i && row.builds[i-1].wrong[0]?.model===name,tint:colors[parseInt(name.split('_')[1],10)%colors.length]};
        group.add(mesh);
      }
      objects[i].forEach(m=>add(m,false));
      if(i && objects[i].length)objects[0].forEach(m=>add(m,true));
    }
    inspect();
  }else for(let i=0;i<4;i++)$('stage'+i).innerHTML=img(row,i);
  document.body.dataset.ready=row.id;
}
document.querySelectorAll('.case').forEach((el,i)=>{
  el.onclick=()=>show(i);
  const b=document.createElement('button'); b.textContent=rows[i].id;b.onclick=()=>show(i);$('tabs').append(b);
});
$('part').onchange=()=>inspect();
$('ghost').onclick=e=>{overlay=!overlay;e.target.setAttribute('aria-pressed',overlay);inspect(false);};
$('color').onclick=e=>{highlight={worst:'all',all:'off',off:'worst'}[highlight];
  e.target.textContent={worst:'Highlight · Largest gap',all:'Highlight · All gaps over 0.1 mm',off:'Highlight · Off'}[highlight];
  e.target.setAttribute('aria-pressed',highlight!=='off');inspect(false);};
$('reset').onclick=()=>{$('part').value='';inspect();};
$('back').onclick=()=>{$('review').hidden=true;$('overview').hidden=false;window.scrollTo(0,0);};
window.addEventListener('resize',paint);
