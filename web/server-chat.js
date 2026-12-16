/* Server-only chat identity, period selection and bounded browser persistence.
 * Shared offline viewer and its generated artifact remain unchanged.
 */
// The chat HTML is also embedded in the portable viewer. Install the
// server-only controls here to leave the shared template and build unchanged.
const contextControls=text("div",null,"chat-context-controls");
const contextLabel=text("label",null,"chat-checkbox");
contextLabel.title="No enviar preguntas anteriores al modelo en la siguiente consulta";
const independentInput=document.createElement("input");
independentInput.type="checkbox";independentInput.id="chat-independent";
contextLabel.append(independentInput,document.createTextNode(" Consulta independiente"));
const contextStatus=text("span",null,"muted");
contextStatus.id="chat-context-status";contextStatus.setAttribute("role","status");
const compositionalLabel=text("label",null,"chat-checkbox");
compositionalLabel.hidden=true;
const compositionalInput=document.createElement("input");
compositionalInput.type="checkbox";compositionalInput.id="chat-compositional";
compositionalLabel.append(compositionalInput,document.createTextNode(" Motor composicional (experimental, independiente)"));
const previousLabel=text("label",null,"chat-checkbox");
previousLabel.hidden=true;
const previousInput=document.createElement("input");
previousInput.type="checkbox";previousInput.id="chat-compositional-previous";
previousLabel.append(previousInput,document.createTextNode(" Autorizar también el intervalo anterior de igual duración"));
function serverChatCompositional(){
 return compositionalInput.checked&&serverProfiles.some(p=>p.provider===$("chat-provider").value&&p.compositional===true);
}
contextControls.append(contextLabel,contextStatus,compositionalLabel,previousLabel);
$("chat-message").before(contextControls);

const SERVER_CHAT_TAG="server-chat-v2";
let serverChatSiteKey=null,serverChatSlot=1;
function serverChatKeyParts(key){
 try{
  const v=JSON.parse(key);
  if(Array.isArray(v)&&v.length===5&&v[0]===SERVER_CHAT_TAG&&
     typeof v[1]==="string"&&typeof v[2]==="string"&&
     (v[3]===null||typeof v[3]==="string")&&integer(v[4],1,CHAT_SCOPES))return v;
 }catch{}
 return null;
}
function serverChatValidDates(start,end){
 return dateOK(start)&&dateOK(end)&&start<=end;
}
function serverChatStamp(result){
 const d=result?._chat_dates;
 return d&&serverChatValidDates(d.start,d.end)?{start:d.start,end:d.end}:null;
}
// A failed turn is a boundary, not just an omitted question: earlier
// topics must not leak back into the next request.
function serverChatUsable(result){
 if(!result||result._diagnostic_reply===true||result._context_usable===false)return false;
 if(result.execution_mode==="compositional")return result.termination==="completed";
 if(result.termination&&result.termination!=="completed")return false;
 if(result.plan?.operation==="unsupported")return false;
 if(Array.isArray(result.blocks)){
  const values=result.blocks.filter(b=>b?.type==="result"||b?.type==="evidence").map(b=>b.value).filter(Boolean);
  return values.some(v=>v.kind!=="schema"&&v.analysis_available!==false&&(!Array.isArray(v.rows)||v.rows.length>0));
 }
 const d=result.data;
 if(!d)return result._context_usable===true;
 if(Array.isArray(d.items))return d.items.length>0;
 if(Array.isArray(d.documents))return d.documents.length>0;
 return true;
}
function serverChatNewTopic(question){
 // Explicit topic changes only. Do not guess whether a short question
 // depends on a previous valid answer.
 return /^(?:otra cosa|cambiando de tema|cambio de tema|nueva pregunta|pregunta independiente|new topic|new question|changing the subject)\b/i.test(question.trim());
}
// Diagnostic questions refer to a visible turn, not an analytical history.
let serverChatTransportFailure=null;
function serverChatIsFailureQuestion(question){
 const q=question.normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().trim();
 return /^(?:¿\s*)?(?:por que (?:has fallado|fallaste|ha fallado|no has respondido|no encontraste (?:nada|resultados)|no has encontrado (?:nada|resultados))|que (?:ha fallado|fallo|ha pasado|salio mal)|why did (?:you|it|the query) fail|what went wrong)\s*\??$/.test(q);
}
function serverChatFailureReply(question,period){
 if(!serverChatIsFailureQuestion(question))return null;
 const previous=chatTurns.filter(t=>!t.result?._diagnostic_reply).at(-1)?.result;
 let message;
 if((serverChatTransportFailure?.scope===chatScopeKey&&serverChatTransportFailure?.epoch===chatEpoch)||previous?._context_end===true){
  message="La última petición no se completó correctamente a través del servidor. No puedo confirmar si llegó a terminar; comprueba el proveedor o el diagnóstico antes de repetirla.";
 }else if(!previous){
  message="No hay una consulta anterior en esta conversación cuyo fallo pueda explicar.";
 }else if(previous.decline_reason==="personal_age"){
  message="No fue un error de ejecución: la pregunta sobre tu edad queda fuera de la analítica web. No se consultaron datos ni se llamó al modelo.";
 }else if(serverChatUsable(previous)){
  message="La consulta anterior devolvió resultados. "+(previous.tools?.some(t=>t.error)?"Se registraron incidencias durante el análisis, pero no un fallo final.":"No hay un fallo registrado en ese turno.")+" Eso no garantiza que el resultado responda a toda la intención de tu pregunta. Indica qué parte no coincide con lo que esperabas.";
 }else{
  const values=Array.isArray(previous.blocks)?previous.blocks.filter(b=>b?.type==="evidence"||b?.type==="result").map(b=>b.value).filter(Boolean):[];
  const empty=values.find(v=>Array.isArray(v.rows)&&v.rows.length===0)||
   (Array.isArray(previous.data?.items)&&previous.data.items.length===0?previous.data:null);
  const failed=Array.isArray(previous.tools)?previous.tools.findLast(t=>t?.error):null;
  const detail=failed?chatFailureLabel(failed.error):"",subtype=failed?providerReasonLabel(failed.provider_reason):"";
  if(previous.termination&&previous.termination!=="completed"){
   const reason=Object.hasOwn(CHAT_TERMINATION_LABELS,previous.termination)?CHAT_TERMINATION_LABELS[previous.termination]:"El análisis quedó incompleto.";
   message=reason+(detail?" "+detail:"")+(subtype?" "+subtype:"")+" No se ha comprobado que los datos solicitados estén ausentes.";
  }else if(empty){
   message="La herramienta se ejecutó correctamente, pero no devolvió filas para los filtros utilizados. Eso no significa que no existan páginas relacionadas.";
   if(["exact_page","exact_query","exact_page_and_query"].includes(empty.match_mode)||previous.plan?.page||previous.plan?.query){
    message+=" Se aplicó una coincidencia exacta de página o consulta, no una búsqueda temática. Prueba «¿Qué páginas están relacionadas con el tema?» sustituyendo tema por tu término.";
   }else if(previous.tools?.some(t=>t.tool==="metrics")){
    message+=" Se consultaron métricas; no puedo asegurar que la herramienta elegida fuera la apropiada para tu intención.";
   }
  }else if(previous.plan?.operation==="unsupported"){
   message="El modelo clasificó la petición como no compatible con las operaciones disponibles. Eso no demuestra que sea imposible responderla.";
  }else{
   message="La consulta anterior no aportó datos reutilizables. No dispongo de un motivo más específico en el resultado guardado.";
  }
 }
 return {answer:message,plan:null,data:null,provider:"local",model:"Diagnóstico determinista",
  cached:false,cost_nanos:0,inference_attempts:0,_diagnostic_reply:true,_context_usable:false,
  _chat_dates:period};
}
function serverChatContextTurns(turns){
 const eligible=[];
 for(const turn of turns){
  const r=turn.result;
  if(r?._diagnostic_reply===true)continue;
  if(r?._context_start===true)eligible.length=0;
  if(r?.execution_mode==="compositional"){eligible.length=0;continue;}
  if(serverChatUsable(r))eligible.push(turn);
  else eligible.length=0;
  if(r?._context_end===true)eligible.length=0;
 }
 return eligible.slice(-(CHAT_TURNS-1));
}
function serverChatSummary(result){
 const markdown=Array.isArray(result.blocks)?result.blocks.filter(b=>b?.type==="markdown"&&typeof b.content==="string")
  .map(b=>b.content).join("\n\n"):"";
 const answer=String(result.answer||markdown||"Resultado extenso.").slice(0,1000);
 return {answer,plan:compactChatPlan(result.plan),provider:String(result.provider||"").slice(0,100),
  model:String(result.model||"").slice(0,100),_chat_dates:serverChatStamp(result),
  termination:result.termination,_context_usable:serverChatUsable(result),_diagnostic_reply:result._diagnostic_reply===true,
  inference_attempts:result.inference_attempts,execution_mode:result.execution_mode,
  decline_reason:result.decline_reason==="personal_age"?"personal_age":undefined,
  _context_start:result._context_start===true,_context_end:result._context_end===true,
  warnings:["Resultado extenso: se conserva el resumen, no los datos de respaldo."]};
}
function serverChatSaveMemory(){
 // Preserve conversation identities and questions under the existing storage
 // budget, compacting old result details instead of evicting whole chats.
 for(const [key,entry] of Object.entries(chatMemory).sort((a,b)=>a[1].updated-b[1].updated)){
  if(chatBytes(chatMemory)<=CHAT_STORAGE_BYTES)break;
  if(!Array.isArray(entry.turns))continue;
  const turns=entry.turns.slice();
  for(let i=0;i<turns.length&&chatBytes(chatMemory)>CHAT_STORAGE_BYTES;i++){
   turns[i]={question:turns[i].question,result:serverChatSummary(turns[i].result)};
   chatMemory[key]={...entry,turns:turns.slice()};
  }
 }
 if(!chatRemember)return;
 try{
  if(chatBytes(chatMemory)>CHAT_STORAGE_BYTES)throw Error("Chat storage limit");
  localStorage.setItem(CHAT_STORE,JSON.stringify(chatMemory));chatStorageOK=true;
 }catch{chatStorageOK=false;}
}
function serverChatMigrate(){
 // The old key included the date interval and crawl snapshot. Preserve all
 // valid stored server conversations (at most eight) as independent chats.
 const entries=Object.entries(chatMemory).filter(([k,v])=>k.length<=20000&&v&&chatStoredTurns(v.turns).length)
  .sort((a,b)=>(Number(b[1].updated)||0)-(Number(a[1].updated)||0));
 const next={};
 for(const [key,entry] of entries){
  if(Object.keys(next).length>=CHAT_SCOPES)break;
  if(serverChatKeyParts(key))next[key]={updated:Number(entry.updated)||0,turns:chatStoredTurns(entry.turns)};
 }
 for(const [key,entry] of entries){
  if(Object.keys(next).length>=CHAT_SCOPES)break;
  let p;try{p=JSON.parse(key);}catch{continue;}
  if(!Array.isArray(p)||p.length!==7||p[0]!=="server"||typeof p[1]!=="string"||
     typeof p[2]!=="string"||(p[4]!==null&&typeof p[4]!=="string"))continue;
  const prefix=[SERVER_CHAT_TAG,p[1],p[2],p[4]];
  let slot=1;while(slot<=CHAT_SCOPES&&Object.hasOwn(next,JSON.stringify([...prefix,slot])))slot++;
  if(slot>CHAT_SCOPES)continue;
  const d=serverChatValidDates(p[5],p[6])?{start:p[5],end:p[6]}:null;
  next[JSON.stringify([...prefix,slot])]={updated:Number(entry.updated)||0,
   turns:chatStoredTurns(entry.turns).map(t=>({question:t.question,result:{...t.result,_chat_dates:d}}))};
 }
 chatMemory=next;
 serverChatSaveMemory();
}
serverChatMigrate();

function serverChatEntries(siteKey=serverChatSiteKey){
 return Object.entries(chatMemory).map(([key,value])=>({key,value,parts:serverChatKeyParts(key)}))
  .filter(e=>e.parts&&JSON.stringify(e.parts.slice(0,4))===siteKey&&chatStoredTurns(e.value.turns).length)
  .sort((a,b)=>a.parts[4]-b.parts[4]);
}
function serverChatScope(){
 if(!serverCurrent||!graph)return null;
 const prefix=[SERVER_CHAT_TAG,serverCurrent.id,graph.site,serverCurrent.property??null];
 const key=JSON.stringify(prefix);
 if(key!==serverChatSiteKey){
  serverChatSiteKey=key;
  const newest=serverChatEntries(key).sort((a,b)=>b.value.updated-a.value.updated)[0];
  serverChatSlot=newest?.parts[4]??1;
 }
 return [...prefix,serverChatSlot];
}
function serverChatPeriod(){
 if(!serverCurrent)return null;
 if(!serverCurrent.has_analytics){
  const today=new Date().toISOString().slice(0,10);return {start:today,end:today};
 }
 const start=$("start").value,end=$("end").value;
 return serverChatValidDates(start,end)?{start,end}:null;
}
function serverChatLabel(){
 if(!serverCurrent)return "Selecciona una web.";
 if(!serverCurrent.has_analytics)return serverCurrent.label+" · Solo estructura";
 const start=$("start").value,end=$("end").value;
 if(!dateOK(start)||!dateOK(end)||start>end)return serverCurrent.label+" · Selecciona fechas válidas";
 return serverCurrent.label+" · "+start+" / "+end+
  (analytics?.start!==start||analytics?.end!==end?" · Fechas del chat (visor sin aplicar)":"");
}
const serverChatSelect=text("select");
serverChatSelect.id="chat-conversation";
serverChatSelect.setAttribute("aria-label","Conversación guardada");
serverChatSelect.title="Cambiar conversación sin cambiar las fechas";
$("chat-clear").before(serverChatSelect);
$("chat-clear").title="Nueva conversación (conserva las anteriores)";
const serverChatDelete=text("button","Borrar conversación actual","danger-action");
serverChatDelete.id="chat-delete";
serverChatDelete.type="button";
$("chat-clear-all").before(serverChatDelete);
function serverChatControls(){
 const entries=serverChatEntries();
 const occupied=new Map(entries.map(e=>[e.parts[4],e.value.turns]));
 if(!occupied.has(serverChatSlot))occupied.set(serverChatSlot,[]);
 const options=[...occupied].sort((a,b)=>a[0]-b[0]).map(([slot,turns])=>{
  const label=turns.length?turns[0].question.replace(/\s+/g," ").slice(0,42):"Nueva conversación";
  return Object.assign(text("option","Chat "+slot+" · "+label),{value:String(slot)});
 });
 serverChatSelect.replaceChildren(...options);serverChatSelect.value=String(serverChatSlot);
 const blocked=chatBusy||serverBusy||!chatScopeKey;
 const available=serverProfiles.some(p=>p.provider===$("chat-provider").value&&p.compositional===true);
 compositionalLabel.hidden=!available;
 if(!available)compositionalInput.checked=false;
 compositionalInput.disabled=blocked;
 const enabled=serverChatCompositional();
 previousLabel.hidden=!enabled;
 previousInput.disabled=blocked||!enabled;
 if(!enabled)previousInput.checked=false;
 $("chat-advanced").disabled=enabled;
 $("chat-independent").disabled=blocked||enabled;
 if(enabled)$("chat-cloud-text").textContent="Autorizar solo la pregunta y fechas a OpenAI";
 serverChatSelect.disabled=blocked;
 $("chat-clear").disabled=blocked;
 serverChatDelete.disabled=blocked||!chatTurns.length;
 $("chat-clear-all").disabled=chatBusy;
}
const sharedHistoryStatus=chatHistoryStatus;
chatHistoryStatus=function(){
 sharedHistoryStatus();serverChatControls();
 const count=chatContext().length;
 $("chat-context-status").textContent=count?
  "Contexto activo: "+count+" pregunta"+(count===1?"":"s")+".":"La siguiente consulta empezará sin contexto.";
};
$("chat-independent").addEventListener("change",chatHistoryStatus);
compositionalInput.addEventListener("change",syncChat);
persistChat=function(){
 if(!chatScopeKey)return;
 if(chatTurns.length)chatMemory[chatScopeKey]={updated:Date.now(),turns:chatTurns.slice()};
 else delete chatMemory[chatScopeKey];
 serverChatSaveMemory();chatHistoryStatus();
};
chatContext=function(){
 if(serverChatCompositional()||$("chat-independent").checked||serverChatNewTopic($("chat-question").value))return [];
 return pruneChatPlans(serverChatContextTurns(chatTurns).map(t=>{
  const turn={question:t.question,plan:compactChatPlan(t.result.plan)};
  const dates=serverChatStamp(t.result);
  return dates?{...turn,...dates}:turn;
 }));
};
const sharedRenderChatTurn=renderChatTurn;
renderChatTurn=function(question,result){
 sharedRenderChatTurn(question,result);
 const d=serverChatStamp(result);
 if(result._context_start===true)$("chat-results").lastElementChild?.querySelector(".chat-user")?.prepend(
  text("small","Consulta independiente","muted chat-turn-period"));
 if(d)$("chat-results").lastElementChild?.querySelector(".chat-user")?.prepend(
  text("small",d.start+" / "+d.end,"muted chat-turn-period"));
};
function serverChatChoose(slot){
 if(chatBusy||serverBusy||!chatScopeKey)return;
 if(!integer(slot,1,CHAT_SCOPES))return;
 serverChatSlot=slot;syncChat();
}
serverChatSelect.addEventListener("change",()=>serverChatChoose(Number(serverChatSelect.value)));
// The original shared handlers clear one date-keyed scope. Intercept only
// these two server controls; the standalone viewer keeps its old behavior.
$("chat-clear").addEventListener("click",event=>{
 event.stopImmediatePropagation();
 if(chatBusy||serverBusy||!chatScopeKey)return;
 if(!chatTurns.length){chatNotice("Ya estás en una conversación nueva.");return;}
 if(Object.keys(chatMemory).length>=CHAT_SCOPES){
  chatNotice("Hay ocho conversaciones guardadas. Borra una antes de crear otra.");return;
 }
 const used=new Set(serverChatEntries().map(e=>e.parts[4]));
 let slot=1;while(used.has(slot))slot++;
 serverChatChoose(slot);
},true);
serverChatDelete.addEventListener("click",()=>{
 if(chatBusy||serverBusy||!chatScopeKey)return;
 chatEpoch++;chatTurns=[];chatPending=null;$("chat-question").value="";
 persistChat();drawChat();syncChat();chatNotice("Conversación eliminada.");
});
$("chat-clear-all").addEventListener("click",event=>{
 event.stopImmediatePropagation();if(chatBusy)return;
 chatEpoch++;chatMemory={};chatTurns=[];chatPending=null;serverChatSlot=1;
 $("chat-question").value="";
 try{localStorage.removeItem(CHAT_STORE);}catch{chatStorageOK=false;}
 chatScopeKey=null;syncChat();drawChat();chatNotice("Historiales locales eliminados.");
},true);
for(const id of ["start","end"]){
 $(id).addEventListener("input",syncChat);
 $(id).addEventListener("change",syncChat);
}
$("date-start").addEventListener("click",syncChat);
