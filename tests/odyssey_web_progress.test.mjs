import assert from "node:assert/strict";
import test from "node:test";

import {compactTokens, costSummaryText, createProcessingIndicator, renderCostBreakdown, renderCostSummary, renderExecutionFlow, renderJourneyFlow, startProgressPolling} from "../odyssey_web/progress.js";
import {uiCatalog} from "../odyssey_web/ui-text.js";

globalThis.ODYSSEY_DEPLOYMENT = {environment: "DEV"};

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
  querySelectorAll(selector) {
    return this.children.flatMap((child) => [
      ...(selector.startsWith(".") && child.className.split(" ").includes(selector.slice(1)) ? [child] : []),
      ...child.querySelectorAll(selector),
    ]);
  }
}

const doc = {
  createElement: (tag) => new Element(tag),
  createElementNS: (_namespace, tag) => new Element(tag),
  createTextNode: (text) => { const node = new Element("#text"); node.textContent = text; return node; },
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

test("DEV activity graph renders only recorded AI summaries and keeps repeated calls", () => {
  const graph = renderExecutionFlow(doc, {stages: [], activity: [
    {name: "hermes", outcome: "observed", summary: {references: [{mention: "Ada", cardinality: "single"}]}},
    {name: "atlas_recovery", outcome: "completed", summary: {references: [{ref: "r0", status: "resolved"}]}},
    {name: "atlas_recovery", outcome: "failed", summary: {references: [{ref: "r1", status: "incomplete"}]}},
    {name: "nova_facts", outcome: "completed", summary: {fact: "Ada joined the studio."}},
  ]});
  const summaries = graph.querySelector(".execution-flow-summaries");
  assert.equal(summaries.children.length, 4);
  assert.deepEqual(summaries.children.map((row) => row.querySelector("strong").textContent), ["Hermes", "Atlas", "Atlas", "Nova"]);
  assert.equal(summaries.children[0].textContent.includes("Ada · individual"), true);
  assert.equal(summaries.children[2].textContent.includes("incomplete"), true);
  assert.equal(summaries.children[3].textContent.includes("Ada joined the studio."), true);
});

test("Journey is one AI result list, ignores technical stage labels, groups Atlas rounds, and hides internal codes", () => {
  const journey = renderJourneyFlow(doc, {
    stages: [{name: "planner", outcome: "completed", provider_calls: [{name: "planner", outcome: "completed", model: "secret"}]}],
    activity: [
      {name: "luna", outcome: "completed", summary: {references: [{mention: "Ada", cardinality: "single"}]}},
      {name: "hermes", outcome: "completed", unit_id: "1", summary: {references: [{mention: "Mara", cardinality: "single"}]}},
      {name: "orfeo", outcome: "completed", summary: {units: [{unit: 1, operation: "write", fact: "Ada moved.", instructions: "Keep the original date."}]}},
      {name: "gaia", outcome: "completed", summary: {identities: [{decision: "create", name: "Ada", note_type: "person"}]}},
      {name: "polaris", outcome: "completed", summary: {destination: "self"}},
      {name: "atlas", outcome: "completed", unit_id: "0", summary: {references: [{mention: "Ada", status: "resolved"}]}},
      {name: "atlas", outcome: "completed", unit_id: "0", summary: {references: [{mention: "Ada", status: "resolved"}]}},
      {name: "atlas", outcome: "completed", unit_id: "0", summary: {references: [{mention: "Mara", status: "ambiguous"}]}},
      {name: "atlas", outcome: "completed", unit_id: "1", summary: {references: [{mention: "Mara", name: "Mara", type: "person", status: "resolved"}]}},
      {name: "vesta_properties", outcome: "completed", summary: {properties: [{property: "birth_date", value: "1990-03-02"}]}},
      {name: "nova_facts", outcome: "completed", summary: {fact: "Ada estudia música.", explanation: "El texto conserva la afirmación original."}},
      {name: "nova_facts", outcome: "observed", summary: {fact: "Ada estudia música.", explanation: "El texto conserva la afirmación original."}},
      {name: "hades", outcome: "completed", summary: {saved: 2}},
    ],
  });
  assert.match(journey.textContent, /Nova/);
  assert.match(journey.textContent, /Ada estudia música/);
  assert.match(journey.textContent, /Explicación: El texto conserva la afirmación original/);
  assert.equal((journey.textContent.match(/Explicación: El texto conserva la afirmación original/g) ?? []).length, 1);
  assert.doesNotMatch(journey.textContent, /planner|secret/);
  assert.equal(journey.children.filter((row) => row.className === "journey-step").filter((row) => row.textContent.includes("Atlas")).length, 2);
  // Hermes is also the visible name of the main agent: the identity stage reads «Hermes · identidades» (22/12).
  assert.equal(journey.children.filter((row) => row.className === "journey-step").filter((row) => row.textContent.includes("Hermes") && !row.textContent.includes("Hermes · identidades")).length, 2);
  assert.match(journey.textContent, /Ada · Encontrada/);
  assert.match(journey.textContent, /Mara · Ambigua/);
  assert.match(journey.textContent, /Fecha de nacimiento/);
  assert.match(journey.textContent, /Escritura/);
  assert.match(journey.textContent, /Persona/);
  assert.match(journey.textContent, /Usuario/);
  assert.doesNotMatch(journey.textContent, /r0|resolved|ambiguous|birth_date|person|self/);
  assert.doesNotMatch(journey.textContent, /Hades/);
  const unitLabels = journey.children.map((step) => step.querySelector(".journey-unit")).filter(Boolean);
  assert.ok(unitLabels.some((unit) => unit.textContent === "Unidad 1"), "work units are labeled separately from references");
  const hermesStep = journey.children.find((step) => step.querySelector("strong")?.textContent === "Hermes" && step.querySelector(".journey-unit")?.textContent === "Unidad 2");
  assert.equal(hermesStep.querySelector(".journey-reference"), null, "Atlas results are not retroprojected into Hermes");
  const resolvedStep = journey.children.find((step) => step.querySelector("strong")?.textContent === "Atlas" && step.querySelector(".journey-unit")?.textContent === "Unidad 2");
  const resolvedReference = resolvedStep.querySelector(".journey-reference");
  assert.equal(resolvedReference.textContent, "Mara");
  assert.match(resolvedReference.className, /type-person/);
});

test("Journey shows several names only after observed Atlas resolutions and omits unrelated unit labels", () => {
  const journey = renderJourneyFlow(doc, {activity: [
    {name: "hermes", unit_id: "2", outcome: "completed", summary: {references: [
      {mention: "Ari", cardinality: "single"}, {mention: "Lee", cardinality: "single"}, {mention: "mis amigos", cardinality: "set"},
    ]}},
    {name: "orfeo", outcome: "completed", summary: {units: []}},
    {name: "atlas_recovery", unit_id: "2", outcome: "completed", summary: {references: [
      {mention: "Ari", name: "Ari", type: "person", status: "resolved"},
      {mention: "Lee", name: "Lee", type: "person", status: "resolved"},
      {mention: "mis amigos", status: "incomplete"},
    ]}},
    {name: "nova_facts", unit_id: "2", outcome: "completed", summary: {fact: "Ari and Lee arrived with friends."}},
  ]});
  const steps = journey.children.filter((row) => row.className === "journey-step");
  const hermes = steps.find((step) => step.querySelector("strong")?.textContent === "Hermes");
  const orfeo = steps.find((step) => step.querySelector("strong")?.textContent === "Orfeo");
  const atlas = steps.find((step) => step.querySelector("strong")?.textContent === "Atlas");
  assert.equal(hermes.querySelectorAll(".journey-reference").length, 0);
  assert.equal(orfeo.querySelector(".journey-unit"), null);
  assert.deepEqual(atlas.querySelectorAll(".journey-reference").map((chip) => chip.textContent), ["Ari", "Lee"]);
  assert.ok(atlas.querySelectorAll(".journey-reference").every((chip) => chip.className.includes("type-person")));
});

test("Journey presentation names and descriptions are localized in all supported languages", () => {
  for (const language of ["es", "ca", "fr", "en"]) {
    const catalog = uiCatalog(language);
    for (const key of ["journey.title", "journey.empty", "journey.waiting", "journey.progress", "journey.members", "journey.unit", "journey.output", "journey.memorySaved", "journey.self", "journey.single", "journey.set", "journey.ai.atenea.description", "journey.ai.iris.description", "journey.terminal.error", "journey.terminal.clarification", "journey.outcome.ambiguous", "journey.operation.WRITE"]) {
      assert.equal(typeof catalog[key], "string", `${language} is missing ${key}`);
    }
    for (const outcome of ["completed", "failed", "skipped", "observed", "started"]) assert.equal(typeof catalog[`journey.outcome.${outcome}`], "string");
  }
});

test("the progress donut shows only reported milestone percentages and current queue stage", () => {
  const indicator = createProcessingIndicator(doc);
  indicator.update({request_id: "web-live", sequence: 4, available: true, stage: "action.write.started", progress: 84});
  assert.equal(indicator.element.querySelector(".live-progress-donut").getAttribute("aria-valuenow"), "84");
  assert.equal(indicator.element.textContent.includes("84%"), true);
  assert.equal(indicator.element.textContent.includes("Operación Core en ejecución"), false);
  assert.equal(indicator.element.textContent.includes("tiempo restante"), false);
  indicator.update({request_id: "web-live", sequence: 5, available: true, stage: "finalizing", progress: 94});
  assert.equal(indicator.element.querySelector(".live-progress-donut").getAttribute("aria-valuenow"), "94");
  assert.notEqual(indicator.element.querySelector(".live-progress-donut").getAttribute("aria-valuenow"), "100");
  indicator.complete({success: true});
  assert.equal(indicator.element.querySelector(".live-progress-donut").getAttribute("aria-valuenow"), "100");
});

test("production progress keeps the ring compact and omits technical stage names", () => {
  globalThis.ODYSSEY_DEPLOYMENT = {environment: "PROD"};
  const indicator = createProcessingIndicator(doc);
  indicator.update({request_id: "web-public", sequence: 4, available: true, stage: "action.write.started", progress: 84,
    observed_stages: [{name: "planner.preparation", outcome: "completed", provider_calls: [{name: "hermes"}]}],
  });
  assert.equal(indicator.element.className.includes("live-progress-public"), true);
  assert.equal(indicator.element.textContent.includes("84%"), false);
  assert.equal(indicator.element.textContent.includes("Hermes"), false);
  assert.equal(indicator.element.textContent.includes("Operación Core"), false);
  globalThis.ODYSSEY_DEPLOYMENT = {environment: "DEV"};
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

test("agent display names follow the interface locale without changing stage identity", () => {
  const expected = {es: ["Orfeo", "Atenea", "Hermes · identidades", "Apolo"], ca: ["Orfeu", "Atena", "Hermes · identitats", "Apol·lo"], fr: ["Orphée", "Athéna", "Hermès · identités", "Apollon"], en: ["Orpheus", "Athena", "Hermes · identities", "Apollo"]};
  const activity = ["orfeo", "atenea", "gaia", "apolo"].map(name => ({name, outcome: "completed", summary: {}}));
  for (const [lang, labels] of Object.entries(expected)) {
    const localizedDoc = {...doc, documentElement: {lang}};
    const flow = renderJourneyFlow(localizedDoc, {activity});
    assert.deepEqual(flow.children.map(row => row.querySelector("strong").textContent), labels);
    const graph = renderExecutionFlow(localizedDoc, {activity});
    assert.deepEqual(graph.querySelector(".execution-flow-summaries").children.map(row => row.querySelector("strong").textContent), labels);
  }
  assert.deepEqual(activity.map(row => row.name), ["orfeo", "atenea", "gaia", "apolo"]);
});

test("Journey falls back to actual agent receipts without inventing their summaries", () => {
  const stages = [
    {name:"planner.preparation",provider_calls:[{name:"orfeo",outcome:"completed"},{name:"kronos",outcome:"completed"},{name:"luna",outcome:"completed"}]},
    {name:"planner",provider_calls:[{name:"atlas_recovery",outcome:"completed"},{name:"atlas_recovery",outcome:"completed"}]},
    {name:"iris",provider_calls:[{name:"iris",outcome:"completed"}]},
    {name:"git",provider_calls:[]},
    {name:"pending",provider_calls:[{name:"apolo",outcome:"not_called"}]}
  ];
  const flow = renderJourneyFlow({...doc,documentElement:{lang:"es"}},{stages});
  assert.deepEqual(flow.children.map(row=>row.querySelector("strong").textContent),["Orfeo","Cronos","Hermes","Atlas","Iris"]);
  assert.equal(flow.querySelectorAll(".journey-step-output").length,0);
  assert.equal(flow.querySelectorAll(".journey-empty").length,0);
  assert.doesNotMatch(flow.textContent,/planner|git|Apolo/);
});

test("support Journey shows the actual public guide receipt alongside Orfeo's summary", () => {
  const support = {
    activity:[{name:"orfeo",outcome:"completed",unit_id:"0",summary:{explanation:"Support request"}}],
    stages:[
      {name:"planner.preparation",provider_calls:[{name:"orfeo",outcome:"completed"}]},
      {name:"planner",provider_calls:[{name:"planner",outcome:"completed"}]},
      {name:"action.guide",outcome:"skipped",provider_calls:[]},
      {name:"git",outcome:"completed",provider_calls:[]},
      {name:"pending",outcome:"skipped",provider_calls:[]},
      {name:"athena_guide",outcome:"completed",provider_calls:[{name:"athena_guide",outcome:"completed"}]}
    ]
  };
  const expected = {es:["Orfeo","Atenea"],ca:["Orfeu","Atena"],fr:["Orphée","Athéna"],en:["Orpheus","Athena"]};
  for (const [lang, names] of Object.entries(expected)) {
    const flow = renderJourneyFlow({...doc,documentElement:{lang}},support);
    assert.deepEqual(flow.children.map(row=>row.querySelector("strong").textContent),names);
    assert.equal(flow.children[1].querySelector(".journey-step-description").textContent,uiCatalog(lang)["journey.ai.athena_guide.description"]);
    assert.notEqual(uiCatalog(lang)["journey.ai.athena_guide.description"],uiCatalog(lang)["journey.ai.atenea.description"]);
    assert.equal(flow.children[1].querySelectorAll(".journey-step-output").length,0);
  }
});

test("Journey shows the single agent's observed rounds, tools and explanation as one card", () => {
  const live = renderJourneyFlow({...doc, documentElement: {lang: "es"}}, {live: true, activity: [
    {name: "single_agent.prepare", outcome: "completed", summary: {round: 1, tools: ["execute_sql", "read_notes"]}},
    {name: "single_agent.prepare", outcome: "started", summary: {}},
  ]});
  const [card] = live.children;
  assert.equal(live.children.length, 1);
  assert.equal(card.querySelector("strong").textContent, "Hermes");
  assert.equal(card.querySelector(".journey-step-status").textContent, "En curso");
  assert.equal(card.querySelector(".journey-step-output").textContent, "Ronda 1 · consulta SQL, lectura de notas");
  const done = renderJourneyFlow({...doc, documentElement: {lang: "es"}}, {
    activity: [{name: "single_agent.prepare", outcome: "completed", summary: {round: 2, tools: ["submit_plan"], explanation: "Plan sintético."}}],
    stages: [{name: "planner.preparation", provider_calls: [{name: "single_agent.prepare", outcome: "completed"}]}],
  });
  assert.equal(done.children.length, 1);
  assert.match(done.textContent, /Ronda 2 · plan propuesto/);
  assert.match(done.textContent, /Explicación: Plan sintético\./);
  const receiptsOnly = renderJourneyFlow({...doc, documentElement: {lang: "es"}}, {
    stages: [{name: "planner.preparation", provider_calls: [{name: "single_agent.prepare", outcome: "completed"}]}],
  });
  assert.equal(receiptsOnly.children[0].querySelector("strong").textContent, "Hermes");
});

test("the journey shows the estimated cost discreetly, per agent, and never an invented zero", () => {
  const en = {...doc, documentElement: {lang: "en"}};
  const cost = {
    status: "partial", amount_usd: 0.00684, pricing_basis: "2026-12-22",
    tokens: {input: 52340, cached_input: 41800, output: 4120},
    by_agent: [
      {agent: "odyssey", status: "estimated", amount_usd: 0.00684, calls: 4, unknown_calls: 0, tokens: {input: 52340, cached_input: 41800, output: 4120}},
      {agent: "simulation", status: "unavailable", amount_usd: null, calls: 1, unknown_calls: 1},
    ],
  };
  const summary = renderCostSummary(en, cost);
  assert.equal(summary.textContent, "≥ $0.0068");
  assert.match(summary.title, /2026-12-22/u);
  const rows = renderCostBreakdown(en, cost).children.map((row) => row.textContent);
  assert.deepEqual(rows, [
    "Hermes ≈ $0.0068 · 52K input · 42K cached · 4.1K output",
    "Simulations cost unknown · 1 calls without a price or recorded usage",
  ]);
  assert.equal(costSummaryText({status: "unavailable", amount_usd: null, pricing_basis: "2026-12-22"}, en), "cost unknown");
  assert.equal(costSummaryText({status: "estimated", amount_usd: 0.012, pricing_basis: "2026-12-22", replayed: true}, en), "≈ $0.012 · no new cost");
  assert.equal(renderCostSummary(en, undefined), null);
  assert.equal(renderCostBreakdown(en, {status: "estimated", amount_usd: 0.1, pricing_basis: "2026-12-22"}), null);
  assert.deepEqual([999, 1000, 1250, 9999, 12500, 1_250_000, -1].map(compactTokens), ["999", "1K", "1.3K", "10K", "13K", "1.3M", "?"]);
});

test("a finished request never leaves an agent «En curso» (DEV 24/12 18:39)", () => {
  const activity = [{name: "single_agent", outcome: "started", summary: {}}];
  const live = renderJourneyFlow(doc, {activity});
  assert.match(live.textContent, /En curso/);
  const failed = renderJourneyFlow(doc, {activity, terminal: {kind: "error"}});
  assert.doesNotMatch(failed.textContent, /En curso/);
  assert.match(failed.textContent, /Interrumpida/);
  const done = renderJourneyFlow(doc, {activity, terminal: {kind: "completed"}});
  assert.doesNotMatch(done.textContent, /En curso|Interrumpida/);
  const closed = renderJourneyFlow(doc, {activity: [{name: "single_agent", outcome: "failed", summary: {}}], terminal: {kind: "error"}});
  assert.match(closed.textContent, /Fallida/);
});
