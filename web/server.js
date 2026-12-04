/* Same-origin server mode. Offline sources are unchanged. */
let serverCatalog=[],serverCurrent=null,serverBusy=false,chatBusy=false,chatEpoch=0,chatCounter=0;
const serverError=e=>e instanceof Error?e.message:"Error de conexión";

async function serverJSON(path,options={}){
 const response=await fetch(path,{credentials:"same-origin",cache:"no-store",redirect:"error",...options});
 if(!response.ok){const messages={400:"Petición o intervalo no admitido. Reduce el intervalo si contiene muchos datos.",401:"Autenticación requerida.",403:"Petición no autorizada.",404:"Recurso no disponible.",429:"Presupuesto agotado o inferencia en curso.",502:"El proveedor no ha respondido correctamente.",503:"Datos temporalmente no disponibles."};const id=response.headers.get("X-MWA-Request-ID");throw Error((messages[response.status]||"Error HTTP "+response.status)+(id?" · ID "+id:""));}
 return response.json();
}
function serverPath(site,part){return "/api/v1/sites/"+encodeURIComponent(site.id)+"/"+part;}
function setServerBusy(value){
 serverBusy=value;$("server-site").disabled=value;$("server-reload").disabled=value;$("apply").disabled=value;syncChat();
}
function invalidateChat(){
 if(typeof syncIntelligence==="function"){ $("intel-cloud").checked=false; syncIntelligence(); }
 chatEpoch++;$("chat-results").replaceChildren();$("chat-cloud").checked=false;syncChat();
}
function syncChat(){
 const cloud=$("chat-provider").value==="openai";
 const chatDays=analytics?analytics.days:1;
 $("chat-cloud-label").hidden=!cloud;
 $("chat-send").disabled=serverBusy||chatBusy||!serverCurrent||chatDays>366||(serverCurrent.has_analytics&&!analytics)||!$("chat-provider").value||!$("chat-question").value.trim()||(cloud&&!$("chat-cloud").checked);
 if(typeof syncIntelligence==="function")syncIntelligence();
 $("chat-scope").textContent=serverCurrent?serverCurrent.label+" · "+(analytics?analytics.start+" / "+analytics.end:"Sin intervalo Google aplicado; solo resumen estructural"):"Selecciona una web.";
 if(chatDays>366)$("chat-scope").textContent+=" · Reduce el intervalo a 366 días para consultar el chatbot.";
}
function ingestServerRecords(payload){
 const {property,start,end,days,coverage,records}=payload;
 if(!dateOK(start)||!dateOK(end)||start>end||days!==(Date.parse(end)-Date.parse(start))/86400000+1||days>500||!Array.isArray(coverage)||!Array.isArray(records)||records.length>MAX_ROWS)throw Error("Datos del servidor incompatibles.");
 const counts=new Map(),actual=new Map(),m=new Map(),q=new Map(),unmatched=new Set(),seen=new Set(),allPages=new Map(),terms=new Map(),termPages=new Map();
 for(const [d,c,n] of coverage){if(!dateOK(d)||d<start||d>end||counts.has(d)||!["visible_exhausted","row_cap"].includes(c)||!integer(n,0,50000))throw Error("Cobertura inválida.");counts.set(d,n);}
 let textSize=0;
 for(const [d,page,term,c,i,p] of records){
  if(!counts.has(d)||typeof page!=="string"||page.length>8192||typeof term!=="string"||term.length>8192||!integer(c,0,1e12)||!integer(i,0,1e12)||c>i||!Number.isFinite(p)||p<0||p>1e9||(i>0&&p<1))throw Error("Observación inválida.");
  textSize+=page.length+term.length;if(textSize>MAX_ROW_TEXT)throw Error("Demasiado texto de consultas.");
  const key=JSON.stringify([d,page,term]);if(seen.has(key))throw Error("Observación duplicada.");seen.add(key);actual.set(d,(actual.get(d)||0)+1);
  add(allPages,page,c,i,p);add(terms,term,c,i,p);
  if(i>0){if(!termPages.has(term))termPages.set(term,new Set());termPages.get(term).add(page);}
  const id=byURL.get(page);if(!id){unmatched.add(page);continue;}
  add(m,id,c,i,p);if(!q.has(id))q.set(id,new Map());add(q.get(id),term,c,i,p);
 }
 if(coverage.some(([d,,n])=>(actual.get(d)||0)!==n))throw Error("Cobertura inconsistente.");
 for(const map of [m,allPages,terms])for(const v of map.values()){v.ctr=v.impressions?v.clicks/v.impressions:null;v.position=v.impressions?v.weighted/v.impressions:null;}
 return {metrics:m,queries:q,analystData:{records,allPages,terms,termPages},analytics:{property,start,end,days,coverage,capped:coverage.filter(r=>r[1]==="row_cap").length,unmatched:unmatched.size}};
}
async function applyServerDates(){
 if(!serverCurrent?.has_analytics)return;
 if(!dateOK($("start").value)||!dateOK($("end").value)||$("start").value>$("end").value)throw Error("Fechas inválidas.");
 const start=$("start").value,end=$("end").value;
 const payload=await serverJSON(serverPath(serverCurrent,"viewer-records")+"?"+new URLSearchParams({start,end}));
 if(payload.property!==serverCurrent.property||payload.start!==start||payload.end!==end)throw Error("Ámbito de datos inconsistente.");
 ({metrics,queries,analystData,analytics}=ingestServerRecords(payload));
 refresh();renderAnalysis();info();invalidateChat();
}
async function selectServerSite(){
 if(serverBusy)return;const next=serverCatalog.find(item=>item.id===$("server-site").value);if(!next)return;
 setServerBusy(true);let switched=false;
 try{
  const [g,dates]=await Promise.all([serverJSON(serverPath(next,"graph")),next.has_analytics?serverJSON(serverPath(next,"dates")):null]);
  validateGraph(g);
  if(dates&&dates.property!==next.property)throw Error("Propiedad incompatible.");
  await loadGraph(new File([JSON.stringify(g)],next.label+".json",{type:"application/json"}));
  serverCurrent=next;switched=true;invalidateChat();
  $("property").replaceChildren();$("start").value=$("end").value="";$("date-controls").hidden=true;dbName="";
  if(dates?.start&&dates?.end){
   const option=text("option",dates.property);option.value=dates.property;$("property").append(option);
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
$("apply").addEventListener("click",async()=>{
 if(serverBusy)return;setServerBusy(true);
 try{await applyServerDates();}catch(e){if(analytics){$("start").value=analytics.start;$("end").value=analytics.end;}status(serverError(e),true);}
 finally{setServerBusy(false);}
});
// The shared navigation knows the offline views; this extra panel follows it
// without changing the original build.
const sharedShowAnalysis=showAnalysis;
showAnalysis=function(name){sharedShowAnalysis(name);$("analysis-chat").hidden=name!=="chat";syncChat();};

async function updateChatBudget(){
 try{
  const result=await serverJSON("/api/v1/ai/usage");
  const u=result.openai;
  $("chat-budget").textContent=u?"OpenAI · contabilizado y reservado: $"+(u.committed_nanos/1e9).toFixed(4)+" / $"+(u.monthly_limit_nanos/1e9).toFixed(2):"Sin proveedor OpenAI configurado";
 }catch{$("chat-budget").textContent="Consumo no disponible";}
}
function renderChat(question,result){
 const root=text("article",null,"chat-turn");root.append(text("h3",question),text("p",result.answer));
 const data=result.data;
 if(data?.items){
  const id="chat-table-"+(++chatCounter),target=text("div",null,"analysis-table");target.id=id;root.append(target);$("chat-results").append(root);
  const isQuery=data.group==="query";
  table(id,[...(isQuery?["Consulta","Longitud"]:["Grupo o página"]),"Clics","Impr.","CTR","Posición"],data.items.map(row=>[row.key,...(isQuery?[queryWordCount(row.key)]:[]),...metricCells(row)]));
  root.append(text("p",data.property+" · "+data.start+" / "+data.end+" · "+data.coverage.length+"/"+data.requested_days+" días recogidos"+(data.has_next?" · Resultados limitados":""),"muted"));
 }else if(data?.current&&data?.previous){
  const id="chat-table-"+(++chatCounter),target=text("div",null,"analysis-table");target.id=id;root.append(target);$("chat-results").append(root);
  table(id,["Periodo","Clics","Impr.","CTR","Posición"],[data.previous,data.current].map(row=>[row.start+" / "+row.end,...metricCells(row)]));
  root.append(text("p",data.comparable_coverage?"Cobertura comparable. Diferencias: "+JSON.stringify(data.delta):"Cobertura no comparable; diferencias omitidas.","muted"));
 }else if(data?.documents){
  if(!data.documents.length)root.append(text("p","No hay coincidencias en las páginas almacenadas.","muted"));
  for(const item of data.documents){const block=text("div",null,"notice");block.append(text("strong",item.url),text("p",item.excerpt),text("small",item.fetched_at+" · SHA-256 "+item.content_hash+(item.truncated?" · Texto truncado":"")));root.append(block);}
 }else if(data){root.append(text("pre",JSON.stringify(data,null,2)));}
 for(const warning of result.warnings||[])root.append(text("p",warning,"notice"));
 root.append(text("p",result.provider+" · "+result.model+" · "+(result.cached?"Caché":result.cost_nanos===null?"Coste desconocido":"Coste API estimado $"+(result.cost_nanos/1e9).toFixed(6)),"muted"));
 const details=text("details");details.append(text("summary","Plan interpretado"),text("pre",JSON.stringify(result.plan,null,2)));root.append(details);
 if(!root.isConnected)$("chat-results").append(root);
 while($("chat-results").children.length>20)$("chat-results").firstElementChild.remove();
}
$("chat-provider").addEventListener("change",()=>{$("chat-cloud").checked=false;syncChat();});
$("chat-cloud").addEventListener("change",syncChat);$("chat-question").addEventListener("input",syncChat);
$("chat-clear").addEventListener("click",invalidateChat);
$("chat-send").addEventListener("click",async()=>{
 if($("chat-send").disabled)return;
 const provider=$("chat-provider").value,question=$("chat-question").value.trim(),epoch=chatEpoch;
 const fallback=new Date().toISOString().slice(0,10);
 const body={provider,site_id:serverCurrent.id,start:analytics?.start||fallback,end:analytics?.end||fallback,question,allow_cloud:provider==="openai"&&$("chat-cloud").checked};
 chatBusy=true;$("chat-cloud").checked=false;syncChat();
 try{
  const result=await serverJSON("/api/v1/chat",{method:"POST",headers:{"Content-Type":"application/json","X-MWA-Request":"chat"},body:JSON.stringify(body)});
  if(epoch===chatEpoch)renderChat(question,result);
 }catch(e){if(epoch===chatEpoch){$("chat-results").append(text("p",serverError(e),"notice"));while($("chat-results").children.length>20)$("chat-results").firstElementChild.remove();}}
 finally{chatBusy=false;syncChat();await updateChatBudget();}
});
async function initializeServer(){
 try{
  serverCatalog=await serverJSON("/api/v1/sites");
  $("server-site").replaceChildren(...serverCatalog.map(item=>{const o=text("option",item.label);o.value=item.id;return o;}));
  $("server-site").disabled=$("server-reload").disabled=!serverCatalog.length;
  const profiles=await serverJSON("/api/v1/ai/providers");
  for(const p of profiles){const o=text("option",p.model+" ("+p.provider+")");o.value=p.provider;$("chat-provider").append(o);}
  if(profiles.length===1)$("chat-provider").value=profiles[0].provider;
  if(profiles.length)await updateChatBudget();else $("chat-budget").textContent="IA desactivada";
  if(serverCatalog.length)await selectServerSite();
 }catch(e){status(serverError(e),true);}
}
initializeServer();


// Diagnostics uses only sanitized metadata; refresh explicitly, no background polling.
let diagnosticSnapshot=null, diagnosticPending=false;
const diagValue=v=>v==null?"No disponible":String(v);
const diagMoney=v=>v==null?"Desconocido":"$"+(v/1e9).toFixed(6);
const diagMiB=v=>v==null?"No disponible":(v/1048576).toFixed(1)+" MiB";
function diagTable(root,id,headers,rows){
 const target=text("div",null,"analysis-table");target.id=id;root.append(target);table(id,headers,rows);
}
function renderDiagnostics(data,events){
 const root=$("diagnostics-content");root.replaceChildren();
 const p=data.process,t=data.telemetry,b=data.openai_budget,res=data.resources;
 root.append(text("h3","Proceso"),text("p","Instancia "+data.instance+" · "+p.uptime_seconds+" s · CPU acumulada "+res.cpu_seconds+" s"),
  text("p","RSS "+diagMiB(res.rss_bytes)+" · Pico RSS "+diagMiB(res.peak_rss_bytes)+" · Disco libre "+diagMiB(res.state_filesystem_free_bytes)),
  text("p","Peticiones "+Object.values(p.requests_by_status).reduce((a,b)=>a+b,0)+" · Activas "+p.active_requests+" · Pico "+p.peak_active_requests+" · Media "+diagValue(p.mean_request_ms)+" ms"),
  text("h3","Consumo y presupuesto OpenAI"));
 if(b)root.append(text("p","Mes UTC "+b.month+" · Liquidado "+diagMoney(b.settled_nanos)+" · Retenido "+diagMoney(b.held_nanos)+" · Límite "+diagMoney(b.monthly_limit_nanos)));
 else root.append(text("p","OpenAI no configurado"));
 if(b)diagTable(root,"diag-months",["Mes UTC","Liquidado","Retenido","Reservas","Desconocidas","Pendientes"],b.history.map(m=>[m.month,diagMoney(m.settled_nanos),diagMoney(m.held_nanos),m.requests,m.unknown,m.pending]));
 root.append(text("h3","IA por modelo y operación"),text("p","Ventana retenida: "+t.retained_events+"/"+t.event_limit+" eventos · "+(t.persistent?"Persistente":"Memoria del proceso")+" · Fallos de escritura "+t.write_failures_current_process+" · Inicios sin final en ventana "+t.unmatched_ai_starts_in_retained_window));
 diagTable(root,"diag-ai",["Proveedor / modelo / revisión","Operación","Llamadas","Caché","Fallos","Bloqueadas","Tokens entrada","Tokens salida","Tokens caché","Coste conocido","Coste desconocido","Media coste conocido","Media proveedor ms"],t.ai.map(a=>[a.provider+" / "+a.model+" / "+a.revision,a.task,a.provider_calls,a.cache_hits,a.failures,a.budget_denied,a.input_tokens,a.output_tokens,a.cached_input_tokens,diagMoney(a.known_cost_nanos),a.unknown_cost_calls,diagMoney(a.mean_known_cost_nanos),diagValue(a.mean_provider_operation_ms)]));
 root.append(text("p","Costes calculados según tarifas configuradas, no factura. Las llamadas locales no incluyen coste de energía ni hardware."));
 root.append(text("h3","Actividad diaria UTC"));
 diagTable(root,"diag-days",["Día","Llamadas IA","OpenAI","Coste OpenAI conocido","Coste desconocido"],t.daily.map(d=>[d.day,d.provider_calls,d.openai_calls,diagMoney(d.openai_known_cost_nanos),d.openai_unknown_cost_calls]));
 root.append(text("h3","Rutas HTTP (proceso actual)"));
 diagTable(root,"diag-routes",["Ruta","Peticiones","Errores 4xx/5xx","Media ms","P95 aprox.","Máximo ms"],p.routes.map(r=>[r.route,r.count,r.errors,r.mean_ms,r.p95_bucket_upper_ms==null?">30000 ms":"≤"+r.p95_bucket_upper_ms+" ms",r.max_ms]));
 root.append(text("h3",diagnosticSnapshot?.identifier?"Eventos del ID seleccionado":"Últimos eventos"));
 diagTable(root,"diag-events",["UTC","Evento","Resultado / error","Petición / trabajo / intento","Duración ms"],events.map(e=>[e.timestamp,e.event,[e.outcome??e.status,e.error,e.http_status].filter(v=>v!=null).join(" · "),[e.request_id,e.job_id,e.attempt_id].filter(Boolean).join(" / "),diagValue(e.elapsed_ms)]));
}
async function refreshDiagnostics(){
 if(diagnosticPending)return;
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
