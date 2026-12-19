import * as THREE from 'three';
import {unpack} from './mesh.js';

const $ = id => document.getElementById(id);
const rows = JSON.parse($('rows').textContent);
const build = rows[0].part != null;
const score = n => (100*n).toFixed(1);
const label = id => id.replace('part_', 'Part ');
const time = t => Math.floor(Math.round(t)/60)+'m '+String(Math.round(t)%60).padStart(2,'0')+'s';
const button = (text, click) => {
  const b = document.createElement('button');
  b.textContent = text;
  b.onclick = click;
  return b;
};
$('title').textContent = build ? 'Can Outpace model the missing parts and assemble them?' : 'Can Outpace place supplied parts from a drawing?';
$('context').textContent = build
  ? 'Each run started with drawings, a parts list and some supplied components. The score combines the average for parts drawn from scratch with the assembly score. Select a part below to compare its shape.'
  : 'Each run started with a drawing, a parts list and loose components. Scores measure the assembled result out of 100.';
let epoch=0, current, overlay=false, drag, theta, phi, size, zoom;
const focus = new THREE.Vector3();
function makeView(i) {
  const host = $('stage'+i), scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera();
  const renderer = new THREE.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:true});
  renderer.setPixelRatio(Math.min(devicePixelRatio,2));
  host.append(renderer.domElement);
  const parts = new THREE.Group();
  scene.add(parts,camera,new THREE.HemisphereLight(0xffffff,0xd4e3ef,.92));
  for (const [x,y,z,k] of [[-3,5,4,2.5],[4,1,2,.65],[-2,-4,-4,1.1]]) {
    const light = new THREE.DirectionalLight(0xffffff,k);
    light.position.set(x,y,z);
    camera.add(light);
  }
  host.onpointerdown=e=>{
    host.setPointerCapture(e.pointerId);
    drag=[e.clientX,e.clientY];
  };
  host.onpointermove=e=>{
    if (!drag) return;
    theta-=(e.clientX-drag[0])*.009;
    phi+=(e.clientY-drag[1])*.009;
    drag=[e.clientX,e.clientY];
    paint();
  };
  host.onlostpointercapture=host.onpointerup=()=>drag=null;
  host.onwheel=e=>{
    e.preventDefault();
    zoom=THREE.MathUtils.clamp(zoom*Math.exp(-.002*e.deltaY),.3,35);
    paint();
  };
  return {host,scene,camera,renderer,parts};
}
function paint() {
  if (!size) return;
  for (const {host,scene,camera,renderer} of views) {
    const w=host.clientWidth,h=host.clientHeight;
    if (!w || !h) continue;
    const r=size*.52/zoom;
    const x=r*Math.max(1,w/h),y=r*Math.max(1,h/w);
    Object.assign(camera,{left:-x,right:x,top:y,bottom:-y,near:.01,far:size*12});
    camera.position.set(Math.sin(theta)*Math.cos(phi),-Math.cos(theta)*Math.cos(phi),Math.sin(phi))
      .multiplyScalar(4*size).add(focus);
    camera.up.set(-Math.sin(theta)*Math.sin(phi),Math.cos(theta)*Math.sin(phi),Math.cos(phi));
    camera.lookAt(focus);
    camera.updateProjectionMatrix();
    renderer.setSize(w,h,false);
    renderer.render(scene,camera);
  }
}
function inspect(reset=true) {
  const id=$('parts').value, box=new THREE.Box3();
  for(const {parts} of views) {
    for(const ob of parts.children) {
      ob.visible=(!id || ob.name===id) && (!ob.userData.overlay || overlay);
      if(ob.isMesh && ob.visible) box.expandByObject(ob);
    }
  }
  if(reset){
    box.getCenter(focus);
    size=Math.max(1,box.getSize(new THREE.Vector3()).length());
    theta=.66; phi=.48; zoom=1.1;
  }
  for(const b of $('pieces').querySelectorAll('button')) b.setAttribute('aria-pressed',b.value===id);
  const offset=current.pair[1].offsets.find(p=>!id||p.ref.split('_i')[0]===id);
  const n=x=>x.meshes.map(list=>list.filter(o=>o.name.split('_i')[0]===id).length);
  $('status').textContent=(id ? label(id)+' · Reference / built count '+n(current).join(' / ')+' · ' : '')+
    (offset ? 'Largest matched center offset '+offset.mm.toFixed(2)+' mm ('+label(offset.ref.split('_i')[0])+')' : 'No matched centers');
  paint();
}
function layer(view,objects,index,ghost) {
  for(const {name,g} of objects) {
    const id=name.split('_i')[0], variation=((+id.slice(5)*7)%5-2)*.046;
    const base=new THREE.Color(index ? 0x56cbbb : 0xb3c7d4).offsetHSL(0,0,variation);
    const ob=ghost ? new THREE.LineSegments(new THREE.EdgesGeometry(g,29),
      new THREE.LineBasicMaterial({color:0xffb04b,transparent:true,opacity:.72,depthTest:false})) :
      new THREE.Mesh(g,new THREE.MeshStandardMaterial({color:base,flatShading:true,
        roughness:.78,metalness:.16,side:THREE.DoubleSide}));
    ob.name=id;ob.userData.overlay=ghost;
    ob.renderOrder=ghost?2:1;
    view.parts.add(ob);
  }
}
async function choose(i) {
  const version=++epoch;
  document.body.dataset.ready='';
  const row=rows[i];
  $('status').textContent='Loading both models…';
  for(const [j,b] of [...$('cases').children].entries()) b.setAttribute('aria-pressed',i===j);
  for(const [j,g] of row.pair.entries()){
    $('link'+j).href=row.links[j];
    $('stats'+j).textContent=g.instances+' instances · '+(g.valid?'Valid solids':'Check geometry')+' · '+
      (g.overlaps ? g.overlaps.length+' intersecting pairs' : 'Intersections unknown');
  }
  $('drawing').href=row.drawing;
  const made=Object.entries(row.made).sort((a,b)=>a[1]-b[1]);
  $('details').textContent=(build?made.length+' part types modeled · Parts '+score(row.part)+' × assembly '+score(row.asm)+' ÷ 100 · ':'')+
    row.calls+' calls · '+row.builds+' build attempts · '+time(row.seconds)+(row.timeout?' · Budget reached':'');
  $('pieces').replaceChildren();
  if(build) {
    const title=document.createElement('b');title.textContent='Modeled parts / 100';
    $('pieces').append(title);
    for(const [id,s] of made) {
      const b=button(label(id)+' · '+score(s),()=>{$('parts').value=$('parts').value===id?'':id;inspect()});
      b.value=id;$('pieces').append(b);
    }
  }
  $('parts').replaceChildren(new Option('Whole assembly',''));
  for(const id of [...new Set(row.meshes.flat().map(o=>o.name.split('_i')[0]))].sort())
    $('parts').add(new Option(label(id)+(id in row.made?' · modeled':' · supplied'),id));
  const [a,b]=await Promise.all(row.meshes.map(arr=>Promise.all(arr.map(unpack))));
  if(version!==epoch)return;
  current=row;
  for(const {parts} of views) {
    for(const ob of parts.children){ob.geometry.dispose();ob.material.dispose()}
    parts.clear();
  }
  layer(views[0],a,0,false); layer(views[1],b,1,false); layer(views[1],a,0,true);
  inspect();
  document.body.dataset.ready=String(i);
}
for (const [i,row] of rows.entries()) {
  const b=button('',()=>choose(i));
  const title=document.createElement('b'), stats=document.createElement('span');
  title.textContent=row.label;
  stats.textContent=score(row.score)+' / 100 · '+row.pair[0].instances+' components · '+time(row.seconds);
  b.append(title,stats);
  $('cases').append(b);
}
$('parts').onchange=()=>inspect();
$('home').onclick=()=>{$('parts').value='';inspect()};
$('overlay').onclick=()=>{
  overlay=!overlay;
  $('overlay').setAttribute('aria-pressed',overlay);
  inspect(false);
};
let views;
try {
  views=[makeView(0),makeView(1)];
  window.addEventListener('resize',paint);
  choose(0).catch(e=>{$('status').textContent=e.message});
} catch {
  $('status').textContent='This viewer requires WebGL 2. Open in a desktop browser with graphics acceleration.';
}
