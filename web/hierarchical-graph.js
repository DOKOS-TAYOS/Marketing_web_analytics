/* Progressive quotient graph of the complete validated URL snapshot.
 * Shared by served and portable viewers: no mutation of the page graph or route mode. */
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
   owner={key:n.key,index:frontier.length,node:n,pages:counts.get(n.key),internal:0,incoming:0,outgoing:0};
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
  // Numeric pair keys are collision-free within the admitted frontier
  // (bounded by 20,000 in the viewer), avoiding repeated long URL strings.
  const key=a.index*frontier.length+b.index;let edge=pairs.get(key);
  if(!edge){edge={source:a.key,target:b.key,count:0,occurrences:0,order:key};pairs.set(key,edge);}
  edge.count++;edge.occurrences+=e.count;
 }
 const edges=[...pairs.values()].sort((a,b)=>b.count-a.count||a.order-b.order);
 const result={frontier,counts,groups,assignment,edges,pages:assignment.size,total,occurrences,internal:frontier.reduce((sum,g)=>sum+g.internal,0)};
 result.redirects=redirectProjection(snapshot,result);return result;
}
function hgLayout(tree,projection,expanded,offsets=new Map()){
 // Aggregate the undirected placement affinity at the lowest common
 // ancestor of the two visible endpoints. This changes placement only;
 // the actual graph edges remain directed and exactly counted.
 const ancestors=new Map(),affinity=new Map(),localParents=new Set();
 for(const n of tree.index.values()){
  if(!projection.counts.get(n.key)||projection.groups.has(n.key)||n.page)continue;
  const count=n.children.reduce((sum,c)=>sum+Number(!!projection.counts.get(c.key)),0);
  if(count>1&&count<=24)localParents.add(n.key);
 }
 for(const group of projection.frontier){
  const chain=[];for(let n=group.node;n;n=n.parent)chain.push(n.key);
  ancestors.set(group.key,chain.reverse());
 }
 const pair=(a,b)=>JSON.stringify(a<b?[a,b]:[b,a]);
 for(const edge of projection.edges){
  const a=ancestors.get(edge.source),b=ancestors.get(edge.target);
  let i=0;while(i<a.length&&i<b.length&&a[i]===b[i])i++;
  if(i>=a.length||i>=b.length||!localParents.has(a[i-1]))continue;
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
  const n=item.node,offset=offsets.get(n.key);
  x+=offset?.x||0;y+=offset?.y||0;
  if(projection.groups.has(n.key)){
   points.set(n.key,{x,y,r:n.page?16:25+Math.min(24,Math.log2(projection.groups.get(n.key).pages+1)*2.5)});
   return {x,y,r:item.r};
  }
  const visible=n!==tree.root&&!(n.parent===tree.root&&tree.root.children.length===1);
  const halo={node:n,x,y,r:item.r};if(visible)halos.push(halo);
  for(const c of item.children){
   const child=walk(c,x+c.x,y+c.y);
   halo.r=Math.max(halo.r,Math.hypot(child.x-x,child.y-y)+child.r+38);
  }
  return halo;
 }
 walk(layout,0,0);
 const box=[...halos,...points.values()].map(p=>({...p,r:Math.max(p.r,86)}));
 const minX=Math.min(...box.map(p=>p.x-p.r))-32,maxX=Math.max(...box.map(p=>p.x+p.r))+32;
 const minY=Math.min(...box.map(p=>p.y-p.r))-32,maxY=Math.max(...box.map(p=>p.y+p.r))+32;
 return {points,halos,bounds:[minX,minY,Math.max(240,maxX-minX),Math.max(200,maxY-minY)]};
}
// All visible members of a selected branch; crossing edges are exact,
// while links between members contribute to its internal count.
function hgSelection(tree,projection,incident,key){
 const keys=typeof key==="string"?[key]:key;
 const members=new Set(),stack=[...keys].map(k=>tree.index.get(k));
 while(stack.length){const n=stack.pop();if(!n||!projection.counts.get(n.key))continue;
  if(projection.groups.has(n.key))members.add(n.key);
  else for(const child of n.children)stack.push(child);
 }
 const edges=[],rows=new Map(),seen=new Set();let internal=0,incoming=0,outgoing=0;
 for(const member of members){
  internal+=projection.groups.get(member).internal;
  for(const e of incident.get(member)||[]){
   if(seen.has(e))continue;seen.add(e);
   const from=members.has(e.source),to=members.has(e.target);
   if(from&&to){internal+=e.count;continue;}
   edges.push(e);const other=from?e.target:e.source;
   if(from)outgoing+=e.count;else incoming+=e.count;
   const k=JSON.stringify([from,other]);
   const row=rows.get(k)||{other,outgoing:from,count:0,occurrences:0};
   row.count+=e.count;row.occurrences+=e.occurrences;rows.set(k,row);
  }
 }
 return {members,edges,rows:[...rows.values()].sort((a,b)=>b.count-a.count),internal,incoming,outgoing};
}
(function(){
 const panel=text("section",null,"hg-panel");
 panel.id="analysis-hierarchical-map";panel.hidden=true;
 document.querySelector(".graph").append(panel);
 const button=(label,fn)=>{const b=text("button",label);b.type="button";b.addEventListener("click",fn);return b;};
 const controls=text("div",null,"analysis-controls hg-toolbar"),notice=text("p",null,"notice hg-count-notice");
 controls.hidden=true;controls.id="hg-toolbar";
 document.querySelector(".graph-top").append(controls);
 controls.setAttribute("role","toolbar");controls.setAttribute("aria-label","Controles del mapa de enlaces");
 notice.setAttribute("role","status");
 const search=text("input");search.type="search";search.placeholder="Buscar zona por ruta o título";search.setAttribute("aria-label","Buscar zona");
 const searchWrap=text("div",null,"hg-search"),suggestions=text("div",null,"hg-menu hg-suggestions");
 suggestions.id="hg-suggestions";suggestions.hidden=true;suggestions.setAttribute("role","listbox");
 search.setAttribute("role","combobox");search.setAttribute("aria-autocomplete","list");search.setAttribute("aria-controls",suggestions.id);search.setAttribute("aria-expanded","false");
 searchWrap.append(search,suggestions);
  const hiddenMenu=text("details",null,"hg-popover"),hiddenSummary=text("summary"),hiddenList=text("div",null,"hg-menu hg-scope-menu");
 hiddenMenu.append(hiddenSummary,hiddenList);
 const level=text("select");level.setAttribute("aria-label","Nivel de enlaces");
 for(const [v,label] of [["1","Todos los pesos"],["2","2 o más enlaces"],["5","5 o más enlaces"],["10","10 o más enlaces"],["25","25 o más enlaces"]]){const o=text("option",label);o.value=v;level.append(o);}
 const levelLabel=text("label","Peso mínimo");levelLabel.append(level);
 const viewport=text("div",null,"hg-viewport"),drawing=svg("svg",{role:"group","aria-label":"Grafo jerárquico interactivo",viewBox:"0 0 1000 800"});
 viewport.append(drawing);
 const detail=text("details",null,"hg-detail"),detailTitle=text("summary","Detalle"),detailBody=text("div"),connectionList=text("div",null,"hg-connections");
 detail.append(detailTitle,detailBody,connectionList);
 const body=text("div",null,"hg-body"),frame=text("div",null,"hg-frame");frame.append(viewport);body.append(frame);
 const side=text("section",null,"hg-side");side.hidden=true;
 const right=document.querySelector(".right"),pageTabs=right.querySelector(".tabs");
 right.append(side);side.append(detail,notice);notice.id="hg-map-summary";detail.open=true;
 const busy=text("div","Preparando mapa…","hg-busy");busy.hidden=true;frame.append(busy);
 const icons={
  hide:"M5 12h14",
  world:"M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20M2 12h20M12 2c-5 5-5 15 0 20 5-5 5-15 0-20",
  level:"M12 3v7m-5-4 5 5 5-5M4 14h6v6H4zM14 14h6v6h-6z",
  expand:"M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5M12 8v8M8 12h8",
  collapse:"M4 4l5 5m0-5v5H4m16-5-5 5m0-5v5h5M4 20l5-5m0 5v-5H4m16 5-5-5m0 5v-5h5",
  focus:"M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5M9 9l6 6m0-6-6 6",
  fit:"M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5M8 8h8v8H8z",
  reset:"M4 11a8 8 0 1 1 2 6M4 4v7h7",settings:"M4 6h16M4 12h16M4 18h16M8 3v6m8 0v6m-6 0v6",
  select:"M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5M8 8h8v8H8z",
  hidden:"M4 4l16 16M3 12s4-7 9-7 9 7 9 7a15 15 0 0 1-3 4M6 8a15 15 0 0 0-3 4s4 7 9 7c1 0 2-.2 3-.6",
  help:"M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20M9 9a3 3 0 1 1 3 3v2m0 3h.01"
 };
 function icon(name){
  const el=svg("svg",{viewBox:"0 0 24 24",fill:"none",stroke:"currentColor","stroke-width":1.8,"stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":"true"});
  el.append(svg("path",{d:icons[name]}));return el;
 }
 function iconButton(name,label,fn){
  const b=button("",fn);b.classList.add("icon-action","hg-icon");b.title=label;b.setAttribute("aria-label",label);b.append(icon(name));return b;
 }
 function menuLabel(el,name,label){
  el.replaceChildren(icon(name),text("span",label));el.title=label;el.setAttribute("aria-label",label);
 }
 let tree=null,source=null,expanded=new Set(),excludes=new Set(),projection=null,layout=null,zoom=1,active=null,searchKey=null;
 let positions=new Map(),haloViews=new Map(),focusViews=new Map(),edgeGeometry=null,searchMatches=[],suggestionIndex=-1;
 let selection=new Set(),boxMode=false,marquee=null,dense=false,batchEdges=[],batchFocus=[],batchMaximum=1,batchFrame=0,renderBusy=false,redirectLayer=null,redirectViews=new Map(),redirectFocusLayer=null,redirectFocusViews=new Map();
 const selectedRoots=keys=>[...keys].filter(key=>{for(let p=tree.index.get(key)?.parent;p;p=p.parent)if(keys.has(p.key))return false;return true;});
 function visibleKeys(keys){return new Set([...keys].filter(k=>nodeViews.has(k)||haloViews.has(k)));}
 function updateInspector(){
  const enabled=isHierarchical()&&!panel.hidden;
  const n=selection.size===1?tree?.index.get([...selection][0]):null;
  const page=enabled&&!!n?.page;
  side.hidden=!enabled;
  for(const el of [$("selected"),pageTabs,$("inspector")])el.hidden=enabled&&!page;
  if(enabled){detail.open=true;detailTitle.textContent=selection.size>1?"Selección múltiple":n?.page?"Enlaces en el mapa":n?"Carpeta · "+n.label:"Resumen del mapa";}
 }
 function updateSelection(keys){
  showDetail(new Set(keys));
 }
 function selectionFor(key){return selection.has(key)?new Set(selection):new Set([key]);}
 function expandSelection(keys,recursive=false){
  if(renderBusy)return;
  const snapshot=source;
  const execute=()=>change(()=>{
   for(const key of selectedRoots(keys)){
    const n=tree.index.get(key);if(!n||n.page)continue;
    if(!recursive){expanded.add(key);continue;}
    const stack=[n];while(stack.length){const x=stack.pop();if(!x.page){expanded.add(x.key);stack.push(...x.children);}}
   }
  });
  // Let the browser paint the busy indicator before a large synchronous
  // projection. This is not a background worker; gestures are gated meanwhile.
  if(recursive&&source.nodes.length>1000){
   renderBusy=true;busy.hidden=false;drawing.setAttribute("aria-busy","true");
   controls.inert=true;
   requestAnimationFrame(()=>setTimeout(()=>{try{if(isHierarchical()&&source===snapshot)execute();}finally{renderBusy=false;controls.inert=false;busy.hidden=true;drawing.removeAttribute("aria-busy");}},0));
  }else execute();
 }
 function hideSelection(keys){
  if(!keys.size)return;
  change(()=>{for(const key of selectedRoots(keys))excludes.add(key);});
 }
 function collapseSelection(keys){
  change(()=>{
   const roots=new Set();
   for(const key of keys){const n=tree.index.get(key);if(!n)continue;const p=haloViews.has(key)?n:n.parent;if(p&&haloViews.has(p.key))roots.add(p.key);}
   for(const key of selectedRoots(roots)){const stack=[tree.index.get(key)];while(stack.length){const n=stack.pop();expanded.delete(n.key);stack.push(...n.children);}}
  });
 }
 let edgeViews=new Map(),incident=new Map(),focusedEdges=[],edgeLayer=null,focusLayer=null,drawEdge=null,nodeViews=new Map(),moreLimit=30,allowedIds=null,nodeLimit=HG_VISIBLE,edgeLimit=HG_EDGES;
 const nodeBudget=text("select");nodeBudget.setAttribute("aria-label","Máximo de nodos visibles");
 for(const n of [600,1500,6000,20000]){const o=text("option",fmt(n)+" nodos");o.value=String(n);nodeBudget.append(o);}nodeBudget.value=String(HG_VISIBLE);
 const edgeBudget=text("select");edgeBudget.setAttribute("aria-label","Máximo de enlaces dibujados");
 for(const n of [650,2500,10000,30000]){const o=text("option",fmt(n)+" enlaces");o.value=String(n);edgeBudget.append(o);}edgeBudget.value=String(HG_EDGES);
 const nodeBudgetLabel=text("label","Nodos");nodeBudgetLabel.append(nodeBudget);
 const edgeBudgetLabel=text("label","Aristas");edgeBudgetLabel.append(edgeBudget);
 const hideFiles=text("input"),hideWP=text("input");hideFiles.type=hideWP.type="checkbox";
 const filesLabel=text("label","Descargas","hg-check graph-check");filesLabel.prepend(hideFiles);
 const wpLabel=text("label","WP","hg-check graph-check");wpLabel.prepend(hideWP);
 filesLabel.title="Marcado: oculta archivos descargables (PDF, imágenes, etc.). Desmarcado: los incluye.";
 wpLabel.title="Marcado: oculta las URL bajo wp-content. Desmarcado: las incluye.";
 hideFiles.setAttribute("aria-label",filesLabel.title);hideWP.setAttribute("aria-label",wpLabel.title);
 levelLabel.title="Oculta del fondo conexiones con menos pares dirigidos de URL que el peso elegido.";
 nodeBudgetLabel.title="Máximo de nodos desplegados a la vez. No elimina páginas del grafo.";
 edgeBudgetLabel.title="Máximo de conexiones dibujadas en el fondo, ordenadas por peso. Los recuentos no se recortan.";
 for(const label of [levelLabel,nodeBudgetLabel,edgeBudgetLabel])label.querySelector("select").title=label.title;
 hideFiles.addEventListener("change",()=>{$("hide-downloads").checked=hideFiles.checked;$("hide-downloads").dispatchEvent(new Event("change"));});
 hideWP.addEventListener("change",()=>{$("hide-wp-content").checked=hideWP.checked;$("hide-wp-content").dispatchEvent(new Event("change"));});
 const project=()=>hgProject(source,tree,expanded,new Set(),excludes,allowedIds,nodeLimit);
 function baseExpanded(){
  const out=new Set([tree.root.key]);
  if(tree.root.children.length===1&&!tree.root.children[0].page)out.add(tree.root.children[0].key);
  return out;
 }
 function change(mutator){
  const previous=[new Set(expanded),new Set(excludes)];
  mutator();
  const next=project();
  if(next.overflow){
   [expanded,excludes]=previous;
   notice.textContent="Este despliegue supera "+fmt(nodeLimit)+" nodos visibles. Aumenta el máximo, contrae otra rama o acota el filtro.";
   return;
  }
  projection=next;render();
 }
  function restore(n){
  if(!n)return;
  change(()=>{const stack=[n];while(stack.length){const x=stack.pop();excludes.delete(x.key);stack.push(...x.children);}for(let p=n.parent;p;p=p.parent)excludes.delete(p.key);});
 }
 function hideTarget(){const keys=searchKey?new Set([searchKey]):selection;hideSelection(keys);searchKey=null;search.value="";closeSuggestions();}
 const settings=text("details",null,"hg-popover hg-icon-menu"),settingsSummary=text("summary"),settingsBody=text("div",null,"hg-menu hg-settings");
 menuLabel(settingsSummary,"settings","Ajustes de visualización");
 settingsBody.append(text("strong","Densidad del mapa"),levelLabel,nodeBudgetLabel,edgeBudgetLabel,text("small","Los límites solo afectan a lo que se dibuja; las métricas siguen siendo exactas.","muted"));settings.append(settingsSummary,settingsBody);
 const help=text("details",null,"hg-popover hg-icon-menu"),helpSummary=text("summary"),helpBody=text("div",null,"hg-menu hg-help");
 menuLabel(helpSummary,"help","Gestos del mapa");
 for(const line of ["Clic: fijar foco","Clic derecho: quitar foco","Ctrl + clic / rueda (clic central): desplegar","Ctrl + clic derecho: contraer grupo","Arrastrar: mover nodo o grupo","Mayús + arrastrar fondo: selección rectangular; Mayús + clic: alternar selección","Supr / Delete: ocultar selección","Intro: enfocar; Ctrl + Intro: desplegar; Ctrl + Retroceso: contraer","Ctrl + rueda: zoom; arrastrar fondo: desplazar"])
  helpBody.append(text("p",line));
 help.append(helpSummary,helpBody);
 const zoomSlider=text("input"),zoomValue=text("output","100%");zoomSlider.type="range";zoomSlider.min="0";zoomSlider.max="100";zoomSlider.step="1";zoomSlider.value="0";zoomSlider.setAttribute("aria-label","Zoom del mapa jerárquico");zoomSlider.setAttribute("aria-orientation","vertical");
 const zoomControl=text("div",null,"hg-zoom-overlay");
 const fit=iconButton("fit","Ajustar mapa",()=>{if(layout)drawing.setAttribute("viewBox",layout.bounds.join(" "));setZoom(1);});
 const zoomIn=button("+",()=>setZoom(zoom*1.25)),zoomOut=button("−",()=>setZoom(zoom/1.25));
 zoomIn.title="Acercar";zoomIn.setAttribute("aria-label","Acercar");zoomOut.title="Alejar";zoomOut.setAttribute("aria-label","Alejar");
 zoomControl.append(fit,zoomIn,zoomSlider,zoomOut,zoomValue);frame.append(zoomControl);
 zoomSlider.addEventListener("input",()=>setZoom(32**(Number(zoomSlider.value)/100)));
 const toolbarGroup=(...children)=>{const g=text("div",null,"hg-toolgroup");g.append(...children);return g;};
 const selectTool=iconButton("select","Selección rectangular (Mayús + arrastrar fondo)",()=>{
  boxMode=!boxMode;selectTool.setAttribute("aria-pressed",String(boxMode));drawing.classList.toggle("hg-box-mode",boxMode);
 });selectTool.setAttribute("aria-pressed","false");
 controls.append(searchWrap,toolbarGroup(selectTool,iconButton("hide","Ocultar zona",hideTarget),hiddenMenu),
  toolbarGroup(iconButton("world","Toda la web",()=>{if(tree)change(()=>{excludes.clear();expanded=baseExpanded();});}),
   iconButton("level","Desplegar nivel",()=>{if(projection){
    const keys=new Set();
    for(const key of selection.size?selection:projection.frontier.map(g=>g.key)){
     if(haloViews.has(key)){for(const g of projection.frontier){for(let p=g.node.parent;p;p=p.parent)if(p.key===key){keys.add(g.key);break;}}}
     else keys.add(key);
    }
    expandSelection(keys);
   }}),
   iconButton("expand","Desplegar todo",()=>{if(tree)expandSelection(new Set([tree.root.key]),true);}),
   iconButton("collapse","Contraer todo",()=>{if(tree)change(()=>{expanded=baseExpanded();});})),
  toolbarGroup(iconButton("focus","Quitar foco",()=>{if(projection)showDetail(null);}),
   iconButton("reset","Restablecer posiciones",()=>{positions.clear();if(projection)render();})),
  toolbarGroup(filesLabel,wpLabel),settings,help);
 panel.append(body);
 document.addEventListener("pointerdown",event=>{
  if(!searchWrap.contains(event.target))closeSuggestions();
  for(const menu of [hiddenMenu,settings,help])if(!menu.contains(event.target))menu.open=false;
 });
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
  zoomSlider.value=String(Math.round(100*Math.log(zoom)/Math.log(32)));zoomValue.textContent=Math.round(zoom*100)+"%";
  zoomSlider.setAttribute("aria-valuetext",zoomValue.textContent);
  drawing.classList.toggle("hg-compact-labels",dense&&zoom<4);
  viewport.scrollLeft=zoom===1?0:(left+x)*zoom/old-x;
  viewport.scrollTop=zoom===1?0:(top+y)*zoom/old-y;
 }
 viewport.addEventListener("wheel",event=>{
  if(!event.ctrlKey)return;event.preventDefault();
  const rect=viewport.getBoundingClientRect();
  setZoom(zoom*Math.exp(-event.deltaY*.002),{x:event.clientX-rect.left,y:event.clientY-rect.top});
 },{passive:false});
 // Drag a node or an entire expanded island. Coordinates are kept in SVG
 // units, so movement is independent of zoom; saved offsets survive redraws.
 let drag=null,suppressDragClick=false;
 const point=event=>{const matrix=drawing.getScreenCTM();return matrix?new DOMPoint(event.clientX,event.clientY).matrixTransform(matrix.inverse()):null;};
 const targetKey=event=>event.target.closest("[data-hg-key]")?.getAttribute("data-hg-key");
 function moveVisual(d,dx,dy){
  for(const [,p,x,y,el] of d.items){
   p.x=x+dx;p.y=y+dy;el.setAttribute("transform","translate("+p.x+" "+p.y+")");
  }
  for(const e of d.edges){
   const path=edgeGeometry(e)||"";
   edgeViews.get(e)?.setAttribute("d",path);focusViews.get(e)?.setAttribute("d",path);redirectViews.get(e)?.setAttribute("d",path);redirectFocusViews.get(e)?.setAttribute("d",path);
  }
  if(dense)scheduleBatches();
 }
 drawing.addEventListener("pointerdown",event=>{
  suppressDragClick=false;
  if(event.button===1){event.preventDefault();return;}
  if(event.button!==0||event.ctrlKey||event.metaKey||!projection||renderBusy)return;
  const key=targetKey(event),p=point(event);
  if(!p)return;
  const box=!key&&(event.shiftKey||boxMode);
  const roots=key?selectedRoots(selectionFor(key)):[];
  const items=[];
  if(key){
   const stack=roots.map(k=>tree.index.get(k));
   while(stack.length){
    const n=stack.pop();if(!n)continue;
    const pos=layout.points.get(n.key),halo=haloViews.get(n.key);
    if(pos){items.push([n.key,pos,pos.x,pos.y,nodeViews.get(n.key)]);continue;}
    if(halo){const h=halo.position;items.push([n.key,h,h.x,h.y,halo.element]);}
    for(const child of n.children)stack.push(child);
   }
  }
  // Only painted edges need geometry updates; a dense hidden adjacency
  // list must not be scanned again on every pointermove.
  const movedKeys=new Set(items.map(item=>item[0])),edges=new Set();
  for(const map of [edgeViews,focusViews,redirectViews,redirectFocusViews])for(const e of map.keys())
   if(movedKeys.has(e.source)||movedKeys.has(e.target))edges.add(e);
  drag={id:event.pointerId,key,roots,box,additive:event.shiftKey,items,edges,start:p,x:event.clientX,y:event.clientY,left:viewport.scrollLeft,top:viewport.scrollTop,moved:false,dx:0,dy:0};
 });
 drawing.addEventListener("pointermove",event=>{
  if(!drag||drag.id!==event.pointerId)return;
  if(!drag.moved&&Math.hypot(event.clientX-drag.x,event.clientY-drag.y)<4)return;
  if(!drag.moved){drag.moved=true;try{drawing.setPointerCapture(event.pointerId);}catch{}}
  if(drag.box){
   const p=point(event);if(!p)return;
   drag.dx=p.x-drag.start.x;drag.dy=p.y-drag.start.y;
   if(!marquee){marquee=svg("rect",{class:"hg-marquee"});drawing.append(marquee);}
   for(const [k,v] of Object.entries({x:Math.min(p.x,drag.start.x),y:Math.min(p.y,drag.start.y),width:Math.abs(drag.dx),height:Math.abs(drag.dy)}))marquee.setAttribute(k,v);
   return;
  }
  if(!drag.key){viewport.scrollLeft=drag.left+drag.x-event.clientX;viewport.scrollTop=drag.top+drag.y-event.clientY;return;}
  const p=point(event);if(!p)return;drag.dx=p.x-drag.start.x;drag.dy=p.y-drag.start.y;moveVisual(drag,drag.dx,drag.dy);
 });
 function finishDrag(event,cancelled=false){
  if(!drag||drag.id!==event.pointerId)return;
  const d=drag;drag=null;
  if(!d.moved)return;
  suppressDragClick=true;
  if(d.box){
   marquee?.remove();marquee=null;
   if(cancelled)return;
   const x1=Math.min(d.start.x,d.start.x+d.dx),x2=Math.max(d.start.x,d.start.x+d.dx),y1=Math.min(d.start.y,d.start.y+d.dy),y2=Math.max(d.start.y,d.start.y+d.dy);
   const keys=d.additive?new Set(selection):new Set();
   for(const [key,p] of layout.points)if(p.x>=x1&&p.x<=x2&&p.y>=y1&&p.y<=y2)keys.add(key);
   for(const h of layout.halos)if(h.x-h.r>=x1&&h.x+h.r<=x2&&h.y-h.r>=y1&&h.y+h.r<=y2)keys.add(h.node.key);
   updateSelection(keys);return;
  }
  if(d.key){
   if(!cancelled)for(const key of d.roots){
    const old=positions.get(key)||{x:0,y:0};
    positions.set(key,{x:old.x+d.dx,y:old.y+d.dy});
   }
   render(true);
   (nodeViews.get(active)||haloViews.get(active)?.element)?.focus({preventScroll:true});
  }
 }
 drawing.addEventListener("pointerup",event=>finishDrag(event));
 drawing.addEventListener("pointercancel",event=>finishDrag(event,true));
 drawing.addEventListener("lostpointercapture",event=>finishDrag(event,true));
 drawing.addEventListener("click",event=>{
  if(suppressDragClick){suppressDragClick=false;event.preventDefault();return;}
  const key=targetKey(event);if(!key||!projection||renderBusy)return;
  const n=tree.index.get(key);
  if(event.ctrlKey||event.metaKey){expandSelection(selectionFor(key));return;}
  if(event.shiftKey){const keys=new Set(selection);if(keys.has(key))keys.delete(key);else keys.add(key);updateSelection(keys);return;}
  selectNode(n);
 });
 drawing.addEventListener("auxclick",event=>{
  if(event.button!==1)return;event.preventDefault();
  const key=targetKey(event),n=tree?.index.get(key);
  if(n)expandSelection(selectionFor(key));
 });
 drawing.addEventListener("contextmenu",event=>{
  event.preventDefault();if(!projection||renderBusy)return;
  const n=tree.index.get(targetKey(event));
  if(event.ctrlKey||event.metaKey){
   if(!n)return;
   collapseSelection(selectionFor(n.key));
  }else showDetail(null);
 });
 function selectNode(n){
  if(!n)return;
  searchKey=null;search.value="";closeSuggestions();
  showDetail(n.key);detail.open=true;
  (nodeViews.get(n.key)||haloViews.get(n.key)?.element)?.focus({preventScroll:true});
 }
 document.addEventListener("keydown",event=>{
  if(event.key!=="Delete"||!isHierarchical()||panel.hidden||!selection.size||renderBusy)return;
  if(event.target.closest("input,textarea,select,[contenteditable=true]"))return;
  if(event.target!==document.body&&!panel.contains(event.target)&&!controls.contains(event.target)&&!side.contains(event.target))return;
  event.preventDefault();hideSelection(selection);
 });
 function closeSuggestions(){suggestions.hidden=true;search.setAttribute("aria-expanded","false");search.removeAttribute("aria-activedescendant");}
 function selectSuggestion(n){
  if(!n)return;
  searchKey=n.key;search.value=n.page?.url||n.path||n.label;closeSuggestions();
  if(projection.counts.get(n.key)){
   if(!nodeViews.has(n.key)&&!haloViews.has(n.key))change(()=>{for(let p=n.parent;p;p=p.parent)expanded.add(p.key);});
   if(nodeViews.has(n.key)||haloViews.has(n.key))showDetail(n.key);
  }
 }
 function searchZones(){
  const q=search.value.trim().toLocaleLowerCase();suggestions.replaceChildren();suggestionIndex=-1;
  if(!tree){closeSuggestions();return;}
  const list=[];
  for(const n of tree.index.values()){
   if(n===tree.root)continue;
   if(q&&!(n.path+" "+n.label+" "+(n.page?.title||"")+" "+(n.page?.url||"")).toLocaleLowerCase().includes(q))continue;
   if(!q&&n.parent!==tree.root&&n.parent?.parent!==tree.root)continue;
   list.push(n);
  }
  list.sort((a,b)=>b.pages-a.pages||a.path.localeCompare(b.path));
  searchMatches=list.slice(0,16);
  for(const [i,n] of searchMatches.entries()){
   const opt=button("",()=>selectSuggestion(n));opt.id="hg-suggestion-"+i;opt.setAttribute("role","option");opt.setAttribute("aria-selected","false");opt.dataset.hgSuggestion=n.key;
   opt.append(text("strong",n.page?.title||n.label),text("small",(n.page?.url||n.path)+" · "+fmt(n.pages)+" URL"));
   suggestions.append(opt);
  }
  if(!searchMatches.length)suggestions.append(text("small","Sin coincidencias","muted"));
  else if(list.length>16)suggestions.append(text("small","16 de "+fmt(list.length)+" coincidencias. Especifica la búsqueda.","muted"));
  suggestions.hidden=false;search.setAttribute("aria-expanded","true");
 }
 search.addEventListener("input",()=>{searchKey=null;searchZones();});
 search.addEventListener("focus",()=>{if(!searchKey)searchZones();});
 search.addEventListener("keydown",event=>{
  if(event.key==="Escape"){closeSuggestions();return;}
  if(event.key==="ArrowDown"||event.key==="ArrowUp"){
   event.preventDefault();if(suggestions.hidden)searchZones();if(!searchMatches.length)return;
   suggestionIndex=Math.max(0,Math.min(searchMatches.length-1,suggestionIndex+(event.key==="ArrowDown"?1:-1)));
   for(const [i,opt] of [...suggestions.querySelectorAll("[role=option]")].entries())opt.setAttribute("aria-selected",String(i===suggestionIndex));
   search.setAttribute("aria-activedescendant","hg-suggestion-"+suggestionIndex);return;
  }
  if(event.key==="Enter"&&!suggestions.hidden){event.preventDefault();selectSuggestion(searchMatches[Math.max(0,suggestionIndex)]);}
 });
 level.addEventListener("change",()=>{if(projection)render();});
 function renderChips(){
  const name=n=>n.page?.url||n.path||n.label;
  menuLabel(hiddenSummary,"hidden","Ocultas: "+excludes.size);
  hiddenList.replaceChildren(text("strong","Zonas y páginas ocultas ("+excludes.size+")"));
  if(!excludes.size)hiddenList.append(text("small","No hay zonas ocultas."));
  for(const key of excludes){const n=tree.index.get(key);hiddenList.append(button("Restaurar "+name(n),()=>restore(n)));}
  if(excludes.size)hiddenList.append(button("Restaurar todas",()=>change(()=>excludes.clear())));
 }
 function showDetail(key){
  const next=key instanceof Set?new Set(key):new Set(key?[key]:[]);
  for(const k of selection){nodeViews.get(k)?.classList.remove("hg-selected");haloViews.get(k)?.element.classList.remove("hg-selected");}
  selection=new Set(selectedRoots(visibleKeys(next)));active=selection.size===1?[...selection][0]:null;moreLimit=30;
  detailBody.replaceChildren();connectionList.replaceChildren();
  for(const k of selection){nodeViews.get(k)?.classList.add("hg-selected");haloViews.get(k)?.element.classList.add("hg-selected");}
  edgeLayer?.classList.toggle("hg-muted-layer",selection.size>0);
  focusLayer?.replaceChildren();focusViews=new Map();
  const info=selection.size?hgSelection(tree,projection,incident,selection):null,links=info?.edges||[];
  for(const el of focusedEdges)el.classList.remove("hg-focused-source");
  focusedEdges=[];batchFocus=[];
  if(selection.size&&drawEdge){
   if(dense){batchFocus=links.length>edgeLimit?links.slice().sort((a,b)=>b.count-a.count||a.order-b.order).slice(0,edgeLimit):links;scheduleBatches();}
   else for(const edge of links){
    const original=edgeViews.get(edge);
    if(original){original.classList.add("hg-focused-source");focusedEdges.push(original);}
    const el=drawEdge(edge,true);
    if(el){focusLayer.append(el);focusViews.set(edge,el);}
   }
  }else if(dense)scheduleBatches();
  redirectFocusLayer?.replaceChildren();redirectFocusViews=new Map();
  redirectLayer?.classList.toggle("hg-muted-layer",selection.size>0);
  const redirectLinks=info?projection.redirects.filter(e=>info.members.has(e.source)!==info.members.has(e.target)):[];
  for(const e of redirectLinks.slice(0,edgeLimit)){const el=drawEdge(e,true);if(el){redirectFocusLayer.append(el);redirectFocusViews.set(e,el);}}
  updateInspector();
  const n=tree.index.get(active);
  // A marquee reduced to one page must update the native page inspector.
  if(n?.page&&selected!==n.page.id){selected=n.page.id;previousInspector();for(const b of $("pages").querySelectorAll("button[data-id]"))b.setAttribute("aria-current",String(b.dataset.id===selected));}
  if(!selection.size){detailBody.append(text("p","Selecciona páginas o carpetas del mapa para ver sus enlaces.","muted"));return;}
  const pages=[...info.members].reduce((sum,k)=>sum+projection.groups.get(k).pages,0);
  if(n&&!n.page)detailBody.append(text("strong",n.path),text("p",fmt(pages)+" de "+fmt(n.pages)+" URL de la carpeta"));
  else if(!n)detailBody.append(text("p",fmt(selection.size)+" nodos o carpetas · "+fmt(pages)+" URL"));
  if(info)detailBody.append(metricGrid([["Entrantes",fmt(info.incoming)],["Salientes",fmt(info.outgoing)],["Internos",fmt(info.internal)],["Redirecciones visibles",fmt(redirectLinks.reduce((s,e)=>s+e.count,0))]]));
  if(n?.page){const g=redirectConnectivity(source).byURL.get(n.page.url);if(g)detailBody.append(metricGrid([["Entrantes + redir.",fmt(g.incoming)],["Salientes + redir.",fmt(g.outgoing)],["URL en cadena",fmt(g.urls)]]),text("p",g.isolated?"Aislada en el snapshot (incluidas redirecciones).":g.complete?"Componente de redirecciones observado.":"Cadena no verificable por completo.","muted"));}
  if(redirectLinks.length){
   const red=text("div",null,"hg-connections");red.append(text("h4","Redirecciones entre nodos"));
   for(const e of redirectLinks.slice(0,30)){const k=info.members.has(e.source)?e.target:e.source;red.append(button((info.members.has(e.source)?"→ ":"← ")+tree.index.get(k).path+" · "+fmt(e.count),()=>selectNode(tree.index.get(k))));}
   if(redirectLinks.length>30)red.append(text("small","Primeras 30 conexiones. Total: "+fmt(redirectLinks.length),"muted"));
   detailBody.append(red);
  }
  if(dense&&links.length>edgeLimit)detailBody.append(text("p",fmt(edgeLimit)+" de "+fmt(links.length)+" conexiones enfocadas dibujadas. El detalle conserva todas.","muted"));
  const actions=text("div",null,"hg-actions");
  if(n?.page)actions.append(externalPageLink(n.page.url,"Abrir URL"));
  if([...selection].some(k=>!tree.index.get(k).page&&!expanded.has(k)))actions.append(button("Desplegar",()=>expandSelection(selection)));
  if([...selection].some(k=>haloViews.has(k)||haloViews.has(tree.index.get(k)?.parent?.key)))actions.append(button("Contraer grupo",()=>collapseSelection(selection)));
  actions.append(button("Ocultar selección",()=>hideSelection(selection)));detailBody.append(actions);
  const rows=info?.rows||[];
  function appendRows(){
   connectionList.replaceChildren(text("h4","Conexiones entre nodos ("+fmt(rows.length)+")"));
   for(const e of rows.slice(0,moreLimit)){
    const target=tree.index.get(e.other);
    const row=button((e.outgoing?"→ ":"← ")+(target.page?.url||target.path)+" · "+fmt(e.count),()=>selectNode(target));
    row.title=fmt(e.count)+" pares de URL dirigidos · "+fmt(e.occurrences)+" apariciones";
    connectionList.append(row);
   }
   if(rows.length>moreLimit)connectionList.append(button("Mostrar más",()=>{moreLimit+=30;appendRows();}));
  }
  appendRows();
 }
 // In dense mode use at most twelve SVG paths for the background instead
 // of one DOM element per edge. Each subpath still represents a real edge.
 function paintBatches(){
  batchFrame=0;if(!dense||!edgeLayer||!edgeGeometry)return;
  const buckets=Array.from({length:12},()=>[]);
  for(const e of batchEdges){
   const d=edgeGeometry(e);if(!d)continue;
   const w=Math.min(1,Math.log1p(e.count)/Math.log1p(batchMaximum));buckets[Math.min(11,Math.floor(w*12))].push(d);
  }
  const fragment=document.createDocumentFragment();
  for(const [i,paths] of buckets.entries())if(paths.length){const w=(i+.5)/12;
   fragment.append(svg("path",{d:paths.join(" "),class:"hg-edge","stroke-width":.65+3*w,"stroke-opacity":.12+.6*w}));
  }
  edgeLayer.replaceChildren(fragment);
  const focused=batchFocus.map(edgeGeometry).filter(Boolean);
  focusLayer.replaceChildren(...(focused.length?[svg("path",{d:focused.join(" "),class:"hg-edge hg-active","stroke-width":2.8,"marker-end":"url(#hg-arrow)"})]:[]));
 }
 function scheduleBatches(){if(!batchFrame)batchFrame=requestAnimationFrame(paintBatches);}
 function bindNode(el,n){
  el.setAttribute("data-hg-key",n.key);el.setAttribute("tabindex","0");el.setAttribute("role","button");
  el.setAttribute("aria-label",(n.page?.url||n.path)+" · "+n.pages+" URL");
  if(!n.page)el.setAttribute("aria-expanded",String(expanded.has(n.key)));
 
 }
 drawing.addEventListener("keydown",event=>{
  const n=tree?.index.get(targetKey(event));if(!n)return;
  if(event.key==="Enter"||event.key===" "){
   event.preventDefault();
   if(event.ctrlKey||event.metaKey)expandSelection(selectionFor(n.key));
   else if(event.shiftKey){const keys=new Set(selection);if(keys.has(n.key))keys.delete(n.key);else keys.add(n.key);updateSelection(keys);}
   else selectNode(n);
  }else if(event.key==="Backspace"&&(event.ctrlKey||event.metaKey)){event.preventDefault();collapseSelection(selectionFor(n.key));}
 });
 function render(keepView=false){
  const hadMapFocus=drawing.contains(document.activeElement);
  renderChips();layout=hgLayout(tree,projection,expanded,positions);
  if(!keepView)drawing.setAttribute("viewBox",layout.bounds.join(" "));
  drawing.replaceChildren();nodeViews=new Map();haloViews=new Map();edgeViews=new Map();incident=new Map();focusedEdges=[];focusViews=new Map();batchFocus=[];
  if(batchFrame){cancelAnimationFrame(batchFrame);batchFrame=0;}
  dense=projection.frontier.length>1000||Math.min(projection.edges.length,edgeLimit)>2000;
  for(const edge of projection.edges){
   for(const key of [edge.source,edge.target]){if(!incident.has(key))incident.set(key,[]);incident.get(key).push(edge);}
  }
  const defs=svg("defs"),marker=svg("marker",{id:"hg-arrow",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:5,markerHeight:5,orient:"auto-start-reverse"});
  marker.append(svg("path",{d:"M0 0L10 5L0 10Z",fill:"currentColor",opacity:.5}));defs.append(marker);drawing.append(defs);
  const yellow=svg("marker",{id:"hg-redirect-arrow",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:5,markerHeight:5,orient:"auto"});
  yellow.append(svg("path",{d:"M0 0L10 5L0 10Z",fill:"#d9ad36"}));defs.append(yellow);
  const halos=svg("g"),nodes=svg("g");edgeLayer=svg("g");focusLayer=svg("g");redirectLayer=svg("g");redirectFocusLayer=svg("g");redirectViews=new Map();redirectFocusViews=new Map();drawing.append(halos,edgeLayer,redirectLayer,focusLayer,redirectFocusLayer,nodes);
  const eligible=projection.edges.filter(e=>e.count>=Number(level.value));
  const shown=eligible.slice(0,edgeLimit),maximum=Math.max(1,shown[0]?.count||1);
  const reciprocal=new Set((dense?shown:projection.edges).map(e=>JSON.stringify([e.source,e.target])));
  // Use one stable color per top-level URL branch; nested islands retain it.
  function color(n){
   let p=n;
   const singleHost=tree.root.children.length===1&&!tree.root.children[0].page;
   while(p.parent&&p.parent!==tree.root&&!(singleHost&&p.parent===tree.root.children[0]))p=p.parent;
   return GROUP_COLORS[Math.floor(hash(p.key)*GROUP_COLORS.length)%GROUP_COLORS.length];
  }
  for(const h of layout.halos){
   const el=svg("g",{class:"hg-halo",transform:"translate("+h.x+" "+h.y+")"});
   const ring=svg("circle",{cx:0,cy:0,r:h.r});el.style.setProperty("--hg-branch-color",color(h.node));
   el.append(ring,svg("rect",{x:-78,y:-h.r-10,width:156,height:26,rx:13,class:"hg-halo-label-bg"}));
   const label=svg("text",{x:0,y:-h.r+8,"text-anchor":"middle",class:"hg-halo-label"});label.textContent=h.node.label.slice(0,15)+" · "+fmt(projection.counts.get(h.node.key));el.append(label);
   // The label and outline are drag handles; the interior leaves children
   // and the canvas accessible.
   const hit=svg("rect",{x:-80,y:-h.r-12,width:160,height:30,rx:14,class:"hg-halo-hit"});
   const border=svg("circle",{r:h.r,class:"hg-halo-border-hit"});
   el.append(border,hit);bindNode(el,h.node);halos.append(el);haloViews.set(h.node.key,{position:h,element:el});
  }
  edgeGeometry=e=>{
   const a=layout.points.get(e.source),b=layout.points.get(e.target),dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy);
   if(!d)return null;
   const ux=dx/d,uy=dy/d,bend=e.redirect?Math.min(45,d*.2):reciprocal.has(JSON.stringify([e.target,e.source]))?Math.min(34,d*.15):0;
   const x1=a.x+ux*(a.r+3),y1=a.y+uy*(a.r+3),x2=b.x-ux*(b.r+6),y2=b.y-uy*(b.r+6);
   const cx=(x1+x2)/2-uy*bend,cy=(y1+y2)/2+ux*bend;
   return "M"+x1+" "+y1+" Q"+cx+" "+cy+" "+x2+" "+y2;
  };
  drawEdge=(e,focus=false)=>{
   const d=edgeGeometry(e);if(!d)return null;
   const w=Math.min(1,Math.log1p(e.count)/Math.log1p(maximum));
   const el=svg("path",{d,class:e.redirect?"hg-edge hg-redirect"+(focus?" hg-redirect-active":""):focus?"hg-edge hg-active":"hg-edge","stroke-width":e.redirect?1.8: .65+3*w,"stroke-opacity":e.redirect?.85:.12+.6*w});
   if(e.redirect)el.setAttribute("marker-end","url(#hg-redirect-arrow)");else if(focus)el.setAttribute("marker-end","url(#hg-arrow)");
   const title=svg("title");title.textContent=tree.index.get(e.source).path+" → "+tree.index.get(e.target).path+" · "+e.count+(e.redirect?" redirecciones":" enlaces");el.append(title);return el;
  };
  batchEdges=shown;batchMaximum=maximum;
  if(!dense)for(const e of shown){const el=drawEdge(e);if(el){edgeLayer.append(el);edgeViews.set(e,el);}}
  for(const e of projection.redirects.slice(0,edgeLimit)){const el=drawEdge(e);if(el){redirectLayer.append(el);redirectViews.set(e,el);}}
  const structural=redirectConnectivity(source);
  for(const g of projection.frontier){
   const n=g.node,p=layout.points.get(n.key),isolated=!!n.page&&structural.byURL.get(n.page.url)?.isolated;
   const el=svg("g",{class:"hg-node"+(n.page?" hg-page":" hg-branch")+(isolated?" hg-isolated":""),transform:"translate("+p.x+" "+p.y+")","data-hg-key":n.key});
   const top=isolated?svg("rect",{x:-p.r,y:-p.r,width:2*p.r,height:2*p.r,rx:2,class:"hg-isolated-shape"}):svg("circle",{r:p.r}),count=svg("text",{y:5,"text-anchor":"middle",class:"hg-count"});
   el.style.setProperty("--hg-branch-color",color(n));
   count.textContent=n.page?"1":fmt(g.pages);el.append(top);if(!dense||!n.page)el.append(count);
   const tag=svg("text",{y:p.r+17,"text-anchor":"middle",class:"hg-label"});
   const label=n.page?(n.page.url===source.site?"Inicio":n.label):n.label;
   tag.textContent=(n.page?"": "+ ")+label.slice(0,23)+(label.length>23?"…":"");el.append(tag);
   const title=svg("title");title.textContent=n.path+" · "+g.pages+" URL · "+g.internal+" enlaces dentro";el.append(title);
   bindNode(el,n);
   nodes.append(el);nodeViews.set(n.key,el);
  }
  notice.textContent=fmt(projection.pages)+"/"+fmt(source.nodes.length)+" URL representadas · "+fmt(projection.frontier.length)+" nodos agregados · "+fmt(projection.total)+" enlaces de URL ("+fmt(projection.internal)+" dentro de los nodos) · "+fmt(shown.length)+"/"+fmt(projection.edges.length)+" conexiones entre nodos dibujadas"+(shown.length<projection.edges.length?" · Las restantes siguen en el detalle.":"")+" · "+fmt(Math.min(projection.redirects.length,edgeLimit))+"/"+fmt(projection.redirects.length)+" conexiones de redirección (amarillo) · Cuadrado: URL aislada con su cadena.";
  setZoom(zoom);
  // Preserve a selected branch through expansion and select its nearest
  // visible ancestor when it is contracted. Explicit exclusion removes focus.
  const resolved=new Set();
  for(const key of selection){
   let current=tree.index.get(key);
   if(current&&!projection.counts.get(current.key))current=null;
   while(current&&!nodeViews.has(current.key)&&!haloViews.has(current.key))current=current.parent;
   if(current)resolved.add(current.key);
  }
  showDetail(resolved);
  if(dense)scheduleBatches();
  if(hadMapFocus&&active)(nodeViews.get(active)||haloViews.get(active)?.element)?.focus({preventScroll:true});
 }
 function refresh(items){
  if(!graph)return;
  const ids=new Set(items.map(n=>n.id)),changed=source!==graph;
  hideFiles.checked=hideDownloads;hideWP.checked=hideWpContent;
  if(changed){
   source=graph;tree=hgTree(graph);excludes=new Set();expanded=baseExpanded();active=null;selection.clear();zoom=1;positions.clear();searchKey=null;search.value="";closeSuggestions();
  }
  if(!changed&&projection&&!projection.overflow&&allowedIds?.size===ids.size&&[...ids].every(id=>allowedIds.has(id)))return;
  allowedIds=ids;projection=project();
  if(projection.overflow){expanded=new Set([tree.root.key]);projection=project();}
  if(projection.overflow){notice.textContent="Demasiados hosts; reduce el filtro.";drawing.replaceChildren();return;}
  render();
 }
 // Preserve the portable viewer's detailed page-level graph as an explicit
 // alternate, while making the hierarchical map the default in both viewers.
 let classic=false;
 const standalone=typeof serverCurrent==="undefined";
 const classicToggle=button("Mapa clásico",()=>{
  classic=!classic;classicToggle.textContent=classic?"Mapa jerárquico":"Mapa clásico";
  classicToggle.setAttribute("aria-pressed",String(classic));setViewerMode("map");
 });
 classicToggle.id="hg-classic-toggle";classicToggle.classList.add("hg-classic-toggle");
 classicToggle.title="Alternar el mapa jerárquico y el mapa clásico de páginas";
 classicToggle.setAttribute("aria-pressed","false");
 classicToggle.hidden=true;
 if(standalone)document.querySelector(".graph-top").append(classicToggle);
 function isHierarchical(){return analystView==="explore"&&viewerMode==="map"&&!classic;}
 function syncVisibility(){
  const enabled=isHierarchical()&&!$("workspace").hidden;
  panel.hidden=!enabled;controls.hidden=!enabled;
  classicToggle.hidden=!standalone||analystView!=="explore"||viewerMode!=="map"||$("workspace").hidden;
  $("graph-count-help").hidden=enabled;updateInspector();
  if(enabled){
   $("graph-wrap").hidden=true;document.querySelector(".graph-tools").hidden=true;
   document.querySelector(".graph-bottom").hidden=true;$("analysis-hierarchy").hidden=true;
  }
 }
 const previousMap=renderMap,previousMode=setViewerMode,previousAnalysis=showAnalysis,previousChoose=choose,previousInspector=renderInspector;
 renderInspector=function(){previousInspector();updateInspector();};
 renderMap=function(items=filtered()){
  if(isHierarchical()){syncVisibility();refresh(items);return;}
  panel.hidden=true;controls.hidden=true;updateInspector();return previousMap(items);
 };
 setViewerMode=function(mode){previousMode(mode);syncVisibility();};
 showAnalysis=function(name){previousAnalysis(name);syncVisibility();};
 choose=function(id,reveal){
  const result=previousChoose(id,reveal);
  if(isHierarchical()&&projection&&!projection.overflow&&byId.has(id)){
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
