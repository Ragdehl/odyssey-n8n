import {uiText as t} from "./ui-text.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const palette = ["--accent", "--insight-series-2", "--insight-series-3", "--insight-series-4", "--insight-series-5", "--insight-series-6"];

function insightChartTitle(widget, translate) {
  return widget.chart?.title_key ? translate(widget.chart.title_key) : widget.chart?.title || translate("insights.chartError");
}

export function renderInsightsChart(widget, translate = t) {
  const chart = widget.chart || {};
  const columns = Array.isArray(widget.columns) ? widget.columns : [];
  const rows = Array.isArray(widget.rows) ? widget.rows : [];
  const xIndex = chart.x_column ? columns.indexOf(chart.x_column) : -1;
  const yIndex = columns.indexOf(chart.value_column);
  const items = rows.map((row) => ({
    label: xIndex >= 0 ? String(row[xIndex] ?? "") : "",
    value: Number(row[yIndex]),
  })).filter((item) => Number.isFinite(item.value));
  const figure = document.createElement("figure");
  figure.className = `insight-chart insight-chart-${chart.type}`;
  // A single-measure chart whose measure column is absent from its rows cannot be drawn: say so
  // instead of an empty axis or a KPI of 0 (Iris DEV bug, 25/12/2026).
  if (["bar", "line", "donut", "kpi"].includes(chart.type) && yIndex < 0) {
    const message = document.createElement("p");
    message.className = "insight-state-message";
    message.textContent = translate("insights.chartIncomplete");
    figure.append(message);
    return figure;
  }
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", chart.type === "kpi" ? "0 0 360 160" : "0 0 720 300");
  svg.setAttribute("role", "img");
  if (["graph", "heatmap", "timeline", "gantt", "stacked_bar"].includes(chart.type)) { svg.style.width = "max-content"; svg.style.maxWidth = "none"; }
  const title = document.createElementNS(SVG_NS, "title");
  title.textContent = insightChartTitle(widget, translate);
  svg.append(title);
  if (chart.type === "graph") drawGraph(svg, chart, columns, rows, title.textContent);
  else if (chart.type === "heatmap") drawHeatmap(svg, chart, columns, rows);
  else if (chart.type === "timeline") drawTimeline(svg, chart, columns, rows, title.textContent);
  else if (chart.type === "gantt") drawGantt(svg, chart, columns, rows, title.textContent);
  else if (chart.type === "scatter") drawScatter(svg, chart, columns, rows);
  else if (chart.type === "bubble") drawBubble(svg, chart, columns, rows);
  else if (chart.type === "treemap") drawTreemap(svg, chart, columns, rows);
  else if (chart.type === "stacked_bar") drawStackedBars(svg, chart, columns, rows);
  else if (chart.type === "map") drawMap(svg, chart, columns, rows, title.textContent);
  else if (chart.type === "kpi") drawKpi(svg, items[0]?.value ?? 0, chart.unit);
  else if (chart.type === "donut") drawDonut(svg, items);
  else if (chart.type === "line") drawLine(svg, items);
  else drawBars(svg, items);
  figure.append(svg);
  const seriesLegend = ["stacked_bar", "scatter"].includes(chart.type) || chart.type === "bubble" && chart.series_column;
  if (chart.type === "donut" || seriesLegend) {
    const legend = document.createElement("ul");
    legend.className = "insight-donut-legend";
    const entries = chart.type === "donut"
      ? items.map((item,index)=>({label:item.label,index,value:item.value}))
      : [...new Set(rows.map(row=>valueAt(row,columns,chart.series_column)).filter(value=>value!==null&&value!==undefined))]
        .map((label,index)=>({label:String(label),index}));
    entries.forEach((item) => {
      const row = document.createElement("li");
      const swatch = document.createElement("span");
      swatch.className = "insight-legend-swatch";
      swatch.style.backgroundColor = color(item.index);
      const label = document.createElement("span");
      label.textContent = item.value === undefined ? item.label : `${item.label} · ${item.value}`;
      row.append(swatch, label);
      legend.append(row);
    });
    figure.append(legend);
  }
  const caption = document.createElement("figcaption");
  caption.textContent = chart.type === "map" && chart.demo
    ? ({es:"Coordenadas ficticias · ejemplo",ca:"Coordenades fictícies · exemple",fr:"Coordonnées fictives · exemple",en:"Fictional coordinates · example"})[document.documentElement.lang?.split("-")[0]] || "Fictional coordinates · example"
    : chart.type === "map"
    ? `${({es: "Coordenadas aproximadas · latitud / longitud · pulsa un marcador para abrir la nota", ca: "Coordenades aproximades · latitud / longitud · prem un marcador per obrir la nota", fr: "Coordonnées approximatives · latitude / longitude · sélectionnez un marqueur pour ouvrir la note", en: "Approximate coordinates · latitude / longitude · select a marker to open its note"})[document.documentElement.lang?.split("-")[0]] || "Approximate coordinates · latitude / longitude · select a marker to open its note"}${widget.omitted_rows ? ({es: ` · Filas omitidas: ${widget.omitted_rows}`, ca: ` · Files omeses: ${widget.omitted_rows}`, fr: ` · Lignes ignorées : ${widget.omitted_rows}`, en: ` · Rows omitted: ${widget.omitted_rows}`})[document.documentElement.lang?.split("-")[0]] || ` · Rows omitted: ${widget.omitted_rows}` : ""}`
    : `${chart.x_label_key ? translate(chart.x_label_key) : chart.x_label || ""}${chart.x_label_key || chart.x_label ? " · " : ""}${chart.value_label_key ? translate(chart.value_label_key) : chart.value_label || ""}${chart.unit ? ` (${chart.unit})` : ""}`;
  figure.append(caption);
  const accessible = document.createElement("p");
  accessible.className = "sr-only";
  accessible.textContent = chart.type === "map"
    ? mapPoints(chart, columns, rows).map((point) => `${point.label}: ${point.latitude}, ${point.longitude}`).join("; ")
    : accessibleRows(chart, columns, rows, items);
  figure.append(accessible);
  return figure;
}

function valueAt(row, columns, column) { const i = columns.indexOf(column); return i < 0 ? null : row?.[i] ?? null; }
function measureText(value, chart) { return `${value}${chart.unit ? ` ${chart.unit}` : ""}`; }
function activateNote(element, noteId) {
  if (typeof noteId !== "string" || !noteId.trim()) return;
  element.setAttribute("role", "link"); element.setAttribute("tabindex", "0"); element.dataset.noteId = noteId;
  const open = event => { event.preventDefault?.(); document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail:{note_id:noteId}})); };
  element.addEventListener("click", open);
  element.addEventListener("keydown", event => { if (event.key === "Enter" || event.key === " ") open(event); });
}
function accessibleRows(chart, columns, rows, items) {
  if (chart.type === "graph") return graphData(chart, columns, rows).description;
  if (chart.type === "timeline") return rows.map(row => `${valueAt(row, columns, chart.x_column) ?? "Undated"}: ${valueAt(row, columns, chart.label_column) ?? ""}`).join("; ");
  if (chart.type === "gantt") return rows.map(row => `${valueAt(row, columns, chart.x_column)}: ${chart.value_label||""} ${valueAt(row, columns, chart.start_date_column) ?? "?"}–${valueAt(row, columns, chart.end_date_column) ?? "?"}; ${chart.y_label||""} ${valueAt(row, columns, chart.actual_start_column) ?? "?"}–${valueAt(row, columns, chart.actual_end_column) ?? "?"}`).join("; ");
  if (chart.type === "scatter") return rows.map(row=>`${chart.x_label||"x"} ${valueAt(row,columns,chart.x_measure_column)}, ${chart.y_label||"y"} ${valueAt(row,columns,chart.y_measure_column)}`).join("; ");
  if (chart.type === "stacked_bar") return rows.map(row=>`${valueAt(row,columns,chart.x_column)} · ${valueAt(row,columns,chart.series_column)}: ${valueAt(row,columns,chart.value_column)??"missing"}`).join("; ");
  return items.map(item => `${item.label}: ${item.value}`).join("; ");
}

function graphData(chart, columns, rows) {
  const nodes = new Map(), edges = [];
  const addNode = (id, label, type) => { if (typeof id === "string" && id.trim()) nodes.set(id, {id, label:String(label ?? id), type:String(type ?? "")}); };
  for (const row of rows) {
    const kind = valueAt(row, columns, chart.row_kind_column);
    if (kind === "node") addNode(valueAt(row, columns, chart.node_id_column), valueAt(row, columns, chart.node_label_column), valueAt(row, columns, chart.node_type_column));
    if (kind === "edge") {
      const source = valueAt(row, columns, chart.source_id_column), target = valueAt(row, columns, chart.target_id_column);
      if (typeof source !== "string" || typeof target !== "string") continue;
      addNode(source, valueAt(row, columns, chart.source_label_column), valueAt(row, columns, chart.source_type_column));
      addNode(target, valueAt(row, columns, chart.target_label_column), valueAt(row, columns, chart.target_type_column));
      edges.push({source, target, label:String(valueAt(row, columns, chart.edge_label_column) ?? ""), count:valueAt(row, columns, chart.occurrence_count_column)});
    }
  }
  const uniqueEdges = new Map();
  for (const edge of edges) {
    const key = JSON.stringify([edge.source, edge.target, edge.label]);
    const previous = uniqueEdges.get(key);
    if (!previous) uniqueEdges.set(key, {...edge});
    else if (typeof edge.count === "number" && typeof previous.count === "number") previous.count += edge.count;
  }
  const ordered = [...nodes.values()].sort((a,b) => a.id.localeCompare(b.id));
  const normalizedEdges = [...uniqueEdges.values()].sort((a,b)=>a.source.localeCompare(b.source)||a.target.localeCompare(b.target)||a.label.localeCompare(b.label));
  return {nodes:ordered, edges:normalizedEdges, description:[...ordered.map(node=>`${node.label} (${node.type})`), ...normalizedEdges.map(edge=>`${nodes.get(edge.source)?.label} → ${nodes.get(edge.target)?.label}${edge.label ? ` · ${edge.label}` : ""}${edge.count !== null ? ` · ${edge.count}` : ""}`)].join("; ")};
}
function drawGraph(svg, chart, columns, rows, title) {
  const {nodes, edges} = graphData(chart, columns, rows), width = Math.max(720, nodes.length * 38), height = Math.max(300, Math.ceil(nodes.length / 8) * 74);
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`); svg.setAttribute("aria-label", `${title}. ${nodes.length} nodes, ${edges.length} directed links`);
  const defs=svgElement("defs"),marker=svgElement("marker",{id:"insight-arrow",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:5,markerHeight:5,orient:"auto-start-reverse"});marker.append(svgElement("path",{d:"M0 0L10 5L0 10z",fill:"var(--muted)"}));defs.append(marker);svg.append(defs);
  const positions = new Map(nodes.map((node,index)=>[node.id,{x:52+(index%8)*(width-104)/Math.max(1,Math.min(7,nodes.length-1)),y:42+Math.floor(index/8)*74}]));
  for (const edge of edges) {
    const from = positions.get(edge.source), to = positions.get(edge.target); if (!from || !to) continue;
    const path = svgElement("path", {d:`M${from.x} ${from.y} Q${(from.x+to.x)/2} ${(from.y+to.y)/2-12} ${to.x} ${to.y}`,class:"insight-graph-edge", "marker-end":"url(#insight-arrow)"});
    const edgeTitle=svgElement("title"); edgeTitle.textContent=`${nodes.find(n=>n.id===edge.source)?.label} → ${nodes.find(n=>n.id===edge.target)?.label}${edge.label?` · ${edge.label}`:""}${edge.count!==null?` · ${edge.count}`:""}`; path.append(edgeTitle); svg.append(path);
  }
  nodes.forEach((node,index)=>{const p=positions.get(node.id), group=svgElement("g",{class:"insight-graph-node"}); const circle=svgElement("circle",{cx:p.x,cy:p.y,r:14,fill:color(index),class:"insight-graph-marker"}); const label=svgElement("text",{x:p.x,y:p.y+31,"text-anchor":"middle",class:"insight-category-label"}); label.textContent=compactLabel(node.label); const detail=svgElement("title"); detail.textContent=`${node.label}${node.type?` · ${node.type}`:""}`; circle.append(detail); group.append(circle,label); if(!chart.demo) activateNote(group,node.id); svg.append(group);});
}

function drawHeatmap(svg, chart, columns, rows) {
  const x = columns.indexOf(chart.x_column), y = columns.indexOf(chart.y_column), v = columns.indexOf(chart.value_column);
  const cells = rows.map(row=>({x:row[x],y:y>=0?row[y]:null,value:row[v],row})).filter(c=>typeof c.x==="string"&&typeof c.value==="number"&&Number.isFinite(c.value)&&(chart.mode!=="matrix"||typeof c.y==="string"));
  const calendar = chart.mode !== "matrix", xs=[...new Set(cells.map(c=>String(c.x)))], ys=calendar?[]:[...new Set(cells.map(c=>String(c.y)))];
  const parsed=cells.map(c=>({cell:c,time:/^\d{4}-\d{2}-\d{2}$/.test(c.x)?Date.parse(`${c.x}T12:00:00Z`):NaN})).filter(c=>Number.isFinite(c.time));
  const first=parsed.length?Math.min(...parsed.map(c=>c.time)):0,last=parsed.length?Math.max(...parsed.map(c=>c.time)):first,firstMonday=first-((new Date(first).getUTCDay()+6)%7)*86400000;
  const weekCount=parsed.length?Math.floor((last-firstMonday)/604800000)+1:1;
  const width=calendar?300:Math.max(720,xs.length*72), height=calendar?Math.max(105,weekCount*28+40):Math.max(240,ys.length*48+50);
  svg.setAttribute("viewBox",`0 0 ${width} ${height}`); svg.setAttribute("aria-label",chart.title||"Heatmap");
  const min=Math.min(...cells.map(c=>c.value)),max=Math.max(...cells.map(c=>c.value)),scale=value=>max===min ? .62 : .12+.78*(value-min)/(max-min);
  if(calendar){
    ["M","T","W","T","F","S","S"].forEach((day,index)=>{const tick=svgElement("text",{x:72+index*26,y:16,"text-anchor":"middle",class:"insight-category-label"});tick.textContent=day;svg.append(tick);});
    parsed.forEach(({cell,time})=>{const d=new Date(time),weekday=(d.getUTCDay()+6)%7,week=Math.floor((time-firstMonday)/604800000),xPos=60+weekday*26,yPos=25+week*28,rect=svgElement("rect",{x:xPos,y:yPos,width:22,height:23,rx:3,fill:"var(--accent-strong)",opacity:scale(cell.value),class:"insight-heat-cell"});const tip=svgElement("title");tip.textContent=`${cell.x}: ${cell.value}`;rect.append(tip);const day=svgElement("text",{x:xPos+11,y:yPos+15,"text-anchor":"middle",class:"insight-heat-day"});day.textContent=String(d.getUTCDate());svg.append(rect,day);if(d.getUTCDate()===1||time===first){const month=svgElement("text",{x:2,y:yPos+15,class:"insight-category-label"});month.textContent=new Intl.DateTimeFormat(document.documentElement.lang||"en",{month:"short",year:"2-digit",timeZone:"UTC"}).format(d);svg.append(month);}activateNote(rect,valueAt(cell.row,columns,chart.note_id_column));});
  } else {
    xs.forEach((xv,xi)=>ys.forEach((yv,yi)=>{const cell=cells.find(c=>String(c.x)===xv&&String(c.y)===yv);if(!cell)return;const rect=svgElement("rect",{x:160+xi*70,y:20+yi*46,width:62,height:38,rx:3,fill:"var(--accent-strong)",opacity:scale(cell.value),class:"insight-heat-cell"});const tip=svgElement("title");tip.textContent=`${xv} · ${yv}: ${cell.value}`;rect.append(tip);activateNote(rect,valueAt(cell.row,columns,chart.note_id_column));svg.append(rect);}));
    xs.forEach((label,index)=>{const t=svgElement("text",{x:191+index*70,y:16,"text-anchor":"middle",class:"insight-category-label"});t.textContent=compactLabel(label);svg.append(t);});
    ys.forEach((label,index)=>{const t=svgElement("text",{x:154,y:44+index*46,"text-anchor":"end",class:"insight-category-label"});t.textContent=compactLabel(label);svg.append(t);});
  }
}

function datePosition(value, min, max, width) { if(typeof value!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(value))return null;const t=Date.parse(`${value}T12:00:00Z`);return Number.isFinite(t)?40+(t-min)/Math.max(1,max-min)*width:null; }
function drawTimeline(svg, chart, columns, rows, title) {
  const dated=rows.map(row=>({row,date:valueAt(row,columns,chart.x_column),label:valueAt(row,columns,chart.label_column),id:valueAt(row,columns,chart.note_id_column)}));
  const times=dated.map(x=>typeof x.date==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(x.date)?Date.parse(`${x.date}T12:00:00Z`):null).filter(Number.isFinite),min=Math.min(...times),max=Math.max(...times),width=720,height=Math.max(170,dated.length*34+30);
  svg.setAttribute("viewBox",`0 0 ${width} ${height}`);svg.setAttribute("aria-label",title);svg.append(svgElement("path",{d:`M40 25H${width-30}`,class:"insight-axis"}));
  dated.forEach((item,index)=>{const x=datePosition(item.date,min,max,width-90),y=50+index*34,mark=svgElement("g",{class:"insight-timeline-mark"});if(x!==null){const c=svgElement("circle",{cx:x,cy:25,r:5,class:"insight-line-point"}),connector=svgElement("path",{d:`M${x} 30V${y-7}`,class:"insight-axis"}),label=svgElement("text",{x:x+10,y,"text-anchor":"start",class:"insight-category-label"});label.textContent=compactLabel(item.label);const date=svgElement("text",{x:x+10,y:y+13,class:"insight-value-label"});date.textContent=String(item.date);const tip=svgElement("title");tip.textContent=`${item.date}: ${item.label}`;c.append(tip);mark.append(connector,c,label,date);}else{const label=svgElement("text",{x:45,y,class:"insight-category-label"});label.textContent=`${item.date??"Date unavailable"} · ${item.label??""}`;mark.append(label);}activateNote(mark,item.id);svg.append(mark);});
}

function drawGantt(svg, chart, columns, rows, title) {
  const data=rows.map(row=>({
    label:String(valueAt(row,columns,chart.x_column)??""),
    start:valueAt(row,columns,chart.start_date_column),end:valueAt(row,columns,chart.end_date_column),
    actualStart:valueAt(row,columns,chart.actual_start_column),actualEnd:valueAt(row,columns,chart.actual_end_column),
    id:valueAt(row,columns,chart.note_id_column),dependency:valueAt(row,columns,chart.dependency_column),
  }));
  const ganttTime=value=>{
    if(typeof value!=="string")return null;
    if(/^\d{4}-\d{2}-\d{2}$/.test(value)){const parsed=Date.parse(`${value}T12:00:00Z`);return Number.isFinite(parsed)?parsed:null;}
    if(!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})$/.test(value))return null;
    const parsed=Date.parse(value);return Number.isFinite(parsed)?parsed:null;
  };
  const rawDates=data.flatMap(item=>[item.start,item.end,item.actualStart,item.actualEnd]).filter(value=>ganttTime(value)!==null);
  const times=rawDates.map(ganttTime);
  const min=times.length?Math.min(...times):0,max=times.length?Math.max(...times):0,width=900,height=Math.max(190,data.length*48+56),plotWidth=width-300;
  const position=value=>{const time=ganttTime(value);return time===null?null:220+40+(time-min)/Math.max(1,max-min)*plotWidth;};
  svg.setAttribute("viewBox",`0 0 ${width} ${height}`);
  svg.setAttribute("aria-label",title);
  for(const [text,x] of [[chart.value_label,220],[chart.y_label,380]]) if(typeof text==="string"&&text){const legend=svgElement("text",{x,y:18,class:"insight-value-label"});legend.textContent=text;svg.append(legend);}
  if(times.length){for(const [date,x] of [[rawDates[times.indexOf(min)],260],[rawDates[times.indexOf(max)],260+plotWidth]]){const tick=svgElement("text",{x,y:height-6,"text-anchor":"middle",class:"insight-value-label"});tick.textContent=date;svg.append(tick);}}
  data.forEach((item,index)=>{
    const y=34+index*48,label=svgElement("text",{x:8,y:y+20,class:"insight-category-label"});label.textContent=compactLabel(item.label);svg.append(label);
    const drawRange=(start,end,offset,fill,kind)=>{
      const a=position(start),b=position(end);
      if(a!==null&&b!==null){
        const bar=svgElement("rect",{x:Math.min(a,b),y:y+offset,width:Math.max(3,Math.abs(b-a)),height:12,rx:3,fill,class:`insight-gantt-bar insight-gantt-${kind}`});
        const tip=svgElement("title");tip.textContent=`${item.label} · ${kind}: ${start}–${end}`;bar.append(tip);if(!chart.demo)activateNote(bar,item.id);svg.append(bar);
        return {x1:a,x2:b,y:y+offset+6};
      }
      const missing=svgElement("text",{x:220,y:y+offset+11,class:"insight-value-label"});
      missing.textContent=`${kind}: ${start??"?"} – ${end??"?"}`;svg.append(missing);return null;
    };
    const plan=drawRange(item.start,item.end,0,color(index),chart.value_label||"planned");
    const actual=drawRange(item.actualStart,item.actualEnd,16,"var(--ink)",chart.y_label||"actual");
    item._anchor=actual||plan;
  });
  const byId=new Map(data.map((item,index)=>[item.id,{item,index}]));
  data.forEach((item,index)=>{
    if(typeof item.dependency!=="string"||!byId.has(item.dependency)||!item._anchor)return;
    const target=byId.get(item.dependency);if(!target.item._anchor)return;
    const from=target.item._anchor,to=item._anchor;
    const path=svgElement("path",{d:`M${from.x2} ${from.y} C${from.x2+24} ${from.y},${to.x1-24} ${to.y},${to.x1} ${to.y}`,class:"insight-gantt-dependency"});
    const title=svgElement("title");title.textContent=`${item.label} depends on ${target.item.label}`;path.append(title);svg.append(path);
    const direction=to.x1>=from.x2?1:-1;svg.append(svgElement("polygon",{points:`${to.x1},${to.y} ${to.x1-direction*6},${to.y-3} ${to.x1-direction*6},${to.y+3}`,class:"insight-gantt-dependency-arrow"}));
  });
}

function drawBubble(svg, chart, columns, rows) {
  const valueIndex=columns.indexOf(chart.value_column),seriesIndex=columns.indexOf(chart.series_column);
  const items=rows.map((row,index)=>({row,index,label:String(valueAt(row,columns,chart.x_column)??""),value:row[valueIndex],series:seriesIndex<0?null:row[seriesIndex]}))
    .filter(item=>typeof item.value==="number"&&Number.isFinite(item.value)&&item.value>=0&&item.label.trim());
  const max=Math.max(0,...items.map(item=>item.value)),cols=5,stepX=140,stepY=104,width=740,height=Math.max(150,Math.ceil(items.length/cols)*stepY+20);
  svg.setAttribute("viewBox",`0 0 ${width} ${height}`);
  const series=[...new Set(items.map(item=>item.series).filter(value=>value!==null&&value!==undefined))];
  items.forEach((item,index)=>{
    const cx=70+(index%cols)*stepX,cy=42+Math.floor(index/cols)*stepY;
    const r=item.value===0?2.5:28*Math.sqrt(item.value/max);
    const colorIndex=series.length&&series.indexOf(item.series)>=0?series.indexOf(item.series):index;
    const circle=svgElement("circle",{cx,cy,r,fill:color(colorIndex),class:"insight-bubble"});
    const shown=measureText(item.value,chart),title=svgElement("title");title.textContent=`${item.label}${item.series===null?"":` · ${item.series}`}: ${shown}`;circle.append(title);
    if(!chart.demo)activateNote(circle,valueAt(item.row,columns,chart.note_id_column));svg.append(circle);
    const caption=svgElement("text",{x:cx,y:cy+43,"text-anchor":"middle",class:"insight-category-label"});
    caption.textContent=`${compactLabel(item.label)}${item.series===null?"":` · ${compactLabel(item.series)}`} · ${shown}`;svg.append(caption);
  });
}

function drawTreemap(svg, chart, columns, rows) {
  const valueIndex=columns.indexOf(chart.value_column),items=rows.map((row,index)=>({row,index,label:String(valueAt(row,columns,chart.x_column)??""),value:row[valueIndex]}))
    .filter(item=>typeof item.value==="number"&&Number.isFinite(item.value)&&item.value>=0&&item.label.trim());
  const positive=items.filter(item=>item.value>0).sort((a,b)=>b.value-a.value||a.index-b.index),zeros=items.filter(item=>item.value===0);
  const zeroRows=Math.ceil(zeros.length/4),width=720,contentHeight=280,height=contentHeight+zeroRows*22+20;
  svg.setAttribute("viewBox",`0 0 ${width} ${height}`);
  const total=positive.reduce((sum,item)=>sum+item.value,0);
  if(total>0){
    const areas=positive.map(item=>item.value/total*width*contentHeight),rectangles=squarify(areas,width,contentHeight);
    positive.forEach((item,index)=>{
      const box=rectangles[index],rect=svgElement("rect",{x:box.x,y:box.y,width:box.width,height:box.height,fill:color(item.index),class:"insight-treemap-rect"});
      const title=svgElement("title");title.textContent=`${item.label}: ${measureText(item.value,chart)}`;rect.append(title);
      if(!chart.demo)activateNote(rect,valueAt(item.row,columns,chart.note_id_column));svg.append(rect);
      if(box.width>52&&box.height>24){const text=svgElement("text",{x:box.x+5,y:box.y+17,class:"insight-category-label"});text.textContent=`${compactLabel(item.label)} · ${item.value}`;svg.append(text);}
    });
  } else if(!zeros.length) return;
  zeros.forEach((item,index)=>{
    const x=(index%4)*(width/4)+5,y=contentHeight+20+Math.floor(index/4)*22;
    const text=svgElement("text",{x,y,class:"insight-category-label insight-treemap-zero"});text.textContent=`${compactLabel(item.label)} · ${measureText(0,chart)}`;
    const title=svgElement("title");title.textContent=`${item.label}: ${measureText(0,chart)}`;text.append(title);svg.append(text);
  });
}

function squarify(areas,width,height) {
  const remaining=[...areas],rectangles=[];let x=0,y=0,w=width,h=height;
  const worst=(row,side)=>{if(!row.length||side<=0)return Infinity;const sum=row.reduce((a,b)=>a+b,0),min=Math.min(...row),max=Math.max(...row);return Math.max(side*side*max/(sum*sum),sum*sum/(side*side*min));};
  while(remaining.length&&w>0&&h>0){
    const row=[];let side=Math.min(w,h);
    while(remaining.length&&(row.length===0||worst([...row,remaining[0]],side)<=worst(row,side)))row.push(remaining.shift());
    const rowArea=row.reduce((a,b)=>a+b,0);
    if(w>=h){const strip=rowArea/h;let yy=y;for(const area of row){const rh=area/strip;rectangles.push({x,y:yy,width:strip,height:rh});yy+=rh;}x+=strip;w-=strip;}
    else {const strip=rowArea/w;let xx=x;for(const area of row){const rw=area/strip;rectangles.push({x:xx,y,width:rw,height:strip});xx+=rw;}y+=strip;h-=strip;}
  }
  return rectangles;
}

function drawScatter(svg, chart, columns, rows) {
  const points=rows.map((row,index)=>({row,index,x:row[columns.indexOf(chart.x_measure_column)],y:row[columns.indexOf(chart.y_measure_column)],area:valueAt(row,columns,chart.area_column),series:valueAt(row,columns,chart.series_column)}))
    .filter(point=>typeof point.x==="number"&&Number.isFinite(point.x)&&typeof point.y==="number"&&Number.isFinite(point.y));
  const width=740,height=330,left=64,right=710,top=28,bottom=260;
  svg.setAttribute("viewBox",`0 0 ${width} ${height}`);
  if(!points.length)return;
  const extent=(values)=>{let min=Math.min(...values),max=Math.max(...values);if(min===max){const pad=Math.abs(min)*.05||.5;min-=pad;max+=pad;}return [min,max];};
  const [xmin,xmax]=extent(points.map(point=>point.x)),[ymin,ymax]=extent(points.map(point=>point.y));
  const xPos=value=>left+(value-xmin)/(xmax-xmin)*(right-left),yPos=value=>bottom-(value-ymin)/(ymax-ymin)*(bottom-top);
  const xAxis=ymin<=0&&ymax>=0?yPos(0):bottom,yAxis=xmin<=0&&xmax>=0?xPos(0):left;
  svg.append(svgElement("path",{d:`M${left} ${xAxis}H${right}M${yAxis} ${top}V${bottom}`,class:"insight-axis"}));
  for(const [text,x,y,anchor] of [[String(xmin),left,bottom+17,"start"],[String(xmax),right,bottom+17,"end"],[String(ymin),left-6,bottom,"end"],[String(ymax),left-6,top+4,"end"]]){const tick=svgElement("text",{x,y,"text-anchor":anchor,class:"insight-value-label"});tick.textContent=text;svg.append(tick);}
  if(chart.x_label){const label=svgElement("text",{x:(left+right)/2,y:height-3,"text-anchor":"middle",class:"insight-category-label"});label.textContent=chart.x_label;svg.append(label);}
  if(chart.y_label){const label=svgElement("text",{x:left,y:15,class:"insight-category-label"});label.textContent=chart.y_label;svg.append(label);}
  const series=[...new Set(points.map(point=>point.series).filter(value=>value!==null&&value!==undefined))],maxArea=Math.max(0,...points.map(point=>typeof point.area==="number"&&point.area>=0?point.area:0));
  points.forEach(point=>{
    const radius=typeof point.area==="number"&&point.area>=0?(point.area===0?2.5:22*Math.sqrt(point.area/maxArea)):5;
    const colorIndex=series.length&&series.indexOf(point.series)>=0?series.indexOf(point.series):point.index;
    const circle=svgElement("circle",{cx:xPos(point.x),cy:yPos(point.y),r:radius,fill:color(colorIndex),class:"insight-scatter-point"});
    const title=svgElement("title");title.textContent=`${chart.x_label||"x"}: ${point.x} · ${chart.y_label||"y"}: ${point.y}${chart.area_column?` · ${chart.value_label||"area"}: ${point.area===null?"missing":measureText(point.area,chart)}`:""}`;circle.append(title);
    if(!chart.demo)activateNote(circle,valueAt(point.row,columns,chart.note_id_column));svg.append(circle);
  });
}

function drawStackedBars(svg, chart, columns, rows) {
  const groups=new Map(),seriesOrder=[];
  rows.forEach(row=>{
    const rawCategory=valueAt(row,columns,chart.x_column),rawSeries=valueAt(row,columns,chart.series_column);
    const category=String(rawCategory??""),series=String(rawSeries??""),raw=valueAt(row,columns,chart.value_column);
    if(rawCategory===null||rawSeries===null||!category.trim()||!series.trim())return;
    if(!seriesOrder.includes(series))seriesOrder.push(series);
    if(!groups.has(category))groups.set(category,new Map());const group=groups.get(category);
    const existing=group.get(series)||{value:0,count:0,missing:false,id:null,row};
    if(raw===null){existing.missing=true;group.set(series,existing);return;}
    if(typeof raw!=="number"||!Number.isFinite(raw))return;
    existing.value+=raw;existing.count+=1;
    if(existing.count===1)existing.id=valueAt(row,columns,chart.note_id_column);else existing.id=null;
    group.set(series,existing);
  });
  const categories=[...groups.keys()],width=Math.max(720,100+categories.length*86),height=310,left=54,right=width-24,top=28,bottom=242,baseline=160;
  const maxPositive=Math.max(1,...[...groups.values()].map(group=>[...group.values()].filter(item=>!item.missing).reduce((sum,item)=>sum+Math.max(0,item.value),0)));
  const maxNegative=Math.max(1,...[...groups.values()].map(group=>[...group.values()].filter(item=>!item.missing).reduce((sum,item)=>sum+Math.abs(Math.min(0,item.value)),0)));
  const positiveScale=(baseline-top)/maxPositive,negativeScale=(bottom-baseline)/maxNegative,slot=(right-left)/Math.max(1,categories.length),barWidth=Math.min(48,slot*.62);
  svg.setAttribute("viewBox",`0 0 ${width} ${height}`);svg.append(svgElement("path",{d:`M${left} ${baseline}H${right}`,class:"insight-axis"}));
  categories.forEach((category,index)=>{
    const group=groups.get(category),center=left+slot*(index+.5);let positive=baseline,negative=baseline;
    seriesOrder.forEach((series,seriesIndex)=>{
      const item=group.get(series);if(!item||item.missing||item.count===0)return;const amount=item.value;
      const isPositive=amount>=0,scale=isPositive?positiveScale:negativeScale,segmentHeight=Math.abs(amount)*scale;
      const y=isPositive?positive-segmentHeight:negative,rectHeight=amount===0?2:Math.max(.5,segmentHeight);
      if(isPositive)positive-=segmentHeight;else negative+=segmentHeight;
      const rect=svgElement("rect",{x:center-barWidth/2,y:amount===0?baseline-1:y,width:barWidth,height:rectHeight,fill:color(seriesIndex),class:`insight-stacked-segment${amount===0?" insight-stacked-zero":""}`});
      const title=svgElement("title");title.textContent=`${category} · ${series}: ${measureText(amount,chart)}`;rect.append(title);
      if(!chart.demo&&item.count===1)activateNote(rect,item.id);svg.append(rect);
    });
    const label=svgElement("text",{x:center,y:bottom+18,"text-anchor":"middle",class:"insight-category-label"});label.textContent=compactLabel(category);svg.append(label);
  });
  const zeroNote=rows.some(row=>valueAt(row,columns,chart.value_column)===0);
  if(zeroNote){const note=svgElement("text",{x:left,y:height-8,class:"insight-value-label"});note.textContent=chart.value_label||"0";svg.append(note);}
}

function mapPoints(chart, columns, rows) {
  const indexes = {
    latitude: columns.indexOf(chart.latitude_column),
    longitude: columns.indexOf(chart.longitude_column),
    noteId: columns.indexOf(chart.note_id_column),
    label: columns.indexOf(chart.label_column),
  };
  if ([indexes.latitude,indexes.longitude,indexes.label].some(index => index < 0)) return [];
  return rows.map(row => ({
    latitude: Number(row[indexes.latitude]), longitude: Number(row[indexes.longitude]),
    noteId: indexes.noteId < 0 ? "" : String(row[indexes.noteId] ?? ""), label: String(row[indexes.label] ?? ""),
  })).filter(point => Number.isFinite(point.latitude) && point.latitude >= -90 && point.latitude <= 90
    && Number.isFinite(point.longitude) && point.longitude >= -180 && point.longitude <= 180
    && (chart.demo || point.noteId.trim()) && point.label.trim());
}

function drawMap(svg, chart, columns, rows, title) {
  const width = 360, height = 240, inset = 24;
  const language = document.documentElement.lang?.split("-")[0] || "en";
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const coordinateDescription = ({es: "Coordenadas aproximadas de latitud y longitud.", ca: "Coordenades aproximades de latitud i longitud.", fr: "Coordonnées approximatives de latitude et longitude.", en: "Approximate latitude and longitude coordinates."})[language] || "Approximate latitude and longitude coordinates.";
  svg.setAttribute("aria-label", `${title}. ${coordinateDescription}`);
  const points = mapPoints(chart, columns, rows);
  if (!points.length) return;
  const minLongitude = Math.min(...points.map(point => point.longitude));
  const maxLongitude = Math.max(...points.map(point => point.longitude));
  const minLatitude = Math.min(...points.map(point => point.latitude));
  const maxLatitude = Math.max(...points.map(point => point.latitude));
  const lonSpan = Math.max(maxLongitude - minLongitude, 0.02);
  const latSpan = Math.max(maxLatitude - minLatitude, 0.02);
  const centerLongitude = (minLongitude + maxLongitude) / 2;
  const centerLatitude = (minLatitude + maxLatitude) / 2;
  const span = Math.max(lonSpan / (width - inset * 2), latSpan / (height - inset * 2)) * 1.2;
  const project = point => ({
    x: width / 2 + (point.longitude - centerLongitude) / span,
    y: height / 2 - (point.latitude - centerLatitude) / span,
  });
  const format = value => new Intl.NumberFormat("en", {maximumFractionDigits: 3}).format(value);
  const grid = svgElement("g", {class: "insight-map-grid", "aria-hidden": "true"});
  for (let index = 0; index <= 4; index += 1) {
    const x = inset + (width - inset * 2) * index / 4;
    const y = inset + (height - inset * 2) * index / 4;
    grid.append(svgElement("path", {d: `M${x} ${inset}V${height - inset}`, class: "insight-map-grid-line"}));
    grid.append(svgElement("path", {d: `M${inset} ${y}H${width - inset}`, class: "insight-map-grid-line"}));
    const longitude = svgElement("text", {x, y: height - 4, "text-anchor": index === 0 ? "start" : index === 4 ? "end" : "middle", class: "insight-map-coordinate"});
    longitude.textContent = `${format(centerLongitude + (x - width / 2) * span)}°`;
    svg.append(longitude);
    const latitude = svgElement("text", {x: 2, y: y + 4, "text-anchor": "start", class: "insight-map-coordinate"});
    latitude.textContent = `${format(centerLatitude - (y - height / 2) * span)}°`;
    svg.append(latitude);
  }
  svg.append(grid);
  for (const [index, point] of points.entries()) {
    const position = project(point);
    const circle = svgElement("circle", {cx: position.x, cy: position.y, r: 8, class: "insight-map-marker", fill: color(index)});
    const markerTitle = svgElement("title");
    markerTitle.textContent = `${point.label} · ${format(point.latitude)}, ${format(point.longitude)}`;
    circle.append(markerTitle);
    if(point.noteId && !chart.demo){const marker=svgElement("a",{href:"#notes",role:"link",tabindex:0,class:"insight-map-link"});marker.setAttribute("aria-label",`${point.label} · ${format(point.latitude)}, ${format(point.longitude)}`);marker.dataset.noteId=point.noteId;marker.append(circle);const open=event=>{event.preventDefault?.();document.dispatchEvent(new CustomEvent("odyssey:open-note",{detail:{note_id:point.noteId}}));};marker.addEventListener("click",open);marker.addEventListener("keydown",event=>{if(event.key==="Enter"||event.key===" ")open(event);});svg.append(marker);}else svg.append(circle);
    const label = svgElement("text", {x: position.x + 12, y: position.y - 10, class: "insight-map-label"});
    label.textContent = point.label;
    svg.append(label);
  }
}

function svgElement(tag, attributes = {}) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
  return element;
}
function color(index) { return typeof getComputedStyle === "function" ? getComputedStyle(document.documentElement).getPropertyValue(palette[index % palette.length]).trim() || "#8e72d8" : "#8e72d8"; }
function drawKpi(svg, value, unit) {
  const number = svgElement("text", {x: 180, y: 92, "text-anchor": "middle", class: "insight-kpi-value"});
  number.textContent = new Intl.NumberFormat(document.documentElement.lang || "es").format(value);
  svg.append(number);
  if (unit) { const label = svgElement("text", {x: 180, y: 124, "text-anchor": "middle", class: "insight-kpi-unit"}); label.textContent = unit; svg.append(label); }
}
function drawBars(svg, items) {
  const data = items.slice(0, 12);
  const max = Math.max(1, ...data.map((item) => item.value));
  const gap = 12;
  const width = Math.max(18, (650 - gap * Math.max(0, data.length - 1)) / Math.max(1, data.length));
  svg.append(svgElement("path", {d: "M44 250H690", class: "insight-axis"}));
  data.forEach((item, index) => {
    const x = 48 + index * (width + gap);
    const height = Math.max(2, 190 * item.value / max);
    svg.append(svgElement("rect", {x, y: 245 - height, width, height, rx: 5, fill: color(index), class: "insight-bar"}));
    const value = svgElement("text", {x: x + width / 2, y: 235 - height, "text-anchor": "middle", class: "insight-value-label"});
    value.textContent = String(item.value);
    svg.append(value);
    const label = svgElement("text", {x: x + width / 2, y: 270, "text-anchor": "middle", class: "insight-category-label"});
    label.textContent = compactLabel(item.label);
    svg.append(label);
  });
}
function drawLine(svg, items) {
  const data = items.slice(-30);
  const max = Math.max(1, ...data.map((item) => item.value));
  const step = data.length > 1 ? 640 / (data.length - 1) : 0;
  const points = data.map((item, index) => `${40 + step * index},${240 - (190 * item.value / max)}`).join(" ");
  svg.append(svgElement("path", {d: "M40 250H680", class: "insight-axis"}));
  if (points) svg.append(svgElement("polyline", {points, class: "insight-line"}));
  data.forEach((item, index) => {
    const circle = svgElement("circle", {cx: 40 + step * index, cy: 240 - 190 * item.value / max, r: 3.5, class: "insight-line-point"});
    svg.append(circle);
  });
  for (const index of [0, Math.floor((data.length - 1) / 2), data.length - 1]) {
    const item = data[index];
    if (!item) continue;
    const label = svgElement("text", {x: 40 + step * index, y: 275, "text-anchor": index === 0 ? "start" : index === data.length - 1 ? "end" : "middle", class: "insight-category-label"});
    label.textContent = item.label;
    svg.append(label);
  }
}
function drawDonut(svg, items) {
  const total = items.reduce((sum, item) => sum + Math.max(0, item.value), 0);
  if (!total) return drawKpi(svg, 0, "");
  svg.setAttribute("viewBox", "0 0 220 220");
  const circumference = 2 * Math.PI * 72;
  let offset = 0;
  items.forEach((item, index) => {
    const segment = circumference * Math.max(0, item.value) / total;
    const ring = svgElement("circle", {cx: 110, cy: 110, r: 72, fill: "none", stroke: color(index), "stroke-width": 24,
      "stroke-dasharray": `${segment} ${circumference - segment}`, "stroke-dashoffset": -offset, transform: "rotate(-90 110 110)", class: "insight-donut-ring"});
    svg.append(ring);
    offset += segment;
  });
  const center = svgElement("text", {x: 110, y: 118, "text-anchor": "middle", class: "insight-donut-total"});
  center.textContent = new Intl.NumberFormat(document.documentElement.lang || "es").format(total);
  svg.append(center);
}
function compactLabel(value) { return String(value).length > 16 ? `${String(value).slice(0, 15)}…` : String(value); }

const athenaDemoLabels = {
  en: {bar:"Notes by type",line:"Notes over time",donut:"Share by type",kpi:"Workspace notes",map:"Example places",graph:"Note connections",heatmap:"Activity by day",timeline:"Recorded moments",gantt:"Project schedule",bubble:"Bubble groups",treemap:"Category sizes",stacked_bar:"Positive and negative totals",scatter:"Measure relationship",person:"Person",project:"Project",document:"Document",date:"Date",notes:"Notes",north:"North",garden:"Garden",guide:"Field guide",meeting:"Planning",visit:"Visit",partial:"Month known; day unknown",planned:"Planned",actual:"Actual",target:"Target",amount:"Amount",items:"Items",created:"Created",removed:"Removed",category:"Category",group:"Group",measureX:"Change X",measureY:"Change Y"},
  es: {bar:"Notas por tipo",line:"Notas en el tiempo",donut:"Proporción por tipo",kpi:"Notas del espacio",map:"Lugares de ejemplo",graph:"Conexiones entre notas",heatmap:"Actividad por día",timeline:"Momentos anotados",gantt:"Plan del proyecto",bubble:"Grupos de burbujas",treemap:"Tamaño por categoría",stacked_bar:"Totales positivos y negativos",scatter:"Relación entre medidas",person:"Persona",project:"Proyecto",document:"Documento",date:"Fecha",notes:"Notas",north:"Norte",garden:"Jardín",guide:"Guía de campo",meeting:"Planificación",visit:"Visita",partial:"Mes conocido; día desconocido",planned:"Previsto",actual:"Real",target:"Objetivo",amount:"Cantidad",items:"Elementos",created:"Creados",removed:"Retirados",category:"Categoría",group:"Grupo",measureX:"Cambio X",measureY:"Cambio Y"},
  ca: {bar:"Notes per tipus",line:"Notes al llarg del temps",donut:"Proporció per tipus",kpi:"Notes de l'espai",map:"Llocs d'exemple",graph:"Connexions entre notes",heatmap:"Activitat per dia",timeline:"Moments anotats",gantt:"Planificació del projecte",bubble:"Grups de bombolles",treemap:"Mida per categoria",stacked_bar:"Totals positius i negatius",scatter:"Relació entre mesures",person:"Persona",project:"Projecte",document:"Document",date:"Data",notes:"Notes",north:"Nord",garden:"Jardí",guide:"Guia de camp",meeting:"Planificació",visit:"Visita",partial:"Mes conegut; dia desconegut",planned:"Previst",actual:"Real",target:"Objectiu",amount:"Quantitat",items:"Elements",created:"Creats",removed:"Retirats",category:"Categoria",group:"Grup",measureX:"Canvi X",measureY:"Canvi Y"},
  fr: {bar:"Notes par type",line:"Notes au fil du temps",donut:"Part par type",kpi:"Notes de l'espace",map:"Lieux fictifs",graph:"Liens entre notes",heatmap:"Activité par jour",timeline:"Moments consignés",gantt:"Calendrier du projet",bubble:"Groupes de bulles",treemap:"Taille par catégorie",stacked_bar:"Totaux positifs et négatifs",scatter:"Relation entre mesures",person:"Personne",project:"Projet",document:"Document",date:"Date",notes:"Notes",north:"Nord",garden:"Jardin",guide:"Guide de terrain",meeting:"Planification",visit:"Visite",partial:"Mois connu ; jour inconnu",planned:"Prévu",actual:"Réel",target:"Objectif",amount:"Quantité",items:"Éléments",created:"Créés",removed:"Retirés",category:"Catégorie",group:"Groupe",measureX:"Variation X",measureY:"Variation Y"},
};

export function athenaDemoFixtures(formats, language = "en") {
  const l = athenaDemoLabels[language] || athenaDemoLabels.en;
  const fixtures = {
    bar: {chart:{type:"bar",title:l.bar,x_column:"type",value_column:"count",series_column:null,x_label:l.person,value_label:l.notes,unit:""},columns:["type","count"],rows:[[l.person,4],[l.project,3],[l.document,2]]},
    line: {chart:{type:"line",title:l.line,x_column:"week",value_column:"count",series_column:null,x_label:l.date,value_label:l.notes,unit:""},columns:["week","count"],rows:[["2026-12-01",2],["2026-12-08",4],["2026-12-15",3]]},
    donut: {chart:{type:"donut",title:l.donut,x_column:"type",value_column:"count",series_column:null,x_label:l.person,value_label:l.notes,unit:""},columns:["type","count"],rows:[[l.person,4],[l.project,3],[l.document,2]]},
    kpi: {chart:{type:"kpi",title:l.kpi,x_column:null,value_column:"count",series_column:null,x_label:"",value_label:l.notes,unit:""},columns:["count"],rows:[[9]]},
    map: {chart:{type:"map",demo:true,title:l.map,x_column:"longitude",value_column:"latitude",series_column:null,x_label:"",value_label:"",unit:"",latitude_column:"latitude",longitude_column:"longitude",note_id_column:null,label_column:"place"},columns:["place","latitude","longitude"],rows:[[l.north,48.1,2.1],[l.garden,45.7,4.8]]},
    graph: {chart:{type:"graph",demo:true,title:l.graph,row_kind_column:"kind",node_id_column:"id",node_label_column:"label",node_type_column:"type",source_id_column:"source_id",source_label_column:"source",source_type_column:"source_type",target_id_column:"target_id",target_label_column:"target",target_type_column:"target_type",edge_label_column:"relation",occurrence_count_column:"count",note_id_column:null},columns:["kind","id","label","type","source_id","source","source_type","target_id","target","target_type","relation","count"],rows:[["edge",null,null,null,"demo-a",l.meeting,l.project,"demo-b",l.guide,l.document,"reference",2],["node","demo-c",l.north,l.person,null,null,null,null,null,null,null,null]]},
    heatmap: {chart:{type:"heatmap",mode:"calendar",title:l.heatmap,x_column:"day",value_column:"count"},columns:["day","count"],rows:[["2026-12-01",0],["2026-12-03",3],["2026-12-05",1]]},
    timeline: {chart:{type:"timeline",title:l.timeline,x_column:"date",label_column:"event"},columns:["date","event"],rows:[["2026-12",l.partial],["2026-12-03",l.visit]]},
    gantt: {chart:{type:"gantt",demo:true,title:l.gantt,x_column:"task",value_label:l.planned,y_label:l.actual,start_date_column:"planned_start",end_date_column:"planned_end",actual_start_column:"actual_start",actual_end_column:"actual_end",note_id_column:"task_id",dependency_column:"depends_on"},columns:["task_id","task","planned_start","planned_end","actual_start","actual_end","depends_on"],rows:[["demo-task-a",l.meeting,"2026-12-01","2026-12-10","2026-12-02","2026-12-12",null],["demo-task-b",l.visit,"2026-12-08","2026-12-16",null,null,"demo-task-a"],["demo-task-c",l.guide,null,"2026-12-20",null,null,"missing-task"]]},
    bubble: {chart:{type:"bubble",demo:true,title:l.bubble,x_column:"category",value_column:"amount",series_column:"group",note_id_column:null,value_label:l.amount,unit:""},columns:["category","amount","group"],rows:[[l.person,36,l.created],[l.project,9,l.removed],[l.document,0,l.created]]},
    treemap: {chart:{type:"treemap",demo:true,title:l.treemap,x_column:"category",value_column:"amount",note_id_column:null,value_label:l.items,unit:""},columns:["category","amount"],rows:[[l.person,12],[l.project,7],[l.document,3],[l.north,0]]},
    stacked_bar: {chart:{type:"stacked_bar",demo:true,title:l.stacked_bar,x_column:"category",value_column:"amount",series_column:"group",value_label:l.items,unit:""},columns:["category","group","amount"],rows:[[l.person,l.created,5],[l.person,l.removed,-2],[l.project,l.created,0],[l.project,l.removed,null],[l.document,l.created,3]]},
    scatter: {chart:{type:"scatter",demo:true,title:l.scatter,x_measure_column:"x",y_measure_column:"y",area_column:"area",series_column:"group",x_label:l.measureX,y_label:l.measureY,value_label:l.amount,unit:""},columns:["x","y","area","group"],rows:[[-4,-2,16,l.created],[0,0,0,l.removed],[3,5,25,l.created]]},
  };
  return [...new Set(formats)].filter(format=>Object.hasOwn(fixtures,format)).map(format=>fixtures[format]);
}

export function renderAthenaDemos(formats, translate, language = "en") {
  const fixtures = athenaDemoFixtures(formats, language);
  if (!fixtures.length) return null;
  const headings = {es:"Ejemplos ficticios",ca:"Exemples ficticis",fr:"Exemples fictifs",en:"Fictional examples"};
  const section = document.createElement("section"); section.className = "athena-visualization-demos";
  const heading = document.createElement("p"); heading.className = "athena-demo-heading"; heading.textContent = headings[language] || headings.en; section.append(heading);
  for (const fixture of fixtures) section.append(renderInsightsChart(fixture, translate));
  return section;
}
