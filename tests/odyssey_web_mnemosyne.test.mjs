import assert from "node:assert/strict";
import test from "node:test";

import {mnemosynePanel, resetMnemosyne} from "../odyssey_web/mnemosyne.js";
import {NATIVE_AGENTS, olimpoAction} from "../odyssey_web/notes.js";
import {uiText} from "../odyssey_web/ui-text.js";

class FakeElement {
  constructor(tagName) {
    Object.assign(this, {tagName, children: [], dataset: {}, className: "", disabled: false, hidden: false, value: "", _text: "", _listeners: new Map()});
  }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map((child) => child.textContent).join(""); }
  append(...nodes) { for (const node of nodes) { node.parentNode = this; this.children.push(node); } }
  addEventListener(type, listener) { this._listeners.set(type, listener); }
  emit(type) { this._listeners.get(type)?.({preventDefault() {}, currentTarget: this}); }
  setAttribute(name, value) { this[name] = value; }
  all(predicate) { return this.children.flatMap((child) => [...(predicate(child) ? [child] : []), ...(child.all?.(predicate) ?? [])]); }
  byClass(name) { return this.all((child) => (child.className ?? "").split(" ").includes(name)); }
  button(label) { return this.all((child) => child.tagName === "button" && child.textContent === label)[0]; }
}

class FakeDocument {
  constructor() { this.events = []; this.documentElement = {lang: "es"}; }
  createElement(tagName) { return new FakeElement(tagName); }
  dispatchEvent(event) { this.events.push(event); return true; }
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const t = (key, values) => uiText(key, values, {documentElement: {lang: "es"}});
const STEPS = ["several_daily", "twice_daily", "daily", "every_2_days", "every_3_days", "every_4_days", "every_5_days", "weekly", "fortnightly", "monthly"];
const SETTINGS = {enabled: false, step: "every_2_days", max_messages_per_week: 2, quiet_hours: {start: "22:00", end: "08:00"}, paused_until: null, push: false};
const MESSAGE = {message_id: "m-1", kind: "question", text: "¿Qué tal le va a Ana en el trabajo nuevo?", status: "open"};

function harness(state, {devicePush = null} = {}) {
  const calls = [];
  const request = async (operation, payload) => {
    calls.push([operation, payload]);
    if (operation === "mnemosyne_state") return {kind: operation, ...state};
    if (operation === "mnemosyne_settings") { state.settings = {...state.settings, ...payload.changes}; return {kind: operation, settings: state.settings}; }
    if (operation === "mnemosyne_dismiss") return {kind: operation, status: "ignored"};
    if (operation === "mnemosyne_answer") return {kind: operation, conversation_id: "mnemo-answer-1", response: {}};
    if (operation === "mnemosyne_read") return {kind: operation, read: 1};
    throw new Error(operation);
  };
  const documentImpl = new FakeDocument();
  let panel;
  const render = () => { panel = mnemosynePanel(documentImpl, {request, rerender: render, devicePush}); return panel; };
  return {calls, documentImpl, render, get panel() { return panel; }};
}

test("Mnemósine's sheet offers talking with her (@Mnemósine) and keeps her panel apart (27/12)", () => {
  const agent = NATIVE_AGENTS.find((item) => item.id === "mnemosyne");
  assert.ok(agent);
  assert.deepEqual(olimpoAction(agent), {kind: "talk", speaker: "mnemosyne"});
  assert.equal(agent.panel, "mnemosyne"); // the automation is enabled in the panel, not by talking
});

test("opting in needs an explicit consent and says when the server runs no activations", async () => {
  resetMnemosyne();
  const h = harness({settings: {...SETTINGS}, messages: [], steps: STEPS, executor: false, push_available: false});
  h.render();
  await tick();
  assert.deepEqual(h.calls, [["mnemosyne_state", {}]]);
  assert.equal(h.panel.byClass("mnemosyne-notice")[0].textContent, t("mnemosyne.executorOff"));
  h.panel.button(t("mnemosyne.enable")).emit("click");
  assert.match(h.panel.byClass("mnemosyne-consent")[0].textContent, /como mucho 2 mensajes por semana/u);
  assert.equal(h.calls.length, 1); // nothing changes before the consent
  h.panel.button(t("mnemosyne.consent.accept")).emit("click");
  await tick();
  assert.deepEqual(h.calls.at(-1), ["mnemosyne_settings", {changes: {enabled: true}}]);
  assert.ok(h.panel.byClass("mnemosyne-slider")[0]);
});

test("the slider, cap, pause and push change only the person's settings", async () => {
  resetMnemosyne();
  const h = harness({settings: {...SETTINGS, enabled: true}, messages: [], steps: STEPS, executor: true, push_available: false});
  h.render();
  await tick();
  const slider = h.panel.byClass("mnemosyne-slider")[0];
  assert.equal(slider.max, "9"); assert.equal(slider.value, "3");
  slider.value = "7"; slider.emit("input");
  assert.equal(h.panel.byClass("mnemosyne-step")[0].textContent, t("mnemosyne.step.weekly"));
  slider.emit("change");
  await tick();
  assert.deepEqual(h.calls.at(-1), ["mnemosyne_settings", {changes: {step: "weekly"}}]);
  const cap = h.panel.byClass("mnemosyne-cap")[0];
  cap.value = "20"; cap.emit("change");
  assert.notEqual(h.calls.at(-1)[1].changes.max_messages_per_week, 20); // out of range: not sent
  cap.value = "1"; cap.emit("change");
  await tick();
  assert.deepEqual(h.calls.at(-1), ["mnemosyne_settings", {changes: {max_messages_per_week: 1}}]);
  const push = h.panel.all((child) => child.type === "checkbox")[0];
  assert.equal(push.disabled, true); // no Web Push on this server: never offered
  h.panel.button(t("mnemosyne.pause.7")).emit("click");
  await tick();
  const until = Date.parse(h.calls.at(-1)[1].changes.paused_until);
  assert.ok(until > Date.now() + 6 * 86400000 && until < Date.now() + 8 * 86400000);
  assert.ok(h.panel.button(t("mnemosyne.resume")));
});

test("a message offers Responder, Ahora no, No preguntar sobre esto and Pausar; the reply goes to Hermes", async () => {
  resetMnemosyne();
  const h = harness({settings: {...SETTINGS, enabled: true}, messages: [MESSAGE], steps: STEPS, executor: true, push_available: true});
  h.render();
  await tick();
  const card = h.panel.byClass("mnemosyne-message")[0];
  assert.equal(card.byClass("mnemosyne-message-text")[0].textContent, MESSAGE.text);
  assert.deepEqual(card.byClass("mnemosyne-actions")[0].children.map((button) => button.textContent),
    [t("mnemosyne.answer"), t("mnemosyne.later"), t("mnemosyne.omit"), t("mnemosyne.pauseWeek")]);
  card.button(t("mnemosyne.later")).emit("click");
  await tick();
  assert.deepEqual(h.calls.find(([operation]) => operation === "mnemosyne_dismiss"), ["mnemosyne_dismiss", {message_id: "m-1", how: "ignore"}]);
  h.panel.byClass("mnemosyne-message")[0].button(t("mnemosyne.omit")).emit("click");
  await tick();
  assert.deepEqual(h.calls.filter(([operation]) => operation === "mnemosyne_dismiss").at(-1)[1], {message_id: "m-1", how: "omit"});
  h.panel.byClass("mnemosyne-message")[0].button(t("mnemosyne.pauseWeek")).emit("click");
  await tick();
  assert.deepEqual(h.calls.filter(([operation]) => operation === "mnemosyne_dismiss").at(-1)[1], {message_id: "m-1", how: "pause", days: 7});
  h.panel.byClass("mnemosyne-message")[0].button(t("mnemosyne.answer")).emit("click");
  const area = h.panel.byClass("mnemosyne-answer")[0];
  area.value = "  Muy bien, está contenta.  ";
  h.panel.button(t("mnemosyne.send")).emit("click");
  await tick(); await tick();
  const [, payload] = h.calls.find(([operation]) => operation === "mnemosyne_answer");
  assert.equal(payload.message, "Muy bien, está contenta.");
  assert.equal(payload.message_id, "m-1");
  assert.match(payload.request_id, /^mnemo-[a-f0-9]+$/u);
  assert.deepEqual(h.documentImpl.events.map((event) => [event.type, event.detail]),
    [["odyssey:navigate", {view: "chat"}], ["odyssey:open-conversation", {conversation_id: "mnemo-answer-1"}]]);
});

test("every Mnemósine text exists in the four interface languages", () => {
  // Each language has its own entry (some words coincide, as «Cada mes» in Catalan and Spanish).
  const keys = ["mnemosyne.consent.text", "mnemosyne.executorOff", "mnemosyne.later", "mnemosyne.omit", "olimpo.agent.mnemosyne.name", ...STEPS.map((step) => `mnemosyne.step.${step}`)];
  for (const lang of ["es", "ca", "fr", "en"]) {
    for (const key of keys) {
      const text = uiText(key, {count: 2}, {documentElement: {lang}});
      assert.notEqual(text, key, `${lang}:${key}`);
    }
  }
});

// 27/12/2026 (Edgar): state, next check from the scheduler, last review, saved feedback, texts.
import {ADDRESSABLE_AGENTS, parseAgentMention, portraitUrl, speakerIdentity} from "../odyssey_web/speaker-identities.js";

test("the panel shows her state, the scheduler's next review (no promised message) and the last one", async () => {
  resetMnemosyne();
  const schedule = {status: "active", times: ["19:00"], timezone: "Europe/Madrid", next_check: "2026-12-27T19:00:00+01:00", last_check: {at: "2026-12-26T19:00:00+01:00", outcome: "silent:nothing_new"}};
  const h = harness({settings: {...SETTINGS, enabled: true, push: true}, messages: [{...MESSAGE, status: "rejected"}], steps: STEPS, executor: true, push_available: true, schedule});
  h.render();
  await tick();
  assert.equal(h.panel.byClass("mnemosyne-badge")[0].textContent, t("mnemosyne.status.active"));
  assert.match(h.panel.byClass("mnemosyne-next")[0].textContent, /^Próxima revisión: /u);
  assert.equal(h.panel.byClass("mnemosyne-hint").some((node) => node.textContent === t("mnemosyne.nextCheck.hint")), true);
  assert.match(h.panel.byClass("mnemosyne-last")[0].textContent, new RegExp(t("mnemosyne.outcome.silent"), "u"));
  assert.equal(h.panel.byClass("mnemosyne-schedule")[0].textContent, "Horario: 19:00 (Europe/Madrid)");
  assert.equal(h.panel.byClass("mnemosyne-talk-hint")[0].textContent, t("mnemosyne.talkHint"));
  const toggle = h.panel.byClass("mnemosyne-switch")[0];
  assert.equal(toggle.role, "switch"); assert.equal(toggle.checked, true); assert.equal(toggle.disabled, false);
  assert.equal(h.panel.byClass("mnemosyne-feedback")[0].textContent, t("mnemosyne.feedback.rejected"));
  for (const status of ["paused", "disabled"]) {
    resetMnemosyne();
    const other = harness({settings: {...SETTINGS, enabled: status !== "disabled"}, messages: [], steps: STEPS, executor: true, push_available: true, schedule: {...schedule, status, next_check: null, last_check: null}});
    other.render(); await tick();
    assert.equal(other.panel.byClass("mnemosyne-badge")[0].textContent, t(`mnemosyne.status.${status}`));
    assert.equal(other.panel.byClass("mnemosyne-last")[0].textContent, t("mnemosyne.lastCheck.none"));
  }
});

test("saving a feedback says so", async () => {
  resetMnemosyne();
  const h = harness({settings: {...SETTINGS, enabled: true}, messages: [MESSAGE], steps: STEPS, executor: true, push_available: true});
  h.render(); await tick();
  h.panel.byClass("mnemosyne-message")[0].button(t("mnemosyne.omit")).emit("click");
  await tick(); await tick();
  assert.equal(h.panel.byClass("mnemosyne-saved")[0].textContent, t("mnemosyne.feedbackSaved"));
});

test("every Mnemósine text exists in ca, es, fr and en (no obsolete «not available» in her sheet)", () => {
  const keys = ["olimpo.sheet.mnemosyne.memory", "olimpo.sheet.mnemosyne.can", "olimpo.sheet.mnemosyne.about", "mnemosyne.talkHint",
    ...STEPS.map((step) => `mnemosyne.step.${step}`), ...["active", "paused", "disabled"].map((s) => `mnemosyne.status.${s}`),
    "mnemosyne.nextCheck", "mnemosyne.lastCheck", "mnemosyne.notifications", "mnemosyne.feedbackSaved"];
  for (const lang of ["ca", "es", "fr", "en"]) {
    for (const key of keys) {
      const text = uiText(key, {when: "x", outcome: "y"}, {documentElement: {lang}});
      assert.ok(text && text !== key, `${lang} ${key}`);
    }
    assert.notEqual(uiText("olimpo.sheet.mnemosyne.can", {}, {documentElement: {lang}}), uiText("olimpo.sheet.notYet", {}, {documentElement: {lang}}));
  }
});

test("her portrait, identity and @Mnemósine use the generic registries", () => {
  assert.equal(portraitUrl("mnemosyne"), "./portraits/mnemosyne-avatar.webp");
  assert.equal(portraitUrl("mnemosyne", {card: true}), "./portraits/mnemosyne.webp");
  assert.equal(speakerIdentity("mnemosyne", "ca").name, "Mnemòsine");
  assert.ok(ADDRESSABLE_AGENTS.includes("mnemosyne"));
  for (const handle of ["@Mnemósine", "@mnemosine", "@Mnémosyne", "@Mnemosyne"]) {
    const parsed = parseAgentMention(`${handle} ¿qué recuerdas de mi hermana?`);
    assert.equal(parsed.agent, "mnemosyne", handle);
    assert.equal(parsed.request, "¿qué recuerdas de mi hermana?");
  }
});

// After the first real activation (27/12/2026): the push switch was on and no device had ever been
// subscribed; her note could not be answered; opening her sheet did not read her messages.
test("with her notices on, the sheet shows this device's own subscription control", async () => {
  resetMnemosyne();
  const control = new FakeElement("div"); control.className = "reminder-push";
  let built = 0;
  const h = harness({settings: {...SETTINGS, enabled: true, push: true}, messages: [], steps: STEPS, executor: true, push_available: true},
    {devicePush: () => { built += 1; return control; }});
  h.render();
  await tick();
  assert.equal(built, 1);
  const device = h.panel.byClass("mnemosyne-device")[0];
  assert.ok(device && device.children.includes(control));
  assert.equal(device.byClass("mnemosyne-hint")[0].textContent, t("mnemosyne.device.hint"));
  assert.equal(h.panel.byClass("mnemosyne-field-label").some((l) => l.textContent === t("mnemosyne.notifications")), true);
  resetMnemosyne();
  const off = harness({settings: {...SETTINGS, enabled: true, push: false}, messages: [], steps: STEPS, executor: true, push_available: true},
    {devicePush: () => control});
  off.render();
  await tick();
  assert.equal(off.panel.byClass("mnemosyne-device").length, 0);
});

test("a note she left can be answered, and seeing her messages reads them", async () => {
  resetMnemosyne();
  const note = {message_id: "m-2", kind: "reminder_note", text: "El 3 es el bautizo de Tomás.", status: "sent"};
  const h = harness({settings: {...SETTINGS, enabled: true}, messages: [note], steps: STEPS, executor: true, push_available: false});
  h.render();
  await tick();
  assert.deepEqual(h.calls.map(([operation]) => operation), ["mnemosyne_state", "mnemosyne_read"]);
  const card = h.panel.byClass("mnemosyne-message")[0];
  assert.ok(card.button(t("mnemosyne.answer")));
  assert.equal(card.button(t("mnemosyne.later")), undefined); // «later» is for a question
  card.button(t("mnemosyne.answer")).emit("click");
  const area = h.panel.byClass("mnemosyne-answer")[0];
  area.value = "Sí, ya tengo el regalo.";
  h.panel.button(t("mnemosyne.send")).emit("click");
  await tick();
  assert.ok(h.calls.some(([operation, payload]) => operation === "mnemosyne_answer" && payload.message_id === "m-2" && payload.message === "Sí, ya tengo el regalo."));
  resetMnemosyne();
  const read = harness({settings: {...SETTINGS, enabled: true}, messages: [{...note, read_at: "2026-12-27T19:05:00+01:00"}], steps: STEPS, executor: true, push_available: false});
  read.render();
  await tick();
  assert.deepEqual(read.calls.map(([operation]) => operation), ["mnemosyne_state"]);
});
