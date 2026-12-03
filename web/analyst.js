/* Analyst views share the validated graph, selected property and applied interval. */
let analystView="explore",activeTerm=null,rankOffset=0,termOffset=0,auditOffset=0,lastRoute=null,routeMap=null;
const TABLE_SIZE=50,metricLabels={clicks:"Clics",impressions:"Impresiones",ctr:"CTR",position:"Posición media"};
function finalize(v){return v?{clicks:v.clicks,impressions:v.impressions,ctr:v.impressions?v.clicks/v.impressions:null,position:v.impressions?v.weighted/v.impressions:null}:null;}
function metricValue(key,value){return key==="ctr"?ctr(value):fmt(value);}
function metricCells(m){return ["clicks","impressions","ctr","position"].map(k=>metricValue(k,m?.[k]));}
function metricRaw(m){return ["clicks","impressions","ctr","position"].map(k=>m?.[k]??null);}
function coverageText(){return analytics?analytics.property+" · "+analytics.start+" / "+analytics.end+" · "+analytics.coverage.length+"/"+analytics.days+" días recogidos · "+analytics.capped+" limitados":"Sin datos de Google aplicados.";}
function summary(target,items){$(target).replaceChildren(...items.map(([k,v])=>{const d=text("div",null,"summary-item");d.append(text("span",k),text("strong",v));return d;}));}
function table(target,headers,rows,empty="No hay resultados para esta selección."){
 const root=$(target);root.replaceChildren();if(!rows.length){root.append(text("p",empty,"empty"));return;}
 const t=text("table",null,"data-table"),head=text("thead"),tr=text("tr");for(const value of headers){const th=text("th",value);th.scope="col";tr.append(th);}head.append(tr);t.append(head);
 const body=text("tbody");for(const row of rows){const line=text("tr");for(const value of row){const cell=text("td");cell.append(value instanceof Node?value:document.createTextNode(String(value??"—")));line.append(cell);}body.append(line);}t.append(body);root.append(t);
}
function rowButton(value,fn){const b=text("button",value,"table-link");b.type="button";b.addEventListener("click",fn);return b;}
function pageLink(url){const id=byURL.get(url);return id?rowButton(url,()=>{showAnalysis("explore");choose(id,true);}):url;}
function showAnalysis(name){
 if(!graph)return;analystView=name;$("workspace").hidden=name!=="explore";$("analysis").hidden=name==="explore";
 for(const b of document.querySelectorAll("[data-view]"))b.setAttribute("aria-pressed",String(b.dataset.view===name));
 for(const key of ["pages","terms","history","routes","audit","reports"])$("analysis-"+key).hidden=key!==name;
 if(name==="explore"){refresh();}else{hideHover();renderAnalysis();}
}
function clearRouteMap(){routeMap=null;$("exit-route-map").hidden=true;}
function resetAnalysisGraph(){
 clearRouteMap();
 analystView="explore";rankOffset=termOffset=auditOffset=0;lastRoute=null;activeTerm=null;
 $("analysis-nav").hidden=false;$("route-from").value=graph.site;$("route-to").value="";
 $("route-result").replaceChildren();$("route-urls").replaceChildren();
 for(const n of graph.nodes.slice(0,2000)){const o=document.createElement("option");o.value=n.url;$("route-urls").append(o);}
 showAnalysis("explore");
}
function compareMetric(a,b,key){
 if(key==="url")return a.url.localeCompare(b.url);
 const x=a[key],y=b[key];if(x==null)return y==null?0:1;if(y==null)return -1;
 return key==="position"||key==="depth"?x-y:y-x;
}
function pageRows(){
 const rows=graph.nodes.map(n=>({url:n.url,id:n.id,title:n.title,observed:n.observed,status:n.status,depth:n.depth,incoming:count(n),outgoing:outgoing.get(n.id).length,error:bad(n),...finalize(analystData?.allPages.get(n.url))}));
 if(analystData)for(const [url,m] of analystData.allPages)if(!byURL.has(url))rows.push({url,id:null,title:null,observed:null,status:null,depth:null,incoming:null,outgoing:null,error:false,...finalize(m)});
 const q=$("rank-search").value.toLowerCase(),state=$("rank-state").value,order=$("rank-sort").value;
 return rows.filter(r=>(r.url+" "+(r.title||"")).toLowerCase().includes(q)&&(state==="all"||state==="matched"&&r.id||state==="unmatched"&&!r.id||state==="error"&&r.error)).sort((a,b)=>compareMetric(a,b,order)||a.url.localeCompare(b.url));
}
function paginate(rows,offset,key){
 const start=Math.min(offset,Math.max(0,Math.floor((rows.length-1)/TABLE_SIZE)*TABLE_SIZE));
 $(key+"-count").textContent=(rows.length?start+1:0)+"–"+Math.min(start+TABLE_SIZE,rows.length)+" de "+fmt(rows.length);
 $(key+"-prev").disabled=start===0;$(key+"-next").disabled=start+TABLE_SIZE>=rows.length;return [start,rows.slice(start,start+TABLE_SIZE)];
}
function totalMetrics(records){const m=new Map();for(const [,,,c,i,p] of records)add(m,"all",c,i,p);return finalize(m.get("all"));}
function renderPages(){
 const rows=pageRows(),[start,slice]=paginate(rows,rankOffset,"rank");rankOffset=start;
 summary("rank-summary",[["URL del filtro",fmt(rows.length)],["Con filas Google",fmt(rows.filter(r=>r.clicks!=null).length)],["Fuera del grafo",fmt(rows.filter(r=>!r.id).length)]]);
 table("rank-table",["URL","HTTP","Prof.","Entrantes","Salientes","Clics","Impr.","CTR","Posición"],slice.map(r=>[pageLink(r.url),r.status,r.depth,r.incoming,r.outgoing,...metricCells(r)]));
}
function termRows(){
 if(!analystData)return [];
 const q=$("term-search").value.toLowerCase(),shared=$("term-overlap").value==="shared",order=$("term-sort").value;
 return [...analystData.terms].map(([term,m])=>({term,pages:analystData.termPages.get(term)?.size||0,...finalize(m)})).filter(r=>r.term.toLowerCase().includes(q)&&(!shared||r.pages>1)).sort((a,b)=>compareMetric(a,b,order)||a.term.localeCompare(b.term));
}
function renderTerms(){
 const rows=termRows(),[start,slice]=paginate(rows,termOffset,"term");termOffset=start;
 table("term-table",["Consulta","URL con impr.","Clics","Impr.","CTR","Posición"],slice.map(r=>[rowButton(r.term||"(consulta vacía)",()=>{activeTerm=r.term;renderTerms();}),r.pages,...metricCells(r)]),analytics?"No hay consultas coincidentes.":"Carga el SQLite para analizar consultas.");
 const detail=$("term-detail");detail.replaceChildren();if(activeTerm==null||!analystData?.terms.has(activeTerm)){detail.append(text("h3","Detalle de consulta"),text("p","Selecciona un término para ver las URL y sus métricas.","muted"));return;}
 detail.append(text("h3",activeTerm||"(consulta vacía)"),text("p","Varias URL para una consulta son indicios de revisión, no prueba de canibalización.","notice"));
 const m=new Map();for(const [,page,term,c,i,p] of analystData.records)if(term===activeTerm)add(m,page,c,i,p);
 const sorted=[...m].sort((a,b)=>b[1].impressions-a[1].impressions||a[0].localeCompare(b[0]));
 detail.append(metricGrid([["Clics",fmt(analystData.terms.get(activeTerm).clicks)],["Impresiones",fmt(analystData.terms.get(activeTerm).impressions)]]),rowButton("Ver evolución de esta consulta",()=>{$("history-scope").value="term";showAnalysis("history");}));
 for(const [url,v] of sorted.slice(0,100)){const line=text("div",null,"term-page");line.append(pageLink(url),text("small",fmt(v.clicks)+" clics · "+fmt(v.impressions)+" impr."));detail.append(line);}
 detail.append(text("p",Math.min(sorted.length,100)+"/"+sorted.length+" URL con filas visibles","muted"));
}
function historyRows(){
 if(!analytics||!analystData)return [];
 const scope=$("history-scope").value,node=byId.get(selected),m=new Map(),coverage=new Map(analytics.coverage.map(r=>[r[0],r[1]]));
 for(const [d,url,term,c,i,p] of analystData.records)if(scope==="all"||scope==="page"&&url===node?.url||scope==="term"&&activeTerm!==null&&term===activeTerm)add(m,d,c,i,p);
 const rows=[];for(let i=0;i<analytics.days;i++){const day=new Date(Date.parse(analytics.start)+i*86400000).toISOString().slice(0,10);rows.push({day,coverage:coverage.get(day)||"missing",metrics:finalize(m.get(day))});}return rows;
}
function historyLabel(){const scope=$("history-scope").value;return scope==="page"?(byId.get(selected)?.url||"Sin página seleccionada"):scope==="term"?(activeTerm??"Sin consulta seleccionada"):"Todas las filas visibles de la propiedad";}
function historyChart(rows,key){
 const root=$("history-chart");root.replaceChildren();const values=rows.map(r=>r.metrics?.[key]??null),finite=values.filter(v=>v!==null);
 if(!finite.length){root.append(text("p","No hay valores disponibles para esta serie.","empty"));return;}
 const w=900,h=260,l=70,r=25,t=25,b=45,plotW=w-l-r,plotH=h-t-b,max=Math.max(...finite,0),min=key==="position"?Math.min(...finite):0;
 const low=key==="position"?Math.max(1,min-.5):0,high=Math.max(max+(key==="position"?0.5:0),low+(key==="ctr"?0.001:1)),x=i=>l+(rows.length===1?plotW/2:i*plotW/(rows.length-1)),y=v=>t+(key==="position"?(v-low)/(high-low):(high-v)/(high-low))*plotH;
 const chart=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"img","aria-label":metricLabels[key]+" por día. "+(key==="position"?"Posiciones mejores arriba.":"Valores mayores arriba.")});
 for(let i=0;i<=4;i++){const v=low+(high-low)*i/4,yy=y(v);chart.append(svg("line",{x1:l,y1:yy,x2:w-r,y2:yy,class:"chart-grid"}));const label=svg("text",{x:l-9,y:yy+4,"text-anchor":"end",class:"axis-label"});label.textContent=metricValue(key,v);chart.append(label);}
 let prev=null;for(let i=0;i<rows.length;i++){const v=values[i];if(v===null){prev=null;continue;}const point=[x(i),y(v)];if(prev)chart.append(svg("line",{x1:prev[0],y1:prev[1],x2:point[0],y2:point[1],class:"chart-line"}));const dot=svg("circle",{cx:point[0],cy:point[1],r:rows.length>90?2.5:4,class:rows[i].coverage==="row_cap"?"chart-cap":"chart-dot"}),tip=svg("title");tip.textContent=rows[i].day+" · "+metricValue(key,v)+" · "+rows[i].coverage;dot.append(tip);chart.append(dot);prev=point;}
 for(const i of new Set([0,Math.floor((rows.length-1)/2),rows.length-1])){const label=svg("text",{x:x(i),y:h-15,"text-anchor":i===0?"start":i===rows.length-1?"end":"middle",class:"axis-label"});label.textContent=rows[i].day;chart.append(label);}root.append(chart);
}
function renderHistory(){
 const rows=historyRows(),key=$("history-metric").value,m=new Map();for(const r of rows)if(r.metrics){const v=r.metrics;add(m,"total",v.clicks,v.impressions,v.position??0);}
 $("history-caption").textContent=historyLabel()+" · "+coverageText();
 const totals=finalize(m.get("total"));summary("history-summary",["clicks","impressions","ctr","position"].map(k=>[metricLabels[k],metricValue(k,totals?.[k])]));
 historyChart(rows,key);table("history-table",["Fecha","Cobertura","Clics","Impr.","CTR","Posición"],rows.map(r=>[r.day,r.coverage==="missing"?"Ausente":r.coverage==="row_cap"?"Limitada":"Filas visibles agotadas",...metricCells(r.metrics)]));
}
function shortestPath(from,to,undirected=false){
 if(!byId.has(from)||!byId.has(to))return null;
 const prev=new Map([[from,null]]),queue=[from];
 for(let i=0;i<queue.length&&!prev.has(to);i++){const id=queue[i];for(const e of outgoing.get(id)){if(!prev.has(e.target)){prev.set(e.target,{id,edge:e,forward:true});queue.push(e.target);}}if(undirected)for(const e of incoming.get(id)){if(!prev.has(e.source)){prev.set(e.source,{id,edge:e,forward:false});queue.push(e.source);}}}
 if(!prev.has(to))return null;const nodes=[to],steps=[];for(let id=to;id!==from;){const step=prev.get(id);steps.push(step);id=step.id;nodes.push(id);}return {nodes:nodes.reverse(),steps:steps.reverse(),distance:steps.length};
}
function route(){
 const root=$("route-result");root.replaceChildren();lastRoute=null;
 const from=byURL.get($("route-from").value.trim()),to=byURL.get($("route-to").value.trim()),undirected=$("route-mode").value==="undirected";
 if(!from||!to){root.append(text("p","Introduce dos URL exactas presentes en el JSON.","notice"));return;}
 const path=shortestPath(from,to,undirected);if(!path){root.append(text("p","No existe una ruta en los enlaces observados con esta dirección. La cobertura puede ser incompleta.","notice"));return;}
 lastRoute={from:$("route-from").value.trim(),to:$("route-to").value.trim(),mode:undirected?"undirected":"directed",distance:path.distance,steps:path.steps.map(s=>({source:byId.get(s.edge.source).url,target:byId.get(s.edge.target).url,forward:s.forward}))};
 root.append(metricGrid([["Distancia mínima",path.distance+" enlaces"],["Modo",undirected?"Conectividad":"Dirigido"]]));
 if(path.nodes.length<=MAP_LIMIT)root.append(rowButton("Mostrar ruta en el mapa",()=>{clearRouteMap();$("search").value="";$("state").value="all";selected=from;routeMap=path;$("exit-route-map").hidden=false;coords=new Map();showAnalysis("explore");}));
 const list=text("ol",null,"route-chain");for(let i=0;i<Math.min(path.nodes.length,200);i++){const n=byId.get(path.nodes[i]),li=text("li");if(i){const s=path.steps[i-1];li.append(text("span",s.forward?"↓ enlace observado":"↑ enlace recorrido al revés","route-arrow"));}li.append(pageLink(n.url));list.append(li);}root.append(list);if(path.nodes.length>200)root.append(text("p","Primeros 200 nodos; la distancia y los pasos del informe son completos.","notice"));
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
function selectedAudit(){const k=$("audit-kind").value;return auditRows().filter(r=>k==="all"||r.kind===k);}
function renderAudit(){
 const all=auditRows(),rows=selectedAudit(),[start,slice]=paginate(rows,auditOffset,"audit");auditOffset=start;
 summary("audit-summary",[["Indicios totales",fmt(all.length)],["URL afectadas",fmt(new Set(all.map(r=>r.url)).size)],["HTTP enlazados",fmt(all.filter(r=>r.kind==="http").length)],["Sin ruta desde raíz",fmt(all.filter(r=>r.kind==="unreachable").length)]]);
 table("audit-table",["Indicio","URL","Evidencia"],slice.map(r=>[auditLabels[r.kind],pageLink(r.url),r.evidence]));
}
function reportData(){
 const counts={};for(const r of auditRows())counts[r.kind]=(counts[r.kind]||0)+1;
 const totals=analystData?totalMetrics(analystData.records):null;
 return {report_version:1,site:graph.site,crawl_id:graph.crawl_id,snapshot_created_at:graph.created_at,coverage:graph.coverage,edge_count:graph.edges.length,analytics:analytics?{...analytics,totals,aggregation:"byPage",dimensions:["page","query"],note:"Visible page-query rows; not property totals or visits."}:null,audit_counts:counts,route:lastRoute};
}
function renderReports(){
 const d=reportData(),root=$("report-content");root.replaceChildren(text("h3","Resumen del sitio"),text("p",d.site+" · "+(d.crawl_id||"")+" · "+coverageText(),"notice"),metricGrid([["Páginas observadas",fmt(d.coverage.observed)],["Páginas descubiertas",fmt(d.coverage.discovered)],["Enlaces dirigidos",fmt(d.edge_count)],["Indicios",fmt(Object.values(d.audit_counts).reduce((a,b)=>a+b,0))]]));
 if(d.analytics)root.append(metricGrid(["clicks","impressions","ctr","position"].map(k=>[metricLabels[k],metricValue(k,d.analytics.totals?.[k])])));
 root.append(text("h3","Indicios por categoría"),facts(Object.entries(d.audit_counts).map(([k,v])=>[auditLabels[k],v])));
 if(d.route)root.append(text("p","Última ruta: "+d.route.from+" → "+d.route.to+" · "+d.route.distance+" enlaces","notice"));
}
function renderAnalysis(){
 if(!graph)return;
 if(analystView==="pages")renderPages();else if(analystView==="terms")renderTerms();else if(analystView==="history")renderHistory();else if(analystView==="audit")renderAudit();else if(analystView==="reports")renderReports();
 for(const id of ["terms-export","history-export","report-terms","report-history"])$(id).disabled=!analytics;
}
function csvCell(value){let s=value==null?"":String(value);if(typeof value==="string"&&(/^[\s\uFEFF]*[=+\-@＝＋－＠]/u.test(s)||/^[\t\r\n]/.test(s)))s="'"+s;return '"'+s.replaceAll('"','""')+'"';}
function csvText(headers,rows){return [headers,...rows].map(row=>row.map(csvCell).join(",")).join("\r\n")+"\r\n";}
function download(name,content,type){const blob=new Blob([content],{type});if(blob.size>64*1024*1024){status("La exportación supera 64 MiB.",true);return;}const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function exportCSV(kind){
 if(!graph)return;const context=[graph.site,graph.crawl_id,analytics?.property??null,analytics?.start??null,analytics?.end??null,analytics?.coverage.length??null,analytics?.days??null,analytics?.capped??null];
 let headers,rows;
 if(kind==="pages"){headers=["url","observed","http","depth","incoming","outgoing","clicks","impressions","ctr","position"];rows=pageRows().map(r=>[r.url,r.observed,r.status,r.depth,r.incoming,r.outgoing,...metricRaw(r)]);}
 else if(kind==="terms"){headers=["query","pages_with_impressions","clicks","impressions","ctr","position"];rows=termRows().map(r=>[r.term,r.pages,...metricRaw(r)]);}
 else if(kind==="history"){headers=["series","day","coverage","clicks","impressions","ctr","position"];rows=historyRows().map(r=>[historyLabel(),r.day,r.coverage,...metricRaw(r.metrics)]);}
 else{headers=["signal","url","evidence"];rows=selectedAudit().map(r=>[r.kind,r.url,r.evidence]);}
 download(kind+".csv","\uFEFF"+csvText(["site","crawl_id","property","start","end","collected_days","requested_days","capped_days",...headers],rows.map(row=>[...context,...row])),"text/csv;charset=utf-8");
}
for(const b of document.querySelectorAll("[data-view]"))b.addEventListener("click",()=>showAnalysis(b.dataset.view));
for(const [ids,fn] of [[["rank-search","rank-sort","rank-state"],()=>{rankOffset=0;renderPages();}],[["term-search","term-sort","term-overlap"],()=>{termOffset=0;renderTerms();}],[["audit-kind"],()=>{auditOffset=0;renderAudit();}],[["history-scope","history-metric"],renderHistory]])for(const id of ids)$(id).addEventListener(id.endsWith("search")?"input":"change",fn);
for(const [key,move] of [["rank",d=>{rankOffset+=d;renderPages();}],["term",d=>{termOffset+=d;renderTerms();}],["audit",d=>{auditOffset+=d;renderAudit();}]])for(const [direction,d] of [["prev",-TABLE_SIZE],["next",TABLE_SIZE]])$(key+"-"+direction).addEventListener("click",()=>move(d));
$("route-use-from").addEventListener("click",()=>{$("route-from").value=byId.get(selected)?.url||"";lastRoute=null;$("route-result").replaceChildren();});
$("route-use-to").addEventListener("click",()=>{$("route-to").value=byId.get(selected)?.url||"";lastRoute=null;$("route-result").replaceChildren();});
for(const id of ["route-from","route-to","route-mode"])$(id).addEventListener("input",()=>{lastRoute=null;$("route-result").replaceChildren();});
$("exit-route-map").addEventListener("click",()=>{clearRouteMap();coords=new Map();refresh();});
$("route-run").addEventListener("click",route);$("route-clear").addEventListener("click",()=>{$("route-from").value=graph.site;$("route-to").value="";lastRoute=null;$("route-result").replaceChildren();});
for(const [id,kind] of [["pages-export","pages"],["terms-export","terms"],["history-export","history"],["audit-export","audit"],["report-pages","pages"],["report-terms","terms"],["report-history","history"],["report-audit","audit"]])$(id).addEventListener("click",()=>exportCSV(kind));
$("report-json").addEventListener("click",()=>download("seo-summary.json",JSON.stringify(reportData(),null,2),"application/json"));
