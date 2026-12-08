/* Progressive quotient graph of the complete validated URL snapshot.
 * This is a separate served view: no mutation of the page graph or route mode. */
const HG_CHILDREN=16,HG_VISIBLE=160,HG_EDGES=650;
function hgTree(snapshot){
 const index=new Map(),root={key:"root",label:"Web",path:"",children:[],parent:null,pages:0,page:null};
 index.set(root.key,root);
 const make=(key,label,path,parent,page=null)=>{
  const n={key,label,path,parent,page,children:[],pages:0};
  parent.children.push(n);index.set(key,n);return n;
 };
 for(const page of snapshot.nodes){
  const parts=hierarchyParts(page.url);
  let parent=root;
  for(let i=0;i<parts.length;i++){
   const path=parts.slice(0,i+1),key="path:"+JSON.stringify(path);
   parent=index.get(key)||make(key,parts[i],path.join("/"),parent);
  }
  make("page:"+page.id,page.title||page.url,page.url,parent,page);
 }
 // Collapse trivial URL branches into their one exact page. Keep exact page
 // identities distinct when a route has descendants or URL variants.
 const raw=[...index.values()];
 for(let i=raw.length-1;i>=0;i--){
  const n=raw[i];if(n===root)continue;
  if(!n.page&&n.children.length===1&&n.children[0].key.startsWith("page:")){
   const leaf=n.children[0];n.page=leaf.page;n.children=[];index.delete(leaf.key);
  }
  n.pages=n.page?1:n.children.reduce((sum,c)=>sum+c.pages,0);
 }
 root.pages=root.children.reduce((sum,c)=>sum+c.pages,0);
 // Every child is reachable even when a route has thousands of direct
 // children. Batches are explicitly marked as display groups, not URL paths.
 function batches(parent,children){
  if(children.length<=HG_CHILDREN){for(const c of children)c.parent=parent;return children;}
  const ranked=children.slice().sort((a,b)=>b.pages-a.pages||a.path.localeCompare(b.path));
  const leading=ranked.slice(0,8),tail=ranked.slice(8).sort((a,b)=>a.path.localeCompare(b.path));
  const size=Math.ceil(tail.length/8),out=leading.slice();
  for(let i=0;i<tail.length;i+=size){
   const items=tail.slice(i,i+size),key="batch:"+parent.key+":"+i;
   const node={key,label:"Más zonas "+(i+1)+"–"+(i+items.length),path:parent.path,
    parent,page:null,children:[],pages:items.reduce((sum,c)=>sum+c.pages,0),batch:true};
   index.set(key,node);node.children=batches(node,items);out.push(node);
  }
  for(const c of out)c.parent=parent;
  return out;
 }
 for(const n of raw){
  if(!index.has(n.key)||n.page)continue;
  n.children=batches(n,n.children.slice().sort((a,b)=>b.pages-a.pages||a.path.localeCompare(b.path)));
 }
 return {root,index};
}
function hgProject(snapshot,tree,expanded,includes,excludes){
 const counts=new Map(),order=[],stack=[[tree.root,includes.size===0,false]];
 while(stack.length){
  const [n,allowed,blocked]=stack.pop();
  const off=blocked||excludes.has(n.key),on=allowed||includes.has(n.key);
  order.push(n);
  if(n.page)counts.set(n.key,on&&!off?1:0);
  else for(const child of n.children)stack.push([child,on,off]);
 }
 for(let i=order.length-1;i>=0;i--){
  const n=order[i];if(!n.page)counts.set(n.key,n.children.reduce((sum,c)=>sum+counts.get(c.key),0));
 }
 const frontier=[],assignment=new Map(),groups=new Map();
 function admit(n,owner=null){
  if(!counts.get(n.key))return;
  if(!owner){
   if(!n.page&&(n===tree.root||expanded.has(n.key))){
    for(const c of n.children)admit(c);
    return;
   }
   owner={key:n.key,node:n,pages:counts.get(n.key),internal:0,incoming:0,outgoing:0};
   groups.set(n.key,owner);frontier.push(owner);
  }
  if(n.page)assignment.set(n.page.id,owner);
  else{
   // Avoid deep recursive walks through collapsed URL paths.
   const todo=n.children.slice();
   while(todo.length){const c=todo.pop();if(!counts.get(c.key))continue;
    if(c.page)assignment.set(c.page.id,owner);else for(const ch of c.children)todo.push(ch);
   }
  }
 }
 admit(tree.root);
 if(frontier.length>HG_VISIBLE)return {overflow:true,frontier,counts};
 const pairs=new Map();let total=0,occurrences=0;
 for(const e of snapshot.edges){
  const a=assignment.get(e.source),b=assignment.get(e.target);
  if(!a||!b)continue;
  total++;occurrences+=e.count;
  if(a===b){a.internal++;continue;}
  a.outgoing++;b.incoming++;
  const key=JSON.stringify([a.key,b.key]);let edge=pairs.get(key);
  if(!edge){edge={source:a.key,target:b.key,count:0,occurrences:0};pairs.set(key,edge);}
  edge.count++;edge.occurrences+=e.count;
 }
 const edges=[...pairs.values()].sort((a,b)=>b.count-a.count||a.source.localeCompare(b.source)||a.target.localeCompare(b.target));
 return {frontier,counts,groups,edges,pages:assignment.size,total,occurrences,internal:frontier.reduce((sum,g)=>sum+g.internal,0)};
}
function hgLayout(tree,projection,expanded){
 // Aggregate the undirected placement affinity at the lowest common
 // ancestor of the two visible endpoints. This changes placement only;
 // the actual graph edges remain directed and exactly counted.
 const ancestors=new Map(),affinity=new Map();
 for(const group of projection.frontier){
  const chain=[];for(let n=group.node;n;n=n.parent)chain.push(n.key);
  ancestors.set(group.key,chain.reverse());
 }
 const pair=(a,b)=>JSON.stringify(a<b?[a,b]:[b,a]);
 for(const edge of projection.edges){
  const a=ancestors.get(edge.source),b=ancestors.get(edge.target);
  let i=0;while(i<a.length&&i<b.length&&a[i]===b[i])i++;
  if(i>=a.length||i>=b.length)continue;
  const key=pair(a[i],b[i]);affinity.set(key,(affinity.get(key)||0)+edge.count);
 }
 // Pack bounded sibling circles in deterministic radial islands. A branch
 // expands in its own enclosing circle, rather than a global force solve.
 function pack(items){
  const placed=[];
  for(const item of items){
   let x=0,y=0;
   if(placed.length){
    let found=false;
    // Try tangencies around already placed islands; choose the valid
    // position nearest the origin. A rightmost fallback is always disjoint.
    let best=Infinity;
    const related=placed.map(p=>[p,Math.log1p(affinity.get(pair(item.node.key,p.node.key))||0)]).filter(([,w])=>w>0);
    const totalWeight=related.reduce((sum,[,w])=>sum+w,0);
    for(const anchor of placed)for(let i=0;i<32;i++){
     const a=i*2*Math.PI/32+.18,d=anchor.r+item.r+25;
     const px=anchor.x+d*Math.cos(a),py=anchor.y+d*Math.sin(a);
     // Keep a compact island while preferring close strongly linked siblings.
     const score=Math.hypot(px,py)+.7*(totalWeight?related.reduce((sum,[p,w])=>sum+w*Math.hypot(px-p.x,py-p.y),0)/totalWeight:0);
     if(score<best&&placed.every(p=>Math.hypot(px-p.x,py-p.y)>=p.r+item.r+24)){
      x=px;y=py;best=score;found=true;
     }
    }
    if(!found){x=Math.max(...placed.map(p=>p.x+p.r))+item.r+25;y=0;}
   }
   placed.push({...item,x,y});
  }
  return placed;
 }
 function subtree(n){
  if(!projection.counts.get(n.key))return null;
  if(projection.groups.has(n.key))return {node:n,r:82,children:[]};
  const children=pack(n.children.map(subtree).filter(Boolean));
  return {node:n,children,r:Math.max(100,...children.map(c=>Math.hypot(c.x,c.y)+c.r))+38};
 }
 const layout=subtree(tree.root),points=new Map(),halos=[];
 if(!layout)return {points,halos,bounds:[-200,-120,400,240]};
 function walk(item,x,y){
  const n=item.node;
  if(projection.groups.has(n.key)){points.set(n.key,{x,y,r:28+Math.min(14,Math.log2(projection.groups.get(n.key).pages+1)*2)});return;}
  if(n!==tree.root&&!(n.parent===tree.root&&tree.root.children.length===1))halos.push({node:n,x,y,r:item.r});
  for(const c of item.children)walk(c,x+c.x,y+c.y);
 }
 walk(layout,0,0);
 const box=[...halos,...points.values()].map(p=>({...p,r:Math.max(p.r,82)}));
 const minX=Math.min(...box.map(p=>p.x-p.r))-32,maxX=Math.max(...box.map(p=>p.x+p.r))+32;
 const minY=Math.min(...box.map(p=>p.y-p.r))-32,maxY=Math.max(...box.map(p=>p.y+p.r))+32;
 return {points,halos,bounds:[minX,minY,Math.max(240,maxX-minX),Math.max(200,maxY-minY)]};
}
(function(){
 const mode="hierarchical-map",panel=text("section",null,"panel analysis-panel hg-panel");
 panel.id="analysis-"+mode;panel.hidden=true;
 const nav=text("button","Grafo jerárquico");nav.type="button";nav.dataset.view=mode;nav.setAttribute("aria-pressed","false");
 document.querySelector('[data-view="explore"]').after(nav);$("analysis").prepend(panel);
 const button=(label,fn)=>{const b=text("button",label);b.type="button";b.addEventListener("click",fn);return b;};
 const heading=text("div",null,"analysis-heading"),intro=text("div");
 intro.append(text("h2","Grafo jerárquico de enlaces"),text("p","Cada nodo representa una página o una rama completa. Pulsa una rama para desplegarla; pulsa su contorno o Contraer para cerrarla.","muted"));
 heading.append(intro);panel.append(heading);
 const controls=text("div",null,"analysis-controls"),notice=text("p",null,"notice");
 notice.setAttribute("role","status");
 const search=text("input");search.type="search";search.placeholder="Buscar zona por ruta o título";search.setAttribute("aria-label","Buscar zona");
 const scopeSelect=text("select");scopeSelect.setAttribute("aria-label","Zona encontrada");
 const scopeChips=text("div",null,"hg-chips");
 const level=text("select");level.setAttribute("aria-label","Nivel de enlaces");
 for(const [v,label] of [["1","Todos los pesos"],["2","2 o más enlaces"],["5","5 o más enlaces"],["10","10 o más enlaces"],["25","25 o más enlaces"]]){const o=text("option",label);o.value=v;level.append(o);}
 const levelLabel=text("label","Peso mínimo");levelLabel.append(level);
 const viewport=text("div",null,"hg-viewport"),drawing=svg("svg",{role:"group","aria-label":"Grafo jerárquico interactivo",viewBox:"0 0 1000 800"});
 viewport.append(drawing);
 const detail=text("aside",null,"hg-detail"),detailTitle=text("h3","Detalle"),detailBody=text("div"),connectionList=text("div",null,"hg-connections");
 detail.append(detailTitle,detailBody,connectionList);
 const body=text("div",null,"hg-body");body.append(viewport,detail);
 const expandedBar=text("div",null,"hg-chips");
 let tree=null,source=null,expanded=new Set(),includes=new Set(),excludes=new Set(),projection=null,layout=null,zoom=1,active=null;
 let edgeViews=[],nodeViews=new Map(),moreLimit=30;
 function baseExpanded(){
  const out=new Set([tree.root.key]);
  if(tree.root.children.length===1&&!tree.root.children[0].page)out.add(tree.root.children[0].key);
  return out;
 }
 function scopeAncestors(){
  for(const key of includes){let n=tree.index.get(key)?.parent;while(n){expanded.add(n.key);n=n.parent;}}
 }
 function change(mutator){
  const previous=[new Set(expanded),new Set(includes),new Set(excludes)];
  mutator();
  const next=hgProject(source,tree,expanded,includes,excludes);
  if(next.overflow){
   [expanded,includes,excludes]=previous;
   notice.textContent="Este despliegue supera "+HG_VISIBLE+" nodos visibles. Contrae otra rama o acota el filtro.";
   return;
  }
  projection=next;active=null;render();
 }
 function collapse(n){
  change(()=>{
   const stack=[n];while(stack.length){const x=stack.pop();expanded.delete(x.key);for(const c of x.children)stack.push(c);}
  });
 }
 function scope(n,action){
  if(!n)return;
  change(()=>{
   if(action==="only"){includes.clear();excludes.clear();expanded=baseExpanded();includes.add(n.key);}
   else if(action==="add"){
    // With no inclusion filter, all zones are already included; adding
    // restores exclusions rather than unexpectedly restricting the view.
    if(includes.size){
     let covered=false;for(let p=n;p;p=p.parent)if(includes.has(p.key))covered=true;
     if(!covered)includes.add(n.key);
    }
    const todo=[n];while(todo.length){const x=todo.pop();excludes.delete(x.key);
     if(x!==n)includes.delete(x.key);for(const child of x.children)todo.push(child);}
    for(let p=n.parent;p;p=p.parent)excludes.delete(p.key);
   }
   else{excludes.add(n.key);}
   if(action!=="hide")scopeAncestors();
  });
 }
 const scopeButton=(label,action)=>button(label,()=>scope(tree?.index.get(scopeSelect.value),action));
 controls.append(search,scopeSelect,scopeButton("Mostrar solo","only"),scopeButton("Añadir zona","add"),scopeButton("Ocultar zona","hide"),
  button("Toda la web",()=>change(()=>{includes.clear();excludes.clear();expanded=baseExpanded();})),
  button("Contraer todo",()=>change(()=>{expanded=baseExpanded();})),levelLabel,
  button("Quitar foco",()=>{if(projection)showDetail(null);}),
  button("−",()=>setZoom(zoom/1.25)),button("+",()=>setZoom(zoom*1.25)),button("Ajustar",()=>setZoom(1)));
 panel.append(controls,scopeChips,expandedBar,notice,body);
 function setZoom(value,anchor=null){
  const old=zoom,x=anchor?.x??viewport.clientWidth/2,y=anchor?.y??viewport.clientHeight/2;
  const left=viewport.scrollLeft,top=viewport.scrollTop;
  zoom=Math.max(1,Math.min(8,value));drawing.style.width=(zoom*100)+"%";drawing.style.height=(zoom*100)+"%";
  viewport.scrollLeft=zoom===1?0:(left+x)*zoom/old-x;
  viewport.scrollTop=zoom===1?0:(top+y)*zoom/old-y;
 }
 viewport.addEventListener("wheel",event=>{
  if(!event.ctrlKey)return;event.preventDefault();
  const rect=viewport.getBoundingClientRect();
  setZoom(zoom*Math.exp(-event.deltaY*.002),{x:event.clientX-rect.left,y:event.clientY-rect.top});
 },{passive:false});
 drawing.addEventListener("click",event=>{if(event.target===drawing&&projection)showDetail(null);});
 let drag=null;
 drawing.addEventListener("pointerdown",event=>{
  if(event.button!==0||event.target.closest("[role=button]")&&event.target!==drawing)return;
  drag={id:event.pointerId,x:event.clientX,y:event.clientY,left:viewport.scrollLeft,top:viewport.scrollTop};
  drawing.setPointerCapture(event.pointerId);
 });
 drawing.addEventListener("pointermove",event=>{
  if(!drag||drag.id!==event.pointerId)return;
  viewport.scrollLeft=drag.left+drag.x-event.clientX;viewport.scrollTop=drag.top+drag.y-event.clientY;
 });
 for(const event of ["pointerup","pointercancel","lostpointercapture"])drawing.addEventListener(event,()=>{drag=null;});
 function searchZones(){
  const q=search.value.trim().toLocaleLowerCase(),old=scopeSelect.value;
  scopeSelect.replaceChildren();
  if(!tree)return;
  // Search exact route prefixes and page titles, independently of visibility.
  const list=[];
  for(const n of tree.index.values()){
   if(n===tree.root||n.batch)continue;
   if(q&&!(n.path+" "+n.label+" "+(n.page?.title||"")+" "+(n.page?.url||"")).toLocaleLowerCase().includes(q))continue;
   if(!q&&n.parent!==tree.root&&n.parent?.parent!==tree.root)continue;
   list.push(n);
  }
  list.sort((a,b)=>b.pages-a.pages||a.path.localeCompare(b.path));
  for(const n of list.slice(0,60)){const o=text("option",(n.page?.url||n.path)+" · "+n.pages+" URL");o.value=n.key;scopeSelect.append(o);}
  if([...scopeSelect.options].some(o=>o.value===old))scopeSelect.value=old;
  if(!scopeSelect.options.length){const o=text("option","Sin coincidencias");o.value="";scopeSelect.append(o);}
  scopeSelect.title=list.length>60?"60 de "+fmt(list.length)+" coincidencias. Especifica más la búsqueda.":fmt(list.length)+" coincidencias";
 }
 search.addEventListener("input",searchZones);
 level.addEventListener("change",()=>{if(projection)render();});
 function chip(label,fn){const b=button(label+" ×",fn);b.classList.add("hg-chip");return b;}
 function renderChips(){
  scopeChips.replaceChildren(text("strong",includes.size?"Zonas incluidas:":"Alcance: toda la web (salvo zonas ocultas)"));
  const name=n=>n.batch?n.path+" · "+n.label:(n.page?.url||n.path||n.label);
  for(const key of includes){const n=tree.index.get(key);scopeChips.append(chip(name(n),()=>change(()=>includes.delete(key))));}
  for(const key of excludes){const n=tree.index.get(key);scopeChips.append(chip("Oculta: "+name(n),()=>change(()=>excludes.delete(key))));}
  expandedBar.replaceChildren(text("strong","Ramas desplegadas:"));
  for(const key of expanded){const n=tree.index.get(key);if(!n||n===tree.root||!projection.counts.get(key)||n.parent===tree.root&&tree.root.children.length===1)continue;
   expandedBar.append(chip(n.batch?n.label:n.path,()=>collapse(n)));}
 }
 function showDetail(key){
  if(active!==key)moreLimit=30;
  active=key;detailBody.replaceChildren();connectionList.replaceChildren();
  for(const [k,el] of nodeViews)el.classList.toggle("hg-selected",k===key);
  for(const [edge,el] of edgeViews){
   const on=key&&(edge.source===key||edge.target===key);
   el.classList.toggle("hg-active",!!on);el.classList.toggle("hg-dim",!!key&&!on);
  }
  const group=projection.groups.get(key),n=tree.index.get(key);
  detailTitle.textContent=n?(n.batch?n.path+" · "+n.label:(n.page?.url||n.path)):"Detalle";
  if(!n){detailBody.append(text("p","Selecciona o enfoca un nodo para ver sus enlaces agregados.","muted"));return;}
  detailBody.append(text("p",fmt(projection.counts.get(key)||0)+" de "+fmt(n.pages)+" URL de la rama"));
  if(group){
   detailBody.append(text("p",fmt(group.incoming)+" entrantes · "+fmt(group.outgoing)+" salientes · "+fmt(group.internal)+" internos"));
  }
  const actions=text("div",null,"hg-actions");
  if(n.page){
   actions.append(externalPageLink(n.page.url,"Abrir URL"),button("Inspector de página",()=>{showAnalysis("explore");setViewerMode("map");choose(n.page.id,true);}));
  }else if(expanded.has(key)){actions.append(button("Contraer",()=>collapse(n)));}
  else actions.append(button("Desplegar",()=>change(()=>expanded.add(key))));
  actions.append(button("Mostrar solo",()=>scope(n,"only")),button("Añadir zona",()=>scope(n,"add")),button("Ocultar",()=>scope(n,"hide")));detailBody.append(actions);
  if(!group)return;
  const links=projection.edges.filter(e=>e.source===key||e.target===key);
  connectionList.append(text("h4","Conexiones entre nodos ("+links.length+")"));
  function appendRows(){
   connectionList.replaceChildren(text("h4","Conexiones entre nodos ("+links.length+")"));
   for(const e of links.slice(0,moreLimit)){
    const other=e.source===key?e.target:e.source,target=tree.index.get(other);
    const row=button((e.source===key?"→ ":"← ")+(target.batch?target.label:target.path)+" · "+fmt(e.count),()=>showDetail(other));
    row.title=fmt(e.count)+" pares de URL dirigidos · "+fmt(e.occurrences)+" apariciones";
    connectionList.append(row);
   }
   if(links.length>moreLimit)connectionList.append(button("Mostrar más",()=>{moreLimit+=30;appendRows();}));
  }
  appendRows();
 }
 function bindNode(el,n,action){
  el.setAttribute("tabindex","0");el.setAttribute("role","button");el.setAttribute("aria-label",(n.batch?n.label:(n.page?.url||n.path))+" · "+n.pages+" URL"+(n.page?"":" · "+(expanded.has(n.key)?"Contraer":"Desplegar")));
  if(!n.page)el.setAttribute("aria-expanded",String(expanded.has(n.key)));
  el.addEventListener("pointerenter",()=>{if(active!==n.key){moreLimit=30;showDetail(n.key);}});
  el.addEventListener("focus",()=>{if(active!==n.key){moreLimit=30;showDetail(n.key);}});
  el.addEventListener("click",action);
  el.addEventListener("keydown",event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();action();}});
 }
 function render(){
  renderChips();layout=hgLayout(tree,projection,expanded);
  drawing.setAttribute("viewBox",layout.bounds.join(" "));drawing.replaceChildren();nodeViews=new Map();edgeViews=[];
  const defs=svg("defs"),marker=svg("marker",{id:"hg-arrow",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:5,markerHeight:5,orient:"auto-start-reverse"});
  marker.append(svg("path",{d:"M0 0L10 5L0 10Z",fill:"currentColor",opacity:.5}));defs.append(marker);drawing.append(defs);
  const halos=svg("g"),edges=svg("g"),nodes=svg("g");drawing.append(halos,edges,nodes);
  const eligible=projection.edges.filter(e=>e.count>=Number(level.value));
  const shown=eligible.slice(0,HG_EDGES),maximum=Math.max(1,shown[0]?.count||1);
  const reciprocal=new Set(shown.map(e=>JSON.stringify([e.source,e.target])));
  // Use one stable color per top-level URL branch; nested islands retain it.
  function color(n){
   let p=n;
   const singleHost=tree.root.children.length===1&&!tree.root.children[0].page;
   while(p.parent&&p.parent!==tree.root&&!(singleHost&&p.parent===tree.root.children[0]))p=p.parent;
   return GROUP_COLORS[Math.floor(hash(p.key)*GROUP_COLORS.length)%GROUP_COLORS.length];
  }
  for(const h of layout.halos){
   const el=svg("g",{class:"hg-halo"});
   const ring=svg("circle",{cx:h.x,cy:h.y,r:h.r});el.style.setProperty("--hg-branch-color",color(h.node));
   el.append(ring,svg("rect",{x:h.x-78,y:h.y-h.r-10,width:156,height:26,rx:13,class:"hg-halo-label-bg"}));
   const label=svg("text",{x:h.x,y:h.y-h.r+8,"text-anchor":"middle",class:"hg-halo-label"});label.textContent="− "+h.node.label.slice(0,13)+" · "+fmt(projection.counts.get(h.node.key));el.append(label);
   // Only the label is interactive; the filled enclosure must not intercept
   // clicks on edges or sibling nodes.
   const hit=svg("rect",{x:h.x-80,y:h.y-h.r-12,width:160,height:30,rx:14,class:"hg-halo-hit"});
   bindNode(hit,h.node,()=>collapse(h.node));el.append(hit);halos.append(el);
  }
  for(const e of shown){
   const a=layout.points.get(e.source),b=layout.points.get(e.target),dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy);
   if(!d)continue;
   const ux=dx/d,uy=dy/d,bend=reciprocal.has(JSON.stringify([e.target,e.source]))?Math.min(34,d*.15):0;
   const x1=a.x+ux*(a.r+3),y1=a.y+uy*(a.r+3),x2=b.x-ux*(b.r+6),y2=b.y-uy*(b.r+6);
   const cx=(x1+x2)/2-uy*bend,cy=(y1+y2)/2+ux*bend;
   const w=Math.log1p(e.count)/Math.log1p(maximum);
   const el=svg("path",{d:"M"+x1+" "+y1+" Q"+cx+" "+cy+" "+x2+" "+y2,class:"hg-edge","stroke-width":.6+3*w,"stroke-opacity":.08+.55*w,"marker-end":"url(#hg-arrow)"});
   const title=svg("title");title.textContent=tree.index.get(e.source).path+" → "+tree.index.get(e.target).path+" · "+e.count+" enlaces";el.append(title);edges.append(el);edgeViews.push([e,el]);
  }
  for(const g of projection.frontier){
   const n=g.node,p=layout.points.get(n.key),el=svg("g",{class:"hg-node"+(n.page?" hg-page":" hg-branch"),transform:"translate("+p.x+" "+p.y+")","data-hg-key":n.key});
   const top=svg("circle",{r:p.r}),count=svg("text",{y:5,"text-anchor":"middle",class:"hg-count"});
   el.style.setProperty("--hg-branch-color",color(n));
   count.textContent=n.page?"1":fmt(g.pages);el.append(top,count);
   const tag=svg("text",{y:p.r+17,"text-anchor":"middle",class:"hg-label"});
   tag.textContent=(n.page?"": "+ ")+n.label.slice(0,23)+(n.label.length>23?"…":"");el.append(tag);
   const title=svg("title");title.textContent=n.path+" · "+g.pages+" URL · "+g.internal+" enlaces dentro";el.append(title);
   bindNode(el,n,()=>{if(n.page){showDetail(n.key);}else change(()=>expanded.add(n.key));});
   nodes.append(el);nodeViews.set(n.key,el);
  }
  notice.textContent=fmt(projection.pages)+"/"+fmt(source.nodes.length)+" URL representadas · "+fmt(projection.frontier.length)+" nodos agregados · "+fmt(projection.total)+" enlaces de URL ("+fmt(projection.internal)+" dentro de los nodos) · "+fmt(shown.length)+"/"+fmt(projection.edges.length)+" conexiones entre nodos dibujadas"+(shown.length<projection.edges.length?" · Las restantes siguen en el detalle.":"");
  setZoom(zoom);showDetail(active&&tree.index.has(active)?active:null);
 }
 function refresh(){
  if(!graph)return;
  if(source!==graph){
   source=graph;tree=hgTree(graph);includes=new Set();excludes=new Set();expanded=baseExpanded();active=null;zoom=1;search.value="";searchZones();
  }
  projection=hgProject(source,tree,expanded,includes,excludes);render();
 }
 const previousAnalysis=showAnalysis,previousRender=renderAnalysis;
 showAnalysis=function(name){
  panel.hidden=name!==mode;previousAnalysis(name);
  if(name===mode)nav.setAttribute("aria-pressed","true");
 };
 renderAnalysis=function(){previousRender();if(analystView===mode)refresh();};
 nav.addEventListener("click",()=>showAnalysis(mode));
})();
