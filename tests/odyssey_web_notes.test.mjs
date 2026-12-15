import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";

import {NotesRequestError} from "../odyssey_web/notes-client.js";
import {createIcon} from "../odyssey_web/icons.js";
import {createSpeakerAvatarFor, speakerIdentity} from "../odyssey_web/speaker-identities.js";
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
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
}

function clickFirstNote(mounted) {
  const row = mounted.elements.list.querySelector(".note-row");
  assert.ok(row, "the grouped Notes list should contain a note card");
  row.click();
}

async function mountNotes({requestNotes, confirmImpl = () => true}) {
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
  globalThis.__odysseyTestNotesClient = {NotesRequestError, requestNotes};
  globalThis.__odysseyTestIcons = {createIcon};
  globalThis.__odysseyTestSpeakers = {createSpeakerAvatarFor, speakerIdentity};
  globalThis.__odysseyTestUiText = {uiPropertyLabel, uiText};
  globalThis.__odysseyTestChart = {renderInsightsChart: () => document.createElement("figure")};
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
    .replace('import {createSpeakerAvatarFor, speakerIdentity} from "./speaker-identities.js";', "const {createSpeakerAvatarFor, speakerIdentity} = globalThis.__odysseyTestSpeakers;")
    .replace('import {renderInsightsChart} from "./insights-chart.js";', "const {renderInsightsChart} = globalThis.__odysseyTestChart;")
    .replace('import {uiPropertyLabel, uiText as t} from "./ui-text.js";', "const {uiPropertyLabel, uiText: t} = globalThis.__odysseyTestUiText;")
    .replace("function humanFormat(field) {", "const humanFormat = globalThis.__odysseyTestHumanFormat = function humanFormat(field) {");
  const {mountNotes: mount} = await import(
    `data:text/javascript;base64,${Buffer.from(`${testable}\n// fixture ${fixtureNumber += 1}`).toString("base64")}`,
  );
  const controller = mount(root, {confirmImpl});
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

function capabilities() {
  return {types: [{id: "person", name: "Persona"}], fields: []};
}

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
        {id: "parent_task", value_type: "note", operators: ["eq"], applies_to: ["project"], reference_options: [{id: "task-1", name: "Parent Task", type: "task"}]},
        {id: "depends_on", value_type: "array[note]", operators: ["contains"], applies_to: ["project"], reference_options: [{id: "task-1", name: "Parent Task", type: "task"}, {id: "task-2", name: "Other Task", type: "task"}]},
        {id: "status", value_type: "string", operators: ["eq"], applies_to: ["project", "task"], enum: ["planned", "active", "open", "done"], enum_by_type: {project: ["planned", "active"], task: ["open", "done"]}},
      ],
    };
    return page({items: []});
  }});
  const projectGroup = () => mounted.elements.list.children[0];
  projectGroup().querySelector(".notes-type-filter").click();
  const form = projectGroup().querySelector(".notes-type-filter-panel");
  assert.deepEqual(form.querySelector("#filter-status").children.map((option) => option.value), ["", "planned", "active"]);
  const parent = form.querySelector("#filter-parent_task");
  assert.deepEqual(parent.children.map((option) => option.value), ["", "task-1"]);
  assert.equal(parent.children[1].textContent, "Parent Task");
  parent.value = "task-1";
  const dependencies = form.querySelector("#filter-depends_on");
  assert.equal(dependencies.multiple, true);
  dependencies.children[1].selected = true;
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
  assert.equal(synced.querySelector("#filter-depends_on").children[1].selected, true);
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
    "2026-10-01", "2026-09-30", "undated",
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
  const incomingProperty = mounted.elements.detail.querySelector(".note-property-incoming");
  assert.match(incomingProperty.querySelector(".note-fact-content").textContent, /ciudad.*Marta/iu);
  const propertyOrigin = incomingProperty.querySelector(".note-fact-origin");
  assert.ok(propertyOrigin);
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
  dialog.querySelector(".forge-inline-action").click();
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
    assert.equal(preview.querySelector(".forge-format-label").textContent,"Data");
    assert.equal(mounted.controller.state.forgeDraft.document.types[0].properties[1].value_type,"date");
    assert.equal(calls.some(({operation})=>["forge_update","forge_approve","forge_publish"].includes(operation)),false);
  } finally { globalThis.window=previousWindow; globalThis.history=previousHistory; }
});
