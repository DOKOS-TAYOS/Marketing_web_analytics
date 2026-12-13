/* Analyst views share the validated graph, selected property and applied interval. */
let analystView="explore",activeTerm=null,rankOffset=0,termOffset=0,auditOffset=0,lastRoute=null,routeMap=null;
let rankDirection=null,termDirection=null,termScope=new Set(),comparisonSeries=[];
let breakdownPages=new Set(),breakdownTerms=new Set(),breakdownSearch="";
let viewerMode="map",routePick="from";
const workspaceAnchor=document.createComment("workspace location");
$("workspace").before(workspaceAnchor);
document.querySelector(".graph").append($("analysis-hierarchy"));
function setViewerMode(mode){
 viewerMode=mode;const isMap=mode==="map";
 for(const [id,value] of [["viewer-map","map"],["viewer-tree","list"],["viewer-visual","visual"]])$(id).setAttribute("aria-pressed",String(mode===value));
 document.querySelector(".graph-tools").hidden=!isMap;$("graph-wrap").hidden=!isMap;document.querySelector(".graph-bottom").hidden=!isMap;$("analysis-hierarchy").hidden=isMap;
 if(!graph)return;if(isMap){renderMap(filtered());}else{hierarchyMode=mode;renderHierarchy();}
}
for(const [id,mode] of [["viewer-map","map"],["viewer-tree","list"],["viewer-visual","visual"]])$(id).addEventListener("click",()=>setViewerMode(mode));
function setRoutePick(which){routePick=which;for(const value of ["from","to"])$("route-pick-"+value).setAttribute("aria-pressed",String(value===which));$("route-pick-status").textContent=which==="from"?"Selecciona el origen en el visualizador. Verde: origen; ámbar discontinuo: destino.":"Selecciona el destino en el visualizador. Verde: origen; ámbar discontinuo: destino.";}
function markRouteEndpoints(){for(const [id,el] of nodeElements){const url=byId.get(id)?.url,from=analystView==="routes"&&url===$("route-from").value.trim(),to=analystView==="routes"&&url===$("route-to").value.trim();el.classList.toggle("route-origin",from);el.classList.toggle("route-destination",to);el.setAttribute("aria-label",(from?"Origen: ":"")+(to?"Destino: ":"")+url);}}
for(const value of ["from","to"])$("route-pick-"+value).addEventListener("click",()=>setRoutePick(value));
function selectVisualPage(id,reveal,locate=true){choose(id,reveal);if(!byId.has(id))return;for(const button of $("analysis-hierarchy").querySelectorAll("[data-page-id]"))button.setAttribute("aria-current",String(button.dataset.pageId===id));if(viewerMode==="visual"&&locate){const node=byId.get(id),parts=hierarchyParts(node.url);if(hierarchyPrefix.some((part,i)=>parts[i]!==part))resetHierarchy();locateSitemap(node);}if(analystView==="routes"){selectRouteEndpoint("route-"+routePick,byId.get(id).url);if(routePick==="from")setRoutePick("to");}}
const TABLE_SIZE=50,metricLabels={clicks:"Clics",impressions:"Impresiones",ctr:"CTR",position:"Posición media"};
function finalize(v){return v?{clicks:v.clicks,impressions:v.impressions,ctr:v.impressions?v.clicks/v.impressions:null,position:v.impressions?v.weighted/v.impressions:null}:null;}
function metricValue(key,value){return key==="ctr"?ctr(value):fmt(value);}
function metricCells(m){return ["clicks","impressions","ctr","position"].map(k=>metricValue(k,m?.[k]));}
function metricRaw(m){return ["clicks","impressions","ctr","position"].map(k=>m?.[k]??null);}
function coverageText(){return analytics?analytics.property+" · "+analytics.start+" / "+analytics.end+" · "+analytics.coverage.length+"/"+analytics.days+" días recogidos · "+analytics.capped+" limitados":"Sin datos de Google aplicados.";}
function summary(target,items){$(target).replaceChildren(...items.map(([k,v])=>{const d=text("div",null,"summary-item");d.append(text("span",k),text("strong",v));return d;}));}
function table(target,headers,rows,empty="No hay resultados para esta selección.",lengthAscending=null){
 const root=$(target);root.replaceChildren();if(!rows.length){root.append(text("p",empty,"empty"));return;}
 const t=text("table",null,"data-table"),head=text("thead"),tr=text("tr");
 // Fixed CSS pixel widths per column role; row height remains content-driven.
 const widths={"URL":390,"Consulta":250,"Longitud":76,"Serie":320,"Fecha":106,"Cobertura":145,"Indicio":175,"Evidencia":320,"Grupo o página":320,"URL con impr.":100,"HTTP":60,"Prof.":55,"Entrantes":85,"Salientes":85,"Clics":72,"Impr.":88,"CTR":68,"Posición":78,"Observadas":90,"Errores":74,"Enlaces internos":115,"Página externa":320,"Destino":320,"Otra URL (Google)":260,"URL histórica":320,"Destino observado":320,"Canónica":270,"Procedencia":155,"Estado":180,"Última impresión":135,"Último clic":130,"Clics hist.":95,"Impr. hist.":95,"Host externo":180};
 const lengthIndex=headers.indexOf("Longitud");
 const columns=text("colgroup"),sizes=headers.map(h=>target==="hierarchy-table"&&h==="URL"?96:widths[h]??112);
 const minimum=sizes.reduce((a,b)=>a+b,0);
 for(const size of sizes){const col=text("col");col.style.width=100*size/minimum+"%";columns.append(col);}
 t.style.width="100%";t.style.minWidth=minimum+"px";t.append(columns);
 for(const [i,value] of headers.entries()){
 const th=text("th");th.scope="col";
 const keys=target==="rank-table"?["url","http","depth","incoming","outgoing","clicks","impressions","ctr","position"]:target==="term-table"?["term","length","pages","clicks","impressions","ctr","position"]:null;
 if(keys){const isRank=target==="rank-table",key=keys[i],select=$(isRank?"rank-sort":"term-sort"),direction=isRank?rankDirection:termDirection,active=select.value===key,asc=direction??defaultAscending(key);
  th.setAttribute("aria-sort",active?(asc?"ascending":"descending"):"none");
  const button=text("button",value+(active?(asc?" ↑":" ↓"):""),"sort-header");
  button.addEventListener("click",()=>{const next=active?!asc:defaultAscending(key);select.value=key;if(isRank){rankDirection=next;rankOffset=0;renderPages();}else{termDirection=next;termOffset=0;renderTerms();}});
  if(key==="length")button.title="Número de palabras de la consulta";
  th.append(button);
 }else if(i===lengthIndex){queryLengthHeader(th,lengthAscending,next=>table(target,headers,rows,empty,next));}
 else th.textContent=value;
 tr.append(th);
 }head.append(tr);t.append(head);
 const ordered=lengthIndex>=0&&lengthAscending!==null?[...rows].sort((a,b)=>(lengthAscending?1:-1)*(a[lengthIndex]-b[lengthIndex])):rows;
 const body=text("tbody");for(const row of ordered){const line=text("tr");for(const value of row){const cell=text("td");cell.append(value instanceof Node?value:document.createTextNode(String(value??"—")));line.append(cell);}body.append(line);}t.append(body);root.append(t);
}
function rowButton(value,fn){const b=text("button",value,"table-link");b.type="button";b.addEventListener("click",fn);return b;}
function pageLink(url){const root=text("span",null,"page-links"),id=byURL.get(url);root.append(externalPageLink(url));if(id){const b=actionIconButton("map","Localizar en el mapa",()=>{showAnalysis("explore");setViewerMode("map");choose(id,true);});b.classList.add("inspect-page-icon");b.title="Localizar en el mapa";b.setAttribute("aria-label","Localizar en el mapa: "+url);root.append(b);}return root;}
function actionIconButton(symbol,title,fn,kind=""){const b=rowButton("",fn);b.append(controlIcon(symbol));b.classList.add("icon-action","mini-action");if(kind)b.classList.add(kind);b.title=title;b.setAttribute("aria-label",title);return b;}
function historyPageButton(url){const b=actionIconButton("history","Ver evolución de esta página",()=>openPageHistory(url));b.classList.add("inspect-page-icon","history-page-icon");b.title="Ver evolución de esta página";b.setAttribute("aria-label","Ver evolución de "+url);return b;}
function openPageHistory(url){breakdownPages.clear();applyBreakdown(url);showAnalysis("history");}
function rankedPageLink(url){const root=text("div",null,"ranked-page-url"),actions=text("span",null,"ranked-page-actions"),id=byURL.get(url);if(id){const button=actionIconButton("map","Localizar en el mapa: "+url,()=>{showAnalysis("explore");setViewerMode("map");choose(id,true);});actions.append(button);}else actions.append(text("span",null,"ranked-action-placeholder"));actions.append(historyPageButton(url));const content=text("div",null,"ranked-page-content");content.append(externalPageLink(url));if(redirectHops(url).length)content.append(redirectDetails(url));else if([301,302,303,307,308].includes(byId.get(id)?.status))content.append(text("small","Destino no registrado","muted"));root.append(actions,content);return root;}
function showAnalysis(name){
 if(!graph)return;if(name==="hierarchy"){name="explore";setViewerMode("list");}analystView=name;const visual=name==="explore"||name==="routes";if(name==="routes")$("route-viewer-slot").append($("workspace"));else workspaceAnchor.after($("workspace"));$("workspace").hidden=!visual;$("analysis").hidden=name==="explore";
 for(const b of document.querySelectorAll("[data-view]"))b.setAttribute("aria-pressed",String(b.dataset.view===name));
 const scopePicker=$("top-page-scope"),scopeTarget=name==="reports"?$("analysis-reports").querySelector(".report-secondary"):$("analysis-"+name)?.querySelector(".analysis-controls");if(["terms","history","reports"].includes(name)&&scopeTarget){scopeTarget.prepend(scopePicker);scopePicker.hidden=false;}else scopePicker.hidden=true;$("page-suggestions").hidden=true;
 for(const key of ["pages","terms","history","routes","audit","backlinks","url-history","reports","chat"])$("analysis-"+key).hidden=key!==name;
 if(visual){refresh({layout:false});setViewerMode(viewerMode);}if(name!=="explore"){hideHover();renderAnalysis();}if(typeof syncChat==="function")syncChat();
}
function clearRouteMap(){routeMap=null;$("exit-route-map").hidden=true;}
function resetAnalysisGraph(){
 clearRouteMap();resetHierarchy();viewerMode="map";
 analystView="explore";rankOffset=termOffset=auditOffset=0;lastRoute=null;activeTerm=null;clearSeriesSelections();
 $("analysis-nav").hidden=false;$("route-from").value="";$("route-to").value="";setRoutePick("from");
 $("route-result").replaceChildren();for(const id of ["route-from","route-to"])$(id+"-suggestions").hidden=true;
 showAnalysis("explore");
}
function defaultAscending(key){return ["url","term","position","depth","http"].includes(key);}
function compareMetric(a,b,key,ascending=defaultAscending(key)){
 const actual=key==="http"?"status":key,x=a[actual],y=b[actual];
 if(x==null)return y==null?0:1;if(y==null)return -1;
 const diff=typeof x==="string"?x.localeCompare(y):x-y;
 return ascending?diff:-diff;
}
function pageRows(){
 const rows=graph.nodes.map(n=>({url:n.url,id:n.id,title:n.title,observed:n.observed,status:n.status,depth:n.depth,incoming:count(n),outgoing:outgoing.get(n.id).length,error:bad(n),...finalize(analystData?.allPages.get(n.url))}));
 if(analystData)for(const [url,m] of analystData.allPages)if(!byURL.has(url))rows.push({url,id:null,title:null,observed:null,status:null,depth:null,incoming:null,outgoing:null,error:false,...finalize(m)});
 const q=$("rank-search").value.toLowerCase(),state=$("rank-state").value,order=$("rank-sort").value,http=$("rank-http").value,term=$("rank-query-search").value.trim().toLowerCase();
 const termMatches=term?new Set():null;if(termMatches)for(const r of analystData?.records||[])if(r[2].toLowerCase().includes(term))termMatches.add(r[1]);
 return rows.filter(r=>(!termMatches||termMatches.has(r.url))&&(http==="all"||http==="none"&&r.status==null||r.status!=null&&http===Math.floor(r.status/100)+"xx"||http===String(r.status))&&pageMatches(r.url,r.title,q)&&(state==="all"||state==="matched"&&r.id||state==="unmatched"&&!r.id||state==="error"&&r.error)).sort((a,b)=>compareMetric(a,b,order,rankDirection??defaultAscending(order))||a.url.localeCompare(b.url));
}
function paginate(rows,offset,key){
 const start=Math.min(offset,Math.max(0,Math.floor((rows.length-1)/TABLE_SIZE)*TABLE_SIZE));
 $(key+"-count").textContent=(rows.length?start+1:0)+"–"+Math.min(start+TABLE_SIZE,rows.length)+" de "+fmt(rows.length);
 $(key+"-prev").disabled=start===0;$(key+"-next").disabled=start+TABLE_SIZE>=rows.length;return [start,rows.slice(start,start+TABLE_SIZE)];
}
function totalMetrics(records){const m=new Map();for(const [,,,c,i,p] of records)add(m,"all",c,i,p);return finalize(m.get("all"));}
function renderPages(){
 const http=$("rank-http"),current=http.value;for(const option of [...http.options].filter(o=>o.dataset.code))option.remove();for(const code of [...new Set(graph.nodes.map(n=>n.status).filter(n=>n!=null))].sort((a,b)=>a-b)){const option=text("option",String(code));option.value=String(code);option.dataset.code="1";http.append(option);}http.value=[...http.options].some(o=>o.value===current)?current:"all";
 const rows=pageRows(),[start,slice]=paginate(rows,rankOffset,"rank");rankOffset=start;
 summary("rank-summary",[["URL del filtro",fmt(rows.length)],["Con filas Google",fmt(rows.filter(r=>r.clicks!=null).length)],["Fuera del grafo",fmt(rows.filter(r=>!r.id).length)]]);
 table("rank-table",["URL","HTTP","Prof.","Entrantes","Salientes","Clics","Impr.","CTR","Posición"],slice.map(r=>[rankedPageLink(r.url),r.status,r.depth,r.incoming,r.outgoing,...metricCells(r)]));
}
function scopedRecords(){return analystData?(termScope.size?analystData.records.filter(r=>termScope.has(r[1])):analystData.records):[];}
function scopedTerms(){
 if(!analystData)return {terms:new Map(),pages:new Map()};
 if(!termScope.size)return {terms:analystData.terms,pages:analystData.termPages};
 const terms=new Map(),pages=new Map();for(const [,url,term,c,i,p] of scopedRecords()){add(terms,term,c,i,p);if(i>0){if(!pages.has(term))pages.set(term,new Set());pages.get(term).add(url);}}
 return {terms,pages};
}
function scopeDescription(){return termScope.size?termScope.size+" URL seleccionadas":"Todas las URL";}
function termRows(){
 if(!analystData)return [];
 const q=$("term-search").value.toLowerCase(),shared=$("term-overlap").value==="shared",order=$("term-sort").value,{terms,pages}=scopedTerms();
 return [...terms].map(([term,m])=>({term,length:queryWordCount(term),pages:pages.get(term)?.size||0,...finalize(m)})).filter(r=>r.term.toLowerCase().includes(q)&&(!shared||r.pages>1)).sort((a,b)=>compareMetric(a,b,order,termDirection??defaultAscending(order))||a.term.localeCompare(b.term));
}
function clearSeriesSelections(){termScope.clear();comparisonSeries=[];breakdownPages.clear();breakdownTerms.clear();breakdownSearch="";$("breakdown-page").value="";$("breakdown-suggestions").hidden=true;renderScopeChips();}
function availablePage(url){const logical=pageIdentityURL(url);return byURL.has(logical)||!!analystData?.allPages.has(logical); }
function suggestedPages(input,limit=12,excluded=new Set(),graphOnly=false){
 if(!graph)return [];
 const q=input.trim().toLowerCase(),items=new Map(graph.nodes.map(n=>[n.url,n.title||""]));
 if(!graphOnly)for(const url of analystData?.allPages.keys()||[])if(!items.has(url))items.set(url,"");
 return [...items].filter(([url,title])=>!excluded.has(url)&&pageMatches(url,title,q))
 .sort((a,b)=>(analystData?.allPages.get(b[0])?.impressions??0)-(analystData?.allPages.get(a[0])?.impressions??0)||a[0].localeCompare(b[0])).slice(0,limit);
}
function showPageSuggestions(){
 const root=$("page-suggestions"),items=suggestedPages($("term-page-input").value);
 root.replaceChildren(...items.map(([url,title])=>{const b=rowButton(title?title+" · "+url:url,()=>{addScopePage(url);$("term-page-input").value="";root.hidden=true;});b.title=url;return b;}));
 if(!items.length)root.append(text("small","Sin páginas coincidentes.","muted"));
 root.hidden=false;
}
function refreshAnalysisOptions(){
 const pages=$("analysis-page-options"),terms=$("analysis-term-options");pages.replaceChildren();terms.replaceChildren();
 for(const [value,title] of suggestedPages("",3000)){const o=document.createElement("option");o.value=value;o.label=title;pages.append(o);}
 for(const value of [...(analystData?.terms.keys()||[])].slice(0,3000)){const o=document.createElement("option");o.value=value;terms.append(o);}
}
function renderScopeChips(){
 const termRoot=$("term-page-chips"),histRoot=$("history-chips");termRoot.replaceChildren();histRoot.replaceChildren();
 if(!termScope.size)termRoot.append(text("span","Todas las URL","muted"));
 for(const url of termScope)termRoot.append(rowButton(url+" ×",()=>{termScope.delete(url);termOffset=0;renderScopeChips();renderAnalysis();}));
 if(!comparisonSeries.length)histRoot.append(text("span","Añade páginas o consultas para compararlas.","muted"));
 for(const s of comparisonSeries)histRoot.append(rowButton(seriesLabel(s)+" ×",()=>{comparisonSeries=comparisonSeries.filter(x=>x!==s);renderScopeChips();renderHistory();}));
}
function addScopePage(value){
 const url=pageIdentityURL(value.trim());if(!availablePage(url)){status("Introduce una URL exacta del grafo o SQLite.",true);return;}
 if(termScope.size>=100&&!termScope.has(url)){status("Máximo 100 URL seleccionadas.",true);return;}
 termScope.add(url);termOffset=0;renderScopeChips();renderAnalysis();info();
}
function seriesLabel(s){return s.kind==="page"?"URL: "+s.value:s.kind==="pair"?"URL: "+s.page+" · Consulta: "+s.value:"Consulta: "+s.value;}
function addSeries(kind,value,page=null){
 if(kind==="page")value=pageIdentityURL(value);if(kind==="pair")page=pageIdentityURL(page);
 const valid=kind==="page"?availablePage(value):kind==="term"?analystData?.terms.has(value):kind==="pair"&&analystData?.records.some(r=>r[1]===page&&r[2]===value);
 if(!valid){status("Introduce una URL, consulta o combinación exacta de los datos cargados.",true);return false;}
 if(!comparisonSeries.some(s=>s.kind===kind&&s.value===value&&s.page===page)){if(comparisonSeries.length>=8){status("Máximo 8 series.",true);return false;}comparisonSeries.push({kind,value,page});}
 $("history-scope").value="compare";renderScopeChips();renderHistory();info();return true;
}
function renderTerms(){
 const rows=termRows(),[start,slice]=paginate(rows,termOffset,"term");termOffset=start;
 table("term-table",["Consulta","Longitud","URL con impr.","Clics","Impr.","CTR","Posición"],slice.map(r=>[rowButton(r.term||"(consulta vacía)",()=>{activeTerm=r.term;renderTerms();}),r.length,r.pages,...metricCells(r)]),analytics?"No hay consultas coincidentes.":"Carga el SQLite para analizar consultas.");
 const detail=$("term-detail"),{terms}=scopedTerms();detail.replaceChildren();if(activeTerm==null||!terms.has(activeTerm)){detail.append(text("h3","Detalle de consulta"),text("p","Selecciona un término para ver las URL y sus métricas.","muted"));return;}
 detail.append(text("h3",activeTerm||"(consulta vacía)"));
 const m=new Map();for(const [,page,term,c,i,p] of scopedRecords())if(term===activeTerm)add(m,page,c,i,p);
 const sorted=[...m].sort((a,b)=>b[1].impressions-a[1].impressions||a[0].localeCompare(b[0]));
 const termActions=text("div",null,"term-actions");termActions.append(actionIconButton("history","Ver evolución de esta consulta",()=>{$("history-scope").value="term";showAnalysis("history");}),actionIconButton("plus","Añadir consulta a comparación",()=>{if(addSeries("term",activeTerm))showAnalysis("history");},"accept-action"),contextualHelp("Varias URL para una consulta son indicios de revisión, no prueba de canibalización.","Coincidencias de consultas"));detail.append(metricGrid([["Clics",fmt(terms.get(activeTerm).clicks)],["Impresiones",fmt(terms.get(activeTerm).impressions)]]),termActions);
 for(const [url,v] of sorted.slice(0,100)){const line=text("div",null,"term-page");const detailActions=text("div",null,"term-actions");detailActions.append(text("small",fmt(v.clicks)+" clics · "+fmt(v.impressions)+" impr."),actionIconButton("plus","Comparar URL + consulta",()=>{if(addSeries("pair",activeTerm,url))showAnalysis("history");},"accept-action"));line.append(pageLink(url),detailActions);detail.append(line);}
 detail.append(text("p",Math.min(sorted.length,100)+"/"+sorted.length+" URL con filas visibles","muted"));
}
function historyRows(kind=null,value=null,page=null){
 if(!analytics||!analystData)return [];
 const scope=kind??$("history-scope").value,node=byId.get(selected),m=new Map(),coverage=new Map(analytics.coverage.map(r=>[r[0],r[1]]));
 const needle=kind===null?(scope==="page"?node?.url:activeTerm):value;
 for(const [d,url,term,c,i,p] of analystData.records)if(scope==="all"||scope==="page"&&url===needle||scope==="term"&&needle!==null&&term===needle&&(!termScope.size||termScope.has(url))||scope==="pair"&&url===page&&term===needle)add(m,d,c,i,p);
 const rows=[];for(let i=0;i<analytics.days;i++){const day=new Date(Date.parse(analytics.start)+i*86400000).toISOString().slice(0,10);rows.push({day,coverage:coverage.get(day)||"missing",metrics:finalize(m.get(day))});}return rows;
}
function historyLabel(){const scope=$("history-scope").value;return scope==="page"?(byId.get(selected)?.url||"Sin página seleccionada"):scope==="term"?(activeTerm??"Sin consulta seleccionada")+" · "+scopeDescription():scope==="breakdown"?(breakdownPages.size?fmt(breakdownPages.size)+" URL · total y consultas":"Selecciona páginas"):scope==="compare"?"Comparación de series":"Todas las filas visibles de la propiedad";}
const SERIES_COLORS=["#087e83","#3959a7","#ae6833","#8558a6","#b04465","#537f31","#276b91","#6a5a46"];
function pageTermRanking(){
 const m=new Map();for(const [,page,term,c,i,p] of analystData?.records||[])if(breakdownPages.has(page))add(m,term,c,i,p);
 const key=$("breakdown-order").value;return [...m].sort((a,b)=>b[1][key]-a[1][key]||a[0].localeCompare(b[0]));
}
function resetBreakdownTerms(){breakdownSearch="";breakdownTerms=new Set(pageTermRanking().slice(0,5).map(([term])=>term));}
function applyBreakdown(url){
 if(!url)return;url=pageIdentityURL(url);
 if(!availablePage(url)){status("Selecciona una URL de las sugerencias.",true);return;}
 if(breakdownPages.size>=100&&!breakdownPages.has(url)){status("Máximo 100 URL seleccionadas.",true);return;}
 if(!breakdownPages.has(url)){breakdownPages.add(url);resetBreakdownTerms();}
 $("breakdown-page").value="";$("breakdown-suggestions").hidden=true;
 $("history-scope").value="breakdown";renderHistory();info();
}
function showBreakdownSuggestions(event){
 const input=$("breakdown-page"),root=$("breakdown-suggestions"),q=input.value.trim();
 if(!q){root.hidden=true;return;}
 const exact=availablePage(q),logical=pageIdentityURL(q);
 // Pasting a complete URL is unambiguous. Typing never consumes a prefix.
 if(exact&&!breakdownPages.has(logical)&&event?.inputType==="insertFromPaste"){applyBreakdown(logical);return;}
 const items=suggestedPages(q,exact?11:12,new Set([...breakdownPages,logical]));
 if(exact&&!breakdownPages.has(logical))items.unshift([logical,byId.get(byURL.get(logical))?.title||""]);
 root.replaceChildren(...items.map(([url,title])=>{const b=rowButton(title?title+" · "+url:url,()=>applyBreakdown(url));b.title=url;return b;}));
 if(!items.length)root.append(text("small","Sin páginas nuevas coincidentes.","muted"));
 root.hidden=false;
}
function confirmBreakdown(){
 const q=$("breakdown-page").value.trim();if(availablePage(q)){applyBreakdown(q);return;}
 const matches=suggestedPages(q,2,breakdownPages);if(q&&matches.length===1){applyBreakdown(matches[0][0]);return;}
 showBreakdownSuggestions();
}
function renderBreakdown(){
 const root=$("breakdown-terms"),pages=$("breakdown-pages"),rank=pageTermRanking(),wasOpen=!!root.querySelector("details[open]");root.replaceChildren();pages.replaceChildren();
 for(const url of breakdownPages){const b=rowButton(url+" ×",()=>{breakdownPages.delete(url);resetBreakdownTerms();if(!breakdownPages.size)$("history-scope").value="all";renderHistory();});b.title="Quitar "+url;pages.append(b);}
 if(!breakdownPages.size){root.append(text("span","Selecciona páginas.","muted"));return;}
 const details=text("details",null,"query-details"),heading=text("summary","Elegir consultas ("+breakdownTerms.size+"/7)");details.open=wasOpen;details.append(heading);
 const search=text("input");search.type="search";search.value=breakdownSearch;search.placeholder="Buscar consulta";search.setAttribute("aria-label","Buscar consulta de las páginas");
 const results=text("div",null,"breakdown-options");
 function draw(){results.replaceChildren();const q=search.value.toLowerCase(),matches=rank.filter(([term])=>term.toLowerCase().includes(q)),items=matches.slice(0,40);
 for(const [term,m] of items){const label=text("label",null,"query-option"),check=text("input");check.type="checkbox";check.checked=breakdownTerms.has(term);check.disabled=!check.checked&&breakdownTerms.size>=7;
 check.addEventListener("change",()=>{if(check.checked)breakdownTerms.add(term);else breakdownTerms.delete(term);renderHistory();});
 label.append(check,document.createTextNode((term||"(consulta vacía)")+" · "+fmt(m.impressions)+" impr."));results.append(label);}
 results.append(text("small",items.length+"/"+matches.length+" consultas coincidentes","muted"));}
 search.addEventListener("input",()=>{breakdownSearch=search.value;draw();});
 for(const term of breakdownTerms)root.append(rowButton((term||"(consulta vacía)")+" ×",()=>{breakdownTerms.delete(term);renderHistory();}));
 details.append(search,results);root.append(details);draw();
}
function breakdownHistory(){
 if(!analytics||!analystData||!breakdownPages.size)return [];
 const totals=new Map(),byTerm=new Map([...breakdownTerms].map(term=>[term,new Map()]));
 for(const [day,url,term,c,i,p] of analystData.records){if(!breakdownPages.has(url))continue;add(totals,day,c,i,p);if(byTerm.has(term))add(byTerm.get(term),day,c,i,p);}
 const coverage=new Map(analytics.coverage.map(r=>[r[0],r[1]]));
 const rows=m=>Array.from({length:analytics.days},(_,i)=>{const day=new Date(Date.parse(analytics.start)+i*86400000).toISOString().slice(0,10);return {day,coverage:coverage.get(day)||"missing",metrics:finalize(m.get(day))};});
 const totalLabel=breakdownPages.size===1?"Total URL: "+[...breakdownPages][0]:"Total conjunto ("+breakdownPages.size+" URL)";
 return [{label:totalLabel,rows:rows(totals)},...[...byTerm].map(([term,m])=>({label:"Consulta: "+term,rows:rows(m)}))];
}
function selectedHistory(){
 if($("history-scope").value==="breakdown")return breakdownHistory();
 if($("history-scope").value==="compare")return comparisonSeries.map(s=>({label:seriesLabel(s),rows:historyRows(s.kind,s.value,s.page)}));
 return [{label:historyLabel(),rows:historyRows()}];
}
function buildHistoryChart(series,key){
 const rows=series[0]?.rows||[],finite=series.flatMap(s=>s.rows.map(r=>r.metrics?.[key]??null)).filter(v=>v!==null);
 if(!finite.length)return text("p","No hay valores disponibles para esta selección.","empty");
 const w=900,h=260,l=70,r=25,t=25,b=45,plotW=w-l-r,plotH=h-t-b,max=Math.max(...finite,0),min=key==="position"?Math.min(...finite):0;
 const low=key==="position"?Math.max(1,min-.5):0,high=Math.max(max+(key==="position"?0.5:0),low+(key==="ctr"?0.001:1)),x=i=>l+(rows.length===1?plotW/2:i*plotW/(rows.length-1)),y=v=>t+(key==="position"?(v-low)/(high-low):(high-v)/(high-low))*plotH;
 const chart=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"img","aria-label":metricLabels[key]+" por día. "+(key==="position"?"Posiciones mejores arriba.":"Valores mayores arriba.")});
 for(let i=0;i<=4;i++){const v=low+(high-low)*i/4,yy=y(v);chart.append(svg("line",{x1:l,y1:yy,x2:w-r,y2:yy,class:"chart-grid"}));const label=svg("text",{x:l-9,y:yy+4,"text-anchor":"end",class:"axis-label"});label.textContent=metricValue(key,v);chart.append(label);}
 for(const [j,s] of series.entries()){
  let prev=null;const color=SERIES_COLORS[j%SERIES_COLORS.length];
  for(let i=0;i<s.rows.length;i++){const v=s.rows[i].metrics?.[key];if(v==null){prev=null;continue;}const point=[x(i),y(v)];if(prev){const line=svg("line",{x1:prev[0],y1:prev[1],x2:point[0],y2:point[1],"stroke-width":2.4,stroke:color});chart.append(line);}
   const dot=svg("circle",{cx:point[0],cy:point[1],r:rows.length>90?2.5:4,fill:color,stroke:s.rows[i].coverage==="row_cap"?"#b77713":"white","stroke-width":s.rows[i].coverage==="row_cap"?2:.7}),tip=svg("title");tip.textContent=s.label+" · "+s.rows[i].day+" · "+metricValue(key,v)+" · "+s.rows[i].coverage;dot.append(tip);chart.append(dot);prev=point;}
 }
 for(const i of new Set([0,Math.floor((rows.length-1)/2),rows.length-1])){const label=svg("text",{x:x(i),y:h-15,"text-anchor":i===0?"start":i===rows.length-1?"end":"middle",class:"axis-label"});label.textContent=rows[i].day;chart.append(label);}return chart;
}
function seriesLegend(series){const el=text("div",null,"series-legend");for(const [j,s] of series.entries()){const item=text("span");const dot=text("i",null,"section-dot");dot.style.backgroundColor=SERIES_COLORS[j%SERIES_COLORS.length];item.append(dot,document.createTextNode(s.label));el.append(item);}return el;}
function renderHistory(){
 const series=selectedHistory(),key=$("history-metric").value,breakdown=$("history-scope").value==="breakdown",compare=$("history-scope").value==="compare"||breakdown;
 $("history-breakdown").hidden=!breakdown;if(breakdown)renderBreakdown();
 $("top-page-scope").hidden=!(["term","compare"].includes($("history-scope").value)&&analystView==="history");
 $("history-compare").hidden=!compare||breakdown;$("history-caption").replaceChildren(text("span",historyLabel()),contextualHelp(coverageText(),"Intervalo y cobertura de Search Console"));
 if(breakdown&&breakdownPages.size&&!analytics)$("history-caption").append(text("span","Abre el SQLite y aplica un intervalo de Search Console.","history-warning"));
 else if(breakdown&&breakdownPages.size&&!series[0]?.rows.some(r=>r.metrics))$("history-caption").append(text("span","Las páginas seleccionadas no tienen filas visibles en este intervalo.","history-warning"));
 const rows=series[0]?.rows||[],m=new Map();for(const r of rows)if(r.metrics){const v=r.metrics;add(m,"total",v.clicks,v.impressions,v.position??0);}
 if(compare){$("history-summary").replaceChildren();if(breakdown){const totals=finalize(m.get("total"));summary("history-summary",["clicks","impressions","ctr","position"].map(k=>[metricLabels[k],metricValue(k,totals?.[k])]));}$("history-summary").append(seriesLegend(series));}else{const totals=finalize(m.get("total"));summary("history-summary",["clicks","impressions","ctr","position"].map(k=>[metricLabels[k],metricValue(k,totals?.[k])]));}
 $("history-chart").replaceChildren(buildHistoryChart(series,key));
 table("history-table",[...(compare?["Serie"]:[]),"Fecha","Cobertura","Clics","Impr.","CTR","Posición"],series.flatMap(s=>s.rows.map(r=>[...(compare?[s.label]:[]),r.day,r.coverage==="missing"?"Ausente":r.coverage==="row_cap"?"Limitada":"Filas visibles agotadas",...metricCells(r.metrics)])));
}
function shortestPath(from,to,undirected=false){
 if(!byId.has(from)||!byId.has(to))return null;
 const prev=new Map([[from,null]]),queue=[from];
 for(let i=0;i<queue.length&&!prev.has(to);i++){const id=queue[i];for(const e of outgoing.get(id)){if(!prev.has(e.target)){prev.set(e.target,{id,edge:e,forward:true});queue.push(e.target);}}if(undirected)for(const e of incoming.get(id)){if(!prev.has(e.source)){prev.set(e.source,{id,edge:e,forward:false});queue.push(e.source);}}}
 if(!prev.has(to))return null;const nodes=[to],steps=[];for(let id=to;id!==from;){const step=prev.get(id);steps.push(step);id=step.id;nodes.push(id);}return {nodes:nodes.reverse(),steps:steps.reverse(),distance:steps.length};
}
function route(){
 const root=$("route-result");root.replaceChildren();lastRoute=null;
 const from=byURL.get(pageIdentityURL($("route-from").value.trim())),to=byURL.get(pageIdentityURL($("route-to").value.trim())),undirected=$("route-mode").value==="undirected";
 if(!from||!to){root.append(text("p","Introduce dos URL exactas presentes en el JSON.","notice"));return;}
 const path=shortestPath(from,to,undirected);if(!path){root.append(text("p","No existe una ruta en los enlaces observados con esta dirección. La cobertura puede ser incompleta.","notice"));return;}
 lastRoute={from:$("route-from").value.trim(),to:$("route-to").value.trim(),mode:undirected?"undirected":"directed",distance:path.distance,steps:path.steps.map(s=>({source:byId.get(s.edge.source).url,target:byId.get(s.edge.target).url,forward:s.forward}))};
 if(path.nodes.length<=MAP_LIMIT){clearRouteMap();routeMap=path;$("exit-route-map").hidden=false;coords=new Map();setViewerMode("map");}else root.append(text("p","La ruta supera el límite del mapa; consulta sus pasos a continuación.","notice"));
 root.append(metricGrid([["Distancia mínima",path.distance+" enlaces"],["Modo",undirected?"Conectividad":"Dirigido"]]));
 const details=text("details",null,"route-details");details.append(text("summary","Ver pasos de la ruta"));const list=text("ol",null,"route-chain");for(let i=0;i<Math.min(path.nodes.length,200);i++){const n=byId.get(path.nodes[i]),li=text("li");if(i){const s=path.steps[i-1];li.append(text("span",s.forward?"↓ enlace observado":"↑ enlace recorrido al revés","route-arrow"));}li.append(pageLink(n.url));list.append(li);}details.append(list);root.append(details);if(path.nodes.length>200)details.append(text("p","Primeros 200 nodos; la distancia y los pasos del informe son completos.","notice"));
}
const auditLabels={http:"HTTP de error enlazado",unreachable:"No alcanzada desde raíz","no-incoming":"Sin entrantes observados",deep:"Profundidad ≥ 4",title:"Sin título",description:"Sin descripción",h1:"Sin H1",ctr:"CTR para revisar"};
function auditRows(){
 const result=[],full=analytics&&analytics.coverage.length===analytics.days&&!analytics.capped;
 for(const n of graph.nodes){const addSignal=(kind,evidence)=>result.push({kind,url:n.url,evidence}),incomingOther=incoming.get(n.id).filter(e=>e.source!==n.id).length;
  if(n.status>=400&&incomingOther)addSignal("http","HTTP "+n.status+" · "+incomingOther+" páginas enlazan");
  if(!n.observed||n.status!==200||n.error)continue;
  if(n.depth==null)addSignal("unreachable","Sin ruta dirigida desde la raíz");
  if(n.url!==graph.site&&!incomingOther)addSignal("no-incoming","0 páginas distintas enlazan");
  if(n.depth>=4)addSignal("deep",n.depth+" enlaces desde la raíz");
  if(!n.title?.trim())addSignal("title","Título ausente");
  if(!n.description?.trim())addSignal("description","Descripción ausente");
  if(!n.h1?.some(s=>s.trim()))addSignal("h1","H1 ausente");
  const m=metrics.get(n.id);if(full&&m?.impressions>=100&&m.ctr<=.02&&m.position>=4&&m.position<=20)addSignal("ctr",fmt(m.impressions)+" impr. · CTR "+ctr(m.ctr)+" · posición "+fmt(m.position));
 }return result;
}
function auditContentRows(rows=auditRows()){return rows.filter(r=>(!$("audit-hide-downloads").checked||!downloadURL(r.url))&&(!$("audit-hide-wp-content").checked||!wpContentURL(r.url)));}
function selectedAudit(rows=auditRows()){const k=$("audit-kind").value;return auditContentRows(rows).filter(r=>k==="all"||r.kind===k);}
function renderAudit(){
 const all=auditContentRows(),rows=selectedAudit(all),[start,slice]=paginate(rows,auditOffset,"audit");auditOffset=start;
 summary("audit-summary",[["Indicios totales",fmt(all.length)],["URL afectadas",fmt(new Set(all.map(r=>r.url)).size)],["HTTP enlazados",fmt(all.filter(r=>r.kind==="http").length)],["Sin ruta desde raíz",fmt(all.filter(r=>r.kind==="unreachable").length)]]);
 table("audit-table",["Indicio","URL","Evidencia"],slice.map(r=>[auditLabels[r.kind],pageLink(r.url),r.evidence]));
}
function reportData(){
 const counts={};for(const r of auditRows())counts[r.kind]=(counts[r.kind]||0)+1;
 const totals=analystData?totalMetrics(analystData.records):null;
 return {report_version:1,site:graph.site,crawl_id:graph.crawl_id,snapshot_created_at:graph.created_at,coverage:graph.coverage,edge_count:graph.edges.length,analytics:analytics?{...analytics,totals,aggregation:"byPage",dimensions:["page","query"],note:"Visible page-query rows; not property totals or visits."}:null,audit_counts:counts,route:lastRoute};
}
function reportStructure(){
 const statuses=new Map(),sections=new Map(),sources=new Map(),depths=new Map();
 for(const n of graph.nodes){const status=n.status==null?(n.observed?"Sin HTTP":"No observada"):String(n.status);statuses.set(status,(statuses.get(status)||0)+1);const section=sectionKey(n),s=sections.get(section)||{pages:0,observed:0,errors:0,links:0,metrics:null};s.pages++;s.observed+=Number(n.observed);s.errors+=Number(bad(n));s.links+=outgoing.get(n.id).length;const a=analystData?.allPages.get(n.url);if(a){if(!s.metrics)s.metrics={clicks:0,impressions:0,weighted:0};s.metrics.clicks+=a.clicks;s.metrics.impressions+=a.impressions;s.metrics.weighted+=a.weighted;}sections.set(section,s);const depth=n.depth==null?"Sin ruta":String(n.depth);depths.set(depth,(depths.get(depth)||0)+1);for(const source of new Set(n.discovery_sources||[]))sources.set(source,(sources.get(source)||0)+1);}
 const sorted=m=>[...m].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]));return {statuses:sorted(statuses),depths:sorted(depths),sources:sorted(sources),sections:[...sections].sort((a,b)=>b[1].pages-a[1].pages||a[0].localeCompare(b[0])),occurrences:graph.edges.reduce((sum,e)=>sum+e.count,0)};
}
function renderReports(){
 const d=reportData(),root=$("report-content");root.replaceChildren(text("h3","Resumen del sitio"),text("p",d.site+" · "+(d.crawl_id||"")+" · "+coverageText(),"notice"),metricGrid([["Páginas observadas",fmt(d.coverage.observed)],["Páginas descubiertas",fmt(d.coverage.discovered)],["Enlaces dirigidos",fmt(d.edge_count)],["Indicios",fmt(Object.values(d.audit_counts).reduce((a,b)=>a+b,0))]]));
 if(d.analytics)root.append(metricGrid(["clicks","impressions","ctr","position"].map(k=>[metricLabels[k],metricValue(k,d.analytics.totals?.[k])])));
 const s=reportStructure();root.append(text("h3","Estructura y alcance"),metricGrid([["Secciones URL",fmt(s.sections.length)],["Apariciones de enlaces",fmt(s.occurrences)],["Sin ruta desde raíz",fmt(s.depths.find(([k])=>k==="Sin ruta")?.[1]||0)],["Estados HTTP",fmt(s.statuses.length)]]),text("h3","Indicios por categoría"),facts(Object.entries(d.audit_counts).map(([k,v])=>[auditLabels[k],v])));root.append(text("p","El informe PDF y Word incluye estructura por secciones, HTTP, profundidad, tendencias, principales páginas y consultas, oportunidades y auditoría.","muted"));
 if(d.route)root.append(text("p","Última ruta: "+d.route.from+" → "+d.route.to+" · "+d.route.distance+" enlaces","notice"));
}
let breakdownAnalytics=null;
function renderAnalysis(){
 if(!graph)return;
 if(typeof syncChat==="function")syncChat();
 if(breakdownAnalytics!==analystData){breakdownAnalytics=analystData;if(breakdownPages.size)resetBreakdownTerms();}
 refreshAnalysisOptions();renderScopeChips();
 if(analystView==="hierarchy")renderHierarchy();else if(analystView==="pages")renderPages();else if(analystView==="terms")renderTerms();else if(analystView==="history")renderHistory();else if(analystView==="audit")renderAudit();else if(analystView==="reports")renderReports();else if(analystView==="backlinks")renderBacklinks();else if(analystView==="url-history")renderUrlHistory();
 for(const id of ["terms-export","history-export","report-terms","report-history","terms-xlsx","history-xlsx","report-terms-xlsx","report-history-xlsx"])$(id).disabled=!analytics;
}
function csvCell(value){let s=value==null?"":String(value);if(typeof value==="string"&&(/^[\s\uFEFF]*[=+\-@＝＋－＠]/u.test(s)||/^[\t\r\n]/.test(s)))s="'"+s;return '"'+s.replaceAll('"','""')+'"';}
function csvText(headers,rows){return [headers,...rows].map(row=>row.map(csvCell).join(",")).join("\r\n")+"\r\n";}
function download(name,content,type){const blob=new Blob([content],{type});if(blob.size>64*1024*1024){status("La exportación supera 64 MiB.",true);return;}const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function tableExportData(kind){const context=[graph.site,graph.crawl_id,analytics?.property??null,analytics?.start??null,analytics?.end??null,analytics?.coverage.length??null,analytics?.days??null,analytics?.capped??null];
 let headers,rows;
 if(kind==="pages"){headers=["url","observed","http","depth","incoming","outgoing","clicks","impressions","ctr","position","observed_redirect_targets"];rows=pageRows().map(r=>[r.url,r.observed,r.status,r.depth,r.incoming,r.outgoing,...metricRaw(r),redirectTargets(r.url).join(" | ")||null]);}
 else if(kind==="terms"){headers=["query","query_word_count","selected_url_scope","pages_with_impressions","clicks","impressions","ctr","position"];rows=termRows().map(r=>[r.term,r.length,termScope.size?JSON.stringify([...termScope]):"all",r.pages,...metricRaw(r)]);}
 else if(kind==="history"){headers=["series","day","coverage","clicks","impressions","ctr","position"];rows=selectedHistory().flatMap(s=>s.rows.map(r=>[s.label,r.day,r.coverage,...metricRaw(r.metrics)]));}
 else{headers=["signal","url","evidence"];rows=selectedAudit().map(r=>[r.kind,r.url,r.evidence]);}
 return {headers,rows,contextHeaders:["site","crawl_id","property","start","end","collected_days","requested_days","capped_days"],context};
}
function exportCSV(kind){
 if(!graph)return;
 const {headers,rows,contextHeaders,context}=tableExportData(kind);
 download(kind+".csv","\uFEFF"+csvText([...contextHeaders,...headers],rows.map(row=>[...context,...row])),"text/csv;charset=utf-8");
}
for(const b of document.querySelectorAll("[data-view]"))b.addEventListener("click",()=>showAnalysis(b.dataset.view));
for(const [ids,fn] of [[["rank-search","rank-sort","rank-state","rank-http","rank-query-search"],()=>{rankDirection=null;rankOffset=0;renderPages();}],[["term-search","term-sort","term-overlap"],()=>{termDirection=null;termOffset=0;renderTerms();}],[["audit-kind","audit-hide-downloads","audit-hide-wp-content"],()=>{auditOffset=0;renderAudit();}],[["history-scope","history-metric"],renderHistory]])for(const id of ids)$(id).addEventListener(id.endsWith("search")?"input":"change",fn);
for(const [key,move] of [["rank",d=>{rankOffset+=d;renderPages();}],["term",d=>{termOffset+=d;renderTerms();}],["audit",d=>{auditOffset+=d;renderAudit();}]])for(const [direction,d] of [["prev",-TABLE_SIZE],["next",TABLE_SIZE]])$(key+"-"+direction).addEventListener("click",()=>move(d));
function clearRouteResult(){lastRoute=null;$("route-result").replaceChildren();if(routeMap){clearRouteMap();coords=new Map();if(viewerMode==="map"&&!$("workspace").hidden)renderMap(filtered());}}
function selectRouteEndpoint(id,url){$(id).value=pageIdentityURL(url);$(id+"-suggestions").hidden=true;clearRouteResult();markRouteEndpoints();}
function routeSuggestions(id){
 const input=$(id),root=$(id+"-suggestions"),q=input.value.trim(),logical=pageIdentityURL(q),items=suggestedPages(q,12,new Set(),true);
 if(byURL.has(logical)){const i=items.findIndex(([url])=>url===logical);if(i>=0)items.splice(i,1);items.unshift([logical,byId.get(byURL.get(logical))?.title||""]);items.length=Math.min(12,items.length);}
 root.replaceChildren(...items.map(([url,title])=>{const b=rowButton(title?title+" · "+url:url,()=>selectRouteEndpoint(id,url));b.title=url;return b;}));
 if(!items.length)root.append(text("small","Sin páginas coincidentes en el grafo.","muted"));root.hidden=false;
}
for(const [id,button] of [["route-from","route-use-from"],["route-to","route-use-to"]]){
 $(button).addEventListener("click",()=>selectRouteEndpoint(id,byId.get(selected)?.url||""));
 $(id).addEventListener("input",()=>{clearRouteResult();routeSuggestions(id);});
 $(id).addEventListener("focus",()=>routeSuggestions(id));
 $(id).addEventListener("keydown",e=>{if(e.key==="Escape")$(id+"-suggestions").hidden=true;if(e.key==="Enter"){e.preventDefault();const q=$(id).value.trim(),matches=suggestedPages(q,2,new Set(),true);if(byURL.has(pageIdentityURL(q)))selectRouteEndpoint(id,q);else if(matches.length===1)selectRouteEndpoint(id,matches[0][0]);else routeSuggestions(id);}});
}
document.addEventListener("click",e=>{for(const id of ["route-from","route-to"])if(!$(id).closest(".route-picker").contains(e.target))$(id+"-suggestions").hidden=true;});
$("route-mode").addEventListener("input",clearRouteResult);
$("route-swap").addEventListener("click",()=>{const from=$("route-from").value,to=$("route-to").value;selectRouteEndpoint("route-from",to);selectRouteEndpoint("route-to",from);});
$("exit-route-map").addEventListener("click",()=>{clearRouteMap();coords=new Map();refresh();});
$("route-run").addEventListener("click",()=>{for(const id of ["route-from","route-to"])$(id+"-suggestions").hidden=true;route();});$("route-clear").addEventListener("click",()=>{selectRouteEndpoint("route-from","");selectRouteEndpoint("route-to","");clearRouteMap();coords=new Map();setRoutePick("from");setViewerMode(viewerMode);});
for(const [id,kind] of [["pages-export","pages"],["terms-export","terms"],["history-export","history"],["audit-export","audit"],["report-pages","pages"],["report-terms","terms"],["report-history","history"],["report-audit","audit"]])$(id).addEventListener("click",()=>exportCSV(kind));
$("report-json").addEventListener("click",()=>download("seo-summary.json",JSON.stringify(reportData(),null,2),"application/json"));

$("term-page-add").addEventListener("click",()=>{addScopePage($("term-page-input").value);$("term-page-input").value="";$("page-suggestions").hidden=true;});
$("term-page-selected").addEventListener("click",()=>{if(selected)addScopePage(byId.get(selected).url);});
$("term-page-clear").addEventListener("click",()=>{termScope.clear();termOffset=0;renderScopeChips();renderAnalysis();});
$("term-page-input").addEventListener("input",showPageSuggestions);$("term-page-input").addEventListener("focus",showPageSuggestions);
$("term-page-input").addEventListener("keydown",e=>{if(e.key==="Escape")$("page-suggestions").hidden=true;if(e.key==="Enter"){e.preventDefault();const url=e.target.value.trim();if(availablePage(url)){addScopePage(url);e.target.value="";$("page-suggestions").hidden=true;}}});
document.addEventListener("click",e=>{if(!$("top-page-scope").contains(e.target))$("page-suggestions").hidden=true;});
$("breakdown-apply").addEventListener("click",confirmBreakdown);
$("breakdown-page").addEventListener("input",showBreakdownSuggestions);
$("breakdown-page").addEventListener("focus",showBreakdownSuggestions);
$("breakdown-page").addEventListener("keydown",e=>{if(e.key==="Escape")$("breakdown-suggestions").hidden=true;if(e.key==="Enter"){e.preventDefault();confirmBreakdown();}});
document.addEventListener("click",e=>{if(!e.target.closest(".history-page-picker"))$("breakdown-suggestions").hidden=true;});
$("breakdown-clear").addEventListener("click",()=>{breakdownPages.clear();resetBreakdownTerms();$("history-scope").value="all";renderHistory();});
$("breakdown-map").addEventListener("click",()=>{if(selected)applyBreakdown(byId.get(selected).url);});
$("breakdown-order").addEventListener("change",()=>{resetBreakdownTerms();renderHistory();});
$("history-page-add").addEventListener("click",()=>{addSeries("page",$("history-page-input").value.trim());$("history-page-input").value="";});
$("history-term-add").addEventListener("click",()=>{addSeries("term",$("history-term-input").value);$("history-term-input").value="";});
$("history-pair-add").addEventListener("click",()=>{if(addSeries("pair",$("history-term-input").value,$("history-page-input").value.trim())){$("history-page-input").value="";$("history-term-input").value="";}});
$("history-clear").addEventListener("click",()=>{comparisonSeries=[];renderScopeChips();renderHistory();});
function reportTable(headers,rows){
 const t=text("table",null,"print-table"),head=text("thead"),tr=text("tr");for(const v of headers)tr.append(text("th",v));head.append(tr);t.append(head);
 const body=text("tbody");for(const row of rows){const line=text("tr");for(const v of row)line.append(text("td",v??"—"));body.append(line);}t.append(body);return t;
}
function printSection(root,title,description){const s=text("section",null,"print-section");s.append(text("h2",title));if(description)s.append(text("p",description,"muted"));root.append(s);return s;}
function buildPrintReport(){
 const root=$("print-report"),d=reportData();root.replaceChildren();
 root.append(text("p","MARKETING WEB ANALYTICS","print-kicker"),text("h1","Informe de rendimiento web"),text("p",d.site),text("p","Snapshot: "+(d.snapshot_created_at||"")+" · "+d.crawl_id,"muted"),text("p",coverageText(),"notice"));
 const overview=printSection(root,"01 · Resumen ejecutivo","Cobertura del rastreo y métricas de las filas visibles de Google, no visitas totales ni volumen único de búsquedas.");
 overview.append(metricGrid([["Observadas",fmt(d.coverage.observed)],["Descubiertas",fmt(d.coverage.discovered)],["Enlaces dirigidos",fmt(d.edge_count)],["Indicios de revisión",fmt(Object.values(d.audit_counts).reduce((a,b)=>a+b,0))]]));
 const observed=d.coverage.observed,discovered=d.coverage.discovered,structure=reportStructure();
 overview.append(text("p","Cobertura estructural: "+observed+" de "+discovered+" URL observadas"+(discovered?" ("+fmt(100*observed/discovered)+" %)":"")+". Las restantes son URL descubiertas, no inspeccionadas."));
 const structureSection=printSection(root,"02 · Arquitectura y cobertura","Agrupación por rutas URL; las aristas representan hipervínculos observados. No se infieren comunidades semánticas.");
 structureSection.append(metricGrid([["Secciones",fmt(structure.sections.length)],["Apariciones de enlaces",fmt(structure.occurrences)],["URL sin ruta dirigida",fmt(structure.depths.find(([k])=>k==="Sin ruta")?.[1]||0)]]),text("h3","Distribución HTTP"),reportTable(["Estado","URL"],structure.statuses.map(([k,v])=>[k,fmt(v)])),text("h3","Profundidad desde la raíz"),reportTable(["Distancia","URL"],structure.depths.slice(0,20).map(([k,v])=>[k,fmt(v)])),text("h3","Secciones principales"),reportTable(["Ruta","URL","Obs.","Errores","Salientes",...(d.analytics?["Clics","Impr."]:[])],structure.sections.slice(0,15).map(([k,s])=>[k,fmt(s.pages),fmt(s.observed),fmt(s.errors),fmt(s.links),...(d.analytics?[fmt(s.metrics?.clicks),fmt(s.metrics?.impressions)]:[])])));
 if(structure.sources.length)structureSection.append(text("h3","Fuentes de descubrimiento"),reportTable(["Fuente","URL"],structure.sources.map(([k,v])=>[k,fmt(v)])),text("p","Una URL puede pertenecer a varias fuentes."));
 if(graph.crawl)structureSection.append(text("h3","Estado del rastreo"),reportTable(["Indicador","Valor"],[["Completo",graph.crawl.complete===true?"Sí":graph.crawl.complete===false?"No":"—"],["Fin",graph.crawl.stop_reason??"—"],["Enlaces omitidos",fmt(graph.crawl.omitted_links)],["URL omitidas",fmt(graph.crawl.omitted_urls)],["Pendientes",fmt(graph.crawl.pending_urls)],["Fallos técnicos",fmt(graph.crawl.technical_failed_acquisitions)],["Denegadas robots",fmt(graph.crawl.robots_denied_acquisitions)],["Causas",Array.isArray(graph.crawl.incomplete_reasons)?graph.crawl.incomplete_reasons.join(", ")||"Ninguna":"—"]]));
 if(d.analytics){
  overview.append(text("p","Cobertura temporal: "+d.analytics.coverage.length+" de "+d.analytics.days+" días recogidos; "+d.analytics.capped+" limitados. Los datos no representan todas las búsquedas."));
  overview.append(metricGrid(Object.keys(metricLabels).map(k=>[metricLabels[k],metricValue(k,d.analytics.totals?.[k])])));
  const trends=printSection(root,"03 · Evolución general","Intervalo aplicado. Los huecos indican ausencia de filas; borde ámbar indica recogida limitada.");
  for(const key of ["clicks","impressions","ctr","position"]){const block=text("div",null,"print-chart");block.append(text("h3",metricLabels[key]),buildHistoryChart([{label:"Propiedad",rows:historyRows("all")}],key));trends.append(block);}
  if(comparisonSeries.length||$("history-scope").value==="breakdown"&&breakdownPages.size){const series=$("history-scope").value==="breakdown"&&breakdownPages.size?selectedHistory():comparisonSeries.map(s=>({label:seriesLabel(s),rows:historyRows(s.kind,s.value,s.page)}));const chosen=printSection(root,"Series comparadas",scopeDescription()+" · métrica seleccionada: "+metricLabels[$("history-metric").value]);chosen.append(seriesLegend(series),buildHistoryChart(series,$("history-metric").value));}
  const topPages=[...analystData.allPages].sort((a,b)=>b[1].clicks-a[1].clicks||a[0].localeCompare(b[0])).slice(0,12);
  printSection(root,"04 · Páginas con más clics","Primeras 12 URL con filas visibles, propiedad completa.").append(reportTable(["URL","Clics","Impr.","CTR","Pos."],topPages.map(([url,m])=>[url,...metricCells(finalize(m))])));
  const scopedTermsCache=scopedTerms(),{terms}=scopedTermsCache,topTerms=[...terms].sort((a,b)=>b[1].impressions-a[1].impressions||a[0].localeCompare(b[0])).slice(0,12);
  printSection(root,"05 · Consultas con más impresiones",scopeDescription()+". Primeras 12 consultas por impresiones.").append(reportTable(["Consulta","Longitud","Clics","Impr.","CTR","Pos."],topTerms.map(([term,m])=>[term,queryWordCount(term),...metricCells(finalize(m))])));
  const impressions=[...analystData.allPages].sort((a,b)=>b[1].impressions-a[1].impressions||a[0].localeCompare(b[0])).slice(0,12);
  printSection(root,"Páginas con más impresiones","Primeras 12 URL con filas visibles. Priorizar según relevancia y rendimiento.").append(reportTable(["URL","Clics","Impr.","CTR","Pos."],impressions.map(([url,m])=>[url,...metricCells(finalize(m))])));
  const shared=[...terms].filter(([term])=>(scopedTermsCache.pages.get(term)?.size||0)>1).sort((a,b)=>b[1].impressions-a[1].impressions||a[0].localeCompare(b[0])).slice(0,12);
  printSection(root,"Consultas compartidas por varias URL","Indicio de solapamiento, no prueba de canibalización. "+scopeDescription()+".").append(reportTable(["Consulta","URL con impr.","Clics","Impr.","CTR","Pos."],shared.map(([term,m])=>[term,scopedTermsCache.pages.get(term).size,...metricCells(finalize(m))])));
  if(termScope.size)root.append(text("p","URL seleccionadas: "+[...termScope].join(" · "),"muted"));
 }
 const audit=printSection(root,"06 · Auditoría y próximos pasos","Señales automáticas para revisar, no diagnósticos concluyentes.");
 audit.append(reportTable(["Categoría","N.º"],Object.entries(d.audit_counts).map(([k,v])=>[auditLabels[k],v])));
 const allAudit=auditRows();for(const [kind,count] of Object.entries(d.audit_counts).sort((a,b)=>b[1]-a[1])){audit.append(text("h3",auditLabels[kind]+" · "+fmt(count)),reportTable(["URL","Evidencia"],allAudit.filter(r=>r.kind===kind).slice(0,8).map(r=>[r.url,r.evidence])));}
 const priorities=Object.entries(d.audit_counts).sort((a,b)=>b[1]-a[1]).slice(0,3);
 if(priorities.length)audit.append(text("h3","Prioridades por frecuencia"),...priorities.map(([k,v])=>text("p",auditLabels[k]+": "+fmt(v)+" indicios. Revisar la evidencia antes de actuar.")));
 audit.append(text("p","Hasta ocho ejemplos por categoría; la auditoría del visor permite filtrar y exportar todas las evidencias.","muted"),text("p","Revisar errores HTTP enlazados, páginas con escasa accesibilidad desde la raíz y oportunidades de CTR cuando haya cobertura suficiente."));
 if(d.route){const routeSection=printSection(root,"07 · Última ruta calculada",d.route.mode==="directed"?"Ruta dirigida":"Conectividad sin dirección");routeSection.append(metricGrid([["Distancia",d.route.distance],["Origen",d.route.from],["Destino",d.route.to]]),reportTable(["Origen del enlace","Destino del enlace","Sentido"],d.route.steps.slice(0,100).map(s=>[s.source,s.target,s.forward?"Directo":"Inverso"])));if(d.route.steps.length>100)routeSection.append(text("p","Primeros 100 pasos; el resumen JSON conserva la ruta completa."));}
 root.append(text("p","Datos privados: comparte solo con destinatarios autorizados. Las métricas se calculan sobre filas página-consulta devueltas por Search Console. No se realizan solicitudes de red.","notice"));
 return root;
}
$("report-print").addEventListener("click",()=>{buildPrintReport();window.print();});
window.addEventListener("beforeprint",()=>{if(graph)buildPrintReport();});
