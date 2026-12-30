// Web Push consent control (24/12): explicit per-device action, server-side removal, no leaks.
import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

class Node {
  constructor(tag) { this.tagName = tag; this.children = []; this.attributes = {}; this.textContent = ""; this.hidden = false; this.disabled = false; this.className = ""; }
  append(...items) { this.children.push(...items); }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(type, handler) { this[`on${type}`] = handler; }
}
const documentListeners = {};
globalThis.document = {createElement: (tag) => new Node(tag), documentElement: {lang: "es"}, createTextNode: (text) => ({text}),
  addEventListener: (type, handler) => { (documentListeners[type] ??= []).push(handler); },
  dispatchEvent: (event) => { for (const handler of documentListeners[event.type] ?? []) handler(event); return true; }};
globalThis.location = {href: "https://example.invalid/api/odyssey"};
const {createPushControl} = await import("../odyssey_web/reminders.js");
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

function world({permission = "granted", existing = null} = {}) {
  const calls = [];
  let subscription = existing;
  const registration = {pushManager: {
    getSubscription: async () => subscription,
    subscribe: async (options) => { calls.push(["browser.subscribe", options.userVisibleOnly]); subscription = {endpoint: "https://fcm.googleapis.com/fcm/send/d", toJSON: () => ({endpoint: "https://fcm.googleapis.com/fcm/send/d", keys: {}}), unsubscribe: async () => { calls.push(["browser.unsubscribe"]); subscription = null; }}; return subscription; },
  }};
  const nav = {serviceWorker: {getRegistration: async () => (subscription || calls.length ? registration : null), register: async (url, options) => { calls.push(["register", url, options.scope]); return registration; }, ready: Promise.resolve(registration)}, platform: "Android"};
  const win = {PushManager: function () {}, Notification: {requestPermission: async () => { calls.push(["permission"]); return permission; }}};
  const call = async (operation, payload) => { calls.push([operation, payload]); if (operation === "push_key") return {application_server_key: "BPUB"}; if (operation === "push_devices") return {devices: [{id: "sub-x"}]}; return {}; };
  return {calls, nav, win, call};
}

test("nothing is subscribed until the person presses the button; permission comes first", async () => {
  const w = world();
  const box = createPushControl(w);
  await settle();
  assert.deepEqual(w.calls, []);
  const [state, button] = box.children;
  assert.match(state.textContent, /desactivados/);
  await button.onclick(); await settle(); await settle();
  assert.deepEqual(w.calls.map((c) => c[0]), ["permission", "push_key", "register", "browser.subscribe", "push_subscribe", "push_devices"]);
  assert.equal(w.calls.find((c) => c[0] === "register")[2], "/api/");
  assert.equal(w.calls.find((c) => c[0] === "browser.subscribe")[1], true);
});

test("a denied permission never subscribes nor contacts the server", async () => {
  const w = world({permission: "denied"});
  const [state, button] = createPushControl(w).children;
  await settle();
  await button.onclick(); await settle();
  assert.deepEqual(w.calls.map((c) => c[0]), ["permission"]);
  assert.match(state.textContent, /permiso/);
});

test("without browser support the control only explains why", async () => {
  const box = createPushControl({call: async () => ({}), nav: {}, win: {}});
  assert.equal(box.children[1].hidden, true);
  assert.match(box.children[0].textContent, /pantalla de inicio/);
});

test("the service worker shows only the encrypted reminder and shares the in-app tag", () => {
  const worker = readFileSync(new URL("../odyssey_web/push-sw.js", import.meta.url), "utf8");
  assert.match(worker, /tag: `\$\{data\.reminder_id\}\|\$\{data\.key\}`/);
  assert.doesNotMatch(worker, /localStorage|indexedDB|caches\./);
  const app = readFileSync(new URL("../odyssey_web/reminders.js", import.meta.url), "utf8");
  assert.match(app, /tag: `\$\{fire\.reminder_id\}\|\$\{fire\.key\}`/);
});

// The worker itself, run in a sandbox with a fake service-worker global (no browser).
async function runWorker(fetchResult, {windows = []} = {}) {
  const {default: vm} = await import("node:vm");
  const listeners = {}, shown = [], fetched = [], opened = [];
  const self = {
    location: {href: "https://example.invalid/api/push-sw.js"}, navigator: {language: "es-ES"},
    addEventListener: (type, handler) => { listeners[type] = handler; },
    registration: {showNotification: async (title, options) => { shown.push({title, options}); }},
    clients: {matchAll: async () => windows, openWindow: async (url) => { opened.push(url); }},
  };
  const fetch = async (url, init) => { fetched.push({url, init: {...init, body: JSON.parse(init.body)}}); return fetchResult(); };
  vm.runInNewContext(readFileSync(new URL("../odyssey_web/push-sw.js", import.meta.url), "utf8"), {self, fetch, URL, JSON, Promise, Error});
  const dispatch = async (type, event) => { const waits = []; listeners[type]({...event, waitUntil: (p) => waits.push(p)}); await Promise.all(waits); };
  return {dispatch, shown, fetched, opened};
}
const pushEvent = (data) => ({data: {json: () => data}});
const clickEvent = (action, data) => ({action, notification: {data, close() {}}});

test("the worker shows one notification per fire with the payload text and the in-app tag", async () => {
  const w = await runWorker(async () => ({ok: true, json: async () => ({kind: "reminder_fire_marked"})}));
  await w.dispatch("push", pushEvent({v: 1, reminder_id: "r1", key: "PT0S", fire_at: "x", body: "Llamar al taller", links: ["Gemma Codina"]}));
  await w.dispatch("push", pushEvent({body: "sin identificador"}));
  assert.equal(w.shown.length, 1);
  assert.equal(w.shown[0].options.tag, "r1|PT0S");
  assert.equal(w.shown[0].options.body, "Llamar al taller · Gemma Codina");
  assert.equal(JSON.stringify(w.shown[0].options.actions.map((a) => a.action)), JSON.stringify(["done", "snooze"]));
  assert.equal(w.fetched.length, 0); // showing never contacts the server
});

test("Done and Snooze mark the fire through the reminders route; plain click only opens the app", async () => {
  const w = await runWorker(async () => ({ok: true, json: async () => ({kind: "reminder_fire_marked"})}));
  await w.dispatch("notificationclick", clickEvent("done", {reminder_id: "r1", key: "PT0S"}));
  await w.dispatch("notificationclick", clickEvent("snooze", {reminder_id: "r1", key: "PT0S"}));
  await w.dispatch("notificationclick", clickEvent("", {reminder_id: "r1", key: "PT0S"}));
  assert.deepEqual(w.fetched.map((f) => [f.url, f.init.method, f.init.credentials, f.init.body]), [
    ["/api/reminders", "POST", "same-origin", {operation: "mark", id: "r1", key: "PT0S", state: "delivered"}],
    ["/api/reminders", "POST", "same-origin", {operation: "mark", id: "r1", key: "PT0S", state: "snoozed", snooze_minutes: 10}],
  ]);
  assert.deepEqual(w.opened, ["/api/odyssey"]);
});

test("an expired session (redirect, HTML or network failure) opens the app instead of failing silently", async () => {
  for (const result of [async () => { throw new TypeError("redirected to login"); }, async () => ({ok: true, json: async () => { throw new SyntaxError("html"); }}), async () => ({ok: false})]) {
    const w = await runWorker(result);
    await w.dispatch("notificationclick", clickEvent("done", {reminder_id: "r1", key: "PT0S"}));
    assert.deepEqual(w.opened, ["/api/odyssey"]);
  }
});

test("after turning alerts on, Preferences shows how many devices of the account receive them", async () => {
  const w = world();
  const control = createPushControl(w);
  await settle();
  await control.children[1].onclick(); await settle(); await settle();
  assert.equal(w.calls.filter((c) => c[0] === "browser.subscribe").length, 1);
  assert.match(control.children[0].textContent, /activados/);
  assert.match(control.children[2].textContent, /Dispositivos de tu cuenta con avisos activados: 1/);
});

test("blocked notifications and Brave explain what to change instead of failing silently", async () => {
  const blocked = world();
  blocked.win.Notification.permission = "denied";
  const control = createPushControl(blocked);
  await settle();
  assert.match(control.children[2].textContent, /bloqueadas/);
  const brave = world();
  brave.nav.brave = {isBrave: async () => true};
  brave.nav.serviceWorker.register = async () => { throw new Error("push service not available"); };
  const braveControl = createPushControl(brave);
  await settle();
  await braveControl.children[1].onclick(); await settle();
  assert.match(braveControl.children[0].textContent, /no están disponibles/);
  assert.match(braveControl.children[2].textContent, /Brave/);
});

test("an agent's notification opens the thread its message is in: a new window carries it, an open app is told", async () => {
  // #190 (review of #177): the periodic message went to the instance's thread, but a tap only
  // opened the app's start page.
  const w = await runWorker(async () => ({ok: true}));
  await w.dispatch("push", pushEvent({v: 1, kind: "agent_message", agent_id: "pa-00000000000000a1", message_id: "m1", body: "¿Practicamos hoy?", title: "Quirón · Cerámica", conversation_id: "agent-pa-00000000000000a1"}));
  assert.equal(w.shown[0].options.data.conversation_id, "agent-pa-00000000000000a1");
  await w.dispatch("notificationclick", clickEvent("", w.shown[0].options.data));
  assert.deepEqual(w.opened, ["/api/odyssey?conversation=agent-pa-00000000000000a1"]);
  // A conversation id that is not a safe identifier is ignored: the app opens as before.
  await w.dispatch("push", pushEvent({v: 1, kind: "agent_message", agent_id: "pa-1", message_id: "m2", body: "x", conversation_id: "../x?y"}));
  assert.equal("conversation_id" in w.shown[1].options.data, false);
  const posted = [];
  const open = {url: "https://example.invalid/api/odyssey", focus: async () => {}, postMessage: (message) => posted.push(message)};
  const running = await runWorker(async () => ({ok: true}), {windows: [open]});
  await running.dispatch("notificationclick", clickEvent("", {agent_id: "pa-00000000000000a1", message_id: "m1", conversation_id: "agent-pa-00000000000000a1"}));
  assert.equal(JSON.stringify(posted), JSON.stringify([{kind: "open-conversation", conversation_id: "agent-pa-00000000000000a1"}]));
  assert.deepEqual(running.opened, []);
});

