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
// Small, inert Markdown and MathML subset. No HTML parser, external images or eval.
function chatMath(value,display=false){
 const ns="http://www.w3.org/1998/Math/MathML",node=(tag,s)=>{const n=document.createElementNS(ns,tag);if(s!==undefined)n.textContent=s;return n;};
 const root=node("math");root.setAttribute("display",display?"block":"inline");root.setAttribute("aria-label",value);
 let i=0,steps=0;
 const symbols={alpha:"α",beta:"β",gamma:"γ",delta:"δ",mu:"μ",sigma:"σ",rho:"ρ",pi:"π",theta:"θ",lambda:"λ",Delta:"Δ",Sigma:"Σ",sum:"∑",prod:"∏",infty:"∞",times:"×",cdot:"·",le:"≤",leq:"≤",ge:"≥",geq:"≥",neq:"≠",approx:"≈",pm:"±",rightarrow:"→"};
 const skip=()=>{while(/\s/.test(value[i]||"")&&i<value.length)i++;};
 function atom(depth){if(++steps>500||depth>20)throw Error("Math limit");skip();const ch=value[i++];if(!ch)throw Error("Math syntax");
  if(ch==="{"){const group=sequence(depth+1);if(value[i++]!=="}")throw Error("Math braces");return group;}
  if(ch==="\\"){const command=value.slice(i).match(/^[A-Za-z]+/)?.[0];if(!command)throw Error("Math command");i+=command.length;
   if(command==="frac"){const frac=node("mfrac");frac.append(atom(depth+1),atom(depth+1));return frac;}
   if(command==="sqrt"){const r=node("msqrt");r.append(atom(depth+1));return r;}
   if(command==="mathrm"||command==="text"||command==="mathbf"){skip();const match=value.slice(i).match(/^\{([^{}]{1,100})\}/);if(!match)throw Error("Math text");i+=match[0].length;return node("mtext",match[1]);}
   if(Object.hasOwn(symbols,command))return node(["sum","prod","times","cdot","le","leq","ge","geq","neq","approx","pm","rightarrow"].includes(command)?"mo":"mi",symbols[command]);
   throw Error("Unsupported math");
  }
  if(/[0-9.]/.test(ch)){const rest=value.slice(i).match(/^[0-9.]*/)[0];i+=rest.length;return node("mn",ch+rest);}
  return node(/[A-Za-z\u0370-\u03ff]/.test(ch)?"mi":"mo",ch);
 }
 function sequence(depth){const row=node("mrow");skip();while(i<value.length&&value[i]!=="}"){let base=atom(depth),subscript=null,superscript=null;skip();
   while(value[i]==="_"||value[i]==="^"){const op=value[i++],script=atom(depth+1);if(op==="_"){if(subscript)throw Error("Math script");subscript=script;}else{if(superscript)throw Error("Math script");superscript=script;}skip();}
   if(subscript||superscript){const wrap=node(subscript&&superscript?"msubsup":subscript?"msub":"msup");wrap.append(base);if(subscript)wrap.append(subscript);if(superscript)wrap.append(superscript);base=wrap;}row.append(base);
  }return row;}
 try{if(value.length>800)throw Error("Math limit");const row=sequence(0);if(i!==value.length)throw Error("Math syntax");root.append(row);return root;}catch{return text(display?"pre":"code",display?"$$"+value+"$$":"$"+value+"$");}
}
function chatMarkdown(value){
 const root=text("div",null,"chat-markdown");const lines=String(value??"").slice(0,16000).split(/\r?\n/);let code=null,list=null,formula=null;
 function inline(target,line){const re=/(\x60[^\x60\n]+\x60|\[[^\]\n]{1,160}\]\(https?:\/\/[^\s)]+\)|\$\$[^$\n]+\$\$|\$[^$\n]+\$|\*\*[^*\n]+\*\*|\*[^*\n]+\*)/g;let cursor=0;
  for(const m of line.matchAll(re)){target.append(document.createTextNode(line.slice(cursor,m.index)));const token=m[0],link=token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
   if(link)target.append(externalPageLink(link[2],link[1]));
   else if(token.startsWith("$")){const n=token.startsWith("$$")?2:1;target.append(chatMath(token.slice(n,-n),n===2));}
   else{const tag=token.startsWith("\x60")?"code":token.startsWith("**")?"strong":"em",width=tag==="strong"?2:1;target.append(text(tag,token.slice(width,-width)));}
   cursor=m.index+token.length;
  }target.append(document.createTextNode(line.slice(cursor)));
 }
 const cells=line=>line.trim().replace(/^\||\|$/g,"").split("|").map(s=>s.trim());
 for(let i=0;i<lines.length;i++){const line=lines[i];
  if(code){if(/^\x60{3}/.test(line))code=null;else code.append(document.createTextNode(line+"\n"));continue;}
  if(formula!==null){if(line.trim()==="$$"){root.append(chatMath(formula.join(" "),true));formula=null;}else formula.push(line);continue;}
  if(/^\x60{3}/.test(line)){const pre=text("pre");code=text("code");pre.append(code);root.append(pre);list=null;continue;}
  if(line.trim()==="$$"){formula=[];list=null;continue;}
  if(line.includes("|")&&i+1<lines.length&&/^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[i+1])){
   const headers=cells(line);if(headers.length<=20&&headers.length===cells(lines[i+1]).length){const wrap=text("div",null,"analysis-table"),tableEl=text("table",null,"data-table"),thead=text("thead"),tr=text("tr"),tbody=text("tbody");for(const h of headers){const th=text("th");inline(th,h);tr.append(th);}thead.append(tr);tableEl.append(thead,tbody);wrap.append(tableEl);root.append(wrap);i++;
    for(let n=0;n<100&&i+1<lines.length&&lines[i+1].includes("|");n++){const row=cells(lines[i+1]);if(row.length!==headers.length)break;i++;const tr=text("tr");for(const v of row){const td=text("td");inline(td,v);tr.append(td);}tbody.append(tr);}list=null;continue;}
  }
  const bullet=line.match(/^\s*(?:[-*]|\d+\.)\s+(.*)$/);if(bullet){const tag=/^\s*\d/.test(line)?"ol":"ul";if(!list||list.localName!==tag){list=text(tag);root.append(list);}const li=text("li");inline(li,bullet[1]);list.append(li);continue;}
  list=null;if(!line.trim())continue;const heading=line.match(/^#{1,6}\s+(.*)$/),element=text(heading?"h3":"p");inline(element,heading?heading[1]:line);root.append(element);
 }if(formula!==null)root.append(text("pre","$$\n"+formula.join("\n")));return root;
}
const CHAT_COLORS=["#268c9b","#4f83cc","#c07838","#a26ac3"];
function chatSvgText(parent,x,y,label,attrs={}){const t=svg("text",{x,y,fill:"currentColor","font-size":11,...attrs});t.textContent=label;parent.append(t);return t;}
function analyticalNumber(v){if(v===0)return "0";if(!Number.isFinite(v))return "—";if(Math.abs(v)<.001||Math.abs(v)>=1e9)return v.toExponential(6);return v.toLocaleString("es-ES",{maximumSignificantDigits:12});}
function chatResultTable(value){
 const root=text("div",null,"analysis-table");
 if(!Array.isArray(value.columns)||!Array.isArray(value.rows)||value.columns.length>24||value.rows.length>500)return text("p","Tabla no disponible.","muted");
 const el=text("table",null,"data-table"),head=text("thead"),row=text("tr"),body=text("tbody");
 for(const c of value.columns)row.append(text("th",String(c)));head.append(row);
 for(const values of value.rows){if(!Array.isArray(values)||values.length!==value.columns.length)continue;const tr=text("tr");for(const v of values){const td=text("td");if(typeof v==="string"&&safeWebURL(v))td.append(externalPageLink(v));else td.textContent=v==null?"—":typeof v==="number"?analyticalNumber(v):String(v);tr.append(td);}body.append(tr);}el.append(head,body);root.append(el);return root;
}
function chatCoverageNote(value){
 const summary=value?.coverage_summary;
 if(summary&&Number.isSafeInteger(summary.collected_days)&&Number.isSafeInteger(summary.requested_days)&&Number.isSafeInteger(summary.capped_days))return summary.collected_days+"/"+summary.requested_days+" días recogidos · "+summary.capped_days+" limitados";
 if(Array.isArray(value?.coverage)){const capped=value.coverage.filter(r=>Array.isArray(r)?r[1]==="row_cap":r.status==="row_cap").length;return value.coverage.length+"/"+value.requested_days+" días recogidos · "+capped+" limitados";}
 return "";
}
function chatSeriesNote(value){
 if(Number.isSafeInteger(value?.bucket_days)&&value.bucket_days>1)return "Agrupación de "+value.bucket_days+" días sobre todo el intervalo; fechas de inicio de los bloques.";
 if(value?.display_sampled)return "Presentación muestreada a un máximo de 500 puntos del intervalo.";
 return "";
}
function chatChart(value){
 const x=value.x,series=value.series,kind=value.chart_type;if(!Array.isArray(x)||!x.length||x.length>500||!Array.isArray(series)||!series.length||series.length>4||!["bar","line","scatter"].includes(kind)||series.some(s=>!Array.isArray(s.values)||s.values.length!==x.length))return text("p","Gráfica no disponible.","muted");
 const finite=v=>typeof v==="number"&&Number.isFinite(v),values=series.flatMap(s=>s.values.filter(finite));if(!values.length)return text("p","Sin datos numéricos.","muted");
 if(kind==="scatter"&&!x.every(finite))return text("p","Dispersión sin coordenadas numéricas.","muted");
 const figure=text("figure",null,"chat-chart"),w=760,h=290,l=76,r=22,t=18,b=66,pw=w-l-r,ph=h-t-b;
 let lo=Math.min(...values),hi=Math.max(...values);if(kind==="bar"){lo=Math.min(0,lo);hi=Math.max(0,hi);}if(lo===hi){const d=Math.max(1,Math.abs(lo)*.05);lo-=d;hi+=d;}
 const temporal=kind==="line"&&x.every(dateOK),numericX=kind==="scatter"||(kind==="line"&&x.every(finite)),continuous=temporal||numericX;
 const coordinates=temporal?x.map(v=>Date.parse(v+"T00:00:00Z")):numericX?x:[];
 const minx=continuous?Math.min(...coordinates):0,maxx=continuous?Math.max(...coordinates):Math.max(1,x.length-1);
 const scaledX=v=>l+(maxx===minx?.5:(v-minx)/(maxx-minx))*pw;
 const xp=(v,i)=>kind==="bar"?l+(i+.5)*pw/x.length:continuous?scaledX(coordinates[i]):l+(x.length===1?.5:i/(x.length-1))*pw,yp=v=>t+(hi-v)/(hi-lo)*ph;
 const graphic=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"img","aria-label":String(value.title||"Gráfica")});
 for(let j=0;j<=4;j++){const v=lo+(hi-lo)*j/4,y=yp(v);graphic.append(svg("line",{x1:l,y1:y,x2:w-r,y2:y,stroke:"currentColor","stroke-opacity":.13}));chatSvgText(graphic,l-8,y+4,Math.abs(v)>=1e5||Math.abs(v)>0&&Math.abs(v)<.001?v.toExponential(2):fmt(v),{"text-anchor":"end"});}
 graphic.append(svg("path",{d:"M"+l+" "+t+"V"+(h-b)+"H"+(w-r),stroke:"currentColor","stroke-opacity":.5,fill:"none"}));
 if(continuous){const count=minx===maxx?1:5;for(let j=0;j<count;j++){const v=minx+(maxx-minx)*j/Math.max(1,count-1);const label=temporal?new Date(v).toISOString().slice(0,10):analyticalNumber(v);chatSvgText(graphic,scaledX(v),h-b+18,label,{"text-anchor":count===1?"middle":j===0?"start":j===count-1?"end":"middle"});}}else for(let j=0;j<Math.min(6,x.length);j++){const i=Math.round(j*(x.length-1)/Math.max(1,Math.min(6,x.length)-1)),label=String(x[i]??"—"),short=label.length>18?label.slice(0,16)+"…":label;chatSvgText(graphic,xp(x[i],i),h-b+18,short,{"text-anchor":x.length===1?"middle":i===0?"start":i===x.length-1?"end":"middle"});}
 chatSvgText(graphic,l+pw/2,h-13,String(value.x_label||"").slice(0,65),{"text-anchor":"middle"});
 for(let k=0;k<series.length;k++){const s=series[k],color=CHAT_COLORS[k];let previous=null;for(let i=0;i<x.length;i++){const v=s.values[i];if(!finite(v)){previous=null;continue;}const px=xp(x[i],i),py=yp(v);let mark;
   if(kind==="bar"){const width=pw/x.length*.8/series.length,base=yp(0);mark=svg("rect",{x:px-width*series.length/2+k*width,y:Math.min(base,py),width:Math.max(1,width-1),height:Math.max(.5,Math.abs(py-base)),fill:color,rx:1});}
   else{if(kind==="line"&&previous&&(!temporal||!value.daily||coordinates[i]-previous[2]===86400000))graphic.append(svg("line",{x1:previous[0],y1:previous[1],x2:px,y2:py,stroke:color,"stroke-width":2}));mark=svg("circle",{cx:px,cy:py,r:kind==="scatter"?4:2.8,fill:color});previous=[px,py,temporal?coordinates[i]:0];}
   const tip=svg("title");tip.textContent=String(x[i])+" · "+s.label+": "+v;mark.append(tip);graphic.append(mark);
  }}
 figure.append(text("figcaption",String(value.title||"Gráfica")),graphic);
 const legend=text("div",null,"chat-chart-legend");for(let k=0;k<series.length;k++){const item=text("span");const dot=svg("svg",{viewBox:"0 0 12 12","aria-hidden":"true"});dot.append(svg("circle",{cx:6,cy:6,r:5,fill:CHAT_COLORS[k]}));item.append(dot,text("span",series[k].label));legend.append(item);}figure.append(legend);
 if(value.has_next)figure.append(text("p","Serie construida sobre un resultado limitado.","muted"));
 const coverageNote=chatCoverageNote(value),seriesNote=chatSeriesNote(value);
 if(coverageNote)figure.append(text("small",coverageNote,"muted"));
 if(seriesNote)figure.append(text("small",seriesNote,"muted"));
 if(temporal&&value.daily)figure.append(text("small","Eje temporal real; los días sin observación interrumpen la línea.","muted"));
 figure.append(chatDetails("Datos de la gráfica",chatResultTable({columns:[value.x_label,...series.map(s=>s.label)],rows:x.map((v,i)=>[v,...series.map(s=>s.values[i])])})));return figure;
}
function chatDiagram(value){
 const nodes=value.nodes,edges=value.edges;if(!Array.isArray(nodes)||!nodes.length||nodes.length>40||!Array.isArray(edges)||edges.length>1600)return text("p","Diagrama no disponible.","muted");
 const figure=text("figure",null,"chat-chart"),g=svg("svg",{viewBox:"0 0 600 420",role:"img","aria-label":"Subgrafo de enlaces dirigidos"}),id="chat-arrow-"+(++chatCounter),defs=svg("defs"),marker=svg("marker",{id,viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:6,markerHeight:6,orient:"auto-start-reverse"});marker.append(svg("path",{d:"M0 0L10 5 0 10Z",fill:"#8396a6"}));defs.append(marker);g.append(defs);
 const positions=nodes.map((_,i)=>i===0?[300,210]:[300+235*Math.cos((i-1)*Math.PI*2/Math.max(1,nodes.length-1)),210+155*Math.sin((i-1)*Math.PI*2/Math.max(1,nodes.length-1))]);
 for(const e of edges){if(!Array.isArray(e)||!integer(e[0],0,nodes.length-1)||!integer(e[1],0,nodes.length-1)||e[0]===e[1])continue;const a=positions[e[0]],b=positions[e[1]],dx=b[0]-a[0],dy=b[1]-a[1],d=Math.hypot(dx,dy);g.append(svg("line",{x1:a[0]+dx*10/d,y1:a[1]+dy*10/d,x2:b[0]-dx*12/d,y2:b[1]-dy*12/d,stroke:"#8396a6","stroke-opacity":.6,"marker-end":"url(#"+id+")"}));}
 nodes.forEach((url,i)=>{const [cx,cy]=positions[i],c=svg("circle",{cx,cy,r:i===0?13:9,fill:CHAT_COLORS[i===0?0:1]});const tip=svg("title");tip.textContent=String(url);c.append(tip);g.append(c);chatSvgText(g,cx,cy+4,String(i+1),{"text-anchor":"middle",fill:"#fff","font-size":10});});
 figure.append(text("figcaption","Subgrafo dirigido · "+nodes.length+" URL"),g,chatDetails("Páginas del diagrama",chatResultTable({columns:["Nodo","URL"],rows:nodes.map((url,i)=>[i+1,url])})));
 if(value.has_next)figure.append(text("p","Vecindario limitado; no representa todos los enlaces.","muted"));return figure;
}
function chatRichBlocks(blocks){
 const root=text("div",null,"chat-rich-blocks");if(!Array.isArray(blocks)||blocks.length>12)return root;
 for(const block of blocks){if(block?.type==="markdown")root.append(chatMarkdown(block.content));else if(block?.type==="result"){
   const value=block.value;if(!value||typeof value!=="object")continue;
   if(value.kind==="chart")root.append(chatChart(value));else if(value.kind==="diagram")root.append(chatDiagram(value));else if(value.kind==="table"){
    root.append(chatResultTable(value));if(value.has_next||value.source_truncated)root.append(text("p","Resultado limitado: no equivale al conjunto completo.","muted"));
    const coverageNote=chatCoverageNote(value),seriesNote=chatSeriesNote(value);if(coverageNote)root.append(text("small",coverageNote,"muted"));if(seriesNote)root.append(text("small",seriesNote,"muted"));
    if(Number.isFinite(value.input_rows))root.append(text("small","Estadística sobre "+value.input_rows+" filas devueltas.","muted"));
   }else root.append(chatDetails("Resultado",text("pre",JSON.stringify(value,null,2))));
  }}return root;
}
function chatDetails(label,content){const d=text("details",null,"chat-detail");d.append(text("summary",label),content);return d;}
function renderChatTurn(question,result){
 const turn=text("article",null,"chat-turn"),user=text("div",null,"chat-user"),assistant=text("div",null,"chat-assistant");user.append(chatMarkdown(question));if(Array.isArray(result.blocks))assistant.append(chatRichBlocks(result.blocks));else assistant.append(chatMarkdown(result.answer));turn.append(user,assistant);$("chat-results").append(turn);
 const data=result.data;
 if(Array.isArray(data?.items)){const id="chat-table-"+(++chatCounter),target=text("div",null,"analysis-table");target.id=id;assistant.append(target);
  const isQuery=data.group==="query";table(id,[...(isQuery?["Consulta","Longitud"]:["Grupo o página"]),"Clics","Impr.","CTR","Posición"],data.items.map(row=>[row.key,...(isQuery?[queryWordCount(String(row.key))]:[]),...metricCells(row)]));
 }else if(data?.current&&data?.previous){const id="chat-table-"+(++chatCounter),target=text("div",null,"analysis-table");target.id=id;assistant.append(target);table(id,["Periodo","Clics","Impr.","CTR","Posición"],[data.previous,data.current].map(row=>[row.start+" / "+row.end,...metricCells(row)]));assistant.append(text("p",data.comparable_coverage?"Cobertura comparable.":"Cobertura no comparable; diferencias omitidas.","muted"));if(data.comparable_coverage&&data.delta)assistant.append(chatDetails("Diferencias",text("pre",JSON.stringify(data.delta,null,2))));}
 else if(Array.isArray(data?.documents)){for(const item of data.documents){const block=text("div",null,"notice");block.append(text("strong",item.url),text("p",item.excerpt),text("small",item.fetched_at+" · SHA-256 "+item.content_hash+(item.truncated?" · Texto truncado":"")));assistant.append(block);}if(!data.documents.length)assistant.append(text("p","No hay coincidencias.","muted"));}
 else if(data?.coverage&&Number.isFinite(data.pages))assistant.append(metricGrid([["Páginas",fmt(data.pages)],["Enlaces",fmt(data.links)],["Errores",fmt(data.error_pages)],["Observadas",fmt(data.coverage.observed)]]));
 else if(data)assistant.append(chatDetails("Datos",text("pre",JSON.stringify(data,null,2))));
 const chips=text("div",null,"chat-chips"),metadata=text("div");metadata.append(text("p",[result.provider,result.model,result.cached?"Caché del plan":result.cost_nanos===null?"Coste desconocido":Number.isFinite(result.cost_nanos)?"Coste API estimado $"+(result.cost_nanos/1e9).toFixed(6):null].filter(Boolean).join(" · ")));
 const coverageNote=chatCoverageNote(data),seriesNote=chatSeriesNote(data);if(coverageNote)metadata.append(text("p",coverageNote+(data.has_next?" · Resultados limitados":"")));if(seriesNote)assistant.append(text("p",seriesNote,"muted"));
 if(result.usage)metadata.append(text("pre",JSON.stringify(result.usage,null,2)));
 chips.append(chatDetails(result.cached?"Caché":"Detalles",metadata));
 if(result.plan)chips.append(chatDetails("Plan",text("pre",JSON.stringify(result.plan,null,2))));
 if(Array.isArray(result.tools))chips.append(chatDetails("Herramientas ("+result.tools.length+")",text("pre",JSON.stringify(result.tools,null,2))));
 if(Array.isArray(result.warnings)&&result.warnings.length){const notes=text("div");for(const w of result.warnings)notes.append(text("p",w));chips.append(chatDetails("Avisos ("+result.warnings.length+")",notes));}
 assistant.append(chips);
}
function scrollChat(){const sc=$("chat-scroll");sc.scrollTop=sc.scrollHeight;}
function drawChat(){const root=$("chat-results");root.replaceChildren();for(const t of chatTurns){try{renderChatTurn(t.question,t.result);}catch{root.append(text("p","No se pudo recuperar una respuesta local.","muted"));}}
 if(chatPending){const pending=text("article",null,"chat-turn"),q=text("div",null,"chat-user"),thinking=text("p",null,"chat-thinking"),spinner=text("span",null,"chat-spinner");spinner.setAttribute("aria-hidden","true");thinking.setAttribute("role","status");thinking.append(spinner,text("span","Analizando…"));q.append(chatMarkdown(chatPending));pending.append(q,thinking);root.append(pending);}
 $("chat-empty").hidden=!!(chatTurns.length||chatPending);$("chat-examples").hidden=!chatTurns.length;scrollChat();
}
function chatNotice(value){$("chat-message").textContent=value;$("chat-message").hidden=!value;}
function syncChat(){
 const scope=chatAdapter.scope(),key=scope?JSON.stringify(scope):null;
 if(key!==chatScopeKey){chatEpoch++;chatScopeKey=key;chatPending=null;chatTurns=chatStoredTurns(key?chatMemory[key]?.turns:null);$("chat-question").value="";chatNotice("");drawChat();}
 $("chat-scope").textContent=chatAdapter.label();const cloud=$("chat-provider").value==="openai";
 $("chat-cloud-label").hidden=!cloud;$("chat-advanced-label").hidden=!chatIsServer;
 $("chat-use-page").hidden=!chatIsServer;$("chat-use-page").disabled=chatBusy||!byId.get(selected);$("chat-character-count").textContent=$("chat-question").value.length+" / 1500";
 $("chat-cloud-text").textContent=$("chat-advanced").checked?"Autorizar pregunta, historial y resultados acotados a OpenAI":"Autorizar pregunta e historial a OpenAI";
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
 result.data={group,items:rows.slice(0,group==="day"?500:10),coverage:analytics.coverage,requested_days:analytics.days,has_next:rows.length>(group==="day"?500:10)};result.answer=rows.length?"**Resultados del intervalo seleccionado** · "+metricLabels[sort]+".":"No hay filas visibles para esta consulta.";result.warnings=["Consulta local por reglas, sin modelo de IA ni filtros de texto libre. Filas visibles de Search Console; los días ausentes no son ceros."];if(/gr[aá]fic|chart|plot/.test(q)&&result.data.items.length&&group!=="total"){const items=result.data.items;result.blocks=[{type:"markdown",content:result.answer},{type:"result",ref:"local",value:{kind:"chart",chart_type:group==="day"?"line":"bar",title:metricLabels[sort],x_label:group==="day"?"Fecha":group==="page"?"Página":"Consulta",x:items.map(r=>r.key),series:[{label:metricLabels[sort],values:items.map(r=>r[sort])}],has_next:result.data.has_next,daily:group==="day",coverage:result.data.coverage,requested_days:result.data.requested_days}}];result.data=null;}return result;
}
let chatAdapter={scope:()=>graph?["offline",graph.site,graph.crawl_id,analytics?.property??null,analytics?.start??null,analytics?.end??null]:null,label:()=>graph?graph.site+" · "+(analytics?analytics.start+" / "+analytics.end:"Solo estructura"):"Carga un grafo.",ready:()=>!!graph,request:async(q,h)=>offlineChat(q,h),after:async()=>{}};
if(!chatIsServer){const opt=text("option","Local · sin IA");opt.value="offline";$("chat-provider").replaceChildren(opt);$("chat-budget").textContent="Sin llamadas a modelos";$("chat-mode-note").textContent="Modo autónomo: consultas locales predefinidas, sin modelo de IA.";}
const chatPrompts=["¿Cuáles son las consultas con más clics?","¿Qué páginas tienen más impresiones?","Muestra la evolución diaria","Resume la estructura del grafo",...(chatIsServer?["Compara el rendimiento con el periodo anterior"]:["Muestra una gráfica de la evolución diaria"])];
for(const id of ["chat-starters","chat-more-starters"]){for(const prompt of chatPrompts){const b=text("button",prompt);b.type="button";b.addEventListener("click",()=>{$("chat-question").value=prompt;$("chat-question").focus();syncChat();});$(id).append(b);}}
$("chat-advanced").addEventListener("change",syncChat);
$("chat-provider").addEventListener("change",syncChat);$("chat-cloud").addEventListener("change",syncChat);$("chat-question").addEventListener("input",syncChat);
$("chat-use-page").addEventListener("click",()=>{const t=$("chat-question"),url=byId.get(selected)?.url;if(!url)return;const insertion=(t.selectionStart>0&&!/\s/.test(t.value[t.selectionStart-1])?" ":"")+url;if(t.value.length-(t.selectionEnd-t.selectionStart)+insertion.length>t.maxLength){chatNotice("La URL no cabe en la pregunta. Acorta el texto e inténtalo de nuevo.");return;}t.setRangeText(insertion,t.selectionStart,t.selectionEnd,"end");chatNotice("");t.focus();syncChat();});
$("chat-clear").addEventListener("click",()=>{chatEpoch++;chatTurns=[];chatPending=null;$("chat-question").value="";chatNotice("");persistChat();drawChat();syncChat();});
$("chat-clear-all").addEventListener("click",()=>{$("chat-clear").click();chatMemory={};try{localStorage.removeItem(CHAT_STORE);}catch{}chatNotice("Historiales locales eliminados.");});
$("chat-remember").addEventListener("change",()=>{chatRemember=$("chat-remember").checked;try{localStorage.setItem(CHAT_PREF,String(chatRemember));if(!chatRemember)localStorage.removeItem(CHAT_STORE);}catch{chatStorageOK=false;}persistChat();syncChat();});
for(const [id,marker] of [["chat-bold","**"],["chat-code","\x60"]])$(id).addEventListener("click",()=>{const t=$("chat-question"),start=t.selectionStart,end=t.selectionEnd;if(t.value.length+2*marker.length>1500)return;t.setRangeText(marker+t.value.slice(start,end)+marker,start,end,"select");t.setSelectionRange(start+marker.length,end+marker.length);t.focus();syncChat();});
$("chat-question").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!$("chat-send").disabled)$("chat-send").click();}});
$("chat-send").addEventListener("click",async()=>{
 if($("chat-send").disabled)return;
 const q=$("chat-question").value.trim(),history=chatContext(),provider=$("chat-provider").value,cloud=$("chat-cloud").checked,epoch=chatEpoch;
 chatBusy=true;chatPending=q;$("chat-question").value="";chatNotice("");drawChat();syncChat();
 try{const result=await chatAdapter.request(q,history,provider,cloud);if(epoch===chatEpoch){const saved={...result,plan:compactChatPlan(result.plan)};if(chatBytes(saved)>CHAT_ENTRY_BYTES){saved.data=null;if(Array.isArray(saved.blocks))saved.blocks=[{type:"markdown",content:"Resultado extenso no conservado en el historial local."}];saved.warnings=[...(saved.warnings||[]),"Resultado extenso: datos no conservados en el historial local."];}chatTurns.push({question:q,result:saved});chatTurns=chatTurns.slice(-CHAT_TURNS);chatPending=null;persistChat();drawChat();if((saved.data===null&&result.data)||(saved.blocks!==result.blocks&&result.blocks)){$("chat-results").lastElementChild.remove();renderChatTurn(q,result);scrollChat();}}}
 catch(e){if(epoch===chatEpoch){$("chat-question").value=q;chatPending=null;drawChat();chatNotice(e instanceof Error?e.message:"No se pudo consultar.");}}
 finally{chatBusy=false;syncChat();await chatAdapter.after();}
});
