// Web Push service worker (24/12, not active until approved). It only shows the reminder the
// server encrypted for this device and lets the person mark it; it stores nothing.
const LABELS = {
  es: {done: "Hecho", snooze: "Posponer 10 min"}, ca: {done: "Fet", snooze: "Ajorna 10 min"},
  fr: {done: "Fait", snooze: "Reporter de 10 min"}, en: {done: "Done", snooze: "Snooze 10 min"},
};
const labels = () => LABELS[(self.navigator.language || "es").slice(0, 2)] ?? LABELS.es;
const base = new URL("./", self.location.href).pathname;
const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/;

self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch { data = {}; }
  if (data.kind === "agent_message" && data.agent_id && data.message_id) {
    // An agent's new message (Mnemósine, 26/12): fixed text only; opening the app shows it.
    // #177: a personal agent's notice names its instance («Quirón · its scope»).
    const title = typeof data.title === "string" && data.title ? data.title.slice(0, 80) : "Odyssey";
    event.waitUntil(self.registration.showNotification(title, {
      body: data.body || "",
      tag: `agent|${data.agent_id}|${data.message_id}`,
      // #190: the thread the message is in, which a tap opens.
      data: {agent_id: data.agent_id, message_id: data.message_id,
        ...(SAFE_ID.test(data.conversation_id ?? "") ? {conversation_id: data.conversation_id} : {})},
    }));
    return;
  }
  if (!data.reminder_id || !data.key) return;
  const words = labels();
  event.waitUntil(self.registration.showNotification("Odyssey", {
    body: [data.body, ...(data.links ?? [])].filter(Boolean).join(" · "),
    // Same tag as the in-app notifier: the system shows one notification per fire.
    tag: `${data.reminder_id}|${data.key}`,
    renotify: true,
    data: {reminder_id: data.reminder_id, key: data.key},
    actions: [{action: "done", title: words.done}, {action: "snooze", title: words.snooze}],
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const {reminder_id: id, key, conversation_id: thread} = event.notification.data ?? {};
  const open = async () => {
    const clients = await self.clients.matchAll({type: "window", includeUncontrolled: true});
    const existing = clients.find((client) => new URL(client.url).pathname.startsWith(base));
    // An agent's message opens its thread: the open app is told; a new window carries it (#190).
    const linked = SAFE_ID.test(thread ?? "") ? thread : null;
    if (existing) {
      if (linked) existing.postMessage({kind: "open-conversation", conversation_id: linked});
      return existing.focus();
    }
    return self.clients.openWindow(linked ? `${base}odyssey?conversation=${encodeURIComponent(linked)}` : `${base}odyssey`);
  };
  if (!id || !key || !["done", "snooze"].includes(event.action)) { event.waitUntil(open()); return; }
  const payload = event.action === "done"
    ? {operation: "mark", id, key, state: "delivered"}
    : {operation: "mark", id, key, state: "snoozed", snooze_minutes: 10};
  // The session may have expired while the app was closed: then the app opens instead.
  event.waitUntil(fetch(`${base}reminders`, {
    method: "POST", credentials: "same-origin", cache: "no-store",
    headers: {"Content-Type": "application/json", Accept: "application/json"},
    body: JSON.stringify(payload),
  }).then((response) => (response.ok ? response.json() : Promise.reject(new Error("mark failed"))))
    .then((value) => (value?.kind === "reminder_fire_marked" ? undefined : open()))
    .catch(() => open()));
});
