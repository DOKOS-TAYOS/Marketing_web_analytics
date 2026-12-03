/* Full-snapshot URL hierarchy, separate from the sampled modularity layout. */
let hierarchyPrefix=[],hierarchyOffset=0;
const HIERARCHY_PAGE=50;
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
function treeChildren(groups){
 const list=text("ul",null,"site-tree");let offset=0;
 const more=text("li",null,"tree-more");
 function appendPage(){
  more.remove();
  for(const g of groups.slice(offset,offset+50)){
   const li=text("li");
   if(g.leaf){const b=rowButton(g.label,()=>openHierarchyGroup(g));b.title=g.label;li.append(b);}
   else{
    const branch=text("details"),caption=text("summary");caption.append(document.createTextNode(g.label+" "),text("small",fmt(g.pages)+" URL","muted"));branch.append(caption);
    branch.addEventListener("toggle",()=>{if(branch.open&&branch.children.length===1)branch.append(treeChildren(hierarchyGroups(g.parts).groups));});
    li.append(branch);
   }
   list.append(li);
  }
  offset+=50;if(offset<groups.length){more.replaceChildren(rowButton("Mostrar 50 más ("+fmt(groups.length-offset)+" restantes)",appendPage));list.append(more);}
 }
 appendPage();return list;
}
function renderHierarchy(){
 if(!graph)return;
 const data=hierarchyGroups(hierarchyPrefix),groups=data.groups,root=$("hierarchy-map");
 $("hierarchy-location").textContent=hierarchyPrefix.length?hierarchyPrefix.join(" / "):"Todos los hosts del snapshot";
 $("hierarchy-up").disabled=!hierarchyPrefix.length;$("hierarchy-root").disabled=!hierarchyPrefix.length;
 summary("hierarchy-summary",[["URL del nivel",fmt(data.pages)],["Grupos y páginas",fmt(groups.length)],["Enlaces internos al nivel",fmt(data.internal)]]);
 // The tree is based on URL prefix containment, never hyperlinks.
 const rootNode=text("div",null,"tree-root");
 rootNode.append(text("strong",hierarchyPrefix.length?hierarchyPrefix.join(" / "):"Sitio"),text("small"," · "+fmt(data.pages)+" URL","muted"),treeChildren(groups));
 root.replaceChildren(rootNode);
 const start=Math.min(hierarchyOffset,Math.max(0,Math.floor((groups.length-1)/HIERARCHY_PAGE)*HIERARCHY_PAGE));hierarchyOffset=start;
 $("hierarchy-count").textContent=(groups.length?start+1:0)+"–"+Math.min(start+HIERARCHY_PAGE,groups.length)+" de "+fmt(groups.length);
 $("hierarchy-prev").disabled=start===0;$("hierarchy-next").disabled=start+HIERARCHY_PAGE>=groups.length;
 table("hierarchy-table",["Grupo o página","URL","Observadas","Errores","Enlaces internos","Entrantes","Salientes"],groups.slice(start,start+HIERARCHY_PAGE).map(g=>[rowButton(g.label,()=>openHierarchyGroup(g)),g.pages,g.observed,g.errors,g.internal,g.incoming,g.outgoing]));
}
$("hierarchy-root").addEventListener("click",()=>{resetHierarchy();renderHierarchy();});
$("hierarchy-up").addEventListener("click",()=>{hierarchyPrefix.pop();hierarchyOffset=0;renderHierarchy();});
$("hierarchy-prev").addEventListener("click",()=>{hierarchyOffset=Math.max(0,hierarchyOffset-HIERARCHY_PAGE);renderHierarchy();});
$("hierarchy-next").addEventListener("click",()=>{hierarchyOffset+=HIERARCHY_PAGE;renderHierarchy();});
