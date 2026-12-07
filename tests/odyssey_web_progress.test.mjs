import assert from "node:assert/strict";
import test from "node:test";

import {createProcessingIndicator, renderExecutionFlow, startProgressPolling} from "../odyssey_web/progress.js";

class Element {
  constructor(tagName) { this.tagName = tagName; this.children = []; this.attributes = {}; this.className = ""; this._text = ""; this.style = {setProperty() {}}; }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = [...nodes]; this._text = ""; }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  getAttribute(key) { return this.attributes[key] ?? null; }
  removeAttribute(key) { delete this.attributes[key]; }
  querySelector(selector) {
    for (const child of this.children) {
      if (selector.startsWith(".") && child.className.split(" ").includes(selector.slice(1))) return child;
      if (!selector.startsWith(".") && child.tagName === selector) return child;
      const nested = child.querySelector(selector);
      if (nested) return nested;
    }
    return null;
  }
}

const doc = {
  createElement: (tag) => new Element(tag),
  createElementNS: (_namespace, tag) => new Element(tag),
};

test("the live execution graph shows actual provider names, icons, and repeated attempts", () => {
  const graph = renderExecutionFlow(doc, {stages: [{
    name: "write.properties", outcome: "completed", duration_ms: 20,
    provider_calls: [
      {name: "nova_facts", outcome: "failed", model: "model-nova", duration_ms: 4},
      {name: "nova_facts", outcome: "completed", model: "model-nova", duration_ms: 5},
      {name: "vesta_properties", outcome: "completed", model: "model-vesta", duration_ms: 6},
    ],
  }]});
  const providers = graph.querySelector(".execution-flow-providers");
  assert.equal(providers.children.length, 3);
  assert.deepEqual(providers.children.map((row) => row.querySelector("strong").textContent), ["Nova", "Nova", "Vesta"]);
  assert.equal(providers.children.every((row) => row.querySelector("svg") !== null), true);
  assert.equal(providers.children[0].textContent.includes("failed"), true);
});

test("the progress donut shows only reported milestone percentages and current queue stage", () => {
  const indicator = createProcessingIndicator(doc);
  indicator.update({request_id: "web-live", sequence: 4, available: true, stage: "action.write.started", progress: 84});
  assert.equal(indicator.element.querySelector(".live-progress-donut").getAttribute("aria-valuenow"), "84");
  assert.equal(indicator.element.textContent.includes("84%"), true);
  assert.equal(indicator.element.textContent.includes("Operación Core en ejecución"), true);
  assert.equal(indicator.element.textContent.includes("tiempo restante"), true);
  indicator.update({request_id: "web-live", sequence: 5, available: true, stage: "finalizing", progress: 94});
  assert.equal(indicator.element.querySelector(".live-progress-donut").getAttribute("aria-valuenow"), "94");
  assert.notEqual(indicator.element.querySelector(".live-progress-donut").getAttribute("aria-valuenow"), "100");
});

test("progress polling delivers the runtime snapshot and stops without affecting product transport", async () => {
  let scheduled;
  let calls = 0;
  const snapshots = [];
  const stop = startProgressPolling({
    requestId: "web-poll", requestProgress: async () => { calls += 1; return {request_id: "web-poll", sequence: 2, stage: "planner.ready", progress: 68}; },
    onProgress: (snapshot) => snapshots.push(snapshot),
    setTimeoutImpl: (callback) => { scheduled = callback; return 1; },
    clearTimeoutImpl: () => { scheduled = null; },
  });
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(snapshots[0].stage, "planner.ready");
  stop();
  assert.equal(scheduled, null);
  assert.equal(calls, 1);
});
