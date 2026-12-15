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

async function mountCalendar(requestCalendar) {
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
  const preference = new Map();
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
    .replace('import {uiText as t} from "./ui-text.js";', "const {uiText: t} = globalThis.__odysseyTestUiText;");
  const {mountCalendar: mount} = await import(
    `data:text/javascript;base64,${Buffer.from(`${testable}\n// fixture ${fixtureNumber += 1}`).toString("base64")}`,
  );
  const controller = mount(root);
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
  assert.equal(calls.some((item) => item.operation === "schedule"), false);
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
