// Operational reminders in the web app: a panel (Hades note detail, Cronos Tasks view) and an
// in-app notifier for due fires while the app is open. The runtime owns every rule; this file
// only collects explicit user input and renders the runtime's answers.
import {uiPropertyLabel, uiText as t} from "./ui-text.js";
import {requestNotes} from "./notes-client.js";
import {createNoteForReferenceSection, notesRequestId, offerCreateUndo} from "./notes.js";

const OPERATIONS = ["list", "create", "update", "cancel", "fires", "mark", "push_key", "push_subscribe", "push_unsubscribe", "push_devices"];
const OFFSETS = [["PT0S", "reminders.atTime"], ["-PT10M", "reminders.before10m"], ["-PT1H", "reminders.before1h"], ["-P1D", "reminders.before1d"]];
const REPEATS = [
  ["", "reminders.repeatNone", null], ["daily", "reminders.repeatDaily", {frequency: "daily"}],
  ["weekly", "reminders.repeatWeekly", {frequency: "weekly"}], ["monthly", "reminders.repeatMonthly", {frequency: "monthly"}],
  ["monthly-last", "reminders.repeatMonthlyLast", {frequency: "monthly", month_day: -1}],
  ["yearly", "reminders.repeatYearly", {frequency: "yearly"}],
];

export class ReminderRequestError extends Error {
  constructor(message, detail = null) { super(message); this.name = "ReminderRequestError"; this.detail = detail; }
}

export async function requestReminders({endpoint = "/api/reminders", operation, payload = {}, fetchImpl = globalThis.fetch}) {
  if (!OPERATIONS.includes(operation)) throw new ReminderRequestError("Operación de recordatorios no compatible.");
  let response;
  try {
    response = await fetchImpl(endpoint, {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: {Accept: "application/json", "Content-Type": "application/json"},
      body: JSON.stringify({operation, ...payload}),
    });
  } catch { throw new ReminderRequestError("No se han podido cargar los recordatorios."); }
  let value;
  try { value = await response.json(); } catch { throw new ReminderRequestError("Respuesta de recordatorios inválida."); }
  if (!response.ok || !value || typeof value !== "object" || value.error) {
    throw new ReminderRequestError("No se ha podido completar la operación de recordatorios.", value?.detail ?? null);
  }
  return value;
}

export function browserTimezone() {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; } catch { return "UTC"; }
}

// "2026-12-20T09:00" in the browser's zone → offset-aware ISO text.
export function localInputToInstant(value) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value ?? "")) return null;
  const local = new Date(`${value}:00`);
  if (Number.isNaN(local.getTime())) return null;
  const minutes = -local.getTimezoneOffset();
  const sign = minutes >= 0 ? "+" : "-";
  const pad = (n) => String(Math.abs(Math.trunc(n))).padStart(2, "0");
  return `${value}:00${sign}${pad(minutes / 60)}:${pad(minutes % 60)}`;
}

function instantToLocalInput(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function readable(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(document.documentElement?.lang || "es", {dateStyle: "medium", timeStyle: "short"}).format(date);
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function option(label, value) {
  const node = element("option", "", label);
  node.value = value;
  return node;
}

function actionButton(label, action, className = "reminder-action") {
  const node = element("button", className, label);
  node.type = "button";
  node.addEventListener("click", action);
  return node;
}

function repeatKey(recurrence) {
  if (!recurrence) return "";
  if (recurrence.frequency === "monthly" && recurrence.month_day === -1) return "monthly-last";
  const known = REPEATS.find(([, , rule]) => rule && rule.frequency === recurrence.frequency && Object.keys(recurrence).length === 1);
  return known ? known[0] : "custom";
}

const WEEKDAYS = ["mo", "tu", "we", "th", "fr", "sa", "su"];

function language() { return globalThis.document?.documentElement?.lang || "es"; }

// Human text of any ISO 8601 offset (-P1M, -P1DT2H, PT0S...) in the interface language.
export function describeOffset(offset) {
  const known = OFFSETS.find(([value]) => value === offset);
  if (known) return t(known[1]);
  const match = /^([+-]?)P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$/u.exec(offset ?? "");
  if (!match) return offset;
  const units = ["year", "month", "week", "day", "hour", "minute", "second"];
  const parts = units.flatMap((unit, index) => {
    const amount = Number(match[index + 2] ?? 0);
    if (!amount) return [];
    try { return [new Intl.NumberFormat(language(), {style: "unit", unit, unitDisplay: "long"}).format(amount)]; }
    catch { return [`${amount} ${unit}`]; }
  });
  if (!parts.length) return t("reminders.atTime");
  return t(match[1] === "-" ? "reminders.offsetBefore" : "reminders.offsetAfter", {value: parts.join(" ")});
}

function weekdayName(code) {
  const index = WEEKDAYS.indexOf(code);
  if (index < 0) return code;
  try { return new Intl.DateTimeFormat(language(), {weekday: "long", timeZone: "UTC"}).format(new Date(Date.UTC(2024, 0, 1 + index))); }
  catch { return code; }
}

// Human text of a recurrence rule, e.g. "Cada mes (último viernes)".
export function describeRecurrence(rule) {
  if (!rule) return "";
  const interval = Number.isInteger(rule.interval) && rule.interval > 1 ? rule.interval : 1;
  const base = interval > 1 ? t(`reminders.every.${rule.frequency}`, {count: interval}) : t(REPEATS.find(([, , value]) => value?.frequency === rule.frequency && Object.keys(value).length === 1)?.[1] ?? "reminders.repeatCustom");
  const details = [];
  const weekdays = Array.isArray(rule.weekdays) ? rule.weekdays.map(weekdayName) : [];
  if (Number.isInteger(rule.ordinal) && weekdays.length) details.push(t("reminders.ordinalWeekday", {ordinal: t(`reminders.ordinal.${rule.ordinal}`), weekday: weekdays.join(", ")}));
  else if (weekdays.length) details.push(weekdays.join(", "));
  if (rule.month_day === -1) details.push(t("reminders.lastDay"));
  else if (Number.isInteger(rule.month_day)) details.push(t("reminders.monthDay", {day: rule.month_day}));
  if (Number.isInteger(rule.month)) {
    try { details.push(new Intl.DateTimeFormat(language(), {month: "long", timeZone: "UTC"}).format(new Date(Date.UTC(2024, rule.month - 1, 1)))); } catch { details.push(String(rule.month)); }
  }
  if (typeof rule.until === "string") details.push(t("reminders.until", {date: rule.until}));
  if (Number.isInteger(rule.count)) details.push(t("reminders.count", {count: rule.count}));
  const generic = base.replace(/\s*\(.*\)$/u, "");
  return details.length ? `${generic} (${details.join(" · ")})` : base;
}

// Readable value of one stored Reminder property in the note view (24/12): the note keeps its
// ordinary structure; this only turns the app's technical values into text. "" means the field
// is shown as part of another row; null means "show it as stored".
const RECURRENCE_FIELDS = {interval: "recurrence_interval", weekdays: "recurrence_weekdays", ordinal: "recurrence_ordinal",
  month_day: "recurrence_month_day", month: "recurrence_month", until: "recurrence_until", count: "recurrence_count"};
export function reminderPropertyValue(key, value, properties = {}) {
  if (key === "remind_at") return typeof value === "string" ? readable(value) : null;
  if (key === "reminder_offsets") return Array.isArray(value) ? value.map(describeOffset).join(", ") : null;
  if (key === "reminder_status") return t(`reminders.state.${value}`) === `reminders.state.${value}` ? null : t(`reminders.state.${value}`);
  if (key === "recurrence_frequency") {
    const rule = {frequency: value};
    for (const [field, stored] of Object.entries(RECURRENCE_FIELDS)) if (properties[stored] != null) rule[field] = properties[stored];
    return describeRecurrence(rule);
  }
  if (Object.values(RECURRENCE_FIELDS).includes(key)) return properties.recurrence_frequency ? "" : null;
  if (["anchor_property", "anchor_time", "reminder_timezone"].includes(key)) return "";
  return null;
}

function describe(reminder) {
  const parts = [];
  parts.push(reminder.next_fire_at ? t("reminders.next", {value: readable(reminder.next_fire_at)}) : t("reminders.noNext"));
  if (reminder.anchor.kind === "note") {
    parts.push(t("reminders.anchoredTo", {name: reminder.anchor_note_name ?? reminder.anchor.note_id, property: uiPropertyLabel(reminder.anchor.property)}));
  }
  if (reminder.recurrence) parts.push(describeRecurrence(reminder.recurrence));
  const offsets = reminder.offsets.map(describeOffset);
  parts.push(offsets.join(", "));
  const links = Object.values(reminder.link_names ?? {});
  if (links.length) parts.push(links.join(", "));
  return parts.join(" · ");
}

// context: {noteId, noteName, temporalProperties: [{id, label, kind: "date"|"instant", value}]}
export function createReminderPanel({endpoint = "/api/reminders", request = requestReminders, context = {}} = {}) {
  const panel = element("section", "reminder-panel");
  const heading = element("h3", "reminder-heading", t("reminders.title"));
  const status = element("p", "reminder-status");
  status.setAttribute("aria-live", "polite");
  const list = element("ul", "reminder-list");
  const form = element("form", "reminder-form");
  let editing = null;
  panel.append(heading, list, status, form);

  const call = (operation, payload) => request({endpoint, operation, payload});

  function belongs(reminder) {
    // Hades shows a Reminder note (24/12) through this panel: only that reminder, any status.
    if (context.reminderId) return reminder.id === context.reminderId;
    if (!context.noteId) return true;
    return (reminder.anchor.kind === "note" && reminder.anchor.note_id === context.noteId) || reminder.links.includes(context.noteId);
  }

  async function load() {
    status.textContent = t("reminders.loading");
    try {
      const value = await call("list", context.reminderId ? {status: "all"} : {});
      const items = (value.reminders ?? []).filter(belongs);
      list.replaceChildren(...items.map(row));
      status.textContent = items.length ? "" : t("reminders.empty");
    } catch {
      status.textContent = t("reminders.loadError");
    }
  }

  function row(reminder) {
    const item = element("li", "reminder-row");
    item.dataset.reminderId = reminder.id;
    if (context.controlsOnly) item.append(element("span", "reminder-details", reminder.next_fire_at ? t("reminders.next", {value: readable(reminder.next_fire_at)}) : t("reminders.noNext")));
    else item.append(element("span", "reminder-text", reminder.text), element("span", "reminder-details", describe(reminder)));
    const actions = element("span", "reminder-actions");
    if (reminder.status === "cancelled") { item.append(actions); return item; }
    for (const [index, pending] of (reminder.pending_links ?? []).entries()) item.append(pendingRow(reminder, pending, index));
    actions.append(
      actionButton(t("reminders.edit"), () => { editing = reminder; renderForm(); }),
      actionButton(t("reminders.cancel"), async () => {
        try { await call("cancel", {id: reminder.id, revision: reminder.revision}); await load(); }
        catch { status.textContent = t("reminders.saveError"); }
      }),
    );
    item.append(actions);
    return item;
  }

  // A pending reference the reminder is about: the user confirms one candidate (it becomes a
  // link) or none of them; nothing is chosen for them and no alias is saved.
  function pendingRow(reminder, pending, index) {
    const box = element("div", "reminder-pending");
    box.append(element("span", "reminder-pending-label", t("reminders.pending", {mention: pending.mention})));
    const rest = (reminder.pending_links ?? []).filter((_, other) => other !== index);
    const save = async (links) => {
      try {
        await call("update", {id: reminder.id, revision: reminder.revision, changes: {links, pending_links: rest}});
        await load();
      } catch { status.textContent = t("reminders.saveError"); }
    };
    for (const candidate of pending.candidate_ids ?? []) {
      const name = reminder.candidate_names?.[candidate] ?? candidate;
      box.append(actionButton(t("reminders.confirmCandidate", {name}), () => save([...new Set([...reminder.links, candidate])])));
    }
    box.append(actionButton(t("reminders.noneOfThem"), () => save([...reminder.links])));
    // «Crear nueva nota» (Edgar, 26/12/2026): the same section and flow as a grey reference in
    // Hades. Hermes completes the note and Core links the reminder to it in one step.
    const notesEndpoint = context.notesEndpoint ?? "/api/notes";
    let saving = false;
    box.append(createNoteForReferenceSection({
      endpoint: notesEndpoint,
      reference: {mention: pending.mention, status: "pending", candidate_types: []},
      candidates: new Map(),
      isSaving: () => saving,
      async create(newNote, control, message) {
        if (saving) return;
        saving = true;
        control.disabled = true;
        const idle = control.textContent;
        control.textContent = t("references.creating");
        try {
          const current = await requestNotes({endpoint: notesEndpoint, operation: "detail", payload: {note_id: reminder.id}});
          const result = await requestNotes({endpoint: notesEndpoint, operation: "create_note_for_reference", payload: {
            note_id: reminder.id, fact_locator: null, reference_index: index, new_note: newNote, message,
            expected_revision: current.mutation.revision, expected_source_hash: current.mutation.source_hash,
            request_id: notesRequestId(),
          }});
          await load();
          offerCreateUndo({endpoint: notesEndpoint, noteId: reminder.id, factLocator: null, referenceIndex: index,
            details: result.details, message: result.message, onSaved: load, onError: () => {}});
        } catch {
          status.textContent = t("reminders.saveError");
          control.disabled = false;
          control.textContent = idle;
        } finally { saving = false; }
      },
    }));
    return box;
  }

  function renderForm() {
    const current = editing;
    // One reminder's own panel edits it; it never offers to create another one.
    form.hidden = Boolean(context.reminderId) && !current;
    const text = element("input", "reminder-input-text");
    text.name = "text"; text.required = true; text.placeholder = t("reminders.textPlaceholder");
    text.value = current?.text ?? "";
    const anchorSelect = element("select", "reminder-anchor");
    anchorSelect.name = "anchor";
    anchorSelect.append(option(t("reminders.atDateTime"), "absolute"));
    for (const property of context.temporalProperties ?? []) {
      anchorSelect.append(option(t("reminders.fromProperty", {label: property.label}), `note:${property.id}`));
    }
    const keepsNoteAnchor = current?.anchor.kind === "note" &&
      !(context.temporalProperties ?? []).some((item) => item.id === current.anchor.property && context.noteId === current.anchor.note_id);
    if (keepsNoteAnchor) {
      anchorSelect.append(option(t("reminders.anchoredTo", {name: current.anchor_note_name ?? current.anchor.note_id, property: uiPropertyLabel(current.anchor.property)}), "keep"));
      anchorSelect.value = "keep";
    } else if (current?.anchor.kind === "note") anchorSelect.value = `note:${current.anchor.property}`;
    const at = element("input", "reminder-input-at");
    at.type = "datetime-local"; at.name = "at";
    if (current?.anchor.kind === "absolute") at.value = instantToLocalInput(current.anchor.at);
    const time = element("input", "reminder-input-time");
    time.type = "time"; time.name = "time";
    if (current?.anchor.kind === "note" && current.anchor.time) time.value = current.anchor.time;
    const offsets = element("fieldset", "reminder-offsets");
    offsets.append(element("legend", "", t("reminders.when")));
    for (const [value, key] of OFFSETS) {
      const label = element("label", "reminder-offset");
      const box = element("input");
      box.type = "checkbox"; box.name = "offset"; box.value = value;
      box.checked = current ? current.offsets.includes(value) : value === "PT0S";
      label.append(box, document.createTextNode(` ${t(key)}`));
      offsets.append(label);
    }
    const repeat = element("select", "reminder-repeat");
    repeat.name = "repeat";
    for (const [value, key] of REPEATS) repeat.append(option(t(key), value));
    const currentRepeat = repeatKey(current?.recurrence);
    if (currentRepeat === "custom") repeat.append(option(describeRecurrence(current.recurrence), "custom"));
    repeat.value = currentRepeat;

    function sync() {
      const property = (context.temporalProperties ?? []).find((item) => `note:${item.id}` === anchorSelect.value);
      const kept = anchorSelect.value === "keep";
      at.hidden = Boolean(property) || kept;
      at.required = !property && !kept;
      time.hidden = !property || property.kind !== "date";
      time.required = Boolean(property && property.kind === "date");
      repeat.hidden = Boolean(property) || kept;
    }
    anchorSelect.addEventListener("change", sync);
    const submit = element("button", "reminder-submit", current ? t("reminders.save") : t("reminders.add"));
    submit.type = "submit";
    const controls = [text, anchorSelect, at, time, offsets, repeat, submit];
    if (current) controls.push(actionButton(t("reminders.discardEdit"), () => { editing = null; renderForm(); }));
    form.replaceChildren(...controls);
    sync();
    form.onsubmit = async (event) => {
      event.preventDefault();
      const chosen = [...offsets.querySelectorAll("input")].filter((box) => box.checked).map((box) => box.value);
      if (!text.value.trim() || !chosen.length) { status.textContent = t("reminders.missing"); return; }
      const property = (context.temporalProperties ?? []).find((item) => `note:${item.id}` === anchorSelect.value);
      let anchor;
      const kept = anchorSelect.value === "keep";
      if (kept) {
        anchor = current.anchor;
      } else if (property) {
        if (property.kind === "date" && !time.value) { status.textContent = t("reminders.needsTime"); return; }
        anchor = {kind: "note", note_id: context.noteId, property: property.id, time: property.kind === "date" ? time.value : null};
      } else {
        const instant = localInputToInstant(at.value);
        if (!instant) { status.textContent = t("reminders.missing"); return; }
        anchor = {kind: "absolute", at: instant};
      }
      const repeatRule = repeat.value === "custom" ? current.recurrence : (REPEATS.find(([key]) => key === repeat.value)?.[2] ?? null);
      const fields = {
        text: text.value.trim(), timezone: browserTimezone(), anchor, offsets: chosen,
        recurrence: property || kept ? null : repeatRule,
        links: current ? current.links : (context.noteId && !property ? [context.noteId] : []),
      };
      try {
        if (current) await call("update", {id: current.id, revision: current.revision, changes: fields});
        else await call("create", {reminder: fields});
        editing = null;
        renderForm();
        await load();
        document.dispatchEvent(new CustomEvent("odyssey:reminders-changed"));
      } catch (error) {
        status.textContent = error?.detail ? `${t("reminders.saveError")} (${error.detail})` : t("reminders.saveError");
      }
    };
  }

  renderForm();
  void load();
  // App-closed alerts (Web Push) are switched in Preferences > Notifications only (Edgar, 25/12/2026).
  return panel;
}

const PUSH_SCOPE = new URL("./", globalThis.location?.href ?? "http://localhost/api/").pathname;

function keyBytes(base64url) {
  const text = base64url.replaceAll("-", "+").replaceAll("_", "/") + "=".repeat((4 - (base64url.length % 4)) % 4);
  return Uint8Array.from(atob(text), (char) => char.charCodeAt(0));
}

// App-closed alerts (Web Push, 24/12): only after this explicit action on this device; turning
// them off removes the subscription in the browser and on the server.
export function createPushControl({call, nav = globalThis.navigator, win = globalThis}) {
  const box = element("div", "reminder-push");
  const state = element("p", "reminder-push-state");
  state.setAttribute("aria-live", "polite");
  const button = actionButton("", () => {}, "reminder-action reminder-push-toggle");
  box.append(state, button);
  const detail = element("p", "reminder-push-detail");
  box.append(detail);
  if (!pushSupported(nav, win)) {
    state.textContent = t("reminders.pushUnsupported");
    button.hidden = true;
    return box;
  }
  async function current() {
    const registration = await nav.serviceWorker.getRegistration(PUSH_SCOPE);
    return registration ? registration.pushManager.getSubscription() : null;
  }
  async function render() {
    const subscription = await current().catch(() => null);
    state.textContent = subscription ? t("reminders.pushOn") : t("reminders.pushOff");
    button.textContent = subscription ? t("reminders.pushDisable") : t("reminders.pushEnable");
    button.onclick = () => void (subscription ? disable(subscription) : enable());
    detail.textContent = "";
    if (!subscription && win.Notification.permission === "denied") detail.textContent = t("reminders.pushDeniedHint");
    if (subscription) {
      // How many devices of this account receive alerts (the server lists only id, label and date).
      const {devices} = await call("push_devices", {}).catch(() => ({}));
      if (Array.isArray(devices)) detail.textContent = t("reminders.pushDevices", {count: devices.length});
    }
  }
  box.refresh = render;
  async function enable() {
    button.disabled = true;
    try {
      // Permission first, inside the click (Safari/iOS require the user gesture).
      if ((await win.Notification.requestPermission()) !== "granted") { state.textContent = t("reminders.pushDenied"); return; }
      const {application_server_key: key} = await call("push_key", {});
      const registration = await nav.serviceWorker.register(`${PUSH_SCOPE}push-sw.js`, {scope: PUSH_SCOPE});
      await nav.serviceWorker.ready;
      const subscription = await registration.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: keyBytes(key)});
      try {
        await call("push_subscribe", {subscription: subscription.toJSON(), label: (nav.userAgentData?.platform || nav.platform || "").slice(0, 40)});
      } catch (error) { await subscription.unsubscribe(); throw error; }
      await render();
    } catch {
      state.textContent = t("reminders.pushUnavailable");
      // Brave refuses push subscriptions until its Google push messaging setting is on.
      detail.textContent = nav.brave ? t("reminders.pushBrave") : "";
    } finally { button.disabled = false; }
  }
  async function disable(subscription) {
    button.disabled = true;
    try {
      const {devices = []} = await call("push_devices", {}).catch(() => ({}));
      await subscription.unsubscribe();
      const id = await subscriptionId(subscription.endpoint);
      if (devices.some((device) => device.id === id)) await call("push_unsubscribe", {id});
    } catch { state.textContent = t("reminders.pushUnavailable"); }
    finally { button.disabled = false; await render(); }
  }
  void render();
  return box;
}

function pushSupported(nav, win) {
  return Boolean(nav?.serviceWorker && win?.PushManager && win?.Notification);
}

// The server names a device by sha256(endpoint)[:16]; the browser derives the same id locally.
async function subscriptionId(endpoint) {
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(endpoint)));
  return "sub-" + [...digest.slice(0, 8)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function mountReminderNotifier(container, {endpoint = "/api/reminders", request = requestReminders, intervalMs = 60_000} = {}) {
  if (!container) return {check: async () => {}};
  const notified = new Set();
  async function check() {
    let value;
    try { value = await request({endpoint, operation: "fires", payload: {hours: 0}}); } catch { return; }
    const due = (value.fires ?? []).filter((fire) => fire.due);
    container.hidden = !due.length;
    container.replaceChildren(...due.map((fire) => {
      const card = element("div", "reminder-alert");
      card.setAttribute("role", "alert");
      card.append(element("strong", "reminder-alert-text", fire.text));
      const names = Object.values(fire.link_names ?? {});
      if (names.length) card.append(element("span", "reminder-alert-links", names.join(", ")));
      const mark = (state, extra = {}) => async () => {
        try { await request({endpoint, operation: "mark", payload: {id: fire.reminder_id, key: fire.key, state, ...extra}}); }
        finally { await check(); }
      };
      card.append(
        actionButton(t("reminders.done"), mark("delivered")),
        actionButton(t("reminders.snooze10"), mark("snoozed", {snooze_minutes: 10})),
        actionButton(t("reminders.dismiss"), mark("dismissed")),
      );
      const id = `${fire.reminder_id}|${fire.key}|${fire.fire_at}`;
      if (!notified.has(id) && globalThis.Notification?.permission === "granted") {
        // Same tag as the Web Push worker, so a fire is never shown twice on this device.
        try { new globalThis.Notification(fire.text, {tag: `${fire.reminder_id}|${fire.key}`}); } catch { /* the in-app card is enough */ }
      }
      notified.add(id);
      return card;
    }));
  }
  void check();
  const timer = setInterval(() => void check(), intervalMs);
  document.addEventListener("odyssey:reminders-changed", () => void check());
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") void check(); });
  return {check, stop: () => clearInterval(timer)};
}
