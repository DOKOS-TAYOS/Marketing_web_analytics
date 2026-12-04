// Real Chromium file:// interaction via its local DevTools protocol.
// No browser automation package, external website, or network resource is used.
import {spawn} from "node:child_process";
import {readFile, writeFile, mkdir} from "node:fs/promises";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
const [browser, html, root, screenshots]=process.argv.slice(2);
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function run(width,height){
 const profile=join(root,"profile-"+width);await mkdir(profile);
 const chrome=spawn(browser,["--headless","--disable-background-networking","--disable-component-update","--no-first-run","--no-default-browser-check","--remote-debugging-port=0","--user-data-dir="+profile,"--window-size="+width+","+height,"about:blank"],{stdio:"ignore"});
 let ws;
 try{
  let port;for(let i=0;i<100;i++){try{port=(await readFile(join(profile,"DevToolsActivePort"),"utf8")).split("\n")[0];break;}catch{await sleep(50);}}
  if(!port)throw Error("DevTools port missing");
  const targets=await (await fetch("http://127.0.0.1:"+port+"/json/list")).json();
  ws=new WebSocket(targets.find(t=>t.type==="page").webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{ws.addEventListener("open",resolve,{once:true});ws.addEventListener("error",reject,{once:true});});
  let id=0;const pending=new Map(),errors=[];
  ws.addEventListener("message",ev=>{const message=JSON.parse(ev.data);if(message.id){const p=pending.get(message.id);if(p){pending.delete(message.id);clearTimeout(p.timer);if(message.error)p.reject(Error(message.error.message));else p.resolve(message.result);}}else if(message.method==="Runtime.exceptionThrown")errors.push(message.params.exceptionDetails.text);});
  function send(method,params={}){return new Promise((resolve,reject)=>{const key=++id,timer=setTimeout(()=>{pending.delete(key);reject(Error("CDP timeout: "+method));},15000);pending.set(key,{resolve,reject,timer});ws.send(JSON.stringify({id:key,method,params}));});}
  async function evaluate(expression){const r=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value;}
  async function check(expression,message){if(!await evaluate(expression))throw Error(message);}
  await send("Runtime.enable");await send("Page.enable");await send("DOM.enable");
  await send("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false});
  await send("Page.navigate",{url:pathToFileURL(html).href});
  for(let i=0;i<100;i++){if(await evaluate("document.readyState==='complete'&&typeof loadGraph==='function'"))break;await sleep(50);}
  await check("typeof loadGraph==='function'","application not initialized");
  async function upload(id,file){
   const {root}=await send("DOM.getDocument");const {nodeId}=await send("DOM.querySelector",{nodeId:root.nodeId,selector:"#"+id});
   await send("DOM.setFileInputFiles",{nodeId,files:[file]});
   for(let i=0;i<200;i++){if(await evaluate("!document.getElementById("+JSON.stringify(id)+").disabled"))break;await sleep(50);}
   await check("!document.getElementById("+JSON.stringify(id)+").disabled","file load timeout "+id);
   if(await evaluate("document.getElementById('status').dataset.error==='true'"))throw Error(await evaluate("document.getElementById('status').textContent"));
  }
  await upload("graph-file",join(root,"demo","graph.json"));
  await check("!$('workspace').hidden&&$('nodes').querySelectorAll('circle').length===6","JSON load");
  await check("$('edges').querySelectorAll('path').length>0&&$('nodes').querySelector('.selected')!==null","graph and seed");
  await check("$('labels').querySelectorAll('text').length>=3","small graph labels");
  const product="[...$('nodes').querySelectorAll('circle')].find(n=>n.getAttribute('aria-label').endsWith('/products'))";
  await evaluate(product+".dispatchEvent(new PointerEvent('pointerenter',{clientX:500,clientY:300}))");
  await check("!$('hover').hidden&&$('hover').textContent.includes('Products')","hover contents");
  await evaluate(product+".dispatchEvent(new PointerEvent('pointerleave'))");
  await check("$('hover').hidden","hover dismissed");
  await evaluate(product+".dispatchEvent(new MouseEvent('click'))");
  await check("$('selected').textContent.includes('Products')","graph selection");
  // Real pointer input through CDP, including coordinate conversion and capture.
  await evaluate("$('map').scrollIntoView({block:'center'});");
  const nodeScreen=await evaluate("(()=>{const n="+product+",r=n.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()");
  await check("document.elementFromPoint("+nodeScreen.x+","+nodeScreen.y+")==="+product,"drag target is visible and hit-testable");
  const oldX=await evaluate(product+".getAttribute('cx')");
  const oldEdges=await evaluate("$('edges').innerHTML");
  await send("Input.dispatchMouseEvent",{type:"mouseMoved",x:nodeScreen.x,y:nodeScreen.y});
  await send("Input.dispatchMouseEvent",{type:"mousePressed",x:nodeScreen.x,y:nodeScreen.y,button:"left",buttons:1,clickCount:1});
  await check("drag?.id==="+product+".dataset.id","pointer press starts intended drag");
  await send("Input.dispatchMouseEvent",{type:"mouseMoved",x:nodeScreen.x+35,y:nodeScreen.y+24,button:"left",buttons:1});
  await send("Input.dispatchMouseEvent",{type:"mouseReleased",x:nodeScreen.x+35,y:nodeScreen.y+24,button:"left",buttons:0,clickCount:1});
  await check(product+".getAttribute('cx')!=="+JSON.stringify(oldX),"pointer drag changes node position");
  await check("$('edges').innerHTML!=="+JSON.stringify(oldEdges),"drag updates edges");
  await check(product+".classList.contains('pinned')","manual position indicator");
  const movedX=await evaluate(product+".getAttribute('cx')");
  await evaluate("$('size').value='uniform';$('size').dispatchEvent(new Event('change'))");
  await check(product+".getAttribute('cx')==="+JSON.stringify(movedX),"manual position survives size change");
  await evaluate("$('node-color').value='status';$('node-color').dispatchEvent(new Event('change'))");
  await check("$('section-legend').hidden","status color mode");
  await evaluate("$('node-color').value='section';$('node-color').dispatchEvent(new Event('change'))");
  await check("!$('section-legend').hidden&&"+product+".classList.contains('section-colored')","section color mode");
  await evaluate(product+".dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',shiftKey:true}))");
  await check(product+".getAttribute('cx')!=="+JSON.stringify(movedX),"keyboard node movement");
  await evaluate("$('reset-layout').click()");
  await check("manualPositions.size===0&&!"+product+".classList.contains('pinned')","reset layout");
  await evaluate("$('size').value='links';$('size').dispatchEvent(new Event('change'));$('fit').click()");
  const wheelView=await evaluate("view.join(' ')");
  await evaluate("$('map').dispatchEvent(new WheelEvent('wheel',{deltaY:30,cancelable:true}))");
  await check("view.join(' ')!=="+JSON.stringify(wheelView),"plain wheel pans map");
  await evaluate("$('fit').click()");
  const symbols=await evaluate("(()=>{const n="+product+",m=$('map').getScreenCTM();return {diameter:n.getBoundingClientRect().width,arrow:Number($('arrow').getAttribute('markerWidth'))*m.a};})()");
  const oldRadius=await evaluate(product+".r.baseVal.value");
  await evaluate("$('zoom-slider').value=200;$('zoom-slider').dispatchEvent(new Event('input'))");
  const checkSymbols=async()=>check("(()=>{const n="+product+",m=$('map').getScreenCTM(),a=$('edges').firstElementChild;return Math.abs(n.getBoundingClientRect().width-"+symbols.diameter+")<.1&&Math.abs(Number($('arrow').getAttribute('markerWidth'))*m.a-"+symbols.arrow+")<.1&&getComputedStyle(n).vectorEffect==='non-scaling-stroke'&&getComputedStyle(a).vectorEffect==='non-scaling-stroke';})()","constant screen-space node, outline, edge and arrow sizes");
  await checkSymbols();
  await check("Math.abs("+product+".r.baseVal.value*2-"+oldRadius+")<.001","inverse-radius compensation");
  await evaluate("$('zoom-out').click()");await checkSymbols();
  await evaluate("$('zoom-in').click()");await checkSymbols();
  await evaluate("$('map').dispatchEvent(new WheelEvent('wheel',{deltaY:-100,ctrlKey:true,cancelable:true,clientX:300,clientY:300}))");await checkSymbols();
  await evaluate("$('zoom-slider').value=200;$('zoom-slider').dispatchEvent(new Event('input'))");
  await check("Math.abs(view[2]-homeView[2]/2)<.01","slider controls zoom");
  await evaluate("$('layout-mode').value='force';$('layout-mode').dispatchEvent(new Event('change'));$('layout-mode').value='clusters';$('layout-mode').dispatchEvent(new Event('change'))");
  await check("$('graph-count').textContent.includes('comunidades')","community layout");
  await evaluate("$('hide-downloads').click()");
  await check("hideDownloads&&downloadURL('https://example.com/file.PDF?x=1')&&!downloadURL('https://example.com/news')","download toggle and URL classification");
  await evaluate("$('hide-downloads').click();$('fit').click()");
  if(width>1100){const old=await evaluate("document.querySelector('.left').getBoundingClientRect().width");await evaluate("$('resize-left').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}))");await check("document.querySelector('.left').getBoundingClientRect().width>"+old,"resizable panel");await evaluate("$('fit').click()");}

  const before=await evaluate("$('map').getAttribute('viewBox')");
  await evaluate("$('zoom-in').click()");
  await check("$('map').getAttribute('viewBox')!=="+JSON.stringify(before),"zoom");
  await evaluate("$('fit').click()");await check("$('map').getAttribute('viewBox')==="+JSON.stringify(before),"reset zoom");
  await upload("db-file",join(root,"demo","analytics.sqlite"));
  await check("!$('date-controls').hidden&&analytics!==null","SQLite enabled");
  await evaluate("document.querySelector('[data-tab=analytics]').click()");
  await check("$('inspector').textContent.includes('example product')&&$('inspector').textContent.includes('350')","SQLite query and metrics");
  await evaluate("$('start').value='2026-11-02';$('apply').click()");
  await check("$('inspector').textContent.includes('200')","date filter");
  await evaluate("$('search').value='products';$('search').dispatchEvent(new Event('input'))");
  await check("$('nodes').querySelectorAll('circle').length===1","graph filter");
  await evaluate("$('reset').click()");await check("$('nodes').querySelectorAll('circle').length===6","reset");
  // Analyst views exercise actual visible controls, not only helper functions.
  const show=async name=>evaluate("document.querySelector('[data-view="+name+"]').click()");
  const change=async(id,value)=>evaluate("$("+JSON.stringify(id)+").value="+JSON.stringify(value)+";$("+JSON.stringify(id)+").dispatchEvent(new Event('change'))");
  const input=async(id,value)=>evaluate("$("+JSON.stringify(id)+").value="+JSON.stringify(value)+";$("+JSON.stringify(id)+").dispatchEvent(new Event('input'))");
  await show("hierarchy");
  await check("hierarchyGroups([]).pages===6&&hierarchyGroups([]).groups.length===1","complete hierarchy root");
  await check("$('hierarchy-map').querySelectorAll('svg,path').length===0&&$('hierarchy-map').querySelectorAll('details').length===1","tree contains no hyperlink cross-edges");
  await evaluate("$('hierarchy-map').querySelector('details').open=true");
  await evaluate("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
  await check("$('hierarchy-map').querySelectorAll('details').length>1","expand host into nested tree");
  await evaluate("$('hierarchy-table').querySelector('button').click()");
  await check("hierarchyPrefix.length===1&&hierarchyGroups(hierarchyPrefix).groups.length===6&&hierarchyGroups(hierarchyPrefix).links.length===4","real grouped links");
  await evaluate("[...$('hierarchy-table').querySelectorAll('button')].find(b=>b.textContent==='products').click()");
  await check("hierarchyPrefix.length===2&&hierarchyGroups(hierarchyPrefix).groups[0].leaf","expand section");
  await evaluate("$('hierarchy-up').click()");
  await check("hierarchyPrefix.length===1","collapse section");
  await evaluate("$('hierarchy-root').click()");
  await check("hierarchyPrefix.length===0","return to hierarchy root");
  await evaluate("$('hierarchy-visual-mode').click()");
  await check("!$('hierarchy-visual').hidden&&$('hierarchy-map').hidden&&$('sitemap-tree').querySelectorAll('.sitemap-card').length===7","visual sitemap initially shows host and direct children");
  await check("new Set([...$('sitemap-tree').querySelectorAll('.sitemap-root > li > .sitemap-children > li > .sitemap-card')].map(b=>b.style.getPropertyValue('--card-color'))).size>1","distinct branch colors");
  await check("document.documentElement.scrollWidth<=innerWidth+2","visual sitemap scrolls internally");
  await evaluate("[...$('sitemap-tree').querySelectorAll('.sitemap-card')].find(b=>b.textContent.includes('products')).click()");
  await check("$('sitemap-tree').querySelectorAll('.sitemap-card').length===8&&$('sitemap-tree').querySelectorAll('.sitemap-children').length===2","expand only selected branch");
  await evaluate("[...$('sitemap-tree').querySelectorAll('.sitemap-card')].find(b=>b.textContent.includes('products')).focus()");
  await check("$('sitemap-info').textContent.includes('products')","visual card focus shows details");
  await evaluate("$('sitemap-collapse').click()");
  await check("$('sitemap-tree').querySelectorAll('.sitemap-card').length===1","collapse descendants");
  await evaluate("$('sitemap-larger').click()");
  await check("$('sitemap-zoom').textContent==='110%'","visual card size control");
  await evaluate("(()=>{const root=$('sitemap-tree'),list=text('ul',null,'sitemap-root'),g={label:'Test',parts:[],pages:220,observed:220,errors:0,metricPages:0};root.replaceChildren(list);list.append(sitemapCard(g,'#315ba9',Array.from({length:220},(_,i)=>({label:'Page '+i,leaf:true,pages:1,observed:1,errors:0,metricPages:0})),true));list.querySelector('.sitemap-card').click();})()");
  await check("$('sitemap-tree').querySelectorAll('.sitemap-card').length===11","branch initially bounded to ten children");
  await evaluate("for(let i=0;i<25;i++)$('sitemap-tree').querySelector('.sitemap-more button')?.click()");
  await check("$('sitemap-tree').querySelectorAll('.sitemap-card').length===180&&$('sitemap-tree').querySelector('.sitemap-more')!==null","global card limit and remaining children");
  await evaluate("$('sitemap-collapse').click();$('sitemap-reset-size').click()");
  await evaluate("$('hierarchy-list-mode').click()");
  await check("!$('hierarchy-map').hidden&&$('hierarchy-visual').hidden","return to outline");
  await check("document.querySelectorAll('.context-help').length>=8&&document.querySelector('.help-button').getAttribute('aria-describedby')!==null","contextual accessible help");
  await show("pages");
  await check("!$('analysis-pages').hidden&&$('workspace').hidden","page ranking view");
  await check("$('rank-table').querySelector('tbody tr').textContent.includes('/guide')","ranked by clicks");
  await evaluate("$('rank-table').querySelectorAll('th button')[5].click()");
  await check("$('rank-table').querySelectorAll('th')[5].getAttribute('aria-sort')==='ascending'","rank header ascending");
  await evaluate("$('rank-table').querySelectorAll('th button')[5].click()");
  await check("$('rank-table').querySelectorAll('th')[5].getAttribute('aria-sort')==='descending'","rank header descending");
  await change("rank-sort","impressions");
  await check("$('rank-table').querySelector('tbody tr').textContent.includes('/products')","ranked by impressions");
  for(const order of ["ctr","position","incoming","outgoing","depth","url"])await change("rank-sort",order);
  const pageWidths=await evaluate("Array.from($('rank-table').querySelectorAll('th'),n=>n.getBoundingClientRect().width)");
  await change("rank-state","unmatched");
  await check("JSON.stringify(Array.from($('rank-table').querySelectorAll('th'),n=>n.getBoundingClientRect().width))==="+JSON.stringify(JSON.stringify(pageWidths)),"page column widths stable after filtering");
  await change("rank-sort","url");
  await check("JSON.stringify(Array.from($('rank-table').querySelectorAll('th'),n=>n.getBoundingClientRect().width))==="+JSON.stringify(JSON.stringify(pageWidths)),"page column widths stable after sorting");
  await check("$('rank-table').querySelectorAll('tbody tr').length===1&&$('rank-table').textContent.includes('not-in-graph')","unmatched page");
  await change("rank-state","error");await check("$('rank-table').textContent.includes('/gone')","error filter");
  await change("rank-state","all");await input("rank-search","nonsense");
  await check("$('rank-table').querySelectorAll('tbody tr').length===0","empty ranking");
  await input("rank-search","");await change("rank-sort","clicks");
  await show("terms");await check("$('term-table').querySelectorAll('tbody tr').length===3","query ranking");
  const termWidths=await evaluate("Array.from($('term-table').querySelectorAll('th'),n=>n.getBoundingClientRect().width)");
  await check("queryWordCount('')===0&&queryWordCount('  visión   artificial  ')===2&&queryWordCount('C++')===1","word count semantics");
  await check("Array.from($('term-table').querySelectorAll('tbody tr')).every(tr=>Number(tr.cells[1].textContent)===queryWordCount(tr.cells[0].textContent))","query length column");
  await evaluate("$('term-table').querySelectorAll('th button')[1].click()");
  await check("$('term-table').querySelectorAll('th')[1].getAttribute('aria-sort')==='descending'&&termRows().every((r,i,rows)=>i===0||rows[i-1].length>=r.length)","query length descending");
  await evaluate("$('term-table').querySelectorAll('th button')[1].click()");
  await check("$('term-table').querySelectorAll('th')[1].getAttribute('aria-sort')==='ascending'&&termRows().every((r,i,rows)=>i===0||rows[i-1].length<=r.length)","query length ascending");
  await check("tableExportData('terms').headers[1]==='query_word_count'&&tableExportData('terms').rows.every(r=>r[1]===queryWordCount(r[0]))","numeric query length export");
  await change("term-sort","impressions");
  await input("term-page-input","products");
  await check("!$('top-page-scope').hidden&&$('page-suggestions').textContent.includes('/products')","top page suggestions");
  await evaluate("$('page-suggestions').querySelector('button').click()");
  await check("termRows().length===1&&termRows()[0].term==='example product'","single page query scope");
  await check("JSON.stringify(Array.from($('term-table').querySelectorAll('th'),n=>n.getBoundingClientRect().width))==="+JSON.stringify(JSON.stringify(termWidths)),"query column widths stable after filtering");
  await input("term-page-input","https://example.com/guide");await evaluate("$('term-page-add').click()");
  await check("termScope.size===2&&termRows().length===2","multiple page query scope");
  await evaluate("$('term-page-clear').click()");
  await check("termRows().length===3","clear URL scope");
  await evaluate("$('term-table').querySelectorAll('th button')[0].click()");
  await check("$('term-table').querySelectorAll('th')[0].getAttribute('aria-sort')==='ascending'","query sortable header");
  await change("term-overlap","shared");await check("$('term-table').querySelectorAll('tbody tr').length===0","shared filter empty");
  await change("term-overlap","all");
  for(const order of ["clicks","ctr","position","pages","impressions"])await change("term-sort",order);
  await input("term-search","product");
  await evaluate("$('term-table').querySelector('tbody button').click()");
  await check("$('term-detail').textContent.includes('/products')","query drilldown");
  await input("term-search","");
  await evaluate("$('term-detail').querySelector('button').click()");
  await check("!$('analysis-history').hidden&&$('history-scope').value==='term'","term history navigation");
  await check("$('history-chart').querySelectorAll('circle').length===1","active one-day series");
  await input("start","2026-11-01");await evaluate("$('apply').click()");
  await check("$('history-chart').querySelectorAll('circle').length===2","two historical days");
  for(const key of ["impressions","ctr","position","clicks"])await change("history-metric",key);
  await change("history-scope","all");await check("historyRows().length===2&&historyRows()[0].metrics.impressions===260","all property rows including unmatched");
  await change("history-scope","page");await change("history-scope","term");
  await change("history-scope","compare");
  await input("history-page-input","https://example.com/products");await evaluate("$('history-page-add').click()");
  await input("history-term-input","example product");await evaluate("$('history-term-add').click()");
  await check("comparisonSeries.length===2&&$('history-chart').querySelectorAll('circle').length===4&&selectedHistory().length===2","multiple history series");
  await input("history-page-input","https://example.com/products");await input("history-term-input","example product");
  await evaluate("$('history-pair-add').click()");
  await check("comparisonSeries.length===3&&selectedHistory()[2].rows[0].metrics.impressions===150&&selectedHistory()[2].rows[1].metrics.impressions===200","exact URL-query pair");
  await evaluate("termScope.add('https://example.com/guide');renderHistory()");
  await check("selectedHistory()[2].rows[0].metrics.impressions===150&&historyRows('pair','example product','https://example.com/guide').every(r=>r.metrics===null)","pair independent of global term scope");
  await evaluate("termScope.clear();renderHistory()");
  await check("calculate(db,analytics.property,'2025-10-01','2026-11-02').analytics.days>366","long viewer interval");
  await evaluate("$('history-clear').click()");
  await change("history-scope","breakdown");await input("breakdown-page","https://example.com/products");await evaluate("$('breakdown-apply').click()");
  await check("selectedHistory().length===2&&selectedHistory()[0].rows[0].metrics.impressions===150&&selectedHistory()[1].rows[0].metrics.impressions===150","page breakdown total and exact query");
  await evaluate("$('breakdown-terms').querySelector('input[type=checkbox]').click()");
  await check("selectedHistory().length===1","breakdown query toggles");
  await change("history-scope","compare");
  await check("comparisonSeries.length===0","clear series");
  await change("history-scope","term");
  await show("routes");
  await input("route-from","https://example.com/");await input("route-to","https://example.com/guide");
  await evaluate("$('route-run').click()");
  await check("lastRoute.distance===2&&$('route-result').querySelectorAll('li').length===3","minimum directed route");
  await evaluate("$('route-result').querySelector('button').click()");
  await check("!$('workspace').hidden&&routeMap.nodes.length===3&&$('nodes').querySelectorAll('circle').length===3","route map");
  await evaluate("$('exit-route-map').click()");await check("routeMap===null&&$('nodes').querySelectorAll('circle').length===6","exit route map");
  await show("routes");await input("route-from","https://example.com/guide");await input("route-to","https://example.com/");await evaluate("$('route-run').click()");
  await check("lastRoute===null&&$('route-result').textContent.includes('No existe')","unreachable direction");
  await change("route-mode","undirected");await evaluate("$('route-run').click()");
  await check("lastRoute.distance===2&&lastRoute.steps.some(s=>!s.forward)","reverse steps");
  await input("route-from","https://example.com/");await evaluate("$('route-run').click()");await check("lastRoute.distance===0","same endpoint");
  await evaluate("$('route-clear').click()");await check("lastRoute===null","clear route");
  await show("audit");await check("$('audit-table').querySelectorAll('tbody tr').length>0","audit rows");
  await change("audit-kind","http");await check("$('audit-table').textContent.includes('/gone')","linked error audit");
  for(const k of ["unreachable","no-incoming","deep","title","description","h1","ctr","all"])await change("audit-kind",k);
  await show("reports");await check("reportData().analytics.totals.impressions===570&&$('report-content').textContent.includes('Indicios')","report totals");
  await check("csvText(['x'],[['=1+1']]).includes(\"'=1+1\")","formula text safe");
  if(width===1440){
   await evaluate("buildPrintReport()");
   await check("$('print-report').querySelectorAll('svg').length>=4&&$('print-report').textContent.includes('Páginas con más clics')","visual report contents");
   const pdf=await send("Page.printToPDF",{printBackground:true,preferCSSPageSize:true});
   const bytes=Buffer.from(pdf.data,"base64");if(bytes.subarray(0,5).toString()!=="%PDF-"||bytes.length<10000)throw Error("PDF export");
   await writeFile(join(screenshots,"analyst-report.pdf"),bytes);
   const downloads=join(root,"downloads");await mkdir(downloads);
   await send("Page.setDownloadBehavior",{behavior:"allow",downloadPath:downloads});
   await evaluate("$('report-json').click();$('report-pages').click();$('report-terms').click();$('report-history').click();$('report-audit').click()");
   let report;for(let i=0;i<100;i++){try{report=JSON.parse(await readFile(join(downloads,"seo-summary.json"),"utf8"));await readFile(join(downloads,"pages.csv"));await readFile(join(downloads,"terms.csv"));await readFile(join(downloads,"history.csv"));await readFile(join(downloads,"audit.csv"));break;}catch{await sleep(50);}}
   if(!report||report.analytics.totals.impressions!==570)throw Error("downloaded report");
   if(!(await readFile(join(downloads,"pages.csv"),"utf8")).includes("not-in-graph"))throw Error("downloaded unmatched URL");
   if(!(await readFile(join(downloads,"terms.csv"),"utf8")).includes("example product"))throw Error("downloaded queries");
   await evaluate("addSeries('page','https://example.com/products');addSeries('term','example guide')");
   await evaluate("$('report-pages-xlsx').click();$('report-terms-xlsx').click();$('report-history-xlsx').click();$('report-audit-xlsx').click();$('report-docx').click()");
   const safety=await evaluate("Array.from(officeWorkbook({headers:['query','clicks'],rows:[['=1+1',3],['a & <b>',0]],contextHeaders:['property'],context:['test']}))");
   await writeFile(join(screenshots,"text-safety.xlsx"),Buffer.from(safety));
   for(const name of ["pages.xlsx","terms.xlsx","history.xlsx","audit.xlsx","seo-report.docx"]){
    let data=null;for(let i=0;i<100;i++){try{data=await readFile(join(downloads,name));break;}catch{await sleep(50);}}
    if(!data||data.subarray(0,4).toString("hex")!=="504b0304")throw Error("Office download: "+name);
    await writeFile(join(screenshots,name),data);
   }
   for(const name of ["hierarchy","pages","terms","history","routes","audit","reports"]){await show(name);if(name==="routes"){await input("route-to","https://example.com/guide");await evaluate("$('route-run').click()");}const {data}=await send("Page.captureScreenshot",{format:"png"});await writeFile(join(screenshots,"analyst-"+name+".png"),Buffer.from(data,"base64"));}
  }
  await show("explore");
  await upload("graph-file",join(root,"replacement.json"));
  await check("$('nodes').querySelectorAll('circle').length===2&&$('selected').textContent.includes('Replacement')","replace JSON");
  await check("!$('date-controls').hidden","retain SQLite on graph reload");
  await evaluate("$('clear-db').click()");await check("$('date-controls').hidden","detach SQLite");
  await upload("graph-file",join(root,"demo","graph.json"));
  await upload("db-file",join(root,"demo","analytics.sqlite"));
  await evaluate(product+".dispatchEvent(new MouseEvent('click'))");
  await check("document.documentElement.scrollWidth<=innerWidth+2","horizontal overflow");
  for(const name of ["pages","terms","history","routes","audit","reports"]){await show(name);await check("document.documentElement.scrollWidth<=innerWidth+2","analysis overflow "+name);}
  await show("explore");
  if(errors.length)throw Error("Runtime exceptions: "+errors.join("; "));
  const {data}=await send("Page.captureScreenshot",{format:"png"});
  await writeFile(join(screenshots,"preview-"+width+".png"),Buffer.from(data,"base64"));
  if(width===1440){
   await upload("graph-file",join(root,"dense.json"));
   await check("$('nodes').querySelectorAll('circle').length===43","dense graph nodes");
   await evaluate("$('clear-db').click()");
   const {data: dense}=await send("Page.captureScreenshot",{format:"png"});
   await writeFile(join(screenshots,"preview-dense.png"),Buffer.from(dense,"base64"));
  }
  console.log("Portable viewer: real JSON + SQLite + hover + replacement + date filters, viewport "+width+"x"+height);
 }finally{ws?.close();chrome.kill();}
}
for(const [w,h] of [[1440,900],[1152,720],[390,844]])await run(w,h);
