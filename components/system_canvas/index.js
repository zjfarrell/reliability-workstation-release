export default function({data,parentElement,setTriggerValue}) {
  const drawing=parentElement.querySelector('.drawing');
  const previous=drawing.querySelector('svg')?.getAttribute('viewBox');
  const previousOriginal=drawing.dataset.original;
  drawing.innerHTML=data.svg; // SVG is generated and escaped by our Python renderer.
  const svg=drawing.querySelector('svg'), original=svg.getAttribute('viewBox');
  let view=(previousOriginal===original && previous ? previous : original).split(' ').map(Number), start=null;
  drawing.dataset.original=original;
  function apply(){svg.setAttribute('viewBox',view.join(' '));}
  apply();
  function zoom(scale){const [x,y,w,h]=view;view=[x+w*(1-scale)/2,y+h*(1-scale)/2,w*scale,h*scale];apply();}
  parentElement.querySelector('.zoom-in').onclick=()=>zoom(.8);
  parentElement.querySelector('.zoom-out').onclick=()=>zoom(1.25);
  parentElement.querySelector('.fit').onclick=()=>{view=original.split(' ').map(Number);apply();};
  svg.querySelectorAll('[data-node]').forEach(node=>{
    node.onclick=()=>setTriggerValue('select',node.dataset.node);
    node.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();setTriggerValue('select',node.dataset.node);}};
  });
  svg.onpointerdown=e=>{if(e.target.closest('[data-node]'))return;start=[e.clientX,e.clientY,...view];svg.setPointerCapture(e.pointerId);};
  svg.onpointermove=e=>{if(!start)return;const r=svg.getBoundingClientRect();view=[start[2]-(e.clientX-start[0])*start[4]/r.width,start[3]-(e.clientY-start[1])*start[5]/r.height,start[4],start[5]];apply();};
  svg.onpointerup=()=>{start=null;};svg.onpointercancel=()=>{start=null;};
}
