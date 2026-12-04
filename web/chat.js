/* Shared browser-owned conversation; no raw HTML or remote Markdown assets. */
const CHAT_TURNS=5,CHAT_SCOPES=8,CHAT_STORAGE_BYTES=900000,CHAT_ENTRY_BYTES=110000,CHAT_STORE="mwa-chat-v1",CHAT_PREF="mwa-chat-remember-v1";
const chatIsServer=!!$("server-site"),chatEncoder=new TextEncoder();
let chatBusy=false,chatEpoch=0,chatCounter=0,chatScopeKey=null,chatTurns=[],chatPending=null,chatMemory={},chatRemember=true,chatStorageOK=true;
try{chatRemember=localStorage.getItem(CHAT_PREF)!=="false";if(chatRemember){const raw=localStorage.getItem(CHAT_STORE);if(raw&&raw.length<=CHAT_STORAGE_BYTES){const parsed=JSON.parse(raw);if(parsed&&typeof parsed==="object"&&!Array.isArray(parsed))chatMemory=parsed;}}}catch{chatStorageOK=false;}
$("chat-remember").checked=chatRemember;
function chatBytes(value){return chatEncoder.encode(JSON.stringify(value)).length;}
function chatQuestionOK(q){return typeof q==="string"&&q.trim().length>0&&q.length<=1500&&!/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(q);}
function chatPlanOK(p){return p&&typeof p==="object"&&["metrics","compare_previous","graph_overview","search_content","unsupported"].includes(p.operation)&&["page","query","day","total"].includes(p.group)&&["clicks","impressions","ctr","position"].includes(p.sort)&&integer(p.limit,1,50)&&[p.page,p.query].every(v=>v===null||typeof v==="string"&&v.length>0&&v.length<=1024&&!/[\x00-\x1f]/.test(v));}
function compactChatPlan(p){return chatPlanOK(p)?{operation:p.operation,group:p.group,sort:p.sort,page:p.page,query:p.query,limit:p.limit}:null;}
function chatStoredTurns(value){return Array.isArray(value)?value.filter(t=>t&&chatQuestionOK(t.question)&&t.result&&typeof t.result.answer==="string"&&t.result.answer.length<=12000).slice(-CHAT_TURNS):[];}
function chatHistoryStatus(){$("chat-history-status").textContent=chatTurns.length*2+"/10 mensajes · "+(chatRemember&&chatStorageOK?"historial local":"solo en esta sesión");}
function persistChat(){
 if(!chatScopeKey)return;
 if(chatTurns.length)chatMemory[chatScopeKey]={updated:Date.now(),turns:chatTurns};else delete chatMemory[chatScopeKey];
 const entries=Object.entries(chatMemory).filter(([k,v])=>k.length<=20000&&v&&Array.isArray(v.turns)&&chatStoredTurns(v.turns).length).sort((a,b)=>(Number(b[1].updated)||0)-(Number(a[1].updated)||0)).slice(0,CHAT_SCOPES);
 chatMemory=Object.fromEntries(entries);while(Object.keys(chatMemory).length&&chatBytes(chatMemory)>CHAT_STORAGE_BYTES){const oldest=Object.keys(chatMemory).pop();delete chatMemory[oldest];}
 if(chatRemember)try{localStorage.setItem(CHAT_STORE,JSON.stringify(chatMemory));chatStorageOK=true;}catch{chatStorageOK=false;}
 chatHistoryStatus();
}
function pruneChatPlans(history){
 const questions=[];for(const turn of history){questions.push(turn.question);if(turn.plan&&[turn.plan.page,turn.plan.query].some(v=>v!==null&&!questions.some(q=>q.includes(v))))turn.plan=null;}return history;
}
function chatContext(){return pruneChatPlans(chatTurns.slice(-(CHAT_TURNS-1)).map(t=>({question:t.question,plan:compactChatPlan(t.result.plan)})));}
function chatMarkdown(value){
 const root=text("div",null,"chat-markdown");const lines=String(value??"").split(/\r?\n/);let code=null,list=null;
 // Render only an intentionally small Markdown subset via text nodes.
 function inline(target,line){const re=/(\x60[^\x60\n]+\x60|\*\*[^*\n]+\*\*|\*[^*\n]+\*)/g;let cursor=0;for(const m of line.matchAll(re)){target.append(document.createTextNode(line.slice(cursor,m.index)));const token=m[0],tag=token.startsWith("\x60")?"code":token.startsWith("**")?"strong":"em",width=tag==="strong"?2:1;target.append(text(tag,token.slice(width,-width)));cursor=m.index+token.length;}target.append(document.createTextNode(line.slice(cursor)));}
 for(const line of lines){if(/^\x60{3}/.test(line)){if(code){code=null;}else{const pre=text("pre");code=text("code");pre.append(code);root.append(pre);}list=null;continue;}if(code){code.append(document.createTextNode(line+"\n"));continue;}
  const bullet=line.match(/^\s*(?:[-*]|\d+\.)\s+(.*)$/);if(bullet){const tag=/^\s*\d/.test(line)?"ol":"ul";if(!list||list.localName!==tag){list=text(tag);root.append(list);}const li=text("li");inline(li,bullet[1]);list.append(li);continue;}list=null;if(!line.trim())continue;const heading=line.match(/^#{1,6}\s+(.*)$/),node=text(heading?"h3":"p");inline(node,heading?heading[1]:line);root.append(node);}
 return root;
}
function chatDetails(label,content){const d=text("details",null,"chat-detail");d.append(text("summary",label),content);return d;}
function renderChatTurn(question,result){
 const turn=text("article",null,"chat-turn"),user=text("div",null,"chat-user"),assistant=text("div",null,"chat-assistant");user.append(chatMarkdown(question));assistant.append(chatMarkdown(result.answer));turn.append(user,assistant);$("chat-results").append(turn);
 const data=result.data;
 if(Array.isArray(data?.items)){const id="chat-table-"+(++chatCounter),target=text("div",null,"analysis-table");target.id=id;assistant.append(target);
  const isQuery=data.group==="query";table(id,[...(isQuery?["Consulta","Longitud"]:["Grupo o página"]),"Clics","Impr.","CTR","Posición"],data.items.map(row=>[row.key,...(isQuery?[queryWordCount(String(row.key))]:[]),...metricCells(row)]));
 }else if(data?.current&&data?.previous){const id="chat-table-"+(++chatCounter),target=text("div",null,"analysis-table");target.id=id;assistant.append(target);table(id,["Periodo","Clics","Impr.","CTR","Posición"],[data.previous,data.current].map(row=>[row.start+" / "+row.end,...metricCells(row)]));assistant.append(text("p",data.comparable_coverage?"Cobertura comparable.":"Cobertura no comparable; diferencias omitidas.","muted"));if(data.comparable_coverage&&data.delta)assistant.append(chatDetails("Diferencias",text("pre",JSON.stringify(data.delta,null,2))));}
 else if(Array.isArray(data?.documents)){for(const item of data.documents){const block=text("div",null,"notice");block.append(text("strong",item.url),text("p",item.excerpt),text("small",item.fetched_at+" · SHA-256 "+item.content_hash+(item.truncated?" · Texto truncado":"")));assistant.append(block);}if(!data.documents.length)assistant.append(text("p","No hay coincidencias.","muted"));}
 else if(data?.coverage&&Number.isFinite(data.pages))assistant.append(metricGrid([["Páginas",fmt(data.pages)],["Enlaces",fmt(data.links)],["Errores",fmt(data.error_pages)],["Observadas",fmt(data.coverage.observed)]]));
 else if(data)assistant.append(chatDetails("Datos",text("pre",JSON.stringify(data,null,2))));
 const chips=text("div",null,"chat-chips"),metadata=text("div");metadata.append(text("p",[result.provider,result.model,result.cached?"Caché del plan":result.cost_nanos===null?"Coste desconocido":Number.isFinite(result.cost_nanos)?"Coste API estimado $"+(result.cost_nanos/1e9).toFixed(6):null].filter(Boolean).join(" · ")));
 if(Array.isArray(data?.coverage))metadata.append(text("p",data.coverage.length+"/"+data.requested_days+" días recogidos"+(data.has_next?" · Resultados limitados":"")));
 if(result.usage)metadata.append(text("pre",JSON.stringify(result.usage,null,2)));
 chips.append(chatDetails(result.cached?"Caché":"Detalles",metadata));
 if(result.plan)chips.append(chatDetails("Plan",text("pre",JSON.stringify(result.plan,null,2))));
 if(Array.isArray(result.warnings)&&result.warnings.length){const notes=text("div");for(const w of result.warnings)notes.append(text("p",w));chips.append(chatDetails("Avisos ("+result.warnings.length+")",notes));}
 assistant.append(chips);
}
function scrollChat(){const sc=$("chat-scroll");sc.scrollTop=sc.scrollHeight;}
function drawChat(){const root=$("chat-results");root.replaceChildren();for(const t of chatTurns){try{renderChatTurn(t.question,t.result);}catch{root.append(text("p","No se pudo recuperar una respuesta local.","muted"));}}
 if(chatPending){const pending=text("article",null,"chat-turn"),q=text("div",null,"chat-user");q.append(chatMarkdown(chatPending));pending.append(q,text("p","Analizando…","chat-thinking"));root.append(pending);}
 $("chat-empty").hidden=!!(chatTurns.length||chatPending);$("chat-examples").hidden=!chatTurns.length;scrollChat();
}
function chatNotice(value){$("chat-message").textContent=value;$("chat-message").hidden=!value;}
function syncChat(){
 const scope=chatAdapter.scope(),key=scope?JSON.stringify(scope):null;
 if(key!==chatScopeKey){chatEpoch++;chatScopeKey=key;chatPending=null;chatTurns=chatStoredTurns(key?chatMemory[key]?.turns:null);$("chat-cloud").checked=false;$("chat-question").value="";chatNotice("");drawChat();}
 $("chat-scope").textContent=chatAdapter.label();const cloud=$("chat-provider").value==="openai";
 $("chat-cloud-label").hidden=!cloud;
 $("chat-send").disabled=chatBusy||!scope||!chatAdapter.ready()||!$("chat-provider").value||!chatQuestionOK($("chat-question").value)||(cloud&&!$("chat-cloud").checked);
 chatHistoryStatus();
}
function offlineChat(question,history){
 const q=question.toLowerCase(),previous=history.at(-1)?.plan;
 const sort=/clic|click/.test(q)?"clicks":/ctr/.test(q)?"ctr":/posici|position/.test(q)?"position":/impre/.test(q)?"impressions":previous?.sort||"impressions";
 const group=/consulta|query|t[eé]rmino/.test(q)?"query":/p[aá]gina|page/.test(q)?"page":/evoluci|diari|daily/.test(q)?"day":/total|resumen/.test(q)?"total":previous?.group||"total";
 const plan={operation:"metrics",group,sort,page:null,query:null,limit:10};
 const result={answer:"",data:null,plan,provider:"local",model:"Reglas deterministas",cached:false,cost_nanos:0,warnings:[]};
 if(/grafo|estructura|enlaces|graph/.test(q)){plan.operation="graph_overview";result.answer="**Resumen del sitio**";result.data={coverage:graph.coverage,pages:graph.nodes.length,links:graph.edges.length,error_pages:graph.nodes.filter(bad).length};return result;}
 if(!/consulta|query|t[eé]rmino|p[aá]gina|page|evoluci|diari|daily|total|resumen|ranking|clic|click|ctr|posici|position|impre|ordena|sort/.test(q)||/https?:|compar|anterior|previous|filtra|filter/.test(q)){plan.operation="unsupported";result.answer="El HTML autónomo no ejecuta modelos de IA. Utiliza las preguntas frecuentes o abre el servidor para consultas de lenguaje natural.";return result;}
 if(!analystData){result.answer="Carga el SQLite de Search Console para consultar métricas.";return result;}
 let map=group==="query"?analystData.terms:group==="page"?analystData.allPages:null;
 if(!map){map=new Map();for(const [day,,,c,i,p] of analystData.records)add(map,group==="day"?day:"Total",c,i,p);}
 let rows=[...map].map(([key,v])=>({key,...finalize(v)}));if(group==="day")rows.sort((a,b)=>a.key.localeCompare(b.key));else rows.sort((a,b)=>compareMetric(a,b,sort,sort==="position")||a.key.localeCompare(b.key));
 result.data={group,items:rows.slice(0,group==="day"?500:10),coverage:analytics.coverage,requested_days:analytics.days,has_next:rows.length>(group==="day"?500:10)};result.answer=rows.length?"**Resultados del intervalo seleccionado** · "+metricLabels[sort]+".":"No hay filas visibles para esta consulta.";result.warnings=["Consulta local por reglas, sin modelo de IA ni filtros de texto libre. Filas visibles de Search Console; los días ausentes no son ceros."];return result;
}
let chatAdapter={scope:()=>graph?["offline",graph.site,graph.crawl_id,analytics?.property??null,analytics?.start??null,analytics?.end??null]:null,label:()=>graph?graph.site+" · "+(analytics?analytics.start+" / "+analytics.end:"Solo estructura"):"Carga un grafo.",ready:()=>!!graph,request:async(q,h)=>offlineChat(q,h),after:async()=>{}};
if(!chatIsServer){const opt=text("option","Local · sin IA");opt.value="offline";$("chat-provider").replaceChildren(opt);$("chat-budget").textContent="Sin llamadas a modelos";$("chat-mode-note").textContent="Modo autónomo: consultas locales predefinidas, sin modelo de IA.";}
const chatPrompts=["¿Cuáles son las consultas con más clics?","¿Qué páginas tienen más impresiones?","Muestra la evolución diaria","Resume la estructura del grafo"];
for(const id of ["chat-starters","chat-more-starters"]){for(const prompt of chatPrompts){const b=text("button",prompt);b.type="button";b.addEventListener("click",()=>{$("chat-question").value=prompt;$("chat-question").focus();syncChat();});$(id).append(b);}}
$("chat-provider").addEventListener("change",()=>{$("chat-cloud").checked=false;syncChat();});$("chat-cloud").addEventListener("change",syncChat);$("chat-question").addEventListener("input",syncChat);
$("chat-clear").addEventListener("click",()=>{chatEpoch++;chatTurns=[];chatPending=null;$("chat-question").value="";$("chat-cloud").checked=false;chatNotice("");persistChat();drawChat();syncChat();});
$("chat-clear-all").addEventListener("click",()=>{$("chat-clear").click();chatMemory={};try{localStorage.removeItem(CHAT_STORE);}catch{}chatNotice("Historiales locales eliminados.");});
$("chat-remember").addEventListener("change",()=>{chatRemember=$("chat-remember").checked;try{localStorage.setItem(CHAT_PREF,String(chatRemember));if(!chatRemember)localStorage.removeItem(CHAT_STORE);}catch{chatStorageOK=false;}persistChat();syncChat();});
for(const [id,marker] of [["chat-bold","**"],["chat-code","\x60"]])$(id).addEventListener("click",()=>{const t=$("chat-question"),start=t.selectionStart,end=t.selectionEnd;if(t.value.length+2*marker.length>1500)return;t.setRangeText(marker+t.value.slice(start,end)+marker,start,end,"select");t.setSelectionRange(start+marker.length,end+marker.length);t.focus();syncChat();});
$("chat-question").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!$("chat-send").disabled)$("chat-send").click();}});
$("chat-send").addEventListener("click",async()=>{
 if($("chat-send").disabled)return;
 const q=$("chat-question").value.trim(),history=chatContext(),provider=$("chat-provider").value,cloud=$("chat-cloud").checked,epoch=chatEpoch;
 chatBusy=true;chatPending=q;$("chat-question").value="";$("chat-cloud").checked=false;chatNotice("");drawChat();syncChat();
 try{const result=await chatAdapter.request(q,history,provider,cloud);if(epoch===chatEpoch){const saved={...result,plan:compactChatPlan(result.plan)};if(chatBytes(saved)>CHAT_ENTRY_BYTES){saved.data=null;saved.warnings=[...(saved.warnings||[]),"Resultado extenso: datos no conservados en el historial local."];}chatTurns.push({question:q,result:saved});chatTurns=chatTurns.slice(-CHAT_TURNS);chatPending=null;persistChat();drawChat();if(saved.data===null&&result.data){$("chat-results").lastElementChild.remove();renderChatTurn(q,result);scrollChat();}}}
 catch(e){if(epoch===chatEpoch){$("chat-question").value=q;chatPending=null;drawChat();chatNotice(e instanceof Error?e.message:"No se pudo consultar.");}}
 finally{chatBusy=false;syncChat();await chatAdapter.after();}
});
