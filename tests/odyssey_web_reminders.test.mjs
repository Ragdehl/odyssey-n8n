import assert from "node:assert/strict";
import test from "node:test";

class FakeText { constructor(value) { this.textContent = String(value); this.parentNode = null; } remove() {} }
class FakeElement {
  constructor(tagName) { this.tagName = tagName; this.children = []; this.dataset = {}; this.className = ""; this.hidden = false; this._text = ""; this._listeners = new Map(); this.parentNode = null; }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  append(...nodes) { for (const node of nodes) { node.parentNode = this; this.children.push(node); } }
  replaceChildren(...nodes) { this._text = ""; this.children = []; this.append(...nodes); }
  querySelectorAll(selector) {
    const out = [];
    for (const child of this.children) {
      if (!(child instanceof FakeElement)) continue;
      const hit = selector.startsWith(".") ? child.className.split(" ").includes(selector.slice(1)) : child.tagName === selector;
      if (hit) out.push(child);
      out.push(...child.querySelectorAll(selector));
    }
    return out;
  }
  addEventListener(type, listener) { this._listeners.set(type, listener); }
  click() { this._listeners.get("click")?.({preventDefault() {}}); }
  setAttribute(name, value) { this[name] = value; }
}
class FakeDocument {
  constructor() { this.documentElement = {lang: "es"}; this.listeners = new Map(); this.events = []; this.visibilityState = "visible"; }
  createElement(tag) { return new FakeElement(tag); }
  createTextNode(value) { return new FakeText(value); }
  addEventListener(type, listener) { this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]); }
  dispatchEvent(event) { this.events.push(event.type); for (const l of this.listeners.get(event.type) ?? []) l(event); return true; }
}
globalThis.document = new FakeDocument();
globalThis.CustomEvent = class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
const {createReminderPanel, localInputToInstant, mountReminderNotifier, reminderPropertyValue, requestReminders} = await import("../odyssey_web/reminders.js");

const flush = () => new Promise((resolve) => setImmediate(resolve));

test("client posts bounded operations and surfaces the runtime detail on errors", async () => {
  const calls = [];
  const ok = await requestReminders({operation: "fires", payload: {hours: 0}, fetchImpl: async (url, init) => {
    calls.push([url, JSON.parse(init.body)]);
    return {ok: true, json: async () => ({kind: "reminder_fires", fires: []})};
  }});
  assert.deepEqual(calls, [["/api/reminders", {operation: "fires", hours: 0}]]);
  assert.equal(ok.kind, "reminder_fires");
  await assert.rejects(
    requestReminders({operation: "create", fetchImpl: async () => ({ok: false, json: async () => ({error: "invalid reminder request", detail: "reminder needs at least one offset"})})}),
    (error) => error.detail === "reminder needs at least one offset",
  );
  await assert.rejects(requestReminders({operation: "delete"}));
});

test("local date-time input becomes an offset-aware instant in the browser zone", () => {
  const value = localInputToInstant("2026-12-20T09:00");
  assert.match(value, /^2026-12-20T09:00:00[+-]\d{2}:\d{2}$/);
  assert.equal(new Date(value).getHours(), 9);
  assert.equal(localInputToInstant("20/12/2026 9:00"), null);
});

test("note panel anchors to a date property with an explicit time and lists only its reminders", async () => {
  const requests = [];
  const stored = [
    {id: "r1", text: "Del informe", anchor: {kind: "note", note_id: "t1", property: "deadline_at"}, offsets: ["-PT1H"],
      recurrence: null, links: [], link_names: {}, revision: 1, next_fire_at: "2026-12-21T17:00:00+01:00", anchor_note_name: "Informe"},
    {id: "r2", text: "Otro", anchor: {kind: "absolute", at: "2026-12-22T09:00:00+01:00"}, offsets: ["PT0S"],
      recurrence: null, links: ["p9"], link_names: {}, revision: 1, next_fire_at: null},
  ];
  const request = async ({operation, payload}) => {
    requests.push({operation, payload});
    return operation === "list" ? {kind: "reminder_list", reminders: stored} : {kind: "reminder", reminder: stored[0]};
  };
  const panel = createReminderPanel({request, context: {noteId: "t1", noteName: "Informe", temporalProperties: [
    {id: "target_date", label: "Fecha objetivo", kind: "date", value: "2026-12-23"},
  ]}});
  await flush();
  assert.deepEqual(panel.querySelectorAll(".reminder-row").map((row) => row.dataset.reminderId), ["r1"]);
  const [form] = panel.querySelectorAll(".reminder-form");
  const [text] = form.querySelectorAll(".reminder-input-text");
  const [anchor] = form.querySelectorAll(".reminder-anchor");
  const [time] = form.querySelectorAll(".reminder-input-time");
  const boxes = form.querySelectorAll("input").filter((input) => input.name === "offset");
  text.value = "Entregar"; anchor.value = "note:target_date";
  anchor._listeners.get("change")();
  assert.equal(time.hidden, false);
  boxes.find((box) => box.value === "-P1D").checked = true;
  await form.onsubmit({preventDefault() {}});
  assert.ok(panel.textContent.includes("indica a qué hora"), "a date anchor needs an explicit time");
  time.value = "08:30";
  await form.onsubmit({preventDefault() {}});
  const created = requests.find((item) => item.operation === "create").payload.reminder;
  assert.deepEqual(created.anchor, {kind: "note", note_id: "t1", property: "target_date", time: "08:30"});
  assert.deepEqual(created.offsets, ["PT0S", "-P1D"]);
  assert.equal(created.recurrence, null);
  assert.deepEqual(created.links, []);
});

test("notifier shows due fires and marks snooze and delivery", async () => {
  const marks = [];
  let fires = [{reminder_id: "r1", key: "k1", fire_at: "2026-12-19T10:30:00+01:00", text: "Llamar al taller", links: [], link_names: {}, snoozed: false, due: true},
    {reminder_id: "r2", key: "k2", fire_at: "2026-12-19T12:00:00+01:00", text: "Futuro", links: [], link_names: {}, snoozed: false, due: false}];
  const container = new FakeElement("div");
  const request = async ({operation, payload}) => {
    if (operation === "mark") { marks.push(payload); fires = []; return {kind: "reminder_fire_marked"}; }
    return {kind: "reminder_fires", fires};
  };
  const notifier = mountReminderNotifier(container, {request, intervalMs: 3_600_000});
  await flush();
  assert.equal(container.hidden, false);
  assert.deepEqual(container.querySelectorAll(".reminder-alert").map((card) => card.children[0].textContent), ["Llamar al taller"]);
  const snooze = container.querySelectorAll(".reminder-action").find((button) => button.textContent === "Posponer 10 min");
  snooze.click();
  await flush();
  assert.deepEqual(marks, [{id: "r1", key: "k1", state: "snoozed", snooze_minutes: 10}]);
  assert.equal(container.hidden, true);
  notifier.stop();
});

test("offsets and recurrence rules are described in words", async () => {
  const {describeOffset, describeRecurrence} = await import("../odyssey_web/reminders.js");
  globalThis.document = {documentElement: {lang: "es"}};
  try {
    assert.equal(describeOffset("-PT1H"), "1 h antes");
    assert.equal(describeOffset("-P1M"), "1 mes antes");
    assert.equal(describeOffset("-P1DT2H"), "1 día 2 horas antes");
    assert.equal(describeOffset("PT30M"), "30 minutos después");
    assert.equal(describeRecurrence({frequency: "monthly", weekdays: ["fr"], ordinal: -1}), "Cada mes (último viernes)");
    assert.equal(describeRecurrence({frequency: "monthly", month_day: -1}), "Cada mes (último día)");
    assert.equal(describeRecurrence({frequency: "yearly"}), "Cada año");
    assert.equal(describeRecurrence({frequency: "weekly", interval: 2, weekdays: ["mo", "th"]}), "Cada 2 semanas (lunes, jueves)");
    globalThis.document = {documentElement: {lang: "en"}};
    assert.equal(describeOffset("-P1M"), "1 month before");
    assert.equal(describeRecurrence({frequency: "monthly", weekdays: ["fr"], ordinal: -1}), "Every month (last Friday)");
  } finally {
    delete globalThis.document;
  }
});

test("a Reminder note's stored values read as text in Hades, recurrence in one row", () => {
  globalThis.document = new FakeDocument();
  assert.equal(reminderPropertyValue("reminder_offsets", ["-PT1H", "PT0S"]), "1 h antes, En el momento");
  assert.equal(reminderPropertyValue("reminder_status", "cancelled"), "Cancelado");
  const props = {recurrence_frequency: "weekly", recurrence_weekdays: ["mo"]};
  assert.match(reminderPropertyValue("recurrence_frequency", "weekly", props), /Cada semana/);
  assert.equal(reminderPropertyValue("recurrence_weekdays", ["mo"], props), "");
  assert.equal(reminderPropertyValue("anchor_property", "deadline_at"), "");
  assert.equal(reminderPropertyValue("about", ["p1"]), null);  // links render as note chips
  assert.ok(!/T\d\d:/.test(reminderPropertyValue("remind_at", "2026-12-24T16:00:00+01:00")));
});

test("inside its note the panel shows only the controls, never the text again", async () => {
  globalThis.document = new FakeDocument();
  const stored = [{id: "r1", text: "Hablar con Rita", anchor: {kind: "absolute", at: "2026-12-24T17:40:00+01:00"}, offsets: ["PT0S"],
    recurrence: null, links: [], link_names: {}, revision: 1, status: "active", next_fire_at: "2026-12-24T17:40:00+01:00"}];
  const request = async ({operation}) => (operation === "list" ? {kind: "reminder_list", reminders: stored} : {});
  const panel = createReminderPanel({request, context: {reminderId: "r1", controlsOnly: true}});
  await flush();
  const [row] = panel.querySelectorAll(".reminder-row");
  assert.equal(row.querySelectorAll(".reminder-text").length, 0);
  assert.ok(row.textContent.includes("Próximo aviso"));
  assert.equal(row.querySelectorAll("button").length, 2);  // edit and cancel
  stored[0].status = "cancelled";
  const cancelled = createReminderPanel({request, context: {reminderId: "r1", controlsOnly: true}});
  await flush();
  assert.equal(cancelled.querySelectorAll(".reminder-row")[0].querySelectorAll("button").length, 0);
});

test("a pending reference is confirmed by the user, never chosen for them", async () => {
  globalThis.document = new FakeDocument();
  const stored = [{id: "r1", text: "Hablar con Rita", anchor: {kind: "absolute", at: "2026-12-24T17:40:00+01:00"}, offsets: ["PT0S"],
    recurrence: null, links: [], link_names: {}, revision: 3, status: "active", next_fire_at: null,
    pending_links: [{mention: "Rita", candidate_ids: ["margarita-bonet"]}], candidate_names: {"margarita-bonet": "Margarita Bonet"}}];
  const calls = [];
  const request = async ({operation, payload}) => {
    calls.push([operation, payload]);
    return operation === "list" ? {kind: "reminder_list", reminders: stored} : {};
  };
  const panel = createReminderPanel({request, context: {reminderId: "r1", controlsOnly: true}});
  await flush();
  const [pending] = panel.querySelectorAll(".reminder-pending");
  assert.ok(pending.textContent.includes("Por identificar: «Rita»"));
  const [confirm, none] = pending.querySelectorAll("button");
  assert.equal(confirm.textContent, "Es Margarita Bonet");
  assert.equal(none.textContent, "Ninguna de estas");
  confirm.click();
  await flush();
  assert.deepEqual(calls.find(([operation]) => operation === "update")[1],
    {id: "r1", revision: 3, changes: {links: ["margarita-bonet"], pending_links: []}});
  calls.length = 0;
  none.click();
  await flush();
  assert.deepEqual(calls.find(([operation]) => operation === "update")[1],
    {id: "r1", revision: 3, changes: {links: [], pending_links: []}});
});
