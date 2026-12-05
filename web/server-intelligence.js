/* Commercial analysis: bounded server jobs, no implicit paid operations. */
let intelConfig=null,intelJob=null,intelPending=false,intelTimer=null,intelGeneration=0;
const intelLabels={visibility_growth:"Crecimiento de visibilidad",visibility_decline:"Descenso de visibilidad",newly_visible:"Nueva consulta visible",review_ctr:"Revisar CTR",review_page_overlap:"Revisar solapamiento de páginas",position_decline:"Descenso de posición",review_commercial_intent:"Posible intención comercial"};
function syncIntelligence(){
 const provider=$("intel-provider").value,cloud=provider==="openai";
 const days=analytics?(Date.parse(analytics.end)-Date.parse(analytics.start))/86400000+1:0;
 const activeJob=intelJob&&["queued","running"].includes(intelJob.state);
 const ready=!!intelConfig?.enabled&&!serverBusy&&!intelPending&&!activeJob&&!!serverCurrent&&days>=1&&days<=250;
 $("intel-report").disabled=!ready;
 $("intel-classify").disabled=!ready||!provider||(cloud&&!$("intel-cloud").checked);
 $("intel-cloud-label").hidden=!cloud;
 $("intel-budget-label").hidden=!cloud;
 $("intel-scope").textContent=serverCurrent?serverCurrent.label+" · "+(analytics?analytics.start+" / "+analytics.end:"Sin intervalo aplicado"):"Selecciona una web.";
 $("intel-cancel").disabled=!intelJob||!["queued","running"].includes(intelJob.state)||intelJob.cancel_requested;
 $("intel-download").disabled=!intelJob?.result;
 const reviewActive=intelJob?.result?.terms&&intelJob.spec.site_id===serverCurrent?.id&&intelJob.spec.start===analytics?.start&&intelJob.spec.end===analytics?.end&&intelJob.spec.taxonomy_revision===intelConfig?.revision;
 $("intel-review").hidden=!reviewActive;
}
function intelStatus(value){$("intel-status").textContent=value;}
function renderIntel(job){
 intelJob=job;const root=$("intel-result");root.replaceChildren();
 const scope=job.spec,active=serverCurrent?.id===scope.site_id&&analytics?.start===scope.start&&analytics?.end===scope.end;
 const names={queued:"Pendiente",running:"En ejecución",completed:"Completado",failed:"Error",cancelled:"Cancelado",interrupted:"Interrumpido"};
 intelStatus((names[job.state]||job.state)+" · "+scope.site_id+" · "+scope.start+" / "+scope.end+(job.error?" · "+job.error:"")+(job.cancel_requested?" · Cancelación solicitada":"")+(job.total>0?" · "+job.done+"/"+job.total+" ("+(100*job.done/job.total).toFixed(1)+" %)":" · Preparando datos"));
 $("intel-progress").hidden=!["queued","running"].includes(job.state);
 $("intel-progress").max=job.total||1;$("intel-progress").value=job.done;
 if(!active)root.append(text("p","El trabajo corresponde a otro ámbito; sus resultados conservan las fechas y web originales.","notice"));
 const data=job.result;
 if(data&&scope.kind==="classify"){
  root.append(text("h3","Clasificación incremental"));
  const stops={budget_limit:"Presupuesto alcanzado",term_limit:"Límite de términos nuevos alcanzado",invalid_labels:"El modelo devolvió etiquetas inválidas",provider_error:"El proveedor no pudo completar la clasificación"};
  if(data.stopped)root.append(text("p",(stops[data.stopped]||"Clasificación parcial")+": se conservan los lotes completados. Revisa los términos pendientes antes de continuar.","notice"));
  if(data.eligible>0)root.append(text("p","Cobertura de clasificación: "+(data.reused+data.classified)+"/"+data.eligible+" ("+(100*(data.reused+data.classified)/data.eligible).toFixed(1)+" %).","muted"));
  if(data.failed_batches)root.append(text("p",data.failed_batches+" lotes fallidos; último tamaño de lote: "+data.batch_size+".","notice"));
  if(data.budget_limit_nanos!=null)root.append(text("p","Presupuesto del trabajo: $"+(data.committed_nanos/1e9).toFixed(6)+" contabilizados o retenidos / $"+(data.budget_limit_nanos/1e9).toFixed(6),"muted"));
  appendServerTable(root,"intel-classification",["Indicador","Valor"],[["Términos elegibles",data.eligible],["Reutilizados",data.reused],["Clasificados",data.classified],["Pendientes",data.remaining],["Omitidos",data.skipped],["Llamadas",data.model_calls],["Coste API estimado",data.cost_nanos===null?"Desconocido":"$"+(data.cost_nanos/1e9).toFixed(6)]]);
  root.append(text("p","Genera un informe seleccionando el mismo proveedor para consultar las etiquetas guardadas.","muted"));
 }else if(data){
  const cov=data.current_coverage,prev=data.previous_coverage,tax=data.taxonomy;
  root.append(text("p","Cobertura actual: "+cov.collected+"/"+cov.days+" días; "+cov.capped+" limitados. Anterior: "+prev.collected+"/"+prev.days+" días; "+prev.capped+" limitados.","notice"));
  root.append(text("h3","Categorías · "+tax.version),text("p",tax.semantic_current_terms+"/"+tax.current_terms+" términos actuales con etiquetas de IA guardadas; "+tax.unclassified_current_terms+" sin categoría; "+(tax.manual_current_terms||0)+" revisados manualmente. Totales solapados.","muted"));
  const max=Math.max(1,...tax.categories.map(c=>c.impressions));
  for(const category of tax.categories.filter(c=>c.impressions>0).slice(0,20)){
   const row=text("div",null,"intel-bar");const meter=document.createElement("meter");meter.min=0;meter.max=max;meter.value=category.impressions;
   meter.setAttribute("aria-label",category.label+" impresiones");row.append(text("span",category.label),meter,text("strong",fmt(category.impressions)));root.append(row);
  }
  appendServerTable(root,"intel-categories",["Dimensión","Categoría","Términos","Clics","Impr.","Impr. previas","Variación"],tax.categories.map(c=>[c.dimension,c.label,c.term_count,fmt(c.clicks),fmt(c.impressions),fmt(c.previous_impressions),ctr(c.impression_growth)]));
  root.append(text("h3","Oportunidades para revisión ("+data.opportunity_count+")"),text("p","Ordenadas por puntuación heurística de revisión, no probabilidad de venta. Se muestran hasta "+data.opportunities.length+" señales.","muted"));
  appendServerTable(root,"intel-opportunities",["Consulta","Longitud","Prioridad","Indicio","Clics","Impr.","CTR","Posición","Variación","Páginas"],data.opportunities.map(t=>[t.query,queryWordCount(t.query),fmt(t.priority),t.signals.map(s=>intelLabels[s]||s).join(" · "),...metricCells(t.current),ctr(t.impression_growth),t.page_count??""]));
  if(data.technology_sector_pairs?.length){root.append(text("h3","Tecnologías y sectores"),text("p","Cruces de etiquetas; los totales pueden solaparse.","muted"));appendServerTable(root,"intel-pairs",["Tecnología","Sector","Términos","Impr.","Clics"],data.technology_sector_pairs.map(p=>[p.technology_label,p.sector_label,p.term_count,fmt(p.impressions),fmt(p.clicks)]));}
  root.append(text("h3","Términos ("+data.total_terms+")"));
  appendServerTable(root,"intel-terms",["Consulta","Longitud","Categorías","Origen","Clics","Impr.","CTR","Posición"],data.terms.map(t=>[t.query,queryWordCount(t.query),t.labels.join(", "),t.label_source==="manual"?"Manual":t.label_source==="semantic"?"IA":"Léxico",...metricCells(t.current)]));
  if(data.lexical){root.append(text("h3","Agrupaciones léxicas"),text("p",data.lexical.selected_raw_terms+" términos originales seleccionados de "+data.lexical.eligible_raw_terms+" elegibles.","muted"));appendServerTable(root,"intel-groups",["Grupo","Términos","Ejemplos"],data.lexical.groups.map(g=>[g.id,g.term_count,g.examples.join(" · ")]));}
  root.append(text("p","Las variaciones pueden deberse a cambios de posicionamiento o cobertura. No constituyen una predicción de ventas.","notice"));
 }
 fillReview();syncIntelligence();
}
async function refreshIntelJobs(){
 if(!intelConfig?.enabled)return;
 const list=await serverJSON("/api/v1/jobs"),selected=$("intel-jobs").value;
 $("intel-jobs").replaceChildren(text("option","Selecciona un trabajo"));
 $("intel-jobs").firstElementChild.value="";
 for(const job of list){const o=text("option",job.spec.kind+" · "+job.spec.site_id+" · "+job.created.slice(0,16)+" · "+job.state);o.value=job.id;$("intel-jobs").append(o);}
 if(list.some(j=>j.id===selected))$("intel-jobs").value=selected;
}
async function watchIntel(id){
 const generation=++intelGeneration;clearTimeout(intelTimer);
 if(!id){intelJob=null;$("intel-result").replaceChildren();intelStatus("");syncIntelligence();return;}
 let failures=0;
 async function poll(){
  if(generation!==intelGeneration)return;
  try{
   const job=await serverJSON("/api/v1/jobs/"+encodeURIComponent(id));
   if(generation!==intelGeneration)return;failures=0;renderIntel(job);
   if(["queued","running"].includes(job.state))intelTimer=setTimeout(poll,1200);
   else {await refreshIntelJobs();await updateChatBudget();}
  }catch(e){if(generation===intelGeneration){
   failures++;intelStatus(serverError(e)+" · No se pudo consultar el progreso; el trabajo puede seguir activo.");
   if(failures<=5)intelTimer=setTimeout(poll,Math.min(15000,1200*2**failures));
  }}
 }
 await poll();
}
async function submitIntel(kind){
 const provider=$("intel-provider").value||null;
 if($(kind==="report"?"intel-report":"intel-classify").disabled)return;
 const body={kind,site_id:serverCurrent.id,start:analytics.start,end:analytics.end,provider,clusters:kind==="report"&&$("intel-clusters").checked,max_new:kind==="classify"?Number($("intel-max-new").value):120,allow_cloud:kind==="classify"&&provider==="openai"&&$("intel-cloud").checked,max_cost_nanos:kind==="classify"&&provider==="openai"?Math.round(Number($("intel-budget").value)*1e9):null};
 intelPending=true;$("intel-cloud").checked=false;syncIntelligence();
 try{const response=await serverJSON("/api/v1/jobs",{method:"POST",headers:{"Content-Type":"application/json","X-MWA-Request":"analysis"},body:JSON.stringify(body)});await refreshIntelJobs();$("intel-jobs").value=response.id;await watchIntel(response.id);}
 catch(e){intelStatus(serverError(e));}finally{intelPending=false;syncIntelligence();}
}
$("intel-provider").addEventListener("change",()=>{
 const provider=$("intel-provider").value;
 if(provider&&provider!==activeAiProvider){chooseAiProvider(provider);return;}
 $("intel-cloud").checked=false;syncIntelligence();
});
$("intel-cloud").addEventListener("change",syncIntelligence);
$("intel-report").addEventListener("click",()=>submitIntel("report"));
$("intel-classify").addEventListener("click",()=>submitIntel("classify"));
$("intel-jobs").addEventListener("change",()=>watchIntel($("intel-jobs").value));
$("intel-refresh").addEventListener("click",async()=>{try{await refreshIntelJobs();await watchIntel($("intel-jobs").value);}catch(e){intelStatus(serverError(e));}});
$("intel-cancel").addEventListener("click",async()=>{if(!intelJob)return;const id=intelJob.id;try{await serverJSON("/api/v1/jobs/"+encodeURIComponent(id)+"/cancel",{method:"POST",headers:{"X-MWA-Request":"analysis"}});if(id===$("intel-jobs").value)await watchIntel(id);}catch(e){intelStatus(serverError(e));}});
$("intel-download").addEventListener("click",()=>{if(intelJob?.result)download("analysis-"+intelJob.id+".json",JSON.stringify(intelJob,null,2),"application/json");});
const chatNavigation=showAnalysis;
showAnalysis=function(name){chatNavigation(name);$("analysis-intelligence").hidden=name!=="intelligence";syncIntelligence();};
async function initializeIntelligence(){
 try{
  intelConfig=await serverJSON("/api/v1/analysis/config");
  $("intel-taxonomy").textContent=intelConfig.enabled?"Taxonomía "+intelConfig.taxonomy:"Inteligencia comercial no configurada";
  if(intelConfig.enabled){
   await getServerProfiles();
   await refreshIntelJobs();
  }
 }catch(e){intelStatus(serverError(e));}
 syncIntelligence();
}
initializeIntelligence();

function fillReview(){
 const select=$("intel-review-term"),categories=$("intel-review-labels");
 select.replaceChildren();categories.replaceChildren();$("intel-review-status").textContent="";
 for(const term of intelJob?.result?.terms||[]){
  if(!term.current)continue;
  const o=text("option",term.query);o.value=term.query;select.append(o);
 }
 for(const category of intelConfig?.categories||[]){
  const o=text("option",category.dimension+" · "+category.label);o.value=category.id;categories.append(o);
 }
 applyReviewSelection();
}
function applyReviewSelection(){
 const term=intelJob?.result?.terms?.find(t=>t.query===$("intel-review-term").value);
 for(const option of $("intel-review-labels").options)option.selected=!!term?.labels.includes(option.value);
}
$("intel-review-term").addEventListener("change",applyReviewSelection);
async function saveReview(reset){
 if($("intel-review").hidden||!intelJob||!$("intel-review-term").value)return;
 const spec=intelJob.spec;
 const body={site_id:spec.site_id,start:spec.start,end:spec.end,term:$("intel-review-term").value,revision:spec.taxonomy_revision,labels:reset?null:[...$("intel-review-labels").selectedOptions].map(o=>o.value)};
 try{
  await serverJSON("/api/v1/analysis/review",{method:"POST",headers:{"Content-Type":"application/json","X-MWA-Request":"analysis"},body:JSON.stringify(body)});
  $("intel-review-status").textContent="Revisión guardada. Genera un informe nuevo para ver las métricas actualizadas.";
 }catch(e){$("intel-review-status").textContent=serverError(e);}
}
$("intel-review-save").addEventListener("click",()=>saveReview(false));
$("intel-review-reset").addEventListener("click",()=>saveReview(true));
