/* Read-only Search Console links and historical URL evidence, shared by both viewers. */
const LINK_FILE_LIMIT=32*1024*1024,HISTORY_FILE_LIMIT=128*1024*1024,LINK_ROW_LIMIT=100000,LINK_PAGE_SIZE=50;
let backlinkData=null,backlinkOffset=0,urlHistoryReport=null,urlHistoryOffset=0,urlHistoryCache=null;
let urlHistoryNotice="",auditAcquisitions=new Map();
const historicalStates={
 redirect:"Redirección observada",not_found:"No encontrada / retirada",access_restricted:"Acceso restringido",
 throttled:"Limitación del servidor",server_error:"Error del servidor",acquisition_error:"Error de adquisición",
 blocked_by_policy:"Bloqueada por política",outside_scope_or_network_policy:"Fuera del ámbito o de la política",
 invalid_url:"URL no admitida",not_attempted:"No comprobada",not_observed:"Sin observación HTTP",
 retained_observation:"Observación histórica retenida",revalidated:"Revalidada (304)",html_success:"HTML correcto",
 http_success:"Respuesta HTTP correcta",other_http:"Otro estado HTTP"
};
const unverifiedStates=new Set(["blocked_by_policy","outside_scope_or_network_policy","invalid_url","not_attempted","not_observed","retained_observation"]);
const problemStates=new Set(["not_found","access_restricted","throttled","server_error","acquisition_error"]);
const activeStates=new Set(["revalidated","html_success","http_success"]);

function csvHeading(value){
 return value.normalize("NFD").replace(/\p{M}/gu,"").trim().toLowerCase().replace(/[_-]/g," ").replace(/\s+/g," ");
}
function csvDelimiter(source){
 const counts=[0,0,0],options=[",",";","\t"];let quoted=false;
 for(let i=0;i<source.length;i++){
  const c=source[i];if(c==='"'){if(quoted&&source[i+1]==='"'){i++;continue;}quoted=!quoted;}
  else if(!quoted){if(c==="\r"||c==="\n")break;const j=options.indexOf(c);if(j>=0)counts[j]++;}
 }
 return options[counts.indexOf(Math.max(...counts))];
}
function readLinkCsv(source){
 if(typeof source!=="string"||source.length>LINK_FILE_LIMIT)throw Error("CSV demasiado grande.");
 source=source.replace(/^\uFEFF/,"");const delimiter=csvDelimiter(source);
 const rows=[];let row=[],cell="",quoted=false,closed=false;
 function finishCell(){
  if(cell.length>8192||row.length>=32)throw Error("Columna CSV demasiado larga o demasiadas columnas.");
  row.push(cell);cell="";closed=false;
 }
 function finishRow(){
  finishCell();if(row.some(v=>v.trim())){if(rows.length>=LINK_ROW_LIMIT+1)throw Error("El CSV supera 100.000 filas.");rows.push(row);}
  row=[];
 }
 for(let i=0;i<source.length;i++){
  const c=source[i];
  if(quoted){if(c==='"'){if(source[i+1]==='"'){cell+='"';i++;}else{quoted=false;closed=true;}}else cell+=c;}
  else if(c===delimiter){finishCell();}
  else if(c==="\r"||c==="\n"){if(c==="\r"&&source[i+1]==="\n")i++;finishRow();}
  else if(c==='"'&&!cell&&!closed){quoted=true;}
  else if(closed||c==='"'){throw Error("CSV con comillas no válidas.");}
  else cell+=c;
  if(cell.length>8192)throw Error("Columna CSV demasiado larga.");
 }
 if(quoted)throw Error("CSV con comillas sin cerrar.");
 if(row.length||cell||closed)finishRow();
 if(!rows.length)throw Error("CSV vacío.");
 return rows;
}
function backlinkURL(value){
 if(typeof value!=="string")return null;
 const raw=value.trim();if(!raw||raw.length>8192||/[\s\\\x00-\x1f\x7f]/u.test(raw))return null;
 const match=/^(https?):\/\/([^/?#]+)([^#]*)(?:#.*)?$/i.exec(raw);
 if(!match)return null;
 try{
  const parsed=new URL(raw);
  if(!["https:","http:"].includes(parsed.protocol)||parsed.username||parsed.password||!parsed.hostname)return null;
  let suffix=match[3];if(!suffix||suffix.startsWith("?"))suffix="/"+suffix;
  return {raw,host:parsed.hostname,identity:parsed.protocol+"//"+parsed.host+suffix};
 }catch{return null;}
}
function parseGscBacklinks(source,hosts,context=""){
 const rows=readLinkCsv(source),headers=rows.shift().map(csvHeading);
 if(new Set(headers).size!==headers.length)throw Error("Cabeceras CSV duplicadas.");
 const index=names=>headers.findIndex(h=>names.includes(h));
 const sourceAliases=["source url","source","linking page","linking url","linking page url","linking page address","pagina con enlaces","pagina de enlace","pagina que enlaza","pagina de origen","url de origen","url de enlace","url de la pagina con enlaces"];
 const targetAliases=["target url","target","destination url","linked page","target page","pagina de destino","url de destino","url objetivo","pagina enlazada"];
 const alternateAliases=["target url (if different)","url de destino (si es diferente)","url de destino (si difiere)","url de destino (si es distinta)"];
 const dateAliases=["last crawled","last crawl","last crawl date","discovered","first discovered","date","fecha","ultimo rastreo","fecha del ultimo rastreo","ultima vez rastreada","ultimo rastreo de google","fecha de descubrimiento","ultima fecha de rastreo","ultima fecha de rastreo de google"];
 let sourceIndex=index(sourceAliases);
 const targetIndex=index(targetAliases),alternateIndex=index(alternateAliases),dateIndex=index(dateAliases);
 if(sourceIndex<0){
  sourceIndex=headers.indexOf("url");
  // A generic URL column plus aggregate metrics could instead be a target-page report.
  if(sourceIndex<0||headers.some((_,i)=>![sourceIndex,targetIndex,alternateIndex,dateIndex].includes(i)))throw Error("Exporta Enlaces más recientes, Más enlaces de ejemplo o páginas con enlaces; no un informe agregado.");
 }
 const hostSet=new Set(hosts),contextUrl=context.trim()?backlinkURL(context):null;
 if(context.trim()&&(!contextUrl||!hostSet.has(contextUrl.host)))throw Error("El destino opcional debe pertenecer a un host del grafo.");
 const records=new Map();let skipped=0,duplicates=0;
 for(const row of rows){
  if(row.length!==headers.length){skipped++;continue;}
  const origin=backlinkURL(row[sourceIndex]),rawTarget=targetIndex>=0?row[targetIndex].trim():"",target=rawTarget?backlinkURL(rawTarget):contextUrl;
  const rawAlternate=alternateIndex>=0?row[alternateIndex].trim():"",alternate=rawAlternate?backlinkURL(rawAlternate):null;
  if(!origin||hostSet.has(origin.host)||(rawTarget&&!target)||(target&&!hostSet.has(target.host))||(rawAlternate&&!alternate)){skipped++;continue;}
  const key=JSON.stringify([origin.identity,target?.identity??null,alternate?.identity??null]);
  const date=dateIndex>=0?row[dateIndex].trim():null;
  const old=records.get(key);
  if(old){duplicates++;if(dateOK(date)&&(!dateOK(old.date)||date>old.date))old.date=date;continue;}
  records.set(key,{source:origin.raw,host:origin.host,target:target?.identity??null,
   alternate:alternate?.raw??null,date:date||null,targetFromContext:!!target&&!rawTarget});
 }
 return {rows:[...records.values()],skipped,duplicates,inputRows:rows.length};
}
function nodeForURL(url){return pageIdentity?.rawNodes.get(url); }
function stateForNode(n){
 if(!n||!n.observed)return "not_attempted";
 if(redirectIndex.has(n.url)||[301,302,303,307,308].includes(n.status))return "redirect";
 if(n.error==="robots_denied"||n.error==="network_policy_denied")return "blocked_by_policy";
 if(n.error)return "acquisition_error";
 const acquisition=auditAcquisitions.get(n.url);
 if(acquisition?.retained_from)return "retained_observation";
 if(acquisition?.status===304)return "revalidated";
 if([404,410].includes(n.status))return "not_found";
 if([401,403].includes(n.status))return "access_restricted";
 if(n.status===429)return "throttled";
 if(n.status>=500)return "server_error";
 if(n.status>=200&&n.status<300)return acquisition?.html_parsed?"html_success":"http_success";
 return n.status==null?"not_observed":"other_http";
}
function historyStateLabel(state,status){
 if(state==="not_found")return status===410?"Retirada (410)":status===404?"No encontrada (404)":historicalStates[state];
 return historicalStates[state]||"Sin clasificación";
}
function statusTag(state,status){
 return text("span",historyStateLabel(state,status),"tag url-evidence-state "+(problemStates.has(state)?"error":state==="redirect"?"url-evidence-redirect":activeStates.has(state)?"url-evidence-active":""));
}
function targetState(row){
 if(!row.target)return null;
 const n=nodeForURL(row.target);
 return {state:stateForNode(n),status:n?.status??null};
}
function auditPageLink(url){
 if(!url)return text("span","—","muted");
 return byURL.has(url)?pageLink(url):externalPageLink(url);
}
function auditPager(prefix,offset,total){
 $(prefix+"-count").textContent=(total?offset+1:0)+"–"+Math.min(offset+LINK_PAGE_SIZE,total)+" de "+fmt(total);
 $(prefix+"-prev").disabled=offset===0;
 $(prefix+"-next").disabled=offset+LINK_PAGE_SIZE>=total;
}
function renderBacklinks(){
 if(!graph)return;
 const data=backlinkData,rows=data?.rows||[];
 const hosts=new Set(),origins=new Set();let known=0,attention=0;
 for(const r of rows){
  hosts.add(r.host);origins.add(r.source);if(r.target)known++;
  const state=targetState(r)?.state;if(state==="redirect"||problemStates.has(state)||unverifiedStates.has(state))attention++;
 }
 summary("backlinks-summary",[["Páginas externas",fmt(origins.size)],["Hosts externos",fmt(hosts.size)],["Registros con destino",fmt(known)],["Sin destino indicado",fmt(rows.length-known)],["Destinos con incidencia",fmt(attention)]]);
 const search=$("backlinks-search").value.toLowerCase(),mode=$("backlinks-filter").value;
 const items=rows.filter(r=>{
  if(search&&![r.source,r.host,r.target,r.alternate].some(v=>v?.toLowerCase().includes(search)))return false;
  if(mode==="known")return !!r.target;
  if(mode==="unknown")return !r.target;
  if(mode==="attention"){const state=targetState(r)?.state;return state==="redirect"||problemStates.has(state)||unverifiedStates.has(state);}
  return true;
 });
 backlinkOffset=Math.max(0,Math.min(backlinkOffset,Math.floor((items.length-1)/LINK_PAGE_SIZE)*LINK_PAGE_SIZE));
 table("backlinks-table",["Página externa","Host externo","Destino","Estado","Otra URL (Google)","Fecha"],items.slice(backlinkOffset,backlinkOffset+LINK_PAGE_SIZE).map(r=>{
  const target=targetState(r);
  const targetCell=text("div");targetCell.append(r.target?auditPageLink(r.target):text("span","No indicado","muted"));
  if(r.targetFromContext)targetCell.append(text("small"," · destino indicado por el operador","muted"));
  return [externalPageLink(r.source),r.host,targetCell,target?statusTag(target.state,target.status):"No indicado",
    r.alternate?auditPageLink(r.alternate):"—",r.date??"—"];
 }),data?"No hay enlaces para esta selección.":"Carga un CSV de enlaces externos de Search Console.");
 auditPager("backlinks",backlinkOffset,items.length);
 $("backlinks-clear").disabled=!data;
}

function reportText(value,limit=8192){return value==null||typeof value==="string"&&value.length<=limit;}
function reportCount(value){return value==null||integer(value,0,Number.MAX_SAFE_INTEGER);}
function validateReconciliation(report,g){
 if(!report||report.schema_version!==1||report.site!==g.site||report.crawl_id!==g.crawl_id||
    !Array.isArray(report.candidates)||report.candidates.length>LINK_ROW_LIMIT||
    report.candidate_count!==report.candidates.length)throw Error("Informe incompatible con el sitio o ID del grafo actual.");
 for(const row of report.candidates){
  if(!row||typeof row.url!=="string"||!reportText(row.url)||!row.url.length||typeof row.source!=="string"||
     !/^[a-z][a-z0-9_]{0,63}$/.test(row.source)||typeof row.state!=="string"||!Object.hasOwn(historicalStates,row.state)||
     !["normalized_url","canonical","redirect_target","final_url","error","retained_from"].every(k=>reportText(row[k]))||
     !["last_impression","last_click"].every(k=>row[k]==null||dateOK(row[k]))||
     !["historical_clicks","historical_impressions","incoming_link_sources","depth"].every(k=>reportCount(row[k]))||
     !["in_navigation","in_expanded","observed"].every(k=>typeof row[k]==="boolean")||
     !(row.http_status==null||integer(row.http_status,100,599)))throw Error("Fila de reconciliación inválida.");
 }
 return report;
}
function installReconciliation(report,g=graph){
 if(!g||g!==graph)return;
 urlHistoryReport=validateReconciliation(report,g);urlHistoryCache=null;urlHistoryOffset=0;urlHistoryNotice="";
 if(analystView==="url-history")renderUrlHistory();
}
function graphHistoryRows(){
 const result=[],represented=new Set();
 if(urlHistoryReport){
  for(const row of urlHistoryReport.candidates){
   const url=row.normalized_url||row.url;
   if(row.in_expanded)represented.add(url);
   result.push({...row,view_url:url});
  }
 }
 for(const n of (rawGraph||graph).nodes){
  if(represented.has(n.url))continue;
  const state=stateForNode(n),collected=Array.isArray(n.discovery_sources)&&n.discovery_sources.includes("collected");
  if(!collected&&!problemStates.has(state)&&!unverifiedStates.has(state)&&state!=="redirect"&&!(n.canonical&&n.canonical!==n.url))continue;
  result.push({url:n.url,view_url:n.url,source:collected?"collected":"crawl",state,
   http_status:n.status??null,canonical:n.canonical??null,redirect_target:redirectTargets(n.url)[0]??null,
   final_url:null,error:n.error??null,in_navigation:null,in_expanded:true,observed:n.observed,
   depth:n.depth,incoming_link_sources:pageIdentity?.rawIncoming.get(n.id)??count(n)});
 }
 return result;
}
function historyCanonical(r){return !!r.canonical&&r.canonical!==r.view_url;}
function historySupplemental(r){return r.in_navigation===false&&r.in_expanded===true;}
function historyFilter(r,mode){
 if(mode==="all")return true;
 if(mode==="redirect"||mode==="not_found")return r.state===mode;
 if(mode==="unverified")return unverifiedStates.has(r.state);
 if(mode==="error")return problemStates.has(r.state)&&r.state!=="not_found";
 if(mode==="canonical")return historyCanonical(r);
 if(mode==="supplemental")return historySupplemental(r);
 if(mode==="active")return activeStates.has(r.state);
 return false;
}
function historyDestination(r){
 const root=text("div"),hops=redirectHops(r.view_url);
 if(hops.length)root.append(redirectDetails(r.view_url));
 else if(r.redirect_target)root.append(auditPageLink(r.redirect_target));
 else if(r.state==="redirect")root.append(text("span","Destino no registrado","muted"));
 if(r.final_url&&r.final_url!==r.view_url&&r.final_url!==r.redirect_target){
  root.append(text("div","Final de la adquisición:","muted"),auditPageLink(r.final_url));
 }
 if(!root.childNodes.length)root.textContent="—";
 return root;
}
function renderUrlHistory(){
 if(!graph)return;
 if(!urlHistoryCache)urlHistoryCache=graphHistoryRows();
 const rows=urlHistoryCache,report=urlHistoryReport;
 const fallback="Vista basada en el grafo cargado: estados, redirecciones y URL destacadas. Carga el archivo reconciliation-…json del mismo rastreo para consultar todas las candidatas históricas, exclusiones y métricas acumuladas.";
 const reportNote=report?"Informe asociado al ID de rastreo actual. "+fmt(report.candidate_count)+" registros históricos; los demás hallazgos proceden del grafo.":"";
 $("url-history-status").textContent=[urlHistoryNotice,reportNote||fallback].filter(Boolean).join(" ");
 $("url-history-clear").disabled=!report;
 const modes=[["Redirecciones","redirect"],["No encontradas / retiradas","not_found"],["Sin comprobación","unverified"],["Canónica diferente","canonical"],["Solo grafo ampliado","supplemental"]];
 summary("url-history-summary",[["Registros",fmt(rows.length)],...modes.map(([label,mode])=>[label,mode==="supplemental"&&!report?"—":fmt(rows.filter(r=>historyFilter(r,mode)).length)])]);
 const query=$("url-history-search").value.toLowerCase(),mode=$("url-history-filter").value,sort=$("url-history-sort").value;
 const items=rows.filter(r=>historyFilter(r,mode)&&(!query||[r.url,r.view_url,r.source,r.canonical,r.redirect_target,r.final_url,historyStateLabel(r.state,r.http_status)].some(v=>v?.toLowerCase().includes(query))));
 const metric=sort==="clicks"?"historical_clicks":"historical_impressions";
 items.sort((a,b)=>(sort==="url"?0:(b[metric]??-1)-(a[metric]??-1))||a.url.localeCompare(b.url));
 urlHistoryOffset=Math.max(0,Math.min(urlHistoryOffset,Math.floor((items.length-1)/LINK_PAGE_SIZE)*LINK_PAGE_SIZE));
 table("url-history-table",["URL histórica","Estado","HTTP","Destino observado","Canónica","Procedencia","Prof.","Entrantes","Clics hist.","Impr. hist.","Última impresión","Último clic"],items.slice(urlHistoryOffset,urlHistoryOffset+LINK_PAGE_SIZE).map(r=>{
  const url=text("div");url.append(r.url===r.view_url?auditPageLink(r.view_url):text("span",r.url));
  if(r.url!==r.view_url)url.append(text("div","Normalizada:","muted"),auditPageLink(r.view_url));
  const state=text("div");state.append(statusTag(r.state,r.http_status));if(r.error)state.append(text("small",r.error,"muted"));
  const origin=[r.source==="search_console"?"Search Console":r.source==="collected"?"Histórico (collect)":r.source==="crawl"?"Rastreo":r.source,
    r.in_navigation===true?"En navegación":historySupplemental(r)?"Solo ampliado":r.in_expanded===false?"Fuera del grafo":"",r.retained_from?"Observación retenida":""].filter(Boolean).join(" · ");
  return [url,state,r.http_status??"—",historyDestination(r),historyCanonical(r)?auditPageLink(r.canonical):"—",origin,
    r.depth??"—",r.incoming_link_sources??"—",fmt(r.historical_clicks),fmt(r.historical_impressions),r.last_impression??"—",r.last_click??"—"];
 }),"No hay hallazgos para esta selección.");
 auditPager("url-history",urlHistoryOffset,items.length);
}

function resetLinkHistory(){
 backlinkData=null;backlinkOffset=0;urlHistoryReport=null;urlHistoryOffset=0;urlHistoryCache=null;urlHistoryNotice="";
 auditAcquisitions=new Map();
 const acquisitions=graph?.crawl?.acquisitions;
 if(Array.isArray(acquisitions)&&acquisitions.length<=100000)for(const a of acquisitions){
  if(a&&typeof a.requested==="string"&&byURL.has(a.requested)&&!auditAcquisitions.has(a.requested))auditAcquisitions.set(a.requested,a);
 }
 for(const id of ["backlinks-context","backlinks-search","url-history-search"])$(id).value="";
 $("backlinks-filter").value=$("url-history-filter").value="all";$("url-history-sort").value="clicks";
 $("backlinks-status").textContent="";$("url-history-status").textContent="";
 for(const id of ["backlinks-table","url-history-table","backlinks-summary","url-history-summary"])$(id).replaceChildren();
 $("backlinks-clear").disabled=$("url-history-clear").disabled=true;
}
async function readLocalAuditFile(event,kind){
 const input=event.target,file=input.files?.[0],g=graph;
 input.value="";if(!file||!g||input.disabled)return;
 input.disabled=true;const button=$(kind+"-load");button.disabled=true;
 const context=$("backlinks-context").value;
 try{
  const bytes=await fileBytes(file,kind==="backlinks"?LINK_FILE_LIMIT:HISTORY_FILE_LIMIT);
  const contents=new TextDecoder("utf-8",{fatal:true}).decode(bytes);
  if(graph!==g)return;
  if(kind==="backlinks"){
   const data=parseGscBacklinks(contents,g.allowed_hosts??[new URL(g.site).hostname],context);
   backlinkData=data;backlinkOffset=0;
   $("backlinks-status").textContent=file.name+" · "+fmt(data.rows.length)+" registros únicos · "+fmt(data.skipped)+" filas excluidas/no válidas · "+fmt(data.duplicates)+" duplicadas. Los datos no han sido comprobados en directo.";
   renderBacklinks();
  }else installReconciliation(JSON.parse(contents),g);
 }catch(e){
  if(graph!==g)return;
  if(kind==="backlinks")$("backlinks-status").textContent="No se pudo cargar: "+e.message;
  else{urlHistoryNotice="No se pudo cargar: "+e.message;renderUrlHistory();}
 }finally{input.disabled=false;button.disabled=false;}
}
for(const kind of ["backlinks","url-history"]){
 $(kind+"-load").addEventListener("click",()=>$(kind+"-file").click());
 $(kind+"-file").addEventListener("change",e=>readLocalAuditFile(e,kind));
 $(kind+"-clear").addEventListener("click",()=>{
  if(kind==="backlinks"){backlinkData=null;backlinkOffset=0;$("backlinks-status").textContent="";renderBacklinks();}
  else{urlHistoryReport=null;urlHistoryCache=null;urlHistoryOffset=0;urlHistoryNotice="";renderUrlHistory();}
 });
 for(const [suffix,delta] of [["prev",-LINK_PAGE_SIZE],["next",LINK_PAGE_SIZE]])$(kind+"-"+suffix).addEventListener("click",()=>{
  if(kind==="backlinks"){backlinkOffset+=delta;renderBacklinks();}
  else{urlHistoryOffset+=delta;renderUrlHistory();}
 });
 for(const suffix of kind==="backlinks"?["search","filter"]:["search","filter","sort"])$(kind+"-"+suffix).addEventListener(suffix==="search"?"input":"change",()=>{
  if(kind==="backlinks"){backlinkOffset=0;renderBacklinks();}
  else{urlHistoryOffset=0;renderUrlHistory();}
 });
}
