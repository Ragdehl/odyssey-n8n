import {
  ProductRequestError,
  createConversationId,
  createSubmission,
  findRecoverableSubmission,
  renderProductResultWithContinuity,
  requestProductResult,
  requestConversation,
} from "./client.js";
import {mountNotes} from "./notes.js";
import {mountCalendar} from "./calendar.js";
import {createIcon} from "./icons.js";

const form = document.querySelector("#odyssey-form");
const input = document.querySelector("#request-input");
const sendButton = document.querySelector("#send-button");
const conversation = document.querySelector("#interaction");
const feed = document.querySelector("#odyssey-feed");
const threadView = document.querySelector("#thread-view");
const feedStatusElement = document.querySelector("#feed-status");
const backToFeedButton = document.querySelector("#back-to-feed");
const newRequestButton = document.querySelector("#new-request");
const endpoint = document.querySelector('meta[name="odyssey-api-endpoint"]')?.content ?? "/api/request";
const requestDetailSheet = document.querySelector("#request-detail-sheet");
const requestDetailTitle = document.querySelector("#request-detail-title");
const requestDetailContent = document.querySelector("#request-detail-content");
const conversationEndpoint = document.querySelector('meta[name="odyssey-conversation-endpoint"]')?.content ?? "/api/conversation";
const chatSurface = document.querySelector("#chat-surface");
const notesSurface = document.querySelector("#notes-surface");
const calendarSurface = document.querySelector("#calendar-surface");
const chatTab = document.querySelector("#chat-tab");
const notesTab = document.querySelector("#notes-tab");
const calendarTab = document.querySelector("#calendar-tab");
const notesCalendarTab = document.querySelector("#notes-calendar-tab");
const calendarChatTab = document.querySelector("#calendar-chat-tab");
const calendarNotesTab = document.querySelector("#calendar-notes-tab");
const clarificationStatus = document.querySelector("#clarification-status");

const themeButtons = [...(document.querySelectorAll?.(".theme-toggle") ?? [])];
let activeTheme = "dark";
try {
  const savedTheme = globalThis.localStorage?.getItem("odyssey-theme");
  if (savedTheme === "light" || savedTheme === "dark") activeTheme = savedTheme;
} catch { /* Storage may be unavailable in private or restricted browser contexts. */ }
function applyTheme(theme) {
  activeTheme = theme;
  document.documentElement.dataset.theme = theme;
  const next = theme === "dark" ? "claro" : "oscuro";
  for (const button of themeButtons) {
    button.replaceChildren(createIcon(theme === "dark" ? "sun" : "moon"));
    button.setAttribute("aria-label", `Cambiar a tema ${next}`);
    button.setAttribute("aria-pressed", String(theme === "dark"));
    button.title = `Cambiar a tema ${next}`;
  }
}
applyTheme(activeTheme);
for (const button of themeButtons) button.addEventListener("click", () => {
  applyTheme(activeTheme === "dark" ? "light" : "dark");
  try { globalThis.localStorage?.setItem("odyssey-theme", activeTheme); } catch { /* Keep theme usable when storage is restricted. */ }
});

function decorateNavigationButton(button, iconName) {
  if (!button) return;
  const label = (button.getAttribute?.("aria-label") || button.textContent || "").trim();
  button.replaceChildren(createIcon(iconName));
  button.setAttribute("aria-label", label);
  button.title ||= label;
}

for (const [selector, iconName] of [
  ["#chat-tab", "chat"], ["#calendar-chat-tab", "chat"],
  ["#notes-tab", "notes"], ["#notes-calendar-tab", "calendar"],
  ["#calendar-tab", "calendar"], ["#calendar-notes-tab", "notes"],
]) decorateNavigationButton(document.querySelector(selector), iconName);

if (sendButton) {
  sendButton.replaceChildren(createIcon("send"));
  sendButton.setAttribute("aria-label", "Enviar");
}

for (const [selector, iconName, label] of [
  ["#notes-filters", "filter", "Filtrar notas"],
  ["#notes-filter-close", "close", "Cerrar filtros"],
  ["#request-detail-close", "close", "Cerrar detalles"],
]) {
  const control = document.querySelector(selector);
  if (!control) continue;
  control.replaceChildren(createIcon(iconName));
  control.setAttribute("aria-label", label);
  control.title = label;
}
let conversationId = null;
const retrySubmissions = new Map();
const recoveryControls = new Map();
let olderCursor = null;
let hasOlder = false;
let loadingOlder = false;
let feedRefreshVersion = 0;
let conversationLoadVersion = 0;
let feedConversations = [];
let chatView = "feed";
const localConversations = new Map();
const submissionErrors = new Map();

function showFeed() {
  conversationLoadVersion += 1;
  conversationId = null;
  chatView = "feed";
  if (threadView) threadView.hidden = true;
  if (feed) feed.hidden = false;
  if (chatSurface) chatSurface.dataset.chatView = "feed";
  if (clarificationStatus) clarificationStatus.hidden = true;
}

function showThread() {
  chatView = "thread";
  if (threadView) threadView.hidden = false;
  if (feed) feed.hidden = true;
  if (chatSurface) chatSurface.dataset.chatView = "thread";
}

function renderFeedStatus(message = "") {
  if (!feedStatusElement) return;
  feedStatusElement.textContent = message;
  feedStatusElement.hidden = !message;
}

function feedStatus(status) {
  return ({completed: "Completada", partial: "Parcial", needs_attention: "Espera aclaración", failed: "Error", cancelled: "Cancelada"})[status] ?? "Recibida";
}

function renderFeed(conversations) {
  if (!feed) return;
  feedConversations = Array.isArray(conversations) ? conversations : [];
  const items = new Map(feedConversations
    .filter((item) => item && typeof item.conversation_id === "string")
    .map((item) => [item.conversation_id, item]));
  for (const [id, local] of localConversations) if (!items.has(id)) items.set(id, local);
  feed.replaceChildren();
  if (!items.size) {
    const empty = document.createElement("p");
    empty.className = "feed-empty";
    empty.textContent = "Aún no hay solicitudes. Escribe abajo para empezar.";
    feed.append(empty);
    return;
  }
  for (const item of items.values()) {
    if (!item || typeof item.conversation_id !== "string") continue;
    const card = document.createElement("article");
    card.dataset.conversationId = item.conversation_id;
    const state = feedStatus(item.status);
    card.className = `feed-card feed-${item.status === "completed" ? "completed" : item.status === "failed" ? "error" : "pending"}`;
    const heading = document.createElement("div");
    heading.className = "feed-card-heading";
    const open = document.createElement("button");
    open.type = "button";
    open.className = "feed-open";
    open.textContent = item.initial_message || item.latest_message || "Nueva solicitud";
    open.addEventListener("click", () => { void displayConversation(item.conversation_id); });
    const donut = document.createElement("span");
    donut.className = `feed-donut ${item.status === "completed" ? "is-complete" : ""}`;
    donut.setAttribute("role", "img");
    donut.setAttribute("aria-label", `Estado: ${state}`);
    const meta = document.createElement("p");
    meta.className = "feed-meta";
    const date = typeof item.created_at === "string" ? new Date(item.created_at) : null;
    const dateText = date && !Number.isNaN(date.valueOf()) ? date.toLocaleString() : "Fecha no disponible";
    meta.textContent = `${dateText} · ${state} · ${Number.isInteger(item.response_count) ? item.response_count : 0} respuestas`;
    heading.append(open, donut);
    card.append(heading, meta);
    if (typeof item.summary === "string" && item.summary) {
      const summary = document.createElement("p");
      summary.className = "feed-summary";
      summary.textContent = item.summary;
      card.append(summary);
    }
    const deliveryError = submissionErrors.get(item.conversation_id);
    if (deliveryError) {
      const error = document.createElement("p");
      error.className = "feed-error";
      error.textContent = deliveryError.message;
      card.append(error);
      if (deliveryError.retryable && deliveryError.submission) {
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "feed-retry";
        retry.textContent = "Reintentar esta solicitud";
        retry.addEventListener("click", () => {
          submissionErrors.delete(item.conversation_id);
          void sendSubmission(deliveryError.submission, true);
        });
        card.append(retry);
      }
    }
    const actions = document.createElement("div");
    actions.className = "feed-actions";
    if (item.request_detail) {
      const detail = document.createElement("button");
      detail.type = "button";
      detail.className = "feed-detail";
      detail.textContent = "Detalles";
      detail.addEventListener("click", () => openRequestDetail(item.request_detail));
      actions.append(detail);
    }
    if (item.note_result_snapshot) {
      const notes = document.createElement("button");
      notes.type = "button";
      notes.className = "feed-notes";
      notes.textContent = "Ver notas";
      notes.addEventListener("click", () => {
        selectSurface("notes");
        document.dispatchEvent(new CustomEvent("odyssey:open-note-snapshot", {detail: item.note_result_snapshot}));
      });
      actions.append(notes);
    }
    if (actions.children.length) card.append(actions);
    feed.append(card);
  }
}

async function refreshFeed() {
  const version = ++feedRefreshVersion;
  try {
    const index = await requestConversation({endpoint: conversationEndpoint, operation: "list"});
    if (version === feedRefreshVersion) {
      const items = Array.isArray(index.conversations) ? index.conversations : [];
      for (const item of items) localConversations.delete(item.conversation_id);
      renderFeed(items);
      renderFeedStatus("");
    }
  } catch {
    if (version === feedRefreshVersion) renderFeedStatus("No se ha podido actualizar el feed. Tus solicitudes siguen disponibles al volver a intentarlo.");
    throw new Error("conversation feed refresh failed");
  }
}

function showDeploymentMarker() {
  const deployment = globalThis.ODYSSEY_DEPLOYMENT;
  if (!deployment || deployment.environment !== "DEV") return;
  const marker = document.createElement("p");
  marker.className = "deployment-marker";
  marker.textContent = deployment.commit ? "DEV · " + deployment.commit.slice(0, 12) : "DEV";
  document.querySelector(".brand")?.append(marker);
}

showDeploymentMarker();

// Application controllers remain mounted for the page lifetime so each surface keeps its local state.
if (notesSurface) {
  mountNotes(notesSurface, {endpoint: document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes"});
}
if (calendarSurface) {
  mountCalendar(calendarSurface, {endpoint: document.querySelector('meta[name="odyssey-calendar-endpoint"]')?.content ?? "/api/calendar"});
}
function selectSurface(surface) {
  const active = ["chat", "notes", "calendar"].includes(surface) ? surface : "chat";
  if (chatSurface) chatSurface.hidden = active !== "chat";
  if (notesSurface) notesSurface.hidden = active !== "notes";
  if (calendarSurface) calendarSurface.hidden = active !== "calendar";
  document.documentElement.dataset.activeView = active;
  chatTab?.setAttribute("aria-current", active === "chat" ? "page" : "false");
  notesTab?.setAttribute("aria-current", active === "notes" ? "page" : "false");
  calendarTab?.setAttribute("aria-current", active === "calendar" ? "page" : "false");
}
chatTab?.addEventListener("click", () => selectSurface("chat"));
calendarChatTab?.addEventListener("click", () => selectSurface("chat"));
notesTab?.addEventListener("click", () => selectSurface("notes"));
calendarNotesTab?.addEventListener("click", () => selectSurface("notes"));
calendarTab?.addEventListener("click", () => selectSurface("calendar"));
notesCalendarTab?.addEventListener("click", () => selectSurface("calendar"));
document.addEventListener("odyssey:open-note", () => selectSurface("notes"));
document.addEventListener("odyssey:open-calendar-day", () => selectSurface("calendar"));
selectSurface("chat");

function conversationPayload() {
  return conversationId ? {conversation_id: conversationId} : {};
}

async function displayConversation(requestedId) {
  const version = ++conversationLoadVersion;
  showThread();
  let data;
  try {
    data = await requestConversation({
      endpoint: conversationEndpoint,
      operation: requestedId === "main" ? "main" : "load",
      payload: {conversation_id: requestedId, limit: 40},
    });
  } catch {
    if (version === conversationLoadVersion) {
      showFeed();
      renderFeedStatus("No se ha podido abrir este hilo. El feed y tus solicitudes siguen disponibles.");
    }
    return;
  }
  if (version !== conversationLoadVersion || data.conversation_id !== requestedId) return;
  conversationId = requestedId;
  localConversations.delete(requestedId);
  olderCursor = data.before ?? null;
  hasOlder = data.has_older === true;
  conversation.replaceChildren();
  retrySubmissions.clear();
  recoveryControls.clear();
  const userMessages = new Map();
  for (const turn of data.turns ?? []) {
    const message = appendMessage(turn.role === "assistant" ? "odyssey" : "user", turn.text, turn.status);
    if (turn.role === "user" && typeof turn.request_id === "string") userMessages.set(turn.request_id, message);
    if (turn.role === "assistant") {
      appendDetailButton(message, turn.request_detail);
      appendNoteSetAffordance(message, turn.note_result_snapshot);
    }
  }
  const recoverable = findRecoverableSubmission(data.turns, conversationId);
  if (recoverable) {
    retrySubmissions.set(recoverable.requestId, recoverable);
    appendRecoveryControl(recoverable, userMessages.get(recoverable.requestId));
  }
  conversation.scrollTop = conversation.scrollHeight;
}

async function loadMainConversation() {
  const index = await requestConversation({endpoint: conversationEndpoint, operation: "list"});
  renderFeed(Array.isArray(index.conversations) ? index.conversations : []);
  showFeed();
}

void (async () => {
  try {
    await loadMainConversation();
  } catch {
    showFeed();
    renderFeedStatus("No se ha podido cargar el feed. Puedes seguir escribiendo o volver a intentarlo más tarde.");
  }
})();

backToFeedButton?.addEventListener("click", () => showFeed());
newRequestButton?.addEventListener("click", () => {
  showFeed();
  input.focus();
});

let activeRequestCount = 0;
function setBusy(isBusy) {
  activeRequestCount = Math.max(0, activeRequestCount + (isBusy ? 1 : -1));
  sendButton.setAttribute("aria-label", activeRequestCount ? `Enviando ${activeRequestCount} solicitudes` : "Enviar");
  sendButton.setAttribute("aria-busy", activeRequestCount ? "true" : "false");
}

function appendMessage(role, message, status = "", {prepend = false, scroll = true, conversationId: threadId = null} = {}) {
  const article = document.createElement("article");
  article.className = "message message-" + role;
  if (threadId) article.dataset.conversationId = threadId;
  const label = document.createElement("p");
  label.className = "eyebrow";
  label.textContent = role === "user" ? "Tú" : "Odyssey";
  const body = document.createElement("p");
  body.className = "message-text";
  body.textContent = message;
  const header = document.createElement("div");
  header.className = "message-header";
  header.append(label);
  article.append(header, body);
  if (status === "partial") {
    const notice = document.createElement("p");
    notice.className = "partial-notice";
    notice.textContent = "La respuesta puede ser incompleta.";
    article.append(notice);
  }
  if (prepend) conversation.prepend(article); else conversation.append(article);
  if (scroll) conversation.scrollTop = conversation.scrollHeight;
  return article;
}

async function loadOlderConversation() {
  if (!hasOlder || !olderCursor || loadingOlder) return;
  loadingOlder = true;
  const threadId = conversationId;
  const cursor = olderCursor;
  const previousHeight = conversation.scrollHeight;
  const previousTop = conversation.scrollTop;
  try {
    const data = await requestConversation({endpoint: conversationEndpoint, operation: "load", payload: {conversation_id: threadId, limit: 40, before: cursor}});
    if (threadId !== conversationId || cursor !== olderCursor) return;
    for (const turn of [...(data.turns ?? [])].reverse()) {
      const message = appendMessage(turn.role === "assistant" ? "odyssey" : "user", turn.text, turn.status, {prepend: true, scroll: false});
      if (turn.role === "assistant") {
        appendDetailButton(message, turn.request_detail);
        appendNoteSetAffordance(message, turn.note_result_snapshot);
      }
    }
    olderCursor = data.before ?? null;
    hasOlder = data.has_older === true;
    conversation.scrollTop = previousTop + conversation.scrollHeight - previousHeight;
  } catch {
    // The current bounded page remains usable when older presentation history is unavailable.
  } finally {
    loadingOlder = false;
  }
}

conversation.addEventListener("scroll", () => {
  if (conversation.scrollTop <= 80) void loadOlderConversation();
});

function appendDetailButton(article, detail) {
  if (!detail || !requestDetailSheet || article.querySelector(".detail-button")) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "detail-button";
  button.setAttribute("aria-label", "Ver detalles de esta solicitud");
  button.append(createIcon("info"));
  button.addEventListener("click", () => openRequestDetail(detail));
  article.querySelector(".message-header")?.append(button);
}

function appendNoteSetAffordance(article, snapshot) {
  if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot) ||
      !Array.isArray(snapshot.note_ids) || !Number.isInteger(snapshot.total) ||
      typeof snapshot.truncated !== "boolean" ||
      (snapshot.version !== 1 && snapshot.version !== 2) ||
      (snapshot.version === 1 && typeof snapshot.query !== "string") ||
      (snapshot.version === 2 && (snapshot.kind !== "affected_notes" || snapshot.total < 1))) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "note-set-button";
  const visible = snapshot.truncated ? `${snapshot.note_ids.length} de ${snapshot.total}` : snapshot.total;
  button.textContent = snapshot.total === 1 ? "Ver nota" : `Ver ${visible} notas`;
  button.addEventListener("click", () => {
    selectSurface("notes");
    document.dispatchEvent(new CustomEvent("odyssey:open-note-snapshot", {detail: snapshot}));
  });
  article.append(button);
}

function appendDetailLine(parent, label, value) {
  if (value === null || value === undefined || value === "") return;
  const line = document.createElement("p");
  line.className = "detail-line";
  const name = document.createElement("span");
  name.className = "detail-label";
  name.textContent = label;
  const content = document.createElement("span");
  content.textContent = String(value);
  line.append(name, content);
  parent.append(line);
}

function openRequestDetail(detail) {
  requestDetailContent.replaceChildren();
  requestDetailTitle.textContent = "Detalles de la solicitud";
  appendDetailLine(requestDetailContent, "Solicitud", detail.request_id);
  appendDetailLine(requestDetailContent, "Espera observada en el navegador", formatDuration(detail.operational.browser_product_duration_ms));
  appendDetailLine(requestDetailContent, "Ejecución de producto en runtime", formatDuration(detail.operational.product_execution_duration_ms));
  appendDetailLine(requestDetailContent, "Espera observada en cola", formatDuration(detail.operational.queue_wait_duration_ms));
  appendDetailLine(requestDetailContent, "Latencia total", formatDuration(detail.operational.total_duration_ms));
  appendDetailLine(requestDetailContent, "Duración sumada de llamadas proveedor", formatCallDurationTotal(detail.operational.stages));
  appendDetailLine(requestDetailContent, "Coste estimado", formatEstimatedCost(detail.estimated_cost));
  appendDetailLine(requestDetailContent, "Base de precios", detail.estimated_cost?.pricing_basis);
  appendOperationalGraph(requestDetailContent, detail.operational);
  const stages = document.createElement("section");
  stages.className = "detail-section";
  const heading = document.createElement("h3");
  heading.textContent = "Etapas";
  stages.append(heading);
  for (const stage of detail.operational.stages) {
    const row = document.createElement("article");
    row.className = "detail-stage";
    appendDetailLine(row, "Etapa", stage.name);
    appendDetailLine(row, "Resultado", stage.outcome);
    appendDetailLine(row, "Duración", formatDuration(stage.duration_ms));
    appendDetailLine(row, "Inicio relativo", formatDuration(stage.start_offset_ms));
    appendDetailLine(row, "Coste de etapa", formatStageCost(stage.estimated_cost_usd));
    appendDetailLine(row, "Modelo", stage.model);
    appendDetailLine(row, "Razonamiento", stage.reasoning_effort);
    appendDetailLine(row, "Error", stage.error_category);
    appendDetailLine(row, "Llamadas de proveedor", stage.provider_calls.length || null);
    if (stage.usage) appendDetailLine(row, "Tokens", formatUsage(stage.usage));
    if (stage.input_sizes) appendDetailLine(row, "Tamaños de entrada", formatUsage(stage.input_sizes));
    for (const call of stage.provider_calls) {
      appendDetailLine(row, call.name || "Proveedor", `${call.model || "No disponible"} · ${formatDuration(call.duration_ms)}`);
      appendDetailLine(row, "Resultado de proveedor", call.outcome);
      if (call.usage) appendDetailLine(row, "Tokens de proveedor", formatUsage(call.usage));
      appendDetailLine(row, "Respuesta del proveedor", call.response_id);
      appendDetailLine(row, "Caracteres de salida", call.output_text_chars);
      if (call.input_sizes) appendDetailLine(row, "Tamaños de entrada", formatUsage(call.input_sizes));
      appendDetailLine(row, "Intentos", call.attempt_count);
    }
    stages.append(row);
  }
  requestDetailContent.append(stages);
  if (detail.changes) {
    const changes = document.createElement("section");
    changes.className = "detail-section";
    const heading = document.createElement("h3");
    heading.textContent = "Cambios";
    changes.append(heading);
    appendDetailLine(changes, "Notas afectadas", detail.changes.affected_stable_note_ids.length || null);
    for (const unit of detail.changes.units) {
      appendDetailLine(changes, unit.operation || "Unidad", unit.status);
    }
    requestDetailContent.append(changes);
  }
  requestDetailSheet.showModal();
}

function formatDuration(value) {
  return typeof value === "number" ? `${Math.round(value)} ms` : "No disponible";
}

function formatEstimatedCost(value) {
  return value?.status === "estimated" && typeof value.amount_usd === "number"
    ? `~$${value.amount_usd.toFixed(6)}`
    : "No disponible";
}

function formatStageCost(value) {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? `~$${value.toFixed(6)} (estimación informada por runtime)`
    : "No disponible";
}

function formatCallDurationTotal(stages) {
  const calls = stages.flatMap((stage) => stage.provider_calls);
  if (!calls.length || calls.some((call) => typeof call.duration_ms !== "number")) return "No disponible";
  return `${Math.round(calls.reduce((total, call) => total + call.duration_ms, 0))} ms (suma; llamadas paralelas pueden solaparse)`;
}

function appendOperationalGraph(parent, operational) {
  const section = document.createElement("section");
  section.className = "detail-section";
  const heading = document.createElement("h3");
  heading.textContent = "Ejecución observada";
  const note = document.createElement("p");
  note.className = "detail-muted";
  note.textContent = "Etapas y llamadas reales; se conservan intentos repetidos y sus tiempos relativos cuando están registrados. Cada llamada queda agrupada bajo su etapa fuente.";
  const graph = document.createElement("ol");
  graph.className = "call-graph";
  for (const [stageIndex, stage] of operational.stages.entries()) {
    const node = document.createElement("li");
    node.className = "call-graph-stage";
    node.dataset.stageIndex = String(stageIndex);
    const label = document.createElement("span");
    label.className = "call-graph-label";
    label.textContent = `${stage.name} · ${stage.outcome} · ${formatDuration(stage.duration_ms)}${stage.start_offset_ms === undefined ? "" : ` · +${formatDuration(stage.start_offset_ms)}`}`;
    node.append(label);
    if (stage.provider_calls.length) {
      const calls = document.createElement("ol");
      calls.className = "call-graph-calls";
      for (const [callIndex, call] of stage.provider_calls.entries()) {
        const child = document.createElement("li");
        child.dataset.callIndex = String(callIndex);
        child.textContent = `${call.name} · ${call.outcome} · ${call.model || "modelo no disponible"} · ${formatDuration(call.duration_ms)}${call.start_offset_ms === undefined ? "" : ` · +${formatDuration(call.start_offset_ms)}`}`;
        calls.append(child);
      }
      node.append(calls);
    }
    graph.append(node);
  }
  section.append(heading, note, graph);
  parent.append(section);
}

function formatUsage(usage) {
  return Object.entries(usage).map(([key, value]) => `${key}: ${value}`).join(" · ");
}

function appendLoading(threadId = conversationId) {
  const loading = appendMessage("odyssey", "Odyssey está trabajando…", "", {conversationId: threadId});
  loading.classList.add("message-loading");
  return loading;
}

function appendRetryControl(submission, label = "Reintentar") {
  const retry = document.createElement("button");
  retry.type = "button";
  retry.className = "retry-button";
  retry.textContent = label;
  retry.addEventListener("click", () => {
    if (retrySubmissions.get(submission.requestId) !== submission) return;
    retrySubmissions.delete(submission.requestId);
    retry.remove();
    void sendSubmission(submission, true);
  });
  conversation.append(retry);
  conversation.scrollTop = conversation.scrollHeight;
}

function appendRecoveryControl(submission, userMessage) {
  const control = document.createElement("div");
  control.className = "recovery-control";
  control.dataset.requestId = submission.requestId;
  const text = document.createElement("p");
  text.textContent = "Esta solicitud no tiene una respuesta guardada.";
  const action = document.createElement("button");
  action.type = "button";
  action.className = "recovery-action";
  action.textContent = "Recuperar resultado";
  action.addEventListener("click", () => {
    if (retrySubmissions.get(submission.requestId) !== submission || recoveryControls.get(submission.requestId) !== control) return;
    action.disabled = true;
    action.textContent = "Recuperando…";
    control.dataset.state = "recovering";
    void sendSubmission(submission, true, control);
  });
  control.append(text, action);
  (userMessage ?? conversation).append(control);
  recoveryControls.set(submission.requestId, control);
  conversation.scrollTop = conversation.scrollHeight;
}

function restoreRecoveryControl(control) {
  const action = control.querySelector(".recovery-action");
  if (!action) return;
  action.disabled = false;
  action.textContent = "Recuperar resultado";
  control.dataset.state = "retryable";
}

function failRecoveryControl(control) {
  const text = control.querySelector("p");
  if (text) text.textContent = "No se ha podido recuperar el resultado.";
  control.querySelector(".recovery-action")?.remove();
  control.dataset.state = "failed";
  retrySubmissions.delete(control.dataset.requestId);
  recoveryControls.delete(control.dataset.requestId);
}

function removeRecoveryControl(control) {
  if (control?.dataset?.requestId) recoveryControls.delete(control.dataset.requestId);
  control?.remove();
}

function appendContinuityWarning(threadId = conversationId) {
  const warning = document.createElement("p");
  warning.className = "continuity-warning";
  if (threadId) warning.dataset.conversationId = threadId;
  warning.textContent = "La respuesta se ha obtenido, pero no se ha podido guardar la continuidad de esta conversación.";
  conversation.append(warning);
  conversation.scrollTop = conversation.scrollHeight;
}

function renderProductResult(result, threadId = conversationId) {
  if (chatView !== "thread" || conversationId !== threadId) return;
  const message = appendMessage("odyssey", result.message, result.status, {conversationId: threadId});
  message.querySelector(".eyebrow").textContent = resultLabel(result);
  if (result.kind === "acknowledgement" && result.note_result_snapshot?.kind === "affected_notes") {
    message.querySelector(".message-text").textContent = "Guardado";
    message.classList.add("message-acknowledgement");
  }
  appendDetailButton(message, result.request_detail);
  appendNoteSetAffordance(message, result.note_result_snapshot);
  appendClarificationCard(message, result.clarification);
  if (clarificationStatus) clarificationStatus.hidden = result.kind !== "clarification";
}

function appendClarificationCard(article, clarification) {
  if (!clarification?.options?.length) return;
  article.classList.add("message-clarification");
  const list = document.createElement("div");
  list.className = "clarification-options";
  clarification.options.forEach((option) => {
    const row = document.createElement("article");
    row.className = "clarification-option";
    const heading = document.createElement("h3");
    heading.textContent = option.label;
    const controls = document.createElement("div");
    controls.className = "clarification-controls";
    const inspect = document.createElement("button");
    inspect.type = "button";
    inspect.textContent = "Ver nota";
    inspect.addEventListener("click", () => {
      selectSurface("notes");
      document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: option.id}}));
    });
    controls.append(inspect);
    row.append(heading);
    if (option.note_type && option.evidence) {
      const type = document.createElement("p");
      type.className = "clarification-type";
      type.textContent = option.note_type;
      const evidence = document.createElement("p");
      evidence.className = "clarification-evidence";
      evidence.textContent = option.evidence;
      row.append(type, evidence);
    }
    row.append(controls);
    list.append(row);
  });
  const notice = document.createElement("p");
  notice.className = "clarification-notice";
  notice.textContent = "La solicitud queda esperando aclaración. Esta versión todavía no puede continuarla con una respuesta; puedes iniciar una solicitud nueva abajo.";
  article.append(list, notice);
}

function resultLabel(result) {
  return {
    acknowledgement: result.note_result_snapshot?.kind === "affected_notes" ? "Guardado" : "Hecho",
    clarification: "Aclara tu solicitud",
    note_set: "Notas encontradas",
    cannot_answer: "No puedo responder",
    empty: "Sin resultados",
    error: "No completado",
  }[result.kind] ?? "Odyssey";
}

async function sendSubmission(submission, isRetry = false, activeRecoveryControl = null) {
  const targetConversationId = submission.conversationId || conversationId;
  const isVisibleThread = () => chatView === "thread" && conversationId === targetConversationId;
  if (!localConversations.has(targetConversationId)) {
    localConversations.set(targetConversationId, {
      conversation_id: targetConversationId,
      initial_message: submission.request,
      status: "pending",
      response_count: 0,
      created_at: new Date().toISOString(),
    });
  }
  renderFeed(feedConversations);
  if (!isRetry && isVisibleThread()) appendMessage("user", submission.request, "", {conversationId: targetConversationId});
  const loading = isVisibleThread() ? appendLoading(targetConversationId) : null;
  setBusy(true);
  try {
    if (!targetConversationId) throw new ProductRequestError("No se pudo crear el hilo de conversación.", true);
    await requestConversation({
      endpoint: conversationEndpoint,
      operation: "create",
      payload: {conversation_id: targetConversationId},
    });
    void refreshFeed().catch(() => {});
    const result = await requestProductResult({endpoint, submission, conversationId: targetConversationId});
    retrySubmissions.delete(submission.requestId);
    submissionErrors.delete(targetConversationId);
    localConversations.delete(targetConversationId);
    loading?.remove();
    removeRecoveryControl(activeRecoveryControl);
    await renderProductResultWithContinuity({
      result,
      renderResult: (value) => {
        if (isVisibleThread()) renderProductResult(value, targetConversationId);
      },
      persistAssistantTurn: async () => {
        if (!targetConversationId) return;
        await requestConversation({
          endpoint: conversationEndpoint,
          operation: "turn",
          payload: {
            conversation_id: targetConversationId,
            request_id: submission.requestId,
            role: "assistant",
            text: result.message,
            status: result.status,
            request_detail: result.request_detail,
            note_result_snapshot: result.note_result_snapshot,
          },
        });
      },
      warnContinuity: () => { if (isVisibleThread()) appendContinuityWarning(targetConversationId); },
    });
    void refreshFeed().catch(() => {});
  } catch (error) {
    const retryable = error instanceof ProductRequestError && error.retryable;
    if (retryable) retrySubmissions.set(submission.requestId, submission);
    else retrySubmissions.delete(submission.requestId);
    loading?.remove();
    localConversations.set(targetConversationId, {
      ...(localConversations.get(targetConversationId) ?? {}),
      conversation_id: targetConversationId,
      initial_message: submission.request,
      status: "failed",
      response_count: 0,
      created_at: new Date().toISOString(),
    });
    submissionErrors.set(targetConversationId, {
      message: retryable
        ? "No se ha podido confirmar esta solicitud. Puedes reintentar la misma entrega."
        : "Odyssey no ha podido procesar esta solicitud.",
      retryable,
      submission: retryable ? submission : null,
    });
    if (activeRecoveryControl) {
      if (retryable) {
        restoreRecoveryControl(activeRecoveryControl);
      } else {
        failRecoveryControl(activeRecoveryControl);
      }
      return;
    }
    if (isVisibleThread()) {
      const message = appendMessage("odyssey", submissionErrors.get(targetConversationId).message, "", {conversationId: targetConversationId});
      message.classList.add("message-error");
      if (retryable) appendRetryControl(submission);
    }
    renderFeed(feedConversations);
    void refreshFeed().catch(() => {});
  } finally {
    setBusy(false);
    input.focus();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  let submission;
  try {
    submission = createSubmission(input.value, globalThis.crypto, createConversationId(globalThis.crypto));
  } catch {
    input.focus();
    return;
  }
  input.value = "";
  showFeed();
  void sendSubmission(submission);
});

input.addEventListener("keydown", (event) => {
  if (globalThis.matchMedia?.("(pointer: coarse)").matches) return;
  if (event.key !== "Enter" || event.isComposing) return;
  if (event.shiftKey) return;
  event.preventDefault();
  form.requestSubmit();
});

document.querySelector("#request-detail-close")?.addEventListener("click", () => {
  requestDetailSheet?.close();
});
