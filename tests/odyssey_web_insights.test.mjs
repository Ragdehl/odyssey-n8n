import assert from "node:assert/strict";
import test from "node:test";
import {mountInsights} from "../odyssey_web/insights.js";
import {renderInsightsChart} from "../odyssey_web/insights-chart.js";
import {athenaDemoFixtures, renderAthenaDemos} from "../odyssey_web/insights-chart.js";
import {uiText} from "../odyssey_web/ui-text.js";

class NodeStub {
  constructor(tag = "div") {
    this.tagName = tag; this.children = []; this.listeners = new Map(); this.attributes = {};
    this.dataset = {}; this.className = ""; this.value = ""; this.disabled = false;
    this.hidden = false; this.textContent = ""; this.style = {};
    this.classList = {add: (name) => { this.className += ` ${name}`; }};
  }
  append(...items) { this.children.push(...items); }
  prepend(...items) { this.children.unshift(...items); }
  replaceChildren(...items) { this.children = [...items]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
  querySelector(selector) { return selector === "button[type=submit]" ? this.submitButton ?? null : null; }
  focus() { this.focused = true; }
  showModal() { this.open = true; }
  close() { this.open = false; this.listeners.get("close")?.(); }
}
function treeText(node) { return `${node.textContent || ""}${node.children.map(treeText).join("")}`; }
function chartWidget(id, kind, question, layout = {order: 0, width: "wide", height: "tall"}) {
  const type = kind === "by_type" ? "donut" : kind === "total" ? "kpi" : "line";
  const columns = type === "donut" ? ["type", "value"] : type === "kpi" ? ["value"] : ["day", "value"];
  const rows = type === "donut" ? [["person", 2], ["document", 1]] : type === "kpi" ? [[4]] : [["2026-12-08", 2]];
  return {id, kind, question, chart: {type, title: kind, x_column: columns[0], value_column: "value", x_label: "Day", value_label: "Notes", unit: ""},
    layout, state: "ready", columns, rows};
}

test("Athena's available-format examples are localized static data and never open note IDs", () => {
  const document = new NodeStub("document"); document.documentElement = {lang:"es"};
  document.createElement = tag => new NodeStub(tag); document.createElementNS = (_ns,tag) => new NodeStub(tag);
  globalThis.document=document;globalThis.CustomEvent=class {constructor(_name,init){this.detail=init.detail;}};globalThis.getComputedStyle=()=>({getPropertyValue:()=>"#8866cc"});
  const formats=["bar","line","donut","kpi","map","graph","heatmap","timeline","gantt","bubble","treemap","stacked_bar","scatter"],fixtures=athenaDemoFixtures(formats,"es");
  assert.deepEqual(fixtures.map(item=>item.chart.type),formats);
  for(const fixture of fixtures){const figure=renderInsightsChart(fixture);const visit=node=>[node,...node.children.flatMap(visit)];assert.equal(visit(figure).some(node=>node.attributes?.role==="link"),false,`${fixture.chart.type} demo must not open an invented note`);}
  const section=renderAthenaDemos(formats, key=>key, "es");
  assert.equal(section.children[0].textContent,"Ejemplos ficticios");
  assert.equal(section.children.filter(node=>node.tagName==="figure").length,formats.length);
  const gantt=renderInsightsChart(athenaDemoFixtures(["gantt"],"es")[0]);
  assert.match(treeText(gantt),/2026-12-01/);assert.match(treeText(gantt),/2026-12-12/);
});

test("graph, heatmap and timeline render from their explicit columns and preserve note navigation", () => {
  const document = new NodeStub("document");
  document.documentElement = {lang:"en"};
  document.createElement = tag => new NodeStub(tag);
  document.createElementNS = (_ns, tag) => new NodeStub(tag);
  document.createTextNode = text => Object.assign(new NodeStub("text"), {textContent:text});
  const dispatched=[]; document.dispatchEvent = event => dispatched.push(event.detail);
  globalThis.document=document;globalThis.CustomEvent=class {constructor(_name,init){this.detail=init.detail;}};
  globalThis.getComputedStyle=()=>({getPropertyValue:()=>"#8866cc"});
  const graph=renderInsightsChart({chart:{type:"graph",title:"Connections",row_kind_column:"kind",node_id_column:"node_id",node_label_column:"node",node_type_column:"type",source_id_column:"source_id",source_label_column:"source",source_type_column:"source_type",target_id_column:"target_id",target_label_column:"target",target_type_column:"target_type",edge_label_column:"edge_label",occurrence_count_column:"count"},columns:["kind","node_id","node","type","source_id","source","source_type","target_id","target","target_type","edge_label","count"],rows:[["edge",null,null,null,"n1","Ada","person","n2","Guide","document","ref",2],["node","n3","Isolated","project",null,null,null,null,null,null,null,null]]});
  assert.match(treeText(graph),/Ada/);assert.match(treeText(graph),/Isolated/);assert.match(treeText(graph),/2/);
  const link=graph.children[0].children.find(node=>node.attributes.class==="insight-graph-node");
  link.listeners.get("keydown")({key:"Enter",preventDefault(){}});
  assert.deepEqual(dispatched,[{note_id:"n1"}]);
  const heat=renderInsightsChart({chart:{type:"heatmap",mode:"calendar",title:"Activity",x_column:"day",value_column:"count"},columns:["day","count"],rows:[["2026-12-01",0],["2026-12-03",2]]});
  assert.equal(heat.children[0].children.filter(node=>node.attributes.class==="insight-heat-cell").length,2,"missing calendar date stays absent, while observed zero remains a cell");
  const timeline=renderInsightsChart({chart:{type:"timeline",title:"Events",x_column:"date",label_column:"event"},columns:["date","event"],rows:[["2026-12","Partial date"],["2026-12-03","Full date"]]});
  assert.match(treeText(timeline),/2026-12/);assert.match(treeText(timeline),/Partial date/);
});

test("Gantt distinguishes planned and actual ranges and only draws evidenced dependencies", () => {
  const document=new NodeStub("document");document.documentElement={lang:"en"};document.createElement=tag=>new NodeStub(tag);document.createElementNS=(_ns,tag)=>new NodeStub(tag);globalThis.document=document;globalThis.CustomEvent=class {constructor(_name,init){this.detail=init.detail;}};
  const chart={type:"gantt",title:"Schedule",x_column:"task",start_date_column:"planned_start",end_date_column:"planned_end",actual_start_column:"actual_start",actual_end_column:"actual_end",note_id_column:"task_id",dependency_column:"depends_on",value_label:"Planned",y_label:"Actual"};
  const figure=renderInsightsChart({chart,columns:["task_id","task","planned_start","planned_end","actual_start","actual_end","depends_on"],rows:[["t1","Planning","2026-12-01","2026-12-10","2026-12-02","2026-12-12",null],["t2","Visit","2026-12-08","2026-12-16",null,null,"t1"],["t3","Guide",null,"2026-12-20",null,null,"missing"]]});
  const visit=node=>[node,...node.children.flatMap(visit)];const nodes=visit(figure);
  assert.equal(nodes.filter(node=>node.attributes?.class?.includes("insight-gantt-bar")).length,3);
  assert.equal(nodes.filter(node=>node.attributes?.class==="insight-gantt-dependency").length,1,"unknown dependency IDs are not drawn");
  assert.equal(nodes.filter(node=>node.attributes?.class==="insight-gantt-dependency-arrow").length,1,"dependency direction is visible");
  assert.match(treeText(figure),/2026-12-12/);assert.match(treeText(figure),/Planned: \?\s+–\s+2026-12-20/);
  const clickable=nodes.find(node=>node.attributes?.role==="link");assert.ok(clickable);
  let opened;document.dispatchEvent=event=>{opened=event.detail;};clickable.listeners.get("keydown")({key:"Enter",preventDefault(){}});assert.deepEqual(opened,{note_id:"t1"});
});

test("bubble area, treemap area, signed stacked bars, and scatter axes preserve the measures", () => {
  const document=new NodeStub("document");document.documentElement={lang:"en"};document.createElement=tag=>new NodeStub(tag);document.createElementNS=(_ns,tag)=>new NodeStub(tag);globalThis.document=document;globalThis.CustomEvent=class {constructor(_name,init){this.detail=init.detail;}};globalThis.getComputedStyle=()=>({getPropertyValue:()=>"#8866cc"});
  const all=node=>[node,...node.children.flatMap(all)];
  const bubble=renderInsightsChart({chart:{type:"bubble",title:"Area",x_column:"name",value_column:"value",series_column:"series"},columns:["name","value","series"],rows:[["Large",100,"A"],["Small",25,"B"],["Zero",0,"A"]]});
  const circles=all(bubble).filter(node=>node.attributes?.class==="insight-bubble");assert.equal(circles.length,3);assert.equal(Number(circles[0].attributes.r)**2/Number(circles[1].attributes.r)**2,4);assert.match(treeText(bubble),/Zero · A · 0/);
  const treemap=renderInsightsChart({chart:{type:"treemap",title:"Area",x_column:"name",value_column:"value"},columns:["name","value"],rows:[["Large",80],["Small",20],["Zero",0]]});
  const tiles=all(treemap).filter(node=>node.attributes?.class==="insight-treemap-rect");const tileAreas=tiles.map(node=>Number(node.attributes.width)*Number(node.attributes.height));assert.equal(tileAreas.length,2);assert.ok(Math.abs(tileAreas[0]/tileAreas[1]-4)<.02);assert.match(treeText(treemap),/Zero · 0/);
  const stacked=renderInsightsChart({chart:{type:"stacked_bar",title:"Signed",x_column:"category",value_column:"value",series_column:"series",value_label:"Observed zero"},columns:["category","series","value"],rows:[["A","Up",5],["A","Down",-2],["B","Up",0],["B","Down",null]]});
  const segments=all(stacked).filter(node=>node.attributes?.class?.includes("insight-stacked-segment"));assert.equal(segments.length,3);assert.equal(segments.filter(node=>node.attributes?.class?.includes("insight-stacked-zero")).length,1);assert.ok(Number(segments.find(node=>Number(node.attributes.height)>2&&Number(node.attributes.y)>=160).attributes.y)>=160);assert.match(treeText(stacked),/Observed zero/);
  const scatter=renderInsightsChart({chart:{type:"scatter",title:"Cartesian",x_measure_column:"x",y_measure_column:"y",area_column:"area",x_label:"X",y_label:"Y"},columns:["x","y","area"],rows:[[-4,-3,16],[0,0,0],[4,5,25]]});
  const points=all(scatter).filter(node=>node.attributes?.class==="insight-scatter-point");assert.equal(points.length,3);assert.equal(points[1].attributes.cx,"387");assert.ok(Number(points[1].attributes.r)>0);assert.match(treeText(scatter),/X: 0/);
});

test("new Insights actions have labels in all supported interface languages", () => {
  const labels = ["es", "ca", "fr", "en"].map((lang) => uiText("insights.layoutDone", {}, {documentElement:{lang}}));
  assert.equal(new Set(labels).size, 4);
  for (const key of ["insights.createTitle", "insights.editTitle", "insights.cancel", "insights.delete", "insights.dragHandle", "insights.editLayout", "insights.widthLabel", "insights.heightLabel", "insights.resizeGuide", "insights.resizeDrag", "insights.resized", "insights.confirmDelete"])
    for (const lang of ["es", "ca", "fr", "en"])
      assert.notEqual(uiText(key, {}, {documentElement:{lang}}), key, `${key} should be translated for ${lang}`);
  for (const key of ["insights.suggestions", "insights.suggest.createdWeekly", "insights.suggest.types", "insights.suggest.referenced", "insights.suggest.updatedRecent"])
    for (const lang of ["es", "ca", "fr", "en"])
      assert.notEqual(uiText(key, {}, {documentElement:{lang}}), key, `${key} should be translated for ${lang}`);
  for (const key of ["notes.souls", "notes.soulsLabel", "insights.createByIris"])
    for (const lang of ["es", "ca", "fr", "en"])
      assert.notEqual(uiText(key, {count: 2}, {documentElement:{lang}}), key, `${key} should be translated for ${lang}`);
});

test("Insights migrates only untouched defaults, renders charts, and creates from the add card dialog", async () => {
  const document = new NodeStub("document");
  document.documentElement = {lang: "en"};
  document.createElement = (tag) => new NodeStub(tag);
  document.createElementNS = (_ns, tag) => new NodeStub(tag);
  document.createTextNode = (text) => Object.assign(new NodeStub("text"), {textContent: text});
  document.addEventListener = (name, callback) => document.listeners.set(name, callback);
  const nodes = new Map();
  for (const id of ["insights-dialog", "insights-dialog-form", "insights-dialog-question", "insights-dialog-title", "insights-dialog-label", "insights-dialog-save", "insights-dialog-cancel", "insights-dialog-delete", "insights-suggestions"])
    nodes.set(id, new NodeStub(id.includes("question") ? "textarea" : id.includes("form") ? "form" : "button"));
  document.getElementById = (id) => nodes.get(id) ?? null;
  globalThis.document = document;
  globalThis.CSS = {escape: (value) => value};
  globalThis.getComputedStyle = () => ({getPropertyValue: () => "#8866cc"});
  globalThis.confirm = () => true;

  const grid = new NodeStub("section");
  const status = new NodeStub("p");
  const layoutToggle = new NodeStub("button");
  const srOnly = new NodeStub("span");
  layoutToggle.replaceChildren = (...items) => { layoutToggle.children = [...items]; };
  const surface = new NodeStub("section");
  surface.querySelector = (selector) => selector === "#insights-grid" ? grid : selector === "#insights-status" ? status : selector === "#insights-layout-toggle" ? layoutToggle : null;
  const calls = [];
  let custom = null;
  const old = [
    chartWidget("created", "created_30_days", "insights.q.created", {order: 0, width: "wide", height: "tall"}),
    chartWidget("types", "by_type", "insights.q.types", {order: 1, width: "normal", height: "normal"}),
    chartWidget("linked", "most_referenced", "insights.q.referenced", {order: 2, width: "normal", height: "normal"}),
    chartWidget("total", "total", "insights.q.total", {order: 3, width: "compact", height: "normal"}),
  ];
  let current = old;
  const fetchImpl = async (_url, request) => {
    const body = JSON.parse(request.body); calls.push(body);
    if (body.operation === "layout") {
      const byId = new Map(body.widgets.map((item) => [item.id, item]));
      current = current.map((widget) => ({...widget, layout: byId.get(widget.id)})).sort((a, b) => a.layout.order - b.layout.order);
      return {ok: true, json: async () => ({ok: true})};
    }
    if (body.operation === "create") {
      custom = chartWidget("insight-1", "custom", body.question);
      return {ok: true, json: async () => ({widget: custom, explanation: "Query executed."})};
    }
    if (body.operation === "dashboard") return {ok: true, json: async () => ({workspace: "synthetic", widgets: [...current, ...(custom ? [custom] : [])]})};
    throw new Error(`unexpected operation ${body.operation}`);
  };
  const controller = mountInsights(surface, {endpoint: "/api/insights", fetchImpl});
  await controller.refresh();
  assert.deepEqual(calls.map((item) => item.operation), ["dashboard", "layout", "dashboard"]);
  assert.deepEqual(current.map((item) => item.kind), ["total", "by_type", "created_30_days", "most_referenced"]);
  assert.deepEqual(current.find((item) => item.kind === "created_30_days").layout, {id: "created", order: 2, width: "wide", height: "normal"});
  assert.equal(layoutToggle.attributes["aria-label"], "Edit layout");
  layoutToggle.listeners.get("click")();
  assert.equal(grid.children[0].className.includes("layout-mode"), true);
  const layoutControls = grid.children[0].children.find((child) => child.className === "insight-layout-controls");
  assert.ok(layoutControls.children.some((child) => child.className.includes("insight-resize-handle")));
  assert.ok(layoutControls.children.some((child) => child.className === "insight-layout-hint"));
  assert.deepEqual(layoutControls.children.filter((child) => child.className === "insight-layout-select-wrap").map((label) => label.children[1].attributes["aria-label"]), ["Width", "Height"]);
  assert.equal(calls.length, 3, "entering layout mode is local and does not request chart generation");
  layoutToggle.listeners.get("click")();
  assert.equal(grid.children.length, 5); // four cards plus the discreet add tile
  assert.equal(grid.children[0].children.some((child) => child.tagName === "figure"), true);
  assert.equal(grid.children[1].children.find((child) => child.tagName === "figure").children.some((child) => child.tagName === "ul"), true);
  assert.match(treeText(grid.children[2]), /How many notes were created/);

  grid.children[0].listeners.get("click")({target:{closest:()=>null},preventDefault(){}});
  assert.equal(nodes.get("insights-dialog").open, true);
  assert.equal(nodes.get("insights-dialog-delete").hidden, false);
  assert.equal(nodes.get("insights-dialog-delete").textContent, "Delete chart");
  assert.equal(nodes.get("insights-dialog-cancel").textContent, "Cancel");
  nodes.get("insights-dialog-cancel").listeners.get("click")();
  assert.deepEqual(calls.map((item) => item.operation), ["dashboard", "layout", "dashboard"]);

  const addCard = grid.children.at(-1);
  addCard.listeners.get("click")();
  assert.equal(nodes.get("insights-dialog").open, true);
  assert.equal(nodes.get("insights-dialog-delete").hidden, true);
  const beforeSuggestion = calls.length;
  const suggestionButtons = nodes.get("insights-suggestions").children;
  assert.equal(suggestionButtons.length, 4);
  suggestionButtons[0].listeners.get("click")();
  assert.equal(nodes.get("insights-dialog-question").value, "How many notes have I created each week?");
  assert.equal(calls.length, beforeSuggestion, "choosing a suggestion only fills the editable question");
  nodes.get("insights-dialog-question").value = "How many synthetic notes were added today?";
  await nodes.get("insights-dialog-form").listeners.get("submit")({preventDefault() {}});
  assert.equal(calls.at(-2).operation, "create");
  assert.equal(calls.at(-2).question, "How many synthetic notes were added today?");
  assert.equal(grid.children.length, 6);
  assert.match(treeText(grid.children.at(-2)), /How many synthetic notes were added today/);
  assert.equal(status.textContent, "Query executed.");
});

test("edited default questions/layout are preserved and do not trigger migration", async () => {
  const document = new NodeStub("document");
  document.documentElement = {lang: "en"}; document.createElement = (tag) => new NodeStub(tag);
  document.createElementNS = (_ns, tag) => new NodeStub(tag); document.createTextNode = (text) => Object.assign(new NodeStub("text"), {textContent: text});
  document.addEventListener = () => {}; document.getElementById = () => null;
  globalThis.document = document; globalThis.CSS = {escape: (value) => value}; globalThis.getComputedStyle = () => ({getPropertyValue: () => "#8866cc"});
  const grid = new NodeStub("section"), status = new NodeStub("p"), surface = new NodeStub("section");
  surface.querySelector = (selector) => selector === "#insights-grid" ? grid : selector === "#insights-status" ? status : null;
  const widgets = [
    chartWidget("created", "created_30_days", "insights.q.created", {order:0,width:"wide",height:"tall"}),
    chartWidget("types", "by_type", "my saved question", {order:1,width:"wide",height:"normal"}),
    chartWidget("linked", "most_referenced", "insights.q.referenced", {order:2,width:"normal",height:"normal"}),
    chartWidget("total", "total", "insights.q.total", {order:3,width:"compact",height:"normal"}),
  ];
  const calls = [];
  const fetchImpl = async (_url, request) => { const body = JSON.parse(request.body); calls.push(body); return {ok: true, json: async () => ({widgets})}; };
  await mountInsights(surface, {fetchImpl}).refresh();
  assert.deepEqual(calls.map((item) => item.operation), ["dashboard"]);
  assert.equal(grid.children.length, 5);
  assert.match(treeText(grid.children[1]), /my saved question/);
  assert.equal(grid.children[1].className.includes("insight-wide"), true);
});

test("a bar or KPI whose measure column is missing says so instead of drawing an empty axis or 0 (Iris DEV 25/12)", () => {
  const base = {columns: ["week", "notes_created"], rows: [["2026-44", 2], ["2026-45", 25], ["2026-46", 51], ["2026-47", 17]]};
  for (const type of ["bar", "kpi"]) {
    const figure = renderInsightsChart({...base, chart: {type, title: "Notes", x_column: "week", value_column: null}}, (key) => key);
    assert.equal(figure.children.length, 1);
    assert.equal(figure.children[0].textContent, "insights.chartIncomplete");
  }
  const drawn = renderInsightsChart({...base, chart: {type: "bar", title: "Notes", x_column: "week", value_column: "notes_created"}}, (key) => key);
  assert.ok(drawn.children.some((child) => child.tagName === "svg"));
});
