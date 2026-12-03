/* Native, local OOXML exports. No external resources or dependencies. */
const OFFICE_MAX=64*1024*1024,officeEncoder=new TextEncoder();
const xmlDecl='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
const packageRel="http://schemas.openxmlformats.org/package/2006/relationships";
const officeRel="http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const contentNS="http://schemas.openxmlformats.org/package/2006/content-types";
function xmlValue(value){
 return String(value??"").replace(/[^\u0009\u000a\u000d\u0020-\uD7FF\uE000-\uFFFD\u{10000}-\u{10FFFF}]/gu,"\uFFFD").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&apos;");
}
const crcTable=Uint32Array.from({length:256},(_,i)=>{let c=i;for(let j=0;j<8;j++)c=c&1?0xedb88320^(c>>>1):c>>>1;return c>>>0;});
function zipCRC(bytes){let crc=0xffffffff;for(const byte of bytes)crc=crcTable[(crc^byte)&255]^(crc>>>8);return (crc^0xffffffff)>>>0;}
function officeZip(parts){
 // Stored ZIP entries are deterministic and supported by Office and standard ZIP tools.
 const chunks=[],central=[];let offset=0,centralSize=0;
 for(const [name,value] of Object.entries(parts)){
  const key=officeEncoder.encode(name),data=typeof value==="string"?officeEncoder.encode(value):value;
  if(!(data instanceof Uint8Array)||data.length>OFFICE_MAX||offset+data.length+30+key.length>OFFICE_MAX)throw Error("La exportación supera 64 MiB. Reduce el intervalo.");
  const crc=zipCRC(data),local=new Uint8Array(30+key.length),l=new DataView(local.buffer);
  l.setUint32(0,0x04034b50,true);l.setUint16(4,20,true);l.setUint16(6,0x800,true);l.setUint16(12,33,true);l.setUint32(14,crc,true);l.setUint32(18,data.length,true);l.setUint32(22,data.length,true);l.setUint16(26,key.length,true);local.set(key,30);
  const entry=new Uint8Array(46+key.length),c=new DataView(entry.buffer);
  c.setUint32(0,0x02014b50,true);c.setUint16(4,20,true);c.setUint16(6,20,true);c.setUint16(8,0x800,true);c.setUint16(14,33,true);c.setUint32(16,crc,true);c.setUint32(20,data.length,true);c.setUint32(24,data.length,true);c.setUint16(28,key.length,true);c.setUint32(42,offset,true);entry.set(key,46);
  chunks.push(local,data);central.push(entry);offset+=local.length+data.length;centralSize+=entry.length;
 }
 const end=new Uint8Array(22),e=new DataView(end.buffer);e.setUint32(0,0x06054b50,true);e.setUint16(8,central.length,true);e.setUint16(10,central.length,true);e.setUint32(12,centralSize,true);e.setUint32(16,offset,true);
 if(offset+centralSize+end.length>OFFICE_MAX)throw Error("La exportación supera 64 MiB. Reduce el intervalo.");
 const result=new Uint8Array(offset+centralSize+end.length);let cursor=0;for(const bytes of [...chunks,...central,end]){result.set(bytes,cursor);cursor+=bytes.length;}return result;
}
function relationships(items){
 return xmlDecl+'<Relationships xmlns="'+packageRel+'">'+items.map(([id,type,target])=>'<Relationship Id="'+id+'" Type="'+officeRel+'/'+type+'" Target="'+target+'"/>').join("")+'</Relationships>';
}
function officeTypes(overrides,images=false){
 return xmlDecl+'<Types xmlns="'+contentNS+'"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'+(images?'<Default Extension="png" ContentType="image/png"/>':'')+overrides.map(([name,type])=>'<Override PartName="/'+name+'" ContentType="'+type+'"/>').join("")+'</Types>';
}
function excelColumn(index){
 let result="";for(let n=index+1;n>0;n=Math.floor((n-1)/26))result=String.fromCharCode(65+(n-1)%26)+result;return result;
}
function xlsxSheet(headers,rows){
 if(rows.length>=1048576||headers.length>16384)throw Error("La tabla excede los límites de Excel.");
 let count=0;const chunks=[];
 function write(row,index){
  if(row.length!==headers.length)throw Error("Tabla de exportación inconsistente.");
  const cells=row.map((value,i)=>{
   const ref=excelColumn(i)+(index+1),style=index===0?1:headers[i]==="ctr"?2:headers[i]==="position"?3:0;
   const cell='<c r="'+ref+'" s="'+style+'"';
   if(value==null)return cell+'/>';
   if(typeof value==="number"&&Number.isFinite(value))return cell+'><v>'+value+'</v></c>';
   if(typeof value==="boolean")return cell+' t="b"><v>'+(value?1:0)+'</v></c>';
   // Inline text, not formulas, even for strings beginning with =, +, - or @.
   if(String(value).length>32767)throw Error("Una celda supera 32.767 caracteres. Reduce la selección.");
   return cell+' t="inlineStr"><is><t xml:space="preserve">'+xmlValue(value)+'</t></is></c>';
  }).join("");
  const item='<row r="'+(index+1)+'">'+cells+'</row>';count+=item.length;
  if(count>OFFICE_MAX/2)throw Error("La tabla es demasiado grande. Reduce el intervalo.");
  chunks.push(item);
 }
 write(headers,0);rows.forEach((row,i)=>write(row,i+1));
 const cols=headers.map((h,i)=>'<col min="'+(i+1)+'" max="'+(i+1)+'" width="'+(/url|query|scope|evidence|serie|valor/i.test(h)?48:20)+'" customWidth="1"/>').join("");
 return xmlDecl+'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>'+cols+'</cols><sheetData>'+chunks.join("")+'</sheetData><autoFilter ref="A1:'+excelColumn(headers.length-1)+(rows.length+1)+'"/></worksheet>';
}
function officeWorkbook(data){
 const styleNS="http://schemas.openxmlformats.org/spreadsheetml/2006/main";
 const styles=xmlDecl+'<styleSheet xmlns="'+styleNS+'"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/><xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="2" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>';
 const types="application/vnd.openxmlformats-officedocument.spreadsheetml.";
 return officeZip({
  "[Content_Types].xml":officeTypes([["xl/workbook.xml",types+"sheet.main+xml"],["xl/styles.xml",types+"styles+xml"],["xl/worksheets/sheet1.xml",types+"worksheet+xml"],["xl/worksheets/sheet2.xml",types+"worksheet+xml"]]),
  "_rels/.rels":relationships([["rId1","officeDocument","xl/workbook.xml"]]),
  "xl/workbook.xml":xmlDecl+'<workbook xmlns="'+styleNS+'" xmlns:r="'+officeRel+'"><bookViews><workbookView/></bookViews><sheets><sheet name="Datos" sheetId="1" r:id="rId1"/><sheet name="Contexto" sheetId="2" r:id="rId2"/></sheets></workbook>',
  "xl/_rels/workbook.xml.rels":relationships([["rId1","worksheet","worksheets/sheet1.xml"],["rId2","worksheet","worksheets/sheet2.xml"],["rId3","styles","styles.xml"]]),
  "xl/styles.xml":styles,
  "xl/worksheets/sheet1.xml":xlsxSheet(data.headers,data.rows),
  "xl/worksheets/sheet2.xml":xlsxSheet(["Campo","Valor"],data.contextHeaders.map((v,i)=>[v,data.context[i]]))
 });
}
function officeAction(fn){
 try{fn();}catch(e){status(e.message||"No se pudo generar la exportación.",true);}
}
function exportXLSX(kind){
 if(!graph)return;
 officeAction(()=>download(kind+".xlsx",officeWorkbook(tableExportData(kind)),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"));
}
function wordParagraph(value,style="",bold=false){
 return '<w:p>'+(style?'<w:pPr><w:pStyle w:val="'+style+'"/></w:pPr>':'')+'<w:r>'+(bold?'<w:rPr><w:b/></w:rPr>':'')+'<w:t xml:space="preserve">'+xmlValue(value)+'</w:t></w:r></w:p>';
}
function wordTable(rows){
 if(!rows.length||!rows[0].length)return "";
 const n=rows[0].length,total=9360,wide=n>2?Math.floor(total*.43):Math.floor(total/n);
 const widths=Array.from({length:n},(_,i)=>i===0?wide:Math.floor((total-wide)/Math.max(1,n-1)));
 const borders=["top","left","bottom","right","insideH","insideV"].map(k=>'<w:'+k+' w:val="single" w:sz="4" w:color="CBD5E1"/>').join("");
 return '<w:tbl><w:tblPr><w:tblW w:w="'+total+'" w:type="dxa"/><w:tblBorders>'+borders+'</w:tblBorders><w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>'+widths.map(v=>'<w:gridCol w:w="'+v+'"/>').join("")+'</w:tblGrid>'+rows.map((row,i)=>'<w:tr>'+(i===0?'<w:trPr><w:tblHeader/></w:trPr>':'')+row.map((v,j)=>'<w:tc><w:tcPr><w:tcW w:w="'+widths[j]+'" w:type="dxa"/>'+(i===0?'<w:shd w:fill="E2EEF0"/>':'')+'</w:tcPr>'+wordParagraph(v,"",i===0)+'</w:tc>').join("")+'</w:tr>').join("")+'</w:tbl>';
}
function chartPNG(chart){
 // The report charts consist only of SVG lines, circles and text. Draw those
 // primitives locally, preserving real positions, gaps, colours and axes.
 const box=chart.getAttribute("viewBox").split(/\s+/).map(Number),canvas=document.createElement("canvas");
 const w=box[2],h=box[3];canvas.width=w*2;canvas.height=h*2;const ctx=canvas.getContext("2d");if(!ctx)throw Error("No se pudo dibujar la gráfica.");
 ctx.scale(2,2);ctx.fillStyle="#ffffff";ctx.fillRect(0,0,w,h);
 const val=(node,key)=>Number(node.getAttribute(key));
 for(const node of chart.children){
  if(node.localName==="line"){ctx.beginPath();ctx.strokeStyle=node.getAttribute("stroke")||"#dbe4e9";ctx.lineWidth=val(node,"stroke-width")||1;ctx.moveTo(val(node,"x1"),val(node,"y1"));ctx.lineTo(val(node,"x2"),val(node,"y2"));ctx.stroke();}
  else if(node.localName==="circle"){ctx.beginPath();ctx.arc(val(node,"cx"),val(node,"cy"),val(node,"r"),0,2*Math.PI);ctx.fillStyle=node.getAttribute("fill")||"#087e83";ctx.fill();ctx.strokeStyle=node.getAttribute("stroke")||"#ffffff";ctx.lineWidth=val(node,"stroke-width")||1;ctx.stroke();}
  else if(node.localName==="text"){ctx.font="12px Arial";ctx.fillStyle="#43536a";ctx.textAlign=({start:"left",middle:"center",end:"right"})[node.getAttribute("text-anchor")]||"left";ctx.fillText(node.textContent,val(node,"x"),val(node,"y"));}
 }
 const bytes=atob(canvas.toDataURL("image/png").split(",")[1]);return Uint8Array.from(bytes,c=>c.charCodeAt(0));
}
function wordPicture(id){
 const width=5943600,height=1717040;
 return '<w:p><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="'+width+'" cy="'+height+'"/><wp:docPr id="'+id+'" name="Gráfica '+id+'"/><wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic><pic:nvPicPr><pic:cNvPr id="'+id+'" name="chart'+id+'.png"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="rIdChart'+id+'"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="'+width+'" cy="'+height+'"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>';
}
function officeDocument(root){
 const wNS="http://schemas.openxmlformats.org/wordprocessingml/2006/main",types="application/vnd.openxmlformats-officedocument.wordprocessingml.";
 const images={},rels=[["rIdStyles","styles","styles.xml"]];let count=0;
 function convert(node){
  if(node.localName==="svg"){
   const id=++count;images["word/media/chart"+id+".png"]=chartPNG(node);rels.push(["rIdChart"+id,"image","media/chart"+id+".png"]);return wordPicture(id);
  }
  if(node.localName==="table")return wordTable([...node.rows].map(row=>[...row.cells].map(cell=>cell.textContent)));
  if(node.classList.contains("metric-grid"))return wordTable([["Métrica","Valor"],...[...node.children].map(c=>[c.children[0].textContent,c.children[1].textContent])]);
  if(node.classList.contains("series-legend"))return [...node.children].map((c,i)=>{
   const color=SERIES_COLORS[i%SERIES_COLORS.length].slice(1).toUpperCase();
   return '<w:p><w:r><w:rPr><w:color w:val="'+color+'"/><w:b/></w:rPr><w:t>■</w:t></w:r><w:r><w:t xml:space="preserve"> '+xmlValue(c.textContent)+' (#'+color+')</w:t></w:r></w:p>';
  }).join("");
  const style={h1:"Title",h2:"Heading1",h3:"Heading2"}[node.localName];
  if(style||node.localName==="p")return wordParagraph(node.textContent,style||"");
  return [...node.children].map(convert).join("");
 }
 const body=[...root.children].map(convert).join("");
 const styles=xmlDecl+'<w:styles xmlns:w="'+wNS+'"><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:pPr><w:spacing w:after="120"/></w:pPr><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="21"/></w:rPr></w:style>'+[["Title","Title",42,"173943"],["Heading1","heading 1",30,"087E83"],["Heading2","heading 2",24,"173943"]].map(([id,name,size,color])=>'<w:style w:type="paragraph" w:styleId="'+id+'"><w:name w:val="'+name+'"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/></w:pPr><w:rPr><w:b/><w:color w:val="'+color+'"/><w:sz w:val="'+size+'"/></w:rPr></w:style>').join("")+'</w:styles>';
 return officeZip({
  "[Content_Types].xml":officeTypes([["word/document.xml",types+"document.main+xml"],["word/styles.xml",types+"styles+xml"]],true),
  "_rels/.rels":relationships([["rId1","officeDocument","word/document.xml"]]),
  "word/document.xml":xmlDecl+'<w:document xmlns:w="'+wNS+'" xmlns:r="'+officeRel+'" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><w:body>'+body+'<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr></w:body></w:document>',
  "word/styles.xml":styles,"word/_rels/document.xml.rels":relationships(rels),...images
 });
}
for(const kind of ["pages","terms","history","audit"])for(const id of [kind+"-xlsx","report-"+kind+"-xlsx"])$(id).addEventListener("click",()=>exportXLSX(kind));
$("report-docx").addEventListener("click",()=>{if(graph)officeAction(()=>download("seo-report.docx",officeDocument(buildPrintReport()),"application/vnd.openxmlformats-officedocument.wordprocessingml.document"));});
