/* Progressive quotient graph of the complete validated URL snapshot.
 * This is a separate served view: no mutation of the page graph or route mode. */
const HG_VISIBLE=6000,HG_EDGES=10000;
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
  // Root URL and its query variants have a real common pathname, not
  // an invented alphabetical collection of unrelated routes.
  if(parts.length===1){
   const key="home:"+parts[0];
   parent=index.get(key)||make(key,"Inicio",parts[0]+"/",parent);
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
 // Preserve every actual child; never batch unrelated URL branches.
 for(const n of index.values())n.children.sort((a,b)=>b.pages-a.pages||a.path.localeCompare(b.path));
 return {root,index};
}
function hgProject(snapshot,tree,expanded,includes,excludes,allowedIds=null,limit=HG_VISIBLE){
 const counts=new Map(),order=[],stack=[[tree.root,includes.size===0,false]];
 while(stack.length){
  const [n,allowed,blocked]=stack.pop();
  const off=blocked||excludes.has(n.key),on=allowed||includes.has(n.key);
  order.push(n);
  if(n.page)counts.set(n.key,on&&!off&&(!allowedIds||allowedIds.has(n.page.id))?1:0);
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
 if(frontier.length>limit)return {overflow:true,frontier,counts};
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
 return {frontier,counts,groups,assignment,edges,pages:assignment.size,total,occurrences,internal:frontier.reduce((sum,g)=>sum+g.internal,0)};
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
  // Wide siblings use bounded-cost concentric rings. Radius decreases
  // monotonically across rings; chord spacing guarantees no overlap.
  if(items.length>24){
   const ordered=items.slice().sort((a,b)=>b.r-a.r||b.node.pages-a.node.pages||a.node.key.localeCompare(b.node.key));
   const first=ordered[0],placed=[{...first,x:0,y:0}];let outer=first.r,i=1,ring=0;
   while(i<ordered.length){
    const r=ordered[i].r,step=2*r+24,d=outer+r+24;
    const capacity=Math.max(1,Math.floor(Math.PI/Math.asin(Math.min(1,step/(2*d)))));
    const count=Math.min(capacity,ordered.length-i);
    for(let j=0;j<count;j++){
     const a=2*Math.PI*j/count+ring*.618;
     placed.push({...ordered[i+j],x:d*Math.cos(a),y:d*Math.sin(a)});
    }
    i+=count;outer=d+r;ring++;
   }
   return placed;
  }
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
  if(projection.groups.has(n.key))return {node:n,r:n.page?62:86,children:[]};
  const children=pack(n.children.map(subtree).filter(Boolean));
  return {node:n,children,r:Math.max(100,...children.map(c=>Math.hypot(c.x,c.y)+c.r))+38};
 }
 const layout=subtree(tree.root),points=new Map(),halos=[];
 if(!layout)return {points,halos,bounds:[-200,-120,400,240]};
 function walk(item,x,y){
  const n=item.node;
  if(projection.groups.has(n.key)){points.set(n.key,{x,y,r:n.page?16:25+Math.min(24,Math.log2(projection.groups.get(n.key).pages+1)*2.5)});return;}
  if(n!==tree.root&&!(n.parent===tree.root&&tree.root.children.length===1))halos.push({node:n,x,y,r:item.r});
  for(const c of item.children)walk(c,x+c.x,y+c.y);
 }
 walk(layout,0,0);
 const box=[...halos,...points.values()].map(p=>({...p,r:Math.max(p.r,86)}));
 const minX=Math.min(...box.map(p=>p.x-p.r))-32,maxX=Math.max(...box.map(p=>p.x+p.r))+32;
 const minY=Math.min(...box.map(p=>p.y-p.r))-32,maxY=Math.max(...box.map(p=>p.y+p.r))+32;
 return {points,halos,bounds:[minX,minY,Math.max(240,maxX-minX),Math.max(200,maxY-minY)]};
}
(function(){
 const panel=text("section",null,"hg-panel");
 panel.id="analysis-hierarchical-map";panel.hidden=true;
 document.querySelector(".graph").append(panel);
 const button=(label,fn)=>{const b=text("button",label);b.type="button";b.addEventListener("click",fn);return b;};
 const intro=text("p","Pulsa una rama para desplegarla; pulsa su contorno para contraerla. Cada número indica las URL representadas.","muted");
 panel.append(intro);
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
 const detail=text("details",null,"hg-detail"),detailTitle=text("summary","Detalle"),detailBody=text("div"),connectionList=text("div",null,"hg-connections");
 detail.append(detailTitle,detailBody,connectionList);
 const body=text("div",null,"hg-body");body.append(viewport,detail);
 const expandedBar=text("div",null,"hg-chips");
 let tree=null,source=null,expanded=new Set(),includes=new Set(),excludes=new Set(),projection=null,layout=null,zoom=1,active=null;
 let edgeViews=new Map(),incident=new Map(),focusedEdges=[],edgeLayer=null,focusLayer=null,drawEdge=null,nodeViews=new Map(),moreLimit=30,allowedIds=null,nodeLimit=HG_VISIBLE,edgeLimit=HG_EDGES;
 const nodeBudget=text("select");nodeBudget.setAttribute("aria-label","Máximo de nodos visibles");
 for(const n of [600,1500,6000,20000]){const o=text("option",fmt(n)+" nodos");o.value=String(n);nodeBudget.append(o);}nodeBudget.value=String(HG_VISIBLE);
 const edgeBudget=text("select");edgeBudget.setAttribute("aria-label","Máximo de enlaces dibujados");
 for(const n of [650,2500,10000,30000]){const o=text("option",fmt(n)+" enlaces");o.value=String(n);edgeBudget.append(o);}edgeBudget.value=String(HG_EDGES);
 const nodeBudgetLabel=text("label","Nodos");nodeBudgetLabel.append(nodeBudget);
 const edgeBudgetLabel=text("label","Aristas");edgeBudgetLabel.append(edgeBudget);
 const hideFiles=text("input"),hideWP=text("input");hideFiles.type=hideWP.type="checkbox";
 const filesLabel=text("label","Descargas");filesLabel.prepend(hideFiles);
 const wpLabel=text("label","WP");wpLabel.prepend(hideWP);
 hideFiles.addEventListener("change",()=>{$("hide-downloads").checked=hideFiles.checked;$("hide-downloads").dispatchEvent(new Event("change"));});
 hideWP.addEventListener("change",()=>{$("hide-wp-content").checked=hideWP.checked;$("hide-wp-content").dispatchEvent(new Event("change"));});
 const project=()=>hgProject(source,tree,expanded,includes,excludes,allowedIds,nodeLimit);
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
  const next=project();
  if(next.overflow){
   [expanded,includes,excludes]=previous;
   notice.textContent="Este despliegue supera "+fmt(nodeLimit)+" nodos visibles. Aumenta el máximo, contrae otra rama o acota el filtro.";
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
  button("Desplegar nivel",()=>{if(projection)change(()=>{for(const g of projection.frontier)if(!g.node.page)expanded.add(g.key);});}),
  button("Desplegar todo",()=>{if(tree)change(()=>{for(const n of tree.index.values())if(!n.page)expanded.add(n.key);});}),
  button("Contraer todo",()=>change(()=>{expanded=baseExpanded();})),levelLabel,
  nodeBudgetLabel,edgeBudgetLabel,filesLabel,wpLabel,
  button("Quitar foco",()=>{if(projection)showDetail(null);}),
  button("−",()=>setZoom(zoom/1.25)),button("+",()=>setZoom(zoom*1.25)),button("Ajustar",()=>setZoom(1)));
 panel.append(controls,scopeChips,expandedBar,notice,body);
 nodeBudget.addEventListener("change",()=>{
  if(!projection)return;const previous=nodeLimit;nodeLimit=Number(nodeBudget.value);
  const next=project();if(next.overflow){nodeLimit=previous;nodeBudget.value=String(previous);notice.textContent="Contrae ramas antes de reducir el máximo.";return;}
  projection=next;render();
 });
 edgeBudget.addEventListener("change",()=>{edgeLimit=Number(edgeBudget.value);if(projection)render();});
 function setZoom(value,anchor=null){
  const old=zoom,x=anchor?.x??viewport.clientWidth/2,y=anchor?.y??viewport.clientHeight/2;
  const left=viewport.scrollLeft,top=viewport.scrollTop;
  zoom=Math.max(1,Math.min(32,value));drawing.style.width=(zoom*100)+"%";drawing.style.height=(zoom*100)+"%";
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
  const maxResults=q?500:list.length;
  for(const n of list.slice(0,maxResults)){const o=text("option",(n.page?.url||n.path)+" · "+n.pages+" URL");o.value=n.key;scopeSelect.append(o);}
  if([...scopeSelect.options].some(o=>o.value===old))scopeSelect.value=old;
  if(!scopeSelect.options.length){const o=text("option","Sin coincidencias");o.value="";scopeSelect.append(o);}
  scopeSelect.title=list.length>maxResults?fmt(maxResults)+" de "+fmt(list.length)+" coincidencias. Especifica más la búsqueda.":fmt(list.length)+" coincidencias";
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
  nodeViews.get(active)?.classList.remove("hg-selected");
  active=key;detailBody.replaceChildren();connectionList.replaceChildren();
  nodeViews.get(key)?.classList.add("hg-selected");
  // Keep the expensive background layer unchanged on hover. Only repaint
  // incident connections, including those omitted by the background budget.
  edgeLayer?.classList.toggle("hg-muted-layer",!!key);
  focusLayer?.replaceChildren();
  const links=incident.get(key)||[];
  for(const el of focusedEdges)el.classList.remove("hg-focused-source");
  focusedEdges=[];
  if(key&&drawEdge){
   for(const edge of links){
    const original=edgeViews.get(edge);
    if(original){original.classList.add("hg-focused-source");focusedEdges.push(original);}
    const el=drawEdge(edge,true);
    if(el)focusLayer.append(el);
   }
  }
  const group=projection.groups?.get(key),n=tree.index.get(key);
  detailTitle.textContent=n?(n.batch?n.path+" · "+n.label:(n.page?.url||n.path)):"Detalle";
  if(!n){detailBody.append(text("p","Selecciona o enfoca un nodo para ver sus enlaces agregados.","muted"));return;}
  detailBody.append(text("p",fmt(projection.counts.get(key)||0)+" de "+fmt(n.pages)+" URL de la rama"));
  if(group){
   detailBody.append(text("p",fmt(group.incoming)+" entrantes · "+fmt(group.outgoing)+" salientes · "+fmt(group.internal)+" internos"));
  }
  const actions=text("div",null,"hg-actions");
  if(n.page){
   actions.append(externalPageLink(n.page.url,"Abrir URL"),button("Inspector de página",()=>choose(n.page.id,true)));
  }else if(expanded.has(key)){actions.append(button("Contraer",()=>collapse(n)));}
  else actions.append(button("Desplegar",()=>change(()=>expanded.add(key))));
  actions.append(button("Mostrar solo",()=>scope(n,"only")),button("Añadir zona",()=>scope(n,"add")),button("Ocultar",()=>scope(n,"hide")));detailBody.append(actions);
  if(!group)return;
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
  el.addEventListener("pointerleave",()=>{if(!detail.open&&active===n.key)showDetail(null);});
  el.addEventListener("pointerenter",()=>{if(active!==n.key){moreLimit=30;showDetail(n.key);}});
  el.addEventListener("focus",()=>{if(active!==n.key){moreLimit=30;showDetail(n.key);}});
  el.addEventListener("click",action);
  el.addEventListener("keydown",event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();action();}});
 }
 function render(){
  renderChips();layout=hgLayout(tree,projection,expanded);
  drawing.setAttribute("viewBox",layout.bounds.join(" "));drawing.replaceChildren();nodeViews=new Map();edgeViews=new Map();incident=new Map();focusedEdges=[];
  for(const edge of projection.edges){
   for(const key of [edge.source,edge.target]){if(!incident.has(key))incident.set(key,[]);incident.get(key).push(edge);}
  }
  const defs=svg("defs"),marker=svg("marker",{id:"hg-arrow",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:5,markerHeight:5,orient:"auto-start-reverse"});
  marker.append(svg("path",{d:"M0 0L10 5L0 10Z",fill:"currentColor",opacity:.5}));defs.append(marker);drawing.append(defs);
  const halos=svg("g"),nodes=svg("g");edgeLayer=svg("g");focusLayer=svg("g");drawing.append(halos,edgeLayer,focusLayer,nodes);
  const eligible=projection.edges.filter(e=>e.count>=Number(level.value));
  const shown=eligible.slice(0,edgeLimit),maximum=Math.max(1,shown[0]?.count||1);
  const reciprocal=new Set(projection.edges.map(e=>JSON.stringify([e.source,e.target])));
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
  drawEdge=(e,focus=false)=>{
   const a=layout.points.get(e.source),b=layout.points.get(e.target),dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy);
   if(!d)return null;
   const ux=dx/d,uy=dy/d,bend=reciprocal.has(JSON.stringify([e.target,e.source]))?Math.min(34,d*.15):0;
   const x1=a.x+ux*(a.r+3),y1=a.y+uy*(a.r+3),x2=b.x-ux*(b.r+6),y2=b.y-uy*(b.r+6);
   const cx=(x1+x2)/2-uy*bend,cy=(y1+y2)/2+ux*bend;
   const w=Math.min(1,Math.log1p(e.count)/Math.log1p(maximum));
   const el=svg("path",{d:"M"+x1+" "+y1+" Q"+cx+" "+cy+" "+x2+" "+y2,class:focus?"hg-edge hg-active":"hg-edge","stroke-width":.65+3*w,"stroke-opacity":.12+.6*w});
   if(focus)el.setAttribute("marker-end","url(#hg-arrow)");
   const title=svg("title");title.textContent=tree.index.get(e.source).path+" → "+tree.index.get(e.target).path+" · "+e.count+" enlaces";el.append(title);return el;
  };
  for(const e of shown){const el=drawEdge(e);if(el){edgeLayer.append(el);edgeViews.set(e,el);}}
  for(const g of projection.frontier){
   const n=g.node,p=layout.points.get(n.key),el=svg("g",{class:"hg-node"+(n.page?" hg-page":" hg-branch"),transform:"translate("+p.x+" "+p.y+")","data-hg-key":n.key});
   const top=svg("circle",{r:p.r}),count=svg("text",{y:5,"text-anchor":"middle",class:"hg-count"});
   el.style.setProperty("--hg-branch-color",color(n));
   count.textContent=n.page?"1":fmt(g.pages);el.append(top,count);
   const tag=svg("text",{y:p.r+17,"text-anchor":"middle",class:"hg-label"});
   const label=n.page?(n.page.url===source.site?"Inicio":n.label):n.label;
   tag.textContent=(n.page?"": "+ ")+label.slice(0,23)+(label.length>23?"…":"");el.append(tag);
   const title=svg("title");title.textContent=n.path+" · "+g.pages+" URL · "+g.internal+" enlaces dentro";el.append(title);
   bindNode(el,n,()=>{if(n.page){choose(n.page.id,true);detail.open=true;showDetail(n.key);}else change(()=>expanded.add(n.key));});
   nodes.append(el);nodeViews.set(n.key,el);
  }
  notice.textContent=fmt(projection.pages)+"/"+fmt(source.nodes.length)+" URL representadas · "+fmt(projection.frontier.length)+" nodos agregados · "+fmt(projection.total)+" enlaces de URL ("+fmt(projection.internal)+" dentro de los nodos) · "+fmt(shown.length)+"/"+fmt(projection.edges.length)+" conexiones entre nodos dibujadas"+(shown.length<projection.edges.length?" · Las restantes siguen en el detalle.":"");
  setZoom(zoom);showDetail(active&&tree.index.has(active)?active:null);
 }
 function refresh(items){
  if(!graph)return;
  const ids=new Set(items.map(n=>n.id)),changed=source!==graph;
  hideFiles.checked=hideDownloads;hideWP.checked=hideWpContent;
  if(changed){
   source=graph;tree=hgTree(graph);includes=new Set();excludes=new Set();expanded=baseExpanded();active=null;zoom=1;search.value="";searchZones();
  }
  if(!changed&&projection&&!projection.overflow&&allowedIds?.size===ids.size&&[...ids].every(id=>allowedIds.has(id)))return;
  allowedIds=ids;projection=project();
  if(projection.overflow){expanded=new Set([tree.root.key]);projection=project();}
  if(projection.overflow){notice.textContent="Demasiados hosts; reduce el filtro.";drawing.replaceChildren();return;}
  render();
 }
 function isHierarchical(){return analystView==="explore"&&viewerMode==="map";}
 function syncVisibility(){
  const enabled=isHierarchical()&&!$("workspace").hidden;
  panel.hidden=!enabled;
  $("graph-count-help").hidden=enabled;
  if(enabled){
   $("graph-wrap").hidden=true;document.querySelector(".graph-tools").hidden=true;
   document.querySelector(".graph-bottom").hidden=true;$("analysis-hierarchy").hidden=true;
  }
 }
 const previousMap=renderMap,previousMode=setViewerMode,previousAnalysis=showAnalysis,previousChoose=choose;
 renderMap=function(items=filtered()){
  if(isHierarchical()){syncVisibility();refresh(items);return;}
  panel.hidden=true;return previousMap(items);
 };
 setViewerMode=function(mode){previousMode(mode);syncVisibility();};
 showAnalysis=function(name){previousAnalysis(name);syncVisibility();};
 choose=function(id,reveal){
  const result=previousChoose(id,reveal);
  if(isHierarchical()&&projection&&byId.has(id)){
   const current=projection.assignment?.get(id);
   if(reveal&&!current)notice.textContent="La página seleccionada está fuera del alcance del mapa. Restaura las zonas o filtros para localizarla.";
   if(current){showDetail(current.key);}
   if(reveal&&current&&!current.node.page){
    const leaf=[...tree.index.values()].find(n=>n.page?.id===id);
    if(leaf){change(()=>{for(let p=leaf.parent;p;p=p.parent)expanded.add(p.key);});
     const resolved=projection.assignment?.get(id);if(resolved)showDetail(resolved.key);}
   }
  }
  return result;
 };
 $("viewer-map").textContent="Mapa de enlaces";
 syncVisibility();
})();
