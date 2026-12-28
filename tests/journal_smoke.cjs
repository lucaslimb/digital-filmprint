const fs=require('fs'),vm=require('vm');
const html=fs.readFileSync(process.argv[2]||'output/report.html','utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)?.[1];
if(!script)throw Error('Report script missing');
class Node {
 constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.style={};this.dataset={};this.className='';this.classList={add:()=>{},remove:()=>{},toggle:()=>{}}}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(...nodes){this.children=nodes}
 setAttribute(k,v){this[k]=v}
 cloneNode(){return new Node(this.tagName)}
 querySelector(sel){return this.querySelectorAll(sel)[0]||null}
 querySelectorAll(sel){let out=[];for(const n of this.children){if(!(n instanceof Node))continue;if(sel.startsWith('.')&&n.className.split(' ').includes(sel.slice(1))||sel==='[data-country]'&&n.dataset.country||sel==='[data-director]'&&n.dataset.director)out.push(n);out.push(...n.querySelectorAll(sel))}return out}
 click(){if(this.onclick)this.onclick({detail:1})}
 getContext(){return new Proxy({}, {get:(o,k)=>k==='createRadialGradient'?()=>({addColorStop(){}}):()=>{},set:()=>true})}
 getBoundingClientRect(){return {top:0,left:0,width:420,height:420}}
}
const roots=Object.fromEntries(['slides','periods','chapters','brand','backTop'].map(x=>[x,new Node('div')]));
const find=(n,id)=>n.id===id?n:n.children.filter(c=>c instanceof Node).map(c=>find(c,id)).find(Boolean);
const document={createElement:t=>new Node(t),createElementNS:(_,t)=>new Node(t),createTextNode:t=>t,getElementById:id=>roots[id]||find(roots.slides,id),addEventListener(){}};
const window={scrollY:0,innerHeight:800,addEventListener(){}};
const exercise = `
for (const [id, option] of [['countries','coproduction'],['rewatches','rw-delay'],['tags','tag-pairs']]) {
 const i=DATA.groups.findIndex(g=>g.id===id);
 state[i].option=option; renderChapter(i);
}
{
 const i=DATA.groups.findIndex(g=>g.id==='viewing-extra');
 state[i].viewingDisplay='popularity'; renderChapter(i);
}
`;
vm.runInNewContext(script+exercise,{document,window,matchMedia:()=>({matches:true}),requestAnimationFrame:()=>{},URL,console});
console.log('Startup OK:',roots.slides.children.length,'top-level slides,',roots.periods.children.length,'period buttons');

if(roots.periods.children.length>1){roots.periods.children[1].onclick();console.log('Year filter OK')}
