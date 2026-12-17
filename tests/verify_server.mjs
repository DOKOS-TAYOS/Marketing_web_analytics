// Test the served viewer via real Chromium and the existing CDP approach.
import {spawn} from "node:child_process";
import {readFile,mkdir} from "node:fs/promises";
import {join} from "node:path";
const [browser,url,root]=process.argv.slice(2);
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const profile=join(root,"server-profile");await mkdir(profile);
const chrome=spawn(browser,["--headless","--disable-background-networking","--disable-component-update","--no-first-run","--no-default-browser-check","--remote-debugging-port=0","--user-data-dir="+profile,"--window-size=1440,900","about:blank"],{stdio:"ignore"});
let ws;
try{
 let port;for(let i=0;i<100;i++){try{port=(await readFile(join(profile,"DevToolsActivePort"),"utf8")).split("\n")[0];break;}catch{await sleep(50);}}
 if(!port)throw Error("DevTools unavailable");
 const targets=await (await fetch("http://127.0.0.1:"+port+"/json/list")).json();
 ws=new WebSocket(targets.find(t=>t.type==="page").webSocketDebuggerUrl);
 await new Promise((ok,fail)=>{ws.addEventListener("open",ok,{once:true});ws.addEventListener("error",fail,{once:true});});
 let id=0;const pending=new Map(),errors=[],requests=[];
 ws.addEventListener("message",ev=>{const m=JSON.parse(ev.data);if(m.id){const p=pending.get(m.id);if(p){clearTimeout(p.timer);pending.delete(m.id);if(m.error)p.reject(Error(m.error.message));else p.resolve(m.result);}}else if(m.method==="Runtime.exceptionThrown")errors.push(m.params.exceptionDetails.exception?.description||m.params.exceptionDetails.text);else if(m.method==="Network.responseReceived")requests.push([m.params.response.status,new URL(m.params.response.url).pathname]);else if(m.method==="Network.loadingFailed")errors.push(m.params.errorText);else if(m.method==="Fetch.requestPaused")send("Fetch.continueRequest",{requestId:m.params.requestId}).catch(e=>errors.push(e.message));else if(m.method==="Fetch.authRequired"){const same=new URL(m.params.request.url).origin===new URL(url).origin;send("Fetch.continueWithAuth",{requestId:m.params.requestId,authChallengeResponse:same?{response:"ProvideCredentials",username:"operator",password:"x".repeat(24)}:{response:"CancelAuth"}}).catch(e=>errors.push(e.message));}});
 function send(method,params={}){return new Promise((resolve,reject)=>{const key=++id,timer=setTimeout(()=>{pending.delete(key);reject(Error("CDP timeout "+method));},10000);pending.set(key,{resolve,reject,timer});ws.send(JSON.stringify({id:key,method,params}));});}
 async function evaluate(expression){const r=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value;}
 async function check(expression,message){if(!await evaluate(expression))throw Error(message);}
 async function wait(expression,message){for(let i=0;i<150;i++){if(await evaluate(expression))return;await sleep(50);}throw Error(message+" | "+JSON.stringify({status:await evaluate("document.getElementById('status')?.textContent||document.title"),errors,requests}));}
 await send("Runtime.enable");await send("Network.enable");await send("Page.enable");
 // Synthetic local-only credential, never a real operator secret.
 await send("Fetch.enable",{handleAuthRequests:true,patterns:[{urlPattern:new URL(url).origin+"/*"}]});
 await send("Page.navigate",{url});
 await wait("typeof serverCurrent!=='undefined'&&serverCurrent!==null&&!serverBusy&&analytics!==null","server data not loaded");
 await check("!$('analysis-hierarchical-map').hidden&&$('graph-wrap').hidden&&$('hg-map-summary').textContent.includes('6/6 URL representadas')","hierarchical graph is default");
 await check(`(()=>{
  const n=(id,path)=>({id,url:"https://example.com"+path,title:path});
  const sample={nodes:[n("a","/blog/a"),n("b","/blog/b"),n("c","/services"),n("d","/services/x"),n("e","/technologies")],
   edges:[{source:"a",target:"b",count:2},{source:"b",target:"c",count:1},{source:"a",target:"d",count:3},{source:"d",target:"a",count:1},{source:"e",target:"c",count:1}]};
  const t=hgTree(sample),host=t.root.children[0],blog=t.index.get('path:["example.com","blog"]'),services=t.index.get('path:["example.com","services"]');
  const base=new Set(["root",host.key]),all=hgProject(sample,t,base,new Set(),new Set());
  if(all.pages!==5||all.frontier.length!==3||all.total!==5||all.internal!==1||all.edges.find(e=>e.source===blog.key&&e.target===services.key)?.count!==2)return false;
  const deep=new Set([...base,blog.key,services.key]),open=hgProject(sample,t,deep,new Set(),new Set());
  if(open.pages!==5||open.frontier.length!==5||open.total!==5||open.internal!==0||open.edges.reduce((s,e)=>s+e.occurrences,0)!==8)return false;
  const limited=hgProject(sample,t,base,new Set([blog.key,services.key]),new Set());
  if(limited.pages!==4||limited.total!==4||limited.frontier.length!==2)return false;
  const excluding=hgProject(sample,t,base,new Set(),new Set([blog.key]));
  if(excluding.pages!==3||excluding.total!==1)return false;
  const incident=new Map();for(const e of open.edges)for(const key of [e.source,e.target]){if(!incident.has(key))incident.set(key,[]);incident.get(key).push(e);}
  const focus=hgSelection(t,open,incident,blog.key);
  if(focus.members.size!==2||focus.internal!==1||focus.outgoing!==2||focus.incoming!==1||focus.edges.length!==3)return false;
  const positions=hgLayout(t,open,deep),points=[...positions.points.values()];
  const moved=hgLayout(t,open,deep,new Map([[blog.key,{x:40,y:25}]]));
  for(const g of open.frontier){const a=positions.points.get(g.key),b=moved.points.get(g.key),inBlog=focus.members.has(g.key);
   if(Math.abs(b.x-a.x-(inBlog?40:0))>1e-8||Math.abs(b.y-a.y-(inBlog?25:0))>1e-8)return false;}
  const childKey=[...focus.members][0],childMoved=hgLayout(t,open,deep,new Map([[childKey,{x:500,y:0}]]));
  if(childMoved.halos.find(h=>h.node.key===blog.key).r<=positions.halos.find(h=>h.node.key===blog.key).r)return false;
  if(points.length!==5||positions.halos.length!==2||points.some((a,i)=>points.slice(i+1).some(b=>Math.hypot(a.x-b.x,a.y-b.y)<a.r+b.r)))return false;
  const wide={nodes:Array.from({length:300},(_,i)=>n(String(i),"/wide/p"+i)),edges:[]},w=hgTree(wide),wh=w.root.children[0],wb=wh.children[0];
  const grouped=hgProject(wide,w,new Set(["root",wh.key,wb.key]),new Set(),new Set());
  const largeLayout=hgLayout(w,grouped,new Set(["root",wh.key,wb.key]));
  const largePoints=[...largeLayout.points.values()];
  return grouped.pages===300&&grouped.frontier.length===300&&grouped.frontier.every(g=>!g.node.batch)&&largePoints.length===300&&!largePoints.some((a,i)=>largePoints.slice(i+1).some(b=>Math.hypot(a.x-b.x,a.y-b.y)<a.r+b.r));
 })()`,"hierarchical projection preserves pages, directed links, filters and bounded batches");
 await evaluate("document.querySelector('[data-view=routes]').click();$('viewer-map').click()");
 await check("$('analysis-hierarchical-map').hidden&&!$('graph-wrap').hidden&&$('nodes').querySelectorAll('circle').length===6","page-level route map still available");
 await evaluate("document.querySelector('[data-view=explore]').click();$('viewer-map').click()");
 await check("!$('analysis-hierarchical-map').hidden&&!$('workspace').hidden&&$('graph-wrap').hidden","return to hierarchical map");
 await check(`(()=>{
  const group=clusterSeeds(graph.nodes),again=clusterSeeds(graph.nodes);
  return group.placed.every((a,i)=>group.placed.slice(i+1).every(b=>Math.hypot(a.x-b.x,a.y-b.y)>=a.r+b.r))&&JSON.stringify(group.placed)===JSON.stringify(again.placed);
 })()`,"deterministic separate islands");
 await check(`(async()=>{
  const site={id:"synthetic",property:"sc-domain:example.com"},calls=[];
  const data=await loadServerRecords(site,"2026-01-01","2026-01-03",async path=>{
   const p=new URL(path,location.origin).searchParams,start=p.get("start"),end=p.get("end");
   calls.push([start,end]);
   if(start!==end){const error=Error("synthetic tunnel limit");error.httpStatus=502;throw error;}
   return {property:site.property,start,end,days:1,coverage:[[start,"visible_exhausted",1]],records:[[start,"https://example.com/products","term",1,10,2]]};
  });
  return data.days===3&&data.records.length===3&&data.coverage.length===3&&calls.length===5&&data.records.map(r=>r[0]).join(",")==="2026-01-01,2026-01-02,2026-01-03";
 })()`,"retry read-only date windows without truncating the interval");
 await wait("activeAiProvider==='openai'","independent provider discovery");
 await wait("operatorDiagnosticsAvailable&&!$('diagnostics-toggle').hidden","local operator diagnostic access");
 await check(`(()=>{
  const payload={...analytics,records:analystData.records};
  let freed=0;
  const database={prepare(sql){
   const rows=sql.includes("FROM collection")?payload.coverage:payload.records;
   let index=-1;
   return {bind(){},step(){return ++index<rows.length;},get(){return rows[index];},free(){freed++;}};
  }};
  const serialize=value=>JSON.stringify(value,(_,v)=>v instanceof Map?[...v]:v instanceof Set?[...v]:v);
  const offline=calculate(database,payload.property,payload.start,payload.end);
  const served=ingestServerRecords(payload);
  if(freed!==2||serialize(offline)!==serialize(served))return false;
  const original=payload.records;
  payload.records=[...original,original[0]];
  for(const [run,message] of [[()=>calculate(database,payload.property,payload.start,payload.end),"Observación duplicada."],[()=>ingestServerRecords(payload),"Observación duplicada."]]){
   try{run();return false;}catch(e){if(e.message!==message)return false;}
  }
  if(freed!==4)return false;
  payload.records=original.slice(1);
  for(const [run,message] of [[()=>calculate(database,payload.property,payload.start,payload.end),"Número de observaciones inconsistente."],[()=>ingestServerRecords(payload),"Cobertura inconsistente."]]){
   try{run();return false;}catch(e){if(e.message!==message)return false;}
  }
  return freed===6;
 })()`,"shared aggregation equivalence and validation");
 for(const width of [1440,900,600]){
  await send("Emulation.setDeviceMetricsOverride",{width,height:900,deviceScaleFactor:1,mobile:false});
  await check("(()=>{const controls=['server-site','server-reload','diagnostics-toggle','ai-provider-toggle','theme-toggle'].map(id=>$(id).getBoundingClientRect());const sameRow=innerWidth<700||Math.max(...controls.map(r=>r.top))-Math.min(...controls.map(r=>r.top))<2;return sameRow&&Math.max(...controls.map(r=>r.height))-Math.min(...controls.map(r=>r.height))<2&&controls.every(r=>r.left>=0&&r.right<=innerWidth)&&document.documentElement.scrollWidth<=innerWidth+2})()","aligned responsive header "+width);
 }
 await check(`(()=>{
  renderChatTurn("Synthetic failure", {answer:"Partial",termination:"provider_error",
   tools:[{tool:"inference",error:"invalid_response",provider_reason:"reasoning_only"}],
   _request_id:"a".repeat(32)});
  const turn=$("chat-results").lastElementChild;
  const ok=turn.textContent.includes("Motivo del resultado incompleto")&&turn.textContent.includes("razonamiento sin la salida JSON")&&turn.textContent.includes("a".repeat(32))&&!![...turn.querySelectorAll("button")].find(b=>b.textContent.includes("Ver diagnóstico"));
  turn.remove();return ok;
 })()`,"current-turn safe diagnostic and direct local trace link");
 await check(`(()=>{
  renderChatTurn("Synthetic analysis",{answer:"Comparison",data:{items:[{key:"page",clicks:12,impressions:100,ctr:.12,position:4}]},
   execution_mode:"plan_interpret",inference_attempts:2,termination:"completed"});
  const turn=$("chat-results").lastElementChild;
  const ok=turn.textContent.includes("Planificación e interpretación · 2 inferencias.");
  turn.remove();return ok;
 })()`,"show actual interpretation inference count");
 await check(`(()=>{
  const good={answer:"ok",data:{items:[{key:"page"}]}},failed={answer:"",termination:"no_evidence"};
  const turn=(question,result)=>({question,result});
  const old=turn("Previous topic",good),bad=turn("Failed topic",failed),fresh=turn("New topic",good);
  const names=turns=>serverChatContextTurns(turns).map(t=>t.question).join("|");
  if(names([old,bad])!==""||names([old,bad,fresh])!=="New topic")return false;
  if(names([old,turn("Independent",{...good,_context_start:true}),fresh])!=="Independent|New topic")return false;
  if(names([turn("Transport boundary",{...good,_context_end:true}),fresh])!=="New topic")return false;
  if(names([old,turn("Empty",{answer:"",data:{items:[]}})])!=="")return false;
  if(names([old,turn("Unsupported",{...good,plan:{operation:"unsupported"}})])!=="")return false;
  if(names([old,turn("Partial",{...good,termination:"repair_limit"})])!=="")return false;
  if(names([old,turn("Compacted failure",serverChatSummary(failed))])!=="")return false;
  if(names([turn("Compacted success",serverChatSummary(good))])!=="Compacted success")return false;
  return serverChatNewTopic("Otra cosa, muéstrame enlaces")&&!serverChatNewTopic("¿Y ahora?");
 })()`,"context barriers preserve only the valid suffix, including stored summaries");
 await check(`(async()=>{
  const saved={turns:chatTurns,scope:chatScopeKey,json:serverJSON,q:$("chat-question").value,
   independent:$("chat-independent").checked};
  const calls=[];
  try{
   chatScopeKey=null;
   chatTurns=[{question:"Old topic",result:{answer:"ok",data:{items:[{key:"x"}]}}}];
   serverJSON=async(path,options)=>{if(path!=="/api/v1/chat")throw Error("unexpected request");
    calls.push(JSON.parse(options.body));return {answer:"ok",data:{items:[{key:"y"}]}};};
   $("chat-question").value="Next question";$("chat-independent").checked=true;
   const independent=await chatAdapter.request("Next question",chatContext(),"llama_cpp",false);
   if(calls.length!==1||calls[0].history.length||!independent._context_start||$("chat-independent").checked)return false;
   $("chat-question").value="Otra cosa, enlaces";
   const changed=await chatAdapter.request($("chat-question").value,chatContext(),"llama_cpp",false);
   if(calls.length!==2||calls[1].history.length||!changed._context_start)return false;
   $("chat-question").value="And now?";
   const follow=await chatAdapter.request("And now?",chatContext(),"llama_cpp",false);
   if(calls.length!==3||calls[2].history.length!==1||follow._context_start)return false;
   serverJSON=async()=>{throw Error("synthetic transport");};
   try{await chatAdapter.request("Failure",chatContext(),"llama_cpp",false);return false;}catch{}
   if(chatContext().length||chatTurns.length!==1||!chatTurns[0].result._context_end)return false;
   serverJSON=async(path,options)=>{calls.push(JSON.parse(options.body));return {answer:"ok",data:{items:[{key:"z"}]}};};
   await chatAdapter.request("Different question",chatContext(),"llama_cpp",false);
   return calls.length===4&&calls[3].history.length===0;
  }finally{chatTurns=saved.turns;chatScopeKey=saved.scope;serverJSON=saved.json;
   $("chat-question").value=saved.q;$("chat-independent").checked=saved.independent;}
 })()`,"independent and recovery requests send empty history, normal followups keep history");
 await check(`(async()=>{
  const saved={turns:chatTurns,scope:chatScopeKey,json:serverJSON,transport:serverChatTransportFailure};
  let requests=0;
  try{
   chatScopeKey=null;serverChatTransportFailure=null;
   serverJSON=async()=>{requests++;throw Error("diagnostic must not send a request");};
   const good={answer:"ok",data:{items:[{key:"page"}]}};
   const failed={answer:"",termination:"completed",blocks:[{type:"evidence",value:{kind:"table",rows:[],match_mode:"exact_page"}}],
    tools:[{tool:"metrics",success:true,error:null}]};
   chatTurns=[{question:"Old topic",result:good},{question:"Topic search",result:failed}];
   const reply=await chatAdapter.request("Por qué has fallado?",chatContext(),"llama_cpp",false);
   if(requests||reply.inference_attempts!==0||!reply._diagnostic_reply||!reply.answer.includes("coincidencia exacta"))return false;
   chatTurns.push({question:"Por qué has fallado?",result:reply});
   if(chatContext().length||serverChatFailureReply("¿Qué ha fallado?",serverChatPeriod()).answer!==reply.answer)return false;
   const restored=serverChatSummary(reply);
   if(!restored._diagnostic_reply||restored.inference_attempts!==0)return false;
   chatTurns=[{question:"Successful topic",result:good}];
   const ok=await chatAdapter.request("¿Por qué has fallado?",chatContext(),"openai",true);
   if(requests||!ok.answer.includes("No hay un fallo registrado"))return false;
   chatTurns.push({question:"Why?",result:ok});
   if(chatContext().length!==1)return false;
   serverChatTransportFailure={scope:chatScopeKey,epoch:chatEpoch};
   const transport=await chatAdapter.request("¿Qué ha fallado?",chatContext(),"llama_cpp",false);
   return !requests&&transport.answer.includes("no se completó correctamente")&&
    !serverChatIsFailureQuestion("¿Por qué han caído los clics?");
  }finally{chatTurns=saved.turns;chatScopeKey=saved.scope;serverJSON=saved.json;serverChatTransportFailure=saved.transport;}
 })()`,"failure followups are local explanations, not unrelated analytical requests");

 await evaluate("$('diagnostics-toggle').click()");
 await check("!$('diagnostics-panel').hidden&&$('diagnostics-panel').getBoundingClientRect().height<=innerHeight*.65+2","bounded diagnostics panel");
 await evaluate("$('diagnostics-toggle').click()");
 await send("Emulation.setDeviceMetricsOverride",{width:1440,height:900,deviceScaleFactor:1,mobile:false});
 await check("activeAiProvider==='openai'&&$('chat-provider').value==='openai'&&!$('ai-provider-toggle').disabled","cloud preferred regardless of catalog ordering");
 await evaluate("document.querySelector('[data-view=chat]').click();$('chat-question').value='Página: ';$('chat-question').setSelectionRange(8,8);$('chat-use-page').click()");
 await check("$('chat-question').value==='Página: '+graph.site&&$('chat-character-count').textContent===$('chat-question').value.length+' / 1500'&&$('chat-cloud').checked&&$('chat-advanced').checked&&!$('chat-send').disabled","default advanced and cloud consent");
 await evaluate("$('chat-cloud').click()");
 await evaluate("document.querySelector('[data-view=chat]').click();$('chat-question').value='Test';$('chat-question').dispatchEvent(new Event('input'))");
 await check("$('chat-send').disabled&&!$('chat-cloud-label').hidden","cloud requires consent");
 await evaluate("$('ai-provider-toggle').click()");
 await check("activeAiProvider==='llama_cpp'&&$('chat-provider').value==='llama_cpp'&&$('intel-provider').value==='llama_cpp'&&!$('chat-cloud').checked&&$('chat-cloud-label').hidden","local selection resets consent");
 await evaluate("$('ai-provider-toggle').click()");
 await check("$('chat-send').disabled&&!$('chat-cloud').checked&&$('chat-advanced').checked","switching back preserves manual opt-out");
 await evaluate("$('ai-provider-toggle').click()");
 await evaluate("$('chat-advanced').click()");

 await evaluate("document.querySelector('[data-view=terms]').click()");
 await check("$('term-table').textContent.includes('example product')&&$('term-table').textContent.includes('Último registro')","query ranking with activity date");
 await check(`(()=>{
  const rows=[["2026-01-03","a","q",0,0,0],["2026-01-01","a","q",1,2,1],["2026-01-02","a","q",0,3,1],["2026-01-04","b","q",2,3,1]];
  const dates=observedActivity(rows,new Set(["a"]));
  const p=dates.pages.get("a"),q=dates.terms.get("q");
  return p.lastClick==="2026-01-01"&&p.lastImpression==="2026-01-02"&&q.lastSeen==="2026-01-03"&&dates.pages.get("b").lastClick==="2026-01-04"&&observedActivity(rows).terms.get("q").lastSeen==="2026-01-04";
 })()`,"date aggregation uses positive metrics, latest row and URL scope");
 await check("tableExportData('terms').headers.includes('last_recorded_in_interval')","query export dates");
 await evaluate("$('term-table').querySelectorAll('th button')[1].click()");
 await check("$('term-table').querySelectorAll('th')[1].getAttribute('aria-sort')==='descending'&&termRows().every((r,i,rows)=>i===0||rows[i-1].length>=r.length)","server query length descending");
 await evaluate("document.querySelector('[data-view=explore]').click();$('viewer-tree').click()");
 await check("!$('analysis-hierarchy').hidden","hierarchy");
 await evaluate("$('start').value='2026-11-02';$('apply').click()");
 await wait("!serverBusy&&analytics.start==='2026-11-02'","date application");
 await evaluate("document.querySelector('[data-view=chat]').click();$('chat-question').value='Top queries by clicks';$('chat-question').dispatchEvent(new Event('input'))");
 await check("!$('analysis-chat').hidden&&!$('chat-send').disabled","chat ready");
 await evaluate("$('chat-send').click()");
 await wait("chatBusy&&document.querySelector('.chat-thinking')?.textContent.includes('Identificando la intención de tu consulta')","live chat progress");
 await wait("!chatBusy&&$('chat-results').querySelector('table')!==null","chat result");
 await check("!document.querySelector('.chat-thinking')","temporary progress disappears");
 const progressReads=requests.filter(r=>r[1]==="/api/v1/chat/progress").length;
 if(progressReads<1)throw Error("Expected real chat progress read");
 await sleep(1200);
 if(requests.filter(r=>r[1]==="/api/v1/chat/progress").length!==progressReads)throw Error("Progress polling continued after response");
 await check("$('chat-results').textContent.includes('example guide')","deterministic results");
 await check("$('chat-results').querySelector('th:nth-child(2) button').textContent.includes('Longitud')","chat query length");
 await check("chatTurns.length===1&&chatContext().length===1&&JSON.parse(localStorage.getItem(CHAT_STORE))[chatScopeKey].turns.length===1","browser persistence");
 await evaluate("globalThis.firstConversationKey=chatScopeKey;$('start').value='2026-11-01';$('start').dispatchEvent(new Event('input'))");
 await check("chatScopeKey===firstConversationKey&&chatTurns.length===1&&analytics.start==='2026-11-02'&&$('chat-scope').textContent.includes('2026-11-01 / 2026-11-02')","selected dates update chat without applying the viewer");
 await evaluate("$('chat-question').value='Now by impressions';$('chat-question').dispatchEvent(new Event('input'));$('chat-send').click()");
 await wait("!chatBusy&&chatTurns.length===2","follow-up");
 await check("chatTurns[0].result._chat_dates.start==='2026-11-02'&&chatTurns[1].result._chat_dates.start==='2026-11-01'&&chatTurns[1].result.data.start==='2026-11-01'&&$('chat-results').querySelectorAll('.chat-turn-period').length===2","historical and current date scopes");
 await check("$('server-period-notice').textContent.includes('pendiente')","stale viewer interval is explicit");
 await evaluate("document.querySelector('[data-view=pages]').click()");
 await wait("!serverBusy&&analytics.start==='2026-11-01'","apply the new viewer interval when leaving chat");
 await check("!$('server-period-notice').textContent.includes('pendiente')","applied interval is visible");
 await check("$('rank-table').textContent.includes('Último clic')&&$('rank-table').textContent.includes('Última impr.')&&$('rank-table').textContent.includes('Ent. + redir.')","page columns");
 await check(`(()=>{
  const data=tableExportData("pages"),i=data.headers.indexOf("last_click_in_interval"),j=data.headers.indexOf("last_impression_in_interval");
  if(i<0||j<0||!data.headers.includes("incoming_with_redirects"))return false;
  return data.rows.every(r=>{
   const records=analystData.records.filter(x=>x[1]===r[0]);
   const last=k=>records.filter(x=>x[k]>0).map(x=>x[0]).sort().at(-1)??null;
   return r[i]===last(3)&&r[j]===last(4);
  });
 })()`,"page export uses exact observed dates");
 await evaluate("document.querySelector('[data-view=chat]').click()");
 await check("chatScopeKey===firstConversationKey&&chatTurns.length===2","applying dates does not replace the chat");
 await evaluate("$('chat-results').replaceChildren();chatScopeKey=null;syncChat()");
 await check("chatTurns.length===2&&$('chat-results').querySelectorAll('.chat-turn').length===2","restore conversation");
 await check("chatMarkdown('**bold** <img src=x>').querySelector('strong').textContent==='bold'&&!chatMarkdown('<img src=x>').querySelector('img')","safe Markdown");
 await evaluate("$('chat-clear').click()");await check("chatTurns.length===0&&!$('chat-empty').hidden&&chatScopeKey!==firstConversationKey&&Object.hasOwn(chatMemory,firstConversationKey)","new chat preserves first conversation");
 await evaluate("$('start').value='2026-11-02';$('start').dispatchEvent(new Event('input'))");
 await evaluate("$('chat-advanced').click();$('chat-question').value='Plot clicks';$('chat-question').dispatchEvent(new Event('input'));$('chat-send').click()");
 await wait("!chatBusy&&chatTurns.length===1&&$('chat-results').querySelector('figure.chat-chart svg')!==null","advanced chart");
 await check("$('chat-results').querySelector('math mfrac')!==null&&$('chat-results').textContent.includes('example guide')","mixed math chart table");
 await check("analyticalNumber(0.0001)!=='0'&&analyticalNumber(.9999)!=='1'&&chatResultTable({columns:['value'],rows:[[.004]]}).textContent.includes('0,004')","analytical precision");
 await check(`(()=>{
  const value={kind:"table",columns:["page","ctr","position","value"],
   rows:[["https://example.com/",7/7718,18.879632029,.004],["b",0,10,1],["c",null,null,null]]};
  const before=JSON.stringify(value),root=chatResultTable(value),cells=[...root.querySelectorAll("tbody tr")].map(r=>[...r.cells].map(c=>c.textContent));
  return JSON.stringify(value)===before&&cells[0][1]==="0,09 %"&&cells[0][2]==="18,88"&&cells[0][3]==="0,004"&&cells[1][1]==="0,00 %"&&cells[2][1]==="—";
 })()`,"SEO table displays percent and rounded average position without mutating data");
 await check(`(()=>{
  const value={kind:"table",columns:["page","ctr","position"],rows:[["a",.003,18],["b",.01,6]],review_row_numbers:true};
  const before=JSON.stringify(value),root=chatResultTable(value);
  return JSON.stringify(value)===before&&root.querySelector("th").textContent==="Fila"&&
   [...root.querySelectorAll("tbody tr")].map(r=>r.cells[0].textContent).join(",")==="1,2"&&
   chatResultTable({...value,review_row_numbers:false}).querySelector("th").textContent==="page";
 })()`,"number only review tables without changing evidence");
 await check(`(()=>{
  const summary="Long synthetic methodology about matching.";
  const value={kind:"table",columns:["page","clicks"],rows:[["https://example.com/",7]],topic_pages:"example",summary_es:summary};
  const root=chatRichBlocks([{type:"markdown",content:"Verified answer. "+summary+" No more matches."},{type:"result",value}]);
  const details=[...root.querySelectorAll("details")].filter(d=>d.querySelector("summary")?.textContent==="Alcance y metodología de búsqueda");
  return details.length===1&&!details[0].open&&details[0].textContent.includes(summary)&&
   !root.querySelector(".chat-markdown").textContent.includes(summary)&&root.querySelector(".chat-markdown").textContent.includes("No more matches.")&&
   !!root.querySelector("table");
 })()`,"collapse only deterministic topic methodology, retain answer and evidence");
 await check(`(()=>{
  const saved=chatTurns,transport=serverChatTransportFailure;
  try{
   serverChatTransportFailure=null;
   const result={termination:"no_evidence",decline_reason:"personal_age",inference_attempts:0};
   chatTurns=[{question:"Cuántos años tengo?",result:serverChatSummary(result)}];
   const reply=serverChatFailureReply("¿Por qué has fallado?",serverChatPeriod());
   return reply.inference_attempts===0&&reply.answer.includes("fuera de la analítica web");
  }finally{chatTurns=saved;serverChatTransportFailure=transport;}
 })()`,"scope decline diagnosis survives compact history without inference");
 await check(`(()=>{
  const values=[{kind:"table",columns:["key","clicks"],rows:[["total",24]]},
   {kind:"table",columns:["key","clicks"],rows:[["https://example.com/service",9]]}];
  const before=JSON.stringify(values),root=chatRichBlocks(values.map((value,i)=>({type:"result",ref:"r1."+(i+1),value})));
  return root.querySelectorAll("table").length===2&&root.textContent.includes("24")&&root.textContent.includes("https://example.com/service")&&JSON.stringify(values)===before;
 })()`,"display every table in a composed analytical response without mutating data");
 await check("chatMarkdown('[Link](https://example.com/)').querySelector('a').href==='https://example.com/'&&!chatMarkdown('[bad](javascript:alert(1))').querySelector('a')","safe Markdown links");
  await check("(()=>{const root=chatRichBlocks([{type:'markdown',content:'12 clicks'},{type:'evidence',ref:'r1',value:{kind:'table',columns:['key','clicks'],rows:[['example',12]]}}]);const details=root.querySelector('details');return root.querySelector('.chat-markdown').textContent==='12 clicks'&&details&&!details.open&&!!details.querySelector('table')&&!root.querySelector(':scope > table');})()","text-only answer retains collapsed evidence");
 await evaluate("globalThis.secondConversationKey=chatScopeKey;$('chat-clear').click();$('chat-advanced').click();$('start').value='2026-11-01';$('end').value='2026-11-01';$('end').dispatchEvent(new Event('input'));$('chat-question').value='Third conversation';$('chat-question').dispatchEvent(new Event('input'));$('chat-send').click()");
 await wait("!chatBusy&&chatTurns.length===1","third conversation");
 await check("chatTurns[0].result.data.start==='2026-11-01'&&chatTurns[0].result.data.end==='2026-11-01'&&chatContext().length===1&&serverChatEntries().length===3","three independently stored conversations and current dates");
 await evaluate("globalThis.thirdConversationKey=chatScopeKey;$('chat-conversation').value=String(serverChatKeyParts(firstConversationKey)[4]);$('chat-conversation').dispatchEvent(new Event('change'))");
 await check("chatScopeKey===firstConversationKey&&chatTurns.length===2&&$('start').value==='2026-11-01'&&$('end').value==='2026-11-01'","switch restores conversation without reverting dates");
 await evaluate("$('chat-conversation').value=String(serverChatKeyParts(secondConversationKey)[4]);$('chat-conversation').dispatchEvent(new Event('change'))");
 await check("chatScopeKey===secondConversationKey&&chatTurns.length===1&&$('chat-results').querySelector('figure.chat-chart svg')!==null","switch restores rich results");
 await evaluate("chatMemory=JSON.parse(localStorage.getItem(CHAT_STORE));chatScopeKey=null;syncChat()");
 await check("serverChatEntries().length===3&&chatTurns.length===1&&chatScopeKey===secondConversationKey","restore all three saved conversations");
 await evaluate("$('chat-conversation').value=String(serverChatKeyParts(thirdConversationKey)[4]);$('chat-conversation').dispatchEvent(new Event('change'));$('chat-delete').click()");
 await check("!Object.hasOwn(chatMemory,thirdConversationKey)&&Object.hasOwn(chatMemory,firstConversationKey)&&Object.hasOwn(chatMemory,secondConversationKey)&&chatTurns.length===0","delete only the selected chat");
 await check(`(()=>{const key=JSON.stringify(["server",serverCurrent.id,graph.site,graph.crawl_id,serverCurrent.property,"2026-11-01","2026-11-01"]);chatMemory[key]={updated:Date.now(),turns:[{question:"Legacy date scope",result:{answer:"Legacy answer"}}]};serverChatMigrate();const entry=serverChatEntries().find(e=>e.value.turns[0].question==="Legacy date scope");return entry&&entry.value.turns[0].result._chat_dates.start==="2026-11-01"&&!Object.hasOwn(chatMemory,key)&&serverChatEntries().length===3;})()`,"migrate legacy date-keyed histories without overwriting existing chats");
 await evaluate("chatScopeKey=null;syncChat();$('chat-delete').click()");
 await evaluate("$('start').value='2026-11-02';$('end').value='2026-11-02';$('apply').click()");
 await wait("!serverBusy&&analytics.start==='2026-11-02'","restore viewer dates");
 await evaluate("document.querySelector('[data-view=pages]').click()");
 await check("$('analysis-chat').hidden&&!$('analysis-pages').hidden","navigation");
 await evaluate("document.querySelector('[data-view=intelligence]').click()");
 await wait("!$('intel-report').disabled","intelligence ready");
 await evaluate("$('intel-report').click()");
 await wait("intelJob?.state==='completed'","commercial report complete");
 await check("!$('analysis-intelligence').hidden&&$('intel-categories').querySelector('table')!==null","categories rendered");
 await check("!$('intel-download').disabled","result export");
 await check("$('intel-terms').querySelector('th:nth-child(2) button').textContent.includes('Longitud')","intelligence query length");
 await evaluate("$('intel-terms').querySelector('th:nth-child(2) button').click()");
 await check("$('intel-terms').querySelector('th:nth-child(2)').getAttribute('aria-sort')==='descending'","intelligence query length sort");
 await evaluate("document.querySelector('[data-view=pages]').click()");
 await check("$('analysis-intelligence').hidden&&!$('analysis-pages').hidden","commercial navigation");
 await evaluate("$('diagnostics-toggle').click()");
 await wait("!diagnosticPending&&diagnosticSnapshot!==null","diagnostics load");
 await check("!$('diagnostics-panel').hidden&&$('diag-ai').textContent.includes('llama_cpp')","inference diagnostics");
 await check("$('diagnostics-content').firstElementChild.textContent==='Resumen del sistema'&&!!$('diagnostics-content').querySelector('details:not([open]) #diag-ai')","plain-language diagnostic summary with collapsed technical tables");
 await check("$('diag-events').querySelector('table')!==null&&!$('diagnostics-export').disabled","event table and export");
 await evaluate("$('diagnostics-toggle').click()");
 await check("$('diagnostics-panel').hidden","close diagnostics");
 await evaluate("serverProfiles=[{provider:'llama_cpp',model:'synthetic-model'}];chooseAiProvider('llama_cpp')");
 await check("$('ai-provider-toggle').disabled&&$('chat-provider').value==='llama_cpp'","single local");
 await evaluate("serverProfiles=[{provider:'openai',model:'synthetic-cloud'}];chooseAiProvider('openai')");
 await check("$('ai-provider-toggle').disabled&&$('chat-provider').value==='openai'","single cloud");
 await evaluate("serverProfiles=[];chooseAiProvider('')");
 await check("$('ai-provider-toggle').disabled&&!$('chat-provider').value&&$('chat-send').disabled","no configured AI");
 await evaluate("$('server-site').value='history';$('server-site').dispatchEvent(new Event('change'))");
 await wait("serverCurrent?.id==='history'&&!serverBusy&&analytics?.days===31","history dataset loaded");
 await evaluate("$('date-start').click()");
 await check("$('start').value==='2024-01-01'&&analytics.days===31","server Inicio selects oldest day");
 await evaluate("serverProfiles=[{provider:'llama_cpp',model:'synthetic-model'}];chooseAiProvider('llama_cpp');$('start').value=analytics.start;$('end').value=analytics.end;document.querySelector('[data-view=chat]').click();if(!$('chat-advanced').checked)$('chat-advanced').click();$('chat-question').value='Total recent history';$('chat-question').dispatchEvent(new Event('input'));$('chat-send').click()");
 await wait("!chatBusy&&chatTurns.length===1","local short history chat");
 await evaluate("globalThis.historyChatKey=chatScopeKey;$('date-all').click()");
 await check("analytics.days===31&&serverChatPeriod().start==='2024-01-01'&&chatScopeKey===historyChatKey&&chatTurns.length===1&&!serverBusy","Todo in chat selects full scope without loading raw observations");
 await evaluate("$('chat-question').value='Total full history';$('chat-question').dispatchEvent(new Event('input'));$('chat-send').click()");
 await wait("!chatBusy&&chatTurns.length===2","local changed interval");
 await check("chatTurns[1].result.execution_mode==='direct'&&chatTurns[1].result.blocks[0].value.rows[0][1]===50702&&chatTurns[1].result.blocks[0].value.rows[0][2]===101404&&chatTurns[1].result.blocks[0].value.coverage_summary.collected_days===502&&$('chat-results').textContent.includes('502/502')","full history numbers and coverage in existing chat");
 await evaluate("$('chat-clear').click();$('chat-question').value='Total full history new chat';$('chat-question').dispatchEvent(new Event('input'));$('chat-send').click()");
 await wait("!chatBusy&&chatTurns.length===1","new chat full interval");
 await check("chatScopeKey!==historyChatKey&&chatTurns[0].result.blocks[0].value.rows[0][1]===50702&&chatTurns[0].result._chat_dates.start==='2024-01-01'","full history in new chat");
 await evaluate("serverProfiles=[{provider:'llama_cpp',model:'synthetic-model',compositional:true}];chooseAiProvider('llama_cpp');$('chat-compositional').click();$('chat-question').value='Rank pages by clicks';$('chat-question').dispatchEvent(new Event('input'))");
 await check("!$('chat-compositional').disabled&&$('chat-advanced').disabled&&chatContext().length===0","compositional mode is explicit and independent");
 await evaluate("$('chat-send').click()");
 await wait("!chatBusy&&chatTurns.length===2","compositional chat in existing viewer");
 await check(`(()=>{
  const result=chatTurns[1].result,turn=$("chat-results").lastElementChild,table=result.blocks[1].value,chart=result.blocks[2].value;
  return result.execution_mode==="compositional"&&result.termination==="completed"&&
   table.rows[0][1]===50702&&chart.series[0].values[0]===50702&&
   turn.querySelector("table tbody tr")!==null&&turn.querySelector("figure.chat-chart svg")!==null&&
   turn.textContent.includes("502/502")&&turn.textContent.includes("Plan interpretado");
 })()`,"deterministic evidence rendered in real browser");
 await evaluate("$('chat-compositional').click()");
 await check("!$('chat-advanced').disabled&&chatContext().length===0","manual compatibility route without compositional history");
 await evaluate("document.querySelector('[data-view=pages]').click();$('apply').click()");
 await wait("!serverBusy&&analytics?.days===502","explicit viewer application");
 await check("analytics.coverage.length===502&&analystData.records.length===50702&&analystData.allPages.get('https://example.com/products').impressions===101404","server full history totals");
 await evaluate("$('server-site').value='hierarchy';$('server-site').dispatchEvent(new Event('change'))");
 await wait("serverCurrent?.id==='hierarchy'&&!serverBusy&&graph.nodes.length===6","nested graph dataset loaded");
 await evaluate("document.querySelector('[data-view=explore]').click();$('viewer-map').click()");
 await check("document.querySelectorAll('.hg-node').length===4&&$('hg-map-summary').textContent.includes('6/6 URL representadas')","overview aggregates sections");
 await evaluate("globalThis.hgBlog=()=>Array.from(document.querySelectorAll('.hg-branch')).find(n=>n.getAttribute('aria-label').includes('example.com/blog'));hgBlog().dispatchEvent(new MouseEvent('click',{bubbles:true}))");
 await check("document.querySelectorAll('.hg-node').length===4&&hgBlog().classList.contains('hg-selected')","plain click pins focus without expanding");
 await evaluate("Array.from(document.querySelectorAll('.hg-node')).find(n=>n!==hgBlog()).dispatchEvent(new PointerEvent('pointerenter'))");
 await check("hgBlog().classList.contains('hg-selected')","hover cannot replace pinned focus");
 await evaluate("hgBlog().dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,button:2}))");
 await check("!document.querySelector('.hg-selected')","right click clears focus");
 await evaluate("hgBlog().dispatchEvent(new MouseEvent('click',{bubbles:true,ctrlKey:true}))");
 await check("document.querySelectorAll('.hg-node').length===5&&document.querySelectorAll('.hg-halo-hit').length===1","Ctrl click expands blog");
 await evaluate("document.querySelector('.hg-halo-hit').dispatchEvent(new MouseEvent('click',{bubbles:true}))");
 await check("document.querySelector('.hg-halo').classList.contains('hg-selected')&&document.querySelector('.hg-detail').textContent.includes('Internos')","expanded group focus");
 await evaluate("Array.from(document.querySelectorAll('.hg-page')).find(n=>n.getAttribute('aria-label').includes('/blog/')).dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,ctrlKey:true,button:2}))");
 await check("document.querySelectorAll('.hg-node').length===4&&document.querySelectorAll('.hg-halo-hit').length===0","Ctrl right click collapses immediate group");
 await evaluate("hgBlog().dispatchEvent(new MouseEvent('auxclick',{bubbles:true,button:1}))");
 await check("document.querySelectorAll('.hg-node').length===5","middle click expands");
 await evaluate("document.querySelector('.hg-halo').dispatchEvent(new KeyboardEvent('keydown',{key:'Backspace',ctrlKey:true,bubbles:true}))");
 await check("document.querySelectorAll('.hg-node').length===4","keyboard collapse");
 await evaluate("hgBlog().dispatchEvent(new MouseEvent('click',{bubbles:true}));hgBlog().dispatchEvent(new KeyboardEvent('keydown',{key:'Delete',bubbles:true}))");
 await check("$('hg-map-summary').textContent.includes('4/6 URL representadas')&&graph.nodes.length===6","Delete hides the selected branch without deleting graph data");
 await evaluate("Array.from(document.querySelectorAll('.hg-scope-menu button')).find(b=>b.textContent.startsWith('Restaurar example.com/blog')).click()");
 await check("$('hg-map-summary').textContent.includes('6/6 URL representadas')","restore hidden branch from menu");
 await evaluate("Array.from($('hg-toolbar').querySelectorAll('button')).find(b=>b.title==='Desplegar todo').click()");
 await check("document.querySelectorAll('.hg-node.hg-page').length===6","expand all exact pages");
 await evaluate("Array.from($('hg-toolbar').querySelectorAll('button')).find(b=>b.title==='Contraer todo').click()");
 await check("document.querySelectorAll('.hg-node').length===4","collapse all real sections");
 await evaluate("globalThis.hgSelectZone=(term)=>{const p=$('hg-toolbar'),input=p.querySelector('input[type=search]');input.value=term;input.dispatchEvent(new Event('input'));p.querySelector('.hg-suggestions [role=option]').click();Array.from(p.querySelectorAll('button')).find(b=>b.title==='Ocultar zona').click();};hgSelectZone('blog')");
 await check("$('hg-map-summary').textContent.includes('4/6 URL representadas')","hide branch from suggestions");
 await evaluate("hgSelectZone('services')");
 await check("$('hg-map-summary').textContent.includes('2/6 URL representadas')","hide second branch");
 await evaluate("Array.from($('hg-toolbar').querySelectorAll('button')).find(b=>b.title==='Toda la web').click()");
 await check("$('hg-map-summary').textContent.includes('6/6 URL representadas')","restore whole site");
 await check("!Array.from($('hg-toolbar').querySelectorAll('button')).some(b=>b.title==='Mostrar solo')&&$('hg-map-summary').closest('.right')!==null&&document.querySelector('.hg-zoom-overlay input').getAttribute('aria-orientation')==='vertical'","simplified controls, side summary and vertical zoom");
 await evaluate("hgBlog().dispatchEvent(new MouseEvent('click',{bubbles:true}));Array.from(document.querySelectorAll('.hg-branch')).find(n=>n.getAttribute('aria-label').includes('example.com/services')).dispatchEvent(new MouseEvent('click',{bubbles:true,shiftKey:true}))");
 await check("document.querySelectorAll('.hg-selected').length===2&&$('selected').hidden&&$('inspector').hidden&&document.querySelector('.hg-detail summary').textContent==='Selección múltiple'","multi selection replaces stale page inspector");
 await evaluate("hgBlog().dispatchEvent(new MouseEvent('click',{bubbles:true,ctrlKey:true}))");
 await check("document.querySelectorAll('.hg-halo').length===2&&document.querySelectorAll('.hg-node').length===6","multi expansion");
 await evaluate("document.querySelector('.hg-halo-hit').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,ctrlKey:true,button:2}))");
 await check("document.querySelectorAll('.hg-halo').length===0&&document.querySelectorAll('.hg-selected').length===2","multi collapse");
 await evaluate("document.querySelector('.hg-selected').dispatchEvent(new KeyboardEvent('keydown',{key:'Delete',bubbles:true}))");
 await check("$('hg-map-summary').textContent.includes('2/6 URL representadas')&&graph.nodes.length===6","multi hide preserves graph");
 await evaluate("Array.from($('hg-toolbar').querySelectorAll('button')).find(b=>b.title==='Toda la web').click()");
 await check("$('hg-map-summary').textContent.includes('6/6 URL representadas')","restore multi hidden");
 await evaluate("hgBlog().dispatchEvent(new MouseEvent('click',{bubbles:true}));");
 await check("$('selected').hidden&&$('inspector').hidden&&document.querySelector('.hg-detail summary').textContent==='Carpeta · blog'","folder inspector");
 await evaluate("hgBlog().dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,button:2}));document.querySelector('.hg-page').dispatchEvent(new MouseEvent('click',{bubbles:true}))");
 await check("!$('selected').hidden&&!$('inspector').hidden&&document.querySelector('.hg-detail summary').textContent==='Enlaces en el mapa'","page inspector");
 await evaluate("document.querySelector('.hg-page').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,button:2}))");
 // Exercise a real rectangular drag on the canvas background.
 await evaluate("document.querySelector('.hg-viewport').scrollIntoView({block:'center'});Array.from($('hg-toolbar').querySelectorAll('button')).find(b=>b.title.startsWith('Selección rectangular')).click()");
 const rect=await evaluate("(()=>{const r=document.querySelector('.hg-viewport').getBoundingClientRect();return {x:r.left+5,y:r.top+5,x2:r.right-8,y2:r.bottom-8};})()");
 await send("Input.dispatchMouseEvent",{type:"mouseMoved",x:rect.x,y:rect.y});
 await send("Input.dispatchMouseEvent",{type:"mousePressed",x:rect.x,y:rect.y,button:"left",buttons:1,clickCount:1});
 await send("Input.dispatchMouseEvent",{type:"mouseMoved",x:rect.x2,y:rect.y2,button:"left",buttons:1});
 await check("!!document.querySelector('.hg-marquee')","marquee displayed while dragging");
 await send("Input.dispatchMouseEvent",{type:"mouseReleased",x:rect.x2,y:rect.y2,button:"left",buttons:0,clickCount:1});
 await check("document.querySelectorAll('.hg-node.hg-selected').length===4&&!document.querySelector('.hg-marquee')","rectangle selects all visible nodes");
 await evaluate("Array.from($('hg-toolbar').querySelectorAll('button')).find(b=>b.title.startsWith('Selección rectangular')).click();Array.from($('hg-toolbar').querySelectorAll('button')).find(b=>b.title==='Quitar foco').click()");
 // Use real CDP pointer gestures, not only synthetic click events.
 async function dragMap(selector,dx,dy){
  const point=await evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});e.scrollIntoView({block:"center",inline:"center"});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await send("Input.dispatchMouseEvent",{type:"mouseMoved",...point});
  await send("Input.dispatchMouseEvent",{type:"mousePressed",...point,button:"left",buttons:1,clickCount:1});
  await send("Input.dispatchMouseEvent",{type:"mouseMoved",x:point.x+dx,y:point.y+dy,button:"left",buttons:1});
  await send("Input.dispatchMouseEvent",{type:"mouseReleased",x:point.x+dx,y:point.y+dy,button:"left",buttons:0,clickCount:1});
 }
 await evaluate("hgBlog().dispatchEvent(new MouseEvent('click',{bubbles:true,ctrlKey:true}));globalThis.hgBefore=Object.fromEntries(Array.from(document.querySelectorAll('.hg-node'),n=>[n.dataset.hgKey,[n.transform.baseVal.getItem(0).matrix.e,n.transform.baseVal.getItem(0).matrix.f]]));globalThis.hgEdgeBefore=Array.from(document.querySelectorAll('.hg-edge'),e=>e.getAttribute('d')).join(';')");
 await dragMap(".hg-halo-hit",18,12);
 await check(`(()=>{
  const nodes=[...document.querySelectorAll(".hg-node")],blog=nodes.filter(n=>n.getAttribute("aria-label").includes("/blog/"));
  const delta=n=>{const m=n.transform.baseVal.getItem(0).matrix,p=hgBefore[n.dataset.hgKey];return [m.e-p[0],m.f-p[1]];};
  const a=delta(blog[0]),b=delta(blog[1]);return Math.hypot(...a)>1&&Math.hypot(a[0]-b[0],a[1]-b[1])<1e-5&&nodes.filter(n=>!blog.includes(n)).every(n=>Math.hypot(...delta(n))<1e-5)&&Array.from(document.querySelectorAll(".hg-edge"),e=>e.getAttribute("d")).join(";")!==hgEdgeBefore;
 })()`,"drag group translates all and only its members and updates edges");
 await evaluate("globalThis.hgLeaf=document.querySelector('.hg-page');globalThis.hgLeafKey=hgLeaf.dataset.hgKey;globalThis.hgLeafBefore=hgLeaf.getAttribute('transform')");
 await dragMap(".hg-page circle",15,10);
 await check("Array.from(document.querySelectorAll('.hg-page')).find(n=>n.dataset.hgKey===hgLeafKey).getAttribute('transform')!==hgLeafBefore","drag individual node");
 await evaluate("globalThis.hgLeafAfter=Array.from(document.querySelectorAll('.hg-page')).find(n=>n.dataset.hgKey===hgLeafKey).getAttribute('transform');const budget=$('hg-toolbar').querySelector('[aria-label=\"Máximo de enlaces dibujados\"]');budget.value='2500';budget.dispatchEvent(new Event('change'))");
 await check("Array.from(document.querySelectorAll('.hg-page')).find(n=>n.dataset.hgKey===hgLeafKey).getAttribute('transform')===hgLeafAfter","manual position survives redraw");
 await evaluate("$('server-site').value='redirects';$('server-site').dispatchEvent(new Event('change'))");
 await wait("serverCurrent?.id==='redirects'&&!serverBusy&&graph.nodes.length===10","redirect fixture loaded");
 await check(`(()=>{
  const a=redirectConnectivity(graph),g=p=>a.byURL.get("https://example.com/"+p);
  return g("live-alias")===g("live-mid")&&g("live-mid")===g("live")&&g("live").incoming===1&&g("live").outgoing===1&&!g("live").isolated&&
   g("dead-alias")===g("dead-mid")&&g("dead-mid")===g("dead")&&g("dead").isolated&&g("dead").urls===3&&
   g("standalone").isolated&&!g("unknown-target").complete&&!g("unknown-target").isolated&&!g("unresolved").complete&&a.hops.length===5;
 })()`,"redirect connectivity counts full components, excludes self-links and handles unknown destinations");
 await evaluate("document.querySelector('[data-view=explore]').click();$('viewer-map').click();Array.from($('hg-toolbar').querySelectorAll('button')).find(b=>b.title==='Desplegar todo').click()");
 await check("document.querySelectorAll('.hg-isolated rect.hg-isolated-shape').length===4&&document.querySelectorAll('.hg-redirect').length===4","isolated squares and separate redirect edges");
 await evaluate("document.querySelector('[data-view=audit]').click();$('audit-kind').value='isolated';$('audit-kind').dispatchEvent(new Event('change'))");
 await check("$('audit-table').querySelectorAll('tbody tr').length===4&&tableExportData('audit').rows.length===4","isolated audit filter and export");
 await evaluate("document.querySelector('[data-view=pages]').click()");
 await check("pageRows().find(r=>r.url.endsWith('/live-mid')).incomingRedirect===1&&pageRows().find(r=>r.url.endsWith('/dead')).isolated&&tableExportData('pages').headers.includes('redirect_component_complete')","redirect-aware page columns and export");
 await evaluate("document.querySelector('[data-view=reports]').click()");
 await check("reportData().redirect_audit.isolated_urls===4&&buildPrintReport().textContent.includes('Redirecciones, aislamiento y última actividad')","reports include redirect audit");
 if(errors.length)throw Error(errors.join("; "));
 console.log("Server browser smoke passed");
}finally{ws?.close();chrome.kill();}
