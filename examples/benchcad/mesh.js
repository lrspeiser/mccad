import * as THREE from 'three';
export async function unpack(obj){
 const bytes=Uint8Array.from(atob(obj.mesh),x=>x.charCodeAt(0));
 const buf=await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
 const [n,m]=new Uint32Array(buf,0,2),g=new THREE.BufferGeometry();
 g.setAttribute('position',new THREE.BufferAttribute(new Float32Array(buf,8,n*3),3));
 g.setIndex(new THREE.BufferAttribute(new Uint32Array(buf,8+n*12,m),1));g.computeBoundingSphere();
 return {name:obj.name,g};
}
