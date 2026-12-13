/* Served structural audit and observed activity extensions.
 * Keep raw HTTP redirect evidence separate from projected hyperlinks.
 */
const redirectAuditCache=new WeakMap();
function redirectConnectivity(snapshot){
 const cached=redirectAuditCache.get(snapshot);if(cached)return cached;
 const evidence=snapshot===graph&&rawGraph?rawGraph:snapshot;
 const nodes=new Map(evidence.nodes.map(n=>[n.url,n])),byID=new Map(snapshot.nodes.map(n=>[n.id,n]));
 const parents=new Map(),sizes=new Map(),uncertain=new Set(),hops=[],seen=new Set(),sources=new Set();
 function find(url){
  if(!parents.has(url)){parents.set(url,url);sizes.set(url,1);}
  let root=url;while(parents.get(root)!==root)root=parents.get(root);
  while(parents.get(url)!==url){const next=parents.get(url);parents.set(url,root);url=next;}
  return root;
 }
 function join(a,b){a=find(a);b=find(b);if(a===b)return;if(sizes.get(a)<sizes.get(b))[a,b]=[b,a];parents.set(b,a);sizes.set(a,sizes.get(a)+sizes.get(b));}
 for(const n of evidence.nodes)find(n.url);
 if(snapshot===graph&&pageIdentity)for(const [url,representative] of pageIdentity.aliases)join(url,representative);
 // Use the same validated redirect evidence as the page inspector.
 const index=buildRedirectIndex(evidence);
 for(const [url,targets] of index){
  find(url);sources.add(url);
  for(const hop of targets.values()){
   if(!hop.target){uncertain.add(url);continue;}
   join(url,hop.target);
   const key=JSON.stringify([url,hop.target]);
   if(!seen.has(key)){seen.add(key);hops.push({source:url,target:hop.target});}
  }
 }
 for(const n of evidence.nodes){
  if(!n.observed||n.status==null||n.status>=500||n.error||([301,302,303,307,308].includes(n.status)&&!sources.has(n.url)))uncertain.add(n.url);
 }
 const groups=new Map(),byURL=new Map();
 for(const url of parents.keys()){
  const root=find(url);let g=groups.get(root);
  if(!g){g={urls:0,known:0,redirects:0,incoming:0,outgoing:0,complete:true,isolated:false};groups.set(root,g);}
  g.urls++;if(nodes.has(url))g.known++;
  if(!nodes.has(url)||uncertain.has(url))g.complete=false;
  byURL.set(url,g);
 }
 for(const hop of hops)byURL.get(hop.source).redirects++;
 for(const e of snapshot.edges){
  if(e.source===e.target)continue; // a self-link does not connect another page
  const a=byID.get(e.source),b=byID.get(e.target);
  if(!a||!b)continue;
  byURL.get(a.url).outgoing++;byURL.get(b.url).incoming++;
 }
 for(const g of groups.values())g.isolated=g.complete&&!g.incoming&&!g.outgoing;
 const result={byURL,groups,hops};redirectAuditCache.set(snapshot,result);return result;
}
function redirectProjection(snapshot,projection){
 if(projection.overflow)return [];
 const byURL=new Map(snapshot.nodes.map(n=>[n.url,n.id])),pairs=new Map();
 for(const hop of redirectConnectivity(snapshot).hops){
  const resolve=snapshot===graph?pageIdentityURL:url=>url;
  const a=projection.assignment.get(byURL.get(resolve(hop.source))),b=projection.assignment.get(byURL.get(resolve(hop.target)));
  if(!a||!b||a===b)continue;
  const key=JSON.stringify([a.key,b.key]);let edge=pairs.get(key);
  if(!edge){edge={source:a.key,target:b.key,count:0,occurrences:0,redirect:true};pairs.set(key,edge);}
  edge.count++;edge.occurrences++;
 }
 return [...pairs.values()].sort((a,b)=>b.count-a.count);
}
// Activity dates are based on positive observations in the applied interval,
// not on assumptions about missing/capped Search Console data.
let activityData=null,activityScopeKey=null,activityTerms=new Map(),activityPages=new Map();
function observedActivity(records,scope=null){
 const pages=new Map(),terms=new Map();
 function record(map,key,day,c,i){
  let v=map.get(key);if(!v){v={lastClick:null,lastImpression:null,lastSeen:null};map.set(key,v);}
  if(c>0&&(!v.lastClick||day>v.lastClick))v.lastClick=day;
  if(i>0&&(!v.lastImpression||day>v.lastImpression))v.lastImpression=day;
  if(!v.lastSeen||day>v.lastSeen)v.lastSeen=day;
 }
 for(const [day,url,term,c,i] of records){
  record(pages,url,day,c,i);
  if(!scope||!scope.size||scope.has(url))record(terms,term,day,c,i);
 }
 return {pages,terms};
}
function currentActivity(){
 const scopeKey=JSON.stringify([...termScope].sort());
 if(activityData!==analystData||activityScopeKey!==scopeKey){
  activityData=analystData;activityScopeKey=scopeKey;
  const v=observedActivity(analystData?.records||[],termScope);activityPages=v.pages;activityTerms=v.terms;
 }
 return {pages:activityPages,terms:activityTerms};
}
(function(){
 const pageBase=pageRows,termBase=termRows,tableBase=table,auditBase=auditRows,exportBase=tableExportData,reportBase=reportData,printBase=buildPrintReport,reportsBase=renderReports;
 const dateNote="Última fecha observada dentro del intervalo aplicado (selecciona Todo para el histórico recopilado). Sin fecha no implica ausencia histórica de actividad; la cobertura puede ser parcial.";
 const pageExtra=[["incomingRedirect","Ent. + redir.","Pares de hipervínculos entrantes a cualquier URL de la cadena o componente de redirección; excluye autoenlaces."],["outgoingRedirect","Sal. + redir.","Pares de hipervínculos salientes de cualquier URL de la cadena o componente de redirección; excluye autoenlaces."],["lastClick","Último clic",dateNote],["lastImpression","Última impr.",dateNote]];
 const termExtra=[["lastSeen","Último registro","Último día con fila registrada para la consulta en las URL y fechas seleccionadas."]];
 for(const [id,extra] of [["rank-sort",pageExtra],["term-sort",termExtra]])for(const [key,label,help] of extra){const option=text("option",label);option.value=key;option.title=help;$(id).append(option);}
 auditLabels.isolated="Aislada (incluidas redirecciones)";
 const auditOption=text("option",auditLabels.isolated);auditOption.value="isolated";$("audit-kind").append(auditOption);
 const rankHelp=text("p",dateNote+" Ent./Sal. + redir.: suma de pares dirigidos distintos (no apariciones) de todas las URL conectadas por redirecciones observadas. * = cadena incompleta.","muted");
 $("rank-table").before(rankHelp);
 $("term-table").before(text("p",dateNote+" Último registro respeta también el filtro de URL.","muted"));
 pageRows=function(){
  const data=redirectConnectivity(graph),dates=currentActivity().pages,order=$("rank-sort").value;
  return pageBase().map(row=>{const group=data.byURL.get(row.url),a=dates.get(row.url);return {...row,incomingRedirect:group?.incoming??null,outgoingRedirect:group?.outgoing??null,redirectComplete:group?.complete??null,isolated:group?.isolated??null,redirectURLs:group?.urls??null,lastClick:a?.lastClick??null,lastImpression:a?.lastImpression??null};}).sort((a,b)=>compareMetric(a,b,order,rankDirection??defaultAscending(order))||a.url.localeCompare(b.url));
 };
 termRows=function(){
  const dates=currentActivity().terms,order=$("term-sort").value;
  return termBase().map(row=>({...row,lastSeen:dates.get(row.term)?.lastSeen??null})).sort((a,b)=>compareMetric(a,b,order,termDirection??defaultAscending(order))||a.term.localeCompare(b.term));
 };
 // Use the established sorting/pagination model, with narrow additional
 // columns and a scrollable table on small screens.
 table=function(target,headers,rows,empty,lengthAscending){
  if(!["rank-table","term-table"].includes(target)||!rows.length)return tableBase(target,headers,rows,empty,lengthAscending);
  const isRank=target==="rank-table",extra=isRank?pageExtra:termExtra;
  const data=(isRank?pageRows():termRows()).slice(isRank?rankOffset:termOffset,(isRank?rankOffset:termOffset)+rows.length);
  const keys=(isRank?["url","http","depth","incoming","outgoing","clicks","impressions","ctr","position"]:["term","length","pages","clicks","impressions","ctr","position"]).concat(extra.map(x=>x[0]));
  const labels=[...headers,...extra.map(x=>x[1])],root=$(target),t=text("table",null,"data-table activity-table"),cols=text("colgroup"),head=text("thead"),tr=text("tr"),body=text("tbody");
  const widths=keys.map(k=>k==="url"?300:k==="term"?250:/^last/.test(k)?100:/Redirect$/.test(k)?78:k==="http"||k==="depth"?47:67),total=widths.reduce((a,b)=>a+b,0);
  t.style.width="100%";t.style.minWidth=total+"px";for(const w of widths){const col=text("col");col.style.width=100*w/total+"%";cols.append(col);}t.append(cols);
  for(const [i,key] of keys.entries()){
   const select=$(isRank?"rank-sort":"term-sort"),direction=isRank?rankDirection:termDirection,active=select.value===key,asc=direction??defaultAscending(key);
   const th=text("th"),button=text("button",labels[i]+(active?(asc?" ↑":" ↓"):""),"sort-header");
   th.scope="col";th.setAttribute("aria-sort",active?(asc?"ascending":"descending"):"none");
   button.title=extra.find(x=>x[0]===key)?.[2]||(key==="length"?"Número de palabras de la consulta":labels[i]);
   button.addEventListener("click",()=>{const next=active?!asc:defaultAscending(key);select.value=key;if(isRank){rankDirection=next;rankOffset=0;renderPages();}else{termDirection=next;termOffset=0;renderTerms();}});
   th.append(button);tr.append(th);
  }
  head.append(tr);t.append(head);
  for(const [i,row] of rows.entries()){
   const r=data[i],line=text("tr");
   const values=[...row,...extra.map(([key])=>r?.[key]==null?null:/Redirect$/.test(key)&&r.redirectComplete===false?r[key]+"*":r[key])];
   for(const v of values){const td=text("td");td.append(v instanceof Node?v:document.createTextNode(String(v??"—")));line.append(td);}
   body.append(line);
  }
  t.append(body);root.replaceChildren(t);
 };
 auditRows=function(){
  const rows=auditBase(),data=redirectConnectivity(graph);
  for(const n of graph.nodes){const g=data.byURL.get(n.url);if(g?.isolated)rows.push({kind:"isolated",url:n.url,evidence:fmt(g.urls)+" URL en el componente · "+fmt(g.redirects)+" redirecciones · 0 entrantes y 0 salientes observados entre páginas distintas"});}
  return rows;
 };
 const previousAuditRender=renderAudit;
 renderAudit=function(){previousAuditRender();const item=text("div",null,"summary-item");item.append(text("span","Aisladas con redirecciones"),text("strong",fmt(auditContentRows().filter(r=>r.kind==="isolated").length)));$("audit-summary").append(item);};
 // CSV and XLSX both resolve tableExportData dynamically.
 tableExportData=function(kind){
  const out=exportBase(kind);
  if(kind==="pages"){
   const map=new Map(pageRows().map(r=>[r.url,r]));
   out.headers.push("incoming_with_redirects","outgoing_with_redirects","redirect_component_urls","redirect_component_complete","isolated_with_redirects","last_click_in_interval","last_impression_in_interval");
   out.rows=out.rows.map(row=>{const r=map.get(row[0]);return [...row,r.incomingRedirect,r.outgoingRedirect,r.redirectURLs,r.redirectComplete,r.isolated,r.lastClick,r.lastImpression];});
  }else if(kind==="terms"){
   const map=currentActivity().terms;out.headers.push("last_recorded_in_interval");out.rows=out.rows.map(row=>[...row,map.get(row[0])?.lastSeen??null]);
  }
  return out;
 };
 function auditSummary(){
  const a=redirectConnectivity(graph),dates=currentActivity().pages;
  let isolated=0,isolatedComponents=0,incomplete=0,redirectComponents=0,noClicks=0,noImpressions=0;
  for(const g of a.groups.values()){if(g.isolated)isolatedComponents++;if(g.redirects)redirectComponents++;}
  for(const n of graph.nodes){const g=a.byURL.get(n.url);if(g.isolated)isolated++;if(!g.complete)incomplete++;if(analytics){const v=dates.get(n.url);if(!v?.lastClick)noClicks++;if(!v?.lastImpression)noImpressions++;}}
  return {redirect_pairs:a.hops.length,redirect_components:redirectComponents,isolated_urls:isolated,isolated_components:isolatedComponents,incomplete_urls:incomplete,without_observed_clicks:analytics?noClicks:null,without_observed_impressions:analytics?noImpressions:null};
 }
 reportData=function(){return {...reportBase(),page_identity:{original_urls:(rawGraph||graph).nodes.length,logical_urls:graph.nodes.length,collapsed_urls:pageIdentity?.aliases.size||0},redirect_audit:auditSummary(),activity_scope:"applied_interval_visible_rows"};};
 function reportMetrics(s){return metricGrid([["Redirecciones",fmt(s.redirect_pairs)],["Componentes con redirección",fmt(s.redirect_components)],["URL aisladas",fmt(s.isolated_urls)],["Componentes aislados",fmt(s.isolated_components)],["URL de cadena no verificable",fmt(s.incomplete_urls)],["Sin clic observado",fmt(s.without_observed_clicks)],["Sin impresión observada",fmt(s.without_observed_impressions)]]);}
 renderReports=function(){reportsBase();$("report-content").append(text("h3","Redirecciones y última actividad"),reportMetrics(auditSummary()),text("p",dateNote,"muted"));};
 buildPrintReport=function(){
  const root=printBase(),section=printSection(root,"Redirecciones, aislamiento y última actividad","Evidencia del snapshot; no prueba de indexación ni de desaparición de tráfico. "+dateNote);
  section.append(reportMetrics(auditSummary()));
  const data=redirectConnectivity(graph),dates=currentActivity();
  const isolated=graph.nodes.filter(n=>data.byURL.get(n.url)?.isolated).sort((a,b)=>a.url.localeCompare(b.url));
  section.append(text("h3","URL aisladas (primeras 30)"),reportTable(["URL","URL en cadena","Últ. clic","Últ. impr."],isolated.slice(0,30).map(n=>[n.url,data.byURL.get(n.url).urls,dates.pages.get(n.url)?.lastClick??"—",dates.pages.get(n.url)?.lastImpression??"—"])));
  if(analytics){
   const old=[...dates.pages].filter(([,v])=>v.lastImpression).sort((a,b)=>a[1].lastImpression.localeCompare(b[1].lastImpression)||a[0].localeCompare(b[0])).slice(0,20);
   section.append(text("h3","Páginas con impresión más antigua (20 ejemplos)"),reportTable(["URL","Últ. clic","Últ. impr."],old.map(([url,v])=>[url,v.lastClick??"—",v.lastImpression])));
   const terms=[...dates.terms].sort((a,b)=>a[1].lastSeen.localeCompare(b[1].lastSeen)||a[0].localeCompare(b[0])).slice(0,20);
   section.append(text("h3","Consultas con registro más antiguo (20 ejemplos)"),reportTable(["Consulta","Último registro"],terms.map(([q,v])=>[q,v.lastSeen])));
  }
  section.append(text("p","Exporta Páginas, Consultas y Auditoría para obtener todas las filas del filtro, con fechas y recuentos completos.","muted"));
  return root;
 };
})();
