import assert from "node:assert/strict";
import test from "node:test";
import {mountInsights} from "../odyssey_web/insights.js";

class NodeStub {
  constructor(tag = "div") {
    this.tagName = tag;
    this.children = [];
    this.listeners = new Map();
    this.attributes = {};
    this.dataset = {};
    this.className = "";
    this.value = "";
    this.disabled = false;
    this.textContent = "";
  }
  append(...items) { this.children.push(...items); }
  prepend(...items) { this.children.unshift(...items); }
  replaceChildren(...items) { this.children = [...items]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
  querySelector(selector) { return selector === "button[type=submit]" ? this.submitButton ?? null : null; }
}

function treeText(node) { return `${node.textContent || ""}${node.children.map(treeText).join("")}`; }
function chartWidget(id, kind, question) {
  return {id, kind, question, chart: {type: "line", title: "Daily notes", x_column: "day", value_column: "value", x_label: "Day", value_label: "Notes", unit: ""},
    layout: {order: 0, width: "wide", height: "tall"}, state: "ready", columns: ["day", "value"], rows: [["2026-12-08", 2]]};
}

test("Insights mounts the current dashboard, renders SVG, and submits the original question", async () => {
  const document = new NodeStub("document");
  document.documentElement = {lang: "en"};
  document.createElement = (tag) => new NodeStub(tag);
  document.createElementNS = (_ns, tag) => new NodeStub(tag);
  document.createTextNode = (text) => Object.assign(new NodeStub("text"), {textContent: text});
  document.addEventListener = (name, callback) => document.listeners.set(name, callback);
  globalThis.document = document;
  globalThis.getComputedStyle = () => ({getPropertyValue: () => "#8866cc"});

  const grid = new NodeStub("section");
  const status = new NodeStub("p");
  const question = new NodeStub("textarea");
  const createButton = new NodeStub("button");
  const form = new NodeStub("form");
  form.submitButton = createButton;
  const refreshButton = new NodeStub("button");
  const mapButton = new NodeStub("button");
  mapButton.disabled = true;
  const title = new NodeStub("h1");
  const subtitle = new NodeStub("p");
  const label = new NodeStub("label");
  const surface = new NodeStub("section");
  const selectors = new Map([
    ["#insights-grid", grid], ["#insights-status", status], ["#insights-create-form", form],
    ["#insights-question", question], ["#insights-refresh", refreshButton], ["#insights-maps", mapButton],
    ["#insights-title", title], [".insights-heading p", subtitle], [".insights-create-form label", label],
    ["#insights-create-form button[type=submit]", createButton],
  ]);
  surface.querySelector = (selector) => selectors.get(selector) ?? null;

  const calls = [];
  let custom = null;
  const fetchImpl = async (_url, request) => {
    const body = JSON.parse(request.body);
    calls.push(body);
    if (body.operation === "create") {
      custom = chartWidget("insight-1", "custom", body.question);
      return {ok: true, json: async () => ({widget: custom, explanation: "Query executed."})};
    }
    const widgets = [chartWidget("created", "created_30_days", "insights.q.created"),
      chartWidget("types", "by_type", "insights.q.types"),
      chartWidget("linked", "most_referenced", "insights.q.referenced"),
      chartWidget("total", "total", "insights.q.total"), ...(custom ? [custom] : [])];
    return {ok: true, json: async () => ({workspace: "synthetic", widgets})};
  };
  const controller = mountInsights(surface, {endpoint: "/api/insights", fetchImpl});
  await controller.refresh();
  assert.equal(grid.children.length, 4);
  assert.equal(grid.children[0].children.some((child) => child.tagName === "figure"), true);
  assert.match(treeText(grid.children[0]), /How many notes were created/);
  assert.equal(mapButton.disabled, true);

  question.value = "How many synthetic notes were added today?";
  await form.listeners.get("submit")({preventDefault() {}});
  assert.equal(calls[0].operation, "dashboard");
  assert.equal(calls[1].operation, "create");
  assert.equal(calls[1].question, "How many synthetic notes were added today?");
  assert.equal(grid.children.length, 5);
  assert.match(treeText(grid.children.at(-1)), /How many synthetic notes were added today/);
  assert.equal(status.textContent, "Query executed.");
});
