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
  await upload("graph-file",join(root,"replacement.json"));
  await check("$('nodes').querySelectorAll('circle').length===2&&$('selected').textContent.includes('Replacement')","replace JSON");
  await check("!$('date-controls').hidden","retain SQLite on graph reload");
  await evaluate("$('clear-db').click()");await check("$('date-controls').hidden","detach SQLite");
  await upload("graph-file",join(root,"demo","graph.json"));
  await upload("db-file",join(root,"demo","analytics.sqlite"));
  await evaluate(product+".dispatchEvent(new MouseEvent('click'))");
  await check("document.documentElement.scrollWidth<=innerWidth+2","horizontal overflow");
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
