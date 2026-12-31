import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";

import {NotesRequestError, requestNotes} from "../odyssey_web/notes-client.js";
import {createIcon} from "../odyssey_web/icons.js";
import {ADDRESSABLE_AGENTS, createSpeakerAvatarFor, portraitUrl, speakerIdentity} from "../odyssey_web/speaker-identities.js";
import {appendReferenceSegments, createReferenceChip} from "../odyssey_web/notes.js";
import {typeBadge, typeLabel} from "../odyssey_web/notes.js";
import {uiPropertyLabel, uiText} from "../odyssey_web/ui-text.js";

let fixtureNumber = 0;

class FakeText {
  constructor(value) { this.textContent = String(value); this.parentNode = null; }
  remove() { this.parentNode?.removeChild(this); }
}

class FakeElement {
  constructor(tagName = "div") {
    this.tagName = tagName;
    this.children = [];
    this.dataset = {};
    this.className = "";
    this.disabled = false;
    this.hidden = false;
    this.parentNode = null;
    this.scrollHeight = 100;
    this.clientHeight = 100;
    this.scrollTop = 0;
    this.value = "";
    this._listeners = new Map();
    this._textContent = "";
  }

  set textContent(value) { this._textContent = String(value); this.children = []; }
  get textContent() { return this._textContent + this.children.map((child) => child.textContent).join(""); }
  append(...nodes) {
    for (const node of nodes) {
      if (node.parentNode) node.remove();
      node.parentNode = this;
      this.children.push(node);
      if (this.tagName === "select" && node.tagName === "option" && this.options.length === 1) this.value = node.value;
    }
  }
  prepend(...nodes) {
    for (const node of [...nodes].reverse()) {
      if (node.parentNode) node.remove();
      node.parentNode = this;
      this.children.unshift(node);
    }
  }
  replaceChildren(...nodes) { this._textContent = ""; this.children = []; this.append(...nodes); }
  get options() { return this.children.filter(child => child.tagName === "option"); }
  insertBefore(node, anchor) {
    if (node.parentNode) node.remove();
    const index = this.children.indexOf(anchor);
    if (index < 0) this.append(node);
    else { node.parentNode = this; this.children.splice(index, 0, node); }
  }
  removeChild(node) {
    const index = this.children.indexOf(node);
    if (index >= 0) this.children.splice(index, 1);
    node.parentNode = null;
  }
  remove() { this.parentNode?.removeChild(this); }
  querySelector(selector) {
    for (const child of Array.from(this.children)) {
      if (matches(child, selector)) return child;
      const nested = child.querySelector?.(selector);
      if (nested) return nested;
    }
    return null;
  }
  querySelectorAll(selector) {
    return Array.from(this.children).flatMap((child) => [
      ...(matches(child, selector) ? [child] : []),
      ...(child.querySelectorAll?.(selector) ?? []),
    ]);
  }
  addEventListener(type, listener) { this._listeners.set(type, listener); }
  emit(type, event = {}) { this._listeners.get(type)?.({preventDefault() {}, currentTarget: this, ...event}); }
  click() { this.emit("click"); }
  setAttribute(name, value) { this[name] = value; }
  removeAttribute(name) { delete this[name]; }
  focus() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
  reset() { this.value = ""; }
}

class FakeDocument {
  constructor() { this._elements = new Map(); this._listeners = new Map(); this.events = []; this.body = new FakeElement("body"); }
  createElement(tagName) { return new FakeElement(tagName); }
  createElementNS(_namespace, tagName) { return new FakeElement(tagName); }
  createTextNode(value) { return new FakeText(value); }
  querySelector(selector) { return this._elements.get(selector) ?? null; }
  addEventListener(type, listener) { this._listeners.set(type, listener); }
  emit(type, event = {}) { this._listeners.get(type)?.(event); }
  dispatchEvent(event) { this.events.push(event); this._listeners.get(event.type)?.(event); return true; }
}

function matches(element, selector) {
  if (selector === "[data-metadata-field]") return Boolean(element.dataset?.metadataField);
  const attribute = /^\[data-([a-z-]+)(?:="([^"]*)")?\]$/.exec(selector);
  if (attribute) {
    const key = attribute[1].replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
    return attribute[2] === undefined ? element.dataset?.[key] !== undefined : element.dataset?.[key] === attribute[2];
  }
  if (selector.startsWith(".")) return (element.className ?? "").split(" ").includes(selector.slice(1));
  if (selector.startsWith("#")) return element.id === selector.slice(1);
  return element.tagName === selector;
}

function pageItem(id, name = id) {
  return {id, name, type: "person", updated_at: "2026-09-22T10:00:00Z", tags: [], properties: {}};
}

function page({mode = "feed", items = [pageItem("a", "Resultado A")], total = items.length, applied_filters = []} = {}) {
  return {mode, items, total, next_cursor: null, sort: "relevance", applied_filters, snapshot_offset: 0};
}

function detail(id, name = id, mutation = null, body_blocks = []) {
  return {
    kind: "detail",
    note: {id, name, type: "person", properties: {}, created_at: "2026-09-20", updated_at: "2026-09-22", tags: []},
    body_blocks,
    ...(mutation ? {mutation} : {}),
  };
}

test("shared reference chip keeps SELF presentation, accessible activation and pending state", () => {
  const documentImpl = new FakeDocument();
  let opened = 0;
  const chip = createReferenceChip({id: "self-1", name: "Usuario", type: "person", identity_role: "self"}, () => { opened += 1; }, {
    documentImpl,
    typeBadge: () => new FakeElement("svg"),
    typeLabel: (type) => type,
    ariaLabel: "Person: Usuario",
  });
  assert.match(chip.className, /type-person/);
  assert.match(chip.className, /is-self/);
  assert.equal(chip.getAttribute?.("aria-label") ?? chip["aria-label"], "Person: Usuario");
  assert.equal(chip.children[0].className.includes("reference-chip-icon"), true);
  chip.click();
  assert.equal(opened, 1);

  const pending = createReferenceChip({name: "Mara", type: "person", status: "pending"}, null, {
    documentImpl,
    typeBadge: () => new FakeElement("svg"),
    typeLabel: (type) => type,
    pendingLabel: "Referencia pendiente",
  });
  assert.equal(pending.tagName, "span");
  assert.match(pending.className, /is-pending/);
  assert.equal(pending.getAttribute?.("role") ?? pending.role, "status");
});

test("native and schema-defined note type labels follow interface language with a generic fallback", () => {
  const previous = globalThis.document;
  const documentImpl = {documentElement: {lang: "es"}};
  globalThis.document = documentImpl;
  try {
    const expected = {es: "Localización", ca: "Localització", fr: "Lieu", en: "Location"};
    for (const [language, label] of Object.entries(expected)) {
      documentImpl.documentElement.lang = language;
      assert.equal(typeLabel("location"), label);
      assert.equal(typeLabel("custom_fixture_type", {presentation: {names: {[language]: "Custom place"}}}), "Custom place");
    }
    assert.equal(typeLabel("custom_fixture_type"), "custom fixture type");
  } finally {
    if (previous === undefined) delete globalThis.document;
    else globalThis.document = previous;
  }
});

async function flush() {
  // Drain every pending microtask (the batched first-page load adds promise hops).
  await new Promise((resolve) => setImmediate(resolve));
}

function clickFirstNote(mounted) {
  const row = mounted.elements.list.querySelector(".note-row");
  assert.ok(row, "the grouped Notes list should contain a note card");
  row.click();
}

async function mountNotes({requestNotes, confirmImpl = () => true, options = {}}) {
  const document = new FakeDocument();
  document.documentElement = {lang: "es"};
  const root = new FakeElement("section");
  const elements = {
    search: new FakeElement("input"), searchForm: new FakeElement("form"), list: new FakeElement("section"),
    listView: new FakeElement("section"), detail: new FakeElement("section"), sort: new FakeElement("select"),
    status: new FakeElement("p"), chips: new FakeElement("div"), filters: new FakeElement("button"),
    createType: new FakeElement("button"), schemaInfo: new FakeElement("button"),
    filterSheet: new FakeElement("dialog"), filterForm: new FakeElement("form"), filterFields: new FakeElement("div"),
    filterClose: new FakeElement("button"), filterClear: new FakeElement("button"),
  };
  elements.detail.hidden = true;
  elements.sort.value = "relevance";
  const rootSelectors = [
    ["#notes-search", elements.search], ["#notes-search-form", elements.searchForm], ["#notes-list", elements.list],
    ["#notes-list-view", elements.listView], ["#note-detail", elements.detail], ["#notes-sort", elements.sort],
    ["#notes-status", elements.status], ["#notes-filter-chips", elements.chips], ["#notes-filters", elements.filters],
    ["#notes-create-type", elements.createType], ["#notes-schema-info", elements.schemaInfo],
  ];
  const rootMap = new Map(rootSelectors);
  root.querySelector = (selector) => rootMap.get(selector) ?? null;
  for (const [selector, element] of [
    ["#notes-filter-sheet", elements.filterSheet], ["#notes-filter-form", elements.filterForm],
    ["#notes-filter-fields", elements.filterFields], ["#notes-filter-close", elements.filterClose],
    ["#notes-filter-clear", elements.filterClear],
  ]) document._elements.set(selector, element);
  globalThis.document = document;
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; }
  };
  // The list loads every group's first page with one query_batch (Hades P3). Test stubs answer
  // single queries; this mirrors the runtime, which answers each batched query as "query".
  const batchCalls = [];
  const batchedRequestNotes = async (request) => {
    if (request.operation !== "query_batch") return requestNotes(request);
    batchCalls.push(request.payload.queries.length);
    const pages = await Promise.all(request.payload.queries.map((payload) =>
      requestNotes({...request, operation: "query", payload: {...payload, cursor: null, snapshot_ids: []}})));
    return {kind: "page_batch", pages};
  };
  globalThis.__odysseyTestNotesBatchCalls = batchCalls;
  globalThis.__odysseyTestNotesClient = {NotesRequestError, requestNotes: batchedRequestNotes};
  globalThis.__odysseyTestIcons = {createIcon};
  globalThis.__odysseyTestSpeakers = {ADDRESSABLE_AGENTS, createSpeakerAvatarFor, portraitUrl, speakerIdentity};
  globalThis.__odysseyTestUiText = {uiPropertyLabel, uiText};
  globalThis.__odysseyTestChart = {renderInsightsChart: () => document.createElement("figure")};
  globalThis.__odysseyTestMnemosyne = await import("../odyssey_web/mnemosyne.js");
  globalThis.__odysseyTestRich = await import("../odyssey_web/rich-content.js");
  globalThis.__odysseyTestVisual = await import("../odyssey_web/visual.js");
  const source = await readFile(new URL("../odyssey_web/notes.js", import.meta.url), "utf8");
  const testable = source
    .replace(
      'import {NotesRequestError, requestNotes} from "./notes-client.js";',
      "const {NotesRequestError, requestNotes} = globalThis.__odysseyTestNotesClient;",
    )
    .replace(
      'import {createIcon} from "./icons.js";',
      "const {createIcon} = globalThis.__odysseyTestIcons;",
    )
    .replace('import {ADDRESSABLE_AGENTS, createSpeakerAvatarFor, portraitUrl, speakerIdentity} from "./speaker-identities.js";', "const {ADDRESSABLE_AGENTS, createSpeakerAvatarFor, portraitUrl, speakerIdentity} = globalThis.__odysseyTestSpeakers;")
    .replace('import {renderInsightsChart} from "./insights-chart.js";', "const {renderInsightsChart} = globalThis.__odysseyTestChart;")
    .replace('import {mnemosynePanel} from "./mnemosyne.js";', "const {mnemosynePanel} = globalThis.__odysseyTestMnemosyne;")
    .replace('import {appendInlineMarkdown, appendTextWithPhotos, notebookEditor, renderRichBlock, renderThreadText, saveToNoteButton, uploadPayload} from "./rich-content.js";', "const {appendInlineMarkdown, appendTextWithPhotos, notebookEditor, renderRichBlock, renderThreadText, saveToNoteButton, uploadPayload} = globalThis.__odysseyTestRich;")
    .replace('import {renderVisual} from "./visual.js";', "const {renderVisual} = globalThis.__odysseyTestVisual;")
    .replace('import {uiPropertyLabel, uiText as t} from "./ui-text.js";', "const {uiPropertyLabel, uiText: t} = globalThis.__odysseyTestUiText;")
    .replace("function humanFormat(field) {", "const humanFormat = globalThis.__odysseyTestHumanFormat = function humanFormat(field) {");
  const {mountNotes: mount} = await import(
    `data:text/javascript;base64,${Buffer.from(`${testable}\n// fixture ${fixtureNumber += 1}`).toString("base64")}`,
  );
  const controller = mount(root, {confirmImpl, ...options});
  await flush();
  return {controller, document, elements};
}

async function mountMutationNote({confirmImpl}) {
  const calls = [];
  const mutation = {
    revision: 7,
    source_hash: "a".repeat(64),
  };
  const bodyBlocks = [
    {kind: "list_item", deletable: true, fact_locator: "request-1:0", segments: [
      {text: "Ada conoce a "}, {text: "Axel", target_id: "axel", target_type: "person"},
      {text: " y "}, {text: "Denis", target_id: "denis", target_type: "person"}, {text: "."},
    ], reference_chips: [
      {reference_index: 0, role: "member", status: "pending", mention: "mis amigos"},
      {reference_index: 1, role: "member", status: "confirmed", mention: "Axel", target_id: "axel", target_name: "Axel", target_type: "person"},
    ]},
    {kind: "list_item", segments: [{text: "Contenido de referencia visible una vez."}], reference_chips: [
      {reference_index: 0, role: "member", status: "pending", mention: "sin localizador"},
    ]},
  ];
  const mounted = await mountNotes({
    confirmImpl,
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail(payload.note_id, "Ada", mutation, bodyBlocks);
      if (operation === "backlinks") return {items: []};
      if (operation === "delete_fact" || operation === "delete_note") return {
        kind: "mutation", operation: operation === "delete_fact" ? "fact_deleted" : "note_deleted",
        note_id: "ada", history: {status: "COMMITTED"},
      };
      if (operation === "update_fact_reference") return {
        kind: "mutation", operation: "reference_updated", note_id: "ada", history: {status: "COMMITTED"},
      };
      if (operation === "query" && payload.query) return page({items: [pageItem("target-note", "Target note")]});
      return page({items: [pageItem("ada", "Ada")]});
    },
  });
  clickFirstNote(mounted);
  await flush();
  return {mounted, calls};
}

test("generic open-note event opens the stable note ID through the existing detail path", async () => {
  const calls = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail(payload.note_id, "Cloe");
      return page();
    },
  });

  mounted.document.emit("odyssey:open-note", {detail: {note_id: "cloe"}});
  await flush();

  assert.deepEqual(calls.filter(({operation}) => operation === "detail"), [
    {operation: "detail", payload: {note_id: "cloe"}},
  ]);
  assert.equal(mounted.elements.detail.hidden, false);
  assert.equal(mounted.elements.detail.textContent.includes("Cloe"), true);
});

test("opening a note from a thread card after a write shows that note, not the stale list", async () => {
  for (const order of ["open-then-surface", "surface-then-open"]) {
    const calls = [];
    const mounted = await mountNotes({
      requestNotes: async ({operation, payload}) => {
        calls.push(operation);
        if (operation === "capabilities") return capabilities();
        if (operation === "detail") return detail(payload.note_id, "Cloe");
        return page();
      },
    });
    // A thread WRITE marks Hades stale; the card dispatches open-note and the app selects Notes,
    // whose stale refresh used to show the list and discard the pending detail.
    mounted.controller.markStale();
    if (order === "surface-then-open") mounted.controller.refreshIfStale();
    mounted.document.emit("odyssey:open-note", {detail: {note_id: "cloe"}});
    if (order === "open-then-surface") mounted.controller.refreshIfStale();
    await flush();
    assert.equal(mounted.elements.detail.hidden, false, order);
    assert.equal(mounted.elements.listView.hidden, true, order);
    assert.equal(mounted.elements.detail.textContent.includes("Cloe"), true, order);
    assert.equal(mounted.controller.state.refreshNeeded || calls.filter((call) => call === "query_batch" || call === "query").length > 1, true, order);
  }
});

function capabilities() {
  return {types: [{id: "person", name: "Persona"}], fields: []};
}

test("Hades note details never show a reminder panel or form, with or without temporal properties", async () => {
  // Reminders are operational objects managed only in Cronos and by the agent.
  let panels = 0;
  const reminderPanel = () => { panels += 1; return {className: "reminder-panel", textContent: "REMINDER PANEL"}; };
  const dated = detail("ana", "Ana");
  dated.note.properties = {birth_date: "1990-03-31"};
  const mounted = await mountNotes({
    options: {reminderPanel},
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") {
        return {types: [{id: "person", name: "Persona"}], fields: [{id: "birth_date", value_type: "date", operators: ["eq"], applies_to: ["person"]}]};
      }
      if (operation === "detail") return payload.note_id === "ana" ? dated : detail(payload.note_id, "Vacía");
      return page();
    },
  });
  for (const noteId of ["ana", "empty"]) {
    mounted.document.emit("odyssey:open-note", {detail: {note_id: noteId}});
    await flush();
    assert.equal(mounted.elements.detail.hidden, false);
    assert.equal(mounted.elements.detail.textContent.includes("REMINDER PANEL"), false);
  }
  assert.equal(panels, 0);
});

test("Hades renders schema enum properties as canonical filter selectors", async () => {
  const calls = [];
  const mounted = await mountNotes({requestNotes: async ({operation, payload}) => {
    if (operation === "capabilities") return {
      types: [{id: "project", name: "Project"}],
      fields: [{id: "category", value_type: "string", operators: ["eq"], applies_to: ["project"], enum: ["research", "personal"]}],
    };
    calls.push(payload);
    return page({items: [{...pageItem("p", "Project"), type: "project"}]});
  }});
  const group = () => mounted.elements.list.children[0];
  group().querySelector(".notes-type-filter").click();
  const selector = group().querySelector("#filter-category");
  assert.equal(selector.tagName, "select");
  assert.deepEqual(selector.children.map((option) => option.value), ["", "research", "personal"]);
  selector.value = "personal";
  assert.equal(selector.value, "personal");
});

test("Hades filters note references by stable ID and scopes enum options to the selected type", async () => {
  const calls = [];
  const mounted = await mountNotes({requestNotes: async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "capabilities") return {
      types: [{id: "project", name: "Project"}, {id: "task", name: "Task"}],
      fields: [
        {id: "parent_task", value_type: "note", operators: ["eq"], applies_to: ["project"], target_types: ["task"]},
        {id: "depends_on", value_type: "array[note]", operators: ["contains"], applies_to: ["project"], target_types: ["task"]},
        {id: "status", value_type: "string", operators: ["eq"], applies_to: ["project", "task"], enum: ["planned", "active", "open", "done"], enum_by_type: {project: ["planned", "active"], task: ["open", "done"]}},
      ],
    };
    if (payload?.filters?.some((filter) => filter.field === "type" && filter.op === "in")) {
      return page({items: [pageItem("task-2", "Other Task"), pageItem("task-1", "Parent Task")]});
    }
    return page({items: []});
  }});
  const projectGroup = () => mounted.elements.list.children[0];
  projectGroup().querySelector(".notes-type-filter").click();
  await flush();
  const optionQueries = calls.filter((call) => call.operation === "query" && call.payload.filters.some((filter) => filter.op === "in"));
  assert.deepEqual(optionQueries.map((call) => [call.payload.filters, call.payload.page_size]), [
    [[{field: "type", op: "in", value: ["task"]}], 40], [[{field: "type", op: "in", value: ["task"]}], 40],
  ]);
  const form = projectGroup().querySelector(".notes-type-filter-panel");
  assert.deepEqual(form.querySelector("#filter-status").children.map((option) => option.value), ["", "planned", "active"]);
  const parent = form.querySelector("#filter-parent_task");
  assert.deepEqual(parent.children.map((option) => option.value), ["", "task-2", "task-1"]);
  assert.equal(parent.children[2].textContent, "Parent Task");
  parent.value = "task-1";
  const dependencies = form.querySelector("#filter-depends_on");
  assert.equal(dependencies.multiple, true);
  dependencies.children[0].selected = true;
  form.emit("submit");
  await flush();
  const scopedQuery = calls.filter((call) => call.operation === "query" && call.payload.filters.some((filter) => filter.field === "parent_task"));
  assert.ok(scopedQuery.length);
  assert.deepEqual(scopedQuery.at(-1).payload.filters, [
    {field: "type", op: "eq", value: "project"},
    {field: "parent_task", op: "eq", value: "task-1"},
    {field: "depends_on", op: "contains", value: "task-2"},
  ]);
  projectGroup().querySelector(".notes-type-filter").click();
  const synced = projectGroup().querySelector(".notes-type-filter-panel");
  assert.equal(synced.querySelector("#filter-parent_task").value, "task-1");
  await flush();
  const syncedParent = synced.querySelector("#filter-parent_task");
  assert.equal(syncedParent.value, "task-1", "the active value survives the asynchronous candidate load");
  assert.equal(syncedParent.children.find((option) => option.value === "task-1").textContent, "Parent Task");
  assert.equal(synced.querySelector("#filter-depends_on").children.find((option) => option.value === "task-2").selected, true);
});

function enterEditMode(mounted) {
  mounted.elements.detail.querySelector(".note-edit-toggle").click();
}

test("Notes refreshes grouped results after a completed write when the surface is revisited", async () => {
  let writeCompleted = false;
  const calls = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (!writeCompleted) return page({items: ["Ana", "Bruno", "Cleo", "Diego"].map((name) => pageItem(name.toLowerCase(), name)), total: 4});
      return page({items: ["Ana", "Bruno", "Cleo", "Diego", "Laura"].map((name) => pageItem(name.toLowerCase(), name)), total: 5});
    },
  });
  const group = () => mounted.elements.list.children[0];
  assert.equal(group().querySelector(".notes-type-count").textContent, "4");
  assert.equal(group().textContent.includes("Laura"), false);

  writeCompleted = true;
  mounted.controller.markStale();
  mounted.controller.refreshIfStale();
  await flush();

  assert.equal(group().querySelector(".notes-type-count").textContent, "5");
  assert.equal(group().textContent.includes("Laura"), true);
  assert.equal(calls.filter(({operation}) => operation === "query").length, 2);
  assert.equal(mounted.controller.state.refreshNeeded, false);
});

test("a confirmed external write refreshes an open note and refetches backlinks", async () => {
  let writeNumber = 0;
  const calls = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail("self", "Usuario");
      if (operation === "backlinks") return {kind: "backlinks", target_id: "self", items: [{
        source: {id: `source-${writeNumber}`, name: `Origen ${writeNumber}`, type: "person"}, occurrences: 1,
        snippets: [{block: {segments: [{text: `Fact ${writeNumber}`}]}}], snippets_truncated: false,
      }], total: 1, next_cursor: null};
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "self"}});
  await flush();
  assert.match(mounted.elements.detail.textContent, /Origen 0/);
  writeNumber = 1;

  mounted.controller.markStale();
  mounted.controller.refreshIfStale();
  await flush();

  assert.equal(calls.filter(({operation}) => operation === "detail").length, 2);
  assert.equal(calls.filter(({operation}) => operation === "backlinks").length, 2);
  assert.match(mounted.elements.detail.textContent, /Origen 1/);
  assert.equal(mounted.elements.detail.textContent.includes("Origen 0"), false);
  assert.equal(mounted.controller.state.refreshNeeded, true);
  mounted.elements.detail.querySelector(".note-view-header").children[0].click();
  await flush();
  assert.equal(mounted.controller.state.refreshNeeded, false);
});

test("Notes groups and counts come from capabilities and paginate within one type", async () => {
  const calls = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return {types: [
        {id: "person", name: "Persona"}, {id: "project", name: "Proyecto"},
      ], fields: []};
      if (payload.filters.some((filter) => filter.value === "person")) {
        return {...page({items: [pageItem("ada", "Ada")], total: 9}), next_cursor: calls.filter((call) => call.payload?.filters?.some((filter) => filter.value === "person")).length === 1 ? "person-next" : null};
      }
      return page({items: [{...pageItem("apollo", "Apolo"), type: "project"}], total: 1});
    },
  });
  assert.equal(mounted.elements.list.children.length, 2);
  assert.equal(mounted.elements.list.children[0].dataset.type, "person");
  assert.equal(mounted.elements.list.children[1].dataset.type, "project");
  assert.equal(mounted.elements.list.children[0].querySelector(".notes-type-count").textContent, "9");
  assert.ok(mounted.elements.list.children[0].querySelector(".notes-type-chevron").querySelector("svg"));
  const personChip = mounted.elements.list.children[0].querySelector(".note-chip");
  assert.ok(personChip.querySelector(".note-type")?.querySelector("svg"));
  assert.equal(personChip["aria-label"], "Persona · Ada");
  assert.doesNotMatch(personChip.textContent, /actualizada|updated/);
  assert.equal(mounted.elements.createType.disabled, false);
  assert.equal(mounted.elements.createType["aria-label"], "Crear tipo");
  assert.equal(mounted.elements.schemaInfo.disabled, true);
  assert.equal(mounted.elements.schemaInfo["aria-label"], "Información del esquema · próximamente");
  mounted.document.documentElement.lang = "fr";
  mounted.document.emit("odyssey:interface-language-change");
  assert.match(mounted.elements.list.children[0].querySelector(".notes-type-toggle").textContent, /Personne/);
  assert.equal(mounted.elements.createType["aria-label"], "Créer un type");
  const next = mounted.elements.list.querySelector(".notes-group-more");
  assert.ok(next);
  next.click();
  await flush();
  const personQueries = calls.filter((call) => call.operation === "query" && call.payload.filters.some((filter) => filter.value === "person"));
  assert.equal(personQueries.length, 2);
  assert.equal(personQueries[1].payload.cursor, "person-next");
  assert.equal(personQueries[1].payload.page_size, 8);
});

test("Hades uses NoteSchema names in accessible labels for custom types", async () => {
  const mounted = await mountNotes({
    requestNotes: async ({operation}) => operation === "capabilities"
      ? {types: [{id: "custom_fixture_type", name: "Fixture place", presentation: {names: {es: "Lugar de fixture"}}, properties: []}], fields: []}
      : page({items: [{...pageItem("fixture-1", "Lugar A"), type: "custom_fixture_type"}]}),
  });
  const chip = mounted.elements.list.querySelector(".note-chip");
  assert.ok(chip);
  assert.equal(chip["aria-label"], "Lugar de fixture · Lugar A");
});

test("read mode renders linked facts and authorized inline controls without raw Markdown", async () => {
  const {mounted} = await mountMutationNote({confirmImpl: () => true});

  assert.equal(mounted.elements.detail.querySelector(".note-edit-toggle").textContent, "");
  assert.equal(mounted.elements.detail.querySelector(".note-edit-toggle")["aria-label"], "Editar nota");
  assert.equal(mounted.elements.detail.querySelector(".note-delete-button"), null);
  assert.equal(mounted.elements.detail.querySelector(".note-fact-delete"), null);
  assert.equal(mounted.elements.detail.querySelector(".note-reference-edit"), null);
  assert.equal(mounted.elements.detail.querySelectorAll(".note-reference-edit").length, 0, "individual references have no generic edit control");
  assert.equal(mounted.elements.detail.querySelector(".note-actions"), null);
  assert.equal(mounted.elements.detail.textContent.includes("[["), false);
  assert.equal(mounted.elements.detail.textContent.includes("request-1:0"), false);
  assert.equal(mounted.elements.detail.textContent.includes("Ada conoce a Axel y Denis."), true);
  assert.equal(mounted.elements.detail.textContent.split("Contenido de referencia visible una vez.").length, 2);
  assert.equal(mounted.elements.detail.querySelector(".note-body").querySelector("a").textContent, "Axel");
});

test("a retired link target stays visible as plain fact text", async () => {
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail(payload.note_id, "Source", null, [{
        kind: "list_item", deletable: true, fact_locator: "request-8:0",
        segments: [{text: "Ada Exact Retired."}],
      }]);
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "source"}});
  await flush();
  assert.equal(mounted.elements.detail.querySelector(".note-body").textContent, "Ada Exact Retired.");
  assert.equal(mounted.elements.detail.querySelector(".note-body").querySelector("a"), null);
});

test("manual metadata editing submits only changed name and existing properties, then refreshes SELF", async () => {
  const calls = [];
  let name = "Odyssey DEV Synthetic User";
  let birthDate = "1995-11-17";
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return {
        ...detail(payload.note_id, name, {revision: calls.filter((call) => call.operation === "detail").length, source_hash: "c".repeat(64)}),
        note: {...detail(payload.note_id, name).note, properties: {birth_date: birthDate, relationship_to_user: ["parent"], related: ["target"]}},
        editable_properties: [
          {id: "birth_date", value_type: "date", required: false},
          {id: "relationship_to_user", value_type: "array[string]", required: false},
          {id: "category", value_type: "string", required: false, enum: ["research", "personal"]},
          {id: "related", value_type: "array[note]", required: false, reference_options: [
            {id: "target", name: "Renamed target", type: "project"},
            {id: "other", name: "Other project", type: "project"},
          ]},
        ],
      };
      if (operation === "edit_metadata") {
        name = payload.changes.name;
        birthDate = payload.changes.birth_date;
        return {kind: "mutation", operation: "metadata_updated", note_id: "self"};
      }
      if (operation === "backlinks") return {kind: "backlinks", target_id: "self", items: [], total: 0};
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "self"}});
  await flush();
  mounted.elements.detail.querySelector(".note-edit-toggle").click();
  assert.equal(mounted.elements.detail.querySelectorAll(".note-edit-toggle").length, 1);
  assert.equal(mounted.elements.detail.querySelector(".note-metadata-edit"), null);
  const form = mounted.elements.detail.querySelector(".note-metadata-editor");
  const fields = form.querySelectorAll("[data-metadata-field]");
  const category = fields.find((field) => field.dataset.metadataField === "category");
  assert.equal(category.tagName, "select");
  assert.deepEqual(category.children.map((option) => option.value), ["", "research", "personal"]);
  assert.equal(category.value, "");
  const related = fields.find((field) => field.dataset.metadataField === "related");
  assert.equal(related.multiple, true);
  assert.deepEqual(related.children.map((option) => option.textContent), ["Renamed target", "Other project"]);
  related.children[1].selected = true;
  const relatedOptions = Array.from(related.children);
  related.children = {0: relatedOptions[0], 1: relatedOptions[1], length: relatedOptions.length};
  fields.find((field) => field.dataset.metadataField === "name").value = "Usuario";
  fields.find((field) => field.dataset.metadataField === "birth_date").value = "1995-11-18";
  category.value = "personal";
  form.emit("submit");
  await flush();

  const editCall = calls.find((call) => call.operation === "edit_metadata");
  assert.deepEqual(editCall.payload.changes, {name: "Usuario", birth_date: "1995-11-18", category: "personal"});
  assert.deepEqual(editCall.payload.member_changes, [{field: "related", op: "add_member", value: "other"}]);
  assert.equal(editCall.payload.note_id, "self");
  assert.equal(editCall.payload.expected_revision, 1);
  assert.equal(editCall.payload.expected_source_hash, "c".repeat(64));
  assert.equal(calls.filter((call) => call.operation === "detail").length, 2);
  assert.match(mounted.elements.detail.textContent, /Usuario/);
  assert.equal(mounted.elements.detail.textContent.includes("Odyssey DEV Synthetic User"), false);
});

test("metadata edit with absent properties saves only a changed name", async () => {
  const calls = [];
  const mounted = await mountNotes({requestNotes: async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "capabilities") return capabilities();
    if (operation === "detail") return {
      ...detail(payload.note_id, "Ada", {revision: 1, source_hash: "d".repeat(64)}),
      editable_properties: [
        {id: "integer_value", value_type: "integer"},
        {id: "string_value", value_type: "string"},
        {id: "flag", value_type: "boolean"},
        {id: "items", value_type: "array[string]"},
        {id: "data", value_type: "object"},
        {id: "category", value_type: "string", enum: ["research", "personal"]},
        {id: "parent", value_type: "note", reference_options: [{id: "other", name: "Other"}]},
      ],
    };
    if (operation === "backlinks") return {kind: "backlinks", target_id: "ada", items: [], total: 0};
    return page({items: []});
  }});
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "ada"}});
  await flush();
  mounted.elements.detail.querySelector(".note-edit-toggle").click();
  mounted.elements.detail.querySelector(".note-metadata-editor").querySelector("[data-metadata-field]").value = "Ada Byron";
  mounted.elements.detail.querySelector(".note-metadata-editor").emit("submit");
  await flush();
  const editCall = calls.find((call) => call.operation === "edit_metadata");
  assert.deepEqual(editCall.payload.changes, {name: "Ada Byron"});
  assert.equal(editCall.payload.member_changes, undefined);
});

test("opening and saving metadata without changes does not call the mutation endpoint", async () => {
  const calls = [];
  const mounted = await mountNotes({requestNotes: async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "capabilities") return capabilities();
    if (operation === "detail") return {
      ...detail(payload.note_id, "Ada", {revision: 1, source_hash: "e".repeat(64)}),
      editable_properties: [{id: "items", value_type: "array[string]"}, {id: "flag", value_type: "boolean"}],
    };
    if (operation === "backlinks") return {kind: "backlinks", target_id: "ada", items: [], total: 0};
    return page({items: []});
  }});
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "ada"}});
  await flush();
  mounted.elements.detail.querySelector(".note-edit-toggle").click();
  mounted.elements.detail.querySelector(".note-metadata-editor").emit("submit");
  await flush();
  assert.equal(calls.some((call) => call.operation === "edit_metadata"), false);
  assert.equal(mounted.elements.detail.querySelector(".note-metadata-editor"), null);
});

test("only edit mode exposes fact deletion; pending references stay accessible in read mode", async () => {
  const {mounted} = await mountMutationNote({confirmImpl: () => true});
  assert.equal(mounted.elements.detail.querySelector(".note-fact-delete"), null);
  assert.equal(mounted.elements.detail.querySelector(".note-reference-edit"), null);
  assert.ok(mounted.elements.detail.querySelector(".note-reference-fallback"));
  assert.equal(mounted.elements.detail.querySelector(".note-edit-toggle").textContent, "");
  assert.equal(mounted.elements.detail.querySelector(".note-edit-toggle")["aria-label"], "Editar nota");
  assert.equal(mounted.elements.detail.querySelector(".note-delete-button"), null);
  mounted.elements.detail.querySelector(".note-edit-toggle").click();

  assert.equal(mounted.elements.detail.querySelector(".note-edit-toggle").textContent, "");
  assert.equal(mounted.elements.detail.querySelector(".note-edit-toggle")["aria-label"], "Terminar edición");
  assert.ok(mounted.elements.detail.querySelector(".note-delete-button"));
  assert.ok(mounted.elements.detail.querySelector(".note-fact-delete"));
  assert.equal(mounted.elements.detail.querySelector(".note-reference-edit"), null);
  const factDelete = mounted.elements.detail.querySelector(".note-fact-delete");
  assert.equal(factDelete.textContent, "");
  assert.equal(factDelete["aria-label"], "Eliminar esta información");
  assert.equal(factDelete.parentNode.textContent.includes("Axel"), true);
  assert.equal(factDelete.parentNode.textContent.includes("Denis"), true);
  assert.equal(mounted.elements.detail.textContent.includes("Eliminar"), false);

  mounted.elements.detail.querySelector(".note-edit-toggle").click();
  await flush();
  assert.equal(mounted.elements.detail.querySelector(".note-fact-delete"), null);
});

test("pending reference resolves through the existing locator and revision-bound Notes operation", async () => {
  const {mounted, calls} = await mountMutationNote({confirmImpl: () => true});
  mounted.elements.detail.querySelectorAll(".note-reference-fallback").find(chip => chip.className.includes("is-pending")).click();
  const dialog = mounted.document.body.querySelector(".note-reference-dialog");
  const query = dialog.querySelector(".note-reference-search");
  query.value = "Target";
  dialog.querySelector("form").emit("submit");
  await flush();
  dialog.querySelector(".note-reference-option").click();
  await flush();
  assert.equal(calls.filter(({operation}) => operation === "update_fact_reference").length, 0);
  assert.equal(dialog.open, true);
  assert.ok(dialog.querySelector(".note-reference-selected-chip"));
  assert.equal(dialog.querySelector(".note-reference-save-group").textContent, "Guardar referencia");
  dialog.querySelector(".note-reference-save-group").click();
  await flush();
  const update = calls.find(({operation}) => operation === "update_fact_reference");
  assert.deepEqual(update.payload, {
    note_id: "ada", fact_locator: "request-1:0", reference_index: 0, target_id: "target-note",
    expected_revision: 7, expected_source_hash: "a".repeat(64), request_id: update.payload.request_id,
  });
  assert.match(update.payload.request_id, /^notes-[a-f0-9]{32}$/);
  assert.equal(mounted.elements.status.textContent, "Referencia actualizada.");
  assert.equal(mounted.document.body.querySelector(".note-reference-unlink"), null);
  assert.equal(calls.filter(({operation}) => operation === "update_fact_reference").length, 1);
});

test("cancel fact deletion keeps the detail open and sends no mutation request", async () => {
  let confirmation = "";
  const {mounted, calls} = await mountMutationNote({confirmImpl: (message) => {
    confirmation = message;
    return false;
  }});
  const current = mounted.controller.state.current;
  enterEditMode(mounted);
  mounted.elements.detail.querySelector(".note-fact-delete").click();
  await flush();

  assert.equal(confirmation, "¿Eliminar esta información de Ada?");
  assert.equal(calls.filter(({operation}) => operation.startsWith("delete_")).length, 0);
  assert.strictEqual(mounted.controller.state.current, current);
  assert.equal(mounted.elements.detail.hidden, false);
  assert.equal(mounted.elements.detail.textContent.includes("Ada conoce a Axel y Denis."), true);
});

test("confirm fact deletion sends one bounded request with current stale-state tokens", async () => {
  const {mounted, calls} = await mountMutationNote({confirmImpl: () => true});
  assert.equal(mounted.controller.state.backlinks.has("ada"), true);
  enterEditMode(mounted);
  mounted.elements.detail.querySelector(".note-fact-delete").click();
  await flush();

  const mutations = calls.filter(({operation}) => operation.startsWith("delete_"));
  assert.equal(mutations.length, 1);
  assert.equal(mutations[0].operation, "delete_fact");
  assert.deepEqual(Object.keys(mutations[0].payload).sort(), [
    "expected_revision", "expected_source_hash", "fact_locator", "note_id", "request_id",
  ]);
  assert.equal(mutations[0].payload.note_id, "ada");
  assert.equal(mutations[0].payload.fact_locator, "request-1:0");
  assert.equal(mutations[0].payload.expected_revision, 7);
  assert.equal(mutations[0].payload.expected_source_hash, "a".repeat(64));
  assert.match(mutations[0].payload.request_id, /^notes-[a-f0-9]{32}$/);
  assert.strictEqual(mounted.controller.state.current.note.id, "ada");
  assert.equal(mounted.elements.detail.hidden, false);
  assert.equal(calls.filter(({operation}) => operation === "detail").length, 2);
  assert.equal(calls.filter(({operation}) => operation === "backlinks").length, 2);
  assert.equal(mounted.controller.state.backlinks.has("ada"), true);
});

test("reopening a note refetches backlinks instead of reusing stale cached results", async () => {
  let backlinkReads = 0;
  const mounted = await mountNotes({requestNotes: async ({operation, payload}) => {
    if (operation === "capabilities") return capabilities();
    if (operation === "detail") return detail(payload.note_id, "Ada");
    if (operation === "backlinks") {
      backlinkReads += 1;
      const sourceName = backlinkReads === 1 ? "Old source" : "Current source";
      return {kind: "backlinks", target_id: "ada", total: 1, next_cursor: null, items: [{
        source: {id: `source-${backlinkReads}`, name: sourceName, type: "person", tags: [], created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", properties: {}},
        occurrences: 1, snippets_truncated: false, snippets: [],
      }]};
    }
    return page({items: [pageItem("ada", "Ada")]});
  }});
  clickFirstNote(mounted);
  await flush();
  assert.equal(mounted.controller.state.backlinks.get("ada").items[0].source.name, "Old source");
  mounted.document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: "ada"}}));
  await flush();
  assert.equal(backlinkReads, 2);
  assert.equal(mounted.controller.state.backlinks.get("ada").items[0].source.name, "Current source");
});

test("cancel Note deletion keeps the detail open and sends no mutation request", async () => {
  let confirmation = "";
  const {mounted, calls} = await mountMutationNote({confirmImpl: (message) => {
    confirmation = message;
    return false;
  }});
  const current = mounted.controller.state.current;
  enterEditMode(mounted);
  mounted.elements.detail.querySelector(".note-delete-button").click();
  await flush();

  assert.equal(confirmation, "¿Eliminar la nota Ada?");
  assert.equal(calls.filter(({operation}) => operation.startsWith("delete_")).length, 0);
  assert.strictEqual(mounted.controller.state.current, current);
  assert.equal(mounted.elements.detail.hidden, false);
  assert.equal(mounted.elements.detail.textContent.includes("Ada"), true);
});

test("confirm Note deletion sends one bounded request with current stale-state tokens", async () => {
  const {mounted, calls} = await mountMutationNote({confirmImpl: () => true});
  enterEditMode(mounted);
  mounted.elements.detail.querySelector(".note-delete-button").click();
  await flush();

  const mutations = calls.filter(({operation}) => operation.startsWith("delete_"));
  assert.equal(mutations.length, 1);
  assert.equal(mutations[0].operation, "delete_note");
  assert.deepEqual(Object.keys(mutations[0].payload).sort(), [
    "expected_revision", "expected_source_hash", "note_id", "request_id",
  ]);
  assert.equal(mutations[0].payload.note_id, "ada");
  assert.equal(mutations[0].payload.expected_revision, 7);
  assert.equal(mutations[0].payload.expected_source_hash, "a".repeat(64));
  assert.match(mutations[0].payload.request_id, /^notes-[a-f0-9]{32}$/);
  assert.equal(mounted.controller.state.current, null);
  assert.equal(mounted.elements.detail.hidden, true);
});

test("affected snapshots expose Ver todas and return only Notes to the normal feed", async () => {
  const calls = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (payload.mode === "snapshot") return page({mode: "snapshot", items: [pageItem("marta", "Marta"), pageItem("elena", "Elena")], total: 2});
      return page();
    },
  });
  const snapshot = {version: 2, kind: "affected_notes", note_ids: ["marta", "elena"], total: 2, truncated: false};
  mounted.document.emit("odyssey:open-note-snapshot", {detail: snapshot});
  await flush();

  const all = mounted.elements.status.querySelector(".notes-show-all");
  assert.equal(mounted.elements.status.textContent.includes("2 notas afectadas"), true);
  assert.equal(all.textContent, "");
  assert.equal(all["aria-label"], "Ver todas las notas");
  assert.equal(mounted.controller.state.snapshot, snapshot);
  assert.equal(mounted.elements.filters.disabled, true);
  assert.equal(mounted.elements.sort.disabled, true);

  all.click();
  await flush();

  assert.equal(mounted.controller.state.snapshot, null);
  assert.equal(mounted.controller.state.historical, false);
  assert.deepEqual(mounted.controller.state.filters, []);
  assert.equal(mounted.controller.state.query, "");
  assert.equal(mounted.controller.state.sort, "relevance");
  assert.equal(mounted.elements.filters.disabled, false);
  assert.equal(mounted.elements.sort.disabled, false);
  assert.equal(mounted.elements.list.textContent.includes("Resultado A"), true);
  assert.equal(calls.at(-1).payload.mode, "feed");

  mounted.document.emit("odyssey:open-note-snapshot", {detail: snapshot});
  await flush();
  assert.equal(mounted.controller.state.snapshot, snapshot);
  assert.equal(mounted.elements.list.textContent.includes("Marta"), true);
});

test("historical search snapshots stay read-only and expose Ver todas", async () => {
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (payload.mode === "snapshot") return page({mode: "snapshot", items: [pageItem("old", "Histórica")], total: 4});
      return page();
    },
  });
  mounted.document.emit("odyssey:open-note-snapshot", {detail: {
    version: 1, query: "personas", filters: [], sort: "relevance", ranking_version: "v1",
    executed_at: "2026-09-22T10:00:00Z", note_ids: ["old"], total: 4, truncated: true,
  }});
  await flush();

  assert.equal(mounted.elements.status.querySelector(".notes-rerun"), null);
  assert.equal(mounted.elements.status.querySelector(".notes-show-all").textContent, "");
});

test("returning from an affected snapshot detail restores status, exit, and exact list", async () => {
  const snapshot = {version: 2, kind: "affected_notes", note_ids: ["marta", "elena"], total: 2, truncated: false};
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail(payload.note_id, payload.note_id === "marta" ? "Marta" : "Elena");
      if (operation === "backlinks") return {items: []};
      if (payload.mode === "snapshot") return page({mode: "snapshot", items: [pageItem("marta", "Marta"), pageItem("elena", "Elena")], total: 2});
      return page();
    },
  });
  mounted.document.emit("odyssey:open-note-snapshot", {detail: snapshot});
  await flush();
  clickFirstNote(mounted);
  await flush();
  mounted.elements.detail.querySelector("button").click();
  await flush();

  assert.equal(mounted.elements.status.textContent.includes("2 notas afectadas"), true);
  assert.equal(mounted.elements.status.querySelector(".notes-show-all").textContent, "");
  assert.equal(mounted.elements.list.textContent.includes("Marta"), true);
  assert.equal(mounted.elements.list.textContent.includes("Elena"), true);
  assert.equal(mounted.elements.filters.disabled, true);
  assert.equal(mounted.elements.sort.disabled, true);
});

test("returning from a historical snapshot detail restores its read-only state and exit control", async () => {
  const snapshot = {
    version: 1, query: "personas", filters: [], sort: "relevance", ranking_version: "v1",
    executed_at: "2026-09-22T10:00:00Z", note_ids: ["old"], total: 4, truncated: true,
  };
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail(payload.note_id, "Histórica");
      if (operation === "backlinks") return {items: []};
      if (payload.mode === "snapshot") return page({mode: "snapshot", items: [pageItem("old", "Histórica")], total: 4});
      return page();
    },
  });
  mounted.document.emit("odyssey:open-note-snapshot", {detail: snapshot});
  await flush();
  clickFirstNote(mounted);
  await flush();
  mounted.elements.detail.querySelector("button").click();
  await flush();

  assert.equal(mounted.elements.status.textContent.includes("Resultado histórico · 1 de 4 notas"), true);
  assert.equal(mounted.elements.status.querySelector(".notes-rerun"), null);
  assert.equal(mounted.elements.status.querySelector(".notes-show-all").textContent, "");
  assert.equal(mounted.elements.filters.disabled, true);
  assert.equal(mounted.elements.sort.disabled, true);
});

test("returning from a normal note detail restores list status without reloading", async () => {
  let feedQueries = 0;
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (operation === "query" && payload.mode === "feed") {
        feedQueries += 1;
        return page({items: [pageItem("a", "Resultado A")], total: 1});
      }
      if (operation === "detail") return detail(payload.note_id, "Resultado A");
      if (operation === "backlinks") return {items: []};
      return page();
    },
  });
  const initialQueries = feedQueries;
  mounted.controller.state.query = "A";
  mounted.controller.state.filters = [{field: "type", op: "eq", value: "person"}];
  clickFirstNote(mounted);
  await flush();
  mounted.elements.detail.querySelector("button").click();
  await flush();

  assert.equal(mounted.elements.status.textContent, "1 notas1 almas");
  assert.equal(mounted.elements.status.children[1]["aria-label"], "Almas en la memoria: 1");
  assert.equal(mounted.controller.state.query, "A");
  assert.deepEqual(mounted.controller.state.filters, [{field: "type", op: "eq", value: "person"}]);
  assert.equal(feedQueries, initialQueries);
  assert.equal(mounted.elements.list.textContent.includes("Resultado A"), true);
});

test("Notes submit keeps search in the local query contract", async () => {
  const operations = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      operations.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      return page();
    },
  });
  mounted.elements.search.value = "Hijos de Lara";
  mounted.elements.searchForm.emit("submit");
  await flush();
  assert.equal(operations.some(({operation}) => operation === "intelligent"), false);
  assert.equal(operations.some(({operation, payload}) => operation === "query" && payload.mode === "local" && payload.query === "Hijos de Lara"), true);
});

test("Calendar Day inline links hand navigation to Calendar instead of opening managed Notes", async () => {
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail(payload.note_id, "Marta", null, [{
        kind: "heading", segments: [
          {text: "Added "},
          {text: "01-10-2026", target_id: "date:2026-10-01", target_type: "calendar_day"},
        ],
      }]);
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, items: [], total: 0, next_cursor: null};
      return page({items: [pageItem("marta", "Marta")]});
    },
  });
  clickFirstNote(mounted);
  await flush();
  const dateLink = mounted.elements.detail.querySelector(".note-fact-heading")?.querySelector("a");
  assert.equal(dateLink.textContent, "1");
  assert.match(mounted.elements.detail.querySelector(".note-month-heading").textContent, /octubre.*2026/);
  dateLink.click();
  assert.equal(mounted.document.events.at(-1).type, "odyssey:open-calendar-day");
  assert.deepEqual(mounted.document.events.at(-1).detail, {date: "2026-10-01"});
});

test("dated note facts and incoming backlinks share one timeline and keep fact deletion available", async () => {
  const operations = [];
  const openedNotes = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      operations.push(operation);
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") {
        openedNotes.push(payload.note_id);
        return detail(payload.note_id, "Marta", {revision: 2, source_hash: "a".repeat(64)}, [
          {kind: "heading", segments: [{text: "Added 01-10-2026"}]},
          {kind: "list_item", deletable: true, fact_locator: "r1:0", segments: [{text: "Hecho local"}]},
          {kind: "heading", segments: [{text: "Added 30-09-2026"}]},
          {kind: "list_item", segments: [{text: "Hecho anterior"}]},
        ]);
      }
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, total: 2, items: [{
        source: {id: "date-source", name: "2026-10-01", type: "calendar_day"}, occurrences: 1,
        snippets: [{heading: [{text: "Added 01-10-2026"}], block: {segments: [{text: "Hecho entrante"}]}}],
      }, {
        source: {id: "property-source", name: "Ana", type: "person"}, occurrences: 2,
        property_links: ["ciudad", "proyecto"], snippets: [],
      }, {
        source: {id: "property-source", name: "Ana", type: "person"}, occurrences: 1,
        property_links: ["ciudad"], snippets: [],
      }]};
      return page({items: [pageItem("marta", "Marta")]});
    },
  });
  clickFirstNote(mounted);
  await flush();
  const group = mounted.elements.detail.querySelector(".note-fact-group");
  assert.equal(group.dataset.date, "2026-10-01");
  assert.equal(group.querySelector(".note-fact-list").children.length, 2);
  assert.deepEqual(mounted.elements.detail.querySelectorAll(".note-fact-group").map((section) => section.dataset.date), [
    "2026-10-01", "2026-09-30",
  ]);
  assert.equal(mounted.elements.detail.querySelector(".note-backlinks"), null);
  const incoming = group.querySelector(".note-fact-incoming");
  assert.equal(incoming.querySelector(".note-fact-content").textContent, "Hecho entrante");
  assert.match(incoming.className, /type-calendar_day/);
  assert.equal(mounted.elements.detail.querySelector(".note-fact-delete"), null);
  const origin = incoming.querySelector(".note-fact-origin");
  assert.match(origin.children[0].className, /reference-chip-icon/);
  assert.equal(origin.querySelector("svg").children[0].d, "M5 5h14v14H5z");
  assert.match(origin.textContent, /2026|oct|10/iu);
  origin.click();
  await flush();
  assert.equal(openedNotes.at(-1), "date-source");
  mounted.elements.detail.querySelector(".note-edit-toggle").click();
  assert.equal(mounted.elements.detail.querySelector(".note-fact-delete")["aria-label"], "Eliminar esta información");
  assert.equal(operations.includes("backlinks"), true);
  const referencedBy = mounted.elements.detail.querySelector(".note-referenced-by");
  assert.equal(referencedBy.hidden, false);
  assert.equal(referencedBy.querySelector(".note-referenced-by-title").textContent, "Referenciada por");
  assert.equal(referencedBy.querySelectorAll(".note-property-incoming").length, 1);
  assert.equal(mounted.elements.detail.querySelector(".note-body").querySelectorAll(".note-property-incoming").length, 0);
  const incomingProperty = referencedBy.querySelector(".note-property-incoming");
  assert.match(incomingProperty.querySelector(".note-property-via").textContent, /ciudad.*proyecto/iu);
  assert.doesNotMatch(incomingProperty.textContent, /Marta/u);
  const propertyOrigin = incomingProperty.querySelector(".note-property-origin");
  assert.match(propertyOrigin.textContent, /Ana/u);
  propertyOrigin.click();
  await flush();
  assert.equal(openedNotes.at(-1), "property-source");
});

test("backlink marker dates remain registration dates and property labels react to language changes", async () => {
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return {
        types: [{id: "person", name: "Persona"}],
        fields: [{id: "birth_date", value_type: "date", operators: ["eq"], applies_to: ["person"]}],
      };
      if (operation === "detail") {
        const value = detail(payload.note_id, "Marta", {revision: 2, source_hash: "b".repeat(64)});
        value.note.properties = {birth_date: "1995-11-17"};
        value.editable_properties = [{id: "birth_date", value_type: "date"}];
        return value;
      }
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, total: 1, items: [{
        source: {id: "date-source", name: "1956-08-23", type: "calendar_day"}, occurrences: 3,
        snippets: [
          {recorded_date: "2026-12-07", block: {kind: "list_item", segments: [{text: "Nació este día"}]}},
          {recorded_date: "2026-12-08", block: {kind: "list_item", segments: [{text: "Otro hecho registrado después"}]}},
          {block: {kind: "list_item", segments: [{text: "Hecho antiguo sin fecha acreditada"}]}},
        ],
        snippets_truncated: false,
      }]};
      return page({items: [pageItem("marta", "Marta")]});
    },
  });
  clickFirstNote(mounted);
  await flush();
  const propertyTerms = () => mounted.elements.detail.querySelectorAll("dt").map((term) => term.textContent);
  const recordedGroup = () => mounted.elements.detail.querySelectorAll(".note-fact-group").find((group) => group.dataset.date === "2026-12-07");
  assert.equal(propertyTerms().includes("Fecha de nacimiento"), true);
  assert.equal(recordedGroup()?.textContent.includes("Nació este día"), true);
  assert.equal(mounted.elements.detail.querySelectorAll(".note-fact-group").some((group) => group.dataset.date === "2026-12-08" && group.textContent.includes("Otro hecho registrado después")), true);
  assert.equal(mounted.elements.detail.querySelectorAll(".note-fact-group").some((group) => group.dataset.date === "undated" && group.textContent.includes("sin fecha acreditada")), true);

  mounted.document.documentElement.lang = "fr";
  mounted.document.emit("odyssey:interface-language-change", {detail: {language: "fr"}});
  await flush();

  assert.equal(propertyTerms().includes("Date de naissance"), true);
  assert.equal(propertyTerms().some((term) => term.includes("birth_date")), false);
  assert.equal(mounted.elements.filterFields.textContent.includes("Date de naissance"), false);
  mounted.elements.list.querySelector(".notes-type-filter").click();
  assert.equal(mounted.elements.list.querySelector(".notes-type-filter-panel").textContent.includes("Date de naissance"), true);
  mounted.elements.detail.querySelector(".note-edit-toggle").click();
  assert.equal(mounted.elements.detail.querySelector(".note-metadata-editor").textContent.includes("Date de naissance"), true);
  assert.equal(recordedGroup()?.textContent.includes("Nació este día"), true);
  for (const [language, label] of [["ca", "Data de naixement"], ["en", "Birth date"], ["es", "Fecha de nacimiento"]]) {
    mounted.document.documentElement.lang = language;
    mounted.document.emit("odyssey:interface-language-change", {detail: {language}});
    await flush();
    assert.equal(propertyTerms().includes(label), true);
    assert.equal(propertyTerms().some((term) => term.includes("birth_date")), false);
  }
});

test("deleting a backlink source invalidates cached SELF backlinks and ignores an obsolete response", async () => {
  const calls = [];
  const deleted = new Set();
  let resolveSourceBacklinks;
  const mutation = {revision: 4, source_hash: "b".repeat(64)};
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return {types: [{id: "person", name: "Persona"}, {id: "calendar_day", name: "Día calendario"}], fields: []};
      if (operation === "detail") return payload.note_id === "self"
        ? detail("self", "Usuario")
        : detail("ana", "Ana", mutation);
      if (operation === "backlinks" && payload.note_id === "self") {
        const items = [{source: {id: "date:1995-11-17", name: "17 nov 1995", type: "calendar_day"}, occurrences: 1,
          snippets: [{block: {segments: [{text: "Hecho del día"}]}}], snippets_truncated: false}];
        if (!deleted.has("ana")) items.unshift({source: {id: "ana", name: "Ana", type: "person"}, occurrences: 1,
          snippets: [{block: {segments: [{text: "Hecho sobre Ana"}]}}], snippets_truncated: false});
        return {kind: "backlinks", target_id: "self", items, total: items.length, next_cursor: null};
      }
      if (operation === "backlinks" && payload.note_id === "ana") return new Promise((resolve) => { resolveSourceBacklinks = resolve; });
      if (operation === "delete_note") {
        deleted.add(payload.note_id);
        return {kind: "mutation", operation: "note_deleted", note_id: payload.note_id, history: {status: "COMMITTED"}};
      }
      if (operation === "query") {
        const items = deleted.has("ana") ? [] : [pageItem("ana", "Ana")];
        return page({items});
      }
      return page({items: []});
    },
  });

  mounted.document.emit("odyssey:open-note", {detail: {note_id: "self"}});
  await flush();
  assert.match(mounted.elements.detail.textContent, /Ana/);
  assert.match(mounted.elements.detail.textContent, /Hecho del día/);
  assert.deepEqual(mounted.controller.state.backlinks.get("self").items.map((item) => item.source.type), ["person", "calendar_day"]);

  mounted.elements.detail.querySelector(".note-fact-origin").click();
  await flush();
  enterEditMode(mounted);
  mounted.elements.detail.querySelector(".note-delete-button").click();
  await flush();
  assert.equal(deleted.has("ana"), true);
  assert.equal(mounted.controller.state.backlinks.size, 0);

  resolveSourceBacklinks({kind: "backlinks", target_id: "ana", items: [{source: {id: "self", name: "Usuario", type: "person"}, occurrences: 1,
    snippets: [{block: {segments: [{text: "obsolete"}]}}], snippets_truncated: false}], total: 1, next_cursor: null});
  await flush();
  assert.equal(mounted.controller.state.backlinks.has("ana"), false);

  mounted.document.emit("odyssey:open-note", {detail: {note_id: "self"}});
  await flush();
  assert.equal(calls.filter(({operation, payload}) => operation === "backlinks" && payload.note_id === "self").length, 2);
  assert.equal(mounted.elements.detail.textContent.includes("Ana"), false);
  assert.equal(mounted.elements.detail.textContent.includes("Hecho del día"), true);
  assert.deepEqual(mounted.controller.state.backlinks.get("self").items.map((item) => item.source.type), ["calendar_day"]);
});


test("editing only incoming group members changes their canonical source and preserves the viewed note", async () => {
  const calls = [];
  let members = ["grace", "bob"];
  const source = {...pageItem("source", "Usuario"), identity_role: "self"};
  const mutation = {revision: 9, source_hash: "d".repeat(64)};
  const mounted = await mountNotes({
    confirmImpl: () => true,
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail(payload.note_id, "Viewed person", {revision: 2, source_hash: "b".repeat(64)});
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, total: 1, next_cursor: null, items: [{
        source, mutation, occurrences: 1, snippets_truncated: false,
        snippets: [{recorded_date: "2026-12-09", block: {
          kind: "list_item", deletable: true, fact_locator: "incoming-1:0",
          segments: [{text: "Mi "}, {text: "padre", target_id: "viewed", target_type: "person"}, {text: " vio a sus amigos."}],
          reference_chips: members.map((id, reference_index) => ({reference_index, role: "collection_member", group_id: "r1:1",
            status: "confirmed", mention: "sus amigos", target_id: id, target_name: id, target_type: "person"})),
        }}],
      }]};
      if (operation === "update_fact_reference") {
        members = payload.target_ids;
        return {kind: "mutation", operation: "reference_updated", note_id: "source", history: {status: "COMMITTED"}};
      }
      if (operation === "query" && payload.query) return page({items: [pageItem("new", "New")]});
      return page({items: [pageItem("viewed", "Viewed person")]});
    },
  });
  clickFirstNote(mounted);
  await flush();
  assert.equal(mounted.elements.detail.querySelector(".note-reference-cross"), null);
  mounted.elements.detail.querySelector(".note-edit-toggle").click();
  await flush();
  let incoming = mounted.elements.detail.querySelector(".note-fact-incoming");
  assert.match(incoming.className, /type-person/);
  assert.match(incoming.className, /is-self/);
  assert.equal(incoming.querySelector(".note-fact-delete"), null);
  assert.equal(incoming.querySelectorAll(".note-reference-cross").length, 2);
  assert.ok(incoming.querySelector(".fact-group-members").querySelector(".note-reference-add"));
  assert.equal(incoming.querySelector(".note-inline-link").textContent, "padre");
  assert.equal(incoming.textContent.split("sus amigos").length, 2);
  const name = mounted.elements.detail.querySelectorAll("[data-metadata-field]").find(field => field.dataset.metadataField === "name");
  name.value = "Unsaved draft";
  incoming.querySelector(".note-reference-cross").click();
  await flush();
  const removal = calls.find(call => call.operation === "update_fact_reference");
  assert.equal(removal.payload.note_id, "source");
  assert.equal(removal.payload.fact_locator, "incoming-1:0");
  assert.deepEqual(removal.payload.target_ids, ["bob"]);
  assert.equal(removal.payload.expected_revision, 9);
  assert.equal(removal.payload.expected_source_hash, "d".repeat(64));
  assert.equal(calls.filter(call => call.operation === "detail").at(-1).payload.note_id, "viewed");
  assert.equal(mounted.elements.detail.querySelectorAll("[data-metadata-field]").find(field => field.dataset.metadataField === "name").value, "Unsaved draft");
  incoming = mounted.elements.detail.querySelector(".note-fact-incoming");
  assert.equal(incoming.querySelectorAll(".note-reference-cross").length, 1);
  incoming.querySelector(".note-reference-add").click();
  const dialog = mounted.document.body.querySelector(".note-reference-dialog");
  dialog.querySelector(".note-reference-search").value = "New";
  dialog.querySelector("form").emit("submit");
  await flush();
  dialog.querySelector(".note-reference-option").click();
  dialog.querySelector(".note-reference-save-group").click();
  await flush();
  const addition = calls.filter(call => call.operation === "update_fact_reference").at(-1);
  assert.equal(addition.payload.note_id, "source");
  assert.deepEqual(addition.payload.target_ids, ["bob", "new"]);
  assert.equal(addition.payload.reference_index, 0);
  assert.equal(mounted.elements.detail.querySelectorAll(".fact-group-member").length, 2);
});

for (const memberCount of [1, 2]) {
test(`pending group preserves its identity and saves ${memberCount} explicitly selected member(s)`, async () => {
  const calls = [];
  const mounted = await mountNotes({
    confirmImpl: () => true,
    requestNotes: async ({operation, payload}) => {
      calls.push({operation,payload});
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail(payload.note_id, "Ada", {revision: 2, source_hash: "b".repeat(64)}, [{
        kind: "list_item", deletable: true, fact_locator: "group:0", segments: [{text: "Vi a mis amigos."}],
        reference_chips: [{reference_index: 0, role: "collection_member", group_id: "r1:1", mention: "mis amigos", status: "pending"}],
      }]);
      if (operation === "backlinks") return {items: []};
      if (operation === "query" && payload.query) return page({items: [pageItem("a", "A"), pageItem("b", "B")]});
      if (operation === "update_fact_reference") return {kind: "mutation", operation: "reference_updated"};
      return page({items: [pageItem("ada","Ada")]});
    },
  });
  clickFirstNote(mounted);
  await flush();
  const label = mounted.elements.detail.querySelector(".fact-group-label");
  assert.equal(label.tagName, "button");
  assert.equal(label.textContent, "mis amigos");
  assert.equal(mounted.elements.detail.textContent.split("mis amigos").length, 2);
  label.click();
  const dialog = mounted.document.body.querySelector(".note-reference-dialog");
  dialog.querySelector(".note-reference-search").value = "a";
  dialog.querySelector("form").emit("submit");
  await flush();
  dialog.querySelector(".note-reference-option").click();
  await flush();
  assert.equal(calls.some(call => call.operation === "update_fact_reference"), false);
  assert.equal(dialog.open, true);
  assert.equal(dialog.querySelector(".note-reference-save-group").textContent, "Guardar grupo (1)");
  if (memberCount === 2) dialog.querySelectorAll(".note-reference-option")[1].click();
  assert.equal(calls.some(call => call.operation === "update_fact_reference"), false);
  dialog.querySelector(".note-reference-save-group").click();
  await flush();
  const payload = calls.find(call => call.operation === "update_fact_reference").payload;
  assert.equal(payload.target_id, null);
  assert.deepEqual(payload.target_ids, memberCount === 1 ? ["a"] : ["a", "b"]);
});
}

test("Hades per-type filters combine with global criteria without hiding or requerying other types", async () => {
  const calls = [];
  const mounted = await mountNotes({requestNotes: async ({operation, payload}) => {
    if (operation === "capabilities") return {
      types: [{id:"project", name:"Project"}, {id:"person",name:"Person"}, {id:"document",name:"Document"}],
      fields: [
        {id:"birth_date",value_type:"date",operators:["gte","lt"],applies_to:["person"]},
        {id:"relationship_to_user",value_type:"array[string]",operators:["contains"],applies_to:["person"]},
        {id:"language",value_type:"string",operators:["eq"],applies_to:["document"]},
      ],
    };
    calls.push(payload);
    const type = payload.filters.find(f=>f.field==="type").value;
    if (type==="project") return page({items:[],total:0});
    if (type==="document") return page({items:[{...pageItem("doc","Document A"),type:"document"}],total:1});
    const specific = payload.filters.some(f=>f.field==="relationship_to_user");
    return page({items:specific?[pageItem("child","Bruno")]:[pageItem("child","Bruno"),pageItem("parent","Juan")],total:specific?1:2});
  }});
  const group = id => mounted.elements.list.children.find(e=>e.dataset.type===id);
  assert.deepEqual(mounted.elements.list.children.map(e=>e.dataset.type),["project","person","document"]);
  assert.equal(group("project").querySelector(".notes-type-toggle")["aria-expanded"],"false");
  assert.equal(group("person").querySelector(".notes-type-toggle")["aria-expanded"],"true");
  assert.equal(group("person").querySelector(".notes-type-count").textContent,"2");
  group("person").querySelector(".notes-type-filter").click();
  let panel=group("person").querySelector(".notes-type-filter-panel");
  assert.ok(panel.querySelector("#filter-birth_date-from"));
  assert.equal(panel.querySelector("#filter-language"),null);
  panel.querySelector("#filter-relationship_to_user").value="hijo";
  panel.emit("submit");
  await flush(); await flush();
  assert.deepEqual(mounted.elements.list.children.map(e=>e.dataset.type),["project","person","document"]);
  assert.equal(group("person").querySelector(".notes-type-count").textContent,"1/2");
  assert.equal(group("person").textContent.includes("Juan"),false);
  assert.equal(group("document").textContent.includes("Document A"),true);
  assert.equal(calls.filter(p=>p.filters.some(f=>f.value==="document")).length,1);
  assert.equal(calls.filter(p=>p.filters.some(f=>f.value==="project")).length,1);
  assert.equal(mounted.controller.state.filters.length,0);
  assert.equal(mounted.elements.chips.children.length,0);
  assert.ok(group("person").querySelector(".notes-local-filter-chip"));
  group("document").querySelector(".notes-type-filter").click();
  panel=group("document").querySelector(".notes-type-filter-panel");
  assert.equal(panel.querySelector("#filter-relationship_to_user"),null);
  panel.querySelector("#filter-language").value="fr";
  panel.emit("submit");
  await flush(); await flush();
  assert.equal(group("person").querySelector(".notes-type-count").textContent,"1/2");
  assert.ok(group("document").querySelector(".notes-local-filter-chip"));
  mounted.elements.filters.click();
  assert.equal(mounted.elements.filterFields.querySelector("#filter-relationship_to_user"),null);
  mounted.elements.filterFields.querySelector("#filter-tags").value="work";
  mounted.elements.filterForm.emit("submit");
  await flush(); await flush();
  assert.equal(calls.filter(p=>p.filters.some(f=>f.value==="person")).at(-2).filters.some(f=>f.field==="tags"&&f.value==="work"),true);
  assert.equal(mounted.controller.state.typeFilters.get("person").length,1);
  group("person").querySelector(".notes-local-filter-chip").click();
  await flush(); await flush();
  assert.equal(group("person").querySelector(".notes-type-count").textContent,"2");
  assert.ok(group("document").querySelector(".notes-local-filter-chip"));
  assert.ok(mounted.elements.chips.querySelector(".notes-filter-chip"));
  mounted.elements.filterClear.click();
  await flush(); await flush();
  assert.equal(mounted.controller.state.filters.length,0);
  assert.equal(mounted.controller.state.typeFilters.get("document").length,1);
});

test("Hades opens canonical schema definitions independently of note expansion and filters", async () => {
  const types = [{id: "person", name: "Person", description: "Complete type description.", short_description: "Short type description.", properties: [
    {id: "birth_date", value_type: "date", description: "Complete birth date description.", short_description: "Birth date."},
    {id: "description", value_type: "string", description: "Full physical appearance description."},
  ]}, {id: "document", name: "Document", description: "A document.", properties: []}];
  const mounted = await mountNotes({requestNotes: async ({operation}) => operation === "capabilities" ? {types, fields: []} : page({items: [], total: 0})});
  const group = () => mounted.elements.list.children[0];
  assert.equal(group().querySelector(".notes-type-chevron")["aria-expanded"], "false");
  group().querySelector(".notes-type-toggle").click();
  const dialog = mounted.document.body.querySelector(".notes-definition-sheet");
  assert.equal(dialog.open, true);
  assert.match(dialog.textContent, /Short type description/);
  assert.match(dialog.textContent, /Complete type description/);
  assert.equal(dialog.querySelectorAll(".notes-definition-property").length, 2);
  assert.match(dialog.textContent, /Full physical appearance description/);
  assert.equal(group().querySelector(".notes-type-chevron")["aria-expanded"], "false");
  dialog.querySelector(".icon-action").click();
  assert.equal(dialog.open, false);
  group().querySelector(".notes-type-chevron").click();
  assert.equal(group().querySelector(".notes-type-chevron")["aria-expanded"], "true");
  assert.equal(mounted.elements.schemaInfo.disabled, false);
  mounted.elements.schemaInfo.click();
  const catalog = mounted.document.body.querySelector(".notes-definition-sheet");
  assert.equal(catalog.querySelectorAll(".notes-definition-catalog-entry").length, 2);
  catalog.querySelectorAll(".notes-definition-catalog-entry")[1].click();
  const documentDialog = mounted.document.body.querySelector(".notes-definition-sheet");
  assert.match(documentDialog.textContent, /No hay propiedades específicas/);
});


test("with its own section, the Forge holds the type catalog and Hades keeps plain note navigation", async () => {
  const types = [{id: "person", name: "Person", description: "Complete type description.", properties: [
    {id: "birth_date", value_type: "date", description: "Birth date."},
  ]}, {id: "reminder", name: "Reminder", managed_by: "reminders", description: "A reminder.", properties: []}];
  const calls = [];
  const forgeSurface = new FakeElement("section");
  const mounted = await mountNotes({options: {forgeSurface}, requestNotes: async ({operation, payload}) => {
    calls.push(operation);
    if (operation === "capabilities") return {types, fields: []};
    if (operation === "forge_load") return {draft_id: "d1", scope: payload.scope, document: {types: []}, history: []};
    return page({items: [], total: 0});
  }});
  const shown = [];
  mounted.document.addEventListener("odyssey:forge-surface", () => shown.push(true));
  assert.equal(mounted.elements.createType.hidden, true);
  assert.equal(mounted.elements.schemaInfo.hidden, true);
  // A Hades type header only expands or collapses its notes; no type dialog opens from Hades.
  const group = () => mounted.elements.list.children[0];
  group().querySelector(".notes-type-toggle").click();
  assert.equal(mounted.document.body.querySelector(".notes-definition-sheet"), null);
  await mounted.controller.showForge();
  assert.equal(shown.length, 1);
  assert.equal(forgeSurface.querySelectorAll(".notes-definition-catalog-entry").length, 2);
  // Edgar, 25/12/2026: one global «Hablar con Hefesto»; no new-type, guide, test-and-improve or resume entries.
  assert.equal(forgeSurface.querySelectorAll(".forge-type-card").length, 2);
  for (const gone of ["Nuevo tipo", "Describe lo que necesitas", "Probar y mejorar", "Continuar borrador"]) assert.ok(!forgeSurface.textContent.includes(gone), gone);
  const talk = () => forgeSurface.querySelectorAll(".forge-compact-action").filter((control) => control.textContent === "Hablar con Hefesto");
  assert.equal(talk().length, 1);
  const opened = [];
  mounted.document.addEventListener("odyssey:new-hefesto", () => opened.push(true));
  talk()[0].click(); talk()[0].click();
  assert.equal(opened.length, 2);
  assert.ok(!calls.includes("forge_load") && !calls.includes("forge_begin"), "the thread module starts each conversation");
  forgeSurface.querySelectorAll(".notes-definition-catalog-entry")[0].click();
  assert.equal(talk().length, 1, "the global entry stays on a type's page");
  assert.match(forgeSurface.textContent, /Complete type description/);
  assert.equal(forgeSurface.querySelectorAll(".notes-definition-property").length, 1);
  assert.ok(forgeSurface.querySelector(".forge-catalog-actions"), "an ordinary type offers its Forge actions");
  // Returning to the section keeps the type opened last; its back button shows the catalog.
  await mounted.controller.showForge();
  assert.match(forgeSurface.textContent, /Complete type description/);
  forgeSurface.querySelector(".icon-action").click();
  assert.equal(forgeSurface.querySelectorAll(".notes-definition-catalog-entry").length, 2);
  forgeSurface.querySelectorAll(".notes-definition-catalog-entry")[1].click();
  assert.equal(forgeSurface.querySelectorAll(".forge-pencil-small").length, 0, "an app-managed type stays read-only");
});

test("Hades keeps its type dialog open on a Forge transport failure and does not create a draft", async () => {
  const types=[{id:"person",name:"Person",description:"Type definition.",properties:[{id:"birth_date",value_type:"date",description:"Birth date."}]}];
  const calls=[];
  const mounted=await mountNotes({requestNotes:async ({operation,payload})=>{
    calls.push({operation,payload});
    if(operation==="capabilities") return {types,fields:[]};
    if(operation==="forge_load") throw new NotesRequestError("Transport error", "invalid notes request");
    return page({items:[],total:0});
  }});
  mounted.elements.list.children[0].querySelector(".notes-type-toggle").click();
  const dialog=mounted.document.body.querySelector(".notes-definition-sheet");
  dialog.querySelector(".forge-pencil-small").click();
  await flush(); await flush();
  assert.equal(dialog.open,true);
  assert.match(dialog.querySelector(".forge-open-status").textContent,/No se ha podido abrir La Forja/);
  assert.deepEqual(calls.filter(item=>item.operation.startsWith("forge_")),[{operation:"forge_load",payload:{scope:{kind:"edit_property",type_id:"person",property_id:"birth_date"}}}]);
});

test("Atenea Forge handoff validates scope against active Notes schema and falls back to catalog", async () => {
  const calls=[];
  const types=[
    {id:"person",name:"Person",description:"Type definition.",properties:[{id:"birth_date",value_type:"date",description:"Birth date."}]},
    {id:"calendar_day",name:"Calendar day",description:"Managed type.",managed_by:"calendar",properties:[]},
  ];
  const mounted=await mountNotes({requestNotes:async ({operation,payload})=>{
    calls.push({operation,payload});
    if(operation==="capabilities") return {types,fields:[]};
    if(operation==="forge_load") throw new NotesRequestError("Transport error", "invalid notes request");
    return page({items:[],total:0});
  }});
  await mounted.controller.openForgeFromGuide({kind:"edit_type",type_id:"calendar_day"});
  assert.ok(mounted.document.body.querySelector(".notes-definition-sheet"));
  assert.deepEqual(calls.filter(item=>item.operation.startsWith("forge_")),[]);
  await mounted.controller.openForgeFromGuide({kind:"edit_property",type_id:"person",property_id:"missing"});
  assert.ok(mounted.document.body.querySelector(".notes-definition-sheet"));
  assert.deepEqual(calls.filter(item=>item.operation.startsWith("forge_")),[]);
  await mounted.controller.openForgeFromGuide({kind:"edit_property",type_id:"person",property_id:"birth_date"});
  assert.deepEqual(calls.filter(item=>item.operation.startsWith("forge_")),[
    {operation:"forge_load",payload:{scope:{kind:"edit_property",type_id:"person",property_id:"birth_date"}}},
  ]);
  assert.equal(calls.some(item=>["forge_begin","forge_update","forge_approve","forge_publish"].includes(item.operation)),false);
});

test("Forge date format labels follow value_type over a stale format hint", () => {
  for (const [language, expected] of [["es", "Fecha"], ["ca", "Data"], ["fr", "Date"], ["en", "Date"]]) {
    document.documentElement.lang = language;
    assert.equal(globalThis.__odysseyTestHumanFormat({value_type:"date",constraints:{format:"string"}}), expected);
  }
  document.documentElement.lang = "es";
  assert.equal(globalThis.__odysseyTestHumanFormat({value_type:"string",constraints:{format:"date-time"}}), "Fecha y hora");
});

test("Forge preview preserves a newly proposed date format absent from active capability combinations", async () => {
  const previousWindow = globalThis.window, previousHistory = globalThis.history;
  globalThis.window = {addEventListener() {}, removeEventListener() {}};
  globalThis.history = {pushState() {}};
  const types = [{id:"person",name:"Person",description:"Person.",properties:[{id:"city",value_type:"string",description:"City."}]}];
  const newProperty = {id:"data_naixement",value_type:"date",constraints:{format:"date"},required:false,filterable:true,description:"Data civil de naixement.",presentation:{names:{ca:"Data de naixement"}}};
  const draft = {draft_id:"forge-test-date",revision:2,scope:{kind:"create_property",type_id:"person",_created_property_id:"data_naixement"},document:{types:[{...types[0],properties:[...types[0].properties,newProperty]}]},history:[]};
  const calls = [];
  try {
    const mounted = await mountNotes({requestNotes:async ({operation,payload})=>{
      calls.push({operation,payload});
      if(operation==="capabilities") return {types,fields:[]};
      if(operation==="forge_load") return structuredClone(draft);
      return page({items:[],total:0});
    }});
    mounted.document.documentElement.lang="ca";
    await mounted.controller.openForgeFromGuide({kind:"create_property",type_id:"person"});
    const editor=mounted.document.body.querySelector(".forge-page");
    assert.ok(editor);
    const select=editor.querySelector("select");
    assert.ok(select);
    assert.deepEqual(JSON.parse(select.value),{value_type:"date",constraints:{format:"date"}});
    const preview=editor.querySelectorAll(".forge-preview-property").find(row=>row.textContent.includes("Data de naixement"));
    assert.ok(preview);
    assert.equal(preview.querySelector(".forge-format-label").textContent," (Data)");
    assert.equal(mounted.controller.state.forgeDraft.document.types[0].properties[1].value_type,"date");
    assert.equal(calls.some(({operation})=>["forge_update","forge_approve","forge_publish"].includes(operation)),false);
  } finally { globalThis.window=previousWindow; globalThis.history=previousHistory; }
});

test("Hades loads the first page of every type group with one batched Notes request", async () => {
  const operations = [];
  globalThis.__odysseyTestNotesBatchCalls?.splice(0);
  await mountNotes({
    requestNotes: async ({operation, payload}) => {
      operations.push(operation);
      if (operation === "capabilities") return {types: [
        {id: "person", name: "Persona"}, {id: "project", name: "Proyecto"}, {id: "day", name: "Día"},
      ], fields: []};
      return page({items: [], total: 0});
    },
  });
  assert.deepEqual(globalThis.__odysseyTestNotesBatchCalls, [3]);
  assert.equal(operations.filter((operation) => operation === "query").length, 3);
});

test("property backlinks follow pages up to a bound and announce the remainder", async () => {
  const requests = [];
  const source = (n) => ({source: {id: `task-${n}`, name: `Tarea ${n}`, type: "task"}, occurrences: 1, snippets: [], property_links: ["project"]});
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return detail(payload.note_id, "Proyecto Faro");
      if (operation === "backlinks") {
        requests.push(payload);
        const index = payload.cursor ? Number(payload.cursor) : 0;
        return {kind: "backlinks", target_id: payload.note_id, total: 7, next_cursor: String(index + 1),
          items: [source(index)]};
      }
      return page({items: [pageItem("faro", "Proyecto Faro")]});
    },
  });
  clickFirstNote(mounted);
  for (let i = 0; i < 6; i += 1) await flush();
  assert.deepEqual(requests.map((item) => [item.page_size, item.cursor ?? null]), [[40, null], [40, "1"], [40, "2"], [40, "3"], [40, "4"]]);
  const entries = mounted.elements.detail.querySelector(".note-referenced-by").querySelectorAll(".note-property-incoming");
  assert.equal(entries.length, 5);
  assert.match(mounted.elements.detail.querySelector(".note-body").querySelector(".note-fact-more").textContent, /5.*7/u);
});

test("note reference editor pages candidates by target type on demand and searches without the full list", async () => {
  const queries = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return {
        ...detail(payload.note_id, "Calella", {revision: 1, source_hash: "e".repeat(64)}),
        note: {...detail(payload.note_id, "Calella").note, properties: {contained_in: "maresme"}},
        editable_properties: [{id: "contained_in", value_type: "note", required: false, target_types: ["location"], hierarchy: true,
          reference_options: [{id: "maresme", name: "Maresme", type: "location"}]}],
      };
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, items: [], total: 0};
      if (operation === "query" && payload.filters.some((filter) => filter.op === "in")) {
        queries.push(payload);
        if (payload.query) return page({items: [pageItem("catalunya", "Catalunya")]});
        const first = !payload.cursor;
        return {...page({items: first
          ? [pageItem("calella", "Calella"), pageItem("maresme", "Maresme")]
          : [pageItem("catalunya", "Catalunya")]}), next_cursor: first ? "c1" : null};
      }
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "calella"}});
  await flush();
  mounted.elements.detail.querySelector(".note-edit-toggle").click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.deepEqual(queries.map((item) => [item.mode, item.filters, item.page_size, item.cursor ?? null]), [
    ["feed", [{field: "type", op: "in", value: ["location"]}], 40, null],
    ["feed", [{field: "type", op: "in", value: ["location"]}], 40, "c1"],
  ]);
  const select = mounted.elements.detail.querySelector(".note-reference-picker").querySelector("select");
  assert.deepEqual(select.children.map((option) => option.value), ["", "catalunya", "maresme"], "the note itself is not offered for a hierarchy");
  assert.equal(select.value, "maresme");
  const search = mounted.elements.detail.querySelector(".note-reference-search");
  search.value = "Catal";
  search.emit("input");
  await new Promise((resolve) => setTimeout(resolve, 300));
  await flush();
  assert.deepEqual([queries.at(-1).mode, queries.at(-1).query], ["local", "Catal"]);
  assert.deepEqual(select.children.map((option) => option.value), ["", "maresme", "catalunya"], "the current value stays selectable");
  assert.equal(select.value, "maresme");
});

test("facets show only active roles, keep inactive values and toggle in the editor without a second note", async () => {
  const calls = [];
  const facetCapabilities = {types: [{id: "person", name: "Persona", properties: [],
    facets: [{id: "client", name: "Client", description: "Buys from the user."}, {id: "supplier", name: "Supplier", description: "Sells to the user."}]}], fields: []};
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return facetCapabilities;
      if (operation === "detail") return {
        ...detail(payload.note_id, "Ada", {revision: 1, source_hash: "f".repeat(64)}),
        note: {...detail(payload.note_id, "Ada").note, properties: {facets: ["client"], client_since: "2024", supplier_terms: "30 days"}},
        editable_properties: [
          {id: "client_since", value_type: "string", required: false, enum: [], facet: "client"},
          {id: "supplier_terms", value_type: "string", required: false, enum: [], facet: "supplier"},
        ],
      };
      if (operation === "edit_metadata") return {kind: "mutation", operation: "metadata_updated", note_id: "ada"};
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, items: [], total: 0};
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "ada"}});
  await flush();
  const view = mounted.elements.detail;
  assert.match(view.querySelector(".note-facets").textContent, /Client/);
  assert.equal(view.textContent.includes("30 days"), false, "an inactive facet's value is not shown as current");
  assert.match(view.querySelector(".note-facet-kept").textContent, /1/);

  view.querySelector(".note-edit-toggle").click();
  await flush();
  const form = view.querySelector(".note-metadata-editor");
  const supplierRows = form.querySelectorAll('[data-facet="supplier"]');
  assert.ok(supplierRows.length > 0 && supplierRows.every((row) => row.hidden));
  const toggle = form.querySelectorAll("[data-facet-toggle]").find((box) => box.dataset.facetToggle === "supplier");
  toggle.checked = true;
  toggle.emit("change");
  assert.ok(form.querySelectorAll('[data-facet="supplier"]').every((row) => !row.hidden));
  form.emit("submit");
  await flush();
  const edit = calls.find((call) => call.operation === "edit_metadata");
  assert.deepEqual(edit.payload.changes, {facets: ["client", "supplier"]});
});

// Regression (DEV 20/12, user captures; tests/regression/README.md): a location showed only its
// direct parent and direct backlinks. Expected for any hierarchy property: navigable ancestors,
// direct children under "Contains", indirect descendants apart and grouped by level.
test("regression: hierarchy shows every ancestor, direct children and indirect descendants apart", async () => {
  const requests = [];
  const loc = (id, name) => ({id, name, type: "location", properties: {}, created_at: "2026-12-20", updated_at: "2026-12-20", tags: []});
  const caps = {types: [{id: "location", name: "Lugar", properties: [
    {id: "contained_in", value_type: "note", constraints: {target_types: ["location"], hierarchy: true}},
  ]}, {id: "person", name: "Persona", properties: [{id: "lives_in", value_type: "note", constraints: {target_types: ["location"]}}]}], fields: []};
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      requests.push({operation, payload});
      if (operation === "capabilities") return caps;
      if (operation === "detail") {
        const value = detail(payload.note_id, "Comarca X");
        value.note = {...loc(payload.note_id, "Comarca X"), properties: {contained_in: "region-x"}};
        return value;
      }
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, total: 2, next_cursor: null, items: [
        {source: loc("pueblo-x", "Pueblo X"), occurrences: 0, snippets: [], property_links: ["contained_in"]},
        {source: {id: "ana", name: "Ana", type: "person"}, occurrences: 0, snippets: [], property_links: ["lives_in"]},
      ]};
      if (operation === "hierarchy" && payload.direction === "ancestors") return {kind: "hierarchy", note_id: payload.note_id,
        direction: "ancestors", total: 3, next_cursor: null, depth_counts: {1: 1, 2: 1, 3: 1}, cycle_detected: false, items: [
          {note: loc("region-x", "Región X"), depth: 1, field: "contained_in"},
          {note: loc("espana", "España"), depth: 2, field: "contained_in"},
          {note: loc("europa", "Europa"), depth: 3, field: "contained_in"},
        ]};
      if (operation === "hierarchy") return {kind: "hierarchy", note_id: payload.note_id, direction: "descendants", total: 3,
        next_cursor: null, depth_counts: {1: 1, 2: 2}, cycle_detected: false, items: [
          {note: loc("pueblo-x", "Pueblo X"), depth: 1, field: "contained_in"},
          {note: loc("barrio-x", "Barrio X"), depth: 2, field: "contained_in"},
          {note: loc("barrio-y", "Barrio Y"), depth: 2, field: "contained_in"},
        ]};
      return page({items: [{...pageItem("comarca-x", "Comarca X"), type: "location"}]});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "comarca-x"}});
  await flush();
  await flush();
  const path = mounted.elements.detail.querySelector(".note-hierarchy-path");
  assert.equal(path.hidden, false);
  assert.equal(path.querySelectorAll(".note-hierarchy-ancestor").length, 3, "every ancestor is navigable");
  assert.match(path.textContent, /Europa.*España.*Región X.*Comarca X/su, "root first, current note last");
  const section = mounted.elements.detail.querySelector(".note-referenced-by");
  const contains = section.querySelector(".note-contains-list");
  assert.equal(contains.children.length, 1);
  assert.match(contains.textContent, /Pueblo X/);
  const entries = section.querySelectorAll(".note-property-incoming");
  const ordinary = entries.filter(entry => !entry.className.includes("note-contained") && !entry.className.includes("note-descendant"));
  assert.deepEqual(ordinary.map(entry => entry.dataset.sourceId).filter(id => !["barrio-x", "barrio-y"].includes(id)), ["ana"]);
  assert.equal(entries.filter(entry => entry.dataset.sourceId === "pueblo-x").length, 1, "a child is listed once");
  const indirect = section.querySelector(".note-hierarchy-indirect");
  assert.match(indirect.textContent, /Descendientes indirectos · 2/);
  assert.match(indirect.textContent, /Barrio X/);
  assert.equal(indirect.textContent.includes("Pueblo X"), false, "direct children are not repeated as indirect");
  assert.equal(requests.filter(item => item.operation === "hierarchy").length, 2);
});

test("regression: hierarchy-derived text shows the chain level as a link, not repeated text", async () => {
  const derived = (id, name, matches_stored) => ({id, name, type: "location", matches_stored});
  const opened = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return {types: [{id: "location", name: "Lugar", properties: []}], fields: []};
      if (operation === "detail") {
        opened.push(payload.note_id);
        const value = detail(payload.note_id, "Barrio X");
        value.note = {...value.note, type: "location", properties: {country: "españa", region: "Otra Región"}};
        value.editable_properties = [
          {id: "country", value_type: "string", required: false, enum: [], derived: derived("espana", "España", true)},
          {id: "region", value_type: "string", required: false, enum: [], derived: derived("region-x", "Región X", false)},
          {id: "municipality", value_type: "string", required: false, enum: [], derived: derived("pueblo-x", "Pueblo X", null)},
        ];
        return value;
      }
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, total: 0, next_cursor: null, items: []};
      return page({items: [{...pageItem("barrio-x", "Barrio X"), type: "location"}]});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "barrio-x"}});
  await flush();
  await flush();
  const rows = mounted.elements.detail.querySelectorAll(".note-property-derived");
  assert.equal(rows.length, 3, "stored and chain-only levels are both shown");
  const [country, region, municipality] = rows;
  assert.equal(country.textContent.includes("españa"), false, "agreeing text is not repeated");
  assert.match(country.textContent, /España/);
  assert.match(region.textContent, /Otra Región.*la jerarquía indica.*Región X/su, "a disagreeing text stays visible");
  assert.match(municipality.textContent, /Pueblo X.*según la jerarquía/su, "a level the note does not store comes from the chain");
  country.querySelectorAll(".reference-chip")[0].click();
  await flush();
  assert.equal(opened.at(-1), "espana", "the level is navigable");
});

test("subtasks under «Contains» show done checkboxes and progress; reopening never touches the parent", async () => {
  const calls = [];
  const task = (id, name, status) => ({id, name, type: "task", properties: {status, ...(status === "completed" ? {completed_at: "2026-12-20T10:00:00+01:00"} : {})},
    created_at: "2026-12-20", updated_at: "2026-12-20", tags: []});
  const completion = {status: "status", done: "completed", reopen: "pending", open: ["pending", "in_progress", "in_review", "blocked"], completed_at: "completed_at"};
  const caps = {types: [{id: "task", name: "Tarea", completion, properties: [
    {id: "parent_task", value_type: "note", constraints: {target_types: ["task"], hierarchy: true}},
  ]}], fields: []};
  globalThis.crypto ??= {getRandomValues: (bytes) => bytes};
  const mounted = await mountNotes({requestNotes: async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "capabilities") return caps;
    if (operation === "detail") {
      const value = detail(payload.note_id, "Organizar viaje");
      value.note = {...task(payload.note_id, "Organizar viaje", "in_progress")};
      value.mutation = {revision: 3, source_hash: "c".repeat(64)};
      // Core's «Contains» count: billetes done, hotel open, seguro cancelled (left out).
      value.contains_progress = {mode: "relations", state: "ok", value: 50, basis: {counted: 2, done: 1}};
      return value;
    }
    if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, total: 3, next_cursor: null, items: [
      {source: task("billetes", "Comprar billetes", "completed"), occurrences: 0, snippets: [], property_links: ["parent_task"], mutation: {revision: 2, source_hash: "d".repeat(64)}},
      {source: task("hotel", "Reservar hotel", "pending"), occurrences: 0, snippets: [], property_links: ["parent_task"], mutation: {revision: 1, source_hash: "e".repeat(64)}},
      {source: task("seguro", "Contratar seguro", "cancelled"), occurrences: 0, snippets: [], property_links: ["parent_task"], mutation: {revision: 1, source_hash: "f".repeat(64)}},
    ]};
    if (operation === "hierarchy") return {kind: "hierarchy", note_id: payload.note_id, direction: payload.direction, total: 0, next_cursor: null, depth_counts: {}, cycle_detected: false, items: []};
    if (operation === "edit_metadata") return {kind: "mutation", operation: "metadata_updated", note_id: payload.note_id, history: {status: "committed"}};
    return page({items: [{...pageItem("viaje", "Organizar viaje"), type: "task"}]});
  }});
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "viaje"}});
  await flush(); await flush();
  const headerBox = mounted.elements.detail.querySelector(".note-completion");
  assert.equal(headerBox.checked, false, "the parent is in progress");
  const section = mounted.elements.detail.querySelector(".note-referenced-by");
  const boxes = section.querySelector(".note-contains-list").querySelectorAll(".note-completion");
  assert.deepEqual(boxes.map((box) => [box.checked, box.disabled]), [[true, false], [false, false], [false, true]], "cancelled is shown, not toggled");
  assert.match(section.querySelector(".note-contains-title").textContent, /· 1\/2/);
  const counter = section.querySelector(".note-contains-title").querySelector(".progress-meter");
  assert.ok(counter, "the counter is the shared progress component");
  assert.equal(counter["aria-label"], "1 de 2 completadas");
  boxes[0].checked = false; boxes[0].emit("change");
  await flush(); await flush();
  const edits = calls.filter((call) => call.operation === "edit_metadata");
  assert.equal(edits.length, 1);
  assert.deepEqual(edits[0].payload.changes, {status: "pending", completed_at: null});
  assert.equal(edits[0].payload.note_id, "billetes");
  assert.equal(edits[0].payload.expected_revision, 2);
  boxes[1].checked = true; boxes[1].emit("change");
  await flush(); await flush();
  const done = calls.filter((call) => call.operation === "edit_metadata")[1].payload;
  assert.equal(done.note_id, "hotel");
  assert.equal(done.changes.status, "completed");
  assert.ok(calls.filter((call) => call.operation === "edit_metadata").every((call) => call.payload.note_id !== "viaje"), "the parent is never changed automatically");
});
test("a note's + opens a local composer: nothing is sent until Send, and Cancel has no effect", async () => {
  const {mounted, calls} = await mountMutationNote({confirmImpl: () => true});
  const before = calls.length;
  const toggle = mounted.elements.detail.querySelector(".note-add-fact-toggle");
  assert.ok(toggle, "the + is in the note header");
  assert.equal(toggle["aria-label"], "Añadir información a Ada");
  toggle.click();
  let composer = mounted.elements.detail.querySelector(".note-fact-composer");
  assert.ok(composer);
  composer.querySelector(".note-fact-cancel").click();
  assert.equal(mounted.elements.detail.querySelector(".note-fact-composer"), null);
  assert.equal(calls.length, before, "cancel makes no call");
  assert.equal(mounted.document.events.filter((event) => event.type === "odyssey:add-fact-from-note").length, 0);

  mounted.elements.detail.querySelector(".note-add-fact-toggle").click();
  composer = mounted.elements.detail.querySelector(".note-fact-composer");
  const field = composer.querySelector("textarea");
  field.value = "   ";
  composer.emit("submit");
  assert.equal(mounted.document.events.filter((event) => event.type === "odyssey:add-fact-from-note").length, 0, "empty text is not sent");
  field.value = "Es matemática.";
  field.emit("input");
  composer.emit("submit");
  const sent = mounted.document.events.filter((event) => event.type === "odyssey:add-fact-from-note");
  assert.equal(sent.length, 1);
  assert.equal(sent[0].detail.note.note_id, "ada");
  assert.equal(sent[0].detail.text, "Es matemática.");
  assert.equal(calls.length, before, "the notes surface itself sends nothing; the chat opens the thread");
  assert.equal(mounted.elements.detail.querySelector(".note-fact-composer"), null);
});

test("the notes transport carries a personal agent's thread, turn and proposal answer, and rejects malformed ones", async () => {
  const send = (value) => requestNotes({operation: value.kind, payload: {agent_id: "pa-1"},
    fetchImpl: async () => ({ok: true, json: async () => value})});
  const journal = {revision: 1, proposals: [], actions: []};
  assert.equal((await send({kind: "agent_chat_begin", conversation_id: "agent-pa-1", agent: {agent_id: "pa-1"}, turns: [], journal})).agent.agent_id, "pa-1");
  assert.equal((await send({kind: "agent_chat_turn", conversation_id: "agent-pa-1", turn: {answer: "Claro."}, journal})).turn.answer, "Claro.");
  assert.equal((await send({kind: "agent_chat_decide", conversation_id: "agent-pa-1", proposal: {status: "accepted"}, journal})).proposal.status, "accepted");
  await assert.rejects(send({kind: "agent_chat_turn", conversation_id: "agent-pa-1", journal}), NotesRequestError);
  await assert.rejects(send({kind: "agent_chat_begin", conversation_id: "agent-pa-1", journal}), NotesRequestError);
  await assert.rejects(requestNotes({operation: "agent_chat_run", payload: {}, fetchImpl: async () => { throw new Error("never sent"); }}), NotesRequestError);
});

test("scrolling the grouped catalogue never grows the groups; only a type's own arrow shows more", async () => {
  const calls = [];
  const typed = (type) => calls.filter((call) => call.operation === "query" && call.payload.filters.some((filter) => filter.value === type));
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return {types: [
        {id: "person", name: "Persona"}, {id: "location", name: "Localización"}, {id: "project", name: "Proyecto"},
      ], fields: []};
      const type = payload.filters.find((filter) => filter.field === "type")?.value ?? payload.filters.find((filter) => ["person", "location", "project"].includes(filter.value))?.value;
      const items = Array.from({length: 8}, (_, index) => ({...pageItem(`${type}-${index}`, `${type} ${index}`), type}));
      return {...page({items, total: type === "person" ? 45 : 12}), next_cursor: `${type}-next`};
    },
  });
  const counts = () => [...mounted.elements.list.children].map((group) => group.querySelectorAll(".note-chip").length);
  const before = counts();
  assert.deepEqual(before, [8, 8, 8]);
  const queriesBefore = calls.length;
  const list = mounted.elements.list;
  list.scrollHeight = 2000; list.clientHeight = 800; list.scrollTop = 1200; // at the end of the list
  for (let index = 0; index < 3; index += 1) { list.emit?.("scroll") ?? list.dispatch?.("scroll"); await flush(); }
  assert.equal(calls.length, queriesBefore, "scrolling must not request more notes for any group");
  assert.deepEqual(counts(), before);
  const locationMore = list.children[1].querySelector(".notes-group-more");
  locationMore.click();
  await flush();
  assert.equal(typed("location").at(-1).payload.cursor, "location-next");
  assert.equal(typed("person").filter((call) => call.payload.cursor).length, 0);
  assert.equal(typed("project").filter((call) => call.payload.cursor).length, 0);
  assert.deepEqual(counts(), [8, 16, 8]);
});

test("«Referenced by» groups origins by their NoteSchema type, closed, says a shared relation once and opens one group at a time", async () => {
  // Edgar, 25/12/2026: a person referenced by many tasks and reminders filled half the screen.
  const openedNotes = [];
  const task = (n) => ({source: {id: `task-${n}`, name: `Tarea ${n}`, type: "task"}, occurrences: 1, property_links: ["responsible"], snippets: []});
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return {types: [
        {id: "person", name: "Persona", properties: [{id: "partner", presentation: {names: {es: "Pareja"}}}, {id: "friend", presentation: {names: {es: "Amistad"}}}]},
        {id: "task", name: "Tarea", properties: [{id: "responsible", presentation: {names: {es: "Responsable"}}}]},
        {id: "reminder", name: "Recordatorio", managed_by: "reminders", properties: [{id: "about", presentation: {names: {es: "Sobre"}}}]},
      ], fields: []};
      if (operation === "detail") { openedNotes.push(payload.note_id); return detail(payload.note_id, "Marta"); }
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, total: 8, items: [
        {source: {id: "rem-1", name: "Llamar a Marta", type: "reminder"}, occurrences: 1, property_links: ["about"], snippets: []},
        task(1), task(2),
        {source: {id: "ana", name: "Ana", type: "person"}, occurrences: 1, property_links: ["partner"], snippets: []},
        task(3), task(4), task(5),
        {source: {id: "leo", name: "Leo", type: "person"}, occurrences: 1, property_links: ["friend"], snippets: []},
      ]};
      return page({items: [pageItem("marta", "Marta")]});
    },
  });
  clickFirstNote(mounted);
  await flush();
  const referencedBy = mounted.elements.detail.querySelector(".note-referenced-by");
  const groups = referencedBy.querySelectorAll(".note-referenced-group");
  assert.deepEqual(groups.map((group) => group.dataset.type), ["person", "task", "reminder"]); // NoteSchema order
  assert.deepEqual(groups.map((group) => group.querySelector(".notes-type-count").textContent), ["2", "5", "1"]);
  assert.equal(referencedBy.querySelectorAll(".note-property-incoming").length, 8); // every origin kept
  const body = (group) => group.querySelector(".note-referenced-by-list");
  assert.ok(groups.every((group) => body(group).hidden), "groups start closed");
  const [people, tasks, reminders] = groups;
  // The shared relation is said once in the header, not on each task.
  assert.equal(tasks.querySelector(".note-referenced-shared").textContent, "· Responsable");
  assert.ok(tasks.querySelectorAll(".note-property-via").every((via) => via.hidden));
  // Different relations stay on each person; a managed type is already named by its group.
  assert.equal(people.querySelector(".note-referenced-shared").textContent, "");
  assert.deepEqual(people.querySelectorAll(".note-property-via").map((via) => [via.textContent, via.hidden]), [["Pareja", false], ["Amistad", false]]);
  assert.equal(reminders.querySelector(".note-referenced-shared").textContent, "");
  assert.ok(reminders.querySelectorAll(".note-property-via").every((via) => via.hidden));
  // The arrow opens only its own group; clicking an origin opens that note.
  tasks.querySelector(".notes-type-chevron").click();
  assert.deepEqual(groups.map((group) => body(group).hidden), [true, false, true]);
  assert.equal(tasks.querySelector(".notes-type-chevron").getAttribute?.("aria-expanded") ?? tasks.querySelector(".notes-type-chevron")["aria-expanded"], "true");
  tasks.querySelectorAll(".note-property-origin")[2].click();
  await flush();
  assert.equal(openedNotes.at(-1), "task-3");
});

test("regression REG-PROPERTY-PROGRESS: the browser keeps Core's computed progress and refuses malformed ones", async () => {
  const {validateNotesResponse} = await import("../odyssey_web/notes-client.js");
  const summary = (progress) => ({id: "p1", name: "Proyecto", type: "project", tags: [], created_at: "2026-12-28T00:00:00Z", updated_at: "2026-12-28T00:00:00Z", properties: {}, progress});
  const kept = validateNotesResponse({kind: "reference_candidates", items: [summary({done: {mode: "relations", state: "ok", value: 33, basis: {counted: 3, done: 1}}, none: {mode: "ratio", state: "not_computable", value: null, basis: {}}})]});
  assert.deepEqual(kept.items[0].progress.done, {mode: "relations", state: "ok", value: 33, basis: {counted: 3, done: 1}});
  assert.equal(kept.items[0].progress.none.value, null);
  assert.equal("progress" in validateNotesResponse({kind: "reference_candidates", items: [summary(undefined)]}).items[0], false);
  for (const bad of [{x: {mode: "formula", state: "ok", value: 1}}, {x: {mode: "manual", state: "ok", value: null}}, {x: {mode: "manual", state: "cycle", value: 5}}, []]) {
    assert.throws(() => validateNotesResponse({kind: "reference_candidates", items: [summary(bad)]}));
  }
});

test("regression REG-PROPERTY-PROGRESS: the card shows Core's progress with the one component and offers no editor for a computed one", async () => {
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return {types: [{id: "project", name: "Proyecto", properties: []}], fields: []};
      if (operation === "detail") {
        const value = detail(payload.note_id, "Proyecto principal");
        value.note = {...value.note, type: "project", properties: {}, progress: {
          task_progress: {mode: "relations", state: "ok", value: 50, basis: {counted: 2, done: 1}},
          effort: {mode: "ratio", state: "not_computable", value: null, basis: {}},
        }};
        value.editable_properties = [{id: "task_progress", value_type: "integer", required: false, enum: []}];
        return value;
      }
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, total: 0, next_cursor: null, items: []};
      return page({items: [{...pageItem("p1", "Proyecto principal"), type: "project"}]});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "p1"}});
  await flush();
  await flush();
  const meters = mounted.elements.detail.querySelectorAll(".progress-meter");
  assert.equal(meters.length, 2);
  assert.match(meters[0].textContent, /50% · 2 relacionadas/);
  assert.match(meters[1].textContent, /No calculable/);
  assert.equal(mounted.elements.detail.textContent.includes("[object"), false);
});

test("regression REG-PROPERTY-PROGRESS (Chromium review 28/12): a Hades row shows only computed progress, named in its tooltip", async () => {
  const progress = {
    task_progress: {mode: "relations", state: "ok", value: 33, basis: {counted: 3, done: 1}},
    effort: {mode: "ratio", state: "not_computable", value: null, basis: {}},
    overall: {mode: "relations", state: "cycle", value: null, basis: {}},
  };
  const mounted = await mountNotes({
    requestNotes: async ({operation}) => {
      if (operation === "capabilities") return {types: [{id: "person", name: "Persona", properties: []}], fields: []};
      return page({items: [{...pageItem("p1", "Proyecto principal"), progress}]});
    },
  });
  await flush();
  await flush();
  const meters = mounted.elements.list.querySelectorAll(".progress-meter");
  assert.equal(meters.length, 1, "«No calculable» stays in the card, not in every row");
  assert.match(meters[0].textContent, /^33%$/);
  assert.match(meters[0].title, /33%/);
});

test("#187: every note has real Content, History and Relations tabs; the content is a notebook", async () => {
  const calls = [];
  const blocks = [
    {kind: "paragraph", segments: [{text: "Plan del huerto."}]},
    {kind: "heading", segments: [{text: "Riego"}]},
    {kind: "code", data: {language: "python", text: "print(1)"}},
    {kind: "heading", segments: [{text: "Added ", target_type: null}, {text: "14-11-2026", target_type: "calendar_day", target_id: "date:2026-11-14"}]},
    {kind: "list_item", segments: [{text: "Plantamos tomates."}], fact_locator: "r1:0", deletable: true},
  ];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return {
        ...detail(payload.note_id, "Huerto", {revision: 4, source_hash: "d".repeat(64)}, blocks),
        editorial: [{key: "aaaaaaaaaaaa-1", kind: "text", text: "Plan del huerto con [[people/ana|Ana]]."}, {key: "bbbbbbbbbbbb-1", kind: "text", text: "## Riego"}, {key: "cccccccccccc-1", kind: "code"}],
      };
      if (operation === "edit_note_content") return {kind: "mutation", operation: "note_content_edited", note_id: payload.note_id};
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, total: 1, items: [{
        source: {id: "diario", name: "Diario", type: "person"}, occurrences: 1,
        snippets: [{content: true, block: {kind: "paragraph", segments: [{text: "Hoy en el "}, {text: "Huerto", target_id: "huerto", target_type: "person"}]}}],
      }]};
      if (operation === "query") return page({items: [pageItem("ana-1", "Ana"), pageItem("ana-2", "Ana"), pageItem("huerto", "Huerto")]});
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "huerto"}});
  await flush();
  const detailView = mounted.elements.detail;
  const tabs = detailView.querySelectorAll(".note-tab");
  assert.deepEqual(tabs.map((tab) => tab.textContent), ["Contenido", "Historial", "Relaciones"]);
  assert.deepEqual(tabs.map((tab) => tab["aria-selected"]), ["true", "false", "false"]);
  const content = detailView.querySelector(".note-content-panel");
  const history = detailView.querySelector(".note-body");
  const relations = detailView.querySelector(".note-relations-panel");
  // Read mode is clean: the content alone, no facts and no edit controls on its blocks.
  assert.match(content.textContent, /Plan del huerto\./);
  assert.equal(content.textContent.includes("Plantamos tomates."), false);
  assert.equal(content.querySelector(".note-rich-remove"), null);
  assert.equal(history.hidden, true);
  assert.match(history.textContent, /Plantamos tomates\./);
  // Properties are common to the tabs, never inside them.
  assert.equal(content.querySelector(".note-properties"), null);
  assert.ok(detailView.querySelector(".note-properties"));
  tabs[2].click();
  assert.equal(relations.hidden, false);
  assert.equal(content.hidden, true);
  assert.match(relations.querySelector(".note-mentioned-in").textContent, /Mencionada en.*Diario.*Hoy en el Huerto/su);
  assert.equal(history.textContent.includes("Hoy en el"), false, "a mention in another note's content is not a fact");
  tabs[0].emit("keydown", {key: "ArrowRight"});
  assert.equal(history.hidden, false);
  tabs[0].click();

  detailView.querySelector(".note-content-edit").click();
  const editor = detailView.querySelector(".note-notebook");
  assert.ok(editor);
  let rows = editor.querySelectorAll(".note-editorial-row");
  assert.deepEqual(rows.map((row) => row.dataset.kind), ["text", "heading", "code"]);
  // Links show as «@Name» while editing and go back unchanged.
  assert.equal(rows[0].querySelector("textarea").value, "Plan del huerto con @Ana.");
  assert.equal(rows[1].querySelector("textarea").value, "Riego");
  assert.equal(rows[2].querySelector("textarea").value, "print(1)");
  // Insert a heading above everything, and a text between the plan and «Riego».
  const inserts = () => editor.querySelectorAll(".note-notebook-insert-toggle");
  assert.equal(inserts().length, 4);
  // Compact (31/12): with no block selected only the first and last insertion points and no
  // block controls show; selecting a block shows its own controls and the points beside it.
  const points = () => editor.querySelectorAll(".note-notebook-insert").map((point) => point.hidden);
  const controlsShown = () => editor.querySelectorAll(".note-editorial-controls").map((controls) => !controls.hidden);
  assert.deepEqual(points(), [false, true, true, false]);
  assert.deepEqual(controlsShown(), [false, false, false]);
  editor.querySelectorAll(".note-editorial-row")[1].emit("focusin");
  assert.deepEqual(points(), [true, false, false, false]);
  assert.deepEqual(controlsShown(), [false, true, false]);
  assert.equal(editor.querySelectorAll(".note-editorial-row")[1].className, "note-editorial-row is-active");
  // Only the text block has the formatting bar; no underline (Markdown has none).
  assert.deepEqual(editor.querySelectorAll(".note-format-bar").length, 1);
  assert.deepEqual(editor.querySelector(".note-format-bar").children.map((control) => control.dataset.format), ["bold", "italic", "heading", "list", "code", "link", "mention"]);
  inserts()[0].click();
  // An Iris visual is asked for in words; nothing in the editor shows or takes JSON.
  assert.deepEqual(editor.querySelectorAll(".note-notebook-menu-item").map((item) => item.dataset.kind), ["text", "heading", "image", "link_card", "code", "iris"]);
  editor.querySelectorAll(".note-notebook-menu-item").find((item) => item.dataset.kind === "heading").click();
  rows = editor.querySelectorAll(".note-editorial-row");
  rows[0].querySelector("textarea").value = "Objetivo";
  rows[0].querySelector("textarea").emit("input");
  inserts()[2].click();
  editor.querySelectorAll(".note-notebook-menu-item").find((item) => item.dataset.kind === "text").click();
  const area = editor.querySelectorAll(".note-editorial-row")[2].querySelector("textarea");
  // «@» lists existing notes, homonyms told apart, never this note itself.
  area.value = "Riego con @An";
  area.emit("input");
  await new Promise((resolve) => setTimeout(resolve, 220));
  await flush();
  const options = editor.querySelectorAll(".note-mention-option");
  assert.deepEqual(options.map((option) => option.dataset.noteId), ["ana-1", "ana-2"]);
  assert.ok(options.every((option) => option.querySelector(".note-mention-meta").textContent.length > 0));
  area.emit("keydown", {key: "ArrowDown"});
  area.emit("keydown", {key: "Enter"});
  assert.equal(area.value, "Riego con @Ana ");
  area.value += "los lunes; @Pepe sin elegir.";
  area.emit("input");
  // Edit the code (shown, never run) and move it up.
  rows = editor.querySelectorAll(".note-editorial-row");
  const code = rows[4].querySelector("textarea");
  code.value = "print(2)";
  code.emit("input");
  editor.querySelector(".note-editorial-save").click();
  await flush();
  const call = calls.find((item) => item.operation === "edit_note_content");
  assert.deepEqual(call.payload.blocks, [
    {text: "## Objetivo"},
    {keep: "aaaaaaaaaaaa-1"},
    {text: "Riego con [[@ana-2|Ana]] los lunes; @Pepe sin elegir."},
    {keep: "bbbbbbbbbbbb-1"},
    {block: {kind: "code", data: {language: "python", text: "print(2)"}}},
  ]);
  assert.deepEqual([call.payload.note_id, call.payload.expected_revision, call.payload.expected_source_hash], ["huerto", 4, "d".repeat(64)]);
  // The ordinary notes query (permissions and ranking of the server), no AI call.
  assert.ok(calls.some((item) => item.operation === "query" && item.payload.mode === "local" && item.payload.query === "An"));
  assert.equal(calls.some((item) => ["intelligent", "reference_atlas_search"].includes(item.operation)), false);
});

test("#187: an empty note offers Write in its Content tab and saves plain text", async () => {
  const calls = [];
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return {...detail(payload.note_id, "Vacía", {revision: 1, source_hash: "e".repeat(64)}, []), editorial: []};
      // REG-EDITORIAL-ERROR-CODE (mobile smoke 31/12): Core's code travels in `code`, not in the message.
      if (operation === "edit_note_content" && calls.filter((item) => item.operation === operation).length === 1) {
        throw new NotesRequestError("No se ha podido completar la consulta.", "EDITORIAL_UNCHANGED");
      }
      if (operation === "edit_note_content") return {kind: "mutation", operation: "note_content_edited", note_id: payload.note_id};
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, items: [], total: 0};
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "vacia"}});
  await flush();
  const detailView = mounted.elements.detail;
  assert.equal(detailView.querySelector(".note-tab")["aria-selected"], "true");
  assert.match(detailView.querySelector(".note-content-empty").textContent, /aún no tiene contenido/);
  assert.match(detailView.querySelector(".note-history-empty").textContent, /Todavía no hay hechos/);
  assert.ok(!detailView.querySelector(".note-relations-empty").hidden);
  const write = detailView.querySelector(".note-content-edit");
  assert.equal(write.textContent, "Escribir");
  write.click();
  const area = detailView.querySelector(".note-notebook").querySelector("textarea");
  // REG-NOTEBOOK-FOCUS (mobile smoke 31/12): the new block's text takes the focus, not the
  // formatting bar above it, so the phone keyboard types into it.
  let focused = null;
  for (const control of detailView.querySelector(".note-notebook").querySelectorAll("button")) control.focus = () => { focused = control; };
  area.focus = () => { focused = area; };
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(focused, area);
  area.value = "Primera línea de texto normal.";
  area.emit("input");
  detailView.querySelector(".note-editorial-save").click();
  await flush();
  assert.equal(detailView.querySelector(".note-notebook").querySelector(".note-editorial-status").textContent, "No hay cambios que guardar.");
  detailView.querySelector(".note-editorial-save").click();
  await flush();
  assert.deepEqual(calls.filter((item) => item.operation === "edit_note_content").map((item) => item.payload.blocks), [
    [{text: "Primera línea de texto normal."}], [{text: "Primera línea de texto normal."}],
  ]);
  assert.equal(detailView.querySelector(".note-notebook"), null, "saved: back to read mode");
});

test("#187: the header link button opens the notebook's menu at the end of the content", async () => {
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return {...detail(payload.note_id, "Nota", {revision: 1, source_hash: "f".repeat(64)}, [
        {kind: "list_item", segments: [{text: "Un hecho."}], fact_locator: "r:0", deletable: true},
      ]), editorial: []};
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, items: [], total: 0};
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "nota"}});
  await flush();
  const detailView = mounted.elements.detail;
  // A note with facts and no content opens on its history.
  assert.deepEqual(detailView.querySelectorAll(".note-tab").map((tab) => tab["aria-selected"]), ["false", "true", "false"]);
  detailView.querySelector(".note-add-rich-toggle").click();
  assert.equal(detailView.querySelector(".note-tab")["aria-selected"], "true");
  const menu = detailView.querySelector(".note-notebook-menu");
  assert.ok(menu, "the insertion menu is open");
  assert.ok(menu.querySelectorAll(".note-notebook-menu-item").some((item) => item.dataset.kind === "text"), "plain text is offered");
});

test("#187 (31/12): «Crear con Iris» asks in words through the note's own Iris thread; a kept visual stays", async () => {
  const calls = [];
  const spec = {title: "Etapas", viewBox: [0, 0, 360, 120], elements: [{type: "rect", x: 10, y: 10, width: 80, height: 40, fill: "accent"}]};
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      calls.push({operation, payload});
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return {...detail(payload.note_id, "Proyecto", {revision: 2, source_hash: "a".repeat(64)}, [
        {kind: "paragraph", segments: [{text: "Idea."}]},
        {kind: "visual", data: {spec, block_id: "vis-1"}},
      ]), editorial: [{key: "aaaaaaaaaaaa-1", kind: "text", text: "Idea."}, {key: "bbbbbbbbbbbb-1", kind: "visual"}]};
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, items: [], total: 0};
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "proyecto"}});
  await flush();
  const detailView = mounted.elements.detail;
  detailView.querySelector(".note-content-edit").click();
  const editor = detailView.querySelector(".note-notebook");
  // The saved visual (data the person kept) is shown as it is; no JSON, no example, no regeneration.
  assert.deepEqual(editor.querySelectorAll(".note-editorial-row").map((row) => row.dataset.kind), ["text", "visual"]);
  assert.equal(editor.querySelectorAll("textarea").some((area) => /viewBox|elements/.test(area.value)), false);
  assert.equal(/Neurona|neurona|JSON/.test(editor.textContent), false);
  // REG-NOTEBOOK-MOVE-ACTIVE (mobile smoke 31/12): the moved block stays the selected one, even
  // when the click that moved it reaches its old, repainted row; the focus goes to an enabled arrow.
  const oldVisual = editor.querySelectorAll(".note-editorial-row")[1];
  oldVisual.emit("focusin");
  let focused = null;
  oldVisual.querySelector('[data-action="up"]').click();
  oldVisual.emit("click");
  const moved = editor.querySelectorAll(".note-editorial-row");
  assert.deepEqual(moved.map((row) => [row.dataset.kind, row.className]), [["visual", "note-editorial-row is-active"], ["text", "note-editorial-row"]]);
  const down = moved[0].querySelector('[data-action="down"]');
  down.focus = () => { focused = "down"; };
  moved[0].querySelector('[data-action="up"]').focus = () => { focused = "up (disabled)"; };
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(focused, "down");
  down.click();
  assert.deepEqual(editor.querySelectorAll(".note-editorial-row").map((row) => row.dataset.kind), ["text", "visual"]);
  const toggles = () => editor.querySelectorAll(".note-notebook-insert-toggle");
  toggles()[toggles().length - 1].click();
  editor.querySelectorAll(".note-notebook-menu-item").find((item) => item.dataset.kind === "iris").click();
  const form = editor.querySelector(".note-iris-request");
  assert.ok(form);
  // What Iris really does: drawings and simulations; no photos or raster images promised.
  assert.match(form.textContent, /no crea fotos ni imágenes realistas/);
  assert.match(form.textContent, /Guardar en esta nota/);
  // Unsaved changes are kept: the person saves or cancels first.
  editor.querySelector("textarea").value = "Idea cambiada.";
  editor.querySelector("textarea").emit("input");
  form.querySelector("textarea").value = "Un esquema de las etapas del proyecto";
  form.emit("submit");
  assert.equal(mounted.document.events.filter((event) => event.type === "odyssey:add-fact-from-note").length, 0);
  // REG-IRIS-REQUEST-NOTICE (mobile report 31/12): said beside the button, not after the editor.
  const notice = form.querySelector(".note-iris-notice");
  assert.equal(notice.hidden, false);
  assert.match(notice.textContent, /Guarda o cancela/);
  assert.equal(editor.querySelector(".note-editorial-status").textContent, "");
  // The unsaved change and the request are kept; nothing was saved for the person.
  assert.equal(editor.querySelector("textarea").value, "Idea cambiada.");
  assert.equal(form.querySelector("textarea").value, "Un esquema de las etapas del proyecto");
  assert.equal(calls.some((item) => item.operation === "edit_note_content"), false);
  editor.querySelector("textarea").value = "Idea.";
  editor.querySelector("textarea").emit("input");
  form.emit("submit");
  const sent = mounted.document.events.filter((event) => event.type === "odyssey:add-fact-from-note");
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0].detail, {note: {note_id: "proyecto", name: "Proyecto", type: "person"}, text: "Un esquema de las etapas del proyecto", addressed_agent: "iris"});
  assert.equal(calls.some((item) => ["edit_note_content", "insert_rich_block"].includes(item.operation)), false, "nothing is written before the person keeps it");
  assert.equal(detailView.querySelector(".note-notebook"), null);
});

test("#187 (31/12): the content draws the inline Markdown the bar writes; facts stay literal", async () => {
  const mounted = await mountNotes({
    requestNotes: async ({operation, payload}) => {
      if (operation === "capabilities") return capabilities();
      if (operation === "detail") return {...detail(payload.note_id, "Apuntes", {revision: 1, source_hash: "b".repeat(64)}, [
        {kind: "paragraph", segments: [{text: "Es **clave** y *útil*, ver `rag` y [la guía](https://example.org/g) o [x](javascript:alert(1))."}]},
        {kind: "list_item", segments: [{text: "punto **uno**"}]},
        {kind: "heading", segments: [{text: "Added ", target_type: null}, {text: "14-11-2026", target_type: "calendar_day", target_id: "date:2026-11-14"}]},
        {kind: "list_item", segments: [{text: "Un hecho con **asteriscos**."}], fact_locator: "r1:0", deletable: true},
      ]), editorial: [{key: "aaaaaaaaaaaa-1", kind: "text", text: "Es **clave**…"}]};
      if (operation === "backlinks") return {kind: "backlinks", target_id: payload.note_id, items: [], total: 0};
      return page({items: []});
    },
  });
  mounted.document.emit("odyssey:open-note", {detail: {note_id: "apuntes"}});
  await flush();
  const detailView = mounted.elements.detail;
  const content = detailView.querySelector(".note-content-panel");
  assert.equal(content.querySelector("strong").textContent, "clave");
  assert.equal(content.querySelector("em").textContent, "útil");
  assert.equal(content.querySelector("code").textContent, "rag");
  const link = content.querySelector(".note-text-link");
  assert.deepEqual([link.textContent, link.href, link.target, link.rel], ["la guía", "https://example.org/g", "_blank", "noopener noreferrer"]);
  assert.equal(content.querySelectorAll(".note-text-link").length, 1, "only http(s) links");
  assert.match(content.textContent, /\[x\]\(javascript:alert\(1\)\)/);
  assert.equal(content.querySelector("li").querySelector("strong").textContent, "uno");
  assert.match(detailView.querySelector(".note-body").textContent, /Un hecho con \*\*asteriscos\*\*\./);
});
