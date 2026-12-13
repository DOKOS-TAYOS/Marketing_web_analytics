
"use strict";
const $=id=>document.getElementById(id), NS="http://www.w3.org/2000/svg";
const text=(tag,value,cls)=>{const e=document.createElement(tag);e.textContent=value??"";if(cls)e.className=cls;return e;};
const svg=(tag,attrs={})=>{const e=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));return e;};
function controlIcon(name){const paths={history:"M3 19V5m0 14h18M6 14l4-4 4 2 6-7",plus:"M12 5v14M5 12h14",map:"M12 2v3m0 14v3M2 12h3m14 0h3M12 5a7 7 0 1 1 0 14 7 7 0 0 1 0-14",external:"M13 5h6v6m0-6-9 9m7-2v7H5V7h7",close:"m6 6 12 12M18 6 6 18"};const el=svg("svg",{viewBox:"0 0 24 24",fill:"none",stroke:"currentColor","stroke-width":1.8,"stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":"true"});el.append(svg("path",{d:paths[name]}));return el;}
const integer=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
const safeText=x=>x==null||typeof x==="string";
const dateOK=x=>typeof x==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(x)&&Number.isFinite(Date.parse(x+"T00:00:00Z"))&&new Date(x+"T00:00:00Z").toISOString().slice(0,10)===x;
const fmt=x=>x==null?"—":Number(x).toLocaleString("es-ES",{maximumFractionDigits:2});
const ctr=x=>x==null?"—":(x*100).toLocaleString("es-ES",{maximumFractionDigits:2})+"%";
// Count whitespace-separated words without altering the original query.
function queryWordCount(query){return query.match(/\S+/gu)?.length??0;}
function queryLengthHeader(th,ascending,onSort){
 th.scope="col";th.setAttribute("aria-sort",ascending===null?"none":ascending?"ascending":"descending");
 const button=text("button","Longitud"+(ascending===null?"":ascending?" ↑":" ↓"),"sort-header");
 button.type="button";button.title="Número de palabras de la consulta";button.addEventListener("click",()=>onSort(ascending===null?false:!ascending));th.replaceChildren(button);
}
const MAX_FILE=512*1024*1024,MAX_DB_FILE=256*1024*1024,MAX_NODES=1000000,MAX_EDGES=2000000,MAP_LIMIT=220,MAP_EDGES=2500,MAP_FOCUS_NEIGHBORS=80,PAGE_SIZE=60;
let graph=null,rawGraph=null,pageIdentity=null,byId=new Map(),byURL=new Map(),incoming=new Map(),outgoing=new Map(),selected=null,offset=0,tab="detail",metrics=new Map(),queries=new Map(),analytics=null,db=null,SQL=null,graphName="",dbName="",loading=false;
let analystData=null;
let visible=[],coords=new Map(),nodeElements=new Map(),edgeElements=[],focusId=null,view=[0,0,1000,800],homeView=[0,0,1000,800],drag=null,hovering=false,manualPositions=new Map(),suppressClick=null;
function setTheme(dark){document.documentElement.dataset.theme=dark?"dark":"light";const b=$("theme-toggle");b.setAttribute("aria-pressed",String(dark));b.title=dark?"Activar modo claro":"Activar modo nocturno";b.setAttribute("aria-label",b.title);b.querySelector(".theme-moon").hidden=dark;b.querySelector(".theme-sun").hidden=!dark;try{localStorage.setItem("mwa-theme",dark?"dark":"light");}catch{}}
let initialTheme=false;try{initialTheme=localStorage.getItem("mwa-theme")==="dark";}catch{}setTheme(initialTheme);$("theme-toggle").addEventListener("click",()=>setTheme(document.documentElement.dataset.theme!=="dark"));
function status(message,error=false){$("status").hidden=!message;$("status").textContent=message;$("status").dataset.error=String(error);}
function info(){status("");const coverage=$("coverage-brief");coverage.hidden=!analytics;coverage.textContent=analytics?analytics.coverage.length+"/"+analytics.days+" d":"";coverage.title=analytics?analytics.coverage.length+"/"+analytics.days+" días recogidos · "+analytics.capped+" limitados · "+analytics.unmatched+" URL sin correspondencia en el grafo":"";coverage.classList.toggle("partial",!!analytics&&(analytics.capped>0||analytics.coverage.length<analytics.days));$("site").title=[graphName,dbName,graph?.crawl?.stop_reason,analytics?analytics.coverage.length+"/"+analytics.days+" días recogidos · "+analytics.capped+" limitados · "+analytics.unmatched+" URL sin correspondencia":""].filter(Boolean).join(" · ");}
function validateURL(value){if(typeof value!=="string"||value.length>8192||!/^[\x21-\x7e]+$/.test(value)||value.includes("\\")||value.includes("#"))throw Error("URL inválida.");let u;try{u=new URL(value);}catch{throw Error("URL inválida.");}if(!["http:","https:"].includes(u.protocol)||u.username||u.password||u.port)throw Error("URL no admitida.");return u;}
function safeWebURL(value){try{return validateURL(value).href;}catch{return null;}}
function externalPageLink(url,caption=url){
 const href=safeWebURL(url);if(!href)return text("span",caption??"—");
 const a=text("a",caption,"external-page");a.href=href;a.target="_blank";a.rel="noopener noreferrer";a.referrerPolicy="no-referrer";a.title="Abrir en navegador: "+url;return a;
}
let redirectIndex=new Map();
function buildRedirectIndex(g){
 const index=new Map(),acquisitions=g.crawl?.acquisitions;
 if(!Array.isArray(acquisitions)||acquisitions.length>100000)return index;
 for(const acquisition of acquisitions){
  if(!Array.isArray(acquisition?.redirects)||acquisition.redirects.length>20)continue;
  for(const hop of acquisition.redirects){
   if(!safeWebURL(hop?.source)||![301,302,303,307,308].includes(hop.status))continue;
   const target=safeWebURL(hop.target)?hop.target:null;
   if(!index.has(hop.source))index.set(hop.source,new Map());
   index.get(hop.source).set(JSON.stringify([hop.status,target]),{status:hop.status,target});
  }
 }
 return index;
}
function redirectHops(url){return [...(redirectIndex.get(url)?.values()||[])];}
function redirectTargets(url){return [...new Set(redirectHops(url).map(h=>h.target).filter(Boolean))];}
function redirectDetails(url){
 const root=text("div",null,"redirect-details"),hops=redirectHops(url);
 if(!hops.length)return root;
 for(const hop of hops.slice(0,10)){const line=text("div",null,"redirect-line");line.append(text("span",hop.status+" → "),hop.target?externalPageLink(hop.target):text("span","Destino no disponible"));root.append(line);}
 if(hops.length>10)root.append(text("small","+"+(hops.length-10)+" destinos registrados","muted"));
 return root;
}
function validateGraph(g,projected=false){
 if(!g||g.schema_version!==1||!Array.isArray(g.nodes)||!Array.isArray(g.edges)||!g.nodes.length||g.nodes.length>MAX_NODES||g.edges.length>MAX_EDGES)throw Error("Versión o tamaño del grafo no admitidos.");
 const seedHost=validateURL(g.site).hostname,hosts=g.allowed_hosts??[seedHost];
 if(!Array.isArray(hosts)||hosts.length>33||!hosts.includes(seedHost)||new Set(hosts).size!==hosts.length)throw Error("Alcance del grafo inválido.");
 const ids=new Map(),urls=new Set(),ins=new Map(),outs=new Map();let observed=0,seed=null;
 for(const n of g.nodes){
  if(!n||typeof n.id!=="string"||!/^[a-f0-9]{64}$/.test(n.id)||ids.has(n.id)||urls.has(n.url)||!hosts.includes(validateURL(n.url).hostname)||typeof n.observed!=="boolean"||!(n.status==null||integer(n.status,100,599))||!(n.depth==null||integer(n.depth,0,MAX_NODES-1))||!["title","description","canonical","robots","error","language"].every(k=>safeText(n[k]))||!(n.h1==null||(Array.isArray(n.h1)&&n.h1.every(x=>typeof x==="string"))))throw Error("Nodo inválido o duplicado.");
  if(n.canonical!=null)validateURL(n.canonical);
  if(!n.observed&&["title","description","canonical","robots","error","language","status","h1"].some(k=>n[k]!=null))throw Error("Metadatos sin observación.");
  ids.set(n.id,n);urls.add(n.url);ins.set(n.id,[]);outs.set(n.id,[]);if(n.observed)observed++;if(n.url===g.site)seed=n;
 }
 if(!seed||g.coverage?.observed!==observed||g.coverage?.discovered!==g.nodes.length)throw Error("Cobertura o semilla inválida.");
 const seen=new Set();for(const e of g.edges){if(!e||!ids.has(e.source)||!ids.has(e.target)||!ids.get(e.source).observed||e.type!=="hyperlink"||!integer(e.count,1,projected?MAX_EDGES*2000000:2000000)||seen.has(e.source+e.target))throw Error("Enlace inválido o duplicado.");seen.add(e.source+e.target);ins.get(e.target).push(e);outs.get(e.source).push(e);}
 const d=new Map([[seed.id,0]]),queue=[seed.id];for(let i=0;i<queue.length;i++)for(const e of outs.get(queue[i]))if(!d.has(e.target)){d.set(e.target,d.get(queue[i])+1);queue.push(e.target);}
 if(g.nodes.some(n=>(n.depth??null)!==(d.get(n.id)??null)))throw Error("Profundidad inconsistente con los enlaces.");
 return {ids,ins,outs,seed};
}
function pageIdentityURL(url){return pageIdentity?.resolve(url)??url;}
function pageMatches(url,title,query){
 return (url+" "+(title||"")).toLowerCase().includes(query)||
  (pageIdentity?.aliasesByPage.get(url)||[]).some(alias=>alias.toLowerCase().includes(query));
}
function short(n){return n.url.startsWith(graph.site)&&graph.site.endsWith("/")?"/"+n.url.slice(graph.site.length):n.url;}
function label(n){return n.title||short(n);}
function bad(n){return !!n.error||n.status>=400;}
function count(n){return incoming.get(n.id)?.length||0;}
let hideDownloads=false,hideWpContent=false;
function wpContentURL(url){return /(?:^|\/)wp-content(?:\/|$)/i.test(new URL(url).pathname);}
function setWpContentFilter(value){hideWpContent=value;$("hide-wp-content").checked=value;}
function downloadURL(url){
 const path=new URL(url).pathname.toLowerCase();
 return /(?:^|\/)(?:downloads?|descargas?)(?:\/|$)/.test(path)||/\.(?:pdf|zip|rar|7z|tar|gz|docx?|xlsx?|pptx?|csv|png|jpe?g|gif|webp|svg|mp[34]|avi|mov|exe|msi|dmg|apk)$/i.test(path);
}
function setDownloadFilter(value){hideDownloads=value;$("hide-downloads").checked=value;}
function filtered(){
 const q=$("search").value.toLowerCase(),s=$("state").value,order=$("sort").value;
 return graph.nodes.filter(n=>(!hideDownloads||n.url===graph.site||!downloadURL(n.url))&&(!hideWpContent||n.url===graph.site||!wpContentURL(n.url))&&(!q||pageMatches(n.url,n.title,q))&&(s==="all"||s==="error"&&bad(n)||s==="observed"&&n.observed||s==="unknown"&&!n.observed||s==="redirect"&&([301,302,303,307,308].includes(n.status)||redirectIndex.has(n.url))||s==="gone"&&[404,410].includes(n.status)||s==="collected"&&Array.isArray(n.discovery_sources)&&n.discovery_sources.includes("collected"))).sort((a,b)=>{
 const diff=order==="links"?count(b)-count(a):order==="outgoing"?outgoing.get(b.id).length-outgoing.get(a.id).length:order==="depth"?(a.depth??Infinity)-(b.depth??Infinity):order==="position"?(metrics.get(a.id)?.position??Infinity)-(metrics.get(b.id)?.position??Infinity):order==="url"?0:(metrics.get(b.id)?.[order]??-1)-(metrics.get(a.id)?.[order]??-1);return diff||a.url.localeCompare(b.url);
 });
}
function action(caption,id){const b=text("button",caption,"neighbor");b.type="button";b.addEventListener("click",()=>choose(id,true));return b;}
function facts(entries){const dl=text("dl",null,"facts");for(const [key,value] of entries){const d=text("div",null,"fact");const dd=text("dd");dd.append(value instanceof Node?value:document.createTextNode(value==null?"—":String(value)));d.append(text("dt",key),dd);dl.append(d);}return dl;}
function metricGrid(items){const e=text("div",null,"metric-grid");for(const [k,v] of items){const d=text("div",null,"metric");d.append(text("span",k),text("strong",v));e.append(d);}return e;}
function renderList(items=filtered()){
 offset=Math.min(offset,Math.max(0,Math.floor((items.length-1)/PAGE_SIZE)*PAGE_SIZE));const target=$("pages");target.replaceChildren();
 for(const n of items.slice(offset,offset+PAGE_SIZE)){const b=text("button",null,"page-item");b.type="button";b.dataset.id=n.id;b.title=n.url;b.setAttribute("aria-current",String(n.id===selected));b.append(text("strong",short(n)),text("span",n.status??"—","tag"+(bad(n)?" error":"")));if(n.title)b.append(text("small",n.title));const m=metrics.get(n.id);if(m)b.append(text("small",fmt(m.clicks)+" clics · "+fmt(m.impressions)+" impr."));b.addEventListener("click",()=>selectVisualPage(n.id,false));b.addEventListener("pointerenter",()=>highlight(n.id));b.addEventListener("pointerleave",()=>highlight(selected));const item=text("div",null,"page-list-entry");const link=externalPageLink(n.url,"↗");link.classList.add("open-page-icon");link.setAttribute("aria-label","Abrir en navegador: "+n.url);item.append(b,link);target.append(item);}
 if(!items.length)target.append(text("p","No hay páginas coincidentes.","empty"));
 $("page-count").textContent=(items.length?offset+1:0)+"–"+Math.min(offset+PAGE_SIZE,items.length)+" de "+items.length;
 $("prev").disabled=offset===0;$("next").disabled=offset+PAGE_SIZE>=items.length;
}
function choose(id,reveal){
 if(!byId.has(id))return;if(routeMap&&!routeMap.nodes.includes(id)){routeMap=null;$("exit-route-map").hidden=true;coords=new Map();}selected=id;let items=filtered();
 if(!items.some(n=>n.id===id)){if(!reveal)return;if(hideDownloads&&downloadURL(byId.get(id).url))setDownloadFilter(false);if(hideWpContent&&wpContentURL(byId.get(id).url))setWpContentFilter(false);$("search").value="";$("state").value="all";items=filtered();}
 if(reveal){const i=items.findIndex(n=>n.id===id);offset=Math.floor(i/PAGE_SIZE)*PAGE_SIZE;renderList(items);}
 else for(const b of $("pages").querySelectorAll("button[data-id]"))b.setAttribute("aria-current",String(b.dataset.id===id));
 if(viewerMode==="map"){if(!coords.has(id))renderMap(items);else highlight(id);}renderInspector();
}
$("sidebar-toggle").addEventListener("click",()=>{const workspace=$("workspace"),button=$("sidebar-toggle"),collapsed=workspace.classList.toggle("sidebar-collapsed");button.setAttribute("aria-expanded",String(!collapsed));button.setAttribute("aria-label",collapsed?"Expandir panel de páginas":"Contraer panel de páginas");button.title=button.getAttribute("aria-label");button.textContent=collapsed?"›":"‹";});
function renderInspector(){
 const n=byId.get(selected),head=$("selected"),target=$("inspector");head.replaceChildren();target.replaceChildren();
 if(!n){head.append(text("p","Selecciona una página.","muted"));return;}
 const urlLine=text("div",null,"selection-url"),link=externalPageLink(n.url),actions=text("span",null,"selection-actions");
 const open=externalPageLink(n.url,"");open.append(controlIcon("external"));open.classList.add("icon-action","inspector-open");open.setAttribute("aria-label","Abrir página en otra pestaña: "+n.url);
 actions.append(open,historyPageButton(n.url));urlLine.append(link,actions);head.append(text("div",label(n),"selection-title"),urlLine);
 for(const b of document.querySelectorAll("[data-tab]"))b.setAttribute("aria-pressed",String(b.dataset.tab===tab));
 const m=metrics.get(n.id);
 if(tab==="detail"){
  target.append(metricGrid([["HTTP",n.status??"—"],["Profundidad",n.depth??"—"],["Entrantes",count(n)],["Salientes",outgoing.get(n.id).length]]));
  if(analytics)target.append(metricGrid([["Clics",fmt(m?.clicks)],["Impresiones",fmt(m?.impressions)],["CTR",ctr(m?.ctr)],["Posición",fmt(m?.position)]]));
  target.append(facts([["Observación",n.observed?"Observada":"Solo descubierta"],["Descripción",n.description],["H1",n.h1?.join("\n")],["Canonical",n.canonical?externalPageLink(n.canonical):null],["Variantes agrupadas",pageIdentity?.aliasesByPage.get(n.url)?.length||null],["Robots",n.robots],["Error de adquisición",n.error]].filter(([k,v])=>k==="Observación"||v!=null&&v!=="")));
  const aliases=pageIdentity?.aliasesByPage.get(n.url)||[];if(aliases.length){const details=text("details");details.append(text("summary","URL alternativas de esta página"));for(const alias of aliases.slice(0,20)){const line=text("div");line.append(externalPageLink(alias));details.append(line);}if(aliases.length>20)details.append(text("small","+"+(aliases.length-20)+" variantes"));target.append(details);}
  if(redirectHops(n.url).length||[301,302,303,307,308].includes(n.status)){target.append(text("h3","Redirecciones observadas"));if(redirectHops(n.url).length)target.append(redirectDetails(n.url));else target.append(text("p","El snapshot no contiene el destino de esta redirección.","muted"));}
 }else if(tab==="neighbors"){
  for(const [heading,edges,key] of [["Entrantes",incoming.get(n.id),"source"],["Salientes",outgoing.get(n.id),"target"]]){
   target.append(text("h3",heading+" · "+edges.length));const list=text("div"),pager=text("div",null,"analysis-pager");target.append(list,pager);
   let offset=0;const prev=text("button","Anterior"),next=text("button","Siguiente"),caption=text("span");prev.type=next.type="button";pager.append(prev,caption,next);
   function draw(){list.replaceChildren(...edges.slice(offset,offset+100).map(e=>action(short(byId.get(e[key]))+" · "+e.count+" enlaces",e[key])));caption.textContent=(edges.length?offset+1:0)+"–"+Math.min(offset+100,edges.length)+" de "+edges.length;prev.disabled=offset===0;next.disabled=offset+100>=edges.length;pager.hidden=edges.length<=100;}
   prev.addEventListener("click",()=>{offset=Math.max(0,offset-100);draw();});next.addEventListener("click",()=>{offset+=100;draw();});draw();
  }
 }else if(tab==="analytics"){
  if(!analytics){target.append(text("p","Abre el SQLite, elige la propiedad y aplica las fechas.","empty"));return;}
  target.append(text("p",analytics.start+" / "+analytics.end+" · "+analytics.coverage.length+"/"+analytics.days+" días · "+analytics.capped+" limitados","notice"));
  if(!m){target.append(text("p","Sin filas devueltas para esta URL. No equivale a cero.","empty"));return;}
  target.append(metricGrid([["Clics",fmt(m.clicks)],["Impresiones",fmt(m.impressions)],["CTR",ctr(m.ctr)],["Posición",fmt(m.position)]]));
  target.append(text("h3","Consultas de la página"));
  const table=text("table",null,"small-table"),headRow=text("tr"),lengthHead=text("th");
  headRow.append(text("th","Consulta"),lengthHead,text("th","Clics"),text("th","Impr."));
  const head=text("thead"),body=text("tbody");head.append(headRow);table.append(head,body);
  const rows=[...(queries.get(n.id)||new Map())].map(([q,v])=>({q,v,length:queryWordCount(q)})).sort((a,b)=>b.v.impressions-a.v.impressions);
  function renderPageQueries(ascending=null){
   queryLengthHeader(lengthHead,ascending,renderPageQueries);
   const ordered=ascending===null?rows:[...rows].sort((a,b)=>(ascending?1:-1)*(a.length-b.length));
   body.replaceChildren(...ordered.slice(0,50).map(({q,v,length})=>{const tr=text("tr");for(const cell of [q,length,fmt(v.clicks),fmt(v.impressions)])tr.append(text("td",cell));return tr;}));
  }
  renderPageQueries();target.append(table,text("p",Math.min(rows.length,50)+"/"+rows.length+" consultas visibles","muted"));
 }else{
  target.append(contextualHelp("Indicios para revisar, no diagnósticos. Los datos ausentes y la cobertura parcial no prueban problemas.","Sobre los indicios"));
  const signals=[];for(const p of graph.nodes){const x=metrics.get(p.id);if(p.status>=400&&count(p))signals.push([p,"HTTP "+p.status]);else if(p.observed&&p.status===200&&p.depth==null)signals.push([p,"No alcanzada por enlaces observados"]);else if(p.observed&&p.status===200&&p.depth>=4)signals.push([p,"Profundidad "+p.depth]);if(analytics&&analytics.coverage.length===analytics.days&&!analytics.capped&&p.observed&&p.status===200&&!p.error&&x?.impressions>=100&&x.ctr<=.02&&x.position>=4&&x.position<=20)signals.push([p,"Revisar CTR "+ctr(x.ctr)]);}
  target.append(text("h3",signals.length+" indicios"));for(const [p,s] of signals.slice(0,100)){const b=action(s+" · "+short(p),p.id);b.classList.add("review-item");target.append(b);}if(signals.length>100)target.append(text("p","Primeros 100 indicios.","muted"));
 }
}
function hash(n){let v=2166136261;for(const c of n)v=Math.imul(v^c.charCodeAt(0),16777619);return (v>>>0)/4294967295;}
function radius(n,max){const mode=$("size").value,v=mode==="uniform"?1:mode==="links"?count(n):metrics.get(n.id)?.[mode];return mode==="uniform"?12:v==null?10:10+12*Math.sqrt(v/max);}
const GROUP_COLORS=["#2864b5","#16836e","#9851b2","#b87415","#177eaa","#bf4778","#6269c5","#6b8222","#a3582b","#008a91","#73552d","#526578"];
// Match the site's URL hierarchy rather than infer topics from dense navigation links.
let sectionGraph=null,sectionKeys=new Map(),sectionPalette=new Map();
function sectionKey(n){
 if(sectionGraph!==graph){
  sectionGraph=graph;sectionKeys=new Map();const parts=new Map(),counts=new Map();
  for(const node of graph?.nodes||[]){const u=new URL(node.url),segments=u.pathname.split("/").filter(Boolean),base=u.host,first=segments[0]||"",language=/^[a-z]{2}(?:-[a-z]{2})?$/i.test(first)&&segments.length>1,group=base+"/"+(language?segments.slice(0,2).join("/"):first);parts.set(node.id,{base,group,first,language});counts.set(group,(counts.get(group)||0)+1);}
  const totals=new Map();for(const [id,{base,group,first,language}] of parts){const key=!first?base+"/":(counts.get(group)>1?group:base+"/"+(language?first+"/":"")+"(otras)");sectionKeys.set(id,key);totals.set(key,(totals.get(key)||0)+1);}
  sectionPalette=new Map([...totals].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])).map(([key],i)=>[key,GROUP_COLORS[i%GROUP_COLORS.length]]));
 }
 return sectionKeys.get(n.id)||new URL(n.url).host+"/";
}
function sectionColors(){
 const enabled=$("node-color").value==="section";if(graph?.nodes.length)sectionKey(graph.nodes[0]);const colors=sectionPalette;
 const shown=new Map();for(const n of visible){const key=sectionKey(n);shown.set(key,(shown.get(key)||0)+1);}const shownRank=[...shown].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]));
 const legend=$("section-legend"),toggle=$("node-color-toggle");legend.replaceChildren();legend.hidden=!enabled;toggle.setAttribute("aria-pressed",String(!enabled));toggle.querySelector("span").textContent=enabled?"Sección":"HTTP";toggle.title=enabled?"Color por sección web; pulsar para estado HTTP":"Color por estado HTTP; pulsar para sección web";toggle.setAttribute("aria-label",toggle.title);
 for(const [key,n] of shownRank){const s=text("span");const dot=text("i",null,"section-dot");dot.style.backgroundColor=colors.get(key);s.append(dot,document.createTextNode(key+" ("+n+")"));legend.append(s);}
 for(const halo of $("clusters").children){const color=enabled?colors.get(halo.getAttribute("data-section")):null;if(color){halo.style.fill=color;halo.style.stroke=color;}else{halo.style.removeProperty("fill");halo.style.removeProperty("stroke");}}
 for(const n of visible){const el=nodeElements.get(n.id);if(enabled&&n.observed&&!bad(n)){el.style.fill=colors.get(sectionKey(n));el.classList.add("section-colored");}else{el.style.removeProperty("fill");el.classList.remove("section-colored");}}
}
// Layout coordinates stay fixed; symbol dimensions are independent of zoom.
let mapUnit=1,symbolScale=1,geometryScale=0,lastLayoutMode=null,layoutHadSize=false;
let mapAdmitted=new Set(),focusCache=null,focusCountText="";
function fitSymbolScale(bounds){
 const scale=mapScale(bounds);if(!scale)return 1;
 const points=[...coords.values()];let ratio=1;
 for(let i=0;i<points.length;i++)for(let j=i+1;j<points.length;j++){
  const a=points[i],b=points[j];if(a.fixed||b.fixed)continue;
  const distance=Math.hypot(a.x-b.x,a.y-b.y);
  if(distance>0)ratio=Math.min(ratio,.86*distance*scale/(a.baseRadius+b.baseRadius+2));
 }
 return Math.max(.18,Math.min(1,ratio));
}
function mapScale(bounds=view){
 const rect=$("map").getBoundingClientRect();
 return Math.min(rect.width/bounds[2],rect.height/bounds[3]);
}
function syncMapGeometry(){
 const scale=mapScale();if(!scale||scale===geometryScale)return;
 geometryScale=scale;mapUnit=1/scale;
 for(const [id,el] of nodeElements){const p=coords.get(id);p.r=p.baseRadius*symbolScale*mapUnit;el.setAttribute("r",p.r);}
 for(const [id,size] of [["arrow",7],["arrow-active",8]]){
  const marker=$(id);marker.setAttribute("markerWidth",size*mapUnit);marker.setAttribute("markerHeight",size*mapUnit);
  marker.setAttribute("viewBox","0 0 "+size+" "+size);
 }
 for(const [el,e] of edgeElements)el.setAttribute("d",edgeGeometry(e));
 if(graph)updateMapCount();
}
function edgeGeometry(e,a=coords.get(e.source),b=coords.get(e.target),force=false,reciprocal=null){
 const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy);
 if(e.source===e.target){const r=a.r,u=mapUnit;return "M"+(a.x+r)+" "+a.y+" C"+(a.x+r+42*u)+" "+(a.y-42*u)+" "+(a.x-42*u)+" "+(a.y-r-42*u)+" "+a.x+" "+(a.y-r-6*u);}
 if(d<=a.r+b.r+8*mapUnit){
  if(!force)return "";
  // A focused real link must remain visible even when its endpoints overlap.
  const ux=d>1e-6?dx/d:(e.source<e.target?1:-1),uy=d>1e-6?dy/d:0,nx=-uy,ny=ux;
  const bend=Math.max(a.r,b.r)+24*mapUnit;
  return "M"+(a.x+nx*a.r)+" "+(a.y+ny*a.r)+" C"+(a.x+nx*bend-ux*bend)+" "+(a.y+ny*bend-uy*bend)+" "+(b.x+nx*bend+ux*bend)+" "+(b.y+ny*bend+uy*bend)+" "+(b.x+nx*(b.r+6*mapUnit))+" "+(b.y+ny*(b.r+6*mapUnit));
 }
 if(reciprocal===null)reciprocal=outgoing.get(e.target).some(x=>x.target===e.source);
 const curve=reciprocal?Math.min(34*mapUnit,d*.16):0;
 const cx=(a.x+b.x)/2-dy/d*curve,cy=(a.y+b.y)/2+dx/d*curve;
 const da=Math.hypot(cx-a.x,cy-a.y),db=Math.hypot(cx-b.x,cy-b.y);
 const x1=a.x+(cx-a.x)*a.r/da,y1=a.y+(cy-a.y)*a.r/da,x2=b.x+(cx-b.x)*(b.r+6*mapUnit)/db,y2=b.y+(cy-b.y)*(b.r+6*mapUnit)/db;
 return "M"+x1+" "+y1+" Q"+cx+" "+cy+" "+x2+" "+y2;
}
$("graph-count-help").addEventListener("click",()=>{const tip=$("graph-count-tip");tip.hidden=!tip.hidden;$("graph-count-help").setAttribute("aria-expanded",String(!tip.hidden));});
$("graph-count-help").addEventListener("keydown",e=>{if(e.key==="Escape"){$("graph-count-tip").hidden=true;$("graph-count-help").setAttribute("aria-expanded","false");}});
function updateMapCount(){const drawn=edgeElements.filter(([el])=>!!el.getAttribute("d")).length;const message=mapCountPrefix+drawn+"/"+mapCountTotal+" enlaces internos al mapa"+mapCountSuffix+focusCountText;$("graph-count").textContent=message;$("graph-count-help").title=message;$("graph-count-tip").textContent=message;}
let mapCountPrefix="",mapCountTotal=0,mapCountSuffix="";
function updateNodePosition(id,x,y){
 const p=coords.get(id);if(!p||!Number.isFinite(x)||!Number.isFinite(y))return;
 p.x=Math.max(-5000,Math.min(5000,x));p.y=Math.max(-5000,Math.min(5000,y));manualPositions.set(id,{x:p.x,y:p.y});
 const el=nodeElements.get(id);el.setAttribute("cx",p.x);el.setAttribute("cy",p.y);el.classList.add("pinned");
 for(const [edgeEl,e] of edgeElements)if(e.source===id||e.target===id)edgeEl.setAttribute("d",edgeGeometry(e));
 updateMapCount();highlight(id);
}
function clusterSeeds(nodes){
 const groups=new Map(),seeds=new Map(),placed=[];
 for(const n of nodes){const g=sectionKey(n);if(!groups.has(g))groups.set(g,[]);groups.get(g).push(n.id);}
 const ordered=[...groups].sort((a,b)=>b[1].length-a[1].length||a[0].localeCompare(b[0]));
 const circles=ordered.map(([g,ids])=>({g,ids:ids.sort(),r:48+52*Math.sqrt(Math.max(0,ids.length-1))}));
 const gap=50,width=Math.max(0,...circles.map(c=>2*c.r+gap),Math.sqrt(circles.reduce((s,c)=>s+(2*c.r+gap)**2,0))*1.12);
 // Pack disjoint group bounds on shelves. Group centers and seed positions
 // are deterministic regardless of draw order, viewport or previous forces.
 let x=0,y=0,rowHeight=0;
 for(const c of circles){
  const size=2*c.r+gap;
  if(x&&x+size>width){y+=rowHeight;x=0;rowHeight=0;}
  placed.push({x:x+c.r,y:y+c.r,r:c.r,g:c.g});x+=size;rowHeight=Math.max(rowHeight,size);
 }
 const minX=Math.min(0,...placed.map(c=>c.x-c.r)),maxX=Math.max(0,...placed.map(c=>c.x+c.r)),minY=Math.min(0,...placed.map(c=>c.y-c.r)),maxY=Math.max(0,...placed.map(c=>c.y+c.r));
 for(let k=0;k<circles.length;k++){
  const c=placed[k],ids=circles[k].ids;c.x-=(minX+maxX)/2;c.y-=(minY+maxY)/2;
  for(let i=0;i<ids.length;i++){const a=i*2.39996323,r=52*Math.sqrt(i),x=c.x+Math.cos(a)*r,y=c.y+Math.sin(a)*r;seeds.set(ids[i],{x,y,cx:x,cy:y,g:c.g});}
 }
 return {seeds,count:groups.size,placed};
}
function focusNeighborhood(id){
 if(focusCache?.id===id)return focusCache;
 const ins=incoming.get(id)||[],outs=outgoing.get(id)||[],ghosts=new Set(),links=[];
 let total=0,admitted=0;
 // Interleave directions so very high-degree hubs do not hide one direction.
 for(let i=0;i<Math.max(ins.length,outs.length);i++){
  for(let direction=0;direction<2;direction++){
   const e=direction?outs[i]:ins[i];
   if(!e||(direction&&e.source===e.target))continue;
   total++;const neighbor=e.source===id?e.target:e.source;
   if(!mapAdmitted.has(neighbor))continue;
   admitted++;
   if(!coords.has(neighbor)){
    if(!ghosts.has(neighbor)&&ghosts.size>=MAP_FOCUS_NEIGHBORS)continue;
    ghosts.add(neighbor);
   }
   links.push(e);
  }
 }
 const pairs=new Set(links.map(e=>e.source+"\u0000"+e.target));
 focusCache={id,ghosts:[...ghosts],links,pairs,total,admitted};
 return focusCache;
}
function renderFocusConnections(id){
 const layer=$("focus-edges"),nodes=$("focus-nodes");layer.replaceChildren();nodes.replaceChildren();
 focusCountText="";
 if(routeMap||!coords.has(id)||!mapScale())return;
 const focus=focusNeighborhood(id),extras=new Map(),pad=12*mapUnit;
 const cx=view[0]+view[2]/2,cy=view[1]+view[3]/2,rx=Math.max(0,view[2]/2-pad),ry=Math.max(0,view[3]/2-pad);
 focus.ghosts.forEach((neighbor,i)=>{
  const angle=2*Math.PI*i/Math.max(1,focus.ghosts.length)-Math.PI/2;
  const point={x:cx+rx*Math.cos(angle),y:cy+ry*Math.sin(angle),r:3.5*mapUnit};
  extras.set(neighbor,point);
  const el=svg("circle",{cx:point.x,cy:point.y,r:point.r,class:"focus-ghost","data-id":neighbor});
  const title=svg("title");title.textContent=byId.get(neighbor).url+" (fuera del subconjunto)";el.append(title);nodes.append(el);
 });
 for(const e of focus.links){
  const a=coords.get(e.source)||extras.get(e.source),b=coords.get(e.target)||extras.get(e.target);
  const reciprocal=focus.pairs.has(e.target+"\u0000"+e.source);
  const el=svg("path",{d:edgeGeometry(e,a,b,true,reciprocal),class:"focus-link"+(extras.has(e.source)||extras.has(e.target)?" focus-external":""),"marker-end":"url(#arrow-active)","data-source":e.source,"data-target":e.target});
  layer.append(el);
 }
 focusCountText=" · foco: "+focus.links.length+"/"+focus.total+" enlaces ("+focus.ghosts.length+" vecinos fuera del subconjunto)";
 if(focus.admitted<focus.total)focusCountText+=" · "+(focus.total-focus.admitted)+" filtrados";
 if(focus.links.length<focus.admitted)focusCountText+=" · "+(focus.admitted-focus.links.length)+" adicionales en Inspector > Enlaces";
}
function renderMap(items=filtered()){
 const routeActive=routeMap!==null;
 if(routeActive)items=routeMap.nodes.map(id=>byId.get(id));
 const previousCoords=coords,previousIds=new Set(coords.keys());
 const admitted=new Set(items.map(n=>n.id)),chosen=new Set(),nodes=[];
 function take(id){if(admitted.has(id)&&!chosen.has(id)&&nodes.length<MAP_LIMIT){chosen.add(id);nodes.push(byId.get(id));}}
 if(!routeActive&&selected&&admitted.has(selected)){
  take(selected);const limit=items.length>MAP_LIMIT?Math.floor(MAP_LIMIT/3):MAP_LIMIT;
  for(const e of incoming.get(selected)){if(nodes.length>=limit)break;take(e.source);}
  for(const e of outgoing.get(selected)){if(nodes.length>=limit)break;take(e.target);}
 }
 if(!routeActive&&items.length>MAP_LIMIT){
  const groups=new Map();for(const n of items){const key=sectionKey(n);if(!groups.has(key))groups.set(key,[]);if(!chosen.has(n.id))groups.get(key).push(n.id);}
  const buckets=[...groups.values()].sort((a,b)=>b.length-a.length),indexes=buckets.map(()=>0);
  while(nodes.length<MAP_LIMIT){let progressed=false;for(let i=0;i<buckets.length&&nodes.length<MAP_LIMIT;i++){const id=buckets[i][indexes[i]++];if(id){take(id);progressed=true;}}if(!progressed)break;}
 }
 for(const n of items)take(n.id);
 const modeKey=routeActive?"route":$("layout-mode").value;
 const sameSet=lastLayoutMode===modeKey&&previousIds.size===chosen.size&&[...chosen].every(id=>previousIds.has(id));
 lastLayoutMode=modeKey;mapAdmitted=admitted;focusCache=null;focusCountText="";
 visible=nodes;coords=new Map();nodeElements=new Map();edgeElements=[];focusId=selected;
 const edges=[];let total=0;if(routeActive){for(const step of routeMap.steps){edges.push(step.edge);total++;}}else for(const n of nodes)for(const e of outgoing.get(n.id))if(chosen.has(e.target)){total++;if(edges.length<MAP_EDGES)edges.push(e);}
 const clustered=$("layout-mode").value==="clusters"&&!routeActive,clusters=clustered?clusterSeeds(nodes):null;
 // Route anchors and local repulsion separate groups while preserving real edges.
 for(const n of nodes){const key=sectionKey(n),h=hash(key),j=hash(n.id),k=hash(n.id.slice(8)),fixed=manualPositions.get(n.id),old=sameSet?previousCoords.get(n.id):null,seed=clusters?.seeds.get(n.id);coords.set(n.id,{x:fixed?.x??old?.x??seed?.x??(180+640*h+120*(j-.5)),y:fixed?.y??old?.y??seed?.y??(130+540*hash(key+"y")+120*(k-.5)),cx:seed?.cx??500,cy:seed?.cy??400,g:seed?.g??"force",vx:0,vy:0,ax:0,ay:0,fixed:!!fixed});}
 const points=nodes.map(n=>coords.get(n.id)),springs=edges.filter(e=>e.source!==e.target).map(e=>[coords.get(e.source),coords.get(e.target)]);
 // The route communities are an explicit URL partition. Do not let a
 // global force solve displace their nodes into other group bounds.
 for(let iteration=0;!clustered&&!sameSet&&iteration<85;iteration++){
  for(const p of points){p.ax=(p.cx-p.x)*(clustered?.16:.003);p.ay=(p.cy-p.y)*(clustered?.16:.003);}
  for(let i=0;i<points.length;i++)for(let j=i+1;j<points.length;j++){const a=points[i],b=points[j],dx=b.x-a.x||.001,dy=b.y-a.y||.001,d2=dx*dx+dy*dy+40,d=Math.sqrt(d2),f=Math.min(10,22000/d2),x=dx/d*f,y=dy/d*f;a.ax-=x;a.ay-=y;b.ax+=x;b.ay+=y;}
  for(const [a,b] of springs){const dx=b.x-a.x,dy=b.y-a.y,d=Math.max(1,Math.hypot(dx,dy)),f=(d-(a.g===b.g?82:220))*(clustered?(a.g===b.g?.003:0):.014),x=dx/d*f,y=dy/d*f;a.ax+=x;a.ay+=y;b.ax-=x;b.ay-=y;}
  for(const p of points){if(p.fixed)continue;p.vx=Math.max(-18,Math.min(18,(p.vx+p.ax)*.72));p.vy=Math.max(-18,Math.min(18,(p.vy+p.ay)*.72));p.x=Math.max(-5000,Math.min(5000,p.x+p.vx));p.y=Math.max(-5000,Math.min(5000,p.y+p.vy));}
 }
 const mode=$("size").value,max=Math.max(1,...nodes.map(n=>mode==="links"?count(n):metrics.get(n.id)?.[mode]??0));for(const n of nodes){const p=coords.get(n.id);p.baseRadius=p.r=radius(n,max);}
 $("clusters").replaceChildren();$("edges").replaceChildren();$("focus-edges").replaceChildren();$("focus-nodes").replaceChildren();$("nodes").replaceChildren();$("labels").replaceChildren();
 if(clusters)for(const c of clusters.placed){const group=svg("circle",{cx:c.x,cy:c.y,r:c.r,class:"cluster-halo","data-section":c.g}),tip=svg("title");tip.textContent=c.g;group.append(tip);$("clusters").append(group);}
 for(const e of edges){const el=svg("path",{d:edgeGeometry(e),class:"edge","marker-end":"url(#arrow)"});$("edges").append(el);edgeElements.push([el,e]);}
 for(const n of nodes){const p=coords.get(n.id),el=svg("circle",{cx:p.x,cy:p.y,r:p.r,class:"node"+(bad(n)?" error":!n.observed?" unknown":"")+(manualPositions.has(n.id)?" pinned":""),tabindex:0,role:"button","aria-label":n.url,"data-id":n.id});el.addEventListener("pointerenter",e=>showHover(n,e));el.addEventListener("pointermove",e=>moveHover(e));el.addEventListener("pointerleave",hideHover);el.addEventListener("focus",()=>highlight(n.id));el.addEventListener("blur",()=>highlight(selected));el.addEventListener("click",()=>{if(suppressClick===n.id){suppressClick=null;return;}hideHover();selectVisualPage(n.id,true);});el.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();selectVisualPage(n.id,true);}else if(e.shiftKey&&["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(e.key)){e.preventDefault();const p=coords.get(n.id),step=view[2]/50;updateNodePosition(n.id,p.x+(e.key==="ArrowRight"?step:e.key==="ArrowLeft"?-step:0),p.y+(e.key==="ArrowDown"?step:e.key==="ArrowUp"?-step:0));}});$("nodes").append(el);nodeElements.set(n.id,el);}
 mapCountPrefix=(routeActive?"Ruta mínima · ":"")+nodes.length+"/"+items.length+" páginas "+(routeActive?"de la ruta":"filtradas")+" · ";mapCountTotal=total;mapCountSuffix=(clusters?" · "+clusters.count+" comunidades de ruta":"")+(hideDownloads&&!routeActive?" · descargas ocultas":"")+(items.length>nodes.length?" · Selecciona una página para explorar su entorno":"");updateMapCount();sectionColors();
 homeView=fitBounds();
 if(!sameSet||!layoutHadSize){view=[...homeView];symbolScale=fitSymbolScale(homeView);}
 layoutHadSize=mapScale(homeView)>0;
 geometryScale=0;setView();
 hovering=false;highlight(selected);markRouteEndpoints();
}
function fitBounds(){
 if(!coords.size)return [0,0,1000,800];
 const pts=[...coords.values()],rect=$("map").getBoundingClientRect(),aspect=Math.max(.5,Math.min(3,rect.width/Math.max(1,rect.height)));
 const minX=Math.min(...pts.map(p=>p.x-p.baseRadius)),maxX=Math.max(...pts.map(p=>p.x+p.baseRadius)),minY=Math.min(...pts.map(p=>p.y-p.baseRadius)),maxY=Math.max(...pts.map(p=>p.y+p.baseRadius));
 const halos=[...$("clusters").children].map(el=>({x:Number(el.getAttribute("cx")),y:Number(el.getAttribute("cy")),r:Number(el.getAttribute("r"))}));
 const left=Math.min(minX,...halos.map(c=>c.x-c.r)),right=Math.max(maxX,...halos.map(c=>c.x+c.r)),top=Math.min(minY,...halos.map(c=>c.y-c.r)),bottom=Math.max(maxY,...halos.map(c=>c.y+c.r));
 const pad=pts.length<20?90:65;let w=Math.max(280,right-left+2*pad),h=Math.max(230,bottom-top+2*pad);
 if(w/h<aspect)w=h*aspect;else h=w/aspect;return [(left+right-w)/2,(top+bottom-h)/2,w,h];
}
function highlight(id){
 syncMapGeometry();focusId=id;const adjacent=new Set([id]);if(id&&incoming.has(id)){for(const e of incoming.get(id))adjacent.add(e.source);for(const e of outgoing.get(id))adjacent.add(e.target);}
 const active=coords.has(id);for(const [key,el] of nodeElements){el.classList.toggle("selected",key===selected);el.classList.toggle("neighbor",active&&key!==id&&adjacent.has(key));el.classList.toggle("dim",!routeMap&&active&&!adjacent.has(key));el.classList.toggle("hover-dim",hovering&&active&&!adjacent.has(key));}
 for(const [el,e] of edgeElements){const on=routeMap!==null||active&&(e.source===id||e.target===id);el.classList.toggle("dense",!routeMap&&visible.length>70);el.classList.toggle("hover-active",hovering&&on);el.classList.toggle("active",on);el.classList.toggle("focus-overlayed",!routeMap&&active&&on);el.classList.toggle("dim",active&&!on);el.classList.toggle("hover-dim",hovering&&active&&!on);el.setAttribute("marker-end",on?(visible.length>70&&!hovering&&!routeMap?"none":"url(#arrow-active)"):(visible.length>70?"none":"url(#arrow)"));}
 renderFocusConnections(id);updateMapCount();
 $("labels").replaceChildren();const names=[id,...visible.filter(n=>n.id!==id&&(routeMap||visible.length<=18||adjacent.has(n.id))).sort((a,b)=>count(b)-count(a)).slice(0,visible.length<=18?18:9).map(n=>n.id)];
 const scale=mapScale()||1,font=Math.min(22,12/scale),boxes=[];
 for(const key of names){const p=coords.get(key);if(!p)continue;const name=label(byId.get(key)).slice(0,38),w=name.length*font*.57+4/scale,gap=5/scale;
  const options=[[p.x+p.r+gap,p.y+font*.3],[p.x-p.r-gap-w,p.y+font*.3],[p.x-w/2,p.y-p.r-gap],[p.x-w/2,p.y+p.r+gap+font]];
  for(const [x,y] of options){const b=[x,y-font,x+w,y+font*.35];if(b[0]<view[0]||b[1]<view[1]||b[2]>view[0]+view[2]||b[3]>view[1]+view[3]||boxes.some(a=>b[0]<a[2]&&b[2]>a[0]&&b[1]<a[3]&&b[3]>a[1]))continue;
   if(visible.some(n=>{if(n.id===key)return false;const v=coords.get(n.id);return v.x+v.r>b[0]&&v.x-v.r<b[2]&&v.y+v.r>b[1]&&v.y-v.r<b[3];}))continue;
   boxes.push(b);const t=svg("text",{x,y,"font-size":font,class:"map-label"+(key===selected?" selected":"")});t.textContent=name;$("labels").append(t);break;
  }
 }

}
function showHover(n,event){if(drag?.moved)return;const h=$("hover"),m=metrics.get(n.id);h.replaceChildren(text("strong",label(n)),text("span",n.url),text("span","HTTP "+(n.status??"—")+" · "+count(n)+" entrantes · "+outgoing.get(n.id).length+" salientes"));if(analytics)h.append(text("span",fmt(m?.clicks)+" clics · "+fmt(m?.impressions)+" impresiones · CTR "+ctr(m?.ctr)));h.hidden=false;hovering=true;highlight(n.id);if(focusCountText)h.append(text("span",focusCountText.slice(3)));moveHover(event);}
function moveHover(event){const h=$("hover");if(h.hidden)return;const rect=$("graph-wrap").getBoundingClientRect();h.style.left=Math.max(4,Math.min(event.clientX-rect.left+12,rect.width-h.offsetWidth-5))+"px";h.style.top=Math.max(4,Math.min(event.clientY-rect.top+12,rect.height-h.offsetHeight-5))+"px";}
function hideHover(){$("hover").hidden=true;hovering=false;highlight(selected);}
function setView(){ $("map").setAttribute("viewBox",view.join(" "));syncMapGeometry();const percent=Math.round(100*homeView[2]/view[2]);$("zoom-slider").value=String(Math.max(25,Math.min(800,percent)));$("zoom-value").textContent=percent+"%";}
function zoom(f,anchor=null){const [x,y,w,h]=view,n=Math.max(homeView[2]/8,Math.min(homeView[2]*4,w*f)),s=n/w,p=anchor||{x:x+w/2,y:y+h/2};view=[p.x+(x-p.x)*s,p.y+(y-p.y)*s,n,h*s];setView();highlight(focusId);}
function installSplitter(id,side){
 const el=$(id),workspace=$("workspace"),other=()=>workspace.querySelector(side==="left"?".right":".left").getBoundingClientRect().width;
 const panel=()=>workspace.querySelector("."+side).getBoundingClientRect().width;
 function resize(value){const min=side==="left"?180:210,max=Math.max(min,Math.min(500,workspace.clientWidth-other()-360));const width=Math.round(Math.max(min,Math.min(max,value)));workspace.style.setProperty("--"+side+"-width",width+"px");el.setAttribute("aria-valuemax",String(max));el.setAttribute("aria-valuenow",String(width));highlight(focusId);}
 let start=null;
 el.addEventListener("pointerdown",e=>{if(e.button!==0)return;start={x:e.clientX,width:panel(),pointer:e.pointerId};el.setPointerCapture(e.pointerId);});
 el.addEventListener("pointermove",e=>{if(start&&start.pointer===e.pointerId)resize(start.width+(e.clientX-start.x)*(side==="left"?1:-1));});
 for(const name of ["pointerup","pointercancel","lostpointercapture"])el.addEventListener(name,()=>{start=null;});
 el.addEventListener("keydown",e=>{if(e.key==="ArrowLeft"||e.key==="ArrowRight"){e.preventDefault();resize(panel()+(e.key==="ArrowRight"?16:-16)*(side==="left"?1:-1));}});
}
installSplitter("resize-left","left");installSplitter("resize-right","right");
new ResizeObserver(()=>{if(graph&&!$("workspace").hidden)highlight(focusId);}).observe($("map"));
function refresh({layout=true}={}){if(!graph)return;const items=filtered();if(!items.some(n=>n.id===selected))selected=items[0]?.id??null;renderList(items);if(layout&&!$("workspace").hidden){if(viewerMode==="map")renderMap(items);else renderHierarchy();}renderInspector();}
async function fileBytes(file,limit=MAX_FILE){if(!file||file.size<1||file.size>limit)throw Error("Archivo vacío o superior a "+(limit/1024**2)+" MiB.");return new Uint8Array(await file.arrayBuffer());}
function query(database,sql,params=[]){const stmt=database.prepare(sql);try{stmt.bind(params);const result=[];while(stmt.step())result.push(stmt.get());return result;}finally{stmt.free();}}
async function engine(){if(!SQL){const raw=atob($("wasm").textContent.trim()),bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);SQL=await initSqlJs({wasmBinary:bytes});}return SQL;}
function checkDB(d){
 d.run("PRAGMA trusted_schema=OFF; PRAGMA query_only=ON;");
 if(query(d,"PRAGMA user_version")[0]?.[0]!==1)throw Error("Versión SQLite no admitida.");
 for(const [name,columns] of [["collection",["property","day","coverage","requests","row_count","collected_at"]],["observation",["property","day","page","query","clicks","impressions","position"]]]){
  const row=query(d,"SELECT type,sql FROM sqlite_schema WHERE name=?",[name]);if(row.length!==1||row[0][0]!=="table"||!/^CREATE TABLE\b/i.test(row[0][1]||""))throw Error("Se requiere una base creada por Marketing Web Analytics.");
  if(query(d,"PRAGMA table_info("+name+")").map(r=>r[1]).join(",")!==columns.join(","))throw Error("Esquema SQLite incompatible.");
 }
 return query(d,"SELECT property,MIN(day),MAX(day) FROM collection GROUP BY property ORDER BY property LIMIT 101");
}
function add(map,key,c,i,p){let m=map.get(key);if(!m){m={clicks:0,impressions:0,weighted:0};map.set(key,m);}m.clicks+=c;m.impressions+=i;m.weighted+=i*p;if(!Number.isSafeInteger(m.clicks)||!Number.isSafeInteger(m.impressions)||!Number.isFinite(m.weighted))throw Error("Métricas fuera del rango seguro.");}
// Shared observation validation and aggregation; callers retain their own input policies.
function aggregateObservations({property,start,end,days,coverage},counts,rows,errors){
 const actual=new Map(),m=new Map(),q=new Map(),unmatched=new Set(),seen=new Set(),allPages=new Map(),terms=new Map(),termPages=new Map();
 // Validate original observation identities and coverage before resolving aliases.
 // Keep one derived row per source row: aliases are additive, not duplicate observations.
 const records=[],resolved=new Map();
 for(const row of rows){
  const [d,page,term,c,i,p]=row;
  if(!counts.has(d)||typeof page!=="string"||page.length>8192||typeof term!=="string"||term.length>8192||!integer(c,0,1e12)||!integer(i,0,1e12)||c>i||!Number.isFinite(p)||p<0||p>1e9||(i>0&&p<1))throw Error(errors.observation);
  const key=JSON.stringify([d,page,term]);if(seen.has(key))throw Error("Observación duplicada.");seen.add(key);actual.set(d,(actual.get(d)||0)+1);
  if(!resolved.has(page))resolved.set(page,pageIdentityURL(page));
  const logical=resolved.get(page);records.push(logical===page?row:[d,logical,term,c,i,p]);
  add(allPages,logical,c,i,p);add(terms,term,c,i,p);
  if(i>0){if(!termPages.has(term))termPages.set(term,new Set());termPages.get(term).add(logical);}
  const id=byURL.get(logical);if(!id){unmatched.add(logical);continue;}
  add(m,id,c,i,p);if(!q.has(id))q.set(id,new Map());add(q.get(id),term,c,i,p);
 }
 if(coverage.some(([d,,n])=>(actual.get(d)||0)!==n))throw Error(errors.coverage);
 for(const map of [m,allPages,terms])for(const v of map.values()){v.ctr=v.impressions?v.clicks/v.impressions:null;v.position=v.impressions?v.weighted/v.impressions:null;}
 return {metrics:m,queries:q,analystData:{records,allPages,terms,termPages},analytics:{property,start,end,days,coverage,capped:coverage.filter(r=>r[1]==="row_cap").length,unmatched:unmatched.size}};
}
function calculate(database,property,start,end){
 if(!dateOK(start)||!dateOK(end)||start>end)throw Error("Fechas inválidas.");
 const days=(Date.parse(end)-Date.parse(start))/86400000+1;
 const coverage=query(database,"SELECT day,coverage,row_count FROM collection WHERE property=? AND day BETWEEN ? AND ? ORDER BY day",[property,start,end]);
 if(coverage.length>days||coverage.some(([d,c,n])=>!dateOK(d)||!["visible_exhausted","row_cap"].includes(c)||!integer(n,0,50000))||new Set(coverage.map(r=>r[0])).size!==coverage.length)throw Error("Cobertura SQLite inválida.");
 const counts=new Map(coverage.map(r=>[r[0],r[2]]));
 const stmt=database.prepare("SELECT day,page,query,clicks,impressions,position FROM observation WHERE property=? AND day BETWEEN ? AND ?");
 function* readRows(){while(stmt.step())yield stmt.get();}
 try{
  stmt.bind([property,start,end]);
  return aggregateObservations({property,start,end,days,coverage},counts,readRows(),{
   observation:"Observación SQLite inválida.",coverage:"Número de observaciones inconsistente."
  });
 }finally{stmt.free();}
}
function apply(){if(!db||!graph)return;try{const a=calculate(db,$("property").value,$("start").value,$("end").value);({metrics,queries,analytics,analystData}=a);refresh();renderAnalysis();info();}catch(e){if(analytics){$("start").value=analytics.start;$("end").value=analytics.end;}status(e.message,true);}}
function resetAnalytics(){$("coverage-brief").hidden=true;metrics=new Map();queries=new Map();analytics=null;analystData=null;activeTerm=null;clearSeriesSelections();}
function propertyDates(){const option=$("property").selectedOptions[0];if(!option)return;$("end").value=option.dataset.end;const d=new Date(option.dataset.end+"T00:00:00Z");d.setUTCDate(d.getUTCDate()-30);$("start").value=[option.dataset.start,d.toISOString().slice(0,10)].sort().pop();apply();}
function selectHistoryStart(){const option=$("property").selectedOptions[0];if(option?.dataset.start)$("start").value=option.dataset.start;}
function selectAllHistory(){const option=$("property").selectedOptions[0];if(!option?.dataset.start||!option.dataset.end)return;$("start").value=option.dataset.start;$("end").value=option.dataset.end;$("apply").click();}
$("date-start").addEventListener("click",selectHistoryStart);$("date-all").addEventListener("click",selectAllHistory);
function controls(){const enabled=!!db&&!!graph;$("date-controls").hidden=!enabled;$("clear-db").disabled=!db;}
async function loadGraph(file){
 const bytes=await fileBytes(file),g=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes));
 installGraph(g,file.name);
}
function installGraph(g,name){
 const raw=g,rawChecked=validateGraph(raw),redirects=buildRedirectIndex(raw);
 const identity=buildPageIdentity(raw,rawChecked,redirects);
 g=identity.graph;const checked=g===raw?rawChecked:validateGraph(g,true);
 // The original graph remains available for exact-URL historical diagnostics.
 rawGraph=raw;pageIdentity=identity;graph=g;redirectIndex=redirects;byId=checked.ids;
 byURL=new Map(raw.nodes.map(n=>[n.url,identity.rawNodes.get(identity.resolve(n.url)).id]));
 incoming=checked.ins;outgoing=checked.outs;selected=checked.seed.id;graphName=name;offset=0;tab="detail";resetAnalytics();$("search").value="";$("state").value="all";$("site").replaceChildren(externalPageLink(g.site));$("n-observed").textContent=g.coverage.observed;$("n-nodes").textContent=g.nodes.length;$("n-nodes").title=identity.aliases.size?raw.nodes.length+" URL originales · "+identity.aliases.size+" variantes agrupadas":"";$("n-edges").textContent=g.edges.length;$("n-errors").textContent=g.nodes.filter(bad).length;$("workspace").hidden=false;$("toolbar").hidden=false;$("welcome").hidden=true;controls();setDownloadFilter(false);setWpContentFilter(false);manualPositions=new Map();coords=new Map();nodeElements=new Map();edgeElements=[];geometryScale=0;view=[0,0,1000,800];setView();refresh();resetLinkHistory();resetAnalysisGraph();info();if(db)apply();
}
async function loadDB(file){
 const bytes=await fileBytes(file,MAX_DB_FILE);if(new TextDecoder().decode(bytes.slice(0,16))!=="SQLite format 3\u0000")throw Error("No es un archivo SQLite.");
 const lib=await engine(),next=new lib.Database(bytes);let props;try{props=checkDB(next);if(!props.length||props.length>100||props.some(([p,a,b])=>typeof p!=="string"||p.length>8192||!dateOK(a)||!dateOK(b)||a>b))throw Error("No hay propiedades compatibles.");}catch(e){next.close();throw e;}
 if(db)db.close();db=next;dbName=file.name;resetAnalytics();$("property").replaceChildren();for(const [p,a,b] of props){const option=text("option",p);option.value=p;option.dataset.start=a;option.dataset.end=b;$("property").append(option);}controls();if(graph)refresh();renderAnalysis();info();propertyDates();
}
async function onFile(event,fn){const file=event.target.files?.[0];event.target.value="";if(!file||loading)return;loading=true;$("graph-file").disabled=$("db-file").disabled=true;status("Cargando "+file.name+"…");try{await fn(file);}catch(e){status("No se pudo cargar: "+e.message,true);}finally{loading=false;$("graph-file").disabled=$("db-file").disabled=false;}}
$("graph-file").addEventListener("change",e=>onFile(e,loadGraph));$("db-file").addEventListener("change",e=>onFile(e,loadDB));$("clear-db").addEventListener("click",()=>{if(db)db.close();db=null;dbName="";resetAnalytics();controls();refresh();renderAnalysis();info();});$("property").addEventListener("change",()=>{resetAnalytics();refresh();renderAnalysis();propertyDates();});$("apply").addEventListener("click",apply);
for(const id of ["search","state","sort"]){$(id).addEventListener(id==="search"?"input":"change",()=>{clearRouteMap();offset=0;refresh();});}
$("reset").addEventListener("click",()=>{clearRouteMap();setDownloadFilter(false);setWpContentFilter(false);$("search").value="";$("state").value="all";$("sort").value="links";offset=0;refresh();});
$("prev").addEventListener("click",()=>{offset=Math.max(0,offset-PAGE_SIZE);renderList();});$("next").addEventListener("click",()=>{offset+=PAGE_SIZE;renderList();});$("size").addEventListener("change",()=>renderMap());for(const b of document.querySelectorAll("[data-tab]"))b.addEventListener("click",()=>{tab=b.dataset.tab;renderInspector();});
$("node-color").addEventListener("change",sectionColors);$("node-color-toggle").addEventListener("click",()=>{$("node-color").value=$("node-color").value==="section"?"status":"section";sectionColors();});
$("layout-mode").addEventListener("change",()=>{const force=$("layout-mode").value==="force",toggle=$("layout-toggle");toggle.setAttribute("aria-pressed",String(force));toggle.title=force?"Distribución por fuerzas; cambiar a rutas":"Distribución por rutas; cambiar a fuerzas";toggle.setAttribute("aria-label",toggle.title);coords=new Map();renderMap();});$("layout-toggle").addEventListener("click",()=>{$("layout-mode").value=$("layout-mode").value==="clusters"?"force":"clusters";$("layout-mode").dispatchEvent(new Event("change"));});$("hide-downloads").addEventListener("change",()=>{clearRouteMap();setDownloadFilter($("hide-downloads").checked);offset=0;refresh();});$("hide-wp-content").addEventListener("change",()=>{clearRouteMap();setWpContentFilter($("hide-wp-content").checked);offset=0;refresh();});$("reset-layout").addEventListener("click",()=>{manualPositions.clear();coords=new Map();renderMap();});
$("fit").addEventListener("click",()=>{homeView=fitBounds();view=[...homeView];symbolScale=fitSymbolScale(homeView);geometryScale=0;setView();highlight(focusId);});$("zoom-in").addEventListener("click",()=>zoom(.8));$("zoom-out").addEventListener("click",()=>zoom(1.25));$("zoom-slider").addEventListener("input",()=>zoom(homeView[2]*100/Number($("zoom-slider").value)/view[2]));$("map").addEventListener("wheel",e=>{
 e.preventDefault();const factor=e.deltaMode===1?16:e.deltaMode===2?400:1;
 if(e.ctrlKey||e.metaKey){zoom(Math.exp(Math.max(-.7,Math.min(.7,e.deltaY*factor*.002))),mapPoint(e));return;}
 const rect=$("map").getBoundingClientRect(),scale=Math.min(rect.width/view[2],rect.height/view[3]);if(!scale)return;view=[view[0]+(e.shiftKey?e.deltaY:e.deltaX)*factor/scale,view[1]+(e.shiftKey?0:e.deltaY)*factor/scale,view[2],view[3]];setView();highlight(focusId);
},{passive:false});
function mapPoint(e){const matrix=$("map").getScreenCTM();return matrix?new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse()):null;}
// Track pointer motion at window capture phase: a pointer leaving the SVG or
// coalesced input must not strand the drag. Finish from release coordinates.
$("map").addEventListener("pointerdown",e=>{
 if(e.button!==0||drag)return;suppressClick=null;
 const node=e.target.closest("circle[data-id]"),p=mapPoint(e);
 if(!p)return;
 let id=node?.dataset.id;
 if(!id){let nearest=Infinity;for(const [key,c] of coords){const d=Math.hypot(c.x-p.x,c.y-p.y);if(d<=Math.max(c.r+3*mapUnit,12*mapUnit)&&d<nearest){nearest=d;id=key;}}}
 if(id){const c=coords.get(id);drag={id,pointer:e.pointerId,x:e.clientX,y:e.clientY,dx:c.x-p.x,dy:c.y-p.y,moved:false};}
 else{const rect=$("map").getBoundingClientRect(),scale=Math.min(rect.width/view[2],rect.height/view[3]);if(!scale)return;drag={pointer:e.pointerId,x:e.clientX,y:e.clientY,v:[...view],scale,moved:false};}
 $("map").setPointerCapture(e.pointerId);
 e.preventDefault();
});
function moveMapPointer(e){
 if(!drag||drag.pointer!==e.pointerId)return;if(!drag.moved&&Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<4)return;
 drag.moved=true;$("map").classList.add("dragging");
 if(drag.id){$("hover").hidden=true;hovering=false;const p=mapPoint(e);if(p)updateNodePosition(drag.id,p.x+drag.dx,p.y+drag.dy);}
 else{view=[drag.v[0]-(e.clientX-drag.x)/drag.scale,drag.v[1]-(e.clientY-drag.y)/drag.scale,drag.v[2],drag.v[3]];setView();highlight(focusId);}
}
window.addEventListener("pointermove",moveMapPointer,true);
function finishMapPointer(e){
 if(!drag||drag.pointer!==e.pointerId)return;
 if(e.type==="pointerup")moveMapPointer(e);
 const current=drag;drag=null;$("map").classList.remove("dragging");
 if($("map").hasPointerCapture(e.pointerId))$("map").releasePointerCapture(e.pointerId);
 if(current.id){suppressClick=current.id;if(current.moved)highlight(current.id);else if(e.type==="pointerup"){hideHover();selectVisualPage(current.id,true);}}
 else highlight(selected);
}
for(const name of ["pointerup","pointercancel","lostpointercapture"])window.addEventListener(name,finishMapPointer,true);
window.addEventListener("blur",()=>{drag=null;$("map").classList.remove("dragging");});
