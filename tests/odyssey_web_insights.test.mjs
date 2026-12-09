import assert from "node:assert/strict";
import test from "node:test";
import {mountInsights} from "../odyssey_web/insights.js";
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
