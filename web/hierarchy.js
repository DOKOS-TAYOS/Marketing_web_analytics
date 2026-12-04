/* Full-snapshot URL hierarchy, separate from the sampled graph layout. */
let hierarchyPrefix=[],hierarchyOffset=0,hierarchyMode="list",sitemapScale=1;
const HIERARCHY_PAGE=50;
function resetHierarchy(){hierarchyPrefix=[];hierarchyOffset=0;}
function hierarchyParts(url){const u=new URL(url);return [u.host,...u.pathname.split("/").filter(Boolean)];}
function hierarchyGroups(prefix){
 const groups=new Map(),assignment=new Map();let pages=0,internal=0;
 for(const n of filtered()){
  const parts=hierarchyParts(n.url);
  if(prefix.some((part,i)=>parts[i]!==part))continue;
  const leaf=parts.length===prefix.length,next=leaf?n.url:parts[prefix.length],key=JSON.stringify([leaf,next]);
  let g=groups.get(key);
  if(!g){g={key,label:next,leaf,id:leaf?n.id:null,parts:leaf?null:[...prefix,next],pages:0,observed:0,errors:0,internal:0,incoming:0,outgoing:0,metricPages:0,clicks:0,impressions:0};groups.set(key,g);}
  g.pages++;g.observed+=Number(n.observed);g.errors+=Number(bad(n));const m=analystData?.allPages.get(n.url);if(m){g.metricPages++;g.clicks+=m.clicks;g.impressions+=m.impressions;}assignment.set(n.id,g);pages++;
 }
 const links=new Map();
 for(const e of graph.edges){
  const source=assignment.get(e.source),target=assignment.get(e.target);
  if(!source||!target)continue;
  internal++;if(source===target){source.internal++;continue;}
  source.outgoing++;target.incoming++;const key=JSON.stringify([source.key,target.key]);
  let link=links.get(key);if(!link){link={source:source.key,target:target.key,count:0};links.set(key,link);}link.count++;
 }
 return {groups:[...groups.values()].sort((a,b)=>b.pages-a.pages||a.label.localeCompare(b.label)),links:[...links.values()],pages,internal};
}
function openHierarchyGroup(g){
 if(g.leaf){selectVisualPage(g.id,true);return;}
 hierarchyPrefix=g.parts;hierarchyOffset=0;renderHierarchy();
}
function treeChildren(groups){
 const list=text("ul",null,"site-tree");let offset=0;
 const more=text("li",null,"tree-more");
 function appendPage(){
  more.remove();
  for(const g of groups.slice(offset,offset+50)){
   const li=text("li");
   if(g.leaf){const page=rowButton(g.label,()=>selectVisualPage(g.id,true));page.title=g.label;page.dataset.pageId=g.id;page.setAttribute("aria-current",String(g.id===selected));li.append(page);}
   else{
    const branch=text("details"),caption=text("summary");caption.append(document.createTextNode(g.label+" "),text("small",fmt(g.pages)+" URL","muted"));branch.append(caption);
    branch.addEventListener("toggle",()=>{if(branch.open&&branch.children.length===1)branch.append(treeChildren(hierarchyGroups(g.parts).groups));});
    li.append(branch);
   }
   list.append(li);
  }
  offset+=50;if(offset<groups.length){more.replaceChildren(rowButton("Mostrar 50 más ("+fmt(groups.length-offset)+" restantes)",appendPage));list.append(more);}
 }
 appendPage();return list;
}
function renderHierarchy(){
 if(!graph)return;
 const data=hierarchyGroups(hierarchyPrefix),groups=data.groups,root=$("hierarchy-map");
 $("hierarchy-location").textContent=hierarchyPrefix.length?hierarchyPrefix.join(" / "):"Todos los hosts";$("analysis-hierarchy").classList.toggle("visual-mode",hierarchyMode==="visual");
 $("hierarchy-up").disabled=!hierarchyPrefix.length;$("hierarchy-root").disabled=!hierarchyPrefix.length;
 summary("hierarchy-summary",[["URL del nivel",fmt(data.pages)],["Grupos y páginas",fmt(groups.length)],["Enlaces internos al nivel",fmt(data.internal)]]);
 // The tree is based on URL prefix containment, never hyperlinks.
 const rootNode=text("div",null,"tree-root");
 rootNode.append(text("strong",hierarchyPrefix.length?hierarchyPrefix.join(" / "):"Sitio"),text("small"," · "+fmt(data.pages)+" URL","muted"),treeChildren(groups));
 root.replaceChildren(rootNode);
 root.hidden=hierarchyMode!=="list";$("hierarchy-visual").hidden=hierarchyMode!=="visual";
 $("hierarchy-list-mode").setAttribute("aria-pressed",String(hierarchyMode==="list"));$("hierarchy-visual-mode").setAttribute("aria-pressed",String(hierarchyMode==="visual"));
 if(hierarchyMode==="visual")renderVisualSitemap(data);else $("sitemap-tree").replaceChildren();
 const start=Math.min(hierarchyOffset,Math.max(0,Math.floor((groups.length-1)/HIERARCHY_PAGE)*HIERARCHY_PAGE));hierarchyOffset=start;
 $("hierarchy-count").textContent=(groups.length?start+1:0)+"–"+Math.min(start+HIERARCHY_PAGE,groups.length)+" de "+fmt(groups.length);
 $("hierarchy-prev").disabled=start===0;$("hierarchy-next").disabled=start+HIERARCHY_PAGE>=groups.length;
 table("hierarchy-table",["Grupo o página","URL","Observadas","Errores","Enlaces internos","Entrantes","Salientes"],groups.slice(start,start+HIERARCHY_PAGE).map(g=>[rowButton(g.label,()=>openHierarchyGroup(g)),g.pages,g.observed,g.errors,g.internal,g.incoming,g.outgoing]));
}
$("hierarchy-root").addEventListener("click",()=>{resetHierarchy();renderHierarchy();});
$("hierarchy-up").addEventListener("click",()=>{hierarchyPrefix.pop();hierarchyOffset=0;renderHierarchy();});
$("hierarchy-prev").addEventListener("click",()=>{hierarchyOffset=Math.max(0,hierarchyOffset-HIERARCHY_PAGE);renderHierarchy();});
$("hierarchy-next").addEventListener("click",()=>{hierarchyOffset+=HIERARCHY_PAGE;renderHierarchy();});

/* A bounded, lazy, parent-child sitemap. CSS connectors are confined to each
 * nested child list; graph.edges is not used to draw any connector. */
const SITEMAP_LIMIT=180,SITEMAP_BATCH=10;
const SITEMAP_COLORS=["#315ba9","#6950b9","#087c80","#b54468","#a56715","#25768c"];
function sitemapCount(){
 const count=$("sitemap-tree").querySelectorAll(".sitemap-card").length;
 $("sitemap-count").textContent=fmt(count)+"/"+SITEMAP_LIMIT+" tarjetas";
 return count;
}
function sitemapDetails(g){
 const path=g.leaf?g.label:(g.parts||hierarchyPrefix).join(" / ")||graph.site;
 const parts=[path,fmt(g.pages)+" URL",fmt(g.observed)+" observadas",fmt(g.errors)+" errores"];
 if(g.metricPages)parts.push(fmt(g.clicks)+" clics",fmt(g.impressions)+" impresiones",fmt(g.metricPages)+"/"+fmt(g.pages)+" URL con filas visibles de Google");
 else parts.push("Sin filas visibles de Google para este grupo");
 return parts.join(" · ");
}
let sitemapTarget=null;
function sitemapCard(g,color,initialGroups=null,rootCard=false){
 const node=text("li",null,"sitemap-node"),button=text("button",null,"sitemap-card");
 button.type="button";button.style.setProperty("--card-color",color);button.dataset.kind=g.leaf?"page":"branch";if(g.leaf&&g.id){button.dataset.pageId=g.id;button.setAttribute("aria-current",String(g.id===selected));}
 const label=text("strong",g.leaf?(byId.get(g.id)?.title||g.label):g.label,"sitemap-label");
 const metrics=g.metricPages?" · "+fmt(g.clicks)+" clics":"";
 const meta=text("small",fmt(g.pages)+" URL"+metrics,"sitemap-meta");
 button.append(label,meta);node.append(button);
 const detail=sitemapDetails(g);
 button.title=detail;button.setAttribute("aria-label",detail+(g.leaf?". Seleccionar página.":". Expandir o contraer."));
 const show=()=>{$("sitemap-info").textContent=detail;};
 button.addEventListener("pointerenter",show);button.addEventListener("focus",show);
 if(g.leaf){button.addEventListener("click",()=>{show();selectVisualPage(g.id,true,false);});return node;}
 button.setAttribute("aria-expanded","false");const sign=text("span","+","sitemap-sign");sign.setAttribute("aria-hidden","true");button.append(sign);
 function expand(){
  if(button.getAttribute("aria-expanded")==="true"){
   node.querySelector(":scope > .sitemap-children")?.remove();button.setAttribute("aria-expanded","false");sign.textContent="+";sitemapCount();return;
  }
  let groups=initialGroups||hierarchyGroups(g.parts).groups;const children=text("ul",null,"sitemap-children");
  let targetBranch=false;if(sitemapTarget){const parts=hierarchyParts(sitemapTarget.url),index=groups.findIndex(child=>child.leaf?child.id===sitemapTarget.id:child.parts.every((part,i)=>part===parts[i]));targetBranch=index>=0;if(index>0)groups=[groups[index],...groups.slice(0,index),...groups.slice(index+1)];}
  let offset=0;const more=text("li",null,"sitemap-more"),next=text("button");next.type="button";more.append(next);
  function appendBatch(){
   more.remove();
   const remaining=SITEMAP_LIMIT-sitemapCount(),count=Math.min(sitemapTarget&&targetBranch?1:SITEMAP_BATCH,Math.max(0,remaining),groups.length-offset);
   for(const [i,child] of groups.slice(offset,offset+count).entries())children.append(sitemapCard(child,rootCard?SITEMAP_COLORS[(offset+i+1)%SITEMAP_COLORS.length]:color));
   offset+=count;
   if(offset<groups.length){next.textContent="Mostrar "+Math.min(SITEMAP_BATCH,groups.length-offset)+" más · "+fmt(groups.length-offset)+" pendientes";next.title="Si se alcanza el límite de tarjetas, contrae otras ramas o entra en una sección desde la tabla.";children.append(more);}
   if(!count&&offset<groups.length)$("sitemap-info").textContent="Límite de tarjetas alcanzado. Contrae otra rama para seguir desplegando.";
   sitemapCount();
  }
  next.addEventListener("click",appendBatch);
  node.append(children);button.setAttribute("aria-expanded","true");sign.textContent="−";appendBatch();
 }
 button.addEventListener("click",()=>{show();expand();});button.addEventListener("dblclick",()=>{const exact=filtered().filter(n=>{const parts=hierarchyParts(n.url);return !new URL(n.url).search&&parts.length===g.parts.length&&g.parts.every((part,i)=>part===parts[i]);});if(exact.length===1)selectVisualPage(exact[0].id,true);});
 if(sitemapTarget){const parts=hierarchyParts(sitemapTarget.url);if(g.parts.every((part,i)=>part===parts[i]))node.dataset.targetBranch="true";}
 return node;
}
function renderVisualSitemap(data){
 const root=$("sitemap-tree"),groups=data.groups;root.replaceChildren();
 $("sitemap-info").textContent="";$("sitemap-info").title="Clic: desplegar. Doble clic: abrir página. Ctrl+rueda: zoom.";
 const list=text("ul",null,"sitemap-root");
 const single=!hierarchyPrefix.length&&groups.length===1&&!groups[0].leaf;
 const g=single?groups[0]:{label:hierarchyPrefix.at(-1)||"Sitio",parts:hierarchyPrefix.slice(),leaf:false,pages:data.pages,observed:groups.reduce((a,b)=>a+b.observed,0),errors:groups.reduce((a,b)=>a+b.errors,0),metricPages:groups.reduce((a,b)=>a+b.metricPages,0),clicks:groups.reduce((a,b)=>a+b.clicks,0),impressions:groups.reduce((a,b)=>a+b.impressions,0)};
 list.append(sitemapCard(g,SITEMAP_COLORS[0],single?null:groups,true));root.append(list);
 root.querySelector(".sitemap-card").click();sitemapCount();
}
for(const [id,mode] of [["hierarchy-list-mode","list"],["hierarchy-visual-mode","visual"]])$(id).addEventListener("click",()=>setViewerMode(mode));
$("sitemap-collapse").addEventListener("click",()=>{const root=$("sitemap-tree").querySelector(".sitemap-card");if(root?.getAttribute("aria-expanded")==="true")root.click();});
function setSitemapScale(value){sitemapScale=Math.max(.45,Math.min(2.5,value));$("sitemap-tree").style.setProperty("--sitemap-scale",String(sitemapScale));$("sitemap-zoom").textContent=Math.round(100*sitemapScale)+"%";}
$("sitemap-smaller").addEventListener("click",()=>setSitemapScale(sitemapScale-.1));
$("sitemap-larger").addEventListener("click",()=>setSitemapScale(sitemapScale+.1));
$("sitemap-reset-size").addEventListener("click",()=>setSitemapScale(1));
function sitemapMatches(){
 const q=$("sitemap-search").value.trim().toLowerCase();if(!q||!graph)return [];
 const exact=byId.get(byURL.get($("sitemap-search").value.trim())),matches=[];if(exact&&hierarchyPrefix.every((part,i)=>hierarchyParts(exact.url)[i]===part))matches.push(exact);
 const allowed=filtered();if(exact&&!allowed.includes(exact))matches.length=0;for(const n of allowed){if(n!==exact&&(n.url+" "+(n.title||"")).toLowerCase().includes(q)&&hierarchyPrefix.every((part,i)=>hierarchyParts(n.url)[i]===part))matches.push(n);if(matches.length>=12)break;}return matches;
}
function locateSitemap(n){
 choose(n.id,true);sitemapTarget=n;try{
  renderVisualSitemap(hierarchyGroups(hierarchyPrefix));
  let branch=$("sitemap-tree").querySelector(".sitemap-root > li");
  while(branch){
   const b=branch.querySelector(":scope > .sitemap-card");
   if(b.dataset.pageId===n.id)break;
   if(b.getAttribute("aria-expanded")==="false")b.click();
   const children=branch.querySelector(":scope > .sitemap-children");
   branch=children&&[...children.children].find(el=>el.querySelector(":scope > .sitemap-card")?.dataset.pageId===n.id||el.dataset.targetBranch==="true");
  }
  const b=branch?.querySelector(":scope > .sitemap-card");if(b?.dataset.pageId===n.id){b.scrollIntoView({block:"center",inline:"center"});b.focus({preventScroll:true});}else $("sitemap-info").textContent="Ruta demasiado extensa para el límite visual; entra en una sección desde la tabla.";
 }finally{sitemapTarget=null;}
 $("sitemap-suggestions").hidden=true;
}
function sitemapSuggestions(){
 const root=$("sitemap-suggestions"),items=sitemapMatches();root.replaceChildren(...items.map(n=>rowButton(n.url,()=>{ $("sitemap-search").value=n.url;locateSitemap(n);})));
 root.hidden=!items.length;
}
$("sitemap-search").addEventListener("input",sitemapSuggestions);
$("sitemap-search").addEventListener("keydown",e=>{if(e.key==="Escape")$("sitemap-suggestions").hidden=true;if(e.key==="Enter"){e.preventDefault();$("sitemap-find").click();}});
$("sitemap-find").addEventListener("click",()=>{const items=sitemapMatches(),exact=items.find(n=>n.url===$("sitemap-search").value.trim());if(exact||items.length)locateSitemap(exact||items[0]);else $("sitemap-info").textContent="No hay páginas coincidentes en la raíz actual.";});
$("sitemap-scroll").addEventListener("wheel",e=>{
 e.preventDefault();const frame=$("sitemap-scroll"),factor=e.deltaMode===1?16:e.deltaMode===2?frame.clientHeight:1;
 if(e.ctrlKey||e.metaKey){const rect=frame.getBoundingClientRect(),x=e.clientX-rect.left,y=e.clientY-rect.top,old=sitemapScale,left=frame.scrollLeft,top=frame.scrollTop;setSitemapScale(old*Math.exp(-e.deltaY*factor*.002));const ratio=sitemapScale/old;frame.scrollLeft=(left+x)*ratio-x;frame.scrollTop=(top+y)*ratio-y;}
 else{frame.scrollLeft+=(e.shiftKey?e.deltaY:e.deltaX)*factor;frame.scrollTop+=(e.shiftKey?0:e.deltaY)*factor;}
},{passive:false});

/* Replace permanent explanatory prose with accessible contextual help.
 * Coverage, privacy and actual error/status notices stay visible. */
let helpCounter=0;
function contextualHelp(message,label="Ayuda"){
 const wrap=text("span",null,"context-help"),button=text("button","?","help-button"),tip=text("span",message,"help-content");
 const id="context-help-"+(++helpCounter);tip.id=id;tip.setAttribute("role","tooltip");
 button.type="button";button.setAttribute("aria-label",label);button.setAttribute("aria-describedby",id);button.setAttribute("aria-expanded","false");
 button.addEventListener("click",()=>button.setAttribute("aria-expanded",String(button.getAttribute("aria-expanded")!=="true")));
 button.addEventListener("keydown",e=>{if(e.key==="Escape"){button.setAttribute("aria-expanded","false");button.blur();}});
 wrap.append(button,tip);return wrap;
}
for(const heading of document.querySelectorAll(".analysis-heading > div:first-child")){
 const p=heading.querySelector("p.muted"),h=heading.querySelector("h2");if(p&&h){h.append(contextualHelp(p.textContent,"Ayuda: "+h.textContent));p.remove();}
}
const chartHelp=$("history-chart-help");if(chartHelp)chartHelp.replaceWith(contextualHelp(chartHelp.textContent,"Interpretar la gráfica"));
const mapHelp=document.querySelector(".graph-bottom > p.muted");
if(mapHelp)mapHelp.replaceWith(contextualHelp(mapHelp.textContent,"Ayuda del mapa de enlaces"));
for(const id of ["history-breakdown","history-compare"]){const section=$(id),p=section.querySelector("p.muted");if(p){p.replaceWith(contextualHelp(p.textContent,"Ayuda de series de evolución"));}}
for(const [id,message] of Object.entries({
 size:"Tamaño relativo según enlaces entrantes o métricas de Google. No cambia con el zoom.",
 "node-color":"Color por prefijo de URL o estado HTTP, no similitud semántica.",
 "layout-mode":"Grupos por jerarquía URL o distribución por fuerzas.",
 "zoom-slider":"Zoom del mapa; Ctrl + rueda amplía hacia el cursor. La rueda sola desplaza.",
 "term-page-input":"Selecciona una o varias URL exactas para restringir las consultas.",
 "history-scope":"Elige propiedad, página, consulta o comparación de series.",
 "history-metric":"CTR es clics entre impresiones; posición media ponderada por impresiones.",
 "breakdown-order":"Ordena las consultas de la URL seleccionada, sin modificar los datos.",
 "route-mode":"Sigue hipervínculos dirigidos o ignora su dirección al calcular distancia.",
 "audit-kind":"Filtra indicios de revisión; no son diagnósticos concluyentes.",
 "report-print":"Informe visual local. Selecciona Guardar como PDF en el diálogo de impresión.",
 "report-docx":"Documento Word editable con tablas y gráficas PNG.",
 "sitemap-smaller":"Reduce las tarjetas del mapa visual, sin cambiar el contenido.",
 "sitemap-larger":"Aumenta las tarjetas del mapa visual, sin cambiar el contenido."
})){const el=$(id);if(el){el.title=message;el.setAttribute("aria-description",message);const label=el.closest("label");if(label)label.title=message;}}
document.addEventListener("click",e=>{for(const b of document.querySelectorAll(".help-button[aria-expanded=true]"))if(!b.parentElement.contains(e.target))b.setAttribute("aria-expanded","false");});
