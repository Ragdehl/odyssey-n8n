import assert from "node:assert/strict";
import test from "node:test";

class NodeStub {
  constructor(tag = "div") {
    this.tagName = tag; this.children = []; this.listeners = new Map(); this.attributes = {}; this.dataset = {};
    this.className = ""; this.textContent = ""; this.style = {}; this.classList = {add: (name) => { this.className += ` ${name}`; }};
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = [...items]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
}
const visit = (node) => [node, ...(node.children || []).flatMap(visit)];

test("an agent space groups knowledge by the state the person validated and opens notes by ID", async () => {
  const events = [];
  const document = new NodeStub("document");
  document.documentElement = {lang: "es"};
  document.createElement = (tag) => new NodeStub(tag);
  document.createElementNS = (_ns, tag) => new NodeStub(tag);
  document.dispatchEvent = (event) => events.push(event);
  globalThis.document = document;
  globalThis.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init.detail; } };
  const {agentSpaceSection} = await import("../odyssey_web/notes.js");
  const space = {sections: [
    {kind: "notes", id: "goals", title: {es: "Objetivos"}, items: [{id: "g1", name: "Applied AI Engineer", properties: {target_date: "2027-06-30"}}], group_by: null, group_options: []},
    {kind: "notes", id: "knowledge", title: {es: "Conocimientos"}, group_by: "knowledge_state",
      group_options: ["to_explore", "learning", "understood", "applied"],
      items: [{id: "k1", name: "Embeddings", properties: {knowledge_state: "applied"}}, {id: "k2", name: "Evaluación RAG", properties: {knowledge_state: "to_explore"}}, {id: "k3", name: "Agentes", properties: {}}]},
    {kind: "schedule", id: "plan", title: {es: "Plan"}, unavailable: true},
    {kind: "memory", id: "progress", title: {es: "Progreso"}, items: [{id: "m1", kind: "state", text: "Vamos por el paso 2."}]},
  ]};
  const root = agentSpaceSection(space, document);
  const text = visit(root).map((node) => node.textContent).filter(Boolean).join("|");
  assert.match(text, /Por explorar\|Evaluación RAG\|Aplicado\|Embeddings\|Sin estado\|Agentes/);
  assert.doesNotMatch(text, /nota|puntu|examen/i);
  assert.match(text, /No se puede mostrar ahora/);
  assert.match(text, /Vamos por el paso 2/);
  // Notes are shown with the same chip as Hades rows; the chip opens the note by its ID.
  const chip = visit(root).find((node) => node.listeners.has("click") && (node.children || []).some((child) => child.textContent === "Embeddings"));
  assert.match(chip.className, /reference-chip/);
  chip.listeners.get("click")();
  assert.deepEqual(events.map((event) => [event.type, event.detail.note_id]), [["odyssey:open-note", "k1"]]);
});

test("one progress component: Core's value as a meter, or «no calculable», also inside space rows", async () => {
  const document = new NodeStub("document");
  document.documentElement = {lang: "es"};
  document.createElement = (tag) => new NodeStub(tag);
  document.createElementNS = (_ns, tag) => new NodeStub(tag);
  document.dispatchEvent = () => {};
  globalThis.document = document;
  const {progressMeter, agentSpaceSection} = await import("../odyssey_web/notes.js");
  const ok = progressMeter({mode: "ratio", state: "ok", value: 75, basis: {current: 3, total: 4}}, {documentImpl: document, label: "Avance"});
  assert.equal(ok.attributes.role, "meter");
  assert.equal(ok.attributes["aria-valuenow"], "75");
  assert.equal(visit(ok).find((node) => node.className === "progress-meter-fill").style.width, "75%");
  assert.match(visit(ok).map((node) => node.textContent).join("|"), /75% · 3 de 4/);
  const over = progressMeter({mode: "ratio", state: "ok", value: 150, basis: {current: 6, total: 4}}, {documentImpl: document});
  assert.equal(visit(over).find((node) => node.className === "progress-meter-fill").style.width, "100%");
  for (const state of ["not_computable", "cycle"]) {
    const none = progressMeter({mode: "relations", state, value: null, basis: {}}, {documentImpl: document});
    assert.equal(none.attributes.role, undefined);
    assert.equal(visit(none).some((node) => node.className === "progress-meter-track"), false);
    assert.match(visit(none).map((node) => node.textContent).join("|"), /No calculable/);
  }
  // #191: progress that depends on a linked note that cannot be read now is unknown, never a value.
  const unknown = progressMeter({mode: "relations", state: "unknown", value: null, basis: {}}, {documentImpl: document});
  assert.equal(unknown.attributes.role, undefined);
  assert.match(unknown.className, /is-unknown/);
  assert.match(visit(unknown).map((node) => node.textContent).join("|"), /Desconocido: alguna nota enlazada no se puede leer/);
  const space = {sections: [{kind: "notes", id: "goals", title: {es: "Objetivos"}, group_by: null, group_options: [], items: [
    {id: "g1", name: "Applied AI Engineer", type: "goal", properties: {}, progress: {knowledge_progress: {mode: "relations", state: "ok", value: 40, basis: {counted: 5, done: 2}}}},
  ]}]};
  const text = visit(agentSpaceSection(space, document)).map((node) => node.textContent).filter(Boolean).join("|");
  assert.match(text, /Applied AI Engineer\|40%/);
});

test("follow-up: consent uses Core's offer exactly; a chosen step becomes a schedule Core checks", async () => {
  const document = new NodeStub("document");
  document.documentElement = {lang: "es"};
  document.createElement = (tag) => new NodeStub(tag);
  document.createElementNS = (_ns, tag) => new NodeStub(tag);
  globalThis.document = document;
  const {activationSection, activationSchedule, activationStepOf} = await import("../odyssey_web/notes.js");
  const calls = [];
  const call = async (operation, payload) => { calls.push([operation, payload]); return {}; };
  const agent = {agent_id: "ag-1", name: "Quirón", revision: 4};
  const offer = {permissions: {"agent.scheduled_activation": {mode: "autonomous", limits: {max_per_week: 3}}}, permissions_digest: "d".repeat(64), autonomous: ["agent.scheduled_activation"]};
  let root = activationSection(agent, {granted: false, consent_offer: offer, steps: []}, document, {call, reload: async () => {}});
  const enable = visit(root).find((node) => node.tagName === "button");
  await enable.listeners.get("click")();
  assert.equal(calls.length, 0); // not without the explicit consent box
  visit(root).find((node) => node.name === "activation-consent").checked = true;
  await enable.listeners.get("click")();
  assert.deepEqual(calls[0], ["personal_agent_permissions", {agent_id: "ag-1", expected_revision: 4, permissions: offer.permissions,
    consent: {accepted: true, permissions_digest: offer.permissions_digest, autonomous: offer.autonomous}}]);
  assert.match(visit(root).map((node) => node.textContent).join(" "), /como mucho 3 veces por semana/);
  assert.deepEqual(activationSchedule("every_2_days", "18:30", "2026-12-28"),
    {schedule: {recurrence: {frequency: "daily", interval: 2}, times: ["18:30"], start: "2026-12-28"}});
  assert.equal(activationStepOf({schedule: {recurrence: {frequency: "weekly", interval: 2}, times: ["19:00"]}}), "fortnightly");
  root = activationSection(agent, {granted: true, steps: ["daily", "weekly"], agent: {revision: 5, activation: {enabled: false}}, preview: [], runs: [{at: "2026-12-27T19:00:00+01:00", outcome: "silent"}]}, document, {call, reload: async () => {}});
  assert.match(visit(root).map((node) => node.textContent).join(" "), /no había nada nuevo/);
});

test("note types it needs: reuse one of the person's types or prepare the rest with Hefesto; filtered sections say what they left out", async () => {
  const document = new NodeStub("document");
  document.documentElement = {lang: "es"};
  document.createElement = (tag) => new NodeStub(tag);
  document.createElementNS = (_ns, tag) => new NodeStub(tag);
  globalThis.document = document;
  const {agentSpaceSection} = await import("../odyssey_web/notes.js");
  const asked = [];
  const actions = {reuse: (role, type) => asked.push(["reuse", role, type]), prepare: () => asked.push(["prepare"])};
  const space = {
    types: {revision: 3, types: [
      {id: "goal", name: "Objetivo", state: "missing", preparable: true, alternatives: [{id: "project", name: "Proyecto"}]},
      {id: "knowledge", name: "Conocimiento", state: "missing", preparable: true, alternatives: []},
    ]},
    sections: [
      {kind: "notes", id: "goals", title: {es: "Objetivos"}, types: [], missing_types: ["goal"], items: [], group_by: null, group_options: []},
      {kind: "schedule", id: "plan", title: {es: "Plan"}, items: [{id: "t1", note_id: "t1", name: "Leer el paper"}], unrelated: 4},
    ],
  };
  const root = agentSpaceSection(space, document, actions);
  const text = visit(root).map((node) => node.textContent).filter(Boolean).join("|");
  assert.match(text, /Tipos de nota que necesita\|Objetivo: todavía no existe\.\|Usar Proyecto/);
  assert.match(text, /Este tipo de nota aún no existe: prepáralo con Hefesto o usa uno tuyo\./);
  assert.match(text, /no se crea nada hasta que las publiques/);
  assert.match(text, /4 más sin relación con este agente\./);
  visit(root).find((node) => node.textContent === "Usar Proyecto").listeners.get("click")();
  visit(root).find((node) => node.textContent === "Preparar con Hefesto").listeners.get("click")();
  assert.deepEqual(asked, [["reuse", "goal", "project"], ["prepare"]]);
  // Once every role is served, the block disappears; a reused role offers to undo the choice.
  const served = agentSpaceSection({...space, types: {types: [
    {id: "goal", name: "Objetivo", state: "reused", bound_to: "project", preparable: true, alternatives: [{id: "project", name: "Proyecto"}]},
    {id: "knowledge", name: "Conocimiento", state: "present", preparable: true, alternatives: []},
  ]}}, document, actions);
  const servedText = visit(served).map((node) => node.textContent).filter(Boolean).join("|");
  assert.match(servedText, /Objetivo: usa tus notas de Proyecto\.\|Dejar de usar Proyecto/);
  assert.doesNotMatch(servedText, /Preparar con Hefesto/);
});

test("the browser accepts an agent's space, its note types and its activation (regression 29/12)", async () => {
  // Found in the Chromium smoke of the native Goal/Knowledge types: the notes client refused
  // these runtime responses («Respuesta de notas no compatible»), so the space never showed.
  const {requestNotes, NotesRequestError} = await import("../odyssey_web/notes-client.js");
  const reply = (value) => async () => ({ok: true, json: async () => value});
  const space = {kind: "agent_space", agent_id: "pa-1", sections: [{kind: "notes", id: "goals", items: []}]};
  assert.deepEqual(await requestNotes({operation: "agent_space", payload: {agent_id: "pa-1"}, fetchImpl: reply(space)}), space);
  const types = {kind: "agent_types", agent_id: "pa-1", revision: 1, types: [{id: "goal", state: "present"}]};
  assert.deepEqual(await requestNotes({operation: "agent_types", payload: {agent_id: "pa-1"}, fetchImpl: reply(types)}), types);
  const activation = {kind: "agent_activation", agent: {agent_id: "pa-1", revision: 1}};
  assert.deepEqual(await requestNotes({operation: "agent_activation", payload: {agent_id: "pa-1"}, fetchImpl: reply(activation)}), activation);
  await assert.rejects(requestNotes({operation: "agent_space", payload: {agent_id: "pa-1"},
    fetchImpl: reply({kind: "agent_space", agent_id: "pa-1"})}), NotesRequestError);
});
