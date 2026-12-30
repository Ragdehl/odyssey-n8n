// Hefesto's schema conversation in the chat thread view (user feedback and DEV failure, 21/12/2026).
// Synthetic drafts only. The thread's bubbles come from the conversation store; this module adds
// the draft's cards, follows a running turn, and never loses the conversation on a lost connection.
import assert from "node:assert/strict";
import test from "node:test";

import {createHefestoThread, isHefestoThread} from "../odyssey_web/notes.js";

class Node {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.children = []; this.parentNode = null; this.dataset = {};
    this.className = ""; this._text = ""; this.listeners = {}; this.attributes = {}; this.disabled = false;
    this.checked = false; this.open = false; this.type = ""; this.placeholder = "";
    this.classList = {add: (name) => { if (!this.className.split(" ").includes(name)) this.className = `${this.className} ${name}`.trim(); }};
  }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  set textContent(value) { this._text = String(value); this.children = []; }
  append(...nodes) { for (let node of nodes) { if (typeof node === "string") { const text = new Node("#text"); text._text = node; node = text; } node.parentNode?.removeChild(node); node.parentNode = this; this.children.push(node); } }
  prepend(node) { node.parentNode?.removeChild(node); node.parentNode = this; this.children.unshift(node); }
  removeChild(node) { this.children = this.children.filter((child) => child !== node); node.parentNode = null; }
  remove() { this.parentNode?.removeChild(this); }
  replaceChildren(...nodes) { this.children = []; this._text = ""; this.append(...nodes); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  click() { for (const listener of this.listeners.click ?? []) listener({preventDefault() {}}); }
  cloneNode() { const copy = new Node(this.tagName); copy.className = this.className; return copy; }
  matches(selector) {
    return selector.split(",").some((part) => {
      part = part.trim();
      if (part.startsWith(".")) return this.className.split(" ").includes(part.slice(1));
      const attr = part.match(/^(\w+)\[type="(\w+)"\]$/);
      if (attr) return this.tagName === attr[1].toUpperCase() && this.type === attr[2];
      return this.tagName === part.toUpperCase();
    });
  }
  querySelectorAll(selector) { const found = []; for (const child of this.children) { if (child.matches(selector)) found.push(child); found.push(...child.querySelectorAll(selector)); } return found; }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
}

function setup(language = "ca") {
  const listeners = {};
  const document = {
    documentElement: {lang: language},
    visibilityState: "visible",
    createElement: (tag) => new Node(tag),
    addEventListener: (type, listener) => { (listeners[type] ??= []).push(listener); },
    dispatchEvent: (event) => { for (const listener of listeners[event.type] ?? []) listener(event); },
  };
  globalThis.CustomEvent ??= class { constructor(type, init) { this.type = type; this.detail = init?.detail; } };
  globalThis.crypto ??= {getRandomValues: (bytes) => bytes.fill(7)};
  const conversation = new Node("div");
  const form = new Node("form");
  const input = new Node("textarea"); input.value = "";
  const submit = new Node("button"); submit.type = "submit";
  form.append(input, submit);
  return {document, conversation, form, input, submit};
}

const bubble = (dom, role, requestId, speakerId = null) => {
  const node = new Node("article");
  node.className = `message message-${role}`;
  node.dataset.requestId = requestId;
  if (speakerId) node.dataset.speakerId = speakerId;
  const identity = new Node("div"); identity.className = "message-identity";
  node.append(identity);
  dom.conversation.append(node);
  return node;
};

const flush = async () => { for (let index = 0; index < 6; index += 1) await new Promise((resolve) => setImmediate(resolve)); };

const proposal = {
  role: "assistant", request_id: "hefesto-r1", text: "Propose participants.",
  changes: [{kind: "create_property"}], example_messages: ["Sopar de Nadal amb la Bea", "Saved case text"],
  change_summary: [{kind: "create_property", type_id: "event", property_id: "participants", value_type: "array", after: "People at the event."}],
  simulations: [{schema: "proposed", message: "Sopar de Nadal amb la Bea", state: "simulated", effects: [{change: "created", name: "Sopar", type: "event"}]}],
};

function mount(dom, requestNotes, extra = {}) {
  const displayed = [];
  const saved = [];
  const thread = createHefestoThread({
    document: dom.document, conversation: dom.conversation, form: dom.form, input: dom.input, requestNotes, endpoint: "/api/notes",
    display: async (id) => { displayed.push(id); },
    saveExample: (text) => saved.push(text),
    text: (values) => values[dom.document.documentElement.lang] ?? values.en,
    ...extra,
  });
  return {thread, displayed, saved};
}

test("only hefesto-* conversations are Hefesto threads", () => {
  assert.equal(isHefestoThread("hefesto-forge-1"), true);
  assert.equal(isHefestoThread("thread-abc"), false);
  assert.equal(isHefestoThread(null), false);
});

test("an answer carries its proposal and simulations; publishing is its own confirmed step", async () => {
  const dom = setup("ca");
  bubble(dom, "user", "hefesto-r1");
  const answer = bubble(dom, "odyssey", "hefesto-r1", "hefesto");
  const calls = [];
  const draft = {draft_id: "forge-1", revision: 3, published_revision: null, document: {types: [{id: "event", name: "Event", presentation: {names: {ca: "Esdeveniment"}}}]},
    history: [{role: "user", request_id: "hefesto-r1", text: "Vull participants"}, proposal]};
  const {thread, saved} = mount(dom, async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "forge_load") return draft;
    if (operation === "forge_approve") return {...draft, revision: 4};
    if (operation === "forge_publish") return {...draft, revision: 5, published_revision: 5};
    throw new Error(operation);
  });
  globalThis.confirm = () => true;
  await thread.open("hefesto-forge-1");
  const cards = answer.querySelector(".hefesto-cards");
  assert.match(cards.querySelector(".hefesto-proposal").textContent, /Propietat nova: Esdeveniment · participants/);
  assert.match(cards.querySelector(".hefesto-simulation").textContent, /Sense valorar Simulació \(proposta\): «Sopar de Nadal amb la Bea».*Sopar \(Esdeveniment\)/s);
  assert.equal(dom.form.querySelector(".hefesto-vault").textContent, "Simula amb una còpia de les meves notes (mai es modifiquen)");
  assert.equal(saved.length, 0, "nothing is offered for saving before publication");
  cards.querySelector(".hefesto-publish").querySelector(".hefesto-action").click();
  await flush();
  assert.deepEqual(calls.map((call) => call.operation), ["forge_load", "forge_approve", "forge_publish"]);
});

test("after publication the example offer is separate, skips an already-saved case and is decided on the server", async () => {
  const dom = setup("es");
  bubble(dom, "odyssey", "hefesto-case-1", "hefesto");
  const answer = bubble(dom, "odyssey", "hefesto-r1", "hefesto");
  const confirmation = bubble(dom, "odyssey", "hefesto-published-4", "hefesto");
  const calls = [];
  let draft = {draft_id: "forge-2", revision: 5, published_revision: 5, conversation_state: "example_pending", document: {types: []},
    history: [{role: "case", request_id: "hefesto-case-1", case: {message: "Saved case text", saved: true, diagnostics: {available: false}}}, proposal]};
  const {thread, saved, displayed} = mount(dom, async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "forge_decide") { draft = {...draft, revision: 6, conversation_state: "validated"}; return draft; }
    return draft;
  });
  await thread.open("hefesto-forge-2");
  assert.match(dom.conversation.children[1].querySelector(".hefesto-case").textContent, /Este caso ya cambió tus notas/);
  assert.equal(answer.querySelector(".hefesto-publish"), null, "a published draft is not offered again");
  assert.match(dom.conversation.querySelector(".hefesto-state").textContent, /Conversación: example_pending/);
  const offer = confirmation.querySelector(".hefesto-save");
  assert.ok(offer);
  assert.equal(offer.textContent.includes("Saved case text"), false, "a saved case is never re-saved");
  offer.querySelector(".hefesto-primary").click();
  await flush();
  assert.deepEqual(calls.at(-1), {operation: "forge_decide", payload: {draft_id: "forge-2", expected_revision: 5, decision: "example_saved"}});
  assert.deepEqual(saved, ["Sopar de Nadal amb la Bea"], "saving goes to the ordinary chat, after the decision is recorded");
  assert.deepEqual(displayed, ["hefesto-forge-2"]);
  await thread.open("hefesto-forge-2");
  assert.equal(confirmation.querySelector(".hefesto-save"), null, "the decision is not asked twice");
});

test("each simulation says whether the test was positive, negative or a technical failure, in Odyssey's note component", async () => {
  const dom = setup("es");
  bubble(dom, "user", "hefesto-r5");
  const answer = bubble(dom, "odyssey", "hefesto-r5", "hefesto");
  const rendered = [];
  const previews = [];
  const sims = [
    {schema: "proposed", message: "Cena con Bea", state: "simulated", context: "user_notes", effects: [
      {note_id: "n1", change: "created", name: "Cena", type: "event", added_lines: ["- Cena con Bea."], property_changes: [{property: "participants", before: null, after: ["b"], after_names: ["Bea"]}],
        after: {properties: {participants: ["b"]}, property_names: {participants: ["Bea"]}, tags: ["familia"], lines: ["- Cena con Bea."]}}]},
    {schema: "published", message: "Me gusta la cena", state: "simulated", context: "empty_vault", effects: []},
    {schema: "proposed", message: "Otra cena", state: "failed", error: "TimeoutExpired", attempts: 2},
  ];
  const entry = {role: "assistant", request_id: "hefesto-r5", text: "He probado la propuesta.", assessment: "partial",
    explanation: "Simulé 3 mensajes; el tercero falló dos veces por tiempo.", untested: "El tercer mensaje sigue sin probar.",
    simulations: sims, simulation_reviews: [
      {message: "Cena con Bea", schema: "proposed", verdict: "expected", comment: "Crea el evento con Bea."},
      {message: "Me gusta la cena", schema: "published", verdict: "unexpected", comment: "Crea un evento que no debía."},
      {message: "Otra cena", schema: "proposed", verdict: "expected", comment: "ignored: the run failed"},
    ]};
  const draft = {draft_id: "forge-5", revision: 2, conversation_state: "pending_validation", document: {types: [{id: "event", name: "Evento"}]},
    history: [{role: "user", request_id: "hefesto-r5", text: "Prueba"}, entry]};
  dom.document.body = new Node("body");
  const {thread} = mount(dom, async () => draft, {renderNoteEffects: (container, notes, options) => {
    rendered.push({notes, options});
    const node = new Node("section"); node.className = "message-note-effect is-simulated"; container.append(node);
  }});
  await thread.open("hefesto-forge-5");
  const blocks = answer.querySelectorAll(".hefesto-simulation");
  assert.deepEqual(blocks.map((block) => block.querySelector(".hefesto-verdict").textContent), ["Prueba positiva", "Prueba negativa", "Fallo técnico"]);
  assert.match(blocks[0].textContent, /copia de tus notas que se descarta/);
  assert.match(blocks[1].textContent, /sin tus notas/);
  assert.match(blocks[2].textContent, /No dice nada sobre la propuesta/);
  assert.match(blocks[2].querySelector(".hefesto-tech").textContent, /TimeoutExpired · 2×/);
  // The shared note component, marked as simulation, with a status and a temporary preview.
  assert.equal(rendered.length, 1);
  assert.equal(rendered[0].options.simulated, true);
  assert.deepEqual(rendered[0].notes[0].property_changes, [{property: "participants", change: "added", previous: null, current: "Bea"}]);
  assert.equal(rendered[0].notes[0].change, "created");
  const dialog = rendered[0].options.onOpen(rendered[0].notes[0]);
  assert.match(dialog.textContent, /Vista previa temporal · simulación, no guardada.*Cena · Evento.*participantsBea.*#familia.*- Cena con Bea\./s);
  // Outcome in plain words; technical detail folded.
  const outcome = answer.querySelector(".hefesto-outcome");
  assert.match(outcome.querySelector(".hefesto-assessment").textContent, /solo en parte/);
  assert.match(outcome.querySelector(".hefesto-untested").textContent, /Queda sin probar o sin conseguir: El tercer mensaje sigue sin probar\./);
  assert.equal(outcome.querySelector(".hefesto-tech").open, false);
});

test("the conversation stays pending until the person decides; closing and reopening are explicit", async () => {
  const dom = setup("ca");
  const calls = [];
  let draft = {draft_id: "forge-6", revision: 3, conversation_state: "pending_validation", document: {types: []},
    history: [{role: "user", request_id: "hefesto-r6", text: "x"}, {role: "assistant", request_id: "hefesto-r6", text: "y"}], job: {state: "done", events: []}};
  const {thread} = mount(dom, async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "forge_decide") draft = {...draft, revision: draft.revision + 1, conversation_state: payload.decision === "closed" ? "closed" : "pending_validation"};
    return draft;
  }, {stateLabel: (value) => ({pending_validation: "Pendent de validació", closed: "Tancada"})[value]});
  globalThis.confirm = () => true;
  await thread.open("hefesto-forge-6");
  const bar = () => dom.conversation.querySelector(".hefesto-state");
  assert.match(bar().textContent, /Conversa: Pendent de validació.*Tanca la conversa/s, "a finished turn does not finish the conversation");
  bar().querySelector(".hefesto-state-action").click();
  await flush();
  assert.deepEqual(calls.at(-1).payload, {draft_id: "forge-6", expected_revision: 3, decision: "closed"});
  await thread.open("hefesto-forge-6");
  assert.match(bar().textContent, /Conversa: Tancada.*Reobre/s);
  bar().querySelector(".hefesto-state-action").click();
  await flush();
  assert.equal(calls.at(-1).payload.decision, "reopened");
  thread.detach();
  assert.equal(dom.conversation.querySelector(".hefesto-state"), null);
});

test("a running turn survives leaving, reopening and a lost connection without being sent again", async () => {
  const dom = setup("ca");
  bubble(dom, "user", "hefesto-r1");
  const calls = [];
  let mode = "running";
  const running = {draft_id: "forge-3", revision: 2, document: {types: []}, history: [{role: "user", request_id: "hefesto-r1", text: "Vull participants"}],
    job: {state: "running", events: [{stage: "simulating", index: 2, total: 2, message: "M’encanta el sopar de Nadal"}]}};
  const {thread, displayed} = mount(dom, async ({operation}) => {
    calls.push(operation);
    if (mode === "offline") throw new Error("No se han podido cargar las notas.");
    if (mode === "done") return {...running, revision: 3, job: {state: "done", events: []}, history: [...running.history, proposal]};
    return running;
  });
  await thread.open("hefesto-forge-3");
  const live = dom.conversation.querySelector(".hefesto-live");
  assert.match(live.textContent, /Simulant 2\/2: «M’encanta el sopar de Nadal»…/);
  assert.equal(dom.input.disabled, true);
  // Leaving and coming back: the same turn is followed again, nothing is resent.
  thread.detach();
  assert.equal(dom.input.disabled, false);
  await thread.open("hefesto-forge-3");
  // The connection drops: the conversation stays, the page says so and offers to retry now.
  mode = "offline";
  dom.conversation.querySelector(".hefesto-live").querySelector(".hefesto-action")?.click();
  thread.detach(); await thread.open("hefesto-forge-3");
  await flush();
  const offline = dom.conversation.querySelector(".hefesto-live");
  assert.match(offline.textContent, /Sense connexió amb Odyssey\. La conversa i la feina d’Hefest es conserven/);
  mode = "done";
  offline.querySelector(".hefesto-action").click();
  await flush();
  assert.deepEqual(displayed, ["hefesto-forge-3"], "the finished turn redraws the thread from the server");
  assert.equal(calls.includes("forge_turn"), false);
  thread.detach();
});

test("an interrupted turn is said and retried once with the same request", async () => {
  const dom = setup("es");
  bubble(dom, "user", "hefesto-r9");
  const calls = [];
  const draft = {draft_id: "forge-4", revision: 2, document: {types: []}, history: [{role: "user", request_id: "hefesto-r9", text: "Mejora eventos"}],
    job: {state: "interrupted", events: []}};
  const {thread, displayed} = mount(dom, async ({operation, payload}) => {
    calls.push({operation, payload});
    return operation === "forge_turn" ? {kind: "forge_turn", state: "running", assistant_text: "", draft} : draft;
  });
  await thread.open("hefesto-forge-4");
  const live = dom.conversation.querySelector(".hefesto-live");
  assert.match(live.textContent, /Este turno se interrumpió.*No se publicó ni guardó nada/s);
  live.querySelector(".hefesto-action").click();
  await flush();
  const turn = calls.find((call) => call.operation === "forge_turn").payload;
  assert.deepEqual([turn.request_id, turn.message, turn.use_vault], ["hefesto-r9", "Mejora eventos", false]);
  assert.deepEqual(displayed, ["hefesto-forge-4"]);
  thread.detach();
});

test("a message that could not be sent is kept and resent with the same request ID", async () => {
  const dom = setup("es");
  const turns = [];
  let fail = true;
  const draft = {draft_id: "forge-5", revision: 1, document: {types: []}, history: []};
  const {thread, displayed} = mount(dom, async ({operation, payload}) => {
    if (operation === "forge_turn") { turns.push(payload); if (fail) throw new Error("No se han podido cargar las notas."); return {kind: "forge_turn", state: "running", assistant_text: "", draft}; }
    return draft;
  });
  await thread.open("hefesto-forge-5");
  dom.form.querySelector(".hefesto-vault").querySelector("input").checked = true;
  for (const listener of dom.form.querySelector(".hefesto-vault").querySelector("input").listeners.change) listener();
  dom.input.value = "Quiero participantes";
  await thread.send(dom.input.value);
  const pending = dom.conversation.querySelector(".hefesto-live");
  assert.match(pending.textContent, /No se ha perdido: puedes reintentarlo/);
  fail = false;
  pending.querySelector(".hefesto-action").click();
  await flush();
  assert.equal(turns.length, 2);
  assert.equal(turns[0].request_id, turns[1].request_id);
  assert.equal(turns[1].use_vault, true, "the copy of the notes is chosen per turn");
  assert.deepEqual(displayed, ["hefesto-forge-5"]);
  thread.detach();
});

test("leaving a Hefesto thread gives the shared composer back to Odyssey", async () => {
  // Regression 21/12 22:06 (DEV): a new ordinary thread kept Hefesto's placeholder.
  const dom = setup("es");
  dom.input.placeholder = "Pregunta o dile algo a Odyssey…";
  const draft = {draft_id: "forge-9", revision: 1, published_revision: null, document: {types: []}, history: []};
  const {thread} = mount(dom, async ({operation}) => operation === "forge_load" ? draft : null);
  await thread.open("hefesto-forge-9");
  assert.match(dom.input.placeholder, /Hefesto/);
  assert.ok(dom.form.querySelector(".hefesto-vault"));
  thread.detach();
  assert.equal(dom.input.placeholder, "Pregunta o dile algo a Odyssey…");
  assert.equal(dom.input.disabled, false);
  assert.equal(dom.form.querySelector(".hefesto-vault"), null);
  // A language change while away from Hefesto is what comes back next time.
  dom.input.placeholder = "Ask or tell Odyssey something…";
  await thread.open("hefesto-forge-9");
  thread.detach();
  assert.equal(dom.input.placeholder, "Ask or tell Odyssey something…");
  // Detaching without ever opening leaves the composer untouched.
  const other = mount(setup("es"), async () => draft);
  other.thread.detach();
});

test("«Hablar con Hefesto» always opens a new, empty conversation and leaves earlier ones untouched", async () => {
  // Edgar, 25/12/2026: one global button; never resumes the latest draft.
  const dom = setup("es");
  const calls = [];
  let counter = 0;
  const {thread, displayed} = mount(dom, async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "forge_begin") { counter += 1; return {draft_id: `forge-n${counter}`, revision: 1, conversation_id: `hefesto-forge-n${counter}`, document: {types: []}, history: []}; }
    throw new Error(`unexpected ${operation}`);
  });
  await thread.openNew();
  await thread.openNew();
  assert.deepEqual(displayed, ["hefesto-forge-n1", "hefesto-forge-n2"]);
  assert.deepEqual(calls.map((call) => call.operation), ["forge_begin", "forge_begin"]);
  assert.match(calls[0].payload.draft_id, /^forge-/);
  assert.deepEqual(calls.map((call) => call.payload.scope), [{kind: "evolve"}, {kind: "evolve"}]);
  // Nothing is closed, discarded or reloaded: only two new drafts were asked for.
  assert.ok(calls.every((call) => !/discard|delete|close|load/.test(call.operation)));
});
