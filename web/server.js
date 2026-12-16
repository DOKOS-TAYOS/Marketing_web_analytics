/* Same-origin server mode. Offline sources are unchanged. */
// Evidence blocks belong only to server-backed AI. Keep the offline renderer
// and its generated standalone artifact byte-for-byte unchanged.
const sharedChatResultTable=chatResultTable;
chatResultTable=function(value){
 // Format display only: preserve the numerical evidence for charts, history
 // and calculations. Generic statistical columns retain their precision.
 if(!Array.isArray(value?.columns)||!Array.isArray(value?.rows))return sharedChatResultTable(value);
 const columns=value.columns.map(c=>c==="ctr"?"CTR":c==="position"?"Posición media":c);
 const rows=value.rows.map(row=>Array.isArray(row)?row.map((v,i)=>{
  if(typeof v!=="number"||!Number.isFinite(v))return v;
  if(value.columns[i]==="ctr"){
   const pct=v*100;
   return pct>0&&pct<.01?"<0,01 %":pct.toLocaleString("es-ES",{minimumFractionDigits:2,maximumFractionDigits:2})+" %";
  }
  if(value.columns[i]==="position")return v.toLocaleString("es-ES",{minimumFractionDigits:2,maximumFractionDigits:2});
  return v;
 }):row);
 if(value.review_row_numbers===true)return sharedChatResultTable({...value,
  columns:["Fila",...columns],rows:rows.map((row,i)=>Array.isArray(row)?[i+1,...row]:row)});
 return sharedChatResultTable({...value,columns,rows});
};
const sharedChatRichBlocks=chatRichBlocks;
chatRichBlocks=function(blocks){
 if(Array.isArray(blocks)&&blocks.length<=12&&blocks.some(b=>b?.type==="plain_text")){
  const root=sharedChatRichBlocks([]);
  for(const block of blocks){
   if(block?.type==="plain_text"&&Array.isArray(block.lines)){
    for(const line of block.lines)if(typeof line==="string")root.append(text("p",line));
   }else if(block?.type==="classification_evidence"||block?.type==="plan_evidence"){
    root.append(chatDetails(block.type==="classification_evidence"?"Evidencia de clasificación":"Plan interpretado",
     text("pre",JSON.stringify(block.value,null,2))));
   }else if(block?.type==="result"){
    root.append(...sharedChatRichBlocks([block]).childNodes);
   }
  }
  return root;
 }
 if(!Array.isArray(blocks)||blocks.length>12||!blocks.some(block=>block?.type==="evidence"||block?.value?.topic_pages||block?.value?.quartiles))return sharedChatRichBlocks(blocks);
 const root=sharedChatRichBlocks([]);
 const topics=blocks.map(b=>b?.value).filter(v=>v?.topic_pages&&typeof v.summary_es==="string");
 const shown=new Set();
 for(const block of blocks){
  const value=block?.value;
  if(block?.type==="markdown"&&typeof block.content==="string"){
   let content=block.content;
   for(const topic of topics){
    for(const summary of [topic.summary_es,topic.summary_en]){
     if(typeof summary==="string"&&summary)content=content.replace(summary,"");
    }
   }
   if(content.trim())root.append(...sharedChatRichBlocks([{...block,content:content.trim()}]).childNodes);
   continue;
  }
  if(value?.topic_pages&&typeof value.summary_es==="string"){
   // Only collapse the deterministic methodology, not model reasoning,
   // missing data, coverage warnings or numerical quartile results.
   if(!shown.has(value.summary_es)){
    shown.add(value.summary_es);
    root.append(text("p","Búsqueda literal por tema; clics de Search Console, no visitas totales.","muted"));
    root.append(chatDetails("Alcance y metodología de búsqueda",text("p",value.summary_es)));
   }
  }else if(value?.quartiles&&typeof value.summary_es==="string"&&
     !blocks.some(b=>b?.type==="markdown"&&typeof b.content==="string"&&
      (b.content.includes(value.summary_es)||(typeof value.summary_en==="string"&&b.content.includes(value.summary_en))))){
   root.append(text("p",value.summary_es,"muted"));
  }
  if(block?.type==="evidence"){
   if(block.value&&typeof block.value==="object")root.append(chatDetails("Datos de respaldo ("+String(block.ref??"")+")",sharedChatRichBlocks([{...block,type:"result"}])));
  }else root.append(...sharedChatRichBlocks([block]).childNodes);
 }
 return root;
};
let serverCatalog=[],serverCurrent=null,serverBusy=false;
let serverProfiles=[],serverProviderPromise=null,activeAiProvider="";
function chooseAiProvider(provider){
 const p=serverProfiles.find(profile=>profile.provider===provider);
 activeAiProvider=p?.provider||"";
 const toggle=$("ai-provider-toggle"),local=activeAiProvider==="llama_cpp",cloud=activeAiProvider==="openai";
 const name=cloud?"Cloud":local?"Local":"IA apagada";
 toggle.disabled=serverProfiles.length<2;
 toggle.setAttribute("aria-label",name+(p?" · "+p.model:"")+(toggle.disabled?"":"; cambiar proveedor"));
 toggle.title=toggle.getAttribute("aria-label");
 $("ai-provider-label").textContent=name;
 const icon=svg("svg",{viewBox:"0 0 24 24",width:20,height:20,fill:"none",stroke:"currentColor","stroke-width":1.7,"aria-hidden":"true"});
 const path=cloud?"M7 18h11a4 4 0 0 0 0-8 6 6 0 0 0-11-2 5 5 0 0 0 0 10Z":local?"M4 5h16v12H4zM8 21h8M12 17v4":"M5 5l14 14M12 3v7M7 6a8 8 0 1 0 11 11";
 icon.append(svg("path",{d:path}));$("ai-provider-icon").replaceChildren(icon);
 for(const id of ["chat-provider","intel-provider"]){
  const control=$(id);if(!control)continue;
  control.replaceChildren(...(id==="intel-provider"?[Object.assign(text("option","Solo reglas léxicas"),{value:""})]:[Object.assign(text("option","IA desactivada"),{value:""})]),...serverProfiles.map(profile=>Object.assign(text("option",profile.model+" ("+profile.provider+")"),{value:profile.provider})));
  control.value=activeAiProvider;
  control.dispatchEvent(new Event("change"));
 }
}
function getServerProfiles(){
 if(!serverProviderPromise)serverProviderPromise=serverJSON("/api/v1/ai/providers").then(profiles=>{
  serverProfiles=profiles;chooseAiProvider(profiles.find(p=>p.provider==="openai")?.provider||profiles[0]?.provider||"");return profiles;
 }).catch(error=>{serverProviderPromise=null;throw error;});
 return serverProviderPromise;
}
$("ai-provider-toggle").addEventListener("click",()=>{
 if(serverProfiles.length<2)return;
 chooseAiProvider(activeAiProvider==="openai"?"llama_cpp":"openai");
});
const serverError=e=>e instanceof Error?e.message:"Error de conexión";
let operatorDiagnosticsAvailable=false;
const CHAT_FAILURE_LABELS=Object.freeze({
 transport:"No se pudo conectar o iniciar el proveedor de IA.",
 timeout:"El proveedor agotó el tiempo de inferencia.",
 http_status:"El proveedor rechazó la petición de inferencia.",
 invalid_response:"El proveedor devolvió un resultado incompatible con el formato esperado.",
 incomplete:"El modelo no completó la salida (posible límite de tokens).",
 response_limit:"La respuesta del proveedor superó el límite de tamaño.",
 incomplete_or_refused:"El proveedor no completó o rechazó la respuesta.",
 refusal_or_format:"El proveedor rechazó la respuesta estructurada.",
 provider_not_configured:"El proveedor seleccionado no está configurado.",
 inference_busy:"Hay otra inferencia en curso.",
 budget_denied:"Se alcanzó el presupuesto de IA configurado.",
 duplicate:"El modelo repitió una herramienta con los mismos argumentos.",
 invalid_plan:"El plan no respetó los filtros o las opciones admitidas.",
 invalid_finish:"El modelo no produjo un cierre con referencias válidas.",
 tool_rejected:"La herramienta rechazó los argumentos o datos.",
 sql_scope_limit:"La consulta SQL supera el tamaño seguro del ámbito.",
 sql_execution_limit:"La consulta SQL superó su límite de ejecución.",
 sql_result_limit:"La consulta SQL devuelve demasiadas filas.",
 sql_denied:"La consulta SQL contiene una operación no permitida.",
 sql_invalid:"La consulta SQL es inválida o no está admitida.",
 context_limit:"Los resultados no caben en el contexto de la siguiente inferencia.",
 result_limit:"Los resultados exceden el límite de presentación o contexto.",
 deadline:"Se agotó el plazo de análisis.",
 privacy:"El resultado no puede transferirse al proveedor cloud.",
 last_step:"No quedaban pasos para ejecutar otra herramienta."
});
const CHAT_TERMINATION_LABELS=Object.freeze({
 no_evidence:"No se obtuvo evidencia verificada para responder.",
 repair_limit:"Se agotaron los intentos de recuperar una respuesta válida.",
 step_limit:"Se alcanzó el máximo de pasos.",
 context_limit:"Se alcanzó el límite de contexto.",
 deadline:"Se alcanzó el plazo de análisis.",
 provider_error:"El proveedor de IA no pudo continuar.",
 budget_denied:"Se alcanzó el presupuesto configurado."
});
const PROVIDER_REASON_LABELS=Object.freeze({
 token_limit:"La generación se truncó al alcanzar el límite de tokens.",
 empty_content:"El proveedor no devolvió contenido de respuesta.",
 reasoning_only:"El modelo devolvió razonamiento sin la salida JSON requerida.",
 invalid_json:"La salida no era JSON válido.",
 schema_mismatch:"El JSON no respetaba los campos o tipos requeridos.",
 unexpected_envelope:"La respuesta HTTP no tenía la estructura esperada del proveedor."
});
function chatFailureLabel(code){return typeof code==="string"&&Object.hasOwn(CHAT_FAILURE_LABELS,code)?CHAT_FAILURE_LABELS[code]:"";}
function providerReasonLabel(code){return typeof code==="string"&&Object.hasOwn(PROVIDER_REASON_LABELS,code)?PROVIDER_REASON_LABELS[code]:"";}
const previousServerRenderChatTurn=renderChatTurn;
renderChatTurn=function(question,result){
 previousServerRenderChatTurn(question,result);
 const root=$("chat-results").lastElementChild?.querySelector(".chat-assistant");
 if(!root)return;
 if(result.inference_attempts===0)root.append(text("small","Resuelto sin llamadas al modelo de IA.","muted"));
 else if(result.execution_mode==="plan_interpret"&&Number.isInteger(result.inference_attempts)){
  const phase=result.termination==="completed"?"Planificación e interpretación":"Interpretación incompleta";
  const count=result.inference_attempts;
  root.append(text("small",phase+" · "+count+" inferencia"+(count===1?"":"s")+".","muted"));
 }
 if(result._diagnostic_reply===true||serverChatUsable(result))return;
 if(!result.termination||result.termination==="completed"){
  root.append(text("p","Esta consulta no aportó datos reutilizables; no condicionará las siguientes preguntas.","muted"));
  return;
 }
 const failed=Array.isArray(result.tools)?result.tools.findLast(t=>t?.error):null;
 const termination=Object.hasOwn(CHAT_TERMINATION_LABELS,result.termination)?CHAT_TERMINATION_LABELS[result.termination]:"El análisis no terminó normalmente.";
 const detail=chatFailureLabel(failed?.error);
 const id=/^[0-9a-f]{32}$/.test(result._request_id??"")?result._request_id:null;
 const note=text("div",null,"notice");
 note.append(text("p","Este intento queda fuera del contexto de las consultas posteriores.","muted"));
 const technical=text("div");
 technical.append(text("p",termination));
 if(detail&&detail!==termination)technical.append(text("p",detail+" ("+failed.error+")"));
 const subtype=providerReasonLabel(failed?.provider_reason);
 if(subtype)technical.append(text("p",subtype));
 if(Number.isInteger(failed?.provider_status)&&failed.provider_status>=400&&failed.provider_status<=599)
  technical.append(text("p","HTTP del proveedor: "+failed.provider_status));
 if(id)technical.append(text("small","ID de petición: "+id));
 if(id&&operatorDiagnosticsAvailable){
  const button=text("button","Ver diagnóstico de esta petición");
  button.type="button";button.addEventListener("click",()=>{
   $("diagnostics-filter").value=id;$("diagnostics-panel").hidden=false;
   $("diagnostics-toggle").setAttribute("aria-expanded","true");void refreshDiagnostics();
  });technical.append(button);
 }
 note.append(chatDetails("Motivo del resultado incompleto · detalle técnico",technical));
 root.append(note);
};

async function serverJSON(path,options={}){
 let response;
 try{response=await fetch(path,{credentials:"same-origin",cache:"no-store",redirect:"error",...options});}
 catch(error){
  if(path==="/api/v1/chat")throw Error("No se recibió respuesta del servidor o túnel. La consulta puede seguir ejecutándose; comprueba el estado antes de repetir.");
  throw error;
 }
 if(!response.ok){
  const messages={400:"Petición o intervalo no admitido. Comprueba las fechas y los datos.",401:"Autenticación requerida.",403:"Petición no autorizada.",404:"Recurso no disponible.",429:"Presupuesto agotado o inferencia en curso.",502:path==="/api/v1/chat"?"No se pudo completar la petición de chat (IA, servidor o túnel).":"El servidor o el túnel no ha entregado los datos.",500:"Error interno del servidor; consulta el identificador de petición.",503:"Datos temporalmente no disponibles o límite de ejecución SQL alcanzado.",504:"El servidor o túnel agotó su tiempo de espera. La operación original puede seguir ejecutándose; no la repitas automáticamente.",524:"El túnel agotó su tiempo de espera. La operación original puede seguir ejecutándose; no la repitas automáticamente."};
  let message=messages[response.status]||"Error HTTP "+response.status;
  if(path==="/api/v1/chat"){
   try{
    const body=await response.json(),code=body?.detail?.code,label=chatFailureLabel(code);
    if(label){message=label;
     const reason=providerReasonLabel(body?.detail?.reason);if(reason)message+=" "+reason;
     const status=body?.detail?.provider_status;
     if(code==="http_status"&&Number.isInteger(status)&&status>=400&&status<=599)message+=" · HTTP del proveedor "+status;
     if(code==="inference_busy")message+=" Espera a que termine antes de repetir.";
     else if(code==="budget_denied")message+=" Revisa el presupuesto o selecciona Local.";
     else if(code==="timeout"||code==="transport")message+=" Comprueba el proveedor antes de repetir.";
     else if(code==="invalid_response"||code==="incomplete")message+=" Prueba una pregunta más concreta.";
    }
   }catch{}
  }
  const id=response.headers.get("X-MWA-Request-ID");const error=Error(message+(id?" · ID "+id:""));error.httpStatus=response.status;throw error;
 }
 const data=await response.json();
 if(path==="/api/v1/chat"&&data&&typeof data==="object"){
  const id=response.headers.get("X-MWA-Request-ID");
  if(/^[0-9a-f]{32}$/.test(id??""))data._request_id=id;
 }
 return data;
}
function serverPath(site,part){return "/api/v1/sites/"+encodeURIComponent(site.id)+"/"+part;}
function setServerBusy(value){
 serverBusy=value;$("server-site").disabled=value;$("server-reload").disabled=value;$("apply").disabled=value;$("date-start").disabled=value;$("date-all").disabled=value;$("start").disabled=value;$("end").disabled=value;syncChat();if(typeof syncIntelligence==="function")syncIntelligence();
}
function invalidateChat(){
 if(typeof syncIntelligence==="function"){ $("intel-cloud").checked=false; syncIntelligence(); }
 syncChat();
}
function ingestServerRecords(payload){
 const {property,start,end,days,coverage,records}=payload;
 if(!dateOK(start)||!dateOK(end)||start>end||days!==(Date.parse(end)-Date.parse(start))/86400000+1||!Array.isArray(coverage)||!Array.isArray(records))throw Error("Datos del servidor incompatibles.");
 const counts=new Map();
 for(const [d,c,n] of coverage){if(!dateOK(d)||d<start||d>end||counts.has(d)||!["visible_exhausted","row_cap"].includes(c)||!integer(n,0,50000))throw Error("Cobertura inválida.");counts.set(d,n);}
 return aggregateObservations({property,start,end,days,coverage},counts,records,{
  observation:"Observación inválida.",coverage:"Cobertura inconsistente."
 });
}
// Keep read responses below tunnel/gateway limits. A split is safe only for
// read-only requests; never retry chat or acquisition actions here.
const SERVER_RECORD_WINDOW=31;
function serverDateAdd(day,offset){
 return new Date(Date.parse(day+"T00:00:00Z")+offset*86400000).toISOString().slice(0,10);
}
async function loadServerRecords(site,start,end,read=serverJSON){
 const coverage=[],records=[];
 const days=(Date.parse(end)-Date.parse(start))/86400000+1;
 async function append(first,last){
  let payload;
  try{
   payload=await read(serverPath(site,"viewer-records")+"?"+new URLSearchParams({start:first,end:last}));
  }catch(error){
   if(first===last||![413,502,503,504].includes(error.httpStatus))throw error;
   const middle=serverDateAdd(first,Math.floor((Date.parse(last)-Date.parse(first))/86400000/2));
   await append(first,middle);await append(serverDateAdd(middle,1),last);return;
  }
  const expected=(Date.parse(last)-Date.parse(first))/86400000+1;
  if(payload.property!==site.property||payload.start!==first||payload.end!==last||
     payload.days!==expected||!Array.isArray(payload.coverage)||!Array.isArray(payload.records)||
     payload.coverage.some(row=>!Array.isArray(row)||row[0]<first||row[0]>last)||
     payload.records.some(row=>!Array.isArray(row)||row[0]<first||row[0]>last))
   throw Error("Ámbito de datos inconsistente.");
  for(const row of payload.coverage)coverage.push(row);
  for(const row of payload.records)records.push(row);
 }
 for(let offset=0;offset<days;offset+=SERVER_RECORD_WINDOW){
  await append(serverDateAdd(start,offset),serverDateAdd(start,Math.min(days-1,offset+SERVER_RECORD_WINDOW-1)));
 }
 return {property:site.property,start,end,days,coverage,records};
}
const serverPeriodNotice=text("p",null,"muted");
serverPeriodNotice.hidden=true;
serverPeriodNotice.id="server-period-notice";
serverPeriodNotice.setAttribute("role","status");
$("status").after(serverPeriodNotice);
function showAppliedPeriod(){
 const period=serverChatPeriod();
 const applied=analytics?analytics.start+" / "+analytics.end:"sin datos aplicados";
 const stale=!!serverCurrent?.has_analytics&&(!period||!analytics||analytics.start!==period.start||analytics.end!==period.end);
 serverPeriodNotice.hidden=!serverCurrent?.has_analytics;
 serverPeriodNotice.textContent=(stale?"Visor pendiente de actualizar · ":"Visor · ")+applied;
}
const originalServerSyncChat=syncChat;
syncChat=function(){originalServerSyncChat();showAppliedPeriod();};
for(const id of ["start","end"])for(const event of ["input","change"])$(id).addEventListener(event,showAppliedPeriod);
$("date-start").addEventListener("click",showAppliedPeriod);
const originalChatPlanOK=chatPlanOK;
chatPlanOK=function(p){return p?.operation==="page_contains"?p.group==="page"&&p.page===null&&typeof p.query==="string"&&p.query.trim().length>0&&p.query.length<=200&&originalChatPlanOK({...p,operation:"metrics"}):originalChatPlanOK(p);};
async function applyServerDates(){
 if(!serverCurrent?.has_analytics)return;
 if(!dateOK($("start").value)||!dateOK($("end").value)||$("start").value>$("end").value)throw Error("Fechas inválidas.");
 const start=$("start").value,end=$("end").value;
 const site=serverCurrent;
 const payload=await loadServerRecords(site,start,end);
 if(serverCurrent!==site||$("start").value!==start||$("end").value!==end)throw Error("El intervalo cambió durante la carga; vuelve a aplicarlo.");
 // Commit the entire interval atomically, never expose a partial window.
 ({metrics,queries,analystData,analytics}=ingestServerRecords(payload));
 refresh();renderAnalysis();info();invalidateChat();
}
async function selectServerSite(){
 if(serverBusy)return;const next=serverCatalog.find(item=>item.id===$("server-site").value);if(!next)return;
 setServerBusy(true);let switched=false;
 try{
  const [g,dates]=await Promise.all([serverJSON(serverPath(next,"graph")),next.has_analytics?serverJSON(serverPath(next,"dates")):null]);
  if(dates&&dates.property!==next.property)throw Error("Propiedad incompatible.");
  installGraph(g,next.label+".json");const installedGraph=graph;
  serverCurrent=next;switched=true;invalidateChat();
  if(g.crawl?.supplemental?.reconciliation){
   try{
    const report=await serverJSON(serverPath(next,"reconciliation"));
    if(report&&graph===installedGraph&&!urlHistoryReport)installReconciliation(report,installedGraph);
    else if(!report&&graph===installedGraph&&!urlHistoryReport)urlHistoryNotice="El informe asociado no está disponible en el servidor.";
   }catch(e){if(graph===installedGraph&&!urlHistoryReport)urlHistoryNotice="No se pudo leer el informe asociado: "+serverError(e);}
   if(graph===installedGraph&&analystView==="url-history")renderUrlHistory();
  }
  $("property").replaceChildren();$("start").value=$("end").value="";$("date-controls").hidden=true;dbName="";
  if(dates?.start&&dates?.end){
   const option=text("option",dates.property);option.value=dates.property;option.dataset.start=dates.start;option.dataset.end=dates.end;$("property").append(option);
   $("property").disabled=true;$("end").value=dates.end;
   const d=new Date(dates.end+"T00:00:00Z");d.setUTCDate(d.getUTCDate()-30);
   $("start").value=[dates.start,d.toISOString().slice(0,10)].sort().pop();
   $("date-controls").hidden=false;
   await applyServerDates();
  }
  info();
 }catch(e){if(!switched&&serverCurrent)$("server-site").value=serverCurrent.id;status(serverError(e),true);}
 finally{setServerBusy(false);}
}
$("server-site").addEventListener("change",selectServerSite);
$("server-reload").addEventListener("click",selectServerSite);
// Chat reads fixed SQL aggregates directly. Selecting the entire history
// here must not first download every raw observation into browser memory.
$("date-all").addEventListener("click",event=>{
 if(analystView!=="chat"||serverBusy||!serverCurrent?.has_analytics)return;
 const option=$("property").selectedOptions[0];
 if(!option?.dataset.start||!option.dataset.end)return;
 event.stopImmediatePropagation();
 $("start").value=option.dataset.start;$("end").value=option.dataset.end;
 syncChat();chatNotice("Todo el histórico seleccionado para el chat. Aplica las fechas al visor solo si necesitas actualizar sus otras vistas.");
},true);
$("apply").addEventListener("click",async()=>{
 if(serverBusy)return;setServerBusy(true);
 try{await applyServerDates();}catch(e){status(serverError(e)+" El chat conserva el intervalo seleccionado; el visor conserva sus últimos datos aplicados.",true);}
 finally{setServerBusy(false);}
});
const originalServerShowAnalysis=showAnalysis;
showAnalysis=function(name){
 const previous=analystView;
 originalServerShowAnalysis(name);
 const period=serverChatPeriod();
 if(previous==="chat"&&["pages","terms","history","reports","explore"].includes(name)&&!serverBusy&&serverCurrent?.has_analytics&&period&&(!analytics||analytics.start!==period.start||analytics.end!==period.end))$("apply").click();
};
async function updateChatBudget(){
 try{
  const result=await serverJSON("/api/v1/ai/usage");
  const u=result.openai;
  $("chat-budget").textContent=u?"OpenAI · contabilizado y reservado: $"+(u.committed_nanos/1e9).toFixed(4)+" / $"+(u.monthly_limit_nanos/1e9).toFixed(2):"Sin proveedor OpenAI configurado";
 }catch(e){$("chat-budget").textContent=[403,404].includes(e.httpStatus)?"Consumo privado del operador":"Consumo no disponible";}
}
// Only server-backed chat uses the optional progress channel. Keep the
// existing single POST, result handling and offline viewer unchanged.
const CHAT_STAGE_LABELS=Object.freeze({
 preparing:"Preparando el análisis…",local_model:"Preparando el modelo local…",
 planning:"Identificando la intención de tu consulta…",reasoning:"Analizando los resultados y el siguiente paso…",
 interpretation:"Interpretando los datos obtenidos…",
 finish:"Elaborando la respuesta…",metrics:"Consultando las métricas de búsqueda…",
 query_contains:"Consultando métricas de términos…",page_contains:"Consultando métricas de páginas…",
 topic_pages:"Buscando evidencias del tema…",traffic_quartiles:"Calculando los cuartiles de tráfico…",
 filtered_quartiles:"Calculando los cuartiles de la población filtrada…",metric_batch:"Consultando varias tablas de métricas…",
 compare_previous:"Comparando los periodos…",graph_overview:"Analizando la estructura de la web…",
 search_content:"Buscando en los documentos almacenados…",schema:"Consultando el esquema de datos…",
 sql:"Consultando la base de datos…",calculate:"Realizando los cálculos…",
 statistics:"Calculando estadísticas…",graph:"Analizando la estructura de la web…",
 search_pages:"Buscando páginas…",route:"Calculando rutas entre páginas…",
 chart:"Preparando la gráfica…",traffic_changes:"Analizando cambios de tráfico de búsqueda…",
 seo_opportunities:"Analizando oportunidades SEO…",structure_issues:"Revisando la estructura de la web…",
 daily_analysis:"Analizando las tendencias…"
});
function startServerChatProgress(){
 let id;
 try{id=Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("");}
 catch{return null;}
 const epoch=chatEpoch,headers={"X-MWA-Chat-Progress":id};
 let timer=null,stopped=false,failures=0;
 function current(){return !stopped&&epoch===chatEpoch&&!!chatPending;}
 function show(label){
  if(!current())return;
  const target=$("chat-results").querySelector(".chat-thinking > span:last-child");
  if(target&&target.textContent!==label)target.textContent=label;
 }
 async function poll(){
  if(!current())return;
  try{
   const data=await serverJSON("/api/v1/chat/progress",{headers,signal:AbortSignal.timeout(5000)});
   if(!current())return;
   const stage=Array.isArray(data?.stages)?data.stages.at(-1):null;
   if(typeof stage==="string"&&Object.hasOwn(CHAT_STAGE_LABELS,stage))show(CHAT_STAGE_LABELS[stage]);
   failures=0;
  }catch(error){
   if(!current())return;
   // An old gateway/Site or a failed optional read must not retry the POST
   // or interfere with the response. Fall back to the original indicator.
   show("Analizando…");
   if([400,401,403,404,405].includes(error.httpStatus)||++failures>=3)return;
  }
  if(current())timer=setTimeout(poll,failures?2000:1000);
 }
 timer=setTimeout(poll,1000);
 return {headers,stop(){stopped=true;clearTimeout(timer);}};
}
chatAdapter={
 scope:serverChatScope,
 label:serverChatLabel,
 ready:()=>!serverBusy&&!!serverCurrent&&!!graph&&!!serverChatPeriod(),
 request:async(question,history,provider,allowCloud)=>{
  const period=serverChatPeriod();
  if(!period)throw Error("Selecciona un intervalo de fechas válido.");
  const diagnosis=serverChatFailureReply(question,period);
  if(diagnosis)return diagnosis;
  const compositional=serverChatCompositional();
  const advanced=!compositional&&$("chat-advanced").checked,epoch=chatEpoch;
  const independent=compositional||$("chat-independent").checked||serverChatNewTopic(question);
  $("chat-independent").checked=false;
  if(independent)history=[];
  const body={provider,site_id:serverCurrent.id,...period,question,allow_cloud:allowCloud,history,advanced,allow_cloud_results:advanced&&allowCloud};
  if(compositional){body.compositional=true;body.allow_previous_period=previousInput.checked;previousInput.checked=false;}
  while(history.length&&chatBytes(body)>16000){history.shift();pruneChatPlans(history);}
  const progress=startServerChatProgress();
  try{
   const result=await serverJSON("/api/v1/chat",{method:"POST",headers:{"Content-Type":"application/json","X-MWA-Request":"chat",...progress?.headers},body:JSON.stringify(body)});
   if(epoch===chatEpoch)serverChatTransportFailure=null;
   const stamped={...result,_chat_dates:period,_context_start:independent||result.context_independent===true};
   stamped._context_usable=serverChatUsable(stamped);
   return stamped;
  }catch(error){
   // A transport/HTTP failure has no saved assistant turn. Mark the previous
   // turn as the end of its context, without deleting its visible answer.
   if(epoch===chatEpoch)serverChatTransportFailure={scope:chatScopeKey,epoch:chatEpoch};
   if(epoch===chatEpoch&&chatTurns.length){
    const previous=chatTurns.at(-1);
    previous.result={...previous.result,_context_end:true};
    persistChat();
   }
   if(error instanceof Error)error.message+=" La siguiente consulta empezará sin contexto anterior.";
   throw error;
  }finally{progress?.stop();}
 },
 after:async()=>{await updateChatBudget();}
};
$("chat-mode-note").textContent="IA interpreta la pregunta; las métricas se calculan sobre los datos.";
// Server/Sites graph presentation. The crawl snapshot is already validated
// against allowed_hosts by validateGraph; off-site hyperlinks never become
// graph nodes. Keep the offline viewer and its committed build unchanged.
let serverExplicitMapFocus=null;
const originalInstallGraph=installGraph;
installGraph=function(g,name){serverExplicitMapFocus=null;return originalInstallGraph(g,name);};
const originalChoose=choose;
choose=function(id,reveal){if(byId.has(id))serverExplicitMapFocus=id;return originalChoose(id,reveal);};
function serverMapDegree(id){return (incoming.get(id)?.length||0)+(outgoing.get(id)?.length||0);}
sectionKey=function(n){
 if(sectionGraph!==graph){
  sectionGraph=graph;sectionKeys=new Map();
  const entries=[],parents=new Map(),children=new Map();
  for(const node of graph?.nodes||[]){
   const u=new URL(node.url),parts=u.pathname.split("/").filter(Boolean);
   const depth=/^[a-z]{2}(?:-[a-z]{2})?$/i.test(parts[0]||"")&&parts.length>1?2:1;
   const parent=u.host+"/"+parts.slice(0,depth).join("/");
   const child=parts.length>depth?u.host+"/"+parts.slice(0,depth+1).join("/"):parent;
   entries.push({id:node.id,host:u.host,parent,child,parts});
   parents.set(parent,(parents.get(parent)||0)+1);
   children.set(child,(children.get(child)||0)+1);
  }
  const totals=new Map();
  for(const {id,host,parent,child,parts} of entries){
   // Split sizeable sections only where actual URL subtrees exist.
   const key=!parts.length?host+"/":parents.get(parent)===1?host+"/(otras)":
    parents.get(parent)>=12&&child!==parent&&children.get(child)>=3?child:parent;
   sectionKeys.set(id,key);totals.set(key,(totals.get(key)||0)+1);
  }
  sectionPalette=new Map([...totals].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])).map(([key],i)=>[key,GROUP_COLORS[i%GROUP_COLORS.length]]));
 }
 return sectionKeys.get(n.id)||new URL(n.url).host+"/";
};
clusterSeeds=function(nodes){
 const groups=new Map(),seeds=new Map(),placed=[];
 for(const n of nodes){const key=sectionKey(n);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(n);}
 const ordered=[...groups].sort((a,b)=>b[1].length-a[1].length||a[0].localeCompare(b[0]));
 // Place non-overlapping circular islands on concentric candidate rings,
 // rather than the shelf/grid packing used by the shared viewer.
 for(const [g,members] of ordered){
  const r=48+45*Math.sqrt(Math.max(0,members.length-1)),gap=75;
  let x=0,y=0;
  if(placed.length){
   let found=false;
   for(let ring=1;!found;ring++){
    const distance=ring*48,slots=Math.max(8,Math.ceil(2*Math.PI*distance/48));
    for(let i=0;i<slots;i++){
     const a=2*Math.PI*i/slots+ring*.618;
     const px=distance*Math.cos(a),py=distance*Math.sin(a);
     if(placed.every(p=>Math.hypot(px-p.x,py-p.y)>=r+p.r+gap)){x=px;y=py;found=true;break;}
    }
   }
  }
  placed.push({x,y,r,g});
  members.sort((a,b)=>serverMapDegree(b.id)-serverMapDegree(a.id)||a.url.localeCompare(b.url));
  members.forEach((n,i)=>{
   const a=i*2.39996323,d=45*Math.sqrt(i),px=x+Math.cos(a)*d,py=y+Math.sin(a)*d;
   seeds.set(n.id,{x:px,y:py,cx:x,cy:y,g});
  });
 }
 return {seeds,count:groups.size,placed};
};
let serverEdgeMaximum=1;
function serverEdgeWeight(e){
 const a=serverMapDegree(e.source),b=serverMapDegree(e.target);
 return .7*Math.log1p(Math.min(a,b))+.3*Math.log1p(Math.max(a,b));
}
const originalRenderMap=renderMap;
renderMap=function(items=filtered()){
 // Only the configured scope participates, including focus neighbors.
 const hosts=new Set(graph.allowed_hosts??[new URL(graph.site).hostname]);
 const scoped=items.filter(n=>hosts.has(new URL(n.url).hostname));
 const result=originalRenderMap(scoped);
 if(!routeMap){
  // If the shared edge budget is reached, retain the most informative
  // connections instead of the first links in node iteration order.
  if(mapCountTotal>MAP_EDGES){
   const ranked=[];
   for(const n of visible)for(const e of outgoing.get(n.id))if(coords.has(e.target))ranked.push(e);
   ranked.sort((a,b)=>serverEdgeWeight(b)-serverEdgeWeight(a)||a.source.localeCompare(b.source)||a.target.localeCompare(b.target));
   $("edges").replaceChildren();edgeElements=[];
   for(const e of ranked.slice(0,MAP_EDGES)){
    const el=svg("path",{d:edgeGeometry(e),class:"edge","marker-end":"none"});
    $("edges").append(el);edgeElements.push([el,e]);
   }
  }
  serverEdgeMaximum=Math.max(1,...edgeElements.map(([,e])=>serverEdgeWeight(e)));
  highlight(selected);
 }
 return result;
};
const originalHighlight=highlight;
highlight=function(id){
 // An implicit initial inspector selection is not a request to draw a hub's
 // entire neighborhood. Explicit selection, keyboard focus and hover are.
 const focused=document.activeElement?.dataset?.id===id||hovering;
 const actual=!routeMap&&serverExplicitMapFocus!==id&&id===selected&&!focused?null:id;
 originalHighlight(actual);
 if(routeMap)return;
 for(const [el,e] of edgeElements){
  if(el.classList.contains("active")){el.style.removeProperty("opacity");el.style.removeProperty("stroke-width");continue;}
  const weight=Math.min(1,serverEdgeWeight(e)/serverEdgeMaximum);
  const cross=$("layout-mode").value==="clusters"&&sectionKey(byId.get(e.source))!==sectionKey(byId.get(e.target));
  const strength=(.025+.32*weight**1.5)*(cross?.35:1)*(actual?.45:1);
  el.style.opacity=String(Math.min(.65,strength));
  el.style.strokeWidth=String(.5+1.1*weight);
  el.setAttribute("marker-end","none");
 }
};
async function initializeServer(){
 try{
  serverCatalog=await serverJSON("/api/v1/sites");
  $("server-site").replaceChildren(...serverCatalog.map(item=>{const o=text("option",item.label);o.value=item.id;return o;}));
  $("server-site").disabled=$("server-reload").disabled=!serverCatalog.length;
  // A denied status route leaves all operator diagnostics hidden. The
  // gateway enforces this server-side, independently of the browser UI.
  const diagnosticsReady=serverJSON("/api/v1/status").then(()=>{
   operatorDiagnosticsAvailable=true;$("diagnostics-toggle").hidden=false;
  }).catch(()=>{operatorDiagnosticsAvailable=false;});
  // Provider discovery cannot prevent the viewer from opening its data.
  const profilesReady=getServerProfiles().then(async profiles=>{
   syncChat();
   if(profiles.length)await updateChatBudget();else $("chat-budget").textContent="IA desactivada";
  }).catch(()=>{$("chat-budget").textContent="Configuración de IA no disponible";syncChat();});
  if(serverCatalog.length)await selectServerSite();
  await Promise.all([profilesReady,diagnosticsReady]);
 }catch(e){status(serverError(e),true);}
}
initializeServer();


// Diagnostics uses only sanitized metadata; refresh explicitly, no background polling.
let diagnosticSnapshot=null, diagnosticPending=false;
const diagValue=v=>v==null?"No disponible":String(v);
const diagMoney=v=>v==null?"Desconocido":"$"+(v/1e9).toFixed(6);
const diagMiB=v=>v==null?"No disponible":(v/1048576).toFixed(1)+" MiB";
function appendServerTable(root,id,headers,rows){
 const target=text("div",null,"analysis-table");target.id=id;root.append(target);table(id,headers,rows);
}
function renderDiagnostics(data,events){
 const container=$("diagnostics-content");container.replaceChildren();
 const p=data.process,t=data.telemetry,b=data.openai_budget,res=data.resources;
 container.append(text("h3",diagnosticSnapshot?.identifier?"Resumen de la petición":"Resumen del sistema"));
 const completed=events.find(e=>e.event==="agent_finished");
 if(diagnosticSnapshot?.identifier&&completed){
  const label=completed.outcome==="completed"?"El análisis terminó con resultados.":
   (CHAT_TERMINATION_LABELS[completed.outcome]||"El análisis no terminó normalmente.");
  container.append(text("p",label));
 }
 const problems=events.filter(e=>e.error||(e.event==="agent_finished"&&e.outcome!=="completed")||
  (e.event==="http"&&e.status>=400));
 container.append(text("p",diagnosticSnapshot?.identifier?
  "Incidencias registradas en esta petición: "+problems.length+".":
  "Incidencias en los últimos "+events.length+" eventos: "+problems.length+". Un intento puede generar varias incidencias."));
 if(!events.length)container.append(text("p","No hay eventos en la ventana consultada. Comprueba el identificador o la retención."));
 else if(!problems.length)container.append(text("p","No hay fallos registrados en esta selección."));
 for(const e of problems.slice(0,5)){
  const label=providerReasonLabel(e.provider_reason)||chatFailureLabel(e.error)||
   (e.event==="agent_finished"?CHAT_TERMINATION_LABELS[e.outcome]:"")||
   (e.event==="http"?"Respuesta HTTP "+e.status:"Incidencia técnica registrada.");
  container.append(text("p",label));
 }
 container.append(text("p","Para entender un fallo concreto, abre el diagnóstico de esa respuesta del chat. Los detalles de abajo sirven para investigación técnica."));
 const root=text("div");container.append(chatDetails("Detalles técnicos: recursos, consumo, herramientas y eventos",root));
 root.append(text("h3","Proceso"),text("p","Instancia "+data.instance+" · "+p.uptime_seconds+" s · CPU acumulada "+res.cpu_seconds+" s"),
  text("p","RSS "+diagMiB(res.rss_bytes)+" · Pico RSS "+diagMiB(res.peak_rss_bytes)+" · Disco libre "+diagMiB(res.state_filesystem_free_bytes)),
  text("p","Peticiones "+Object.values(p.requests_by_status).reduce((a,b)=>a+b,0)+" · Activas "+p.active_requests+" · Pico "+p.peak_active_requests+" · Media "+diagValue(p.mean_request_ms)+" ms"),
  text("h3","Consumo y presupuesto OpenAI"));
 if(b)root.append(text("p","Mes UTC "+b.month+" · Liquidado "+diagMoney(b.settled_nanos)+" · Retenido "+diagMoney(b.held_nanos)+" · Límite "+diagMoney(b.monthly_limit_nanos)));
 else root.append(text("p","OpenAI no configurado"));
 if(b)appendServerTable(root,"diag-months",["Mes UTC","Liquidado","Retenido","Reservas","Desconocidas","Pendientes"],b.history.map(m=>[m.month,diagMoney(m.settled_nanos),diagMoney(m.held_nanos),m.requests,m.unknown,m.pending]));
 root.append(text("h3","IA por modelo y operación"),text("p","Ventana retenida: "+t.retained_events+"/"+t.event_limit+" eventos · "+(t.persistent?"Persistente":"Memoria del proceso")+" · Fallos de escritura "+t.write_failures_current_process+" · Inicios sin final en ventana "+t.unmatched_ai_starts_in_retained_window));
 appendServerTable(root,"diag-ai",["Proveedor / modelo / revisión","Operación","Llamadas","Caché","Fallos","Bloqueadas","Tokens entrada","Tokens salida","Tokens caché","Coste conocido","Coste desconocido","Media coste conocido","Media proveedor ms"],t.ai.map(a=>[a.provider+" / "+a.model+" / "+a.revision,a.task,a.provider_calls,a.cache_hits,a.failures,a.budget_denied,a.input_tokens,a.output_tokens,a.cached_input_tokens,diagMoney(a.known_cost_nanos),a.unknown_cost_calls,diagMoney(a.mean_known_cost_nanos),diagValue(a.mean_provider_operation_ms)]));
 root.append(text("p","Costes calculados según tarifas configuradas, no factura. Las llamadas locales no incluyen coste de energía ni hardware."));
 root.append(text("h3","Actividad diaria UTC"));
 appendServerTable(root,"diag-days",["Día","Llamadas IA","OpenAI","Coste OpenAI conocido","Coste desconocido"],t.daily.map(d=>[d.day,d.provider_calls,d.openai_calls,diagMoney(d.openai_known_cost_nanos),d.openai_unknown_cost_calls]));
 root.append(text("h3","Rutas HTTP (proceso actual)"));
 appendServerTable(root,"diag-routes",["Ruta","Peticiones","Errores 4xx/5xx","Media ms","P95 aprox.","Máximo ms"],p.routes.map(r=>[r.route,r.count,r.errors,r.mean_ms,r.p95_bucket_upper_ms==null?">30000 ms":"≤"+r.p95_bucket_upper_ms+" ms",r.max_ms]));
 root.append(text("h3","Agente analítico por modelo y prompt"),text("p","Inicios sin final en ventana: "+(t.unmatched_agent_starts_in_retained_window??0)));
 appendServerTable(root,"diag-agent-runs",["Proveedor / modelo / revisión","Prompt","Ejecuciones","Finalizaciones","Media ms"],(t.agent_runs||[]).map(a=>[a.provider+" / "+a.model+" / "+a.revision,a.prompt_revision,a.runs,Object.entries(a.outcomes).map(([k,v])=>k+": "+v).join(" · "),(a.elapsed_ms/a.runs).toFixed(1)]));
 root.append(text("h3","Herramientas del agente"));
 appendServerTable(root,"diag-agent-tools",["Herramienta","Pasos","Fallos","Errores","Media ms"],(t.agent_tools||[]).map(a=>[a.tool,a.steps,a.failures,Object.entries(a.errors).map(([k,v])=>k+": "+v).join(" · "),(a.elapsed_ms/a.steps).toFixed(1)]));
 root.append(text("h3",diagnosticSnapshot?.identifier?"Eventos del ID seleccionado":"Últimos eventos"));
 appendServerTable(root,"diag-events",["UTC","Evento / herramienta","Resultado / error","Petición / trabajo / intento / agente","Paso","Duración ms"],events.map(e=>[e.timestamp,[e.event,e.tool].filter(Boolean).join(" · "),[e.outcome??e.status,e.error,chatFailureLabel(e.error),providerReasonLabel(e.provider_reason),e.http_status].filter(v=>v!=null&&v!=="").join(" · "),[e.request_id,e.job_id,e.attempt_id,e.agent_id].filter(Boolean).join(" / "),diagValue(e.agent_step),diagValue(e.elapsed_ms)]));
}
async function refreshDiagnostics(){
 if(!operatorDiagnosticsAvailable||diagnosticPending)return;
 diagnosticPending=true;$("diagnostics-refresh").disabled=true;
 $("diagnostics-status").textContent="Consultando diagnóstico…";
 try{
  const id=$("diagnostics-filter").value.trim();
  if(id&&!/^[0-9a-f]{32}$/.test(id))throw Error("Introduce un ID hexadecimal de 32 caracteres.");
  const params=new URLSearchParams({limit:id?"500":"100"});
  if(id)params.set("identifier",id);
  const [data,history]=await Promise.all([serverJSON("/api/v1/diagnostics"),serverJSON("/api/v1/diagnostics/events?"+params)]);
  diagnosticSnapshot={...data,identifier:history.identifier,events:history.events};
  renderDiagnostics(data,history.events);
  $("diagnostics-export").disabled=false;
  $("diagnostics-status").textContent="Actualizado. Los eventos son metadatos de operación.";
 }catch(e){$("diagnostics-status").textContent=serverError(e);}
 finally{diagnosticPending=false;$("diagnostics-refresh").disabled=false;}
}
$("diagnostics-toggle").addEventListener("click",()=>{
 const panel=$("diagnostics-panel");panel.hidden=!panel.hidden;
 $("diagnostics-toggle").setAttribute("aria-expanded",String(!panel.hidden));
 if(!panel.hidden)refreshDiagnostics();
});
$("diagnostics-refresh").addEventListener("click",refreshDiagnostics);
$("diagnostics-export").addEventListener("click",()=>{
 if(diagnosticSnapshot)download("diagnostics-"+new Date().toISOString().slice(0,10)+".json",JSON.stringify(diagnosticSnapshot,null,2),"application/json");
});


// Acquisition controls are server-only. The portable viewer is unchanged.
let acquisitionSnapshot=null, acquisitionPending=false, acquisitionReading=false;
const acquisitionLabels={running:"En ejecución",completed:"Completado",partial:"Incompleto",
 failed:"Error",cancelled:"Cancelado",timed_out:"Tiempo agotado"};
function renderAcquisition(){
 const snapshot=acquisitionSnapshot, capability=snapshot?.sites?.[serverCurrent?.id];
 const job=snapshot?.job, busy=job?.state==="running";
 for(const kind of ["collect","crawl"]){
  const button=$("acquisition-"+kind);
  button.hidden=!snapshot?.enabled;
  button.disabled=acquisitionPending||acquisitionReading||serverBusy||busy||!capability?.[kind];
  button.title=kind==="collect"?"Actualizar Search Console; Google puede pedir autorización en el ordenador servidor":"Actualizar el grafo mediante el rastreo autorizado";
 }
 const cancel=$("acquisition-cancel");
 cancel.hidden=!snapshot?.enabled||!busy;
 cancel.disabled=acquisitionPending||acquisitionReading||!busy;
 const label=$("acquisition-status");
 label.hidden=!snapshot?.enabled;
 if(!snapshot?.enabled)return;
 const name=job?serverCatalog.find(site=>site.id===job.site_id)?.label||job.site_id:"";
 label.textContent=job?job.kind+" · "+name+" · "+(acquisitionLabels[job.state]||job.state)+
  (job.state==="running"&&job.kind==="collect"&&snapshot.sites?.[job.site_id]?.collect_auth==="desktop"?" (autoriza Google en el ordenador servidor si lo solicita)":
   job.state==="completed"||job.state==="partial"?" · Pulsa Recargar para ver los datos.":""):
  capability?.collect_auth==="desktop"&&!capability.collect?"Collect remoto requiere cuenta de servicio":"Adquisición disponible";
}
async function refreshAcquisition(){
 if(acquisitionReading||acquisitionPending)return;
 acquisitionReading=true;
 try{
  acquisitionSnapshot=await serverJSON("/api/v1/acquisition",{signal:AbortSignal.timeout(15000)});
 }catch{
  // Fail closed on connectivity errors; never show an old running state as live.
  if(acquisitionSnapshot?.enabled){
   acquisitionSnapshot={enabled:true,sites:{},job:null};
   $("acquisition-status").textContent="Estado de adquisición no disponible";
   for(const kind of ["collect","crawl","cancel"])$("acquisition-"+kind).disabled=true;
  }
  return;
 }finally{acquisitionReading=false;}
 renderAcquisition();
}
async function startAcquisition(kind){
 const selected=serverCurrent;
 if(!selected||acquisitionPending||acquisitionReading||serverBusy||
    acquisitionSnapshot?.job?.state==="running"||!acquisitionSnapshot?.sites?.[selected.id]?.[kind])return;
 const explanation=kind==="collect"?(acquisitionSnapshot.sites[selected.id].collect_auth==="service_account"?"Usará la cuenta de servicio configurada.":"Puede requerir autorizar Google en el ordenador servidor."):"Se respetará el alcance, robots.txt y límites del workspace.";
 if(!window.confirm("¿Confirmas que tienes autorización para ejecutar "+kind+" sobre "+selected.label+"? "+explanation))return;
 acquisitionPending=true;renderAcquisition();
 try{
  const job=await serverJSON("/api/v1/acquisition",{method:"POST",signal:AbortSignal.timeout(30000),
   headers:{"Content-Type":"application/json","X-MWA-Request":"acquisition"},
   body:JSON.stringify({site_id:selected.id,kind,confirm_authorized:true})});
  acquisitionSnapshot={...acquisitionSnapshot,job};
  renderAcquisition();
 }catch(e){
  $("acquisition-status").textContent=serverError(e)+" · Comprueba el estado antes de repetir.";
  acquisitionSnapshot={...acquisitionSnapshot,sites:{}};
 }finally{acquisitionPending=false;}
 await refreshAcquisition();
}
async function cancelAcquisition(){
 const job=acquisitionSnapshot?.job;
 if(!job||job.state!=="running"||acquisitionPending||acquisitionReading)return;
 if(!window.confirm("¿Cancelar la adquisición activa? Se conservan los días ya guardados."))return;
 acquisitionPending=true;renderAcquisition();
 try{
  const result=await serverJSON("/api/v1/acquisition",{method:"POST",signal:AbortSignal.timeout(30000),
   headers:{"Content-Type":"application/json","X-MWA-Request":"acquisition"},
   body:JSON.stringify({site_id:job.site_id,kind:"cancel",job_id:job.id,confirm_authorized:true})});
  acquisitionSnapshot={...acquisitionSnapshot,job:result};
 }catch(e){$("acquisition-status").textContent=serverError(e)+" · Comprueba el estado antes de repetir.";}
 finally{acquisitionPending=false;}
 await refreshAcquisition();
}
$("acquisition-cancel").addEventListener("click",()=>cancelAcquisition());
for(const kind of ["collect","crawl"])$("acquisition-"+kind).addEventListener("click",()=>startAcquisition(kind));
$("server-site").addEventListener("change",()=>{renderAcquisition();void refreshAcquisition();});
void refreshAcquisition();
window.setInterval(()=>{if(!document.hidden){renderAcquisition();void refreshAcquisition();}},5000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)void refreshAcquisition();});
