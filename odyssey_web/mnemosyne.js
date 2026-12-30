// Mnemósine's panel in its Olimpo sheet (26/12/2026; design: docs/architecture/mnemosyne-design.md).
// The person opts in with an explicit consent, chooses how often it looks (a discrete slider), its weekly
// message cap, quiet hours, a pause and push notices, and answers or dismisses its messages. Everything goes
// through the runtime's mnemosyne_* operations; this module stores nothing and decides nothing.
import {uiText as t} from "./ui-text.js";

export const MNEMOSYNE_PAUSE_DAYS = Object.freeze([1, 7, 14]);

const view = {state: null, loading: false, error: null, busy: false, consenting: false, answering: null, notice: null};

/** Forget what was loaded (another account, or a language change). */
export function resetMnemosyne() {
  Object.assign(view, {state: null, loading: false, error: null, busy: false, consenting: false, answering: null, notice: null});
}

function el(documentImpl, tag, className = "", text = undefined) {
  const node = documentImpl.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function button(documentImpl, label, onClick, {kind = "", disabled = false} = {}) {
  const node = el(documentImpl, "button", `mnemosyne-button${kind ? ` ${kind}` : ""}`, label);
  node.type = "button";
  node.disabled = disabled || view.busy;
  node.addEventListener("click", onClick);
  return node;
}

function clientRequestId() {
  const bytes = new Uint8Array(8);
  globalThis.crypto?.getRandomValues?.(bytes);
  return `mnemo-${[...bytes].map((value) => value.toString(16).padStart(2, "0")).join("") || Date.now()}`;
}

async function call(request, operation, payload, rerender) {
  view.busy = true; view.error = null; rerender();
  try {
    return await request(operation, payload);
  } catch {
    view.error = t("mnemosyne.error");
    return null;
  } finally {
    view.busy = false;
  }
}

export async function loadMnemosyne(request, rerender) {
  if (view.loading || typeof request !== "function") return;
  view.loading = true;
  try {
    view.state = await request("mnemosyne_state", {});
    view.error = null;
    // Seeing her messages here reads them (it does not answer them).
    if (view.state?.messages?.some((message) => !message.read_at)) void request("mnemosyne_read", {}).catch(() => {});
  } catch {
    view.error = t("mnemosyne.error");
  } finally {
    view.loading = false;
  }
  rerender();
}

async function change(request, changes, rerender) {
  const result = await call(request, "mnemosyne_settings", {changes}, rerender);
  if (result?.settings && view.state) view.state = {...view.state, settings: result.settings};
  rerender();
}

async function dismiss(request, message, how, rerender, days = 0) {
  const result = await call(request, "mnemosyne_dismiss", {message_id: message.message_id, how, ...(how === "pause" ? {days} : {})}, rerender);
  if (result) { view.notice = t("mnemosyne.feedbackSaved"); await loadMnemosyne(request, rerender); } else rerender();
}

async function answer(request, message, text, rerender, documentImpl) {
  const result = await call(request, "mnemosyne_answer", {message_id: message.message_id, message: text, request_id: clientRequestId()}, rerender);
  if (result?.conversation_id) {
    view.answering = null;
    // The reply is the person's own message to Hermes, in its own conversation: show it there.
    documentImpl.dispatchEvent(new CustomEvent("odyssey:navigate", {detail: {view: "chat"}}));
    documentImpl.dispatchEvent(new CustomEvent("odyssey:open-conversation", {detail: {conversation_id: result.conversation_id}}));
  }
  await loadMnemosyne(request, rerender);
}

function consentBlock(documentImpl, request, rerender, settings) {
  const block = el(documentImpl, "div", "mnemosyne-consent");
  block.append(
    el(documentImpl, "p", "", t("mnemosyne.consent.text", {count: settings.max_messages_per_week})),
    button(documentImpl, t("mnemosyne.consent.accept"), () => { view.consenting = false; void change(request, {enabled: true}, rerender); }, {kind: "primary"}),
    button(documentImpl, t("mnemosyne.cancel"), () => { view.consenting = false; rerender(); }),
  );
  return block;
}

function when(iso, documentImpl) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const lang = documentImpl?.documentElement?.lang || undefined;
  return date.toLocaleString(lang, {weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
}

function outcomeLabel(outcome) {
  const kind = String(outcome ?? "");
  return t(kind.startsWith("message") ? "mnemosyne.outcome.message" : kind.startsWith("silent") ? "mnemosyne.outcome.silent" : "mnemosyne.outcome.other");
}

/** Active / paused / disabled, the scheduler's next check (a check, not a promised message) and the last one. */
function statusBlock(documentImpl, state) {
  const schedule = state.schedule ?? {status: state.settings.enabled ? "active" : "disabled"};
  const block = el(documentImpl, "div", "mnemosyne-status");
  block.dataset.status = schedule.status;
  const head = el(documentImpl, "div", "mnemosyne-row mnemosyne-status-head");
  head.append(el(documentImpl, "span", "mnemosyne-field-label", t("mnemosyne.status")),
    el(documentImpl, "span", `mnemosyne-badge mnemosyne-badge-${schedule.status}`, t(`mnemosyne.status.${schedule.status}`)));
  block.append(head);
  if (schedule.status !== "disabled") {
    const next = el(documentImpl, "p", "mnemosyne-next", schedule.next_check
      ? t("mnemosyne.nextCheck", {when: when(schedule.next_check, documentImpl)}) : t("mnemosyne.nextCheck.none"));
    block.append(next, el(documentImpl, "small", "mnemosyne-hint", t("mnemosyne.nextCheck.hint")));
  }
  block.append(el(documentImpl, "p", "mnemosyne-last", schedule.last_check
    ? t("mnemosyne.lastCheck", {when: when(schedule.last_check.at, documentImpl), outcome: outcomeLabel(schedule.last_check.outcome)})
    : t("mnemosyne.lastCheck.none")));
  return block;
}

function frequencySlider(documentImpl, request, rerender, settings, steps) {
  const wrap = el(documentImpl, "label", "mnemosyne-field mnemosyne-frequency");
  const index = Math.max(0, steps.indexOf(settings.step));
  const caption = el(documentImpl, "span", "mnemosyne-field-label", t("mnemosyne.frequency"));
  const current = el(documentImpl, "output", "mnemosyne-step", t(`mnemosyne.step.${steps[index]}`));
  const slider = el(documentImpl, "input", "mnemosyne-slider");
  Object.assign(slider, {type: "range", min: "0", max: String(steps.length - 1), step: "1", value: String(index), disabled: view.busy});
  slider.setAttribute("aria-valuetext", t(`mnemosyne.step.${steps[index]}`));
  slider.addEventListener("input", () => { current.textContent = t(`mnemosyne.step.${steps[Number(slider.value)]}`); });
  slider.addEventListener("change", () => { const step = steps[Number(slider.value)]; if (step && step !== settings.step) void change(request, {step}, rerender); });
  const top = el(documentImpl, "span", "mnemosyne-row"); top.append(caption, current);
  wrap.append(top, slider, el(documentImpl, "small", "mnemosyne-hint", t("mnemosyne.frequency.hint")));
  const times = state => state?.schedule?.times?.length ? t("mnemosyne.schedule", {times: state.schedule.times.join(" · "), zone: state.schedule.timezone ?? ""}) : null;
  const line = times(view.state);
  if (line) wrap.append(el(documentImpl, "small", "mnemosyne-schedule", line));
  return wrap;
}

function settingsBlock(documentImpl, request, rerender, state, devicePush = null) {
  const {settings} = state;
  const block = el(documentImpl, "div", "mnemosyne-settings");
  block.append(frequencySlider(documentImpl, request, rerender, settings, state.steps));
  const cap = el(documentImpl, "label", "mnemosyne-field");
  const capInput = el(documentImpl, "input", "mnemosyne-cap");
  Object.assign(capInput, {type: "number", min: "0", max: "14", step: "1", value: String(settings.max_messages_per_week), disabled: view.busy});
  capInput.addEventListener("change", () => {
    const value = Number(capInput.value);
    if (Number.isInteger(value) && value >= 0 && value <= 14) void change(request, {max_messages_per_week: value}, rerender);
  });
  cap.className += " mnemosyne-row";
  cap.append(el(documentImpl, "span", "mnemosyne-field-label", t("mnemosyne.cap")), capInput);
  const quiet = el(documentImpl, "div", "mnemosyne-field mnemosyne-quiet");
  const from = el(documentImpl, "input"); const to = el(documentImpl, "input");
  Object.assign(from, {type: "time", value: settings.quiet_hours?.start ?? "22:00", disabled: view.busy});
  Object.assign(to, {type: "time", value: settings.quiet_hours?.end ?? "08:00", disabled: view.busy});
  from.setAttribute("aria-label", t("mnemosyne.quiet.from")); to.setAttribute("aria-label", t("mnemosyne.quiet.to"));
  const save = () => { if (from.value && to.value) void change(request, {quiet_hours: {start: from.value, end: to.value}}, rerender); };
  from.addEventListener("change", save); to.addEventListener("change", save);
  quiet.append(el(documentImpl, "span", "mnemosyne-field-label", t("mnemosyne.quiet")), from, el(documentImpl, "span", "", "–"), to);
  const push = el(documentImpl, "label", "mnemosyne-field mnemosyne-push");
  push.className += " mnemosyne-row";
  const pushBox = el(documentImpl, "input", "mnemosyne-switch");
  Object.assign(pushBox, {type: "checkbox", checked: settings.push === true, disabled: view.busy || !state.push_available});
  pushBox.setAttribute("role", "switch");
  pushBox.addEventListener("change", () => void change(request, {push: pushBox.checked}, rerender));
  const pushText = el(documentImpl, "span", "mnemosyne-push-text");
  pushText.append(el(documentImpl, "span", "mnemosyne-field-label", t("mnemosyne.notifications")),
    el(documentImpl, "small", "mnemosyne-hint", t(state.push_available ? "mnemosyne.push" : "mnemosyne.push.unavailable")));
  push.append(pushText, pushBox);
  const pause = el(documentImpl, "div", "mnemosyne-field mnemosyne-pause");
  const paused = settings.paused_until && Date.parse(settings.paused_until) > Date.now();
  if (paused) {
    pause.append(el(documentImpl, "span", "", t("mnemosyne.paused", {until: new Date(settings.paused_until).toLocaleDateString()})),
      button(documentImpl, t("mnemosyne.resume"), () => void change(request, {paused_until: null}, rerender)));
  } else {
    pause.append(el(documentImpl, "span", "mnemosyne-field-label", t("mnemosyne.pause")),
      ...MNEMOSYNE_PAUSE_DAYS.map((days) => button(documentImpl, t(`mnemosyne.pause.${days}`), () =>
        void change(request, {paused_until: new Date(Date.now() + days * 86400000).toISOString()}, rerender))));
  }
  const off = button(documentImpl, t("mnemosyne.disable"), () => void change(request, {enabled: false}, rerender), {kind: "quiet"});
  block.append(cap, quiet, push);
  // Her switch says whether she notifies; this device receives notices only once subscribed here
  // (27/12/2026: the switch was on and no device had ever been subscribed).
  if (settings.push === true && state.push_available && typeof devicePush === "function") {
    const device = el(documentImpl, "div", "mnemosyne-field mnemosyne-device");
    device.append(el(documentImpl, "small", "mnemosyne-hint", t("mnemosyne.device.hint")), devicePush());
    block.append(device);
  }
  block.append(pause, off);
  return block;
}

function messageCard(documentImpl, request, rerender, message) {
  const card = el(documentImpl, "article", "mnemosyne-message");
  card.dataset.messageId = message.message_id; card.dataset.kind = message.kind;
  card.append(el(documentImpl, "p", "mnemosyne-message-text", message.text));
  // A question waits for an answer; a note she left («sent») can be answered too, naturally.
  if (!["open", "sent"].includes(message.status)) {
    const key = `mnemosyne.feedback.${message.status}`;
    const label = t(key);
    if (label && label !== key) card.append(el(documentImpl, "small", "mnemosyne-feedback", label));
    return card;
  }
  if (view.answering === message.message_id) {
    const area = el(documentImpl, "textarea", "mnemosyne-answer");
    area.maxLength = 4000; area.setAttribute("aria-label", t("mnemosyne.answer"));
    const send = button(documentImpl, t("mnemosyne.send"), () => { const text = area.value.trim(); if (text) void answer(request, message, text, rerender, documentImpl); }, {kind: "primary"});
    card.append(area, send, button(documentImpl, t("mnemosyne.cancel"), () => { view.answering = null; rerender(); }));
    return card;
  }
  const actions = el(documentImpl, "div", "mnemosyne-actions");
  actions.append(button(documentImpl, t("mnemosyne.answer"), () => { view.answering = message.message_id; rerender(); }, {kind: "primary"}));
  if (message.status === "open") actions.append(button(documentImpl, t("mnemosyne.later"), () => void dismiss(request, message, "ignore", rerender)));
  actions.append(
    button(documentImpl, t("mnemosyne.omit"), () => void dismiss(request, message, "omit", rerender)),
    button(documentImpl, t("mnemosyne.pauseWeek"), () => void dismiss(request, message, "pause", rerender, 7)),
  );
  card.append(actions);
  return card;
}

/** The panel inside Mnemósine's sheet; loads its state through ``request`` on first render. */
export function mnemosynePanel(documentImpl, {request, rerender, devicePush = null}) {
  const panel = el(documentImpl, "section", "olimpo-sheet-section mnemosyne-panel");
  panel.dataset.section = "mnemosyne";
  panel.append(el(documentImpl, "h3", "", t("mnemosyne.panel")));
  if (typeof request !== "function") { panel.append(el(documentImpl, "p", "", t("mnemosyne.unavailable"))); return panel; }
  if (view.state === null) {
    if (!view.loading) void loadMnemosyne(request, rerender);
    panel.append(el(documentImpl, "p", "", view.error ?? t("mnemosyne.loading")));
    return panel;
  }
  const state = view.state;
  panel.append(el(documentImpl, "p", "mnemosyne-hint mnemosyne-talk-hint", t("mnemosyne.talkHint")));
  if (!state.executor) panel.append(el(documentImpl, "p", "mnemosyne-notice", t("mnemosyne.executorOff")));
  panel.append(statusBlock(documentImpl, state));
  if (!state.settings.enabled) {
    panel.append(el(documentImpl, "p", "", t("mnemosyne.off")));
    panel.append(view.consenting ? consentBlock(documentImpl, request, rerender, state.settings)
      : button(documentImpl, t("mnemosyne.enable"), () => { view.consenting = true; rerender(); }, {kind: "primary"}));
  } else {
    panel.append(settingsBlock(documentImpl, request, rerender, state, devicePush));
  }
  const messages = [...state.messages].reverse().slice(0, 10);
  if (messages.length) {
    const list = el(documentImpl, "div", "mnemosyne-messages");
    list.append(el(documentImpl, "h4", "", t("mnemosyne.messages")), ...messages.map((message) => messageCard(documentImpl, request, rerender, message)));
    panel.append(list);
  }
  if (view.notice) panel.append(el(documentImpl, "p", "mnemosyne-saved", view.notice));
  if (view.error) panel.append(el(documentImpl, "p", "mnemosyne-error", view.error));
  return panel;
}
