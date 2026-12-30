import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";

import {
  CalendarRequestError,
  requestCalendar as realRequestCalendar,
  validateCalendarResponse,
} from "../odyssey_web/calendar-client.js";
import {typeBadge, typeLabel} from "../odyssey_web/notes.js";
import {appendFactPresentation, openFactReferenceEditor, createReferenceChip} from "../odyssey_web/notes.js";
import {createIcon} from "../odyssey_web/icons.js";
import {uiText} from "../odyssey_web/ui-text.js";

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
    this.hidden = false;
    this.parentNode = null;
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
    }
  }
  replaceChildren(...nodes) { this._textContent = ""; this.children = []; this.append(...nodes); }
  removeChild(node) {
    const index = this.children.indexOf(node);
    if (index >= 0) this.children.splice(index, 1);
    node.parentNode = null;
  }
  remove() { this.parentNode?.removeChild(this); }
  querySelector(selector) {
    for (const child of this.children) {
      if (matches(child, selector)) return child;
      const nested = child.querySelector?.(selector);
      if (nested) return nested;
    }
    return null;
  }
  querySelectorAll(selector) {
    const result = [];
    for (const child of this.children) {
      if (matches(child, selector)) result.push(child);
      result.push(...(child.querySelectorAll?.(selector) ?? []));
    }
    return result;
  }
  addEventListener(type, listener) { this._listeners.set(type, listener); }
  emit(type, event = {}) { this._listeners.get(type)?.({preventDefault() {}, currentTarget: this, ...event}); }
  click() { this.emit("click"); }
  setAttribute(name, value) { this[name] = value; }
  focus() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
}

class FakeDocument {
  constructor() { this._listeners = new Map(); this.events = []; this.body = new FakeElement("body"); this.documentElement = {lang: "es"}; }
  createElement(tagName) { return new FakeElement(tagName); }
  createElementNS(_namespace, tagName) { return new FakeElement(tagName); }
  createTextNode(value) { return new FakeText(value); }
  addEventListener(type, listener) {
    if (!this._listeners.has(type)) this._listeners.set(type, []);
    this._listeners.get(type).push(listener);
  }
  dispatchEvent(event) {
    this.events.push(event);
    for (const listener of this._listeners.get(event.type) ?? []) listener(event);
    return true;
  }
}

function matches(element, selector) {
  if (selector.startsWith(".")) return (element.className ?? "").split(" ").includes(selector.slice(1));
  if (selector.startsWith("#")) return element.id === selector.slice(1);
  return element.tagName === selector;
}

function summary(id, name, type = "person") {
  return {
    id, name, type, tags: [], created_at: "2026-10-01T08:00:00+02:00",
    updated_at: "2026-10-01T08:00:00+02:00", properties: {},
  };
}

function block(text) { return {kind: "list_item", segments: [{text}]}; }
function linkedBlock(prefix, text, targetId, targetType) {
  return {kind: "list_item", segments: [{text: prefix}, {text, target_id: targetId, target_type: targetType}]};
}

async function flush() {
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return {promise, resolve, reject};
}

function notePage(items = [], mode = "local") {
  return {kind: "page", mode, sort: "relevance", ranking_version: "ui2-feed-v1",
    as_of: "2026-10-01T00:00:00Z", applied_filters: [], items, total: items.length,
    next_cursor: null, unavailable_ids: [], snapshot_offset: null};
}

test("shared reference picker shows contextual evidence, combines local search, and keeps group selection", async () => {
  const document = new FakeDocument();
  globalThis.document = document;
  const requests = [];
  globalThis.fetch = async (_url, options) => {
    const body = JSON.parse(options.body);
    requests.push(body);
    if (body.operation === "reference_atlas_search") {
      return {ok: true, async json() { return {kind: "reference_candidates", items: [summary("atlas-id", "Atlas result")]}; }};
    }
    const semantic = body.mode === "intelligent";
    return {ok: true, async json() {
      return notePage(semantic ? [summary("context-id", "Context result")] : [summary("literal-id", "Literal alias")], body.mode);
    }};
  };
  try {
    openFactReferenceEditor({noteId: "source", mutation: {revision: 1, source_hash: "a".repeat(64)},
      factLocator: "fact-1", factText: "I worked with the colleague on the proof.",
      reference: {reference_index: 0, mention: "the colleague", status: "pending", group_id: "group-1", memberIds: ["kept-id"]}});
    await flush();
    const dialog = document.body.querySelector("dialog");
    assert.ok(dialog.textContent.includes("I worked with the colleague on the proof."));
    assert.ok(requests.some(item => item.operation === "query" && item.mode === "intelligent" &&
      item.query.includes("I worked with the colleague on the proof.")));
    assert.equal(dialog.querySelector(".note-reference-results").children.length, 2);

    const searchInput = dialog.querySelector(".note-reference-search");
    const form = dialog.querySelector("form");
    searchInput.value = "Exact alias";
    form.emit("submit");
    await flush();
    assert.ok(requests.some(item => item.mode === "local" && item.query === "Exact alias"));
    const results = dialog.querySelector(".note-reference-results");
    results.children[0].click();
    assert.equal(results.children[0].getAttribute?.("aria-pressed") ?? results.children[0]["aria-pressed"], "true");
    searchInput.value = "another term";
    form.emit("submit");
    await flush();
    assert.equal(dialog.querySelector(".note-reference-save-group").textContent, "Guardar grupo (2)");

    dialog.querySelector(".note-reference-atlas-search").click();
    await flush();
    assert.equal(requests.at(-1).operation, "reference_atlas_search");
    assert.equal(requests.at(-1).fact, "I worked with the colleague on the proof.");
    assert.ok(dialog.querySelector(".note-reference-results").textContent.includes("Atlas result"));
    assert.ok(dialog.querySelector(".note-reference-results").textContent.includes("Literal alias"));
  } finally {
    delete globalThis.fetch;
    delete globalThis.document;
  }
});

test("initial reference suggestions are capped and remain visible when switching to group", async () => {
  const document = new FakeDocument();
  globalThis.document = document;
  const requests = [];
  globalThis.fetch = async (_url, options) => {
    const body = JSON.parse(options.body);
    requests.push(body);
    const offset = body.mode === "local" ? 0 : 4;
    return {ok: true, async json() {
      return notePage(Array.from({length: 4}, (_, i) => summary(`candidate-${offset+i}`, `Candidate ${offset+i}`)), body.mode);
    }};
  };
  try {
    openFactReferenceEditor({noteId: "source", mutation: {revision: 1, source_hash: "a".repeat(64)},
      factLocator: "fact-3", factText: "The group attended the meeting.",
      reference: {reference_index: 0, mention: "the group", status: "pending"}});
    await flush();
    const dialog = document.body.querySelector("dialog");
    const results = dialog.querySelector(".note-reference-results");
    assert.equal(results.children.length, 4);
    assert.match(results.children[0].className, /reference-chip/);
    results.children[0].click();
    await flush();
    assert.equal(requests.some(r => r.operation === "update_fact_reference"), false);
    assert.equal(dialog.open, true);
    assert.equal(dialog.querySelectorAll(".note-reference-selected-chip").length, 1);
    const toggle = dialog.querySelector(".note-reference-group-toggle");
    toggle.checked = true;
    toggle.emit("change");
    assert.equal(results.children.length, 4);
    assert.equal(dialog.querySelector(".note-reference-save-group").textContent, "Guardar grupo (1)");
    dialog.querySelector(".note-reference-selected-chip").click();
    assert.equal(dialog.querySelector(".note-reference-save-group").disabled, true);
    results.children[1].click();
    assert.equal(dialog.querySelector(".note-reference-save-group").textContent, "Guardar grupo (1)");
    dialog.querySelector(".note-reference-dialog-actions").children[1].click();
    await flush();
    assert.equal(document.body.querySelector("dialog"), null);
    assert.equal(requests.some(r => r.operation === "update_fact_reference"), false);
  } finally {
    delete globalThis.fetch;
    delete globalThis.document;
  }
});

test("shared reference picker ignores an older search response and reports failures", async () => {
  const document = new FakeDocument();
  globalThis.document = document;
  const pending = new Map();
  globalThis.fetch = (_url, options) => {
    const body = JSON.parse(options.body);
    return new Promise(resolve => pending.set(`${body.mode}:${body.query}`, resolve));
  };
  try {
    openFactReferenceEditor({noteId: "source", mutation: {revision: 1, source_hash: "b".repeat(64)},
      factLocator: "fact-2", reference: {reference_index: 0, mention: "friend", status: "pending"}});
    await flush();
    const dialog = document.body.querySelector("dialog");
    const form = dialog.querySelector("form");
    const input = dialog.querySelector(".note-reference-search");
    input.value = "older"; form.emit("submit");
    input.value = "newer"; form.emit("submit");
    await flush();
    assert.deepEqual([...pending.keys()].sort(), ["intelligent:friend", "intelligent:friend newer", "intelligent:friend older", "local:friend", "local:newer", "local:older"].sort());
    const resolveFor = (mode, query, id, name) => pending.get(`${mode}:${query}`)?.({ok: true, async json() {
      return notePage([summary(id, name)], mode);
    }});
    resolveFor("local", "newer", "new-local", "Newer local");
    resolveFor("intelligent", "friend newer", "new-semantic", "Newer semantic");
    await flush();
    resolveFor("local", "older", "old-local", "Older local");
    resolveFor("intelligent", "friend older", "old-semantic", "Older semantic");
    await flush();
    assert.ok(dialog.querySelector(".note-reference-results").textContent.includes("Newer local"));
    assert.equal(dialog.querySelector(".note-reference-results").textContent.includes("Older"), false);

    const next = dialog.querySelector(".note-reference-search");
    next.value = "broken"; dialog.querySelector("form").emit("submit");
    await flush();
    for (const [key, resolve] of pending) {
      if (key.endsWith(":broken")) resolve({ok: false, async json() { return {error: "failure"}; }});
    }
    await flush();
    assert.ok(dialog.querySelector(".note-reference-feedback").textContent.length > 0);
  } finally {
    delete globalThis.fetch;
    delete globalThis.document;
  }
});

async function mountCalendar(requestCalendar, options) {
  const document = new FakeDocument();
  const root = new FakeElement("section");
  const elements = {
    monthView: new FakeElement("section"), dayView: new FakeElement("article"),
    title: new FakeElement("h2"), grid: new FakeElement("div"), status: new FakeElement("p"),
    today: new FakeElement("button"), previous: new FakeElement("button"), next: new FakeElement("button"),
    rangeView: new FakeElement("section"), rangeGrid: new FakeElement("div"), rangeTitle: new FakeElement("h2"),
    rangePrevious: new FakeElement("button"), rangeNext: new FakeElement("button"), rangeToday: new FakeElement("button"),
    expand: new FakeElement("button"), viewSelect: new FakeElement("select"),
    zoomOut: new FakeElement("button"), zoomIn: new FakeElement("button"), zoomValue: new FakeElement("span"),
  };
  elements.dayView.hidden = true;
  elements.rangeView.hidden = true;
  const map = new Map([
    ["#calendar-month-view", elements.monthView], ["#calendar-day-view", elements.dayView],
    ["#calendar-month-title", elements.title], ["#calendar-grid", elements.grid],
    ["#calendar-status", elements.status], ["#calendar-today", elements.today],
    ["#calendar-prev", elements.previous], ["#calendar-next", elements.next],
    ["#calendar-range-view", elements.rangeView], ["#calendar-range-grid", elements.rangeGrid],
    ["#calendar-range-title", elements.rangeTitle], ["#calendar-range-prev", elements.rangePrevious],
    ["#calendar-range-next", elements.rangeNext], ["#calendar-range-today", elements.rangeToday],
    ["#calendar-expand", elements.expand], ["#calendar-view-select", elements.viewSelect],
    ["#calendar-zoom-out", elements.zoomOut], ["#calendar-zoom-in", elements.zoomIn], ["#calendar-zoom-value", elements.zoomValue],
  ]);
  root.querySelector = (selector) => map.get(selector) ?? null;
  globalThis.document = document;
  const preference = new Map(Object.entries(options?.preferences ?? {}));
  globalThis.localStorage = {getItem: (key) => preference.get(key) ?? null, setItem: (key, value) => preference.set(key, value)};
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; }
  };
  globalThis.__odysseyTestCalendarClient = {CalendarRequestError, requestCalendar};
  globalThis.__odysseyTestNotePresentation = {appendFactPresentation, openFactReferenceEditor, createReferenceChip, typeBadge, typeLabel};
  globalThis.__odysseyTestIcons = {createIcon};
  globalThis.__odysseyTestUiText = {uiText};
  const source = await readFile(new URL("../odyssey_web/calendar.js", import.meta.url), "utf8");
  const testable = source
    .replace(
      'import {CalendarRequestError, requestCalendar} from "./calendar-client.js";',
      "const {CalendarRequestError, requestCalendar} = globalThis.__odysseyTestCalendarClient;",
    )
    .replace(
      'import {appendFactPresentation, openFactReferenceEditor, createReferenceChip, typeBadge, typeLabel} from "./notes.js";',
      "const {appendFactPresentation, openFactReferenceEditor, createReferenceChip, typeBadge, typeLabel} = globalThis.__odysseyTestNotePresentation;",
    )
    .replace(
      'import {createIcon} from "./icons.js";',
      "const {createIcon} = globalThis.__odysseyTestIcons;",
    )
    .replace('import {requestNotes} from "./notes-client.js";', "const {requestNotes} = globalThis.__odysseyTestNotesClient ?? {requestNotes: async () => { throw new Error('notes unavailable'); }};")
    .replace('import {uiText as t} from "./ui-text.js";', "const {uiText: t} = globalThis.__odysseyTestUiText;");
  const {mountCalendar: mount} = await import(
    `data:text/javascript;base64,${Buffer.from(`${testable}\n// fixture ${fixtureNumber += 1}`).toString("base64")}`,
  );
  const controller = mount(root, options);
  await flush();
  return {controller, document, elements, preference};
}

test("Calendar client sends only the bounded same-origin operation and validates month/day unions", async () => {
  const requests = [];
  const fetchImpl = async (_endpoint, options) => {
    requests.push(options);
    return {
      ok: true,
      async json() {
        return {
          kind: "calendar_month", month: "2026-10", days: [{
            date: "2026-10-01", materialized: false, has_content: false,
            captured_fact_count: 0, reference_count: 0,
          }],
        };
      },
    };
  };
  const value = await realRequestCalendar({operation: "month", payload: {month: "2026-10"}, fetchImpl});
  assert.equal(value.kind, "calendar_month");
  assert.equal(requests.length, 1);
  assert.equal(requests[0].credentials, "same-origin");
  assert.deepEqual(JSON.parse(requests[0].body), {operation: "month", month: "2026-10"});

  const day = validateCalendarResponse({
    kind: "calendar_day", date: "2026-10-01", materialized: false, content: [],
    captures: [], references: [],
  });
  assert.deepEqual(day.captures, []);
  assert.throws(() => validateCalendarResponse({kind: "calendar_day", date: "bad"}), CalendarRequestError);
});

test("Calendar zoom changes persisted scale and keeps 7-day mode navigable", async () => {
  const month = {kind: "calendar_month", month: "2026-10", days: Array.from({length: 31}, (_, index) => ({
    date: `2026-10-${String(index + 1).padStart(2, "0")}`, materialized: index < 3, has_content: index < 3,
    captured_fact_count: 0, reference_count: 0,
  }))};
  const mounted = await mountCalendar(async () => month);
  assert.equal(mounted.controller.state.zoom, 1);
  mounted.elements.zoomIn.click();
  assert.equal(mounted.controller.state.zoom, 1.25);
  assert.equal(mounted.preference.get("odyssey.calendar.zoom"), "1.25");
  assert.equal(mounted.elements.zoomValue.textContent, "125%");
  assert.equal(mounted.elements.zoomValue["aria-label"], "Zoom del calendario · 125%");
  mounted.elements.viewSelect.value = "7"; mounted.elements.viewSelect.emit("change");
  await new Promise((resolve) => setTimeout(resolve, 0));
  await flush();
  assert.equal(mounted.controller.state.view, "7");
  assert.equal(mounted.preference.get("odyssey.calendar.view"), "7");
  assert.equal(mounted.elements.rangeGrid.querySelectorAll(".calendar-range-day").length, 7, mounted.elements.status.textContent);
  assert.equal(mounted.elements.zoomOut["aria-label"], "Alejar calendario");
});

test("month to Day to related Note is a bounded Calendar UI end-to-end flow", async () => {
  const calls = [];
  const month = {
    kind: "calendar_month", month: "2026-10", days: [
      {date: "2026-10-01", materialized: true, has_content: true, captured_fact_count: 2, reference_count: 1,
        previews: [block("Compré una bici."), linkedBlock("Empezó en ", "Airbus", "airbus", "project"), linkedBlock("La reserva corresponde al ", "1 de octubre", "date:2026-10-01", "calendar_day")], preview_total: 6},
      {date: "2026-10-02", materialized: false, has_content: false, captured_fact_count: 0, reference_count: 0},
    ],
  };
  const day = {
    kind: "calendar_day", date: "2026-10-01", materialized: true,
    content: [block("Compré una bici.")],
    captures: [{source: summary("marta", "Marta"), facts: [linkedBlock("Empezó en ", "Airbus", "airbus", "project"), block("Confirmó el horario.")]}],
    references: [{source: summary("trip", "Viaje", "project"), blocks: [block("La reserva corresponde al 1 de octubre.")]}],
  };
  const mounted = await mountCalendar(async ({operation, payload}) => {
    calls.push({operation, payload});
    return operation === "month" ? month : day;
  });

  assert.equal(calls[0].operation, "month");
  const cells = mounted.elements.grid.querySelectorAll(".calendar-day-cell");
  assert.equal(cells.length, 2);
  assert.equal(cells[0].dataset.date, "2026-10-01");
  assert.equal(cells[0].querySelectorAll(".calendar-indicator").length, 3);
  assert.equal(cells[0].querySelectorAll(".calendar-day-preview").map((item) => item.textContent).join(" "), "Compré una bici. Empezó en Airbus La reserva corresponde al 1 de octubre");
  assert.equal(cells[0].querySelectorAll(".calendar-day-preview-more")[0].textContent, "+3 más");
  assert.equal(cells[0].querySelectorAll(".calendar-inline-link").length, 0);
  assert.equal(cells[0].querySelectorAll(".calendar-preview-reference").length, 2);
  assert.ok(cells[0].querySelectorAll(".calendar-preview-reference").every(chip => chip.tagName === "span"));

  cells[0].click();
  await flush();

  assert.deepEqual(calls.at(-1), {operation: "day", payload: {date: "2026-10-01"}});
  assert.equal(mounted.elements.monthView.hidden, true);
  assert.equal(mounted.elements.dayView.hidden, false);
  assert.equal(mounted.elements.dayView.textContent.includes("Contenido del día"), true);
  assert.equal(mounted.elements.dayView.textContent.includes("Compré una bici."), true);
  assert.equal(mounted.elements.dayView.textContent.includes("Diario"), false);
  assert.equal(mounted.elements.dayView.textContent.includes("Capturado este día"), true);
  assert.equal(mounted.elements.dayView.textContent.includes("Referencias a este día"), true);

  mounted.elements.dayView.children[0].children[0].click();
  const loadedMonthCell = mounted.elements.grid.querySelectorAll(".calendar-day-cell")[0];
  assert.equal(loadedMonthCell.querySelector(".calendar-day-number")?.textContent, "1");
  assert.equal(loadedMonthCell.querySelectorAll(".calendar-day-preview").map((item) => item.textContent).join(" "), "Compré una bici. Empezó en Airbus La reserva corresponde al 1 de octubre");

  const inlineLink = mounted.elements.dayView.querySelector(".calendar-inline-link");
  assert.ok(inlineLink?.querySelector(".note-type"));

  const marta = mounted.elements.dayView.querySelectorAll(".calendar-note-link")
    .find((item) => item.textContent === "Marta");
  assert.ok(marta);
  assert.ok(marta.querySelector(".note-type"));
  marta.click();
  assert.equal(mounted.document.events.at(-1).type, "odyssey:open-note");
  assert.deepEqual(mounted.document.events.at(-1).detail, {note_id: "marta"});
});

test("Day navigation opens the previous and next natural dates without returning to month", async () => {
  const calls = [];
  const mounted = await mountCalendar(async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "month") {
      return {kind: "calendar_month", month: "2026-10", days: [{date: "2026-10-01", materialized: false, has_content: false, captured_fact_count: 0, reference_count: 0}]};
    }
    return {kind: "calendar_day", date: payload.date, materialized: false, content: [], captures: [], references: []};
  });

  mounted.elements.grid.querySelector(".calendar-day-cell").click();
  await flush();
  const returnToPeriod = mounted.elements.dayView.querySelector(".calendar-day-header").querySelector("button");
  assert.match(returnToPeriod.querySelector("svg").class, /icon-calendar/);
  mounted.elements.dayView.querySelector(".calendar-day-previous").click();
  await flush();
  assert.deepEqual(calls.at(-1), {operation: "day", payload: {date: "2026-09-30"}});
  assert.equal(mounted.elements.dayView.hidden, false);

  mounted.elements.dayView.querySelector(".calendar-day-next").click();
  await flush();
  assert.deepEqual(calls.at(-1), {operation: "day", payload: {date: "2026-10-01"}});
});

test("returning to month clears a stale Day error after failed date navigation", async () => {
  const mounted = await mountCalendar(async ({operation, payload}) => {
    if (operation === "month") return {
      kind: "calendar_month", month: "2026-10", days: [
        {date: "2026-10-01", materialized: false, has_content: false, captured_fact_count: 0, reference_count: 0},
      ],
    };
    if (payload.date === "2026-09-30") throw new CalendarRequestError("broken Day");
    return {kind: "calendar_day", date: payload.date, materialized: false, content: [], captures: [], references: []};
  });

  mounted.elements.grid.querySelector(".calendar-day-cell").click();
  await flush();
  mounted.elements.dayView.querySelector(".calendar-day-previous").click();
  await flush();
  assert.equal(mounted.elements.status.textContent, "No se ha podido abrir este día.");

  mounted.elements.dayView.querySelector(".calendar-day-header").querySelector("button").click();
  await flush();
  assert.equal(mounted.elements.status.textContent, "");
  assert.equal(mounted.elements.monthView.hidden, false);
});

test("an empty virtual Day opens without materializing content in the browser", async () => {
  const mounted = await mountCalendar(async ({operation, payload}) => operation === "month"
    ? {kind: "calendar_month", month: payload.month, days: [{date: "2026-10-02", materialized: false, has_content: false, captured_fact_count: 0, reference_count: 0}]}
    : {kind: "calendar_day", date: payload.date, materialized: false, content: [], captures: [], references: []});

  mounted.elements.grid.querySelector(".calendar-day-cell").click();
  await flush();
  assert.equal(mounted.elements.dayView.textContent.includes("No hay información asociada a este día."), true);
});

test("duplicate in-flight Day navigation shares one request", async () => {
  const pending = deferred();
  const calls = [];
  const mounted = await mountCalendar(async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "month") return {
      kind: "calendar_month", month: "2026-10", days: [
        {date: "2026-10-01", materialized: false, has_content: false, captured_fact_count: 0, reference_count: 0},
      ],
    };
    return pending.promise;
  });

  const first = mounted.controller.openDay("2026-09-25");
  const second = mounted.controller.openDay("2026-09-25");
  await flush();
  assert.equal(calls.filter((call) => call.operation === "day").length, 1);

  pending.resolve({kind: "calendar_day", date: "2026-09-25", materialized: false, content: [], captures: [], references: []});
  await Promise.all([first, second]);
  assert.equal(mounted.controller.state.dayValue.date, "2026-09-25");
  assert.equal(mounted.elements.status.textContent, "");
});

test("only the newest Day request may update the visible state", async () => {
  const pending25 = deferred();
  const pending24 = deferred();
  const mounted = await mountCalendar(async ({operation, payload}) => {
    if (operation === "month") return {
      kind: "calendar_month", month: "2026-10", days: [
        {date: "2026-10-01", materialized: false, has_content: false, captured_fact_count: 0, reference_count: 0},
      ],
    };
    if (payload.date === "2026-09-25") return pending25.promise;
    if (payload.date === "2026-09-24") return pending24.promise;
    throw new Error("unexpected date");
  });

  const first = mounted.controller.openDay("2026-09-25");
  const second = mounted.controller.openDay("2026-09-24");
  pending24.resolve({kind: "calendar_day", date: "2026-09-24", materialized: false, content: [], captures: [], references: []});
  await second;
  assert.equal(mounted.controller.state.dayValue.date, "2026-09-24");
  assert.equal(mounted.elements.status.textContent, "");

  pending25.reject(new CalendarRequestError("stale failure"));
  await first;
  assert.equal(mounted.controller.state.dayValue.date, "2026-09-24");
  assert.equal(mounted.elements.status.textContent, "");
});

test("Calendar 7/3/1 views use month summaries, keep day details on demand, and return to the selected range", async () => {
  const calls = [];
  const monthFor = (month) => {
    const [year, monthNumber] = month.split("-").map(Number);
    const last = new Date(Date.UTC(year, monthNumber, 0)).getUTCDate();
    return {
      kind: "calendar_month", month,
      days: Array.from({length: last}, (_, index) => {
        const date = `${month}-${String(index + 1).padStart(2, "0")}`;
        return {date, materialized: index === 30, has_content: index === 30, captured_fact_count: index === 30 ? 2 : 0, reference_count: 0,
          previews: index === 30 ? [block("Primer fact"), block("Segundo fact"), block("Referencia visible")] : [], preview_total: index === 30 ? 5 : 0};
      }),
    };
  };
  const mounted = await mountCalendar(async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "month") return monthFor(payload.month);
    return {kind: "calendar_day", date: payload.date, materialized: true, content: [block("Dato real del día")], captures: [], references: []};
  });

  mounted.controller.state.rangeStart = "2026-10-30";
  mounted.elements.viewSelect.value = "7"; mounted.elements.viewSelect.emit("change");
  await new Promise((resolve) => setImmediate(resolve));
  await flush();
  assert.equal(mounted.elements.rangeView.hidden, false);
  assert.equal(mounted.elements.rangeGrid.children.length, 7);
  assert.equal(mounted.elements.rangeGrid.children[0].dataset.date, "2026-10-30");
  assert.equal(mounted.elements.rangeGrid.children[1].textContent.includes("Primer fact"), true);
  assert.equal(mounted.elements.rangeGrid.children[1].textContent.includes("Referencia visible"), true);
  assert.equal(mounted.elements.rangeGrid.children[1].querySelectorAll(".calendar-day-preview-more")[0].textContent, "+2 más");
  assert.deepEqual(calls.filter((item) => item.operation === "month").slice(-2).map((item) => item.payload.month), ["2026-10", "2026-11"]);

  mounted.elements.rangeGrid.children[1].click();
  await flush();
  assert.deepEqual(calls.at(-1), {operation: "day", payload: {date: "2026-10-31"}});
  assert.equal(mounted.elements.dayView.textContent.includes("Dato real del día"), true);
  mounted.elements.dayView.querySelector(".calendar-day-header").querySelector("button").click();
  await flush();
  assert.equal(mounted.elements.rangeView.hidden, false);
  assert.equal(mounted.elements.rangeGrid.children.length, 7);

  mounted.elements.viewSelect.value = "3"; mounted.elements.viewSelect.emit("change");
  await new Promise((resolve) => setImmediate(resolve));
  await flush();
  assert.equal(mounted.elements.rangeGrid.children.length, 3);
  mounted.elements.viewSelect.value = "1"; mounted.elements.viewSelect.emit("change");
  await new Promise((resolve) => setImmediate(resolve));
  await flush();
  assert.equal(mounted.elements.rangeGrid.children.length, 1);
  // The agenda request is bounded to the visible window; its failure keeps the Day range usable.
  assert.deepEqual(calls.filter((item) => item.operation === "schedule").map((item) => item.payload.day_count), [7, 7, 3, 1]);
});

test("Calendar range shows the role-based agenda with hours from the schedule projection", async () => {
  const calls = [];
  const mounted = await mountCalendar(async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "month") {
      return {kind: "calendar_month", month: payload.month, days: Array.from({length: 31}, (_, index) => ({
        date: `${payload.month}-${String(index + 1).padStart(2, "0")}`, materialized: false, has_content: false,
        captured_fact_count: 0, reference_count: 0,
      }))};
    }
    if (operation === "schedule") {
      return {kind: "calendar_schedule", start_date: payload.start_date, day_count: payload.day_count, timezone: "Europe/Paris", days: [
        {date: payload.start_date,
          all_day: [{note_id: "e2", note_type: "event", name: "Congreso", role: "occurrence", start_time: null, end_time: null}],
          timed: [
            {note_id: "e1", note_type: "event", name: "Dentista", role: "occurrence", start_time: "09:30", end_time: "10:15"},
            {note_id: "t1", note_type: "task", name: "Informe", role: "deadline", start_time: "12:00", end_time: null},
          ]},
      ]};
    }
    throw new Error(`unexpected ${operation}`);
  });
  mounted.controller.state.rangeStart = "2026-12-21";
  mounted.elements.viewSelect.value = "1"; mounted.elements.viewSelect.emit("change");
  await new Promise((resolve) => setImmediate(resolve));
  await flush();
  assert.deepEqual(calls.find((item) => item.operation === "schedule").payload, {start_date: "2026-12-21", day_count: 1});
  const rows = mounted.elements.rangeGrid.children[0].querySelectorAll(".calendar-agenda-item");
  assert.deepEqual(rows.map((row) => row.textContent), ["Todo el díaCongreso", "09:30–10:15Dentista", "12:00Fecha límite · Informe"]);
  assert.deepEqual(rows.map((row) => row.dataset.noteId), ["e2", "e1", "t1"]);
});


test("month refresh replaces previews and preserves SELF and fallback labels without opening a day", async () => {
  let changed = false;
  const calls = [];
  const mounted = await mountCalendar(async ({operation}) => {
    calls.push(operation);
    return validateCalendarResponse({kind: "calendar_month", month: "2026-10", days: [{
      date: "2026-10-01", materialized: true, has_content: true, captured_fact_count: 0, reference_count: 0,
      preview_total: 1, previews: [{kind: "list_item", segments: [
        {text: "Yo", target_id: "self", target_type: "person", identity_role: "self"},
        {text: changed ? " actualizado" : " antes"},
      ], reference_chips: [{mention: "Proyecto", status: "confirmed", target_id: "p", target_type: "project", target_name: "Proyecto"}]}],
    }]});
  });
  const first = mounted.elements.grid.querySelector(".calendar-day-cell");
  assert.ok(first.querySelector(".is-self"));
  assert.ok(first.querySelector(".calendar-fallback-reference"));
  assert.match(first.textContent, /antes/);
  changed = true;
  await mounted.controller.refresh();
  const after = mounted.elements.grid.querySelector(".calendar-day-cell");
  assert.match(after.textContent, /actualizado/);
  assert.doesNotMatch(after.textContent, /antes/);
  assert.deepEqual(calls, ["month", "month"]);
});

test("Kronos shows group labels inline and exposes membership controls only in edit mode", async () => {
  const content = {kind: "list_item", deletable: true, fact_locator: "group:0",
    segments: [{text: "Vi a mis amigos."}],
    reference_chips: [
      {reference_index: 0, role: "collection_member", group_id: "r1:1", mention: "mis amigos", status: "confirmed",
        target_id: "a", target_type: "person", target_name: "Ana"},
    ]};
  const mounted = await mountCalendar(async ({operation}) => operation === "month"
    ? {kind: "calendar_month", month: "2026-10", days: [{date:"2026-10-01", materialized:true, has_content:true, captured_fact_count:0, reference_count:0, previews:[content], preview_total:1}]}
    : validateCalendarResponse({kind: "calendar_day", date: "2026-10-01", materialized:true,
      mutation: {revision:2, source_hash:"a".repeat(64)}, content:[content], captures:[],references:[]}));
  const cell = mounted.elements.grid.querySelector(".calendar-day-cell");
  assert.equal(cell.querySelector(".fact-group-label").tagName, "span");
  assert.equal(cell.textContent.includes("Ana"), false);
  cell.click();
  await flush();
  assert.ok(mounted.elements.dayView.querySelector(".calendar-edit-toggle"));
  assert.equal(mounted.elements.dayView.querySelector(".fact-group-member-remove"), null);
  mounted.elements.dayView.querySelector(".calendar-edit-toggle").click();
  assert.ok(mounted.elements.dayView.querySelector(".fact-group-member-remove"));
  assert.ok(mounted.elements.dayView.querySelector(".fact-group-members").querySelector(".fact-group-member-add"));
});

test("a deferred Calendar sends no request until its first refresh", async () => {
  const requests = [];
  const month = {kind: "calendar_month", month: "2026-10", days: []};
  const mounted = await mountCalendar(async (request) => { requests.push(request.operation); return month; }, {deferInitialLoad: true});
  assert.deepEqual(requests, []);
  await mounted.controller.refresh();
  assert.deepEqual(requests, ["month"]);
});

test("Cronos has no separate Tasks view: a remembered Tasks choice opens the month and is forgotten", async () => {
  const requested = [];
  const mounted = await mountCalendar(async ({operation, payload}) => {
    requested.push(operation);
    if (operation === "month") return {kind: "calendar_month", month: payload.month, days: []};
    throw new Error(`unexpected ${operation}`);
  }, {preferences: {"odyssey.calendar.view": "tasks"}});
  assert.equal(mounted.controller.state.view, "month");
  assert.equal(mounted.preference.get("odyssey.calendar.view"), "month");
  assert.equal(mounted.elements.monthView.hidden, false);
  assert.ok(requested.includes("month") && !requested.includes("actionable"));
  // A stale option value (an old page) is ignored instead of leaving the person without a calendar.
  mounted.elements.viewSelect.value = "tasks"; mounted.elements.viewSelect.emit("change");
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(mounted.controller.state.view, "month");
  assert.equal(mounted.preference.get("odyssey.calendar.view"), "month");
  assert.ok(!requested.includes("actionable"));
});

test("fragment anchoring: word taps choose one unique free fragment, save it and undo it", async () => {
  const document = new FakeDocument();
  globalThis.document = document;
  const requests = [];
  const hash = "a".repeat(64);
  globalThis.fetch = async (_url, options) => {
    const body = JSON.parse(options.body);
    requests.push(body);
    if (body.operation === "query") return {ok: true, async json() {
      return notePage([summary("grace", "Grace")], body.mode);
    }};
    if (body.operation === "detail") return {ok: true, async json() {
      return {kind: "detail", note: summary("source", "Source"), body: "", body_blocks: [], links: [],
        mutation: {revision: 2, source_hash: "b".repeat(64)}};
    }};
    return {ok: true, async json() { return {kind: "mutation", operation: "reference_updated", note_id: "source", history: {status: "recorded"}}; }};
  };
  let saved = 0;
  try {
    // "Ada" is already a link: its word cannot be chosen.
    openFactReferenceEditor({noteId: "source", mutation: {revision: 1, source_hash: hash}, factLocator: "r:0",
      factText: "Ada vio a mi familia y a mi familia lejana.", reference: {span: true, taken: [[0, 3]]},
      onSaved: () => { saved += 1; }});
    await flush();
    const dialog = document.body.querySelector("dialog");
    const words = dialog.querySelectorAll(".fact-span-word");
    assert.equal(words[0].disabled, true);
    assert.equal(requests.length, 0);
    const next = dialog.querySelector(".fact-span-continue");
    words[3].click(); words[4].click(); // "mi familia" appears twice
    assert.match(dialog.querySelector(".fact-span-hint").textContent, /2 veces/);
    assert.equal(next.disabled, true);
    words[2].click(); words[4].click(); // "a mi familia," trimmed to "a mi familia" still repeats
    assert.equal(next.disabled, true);
    words[1].click(); words[4].click(); // "vio a mi familia" is unique
    assert.match(dialog.querySelector(".fact-span-hint").textContent, /una sola vez/);
    next.click();
    await flush();
    const results = dialog.querySelector(".note-reference-results");
    results.children[0].click();
    dialog.querySelector(".note-reference-save-group").click();
    await flush();
    const anchor = requests.find(r => r.operation === "anchor_fact_span");
    assert.deepEqual({...anchor, request_id: undefined}, {operation: "anchor_fact_span", note_id: "source",
      fact_locator: "r:0", mention: "vio a mi familia", target_id: "grace", expected_revision: 1,
      expected_source_hash: hash, request_id: undefined});
    assert.equal(saved, 1);
    const undo = document.body.querySelector(".fact-span-undo");
    undo.children[1].click();
    await flush(); await flush();
    const clear = requests.filter(r => r.operation === "anchor_fact_span")[1];
    assert.equal(clear.clear, true);
    assert.equal(clear.mention, "vio a mi familia");
    assert.equal(clear.expected_revision, 2);
    assert.equal(saved, 2);
  } finally {
    delete globalThis.fetch;
    delete globalThis.document;
  }
});

test("Captured that day shows one card per source note, its facts under one clickable header", async () => {
  const day = {
    kind: "calendar_day", date: "2026-10-01", materialized: true,
    content: [{kind: "paragraph", segments: [{text: "Compré una bici."}]}, {kind: "paragraph", segments: [{text: "Llovió por la tarde."}]}],
    captures: [
      {source: summary("marta", "Marta"), facts: [linkedBlock("Empezó en ", "Airbus", "airbus", "project"), block("Confirmó el horario.")]},
      {source: summary("trip", "Viaje a Roma", "project"), facts: [block("Reservado el hotel.")]},
      {source: summary("leo", "Leo"), facts: [block("Cumple 6 años.")]},
    ],
    references: [],
  };
  const mounted = await mountCalendar(async ({operation, payload}) => (operation === "month"
    ? {kind: "calendar_month", month: payload.month, days: []} : day));
  await mounted.controller.openDay("2026-10-01");
  await flush();
  const cards = mounted.elements.dayView.querySelectorAll(".calendar-capture-card");
  assert.equal(cards.length, 3);
  const headers = cards.map((card) => card.querySelector(".calendar-note-link"));
  assert.deepEqual(headers.map((header) => header.textContent), ["Marta", "Viaje a Roma", "Leo"]); // current order kept
  assert.ok(headers.every((header) => header.querySelector(".note-type")));
  // Marta's two facts sit under her single header; the name is not repeated per fact.
  assert.equal(cards[0].querySelectorAll(".calendar-note-link").length, 1);
  assert.equal(cards[0].querySelectorAll("li").length, 2);
  assert.ok(cards[0].querySelector(".calendar-inline-link")); // chips inside facts stay intact
  headers[1].click();
  assert.deepEqual(mounted.document.events.at(-1).detail, {note_id: "trip"});
  // The day's own content stays apart, outside any capture card.
  const content = mounted.elements.dayView.querySelectorAll(".calendar-blocks");
  assert.equal(content.length, 1);
  assert.equal(content[0].querySelectorAll("p").length, 2);
  assert.ok(cards.every((card) => card.querySelectorAll(".calendar-blocks").length === 0));
});

test("pending reference offers «Crear nueva nota»: proposed name and type, confirmation, Hermes WRITE, homonym notice and undo", async () => {
  const document = new FakeDocument();
  globalThis.document = document;
  const requests = [];
  globalThis.fetch = async (_url, options) => {
    const body = JSON.parse(options.body);
    requests.push(body);
    const answer = body.operation === "capabilities"
      ? {kind: "capabilities", fields: [], types: [
        {id: "person", name: "Person", managed_by: null, description: "A person.", properties: [], presentation: {names: {es: "Persona"}}},
        {id: "place", name: "Place", managed_by: null, description: "A place.", properties: [], presentation: {names: {es: "Lugar"}}},
        {id: "reminder", name: "Reminder", managed_by: "reminders", description: "A reminder.", properties: [], presentation: {}},
      ]}
      : body.operation === "create_note_for_reference"
        ? {kind: "mutation", operation: "note_created_for_reference", note_id: "new-tomeu", history: {status: "recorded"},
          message: "He creado la nota de Tomeu, pareja de Edurne, y la he enlazada al hecho.",
          details: {source_note_id: "source", created: {id: "new-tomeu", name: "Tomeu", type: "person"},
            request_id: body.request_id, undo: "reference_creation"}}
        : body.operation === "detail"
          ? {kind: "detail", note: summary("source", "Source"), body: "", body_blocks: [], links: [],
            mutation: {revision: 2, source_hash: "c".repeat(64)}}
          : body.operation === "undo_reference_creation"
            ? {kind: "mutation", operation: "reference_creation_undone", note_id: "source", history: {status: "recorded"}}
            : notePage([summary("tomeu-casals", "Tomeu")], body.mode);
    return {ok: true, async json() { return answer; }};
  };
  let saved = 0;
  try {
    openFactReferenceEditor({noteId: "source", mutation: {revision: 1, source_hash: "a".repeat(64)},
      factLocator: "fact-7", factText: "Cenamos con Edurne y su pareja Tomeu.",
      reference: {reference_index: 0, mention: "Tomeu", status: "pending", candidate_types: ["person"]},
      onSaved: () => { saved += 1; }});
    await flush();
    const dialog = document.body.querySelector("dialog");
    const section = dialog.querySelector(".note-reference-create");
    assert.ok(section);
    assert.equal(section.querySelector(".note-reference-create-fields").hidden, true);
    section.querySelector(".note-reference-create-open").click();
    await flush(); await flush();
    const name = section.querySelector(".note-reference-create-name");
    const type = section.querySelector(".note-reference-create-type");
    assert.equal(name.value, "Tomeu");
    assert.equal(type.value, "person");
    assert.deepEqual(type.children.map(option => option.value), ["", "person", "place"]);
    const hint = section.querySelector(".note-reference-create-hint").textContent;
    assert.match(hint, /«Tomeu»/);
    assert.match(hint, /Ya existe/);
    assert.equal(requests.some(r => r.operation === "create_note_for_reference"), false);
    section.querySelector(".note-reference-create-confirm").click();
    await flush();
    const create = requests.find(r => r.operation === "create_note_for_reference");
    assert.deepEqual(create.new_note, {type: "person", name: "Tomeu"});
    assert.equal(create.reference_index, 0);
    assert.equal(create.expected_revision, 1);
    // The person's visible request goes with the confirmation: Hermes completes the note.
    assert.match(create.message, /«Tomeu» \(Persona\)/);
    assert.equal(document.body.querySelector("dialog"), null);
    assert.equal(saved, 1);
    const toast = document.body.querySelector(".fact-span-undo");
    assert.match(toast.textContent, /pareja de Edurne/);
    toast.querySelector("button").click();
    await flush(); await flush();
    const undo = requests.find(r => r.operation === "undo_reference_creation");
    assert.deepEqual(Object.keys(undo).sort(), ["creation_request_id", "operation", "request_id"]);
    assert.equal(undo.creation_request_id, create.request_id);
    assert.equal(saved, 2);
  } finally {
    delete globalThis.fetch;
    delete globalThis.document;
  }
});

test("«Crear nueva nota» is not offered for group or confirmed references", async () => {
  const document = new FakeDocument();
  globalThis.document = document;
  globalThis.fetch = async (_url, options) => ({ok: true, async json() { return notePage([], JSON.parse(options.body).mode); }});
  try {
    openFactReferenceEditor({noteId: "source", mutation: {revision: 1, source_hash: "a".repeat(64)},
      factLocator: "fact-8", reference: {reference_index: 0, mention: "los primos", status: "pending", group_id: "g1"}});
    await flush();
    assert.equal(document.body.querySelector("dialog").querySelector(".note-reference-create"), null);
  } finally {
    delete globalThis.fetch;
    delete globalThis.document;
  }
});
