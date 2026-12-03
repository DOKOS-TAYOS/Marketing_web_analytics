/* Full-snapshot URL hierarchy, separate from the sampled modularity layout. */
let hierarchyPrefix=[],hierarchyOffset=0;
const HIERARCHY_PAGE=50,HIERARCHY_MAP=24,HIERARCHY_EDGES=120;
function resetHierarchy(){hierarchyPrefix=[];hierarchyOffset=0;}
function hierarchyParts(url){const u=new URL(url);return [u.host,...u.pathname.split("/").filter(Boolean)];}
function hierarchyGroups(prefix){
 const groups=new Map(),assignment=new Map();let pages=0,internal=0;
 for(const n of graph.nodes){
  const parts=hierarchyParts(n.url);
  if(prefix.some((part,i)=>parts[i]!==part))continue;
  const leaf=parts.length===prefix.length,next=leaf?n.url:parts[prefix.length],key=JSON.stringify([leaf,next]);
  let g=groups.get(key);
  if(!g){g={key,label:next,leaf,id:leaf?n.id:null,parts:leaf?null:[...prefix,next],pages:0,observed:0,errors:0,internal:0,incoming:0,outgoing:0};groups.set(key,g);}
  g.pages++;g.observed+=Number(n.observed);g.errors+=Number(bad(n));assignment.set(n.id,g);pages++;
 }
 const links=new Map();
 for(const e of graph.edges){
  const source=assignment.get(e.source),target=assignment.get(e.target);
  if(!source||!target)continue;
  internal++;if(source===target){source.internal++;continue;}
  source.outgoing++;target.incoming++;const key=JSON.stringify([source.key,target.key]);
  let link=links.get(key);if(!link){link={source:source.key,target:target.key,count:0};links.set(key,link);}link.count++;
 }
 return {groups:[...groups.values()].sort((a,b)=>b.pages-a.pages||a.label.localeCompare(b.label)),links:[...links.values()],pages,internal};
}
function openHierarchyGroup(g){
 if(g.leaf){showAnalysis("explore");choose(g.id,true);return;}
 hierarchyPrefix=g.parts;hierarchyOffset=0;renderHierarchy();
}
function renderHierarchy(){
 if(!graph)return;
 const data=hierarchyGroups(hierarchyPrefix),groups=data.groups,root=$("hierarchy-map");
 $("hierarchy-location").textContent=hierarchyPrefix.length?hierarchyPrefix.join(" / "):"Todos los hosts del snapshot";
 $("hierarchy-up").disabled=!hierarchyPrefix.length;$("hierarchy-root").disabled=!hierarchyPrefix.length;
 summary("hierarchy-summary",[["URL del nivel",fmt(data.pages)],["Grupos y páginas",fmt(groups.length)],["Enlaces internos al nivel",fmt(data.internal)]]);
 const picked=groups.slice(0,HIERARCHY_MAP),points=new Map(),w=1000,h=620,centerX=w/2,centerY=h/2;
 const chart=svg("svg",{viewBox:"0 0 "+w+" "+h,role:"group","aria-label":"Grupos de rutas con enlaces dirigidos agregados"});
 const defs=svg("defs"),marker=svg("marker",{id:"hierarchy-arrow",markerWidth:7,markerHeight:7,refX:6,refY:3.5,orient:"auto"});marker.append(svg("path",{d:"M0 0 L7 3.5 L0 7 Z",fill:"#527481"}));defs.append(marker);chart.append(defs);
 const maxRadius=Math.min(39,Math.max(14,176*Math.sin(Math.PI/Math.max(2,picked.length))));
 for(const [i,g] of picked.entries()){
  const angle=i*2*Math.PI/Math.max(1,picked.length)-Math.PI/2,r=10+(maxRadius-10)*Math.sqrt(g.pages/Math.max(1,picked[0].pages));
  points.set(g.key,{x:picked.length===1?centerX:centerX+390*Math.cos(angle),y:picked.length===1?centerY:centerY+240*Math.sin(angle),r});
 }
 const eligible=data.links.filter(l=>points.has(l.source)&&points.has(l.target)).sort((a,b)=>b.count-a.count);
 let drawn=0;
 for(const link of eligible.slice(0,HIERARCHY_EDGES)){
  const a=points.get(link.source),b=points.get(link.target),dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy);
  if(d<=a.r+b.r+8)continue;
  const x1=a.x+dx*a.r/d,y1=a.y+dy*a.r/d,x2=b.x-dx*(b.r+6)/d,y2=b.y-dy*(b.r+6)/d;
  const curve=12,path=svg("path",{d:"M"+x1+" "+y1+" Q"+((a.x+b.x)/2-dy*curve/d)+" "+((a.y+b.y)/2+dx*curve/d)+" "+x2+" "+y2,fill:"none",stroke:"#527481","stroke-opacity":.55,"stroke-width":Math.min(5,1+Math.log2(link.count)),"marker-end":"url(#hierarchy-arrow)"});
  const tip=svg("title");tip.textContent=link.count+" enlaces dirigidos entre grupos";path.append(tip);chart.append(path);drawn++;
 }
 for(const [i,g] of picked.entries()){
  const p=points.get(g.key),group=svg("g",{role:"button",tabindex:0,"aria-label":g.label+" · "+g.pages+" URL"});
  const circle=svg("circle",{cx:p.x,cy:p.y,r:p.r,fill:GROUP_COLORS[i%GROUP_COLORS.length],stroke:"#173943","stroke-width":1.2});const title=svg("title");title.textContent=g.label+" · "+g.pages+" URL · "+g.internal+" enlaces internos al grupo";circle.append(title);
  const amount=svg("text",{x:p.x,y:p.y+4,"text-anchor":"middle",fill:"#173943","font-size":13,"font-weight":600});amount.textContent=g.pages;
  const label=svg("text",{x:p.x,y:p.y+p.r+15,"text-anchor":"middle",fill:"#173943","font-size":12});label.textContent=g.label.length>26?g.label.slice(0,25)+"…":g.label;
  group.append(circle,amount,label);group.addEventListener("click",()=>openHierarchyGroup(g));group.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();openHierarchyGroup(g);}});chart.append(group);
 }
 root.replaceChildren(chart,text("p",picked.length+"/"+groups.length+" grupos en el dibujo · "+drawn+"/"+data.links.length+" conexiones agrupadas dibujadas. La tabla permite navegar todos los grupos. Las flechas no representan enlaces inferidos.","muted"));
 const start=Math.min(hierarchyOffset,Math.max(0,Math.floor((groups.length-1)/HIERARCHY_PAGE)*HIERARCHY_PAGE));hierarchyOffset=start;
 $("hierarchy-count").textContent=(groups.length?start+1:0)+"–"+Math.min(start+HIERARCHY_PAGE,groups.length)+" de "+fmt(groups.length);
 $("hierarchy-prev").disabled=start===0;$("hierarchy-next").disabled=start+HIERARCHY_PAGE>=groups.length;
 table("hierarchy-table",["Grupo o página","URL","Observadas","Errores","Enlaces internos","Entrantes","Salientes"],groups.slice(start,start+HIERARCHY_PAGE).map(g=>[rowButton(g.label,()=>openHierarchyGroup(g)),g.pages,g.observed,g.errors,g.internal,g.incoming,g.outgoing]));
}
$("hierarchy-root").addEventListener("click",()=>{resetHierarchy();renderHierarchy();});
$("hierarchy-up").addEventListener("click",()=>{hierarchyPrefix.pop();hierarchyOffset=0;renderHierarchy();});
$("hierarchy-prev").addEventListener("click",()=>{hierarchyOffset=Math.max(0,hierarchyOffset-HIERARCHY_PAGE);renderHierarchy();});
$("hierarchy-next").addEventListener("click",()=>{hierarchyOffset+=HIERARCHY_PAGE;renderHierarchy();});
