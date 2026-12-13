/* Logical page identity, derived from a validated raw graph. No network or writes. */
const PAGE_TRACKING_KEYS=new Set([
 "utm_source","utm_medium","utm_campaign","utm_term","utm_content","utm_id",
 "utm_source_platform","utm_creative_format","utm_marketing_tactic",
 "gclid","dclid","gbraid","wbraid","fbclid","msclkid","_ga","_gl","mc_cid","mc_eid"
]);
function pageURLParts(url){
 // Deliberately avoid browser URL rewriting of path, escapes or query order.
 if(typeof url!=="string"||url.length>8192||!/^[\x21-\x7e]+$/.test(url)||/[\\#]/.test(url))return null;
 const m=/^(https?):\/\/([a-z0-9.-]+)(?::(\d+))?(\/[^?]*)?(\?.*)?$/i.exec(url);
 if(!m)return null;
 const scheme=m[1].toLowerCase(),host=m[2].toLowerCase();
 if(m[3]&&m[3]!== (scheme==="https"?"443":"80"))return null;
 const path=m[4]||"/",query=m[5]||"";
 const fields=query?query.slice(1).split("&"):[];
 const retained=fields.filter(field=>!PAGE_TRACKING_KEYS.has(field.split("=",1)[0].toLowerCase()));
 return {scheme,host,path,query:retained.length?"?"+retained.join("&"):""};
}
function slashNeutral(path){return path.length>1&&path.endsWith("/")&&!path.endsWith("//")?path.slice(0,-1):path;}
function variantKey(url,originAlias=false){
 const p=pageURLParts(url);if(!p)return null;
 return JSON.stringify([originAlias?"":p.scheme,originAlias?p.host.replace(/^www\./,""):p.host,slashNeutral(p.path),p.query]);
}
function permanentPageVariant(a,b){
 const key=variantKey(a,true);if(key!==null&&key===variantKey(b,true))return true;
 const x=pageURLParts(a),y=pageURLParts(b);if(!x||!y||x.host.replace(/^www\./,"")!==y.host.replace(/^www\./,"")||x.query!==y.query)return false;
 // A permanent move retaining a distinctive terminal slug is stronger
 // evidence than redirecting a retired URL to an unrelated section/home.
 const slug=p=>slashNeutral(p).split("/").pop(),leaf=slug(x.path);
 return leaf===slug(y.path)&&/^[a-z0-9][a-z0-9%-]*[a-z][a-z0-9%-]*$/i.test(leaf)&&leaf.length>=8&&
  ![x.path,y.path].some(p=>/\/page\/\d+(?:\/|$)/i.test(p));
}
function livePage(n){return !!n&&n.observed&&n.status===200&&!n.error;}
function samePageMetadata(a,b){
 return livePage(a)&&livePage(b)&&typeof a.title==="string"&&a.title.trim()!==""&&a.title===b.title&&
  a.description===b.description&&a.language===b.language&&JSON.stringify(a.h1??[])===JSON.stringify(b.h1??[]);
}
function samePageLinks(a,b,outgoing){
 const left=outgoing.get(a.id)||[],right=outgoing.get(b.id)||[];
 if(Math.abs(left.length-right.length)>2)return false;
 const targets=new Set();for(const e of left)if(e.target!==a.id&&e.target!==b.id)targets.add(e.target);
 if(!targets.size)return false;
 let count=0;for(const e of right)if(e.target!==a.id&&e.target!==b.id){if(!targets.has(e.target))return false;count++;}
 return count===targets.size;
}
function canonicalPageCompatible(a,b,outgoing){
 if(!samePageMetadata(a,b))return false;
 const x=pageURLParts(a.url),y=pageURLParts(b.url);if(!x||!y||x.host.replace(/^www\./,"")!==y.host.replace(/^www\./,""))return false;
 // A bare flag may be an alternate rendering, but valued parameters can
 // select different content. Never discard unknown valued parameters.
 const bare=q=>/^\?[^=&?]+$/.test(q);
 if(x.query!==y.query&&!((!x.query&&bare(y.query))||(!y.query&&bare(x.query))))return false;
 if(slashNeutral(x.path)!==slashNeutral(y.path)&&[x.path,y.path].some(p=>/\/page\/\d+(?:\/|$)/i.test(p)))return false;
 return samePageLinks(a,b,outgoing);
}
function buildPageIdentity(snapshot,checked,redirects){
 const rawNodes=new Map(snapshot.nodes.map(n=>[n.url,n])),candidates=new Map(),variants=new Map();
 const {outs,ins}=checked;
 for(const n of snapshot.nodes){
  const key=variantKey(n.url);if(key!==null){if(!variants.has(key))variants.set(key,[]);variants.get(key).push(n);}
  if(n.url===snapshot.site)continue;
  // Permanent, unambiguous redirect to a variant or same-slug move. A retired
  // page redirected to an unrelated landing page remains a distinct URL.
  const hops=redirects.get(n.url);
  if([301,308].includes(n.status)&&!n.error&&hops?.size===1){
   const hop=hops.values().next().value,target=rawNodes.get(hop.target);
   if([301,308].includes(hop.status)&&target&&permanentPageVariant(n.url,target.url)&&
      (livePage(target)||[301,308].includes(target.status)))candidates.set(n.url,target.url);
   continue;
  }
  const target=rawNodes.get(n.canonical);
  if(target&&target!==n&&canonicalPageCompatible(n,target,outs))candidates.set(n.url,target.url);
 }
 // Two observed successful syntactic variants without conflicting canonical
 // declarations may also be grouped if their metadata and links agree.
 for(const members of variants.values()){
  if(members.length!==2)continue;
  const [a,b]=members;
  if(candidates.has(a.url)||candidates.has(b.url)||[a,b].some(n=>n.canonical&&n.canonical!==n.url)||
     !samePageMetadata(a,b)||!samePageLinks(a,b,outs))continue;
  const rank=n=>[n.url===snapshot.site?0:1,n.canonical===n.url?0:1,
   pageURLParts(n.url).query===((n.url.match(/\?.*$/)||[])[0]||"")?0:1,
   pageURLParts(n.url).path.endsWith("/")?0:1,n.url];
  const ar=rank(a),br=rank(b);let preferA=false;
  for(let i=0;i<ar.length;i++)if(ar[i]!==br[i]){preferA=ar[i]<br[i];break;}
  const source=preferA?b:a,target=preferA?a:b;
  if(source.url!==snapshot.site)candidates.set(source.url,target.url);
 }
 // Resolve directed chains once, reject cycles and unsuccessful terminals.
 const terminal=new Map(),aliases=new Map();
 for(const source of candidates.keys()){
  let cursor=source;const path=[],seen=new Set();
  while(candidates.has(cursor)&&!terminal.has(cursor)&&!seen.has(cursor)){
   seen.add(cursor);path.push(cursor);cursor=candidates.get(cursor);
  }
  const end=terminal.has(cursor)?terminal.get(cursor):seen.has(cursor)||!livePage(rawNodes.get(cursor))?null:cursor;
  for(const url of path)terminal.set(url,end);
 }
 for(const [url,end] of terminal)if(end!==null&&url!==end)aliases.set(url,end);
 const representative=url=>aliases.get(url)||url,aliasesByPage=new Map(),fallback=new Map();
 for(const [url,end] of aliases){if(!aliasesByPage.has(end))aliasesByPage.set(end,[]);aliasesByPage.get(end).push(url);}
 for(const [key,members] of variants){
  const identities=new Set(members.map(n=>representative(n.url)));
  if(identities.size===1){const url=identities.values().next().value,n=rawNodes.get(url);
   if(livePage(n)&&(!n.canonical||n.canonical===n.url)&&(n.title||n.canonical||n.h1?.length))fallback.set(key,url);
  }
 }
 // Historical analytics may contain an unobserved slash/tracking variant.
 // Associate it only with an unambiguous, successful HTML-like graph page.
 function resolve(url){
  if(rawNodes.has(url))return representative(url);
  const key=variantKey(url);return key===null?url:fallback.get(key)||url;
 }
 const rawIncoming=new Map(snapshot.nodes.map(n=>[n.id,ins.get(n.id).length]));
 if(!aliases.size)return {graph:snapshot,aliases,aliasesByPage,resolve,rawNodes,rawIncoming};
 const ids=new Map(snapshot.nodes.map(n=>[n.id,rawNodes.get(representative(n.url)).id]));
 const nodes=snapshot.nodes.filter(n=>!aliases.has(n.url)).map(n=>{
  const members=aliasesByPage.get(n.url)||[],sources=new Set();
  for(const url of [n.url,...members]){const raw=rawNodes.get(url);if(Array.isArray(raw.discovery_sources))for(const s of raw.discovery_sources)if(typeof s==="string")sources.add(s);}
  return {...n,depth:null,...(sources.size?{discovery_sources:[...sources].sort()}:{} )};
 });
 const edgesBySource=new Map(),edges=[];
 for(const e of snapshot.edges){
  const source=ids.get(e.source),target=ids.get(e.target);
  if(!edgesBySource.has(source))edgesBySource.set(source,new Map());
  const targets=edgesBySource.get(source);let edge=targets.get(target);
  if(!edge){edge={source,target,type:"hyperlink",count:0};targets.set(target,edge);edges.push(edge);}
  edge.count+=e.count;
 }
 const seed=rawNodes.get(snapshot.site).id,depths=new Map([[seed,0]]),queue=[seed];
 for(let i=0;i<queue.length;i++)for(const target of edgesBySource.get(queue[i])?.keys()||[]){
  if(!depths.has(target)){depths.set(target,depths.get(queue[i])+1);queue.push(target);}
 }
 for(const n of nodes)n.depth=depths.get(n.id)??null;
 const graph={...snapshot,nodes,edges,coverage:{observed:nodes.filter(n=>n.observed).length,discovered:nodes.length}};
 return {graph,aliases,aliasesByPage,resolve,rawNodes,rawIncoming};
}
