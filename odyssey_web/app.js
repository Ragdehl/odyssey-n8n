import {
  ProductRequestError,
  createConversationId,
  createSubmission,
  findRecoverableSubmission,
  validateProductResponse,
  renderProductResultWithContinuity,
  requestProductResult,
  requestConversation,
} from "./client.js";
import {appendBodySegments, appendFactPresentation, openFactReferenceEditor, createReferenceChip, mountNotes, typeIcon} from "./notes.js";
import {requestNotes} from "./notes-client.js";
import {mountCalendar} from "./calendar.js";
import {mountInsights} from "./insights.js";
import {renderInsightsChart} from "./insights-chart.js";
import {renderAthenaDemos} from "./insights-chart.js";
import {createIcon} from "./icons.js";
import {createSpeakerAvatarFor, speakerIdentity} from "./speaker-identities.js";
import {createProcessingIndicator, renderJourneyFlow, startProgressPolling} from "./progress.js";
import {mountPreferences} from "./preferences.js";
import {uiText as t} from "./ui-text.js";

const form = document.querySelector("#odyssey-form");
const input = document.querySelector("#request-input");
const sendButton = document.querySelector("#send-button");
const conversation = document.querySelector("#interaction");
const feed = document.querySelector("#odyssey-feed");
const threadView = document.querySelector("#thread-view");
const feedStatusElement = document.querySelector("#feed-status");
const backToFeedButton = document.querySelector("#back-to-feed");
const newRequestButton = document.querySelector("#new-request");
const cancelRequestButton = document.querySelector("#cancel-request");
const endpoint = document.querySelector('meta[name="odyssey-api-endpoint"]')?.content ?? "/api/request";
const requestDetailSheet = document.querySelector("#request-detail-sheet");
const requestDetailTitle = document.querySelector("#request-detail-title");
const requestDetailContent = document.querySelector("#request-detail-content");
const archiveDialog = document.querySelector("#conversation-archive-dialog");
const archiveDialogTitle = document.querySelector("#conversation-archive-title");
const archiveDialogMessage = document.querySelector("#conversation-archive-message");
const archiveDialogCancel = document.querySelector("#conversation-archive-cancel");
const archiveDialogConfirm = document.querySelector("#conversation-archive-confirm");
const conversationEndpoint = document.querySelector('meta[name="odyssey-conversation-endpoint"]')?.content ?? "/api/conversation";

const ATHENA_WELCOME_CONVERSATION_ID = "athena-welcome-v1";
const chatSurface = document.querySelector("#chat-surface");
const notesSurface = document.querySelector("#notes-surface");
const calendarSurface = document.querySelector("#calendar-surface");
const insightsSurface = document.querySelector("#insights-surface");
const notesTab = document.querySelector("#notes-tab");
const calendarTab = document.querySelector("#calendar-tab");
const insightsTab = document.querySelector("#insights-tab");
const activeRealmIcon = document.querySelector("#active-realm-icon");
const activeRealmTitle = document.querySelector("#chat-title");
const activeRealmSubtitle = document.querySelector("#realm-subtitle");
const conversationSearch = document.querySelector("#conversation-search");
const conversationFilter = document.querySelector("#conversation-filter");
const newChatButton = document.querySelector("#new-chat");
const clarificationStatus = document.querySelector("#clarification-status");
const devDetailsEnabled = globalThis.ODYSSEY_DEPLOYMENT?.environment === "DEV";

const preferenceController = mountPreferences({
  saveLanguage: async language => requestConversation({endpoint: conversationEndpoint, operation: "preferences", payload: {language}}),
});

for (const [button, icon, label] of [
  [notesTab, "notes", t("journey.ai.hades.name")],
  [calendarTab, "calendar", t("journey.ai.kronos.name")],
  [insightsTab, "insights", t("journey.ai.iris.name")],
]) {
  if (!button) continue;
  button.replaceChildren(createIcon(icon));
  button.setAttribute("aria-label", label);
  button.title = label;
}

for (const [button, icon, label] of [
  [backToFeedButton, "chevron-left", t("ui.backFeed")],
  [newRequestButton, "plus", t("ui.newMessage")],
  [cancelRequestButton, "close", t("thread.cancel")],
  [document.querySelector("#notes-filter-clear"), "close", t("ui.clear")],
  [document.querySelector("#notes-filter-form button[type=submit]"), "check", t("ui.apply")],
]) {
  if (!button) continue;
  button.replaceChildren(createIcon(icon));
  button.setAttribute("aria-label", label);
  button.title = label;
}

if (sendButton) {
  sendButton.replaceChildren(createIcon("orfeo"));
  sendButton.setAttribute("aria-label", t("feed.send"));
}

const notesSearchIcon = document.querySelector("#notes-search-icon");
if (notesSearchIcon) notesSearchIcon.replaceChildren(createIcon("atlas"));

for (const [selector, iconName, label] of [
  ["#notes-filters", "filter", t("ui.filter")],
  ["#notes-filter-close", "close", t("ui.close")],
  ["#request-detail-close", "close", t("ui.close")],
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
let threadNoteLabelsStale = false;
const localConversations = new Map();
let feedFilter = "active";
let feedSearch = "";
const activeProgressByConversation = new Map();
const activeSubmissionsByConversation = new Map();
const progressViewsByRequest = new Map();
const journeyViewsByRequest = new Map();
const submissionErrors = new Map();
const threadStates = new Map();
let resendDraft = null;
let archiveTargetId = null;
let archiveReturnFocus = null;
let feedLongPress = null;
let feedLongPressTimer = null;

function showFeed() {
  conversationLoadVersion += 1;
  conversationId = null;
  chatView = "feed";
  if (threadView) threadView.hidden = true;
  if (chatSurface) chatSurface.dataset.chatView = "feed";
  if (clarificationStatus) clarificationStatus.hidden = true;
  renderFeed(feedConversations);
  updateThreadComposer();
  selectSurface("notes");
}

function showThread() {
  chatView = "thread";
  if (threadView) threadView.hidden = false;
  if (chatSurface) chatSurface.dataset.chatView = "thread";
  updateThreadComposer();
}

function isGuideResponse(value) {
  return value?.speaker_id === "athena_guide" ||
    value?.presentations?.some(item => item.speaker_id === "athena_guide") === true;
}

function updateThreadComposer() {
  if (!form) return;
  const active = conversationId ? activeSubmissionsByConversation.get(conversationId) : null;
  const state = conversationId ? threadStates.get(conversationId) : null;
  const activeSubmission = active ? [...active.values()].at(-1) : null;
  const currentRequestId = activeSubmission?.requestId ?? (state?.active ? state.requestId : null);
  const editingCancelled = resendDraft?.sourceConversationId === conversationId;
  const mayContinue = state?.draft === true || state?.terminal === "clarification" ||
    (state?.terminal === "completed" && (state?.mode === "READ" ||
      (state?.mode === "unknown" && state?.conversationalSupport === true)));
  const inThread = chatView === "thread";
  form.hidden = inThread && conversationId !== null && !editingCancelled && !(mayContinue && state?.requireNewThread !== true);
  if (cancelRequestButton) {
    cancelRequestButton.hidden = !inThread || !currentRequestId;
    cancelRequestButton.disabled = state?.cancelRequested === true;
    cancelRequestButton.setAttribute("aria-label", state?.cancelRequested ? t("thread.cancelRequested") : t("thread.cancel"));
    cancelRequestButton.title = state?.cancelRequested ? t("thread.cancelRequested") : t("thread.cancel");
    cancelRequestButton.replaceChildren(createIcon(state?.cancelRequested ? "check" : "close"));
    if (currentRequestId) cancelRequestButton.dataset.requestId = currentRequestId;
  }
  if (newRequestButton) newRequestButton.hidden = !inThread;
}

function setRealmHeading(surface, speakerId = null) {
  if (!activeRealmTitle || !activeRealmSubtitle || !activeRealmIcon) return;
  const headings = {
    notes: ["notes", "journey.ai.hades.name", "realm.hades.subtitle"],
    calendar: ["calendar", "journey.ai.kronos.name", "realm.kronos.subtitle"],
    insights: ["insights", "journey.ai.iris.name", "realm.iris.subtitle"],
  };
  if (surface === "chat") {
    const speaker = speakerIdentity(speakerId ?? "odyssey");
    activeRealmIcon.replaceChildren(createIcon("chat"));
    activeRealmTitle.textContent = t("chat.conversation");
    activeRealmSubtitle.textContent = t("chat.with", {name: speaker.name});
    return;
  }
  const [icon, title, subtitle] = headings[surface] ?? headings.notes;
  activeRealmIcon.replaceChildren(createIcon(icon));
  activeRealmTitle.textContent = t(title);
  activeRealmSubtitle.textContent = t(subtitle);
}

function renderFeedStatus(message = "") {
  if (!feedStatusElement) return;
  feedStatusElement.textContent = message;
  feedStatusElement.hidden = !message;
}

function feedStatus(status) {
  return t(({pending: "feed.pending", queued: "feed.queued", preparing: "feed.preparing", prepared: "feed.prepared",
    executing: "feed.executing", in_progress: "feed.pending", completed: "feed.completed", partial: "feed.partialStatus",
    needs_attention: "feed.attention", failed: "feed.failed", cancelled: "feed.cancelled"})[status] ?? "feed.statusUnknown");
}

function renderFeed(conversations, {scrollToBottom = false} = {}) {
  if (!feed) return;
  const previousTop = feed.scrollTop;
  const wasAtBottom = feed.scrollHeight - feed.clientHeight - feed.scrollTop < 48;
  feedConversations = Array.isArray(conversations) ? conversations : [];
  const items = new Map(feedConversations
    .filter((item) => item && typeof item.conversation_id === "string")
    .map((item) => [item.conversation_id, item]));
  for (const [id, local] of localConversations) {
    const persisted = items.get(id);
    items.set(id, persisted
      ? {...local, ...persisted, initial_message: persisted.initial_message || local.initial_message,
        status: persisted.status ?? (local.status === "pending" ? local.status : null)}
      : local);
  }
  feed.replaceChildren();
  if (!items.size) {
    const empty = document.createElement("p");
    empty.className = "feed-empty";
    empty.textContent = t("feed.empty");
    feed.append(empty);
    return;
  }
  const ordered = [...items.values()].filter((item) => item && typeof item.conversation_id === "string")
    .sort((left, right) => {
      const leftTime = Date.parse(left.updated_at ?? left.created_at ?? "");
      const rightTime = Date.parse(right.updated_at ?? right.created_at ?? "");
      const comparable = (Number.isFinite(rightTime) ? rightTime : 0) - (Number.isFinite(leftTime) ? leftTime : 0);
      return comparable || left.conversation_id.localeCompare(right.conversation_id);
    }).filter((item) => {
      const archived = item.archived === true;
      if (feedFilter === "archived" ? !archived : archived) return false;
      const active = ["pending", "queued", "preparing", "prepared", "executing", "running", "in_progress", "needs_attention", "failed", "partial"].includes(item.status) || item.has_conversational_support === true || item.last_speaker_id === "athena_guide";
      const completed = ["completed", "cancelled"].includes(item.status);
      if (feedFilter === "active" && !active) return false;
      if (feedFilter === "completed" && !completed) return false;
      const locale = document.documentElement.lang || "es";
      const needle = feedSearch.trim().toLocaleLowerCase(locale);
      return !needle || `${item.initial_message ?? ""} ${item.latest_message ?? ""}`.toLocaleLowerCase(locale).includes(needle);
    });
  if (!ordered.length) {
    const empty = document.createElement("p");
    empty.className = "feed-empty";
    empty.textContent = t("chat.noMatches");
    feed.append(empty);
    return;
  }
  for (const item of ordered) {
    if (!item || typeof item.conversation_id !== "string") continue;
    const card = document.createElement("article");
    card.dataset.conversationId = item.conversation_id;
    const state = feedStatus(item.status);
    const stateClass = item.status === "completed" ? "completed"
      : item.status === "failed" || item.status === "cancelled" ? "error"
        : item.status === "needs_attention" || item.status === "partial" ? "attention"
          : ["pending", "queued", "preparing", "prepared", "executing", "in_progress"].includes(item.status) ? "pending"
            : "unknown";
    card.className = `feed-card feed-${stateClass}`;
    const heading = document.createElement("div");
    heading.className = "feed-card-heading";
    const open = document.createElement("button");
    open.type = "button";
    open.className = "feed-open";
    open.textContent = item.initial_message || item.latest_message || t("feed.new");
    open.addEventListener("click", () => { void displayConversation(item.conversation_id); });
    const donut = document.createElement("span");
    const active = ["pending", "queued", "preparing", "prepared", "executing", "running", "in_progress"].includes(item.status);
    donut.className = `feed-donut ${item.status === "completed" ? "is-complete" : active ? "is-indeterminate" : stateClass === "error" ? "is-error" : stateClass === "attention" ? "is-attention" : ""}`;
    donut.setAttribute("role", "img");
    donut.setAttribute("aria-label", t("feed.status", {status: state}));
    const meta = document.createElement("p");
    meta.className = "feed-meta";
    const updatedAt = item.updated_at ?? item.created_at;
    const date = typeof updatedAt === "string" ? new Date(updatedAt) : null;
    const dateText = date && !Number.isNaN(date.valueOf()) ? date.toLocaleString(document.documentElement.lang || "es") : t("feed.dateUnavailable");
    const responseCount = Number.isInteger(item.response_count) ? item.response_count : 0;
    meta.textContent = `${dateText} · ${state} · ${responseCount} ${t(responseCount === 1 ? "feed.reply" : "feed.replies")}`;
    heading.append(open, donut);
    const archive = document.createElement("button");
    archive.type = "button";
    archive.className = "feed-archive";
    archive.disabled = active || activeSubmissionsByConversation.has(item.conversation_id);
    const archiveLabel = item.archived === true ? t("chat.restore") : archive.disabled ? t("feed.archiveActive") : t("feed.archive");
    archive.setAttribute("aria-label", archiveLabel);
    archive.title = archiveLabel;
    archive.append(createIcon(item.archived === true ? "refresh" : "archive"));
    archive.addEventListener("click", () => item.archived === true
      ? void restoreConversation(item.conversation_id)
      : openArchiveDialog(item.conversation_id, archive));
    heading.append(archive);
    card.addEventListener("pointerdown", (event) => beginFeedLongPress(event, item.conversation_id, active || archive.disabled));
    card.addEventListener("pointermove", cancelFeedLongPressOnMove);
    card.addEventListener("pointerup", cancelFeedLongPress);
    card.addEventListener("pointercancel", cancelFeedLongPress);
    card.append(heading, meta);
    const activeProgress = activeProgressByConversation.get(item.conversation_id);
    if (activeProgress?.size) {
      for (const snapshot of activeProgress.values()) appendLiveProgress(card, snapshot);
    }
    else if (devDetailsEnabled) appendObservedMilestone(card, item.request_detail);
    const deliveryError = submissionErrors.get(item.conversation_id);
    if (typeof item.summary === "string" && item.summary && item.summary !== item.initial_message && item.summary !== deliveryError?.message) {
      const summary = document.createElement("p");
      summary.className = "feed-summary";
      summary.textContent = item.summary;
      card.append(summary);
    }
    if (deliveryError) {
      const error = document.createElement("p");
      error.className = "feed-error";
      error.textContent = deliveryError.message;
      card.append(error);
      if (deliveryError.retryable && deliveryError.submission) {
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "feed-retry";
      retry.append(createIcon("refresh"));
      retry.setAttribute("aria-label", t("feed.retry"));
      retry.title = t("feed.retry");
        retry.addEventListener("click", () => {
          submissionErrors.delete(item.conversation_id);
          void sendSubmission(deliveryError.submission, true);
        });
        card.append(retry);
      }
    }
    feed.append(card);
  }
  if (scrollToBottom || wasAtBottom) feed.scrollTop = feed.scrollHeight;
  else feed.scrollTop = previousTop;
}

async function restoreConversation(id) {
  try {
    await requestConversation({endpoint: conversationEndpoint, operation: "restore", payload: {conversation_id: id}});
    await refreshFeed();
  } catch { renderFeedStatus(t("chat.restoreError")); }
}

function beginFeedLongPress(event, conversationIdToArchive, active) {
  if (active || event.target?.closest?.("button")) return;
  cancelFeedLongPress();
  feedLongPress = {id: conversationIdToArchive, x: event.clientX, y: event.clientY, trigger: event.currentTarget};
  feedLongPressTimer = globalThis.setTimeout(() => {
    const current = feedLongPress;
    feedLongPress = null;
    feedLongPressTimer = null;
    if (current) openArchiveDialog(current.id, current.trigger);
  }, 600);
}

function cancelFeedLongPressOnMove(event) {
  if (feedLongPress && Math.hypot(event.clientX - feedLongPress.x, event.clientY - feedLongPress.y) > 12) cancelFeedLongPress();
}

function cancelFeedLongPress() {
  if (feedLongPressTimer) globalThis.clearTimeout(feedLongPressTimer);
  feedLongPressTimer = null;
  feedLongPress = null;
}

function openArchiveDialog(id, trigger) {
  archiveTargetId = id;
  archiveReturnFocus = trigger;
  archiveDialogTitle.textContent = t("feed.archive");
  archiveDialogMessage.textContent = t("feed.archiveConfirm");
  archiveDialogCancel.textContent = t("ui.close");
  archiveDialogConfirm.textContent = t("feed.archive");
  if (archiveDialog?.showModal) archiveDialog.showModal();
  else if (archiveDialog) archiveDialog.open = true;
  archiveDialogCancel?.focus?.();
}

function closeArchiveDialog() {
  if (archiveDialog?.close) archiveDialog.close();
  else if (archiveDialog) archiveDialog.open = false;
  const target = archiveReturnFocus;
  archiveTargetId = null;
  archiveReturnFocus = null;
  if (target?.isConnected) target.focus?.();
}

archiveDialogCancel?.addEventListener("click", closeArchiveDialog);
archiveDialog?.addEventListener("cancel", (event) => { event.preventDefault(); closeArchiveDialog(); });
archiveDialogConfirm?.addEventListener("click", async () => {
  if (!archiveTargetId) return;
  const id = archiveTargetId;
  archiveDialogConfirm.disabled = true;
  try {
    await requestConversation({endpoint: conversationEndpoint, operation: "archive", payload: {conversation_id: id}});
    localConversations.delete(id);
    feedConversations = feedConversations.filter((item) => item.conversation_id !== id);
    renderFeed(feedConversations);
    closeArchiveDialog();
  } catch {
    archiveDialogMessage.textContent = t("feed.archiveError");
    return;
  } finally {
    archiveDialogConfirm.disabled = false;
  }
  try { await refreshFeed(); }
  catch { renderFeedStatus(t("feed.refreshError")); }
  const nextOpen = feed?.querySelector?.(".feed-open");
  if (nextOpen) nextOpen.focus?.();
  else if (feed) { feed.tabIndex = -1; feed.focus?.(); }
});

async function refreshFeed() {
  const version = ++feedRefreshVersion;
  try {
    const index = await requestConversation({endpoint: conversationEndpoint, operation: "list", payload: {include_archived: feedFilter === "archived"}});
    if (version === feedRefreshVersion) {
      const items = Array.isArray(index.conversations) ? index.conversations : [];
      for (const item of items) {
        if (localConversations.get(item.conversation_id)?.status !== "pending") {
          localConversations.delete(item.conversation_id);
        }
      }
      renderFeed(items);
      renderFeedStatus("");
    }
  } catch {
    if (version === feedRefreshVersion) renderFeedStatus(t("feed.refreshError"));
    throw new Error("conversation feed refresh failed");
  }
}

// Application controllers remain mounted for the page lifetime so each surface keeps its local state.
let notesController = null;
let calendarController = null;
if (notesSurface) {
  notesController = mountNotes(notesSurface, {endpoint: document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes"});
}
if (calendarSurface) {
  calendarController = mountCalendar(calendarSurface, {endpoint: document.querySelector('meta[name="odyssey-calendar-endpoint"]')?.content ?? "/api/calendar", notesEndpoint: document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes"});
}
const insightsController = insightsSurface ? mountInsights(insightsSurface, {
  endpoint: document.querySelector('meta[name="odyssey-insights-endpoint"]')?.content ?? "/api/insights",
}) : null;
function selectSurface(surface, {refreshCalendar = true} = {}) {
  const previous = document.documentElement.dataset.activeView;
  const active = ["chat", "notes", "calendar", "insights"].includes(surface) ? surface : "notes";
  if (chatSurface) chatSurface.hidden = active !== "chat";
  if (notesSurface) notesSurface.hidden = active !== "notes";
  if (calendarSurface) calendarSurface.hidden = active !== "calendar";
  if (insightsSurface) insightsSurface.hidden = active !== "insights";
  document.documentElement.dataset.activeView = active;
  setRealmHeading(active);
  if (active !== "chat") preferenceController.close?.();
  notesTab?.setAttribute("aria-current", active === "notes" ? "page" : "false");
  calendarTab?.setAttribute("aria-current", active === "calendar" ? "page" : "false");
  insightsTab?.setAttribute("aria-current", active === "insights" ? "page" : "false");
  if (active === "notes") notesController?.refreshIfStale?.();
  if (active === "chat" && previous !== "chat" && threadNoteLabelsStale && chatView === "thread" && conversationId && !activeSubmissionsByConversation.has(conversationId)) {
    threadNoteLabelsStale = false;
    void displayConversation(conversationId);
  }
  if (active === "calendar" && previous !== "calendar" && refreshCalendar) void calendarController?.refresh?.();
  if (active === "insights") void insightsController?.refresh();
}
notesTab?.addEventListener("click", () => selectSurface("notes"));
calendarTab?.addEventListener("click", () => selectSurface("calendar"));
insightsTab?.addEventListener("click", () => selectSurface("insights"));
document.addEventListener("odyssey:interface-language-change", () => {
  for (const [button, label] of [[backToFeedButton, t("ui.backFeed")], [newRequestButton, t("ui.newMessage")],
    [notesTab, t("journey.ai.hades.name")], [calendarTab, t("journey.ai.kronos.name")],
    [insightsTab, t("journey.ai.iris.name")],
    [sendButton, activeRequestCount ? t("feed.sendBusy", {count: activeRequestCount}) : t("feed.send")],
    [document.querySelector("#notes-filter-clear"), t("ui.clear")],
    [document.querySelector("#notes-filter-form button[type=submit]"), t("ui.apply")],
    [document.querySelector("#notes-filters"), t("ui.filter")],
    [document.querySelector("#notes-filter-close"), t("ui.close")],
    [document.querySelector("#request-detail-close"), t("ui.close")]]) {
    if (button) { button.setAttribute("aria-label", label); button.title = label; }
  }
  renderFeed(feedConversations);
  for (const message of document.querySelectorAll(".message")) setMessageSpeaker(message, message.dataset.speakerId);
  for (const notice of document.querySelectorAll(".partial-notice")) notice.textContent = t("feed.partial");
  for (const notice of document.querySelectorAll(".continuity-warning")) notice.textContent = t("feed.continuity");
  for (const card of document.querySelectorAll(".message-clarification")) {
    const text = card.querySelector(".clarification-notice");
    if (text) text.textContent = t(card.dataset.continuation === "resume" ? "feed.clarifyResume" : "feed.clarifyNew");
  }
});
document.addEventListener("odyssey:open-note", () => selectSurface("notes"));
document.addEventListener("odyssey:open-forge", async (event) => {
  selectSurface("notes");
  await notesController?.openForgeFromGuide?.(event.detail?.scope ?? null);
});
document.addEventListener("odyssey:forge-return-to-chat", () => selectSurface("chat"));
document.addEventListener("odyssey:open-calendar-day", () => selectSurface("calendar", {refreshCalendar: false}));
document.addEventListener("odyssey:notes-mutated", (event) => {
  if (event.detail?.operation === "rename") threadNoteLabelsStale = true;
  if (["calendar", "thread"].includes(event.detail?.source)) notesController?.markStale?.();
  if (event.detail?.source !== "calendar") void calendarController?.refresh?.();
});
document.addEventListener("odyssey:navigate", (event) => selectSurface(event.detail?.view));
selectSurface("notes");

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
      renderFeedStatus(t("feed.openThreadError"));
    }
    return;
  }
  if (version !== conversationLoadVersion || data.conversation_id !== requestedId) return;
  preferenceController.close?.();
  selectSurface("chat");
  conversationId = requestedId;
  const lastAssistant = [...(data.turns ?? [])].reverse().find(turn => turn.role === "assistant");
  const speakerId = lastAssistant?.presentations?.at(-1)?.speaker_id ?? lastAssistant?.speaker_id;
  const hasUserTurn = (data.turns ?? []).some(turn => turn.role === "user");
  if (!threadStates.get(requestedId)?.active && !activeSubmissionsByConversation.get(requestedId)?.size && !data.has_older && !hasUserTurn && (!lastAssistant || isGuideResponse(lastAssistant))) {
    threadStates.set(requestedId, {mode: "unknown", terminal: "completed", conversationalSupport: true, active: false});
  }
  setRealmHeading("chat", speakerId);
  updateThreadComposer();
  localConversations.delete(requestedId);
  olderCursor = data.before ?? null;
  hasOlder = data.has_older === true;
  conversation.replaceChildren();
  retrySubmissions.clear();
  recoveryControls.clear();
  const userMessages = new Map();
  const recoveredIds = new Set();
  const answeredIds = new Set((data.turns ?? []).filter(turn => turn.role === "assistant").map(turn => turn.request_id));
  for (const turn of data.turns ?? []) {
    const message = turn.role === "assistant" && Array.isArray(turn.presentations)
      ? appendPresentationMessages(turn.presentations, requestedId, turn.request_id, turn.status)
      : appendMessage(turn.role === "assistant" ? "odyssey" : "user", turn.text, turn.status, {
        conversationId: requestedId, requestId: turn.request_id, speakerId: turn.speaker_id,
      });
    if (turn.role === "user" && typeof turn.request_id === "string") {
      userMessages.set(turn.request_id, message);
      if (turn.saved_result) recoveredIds.add(turn.request_id);
      if (!answeredIds.has(turn.request_id) && renderSavedDelivery(turn, requestedId)) recoveredIds.add(turn.request_id);
    }
    if (turn.role === "assistant") {
      const automaticWelcome = requestedId === ATHENA_WELCOME_CONVERSATION_ID &&
        turn.speaker_id === "athena_guide" &&
        /^athena-welcome-v1-(?:redesign-)?0[1-5]$/.test(turn.request_id);
      const refreshedWelcome = (data.turns ?? []).some(item => item.request_id?.startsWith(`${ATHENA_WELCOME_CONVERSATION_ID}-redesign-`));
      if (automaticWelcome && turn.request_id === `${ATHENA_WELCOME_CONVERSATION_ID}${refreshedWelcome ? "-redesign" : ""}-03`) appendWelcomeExample(message);
      if (automaticWelcome && turn.request_id === `${ATHENA_WELCOME_CONVERSATION_ID}${refreshedWelcome ? "-redesign" : ""}-02`) appendWelcomeSurfaceGuide(message);
      if (!turn.presentations?.some(item => typeof item.feedback_report === "string")) {
        appendFeedbackReport(message, turn.feedback_report, turn.feedback_report_original);
      }
      appendDetailButton(message, turn.request_detail);
      if (!automaticWelcome) attachJourney(message, turn.request_id, turn.request_detail, {snapshot: turn.note_result_snapshot, terminal: journeyTerminalForStatus(turn.status)});
      appendNoteSetAffordance(message, turn.note_result_snapshot);
      const sourceTurn = (data.turns ?? []).find(item => item.role === "user" && item.request_id === turn.request_id);
      if (sourceTurn?.saved_result?.product_reason === "CANCELLED_NO_EFFECTS") {
        renderCancelledEditResend(turn.request_id, requestedId, message);
      }
    }
  }
  if (requestedId === ATHENA_WELCOME_CONVERSATION_ID && (data.turns ?? []).some(turn => turn.role === "user")) {
    const language = document.documentElement.lang || "en";
    const labels = {
      es: ["Guía renovada de Atenea", "La bienvenida actualizada conserva este hilo y sus mensajes. Puedes explorar aquí el ejemplo ficticio."],
      ca: ["Guia renovada de l’Atena", "La benvinguda actualitzada conserva aquest fil i els seus missatges. Pots explorar aquí l’exemple fictici."],
      fr: ["Guide actualisé d’Athéna", "Cette aide conserve le fil et tous ses messages. Découvrez ici l’exemple fictif."],
      en: ["Athena’s refreshed guide", "This updated help keeps the thread and all its messages. Explore the fictional example here."],
    }[language] ?? ["Athena’s refreshed guide", "This updated help keeps the thread and all its messages."];
    const continuation = document.createElement("section");
    continuation.className = "welcome-demo-continuation";
    const heading = document.createElement("h2"); heading.textContent = labels[0];
    const hint = document.createElement("p"); hint.textContent = labels[1];
    const reveal = document.createElement("button"); reveal.type = "button";
    reveal.textContent = ({es:"Ver ejemplo",ca:"Mostra l’exemple",fr:"Voir l’exemple",en:"Show example"})[language] || "Show example";
    reveal.addEventListener("click", () => { reveal.remove(); appendWelcomeExample(continuation); });
    continuation.append(heading, hint, reveal);
    conversation.append(continuation);
  }
  const latestUserTurn = [...(data.turns ?? [])].reverse().find(turn => turn.role === "user" && typeof turn.request_id === "string");
  if (latestUserTurn && answeredIds.has(latestUserTurn.request_id)) {
    try {
      const progress = await requestConversation({endpoint: conversationEndpoint, operation: "progress", payload: {request_id: latestUserTurn.request_id}});
      if (version === conversationLoadVersion && progress?.available) {
        const assistant = (data.turns ?? []).find(turn => turn.role === "assistant" && turn.request_id === latestUserTurn.request_id);
        const terminal = progress.terminal_status ?? (assistant?.status === "needs_attention" ? "clarification" : assistant?.status);
        threadStates.set(requestedId, {
          requestId: latestUserTurn.request_id, mode: progress.thread_mode ?? "unknown", terminal,
          conversationalSupport: isGuideResponse(assistant), active: false, cancelRequested: false,
          requireNewThread: progress.product_reason === "READ_THREAD_WRITE_REQUIRES_NEW_THREAD" || latestUserTurn.saved_result?.product_reason === "READ_THREAD_WRITE_REQUIRES_NEW_THREAD",
        });
        if (assistant && progress.product_reason === "CANCELLED_NO_EFFECTS") {
          const assistantMessage = [...conversation.children].find(
            node => node.dataset.requestId === assistant.request_id && node.className.includes("message-odyssey"),
          );
          if (assistantMessage) renderCancelledEditResend(assistant.request_id, requestedId, assistantMessage);
        }
        updateThreadComposer();
      }
    } catch { /* Legacy history remains without inferred READ/WRITE controls. */ }
  }
  const active = activeSubmissionsByConversation.get(requestedId);
  if (active) for (const submission of active.values()) appendLoading(requestedId, submission.requestId);
  const recoverable = findRecoverableSubmission((data.turns ?? []).filter(turn => !recoveredIds.has(turn.request_id)), conversationId);
  if (recoverable && !active?.has(recoverable.requestId)) {
    try {
      const progress = await requestConversation({endpoint: conversationEndpoint, operation: "progress", payload: {request_id: recoverable.requestId}});
      if (version === conversationLoadVersion && progress?.available) {
        threadStates.set(requestedId, {
          requestId: recoverable.requestId, mode: progress.thread_mode ?? "unknown",
          terminal: progress.terminal_status, active: ["received", "preparing", "prepared", "executing"].includes(progress.queue_status),
          cancelRequested: progress.cancel_requested === true, requireNewThread: false,
        });
        updateThreadComposer();
      }
      if (version === conversationLoadVersion && progress?.request_id === recoverable.requestId && progress.complete === true) {
        retrySubmissions.set(recoverable.requestId, recoverable);
        const userMessage = userMessages.get(recoverable.requestId);
        const journey = attachJourney(userMessage, recoverable.requestId, null, {
          progress,
          terminal: journeyTerminalForStatus(progress.terminal_status ?? "completed"),
        });
        if (journey) {
          // This request has no durable assistant turn. The progress receipt is the
          // only retained stage evidence until the same-ID result is recovered.
          journey.loaded = true;
          const notice = document.createElement("p");
          notice.className = "journey-evidence-note";
          notice.textContent = t("journey.recoveryEvidence");
          journey.flow.append(notice);
        }
        appendRecoveryControl(recoverable, userMessage);
      }
    } catch {
      // Offer same-ID recovery only when the runtime confirms a durable result is available.
    }
  }
  conversation.scrollTop = conversation.scrollHeight;
}

function renderSavedDelivery(turn, threadId, prepend = false) {
  if (!turn.saved_result) return false;
  let result;
  try {
    result = validateProductResponse(turn.saved_result);
    if (result.request_id !== turn.request_id) return false;
  } catch { return false; }
  const message = appendMessage("odyssey", result.message, result.status, {
    prepend, scroll: false, conversationId: threadId, speakerId: result.speaker_id,
  });
  renderProductResult(result, threadId, {message});
  // The result is already durable. Reading it must not append a late assistant turn
  // or repeat a knowledge mutation, including when restoring an older page.
  return true;
}

async function loadMainConversation() {
  const languageSelectionAtStart = preferenceController.languageSelectionVersion();
  const saved = await requestConversation({endpoint: conversationEndpoint, operation: "preferences"});
  const index = await requestConversation({
    endpoint: conversationEndpoint,
    operation: "list",
    payload: {include_archived: true},
  });
  let conversations = Array.isArray(index.conversations) ? index.conversations : [];
  const supported = new Set(["es", "ca", "fr", "en"]);
  const browserLanguage = String(globalThis.navigator?.language ?? "").toLowerCase().split("-")[0];
  let language = saved.language;
  const hadAccountHistory = conversations.some(item => item.conversation_id !== "main" || item.turn_count !== 0 || item.archived === true);
  if (preferenceController.languageSelectionVersion() !== languageSelectionAtStart) {
    language = await preferenceController.settleLanguageSelection();
  } else if (!supported.has(language)) {
    let browserPreference = null;
    try { browserPreference = localStorage.getItem("odyssey.interface-language"); } catch { /* Continue with browser locale. */ }
    const suggested = supported.has(browserPreference) ? browserPreference : supported.has(browserLanguage) ? browserLanguage : "en";
    if (hadAccountHistory) {
      language = supported.has(browserPreference) ? browserPreference : "es";
      await preferenceController.chooseLanguage(language, {persistAccount: true});
    } else {
      language = await preferenceController.promptLanguage(suggested);
    }
  } else {
    await preferenceController.chooseLanguage(language, {persistAccount: false});
  }
  const initialized = await requestConversation({endpoint: conversationEndpoint, operation: "list", payload: {welcome_language: language}});
  if (Array.isArray(initialized.conversations)) conversations = initialized.conversations;
  feedFilter = "active";
  if (conversationFilter) conversationFilter.value = feedFilter;
  renderFeed(conversations);
  showFeed();
}

void (async () => {
  try {
    await loadMainConversation();
  } catch {
    showFeed();
    renderFeedStatus(t("feed.loadError"));
  }
})();

backToFeedButton?.addEventListener("click", () => preferenceController.open?.());
function startNewChat() {
  conversationLoadVersion += 1;
  conversationId = createConversationId(globalThis.crypto);
  threadStates.set(conversationId, {mode: "unknown", draft: true, active: false});
  chatView = "thread";
  conversation?.replaceChildren();
  olderCursor = null;
  hasOlder = false;
  resendDraft = null;
  if (threadView) threadView.hidden = false;
  if (chatSurface) chatSurface.dataset.chatView = "thread";
  if (clarificationStatus) clarificationStatus.hidden = true;
  selectSurface("chat");
  setRealmHeading("chat");
  updateThreadComposer();
  input.value = "";
  preferenceController.close?.();
  input.focus();
}
newRequestButton?.addEventListener("click", startNewChat);
newChatButton?.replaceChildren(createIcon("plus"));
newChatButton?.addEventListener("click", startNewChat);
conversationSearch?.addEventListener("input", () => { feedSearch = conversationSearch.value; renderFeed(feedConversations); });
conversationFilter?.addEventListener("change", () => {
  feedFilter = ["active", "completed", "all", "archived"].includes(conversationFilter.value) ? conversationFilter.value : "active";
  renderFeed(feedConversations);
  void refreshFeed().catch(() => {});
});

cancelRequestButton?.addEventListener("click", () => {
  const id = cancelRequestButton.dataset.requestId;
  if (!id || !conversationId) return;
  void cancelThreadRequest(conversationId, id);
});

async function cancelThreadRequest(threadId, requestId) {
  const state = threadStates.get(threadId) ?? {requestId, mode: "unknown", terminal: null, active: true};
  state.cancelRequested = true;
  threadStates.set(threadId, state);
  updateThreadComposer();
  let received = false;
  for (let attempt = 0; attempt < 5; attempt += 1) {
    try {
      const result = await requestConversation({
        endpoint: conversationEndpoint, operation: "cancel",
        payload: {conversation_id: threadId, request_id: requestId},
      });
      if (result.outcome === "not_received") {
        await new Promise(resolve => setTimeout(resolve, 200));
        continue;
      }
      received = result.outcome !== "not_found" && result.outcome !== "unsupported";
      if (result.outcome === "cancelled") { state.terminal = "cancelled"; state.active = false; }
      if (result.outcome === "too_late") state.active = false;
      break;
    } catch {
      if (attempt < 4) await new Promise(resolve => setTimeout(resolve, 200));
    }
  }
  state.cancelRequested = received && state.active;
  threadStates.set(threadId, state);
  updateThreadComposer();
}

let activeRequestCount = 0;
function setBusy(isBusy) {
  activeRequestCount = Math.max(0, activeRequestCount + (isBusy ? 1 : -1));
  sendButton.setAttribute("aria-label", activeRequestCount ? t("feed.sendBusy", {count: activeRequestCount}) : t("feed.send"));
  sendButton.setAttribute("aria-busy", activeRequestCount ? "true" : "false");
}

function setMessageSpeaker(message, speakerId = null) {
  const isUser = message.className.split(" ").includes("message-user");
  const identity = speakerIdentity(isUser ? "user" : speakerId ?? "odyssey");
  message.dataset.speakerId = identity.id;
  message.style?.setProperty?.("--speaker-color", identity.color);
  message.style?.setProperty?.("--speaker-ink", identity.darkColor);
  const header = message.querySelector(".message-header");
  if (!header) return;
  header.querySelector(".speaker-avatar")?.replaceWith(createSpeakerAvatarFor(identity.id, document));
  const name = header.querySelector(".speaker-name");
  if (name) name.textContent = identity.name;
}

function appendMessage(role, message, status = "", {prepend = false, scroll = true, conversationId: threadId = null, requestId = null, speakerId = null} = {}) {
  const article = document.createElement("article");
  article.className = "message message-" + role;
  if (threadId) article.dataset.conversationId = threadId;
  if (requestId) article.dataset.requestId = requestId;
  const label = document.createElement("span");
  label.className = "speaker-name";
  const resultStatus = document.createElement("span");
  resultStatus.className = "message-result-label";
  resultStatus.hidden = true;
  const avatar = createSpeakerAvatarFor(role === "user" ? "user" : speakerId ?? "odyssey", document);
  const identity = document.createElement("div");
  identity.className = "message-identity";
  identity.append(avatar, label);
  const body = document.createElement("p");
  body.className = "message-text";
  body.textContent = message;
  const header = document.createElement("div");
  header.className = "message-header";
  header.append(identity, resultStatus);
  article.append(header, body);
  if (status === "partial") {
    const notice = document.createElement("p");
    notice.className = "partial-notice";
    notice.textContent = t("feed.partial");
    article.append(notice);
  }
  if (prepend) conversation.prepend(article); else conversation.append(article);
  setMessageSpeaker(article, speakerId);
  if (scroll) conversation.scrollTop = conversation.scrollHeight;
  return article;
}

function appendFeedbackReport(article, report, originalReport = report) {
  if (typeof report !== "string" || !report.trim() || article.querySelector(".feedback-report")) return;
  const language = String(document.documentElement.lang || "es").toLowerCase().split("-")[0];
  const labels = {
    es: {title: "Borrador para revisar", hint: "Editable solo aquí. No se envía ni crea una incidencia."},
    ca: {title: "Esborrany per revisar", hint: "Editable només aquí. No s’envia ni crea cap incidència."},
    fr: {title: "Brouillon à relire", hint: "Modifiable ici uniquement. Rien n’est envoyé et aucun ticket n’est créé."},
    en: {title: "Draft for your review", hint: "Editable here only. It is not sent and no issue is created."},
  }[language] ?? {title: "Borrador para revisar", hint: "Editable solo aquí. No se envía ni crea una incidencia."};
  const section = document.createElement("section");
  section.className = "feedback-report";
  const label = document.createElement("label");
  label.className = "feedback-report-title";
  label.textContent = labels.title;
  const editor = document.createElement("textarea");
  editor.className = "feedback-report-editor";
  editor.value = report;
  editor.rows = Math.min(12, Math.max(4, report.split("\n").length));
  editor.maxLength = 8192;
  editor.setAttribute("aria-label", labels.title);
  label.append(editor);
  const save = document.createElement("button");
  save.type = "button";
  save.className = "feedback-report-save";
  save.textContent = ({es: "Guardar borrador", ca: "Desar borrador", fr: "Enregistrer le brouillon", en: "Save draft"})[language] ?? "Guardar borrador";
  save.addEventListener("click", async () => {
    const threadId = article.dataset.conversationId;
    const requestId = article.dataset.requestId;
    if (!threadId || !requestId) return;
    save.disabled = true;
    try {
      await requestConversation({endpoint: conversationEndpoint, operation: "feedback", payload: {
        conversation_id: threadId, request_id: requestId, feedback_report: editor.value,
        ...(article.dataset.unitId ? {unit_id: article.dataset.unitId} : {}),
      }});
      save.textContent = ({es: "Borrador guardado", ca: "Esborrany desat", fr: "Brouillon enregistré", en: "Draft saved"})[language] ?? "Borrador guardado";
    } catch {
      save.textContent = ({es: "No se pudo guardar", ca: "No s’ha pogut desar", fr: "Enregistrement impossible", en: "Could not save"})[language] ?? "No se pudo guardar";
    } finally { save.disabled = false; }
  });
  const hint = document.createElement("p");
  hint.className = "feedback-report-hint";
  hint.textContent = labels.hint;
  section.append(label, save, hint);
  if (typeof originalReport === "string" && originalReport !== report) {
    const original = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = ({es: "Borrador original", ca: "Esborrany original", fr: "Brouillon original", en: "Original draft"})[language] ?? "Borrador original";
    const text = document.createElement("p");
    text.className = "feedback-report-original";
    text.textContent = originalReport;
    original.append(summary, text);
    section.append(original);
  }
  article.append(section);
}

function appendPresentationMessages(presentations, threadId, requestId, status, first = null, {prepend = false} = {}) {
  const items = presentations.filter(item => item && typeof item.text === "string" && item.text.trim());
  if (!items.length) return first ?? appendMessage("odyssey", "", status, {conversationId: threadId, requestId});
  let lead = first;
  const created = [];
  for (const [index, item] of items.entries()) {
    const message = index === 0 && lead ? lead : appendMessage("odyssey", item.text, status, {
      prepend, scroll: false, conversationId: threadId, requestId, speakerId: item.speaker_id,
    });
    if (!first) created.push(message);
    lead = lead ?? message;
    message.dataset.unitId = typeof item.unit_id === "string" ? item.unit_id : "";
    setMessageSpeaker(message, item.speaker_id);
    const body = message.querySelector(".message-text");
    if (body) body.textContent = item.visualization?.state === "unavailable"
      ? visualizationUnavailableText()
      : item.text;
    if (item.visualization?.state === "ready") appendThreadVisualization(message, item.visualization);
    if (Array.isArray(item.visualization_demos) && item.visualization_demos.length) appendAthenaDemos(message, item.visualization_demos);
    if (typeof item.feedback_report === "string") appendFeedbackReport(message, item.feedback_report, item.feedback_report_original);
    appendForgeAction(message, item.forge_proposal, threadId);
    if (message !== lead) continue;
    // The existing delivery shell owns status, snapshots, request IDs and recovery controls.
  }
  if (prepend && created.length) conversation.prepend(...created);
  return lead;
}

function visualizationUnavailableText() {
  const language = String(document.documentElement.lang || "es").toLowerCase().split("-")[0];
  return ({
    es: "No pude preparar una visualización completa con la evidencia disponible. La respuesta de lectura se conserva.",
    ca: "No he pogut preparar una visualització completa amb l’evidència disponible. La resposta de lectura es conserva.",
    fr: "Je n’ai pas pu préparer une visualisation complète avec les éléments disponibles. La réponse de lecture est conservée.",
    en: "I could not prepare a complete visualization from the available evidence. The read response is preserved.",
  })[language] ?? "I could not prepare a complete visualization from the available evidence. The read response is preserved.";
}

function appendWelcomeExample(parent) {
  if (parent.querySelector(".welcome-demo")) return;
  const language = document.documentElement.lang || "en";
  const copy = {
    es: {title:"Ejemplo ficticio", day:"Hoy", fact:"He comido con Carlos", carlos:"Carlos", lucia:"Lucía", relation:"Enlace desde Lucía", daughter:"Es hija de Carlos", future:"Empieza la universidad en septiembre", people:"personas", days:"día de calendario", chart:"Notas del ejemplo", count:"Notas", types:["Persona", "Día de calendario"], safe:"Carlos y Lucía están enlazados; el hecho se conserva en la nota de Lucía."},
    ca: {title:"Exemple fictici", day:"Avui", fact:"He dinat amb en Carles", carlos:"Carles", lucia:"Llúcia", relation:"Enllaç des de Llúcia", daughter:"És filla d’en Carles", future:"Comença la universitat al setembre", people:"persones", days:"dia de calendari", chart:"Notes de l’exemple", count:"Notes", types:["Persona", "Dia del calendari"], safe:"Carles i Llúcia estan enllaçats; el fet es conserva a la nota de Llúcia."},
    fr: {title:"Exemple fictif", day:"Aujourd’hui", fact:"J’ai déjeuné avec Carlos", carlos:"Carlos", lucia:"Lucía", relation:"Lien depuis Lucía", daughter:"Elle est la fille de Carlos", future:"Elle commence l’université en septembre", people:"personnes", days:"jour du calendrier", chart:"Notes de l’exemple", count:"Notes", types:["Personne", "Jour du calendrier"], safe:"Carlos et Lucía sont reliés ; le fait est conservé dans la note de Lucía."},
    en: {title:"Fictional example", day:"Today", fact:"I had lunch with Carlos", carlos:"Carlos", lucia:"Lucía", relation:"Linked from Lucía", daughter:"She is Carlos’s daughter", future:"She starts university in September", people:"people", days:"calendar day", chart:"Example notes", count:"Notes", types:["Person", "Calendar day"], safe:"Carlos and Lucía are linked; the fact is kept in Lucía’s note."},
  }[language] ?? {title:"Fictional example", day:"Today", fact:"I had lunch with Carlos", carlos:"Carlos", lucia:"Lucía", relation:"Linked from Lucía", daughter:"She is Carlos’s daughter", future:"She starts university in September", people:"people", days:"calendar day", chart:"Example notes", count:"Notes", types:["Person", "Calendar day"], safe:"Carlos and Lucía are linked; the fact is kept in Lucía’s note."};
  const demo = document.createElement("section"); demo.className = "welcome-demo";
  const title = document.createElement("h3"); title.textContent = copy.title;
  const notes = document.createElement("div"); notes.className = "welcome-demo-notes";
  const rows = [
    {name:copy.day, type:copy.types[1], facts:[copy.fact]},
    {name:copy.carlos, type:copy.types[0], facts:[copy.relation]},
    {name:copy.lucia, type:copy.types[0], facts:[copy.daughter, copy.future]},
  ];
  for (const row of rows) {
    const card = document.createElement("article"); card.className = "welcome-demo-note";
    const heading = document.createElement("strong"); heading.textContent = row.name;
    const badge = document.createElement("span"); badge.textContent = row.type;
    card.append(heading, badge);
    for (const value of row.facts) { const fact = document.createElement("p"); fact.className = "welcome-demo-fact"; fact.textContent = value; card.append(fact); }
    notes.append(card);
  }
  const chartTitle = document.createElement("h3"); chartTitle.textContent = copy.chart;
  const figure = renderInsightsChart({chart:{type:"bar", title:copy.chart, x_column:"type", value_column:"count", x_label:"", value_label:copy.count}, columns:["type","count"], rows:[[copy.types[0],2],[copy.types[1],1]]}, t);
  figure.classList.add("welcome-demo-chart"); figure.setAttribute("aria-label", copy.chart);
  const explanation = document.createElement("p"); explanation.className = "welcome-demo-fact"; explanation.textContent = copy.safe;
  demo.append(title, notes, chartTitle, figure, explanation); parent.append(demo);
}

function appendWelcomeSurfaceGuide(parent) {
  if (parent.querySelector(".welcome-surface-guide")) return;
  const language = String(document.documentElement.lang || "en").toLowerCase().split("-")[0];
  const rows = ({
    es: [["notes","Hades","el reino de la memoria donde tus notas se conservan y conectan."],["calendar","Cronos","el curso del tiempo y el calendario de lo que sucede."],["insights","Iris","los colores del conocimiento para visualizar y descubrir relaciones."]],
    ca: [["notes","Hades","el regne de la memòria on les notes es conserven i es connecten."],["calendar","Cronos","el curs del temps i el calendari del que passa."],["insights","Iris","els colors del coneixement per visualitzar i descobrir relacions."]],
    fr: [["notes","Hadès","le royaume de la mémoire où les notes sont conservées et reliées."],["calendar","Cronos","le cours du temps et le calendrier des événements."],["insights","Iris","les couleurs du savoir pour visualiser et découvrir des liens."]],
    en: [["notes","Hades","the realm of memory where your notes are kept and connected."],["calendar","Cronos","the course of time and the calendar of what happens."],["insights","Iris","the colors of knowledge that help reveal connections."]],
  })[language] ?? [];
  const section = document.createElement("section"); section.className = "welcome-surface-guide";
  for (const [iconName, name, description] of rows) {
    const card = document.createElement("div"); card.className = "welcome-surface-card";
    const heading = document.createElement("strong"); heading.append(createIcon(iconName), document.createTextNode(name));
    const text = document.createElement("span"); text.textContent = description;
    card.append(heading, text); section.append(card);
  }
  const forge = document.createElement("p"); forge.className = "welcome-forge-copy";
  forge.textContent = ({es:"Forja es el taller de Hefesto para dar forma a tipos y propiedades; entra desde Hades al crear un tipo con + o editar uno existente.",ca:"La Forja és el taller d’Hefest per donar forma a tipus i propietats; entra-hi des d’Hades en crear un tipus amb + o editar-ne un.",fr:"La Forge est l’atelier d’Héphaïstos pour façonner types et propriétés ; ouvrez-la depuis Hadès avec + ou en modifiant un type.",en:"Forge is Hephaestus’s workshop for shaping types and properties; open it from Hades with + to create a type or by editing one."})[language] || "Forge is Hephaestus’s workshop for shaping types and properties.";
  section.append(forge);
  const openNotes = document.createElement("button"); openNotes.type = "button"; openNotes.className = "welcome-surface-action";
  openNotes.textContent = ({es:"Abrir Hades",ca:"Obre Hades",fr:"Ouvrir Hadès",en:"Open Hades"})[language] || "Open Hades";
  openNotes.addEventListener("click", () => document.dispatchEvent(new CustomEvent("odyssey:navigate", {detail:{view:"notes"}})));
  const openForge = document.createElement("button"); openForge.type = "button"; openForge.className = "welcome-surface-action";
  openForge.append(createSpeakerAvatarFor("hefesto"), document.createTextNode(({es:"Abrir Forja",ca:"Obre la Forja",fr:"Ouvrir la Forge",en:"Open Forge"})[language] || "Open Forge"));
  openForge.addEventListener("click", () => document.dispatchEvent(new CustomEvent("odyssey:open-forge", {detail:{scope:{kind:"create_type"}}})));
  section.append(openNotes, openForge); parent.append(section);
}

function appendThreadVisualization(message, visualization) {
  if (message.querySelector(".thread-visualization")) return;
  const figure = renderInsightsChart({
    chart: visualization.chart,
    columns: visualization.columns,
    rows: visualization.rows,
    omitted_rows: visualization.omitted_rows,
    state: "ready",
  }, t);
  figure.classList.add("thread-visualization");
  const provenance = document.createElement("p");
  provenance.className = "thread-visualization-provenance";
  provenance.textContent = `${visualization.origin} · ${visualization.scope} · ${visualization.observed_at}`;
  figure.append(provenance);
  message.append(figure);
}

function appendAthenaDemos(message, formats) {
  if (message.querySelector(".athena-visualization-demos")) return;
  const language = document.documentElement.lang?.split("-")[0] || "en";
  const section = renderAthenaDemos(formats, t, language);
  if (section) message.append(section);
}

function appendForgeAction(message, proposal, threadId) {
  if (!proposal || message.querySelector(".athena-forge-action")) return;
  const action = document.createElement("button");
  action.type = "button";
  action.className = "athena-forge-action";
  action.textContent = ({es:"Abrir Forja",ca:"Obre la Forja",fr:"Ouvrir la Forge",en:"Open Forge"}[document.documentElement.lang] || "Open Forge");
  action.addEventListener("click", (event) => {
    event.stopPropagation?.();
    document.dispatchEvent(new CustomEvent("odyssey:open-forge", {
      detail: {scope: proposal.scope || null, conversationId: threadId},
    }));
  });
  message.append(action);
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
    const answeredIds = new Set((data.turns ?? []).filter(turn => turn.role === "assistant").map(turn => turn.request_id));
    for (const turn of [...(data.turns ?? [])].reverse()) {
      if (turn.role === "user" && !answeredIds.has(turn.request_id)) renderSavedDelivery(turn, threadId, true);
      const message = turn.role === "assistant" && Array.isArray(turn.presentations)
        ? appendPresentationMessages(turn.presentations, threadId, turn.request_id, turn.status, null, {prepend: true})
        : appendMessage(turn.role === "assistant" ? "odyssey" : "user", turn.text, turn.status, {
          prepend: true, scroll: false, speakerId: turn.speaker_id,
        });
      if (turn.role === "assistant") {
        if (!turn.presentations?.some(item => typeof item.feedback_report === "string")) {
          appendFeedbackReport(message, turn.feedback_report, turn.feedback_report_original);
        }
        appendDetailButton(message, turn.request_detail);
        attachJourney(message, turn.request_id, turn.request_detail, {snapshot: turn.note_result_snapshot, terminal: journeyTerminalForStatus(turn.status)});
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
  if (!devDetailsEnabled || !detail || !requestDetailSheet || article.querySelector(".detail-button")) return;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "detail-button";
  button.setAttribute("aria-label", t("feed.detail"));
  button.append(createIcon("info"));
  button.addEventListener("click", () => openRequestDetail(detail));
  article.querySelector(".message-header")?.append(button);
  appendObservedMilestone(article, detail);
}

function journeyTerminalForStatus(status) {
  if (status === "cancelled") return {kind: "cancelled", message: t("journey.terminal.cancelled")};
  if (["clarification", "needs_attention"].includes(status)) return {kind: "clarification", message: t("journey.terminal.clarification")};
  if (["failed", "error", "cannot_answer"].includes(status)) return {kind: "error", message: t("journey.terminal.error")};
  if (status === "partial") return {kind: "partial", message: t("journey.terminal.partial")};
  if (["completed", "complete", "success"].includes(status)) return {kind: "completed", message: t("journey.terminal.completed")};
  return null;
}

function appendObservedMilestone(parent, detail) {
  if (!detail || parent.querySelector(".observed-milestone")) return;
  const stages = detail.operational?.stages;
  if (!Array.isArray(stages) || !stages.length) return;
  const line = document.createElement("p");
  line.className = "observed-milestone";
  line.textContent = t(stages.length === 1 ? "feed.estimateOne" : "feed.estimateMany", {count: stages.length});
  parent.append(line);
}

function attachJourney(message, requestId, detail, {view = null, progress = null, snapshot = null, live = false, indicator = null, terminal = undefined} = {}) {
  if (!message || typeof requestId !== "string" || !requestId) return null;
  let record = view ?? journeyViewsByRequest.get(requestId);
  if (!record) {
    const details = document.createElement("details");
    details.className = "message-journey";
    const title = document.createElement("summary");
    const progressSlot = document.createElement("div");
    progressSlot.className = "journey-progress-slot";
    const flow = document.createElement("div");
    flow.className = "journey-flow";
    details.append(title, progressSlot, flow);
    record = {requestId, details, title, progressSlot, flow, detail: null, progress: null, snapshot: null, live: false, loaded: false, loading: false, indicator: null, terminal: null, userToggled: false};
    try {
      const saved = localStorage.getItem(`odyssey.journey.open.${requestId}`);
      if (saved === "true" || saved === "false") record.details.open = saved === "true";
    } catch { /* The journey still works when browser storage is unavailable. */ }
    title.addEventListener("click", () => { record.userTogglePending = true; });
    details.addEventListener("toggle", () => {
      if (record.userTogglePending) {
        record.userTogglePending = false;
        record.userToggled = true;
        try { localStorage.setItem(`odyssey.journey.open.${requestId}`, String(record.details.open)); } catch { /* Best effort preference. */ }
      }
      if (details.open && !record.live && !record.loaded && !record.loading) void loadJourneyRecord(record);
    });
    journeyViewsByRequest.set(requestId, record);
  }
  record.detail = detail ?? record.detail;
  record.progress = progress ?? record.progress;
  record.snapshot = snapshot ?? record.snapshot;
  record.indicator = indicator ?? record.indicator;
  if (terminal !== undefined) record.terminal = terminal;
  record.live = live;
  record.message = message;
  record.title.textContent = t("journey.title");
  if (record.indicator?.element && record.indicator.element.parentNode !== record.progressSlot) {
    record.progressSlot.replaceChildren(record.indicator.element);
  }
  if (record.details.parentNode !== message) message.append(record.details);
  renderJourneyRecord(record);
  if (live && !record.userToggled) record.details.open = true;
  return record;
}

function renderJourneyRecord(record) {
  // A live progress receipt can be older than the final durable product detail.
  // Prefer final evidence when available; live polling remains the fallback.
  const stages = record.detail?.operational?.stages?.length
    ? record.detail.operational.stages
    : record.progress?.observed_stages ?? [];
  const activity = [
    ...(record.progress?.observed_activity ?? []),
    ...(record.detail?.operational?.activity ?? []),
  ];
  if (!record.terminal && record.progress?.terminal_status) {
    record.terminal = journeyTerminalForStatus(record.progress.terminal_status);
  }
  if (record.terminal) record.indicator?.complete();
  else record.indicator?.update(record.progress ?? {available: false});
  record.flow.replaceChildren(renderJourneyFlow(document, {stages, activity, live: record.live}));
  if (record.terminal) {
    const terminal = document.createElement("p");
    terminal.className = `journey-terminal journey-terminal-${record.terminal.kind}`;
    terminal.textContent = record.terminal.message;
    record.flow.append(terminal);
  }
  if (record.snapshot?.kind === "affected_notes" && record.snapshot.total > 0) {
    const memory = document.createElement("p");
    memory.className = "journey-memory";
    memory.textContent = t("journey.memorySaved", {count: record.snapshot.total});
    record.flow.append(memory);
  }
}

async function loadJourneyRecord(record) {
  record.loading = true;
  try {
    const progress = await requestConversation({endpoint: conversationEndpoint, operation: "progress", payload: {request_id: record.requestId}});
    if (progress?.request_id === undefined || progress.request_id === record.requestId) record.progress = progress;
  } catch {
    // Recorded turn evidence remains visible if the existing progress receipt is unavailable.
  } finally {
    record.loading = false;
    record.loaded = true;
    renderJourneyRecord(record);
  }
}

document.addEventListener("odyssey:interface-language-change", () => {
  for (const record of journeyViewsByRequest.values()) {
    record.title.textContent = t("journey.title");
    renderJourneyRecord(record);
  }
});

function appendLiveProgress(parent, snapshot) {
  const progress = createProcessingIndicator(document);
  progress.update(snapshot);
  parent.append(progress.element);
}

function appendVisibleFact(parent, value) {
  const text = String(value);
  const pattern = /\[\[([^\]|]+)(?:\|([^\]]+))?\]\]|\[([^\]]+)\]\(([^)]+)\)/g;
  let cursor = 0;
  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > cursor) appendTextSpan(parent, text.slice(cursor, index));
    appendTextSpan(parent, match[2] ?? match[3] ?? t("feed.linkedNote"));
    cursor = index + match[0].length;
  }
  if (cursor < text.length) appendTextSpan(parent, text.slice(cursor));
}

function appendTextSpan(parent, text) {
  const span = document.createElement("span");
  span.textContent = text;
  parent.append(span);
}

function appendNoteSetAffordance(article, snapshot) {
  if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot) ||
      !Array.isArray(snapshot.note_ids) || !Number.isInteger(snapshot.total) ||
      typeof snapshot.truncated !== "boolean" ||
      (snapshot.version !== 1 && snapshot.version !== 2 && snapshot.version !== 3) ||
      (snapshot.version === 1 && typeof snapshot.query !== "string") ||
      ((snapshot.version === 2 || snapshot.version === 3) && (snapshot.kind !== "affected_notes" || snapshot.total < 1))) return;
  if (snapshot.version === 3 && Array.isArray(snapshot.notes)) {
    const groups = new Map();
    const seen = new Set();
    for (const note of snapshot.notes) {
      if (!note || typeof note.note_id !== "string" || seen.has(note.note_id)) continue;
      seen.add(note.note_id);
      const type = typeof note.type === "string" && note.type ? note.type : "unknown";
      const group = groups.get(type) ?? [];
      groups.set(type, group);
      const bubble = document.createElement("section");
      bubble.className = "message-note-effect";
      bubble.dataset.noteId = note.note_id;
      const open = createReferenceChip(note, () => {
        if (note.type === "calendar_day" && /^date:\d{4}-\d{2}-\d{2}$/.test(note.note_id)) {
          document.dispatchEvent(new CustomEvent("odyssey:open-calendar-day", {detail: {date: note.note_id.slice(5)}}));
        } else {
          selectSurface("notes");
          document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: note.note_id}}));
        }
      }, {
        tagName: "button",
        className: "message-note-effect-name reference-chip",
        ariaLabel: t("feed.openNote", {name: note.name}),
      });
      open.title = t("feed.openNote", {name: note.name});
      bubble.append(open);
      const factRows = note.fact_occurrences?.length
        ? note.fact_occurrences
        : note.facts.map((text) => ({text}));
      let facts = null;
      if (factRows.length) {
        facts = document.createElement("ul");
        facts.className = "message-note-effect-facts";
        for (const fact of factRows) {
          const item = document.createElement("li");
          if (typeof fact.locator === "string") item.dataset.factLocator = fact.locator;
          appendVisibleFact(item, fact.text);
          facts.append(item);
        }
        bubble.append(facts);
      }
      void hydrateNoteEffectFacts(note, facts, factRows, bubble);
      group.push(bubble);
    }
    for (const [type, bubbles] of groups) {
      const group = document.createElement("section");
      group.className = "message-note-effect-group";
      group.dataset.noteType = type;
      if (type !== "unknown") {
        const heading = document.createElement("h3");
        heading.className = "message-note-effect-group-title";
        heading.textContent = t(`type.${type}`) === `type.${type}` ? type : t(`type.${type}`);
        group.append(heading);
      }
      for (const bubble of bubbles) group.append(bubble);
      article.append(group);
    }
    return;
  }
  const button = document.createElement("button");
  button.type = "button";
  button.className = "note-set-button";
  button.append(createIcon("notes"));
  button.setAttribute("aria-label", t(snapshot.total === 1 ? "feed.oneAffectedNote" : "feed.affectedNotes", {count: snapshot.total}));
  button.title = t(snapshot.total === 1 ? "feed.oneAffectedNote" : "feed.affectedNotes", {count: snapshot.total});
  button.addEventListener("click", () => {
    selectSurface("notes");
    document.dispatchEvent(new CustomEvent("odyssey:open-note-snapshot", {detail: snapshot}));
  });
  article.append(button);
}

async function hydrateNoteEffectFacts(note, list, factRows = note.facts.map((text) => ({text})), bubble = list?.parentNode) {
  try {
    const detail = await requestNotes({
      endpoint: document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes",
      operation: "detail",
      payload: {note_id: note.note_id},
    });
    if (detail.kind !== "detail" || detail.note.id !== note.note_id) return;
    const chip = bubble?.querySelector(".message-note-effect-name");
    const label = chip?.querySelector(".reference-chip-label");
    if (label && typeof detail.note.name === "string") {
      label.textContent = detail.note.name;
      chip.setAttribute("aria-label", t("feed.openNote", {name: detail.note.name}));
      chip.title = t("feed.openNote", {name: detail.note.name});
    }
    if (!list) return;
    const blocks = detail.body_blocks;
    for (let index = 0; index < factRows.length; index += 1) {
      const item = list.children[index];
      const fact = factRows[index];
      const skeleton = factLinkSkeleton(fact.text);
      const block = typeof fact.locator === "string"
        ? blocks.find(candidate => candidate.fact_locator === fact.locator)
        : blocks.find(candidate => factLinkSkeleton(
          candidate.segments.map(segment => segment.target_id ? "[[resolved]]" : (segment.source_text ?? segment.text)).join(""),
        ) === skeleton);
      if (!item || !block || (!block.reference_chips?.length &&
        !block.segments.some(segment => segment.target_id && segment.target_type))) continue;
      // A stable locator identifies the occurrence, not permission to replace historical wording.
      // Only hydrate a current fact whose visible sentence is still the saved sentence.
      if (typeof fact.locator === "string" &&
          visibleFactText(fact.text) !== visibleFactText(block.segments.map(segment => segment.source_text ?? segment.text).join(""))) continue;
      item.replaceChildren();
      if (typeof fact.locator === "string") item.dataset.factLocator = fact.locator;
      const open = targetId => {
        selectSurface("notes");
        document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: targetId}}));
      };
      const editReference = detail.mutation && typeof fact.locator === "string" ? (factLocator, reference, control, factText) => {
        openFactReferenceEditor({
          endpoint: document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes",
          noteId: note.note_id, mutation: detail.mutation, factLocator, reference, factText, control,
          beforeSave: () => item.isConnected !== false,
          onSaved: () => {
            document.dispatchEvent(new CustomEvent("odyssey:notes-mutated", {detail: {source: "thread"}}));
            return hydrateNoteEffectFacts(note, list, factRows, bubble);
          },
          onError: () => { item.title = t("notes.mutationError"); },
        });
      } : null;
      // Preserve the saved result and allow only current, locator-bound group membership changes.
      if (block.reference_chips?.length) appendFactPresentation(item, block, {open, editReference, editing: Boolean(editReference)});
      else appendBodySegments(item, block.segments, open);
    }
  } catch {
    // Older snapshots remain readable when the canonical Notes detail is unavailable.
  }
}

function visibleFactText(value) {
  return String(value)
    .replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]|\[([^\]]+)\]\(([^)]+)\)/gu,
      (_match, target, label, markdownLabel) => label ?? markdownLabel ?? target)
    .replace(/\s+/gu, " ").trim();
}

function factLinkSkeleton(value) {
  return String(value)
    .replace(/\[\[[^\]]+\]\]/gu, "[[resolved]]")
    .replace(/\[[^\]]+\]\([^)]+\)/gu, "[[resolved]]")
    .replace(/\s+/gu, " ")
    .trim();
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
  requestDetailTitle.textContent = t("feed.detailTitle");
  appendDetailLine(requestDetailContent, t("detail.request"), detail.request_id);
  appendDetailLine(requestDetailContent, t("detail.browserWait"), formatDuration(detail.operational.browser_product_duration_ms));
  appendDetailLine(requestDetailContent, t("detail.runtimeExecution"), formatDuration(detail.operational.product_execution_duration_ms));
  appendDetailLine(requestDetailContent, t("detail.queueWait"), formatDuration(detail.operational.queue_wait_duration_ms));
  appendDetailLine(requestDetailContent, t("detail.totalLatency"), formatDuration(detail.operational.total_duration_ms));
  appendDetailLine(requestDetailContent, t("detail.providerDuration"), formatCallDurationTotal(detail.operational.stages));
  appendDetailLine(requestDetailContent, t("detail.estimatedCost"), formatEstimatedCost(detail.estimated_cost));
  appendDetailLine(requestDetailContent, t("detail.pricingBasis"), detail.estimated_cost?.pricing_basis);
  const stages = document.createElement("section");
  stages.className = "detail-section";
  const heading = document.createElement("h3");
  heading.textContent = t("detail.stages");
  stages.append(heading);
  for (const stage of detail.operational.stages) {
    const row = document.createElement("article");
    row.className = "detail-stage";
    appendDetailLine(row, t("detail.stage"), stage.name);
    appendDetailLine(row, t("detail.result"), stage.outcome);
    appendDetailLine(row, t("detail.duration"), formatDuration(stage.duration_ms));
    appendDetailLine(row, t("detail.relativeStart"), formatDuration(stage.start_offset_ms));
    appendDetailLine(row, t("detail.stageCost"), formatStageCost(stage.estimated_cost_usd));
    appendDetailLine(row, t("detail.model"), stage.model);
    appendDetailLine(row, t("detail.reasoning"), stage.reasoning_effort);
    appendDetailLine(row, t("detail.error"), stage.error_category);
    appendDetailLine(row, t("detail.providerCalls"), stage.provider_calls.length || null);
    if (stage.usage) appendDetailLine(row, t("detail.tokens"), formatUsage(stage.usage));
    if (stage.input_sizes) appendDetailLine(row, t("detail.inputSizes"), formatUsage(stage.input_sizes));
    for (const call of stage.provider_calls) {
      appendDetailLine(row, call.name || t("detail.provider"), `${call.model || t("detail.unavailable")} · ${formatDuration(call.duration_ms)}`);
      appendDetailLine(row, t("detail.providerResult"), call.outcome);
      if (call.usage) appendDetailLine(row, t("detail.providerTokens"), formatUsage(call.usage));
      appendDetailLine(row, t("detail.providerResponse"), call.response_id);
      appendDetailLine(row, t("detail.outputCharacters"), call.output_text_chars);
      if (call.input_sizes) appendDetailLine(row, t("detail.inputSizes"), formatUsage(call.input_sizes));
      appendDetailLine(row, t("detail.attempts"), call.attempt_count);
    }
    stages.append(row);
  }
  requestDetailContent.append(stages);
  if (detail.changes) {
    const changes = document.createElement("section");
    changes.className = "detail-section";
    const heading = document.createElement("h3");
    heading.textContent = t("detail.changes");
    changes.append(heading);
    appendDetailLine(changes, t("detail.affectedNotes"), detail.changes.affected_stable_note_ids.length || null);
    for (const unit of detail.changes.units) {
      appendDetailLine(changes, unit.operation || t("detail.unit"), unit.status);
    }
    requestDetailContent.append(changes);
  }
  requestDetailSheet.showModal();
}

function formatDuration(value) {
  return typeof value === "number" ? `${Math.round(value)} ms` : t("detail.unavailable");
}

function formatEstimatedCost(value) {
  return value?.status === "estimated" && typeof value.amount_usd === "number"
    ? `~$${value.amount_usd.toFixed(6)}`
    : t("detail.unavailable");
}

function formatStageCost(value) {
  return typeof value === "number" && Number.isFinite(value) && value >= 0
    ? `~$${value.toFixed(6)} (${t("detail.runtimeEstimate")})`
    : t("detail.unavailable");
}

function formatCallDurationTotal(stages) {
  const calls = stages.flatMap((stage) => stage.provider_calls);
  if (!calls.length || calls.some((call) => typeof call.duration_ms !== "number")) return t("detail.unavailable");
  return `${Math.round(calls.reduce((total, call) => total + call.duration_ms, 0))} ms (${t("detail.overlapNote")})`;
}

function formatUsage(usage) {
  return Object.entries(usage).map(([key, value]) => `${key}: ${value}`).join(" · ");
}

function appendLoading(threadId = conversationId, requestId = null) {
  const loading = appendMessage("odyssey", t("feed.working"), "", {conversationId: threadId});
  loading.classList.add("message-loading");
  const indicator = createProcessingIndicator(document);
  const snapshot = activeProgressByConversation.get(threadId)?.get(requestId);
  if (snapshot) indicator.update(snapshot);
  if (requestId) {
    attachJourney(loading, requestId, null, {progress: snapshot, live: true, indicator});
    progressViewsByRequest.set(requestId, indicator);
  } else {
    loading.append(indicator.element);
  }
  loading.dataset.requestId = requestId ?? "";
  return loading;
}

function appendRetryControl(submission, label = t("feed.retry")) {
  const retry = document.createElement("button");
  retry.type = "button";
  retry.className = "retry-button";
  retry.append(createIcon("refresh"));
  retry.setAttribute("aria-label", label);
  retry.title = label;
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
  const action = document.createElement("button");
  action.type = "button";
  action.className = "recovery-action";
  action.setAttribute("aria-label", t("feed.recover"));
  action.title = t("feed.recover");
  action.append(createIcon("refresh"));
  const label = document.createElement("span");
  label.className = "recovery-label sr-only";
  label.textContent = t("feed.recover");
  action.append(label);
  action.addEventListener("click", () => {
    if (retrySubmissions.get(submission.requestId) !== submission || recoveryControls.get(submission.requestId) !== control) return;
    action.disabled = true;
    action.setAttribute("aria-label", t("feed.recovering"));
    action.title = t("feed.recovering");
    label.textContent = t("feed.recovering");
    label.classList.add("sr-only");
    control.dataset.state = "recovering";
    void sendSubmission(submission, true, control);
  });
  control.append(action);
  (userMessage ?? conversation).append(control);
  recoveryControls.set(submission.requestId, control);
  conversation.scrollTop = conversation.scrollHeight;
}

function restoreRecoveryControl(control) {
  const action = control.querySelector(".recovery-action");
  if (!action) return;
  action.disabled = false;
  action.replaceChildren(createIcon("refresh"));
  const label = document.createElement("span");
  label.className = "recovery-label sr-only";
  label.textContent = t("feed.recover");
  action.append(label);
  action.setAttribute("aria-label", t("feed.recover"));
  action.title = t("feed.recover");
  control.dataset.state = "retryable";
}

function failRecoveryControl(control) {
  let text = control.querySelector("p");
  if (!text) { text = document.createElement("p"); control.append(text); }
  text.textContent = t("feed.recoverError");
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
  warning.textContent = t("feed.continuity");
  conversation.append(warning);
  conversation.scrollTop = conversation.scrollHeight;
}

function renderProductResult(result, threadId = conversationId, {journey = null, progress = null, message: existingMessage = null} = {}) {
  if (chatView !== "thread" || conversationId !== threadId) return;
  const message = existingMessage ?? appendMessage("odyssey", result.presentations?.[0]?.text ?? result.message, result.status, {
    conversationId: threadId, speakerId: result.speaker_id,
  });
  if (Array.isArray(result.presentations)) appendPresentationMessages(result.presentations, threadId, result.request_id, result.status, message);
  if (!Array.isArray(result.presentations)) setMessageSpeaker(message, result.speaker_id);
  message.classList.remove("message-loading", "message-error");
  const body = message.querySelector(".message-text");
  const displayMessage = result.product_reason === "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"
    ? t("thread.newThreadRequired") : result.message;
  if (body && !Array.isArray(result.presentations)) body.textContent = displayMessage;
  const resultStatus = message.querySelector(".message-result-label");
  if (resultStatus) {
    resultStatus.textContent = resultLabel(result);
    resultStatus.hidden = false;
  }
  if (!Array.isArray(result.presentations) && result.kind === "acknowledgement" && result.note_result_snapshot?.kind === "affected_notes") {
    message.querySelector(".message-text").textContent = t("feed.resultSaved");
    message.classList.add("message-acknowledgement");
  }
  appendCollectionMembers(message, result.collection_members);
  if (!result.presentations?.some(item => typeof item.feedback_report === "string")) appendFeedbackReport(message, result.feedback_report);
  appendDetailButton(message, result.request_detail);
  const resultTerminal = result.kind === "cancelled" ? {kind: "cancelled", message: t("journey.terminal.cancelled")}
    : result.kind === "clarification" ? {kind: "clarification", message: t("journey.terminal.clarification")}
    : result.status === "partial" ? {kind: "partial", message: t("journey.terminal.partial")}
      : result.status !== "completed" ? {kind: "error", message: t("journey.terminal.error")} : null;
  const journeyRecord = attachJourney(message, result.request_id, result.request_detail, {
    view: journey, progress: result.status === "completed" ? {...progress, progress: 100, successful: true, complete: true, stage: "complete"} : null, snapshot: result.note_result_snapshot,
    terminal: resultTerminal,
  });
  if (journeyRecord) {
    journeyRecord.live = false;
    journeyRecord.loaded = true;
    journeyRecord.indicator?.complete({success: result.status === "completed"});
    renderJourneyRecord(journeyRecord);
  }
  appendNoteSetAffordance(message, result.note_result_snapshot);
  appendClarificationCard(message, result.clarification);
  const mode = result.thread_mode ?? progress?.thread_mode ?? threadStates.get(threadId)?.mode ?? "unknown";
  const terminal = result.kind === "clarification" || result.status === "needs_attention"
    ? "clarification" : result.product_reason?.startsWith("CANCELLED") ? "cancelled" : result.status;
  threadStates.set(threadId, {requestId: result.request_id, mode, terminal, conversationalSupport: isGuideResponse(result), active: false, cancelRequested: false});
  if (result.product_reason === "READ_THREAD_WRITE_REQUIRES_NEW_THREAD") {
    threadStates.get(threadId).requireNewThread = true;
  }
  if (result.kind === "cancelled" && result.product_reason === "CANCELLED_NO_EFFECTS") {
    renderCancelledEditResend(result.request_id, threadId, message);
  }
  if (clarificationStatus) {
    clarificationStatus.hidden = result.kind !== "clarification";
    if (result.kind === "clarification") {
      clarificationStatus.textContent = result.clarification?.continuation === "resume"
        ? t("feed.clarifyResume")
        : result.clarification?.options?.length ? t("feed.clarifyNew") : t("feed.clarifyEmpty");
    }
  }
  updateThreadComposer();
}

function renderCancelledEditResend(requestId, threadId, assistantMessage) {
  if (assistantMessage.querySelector(".cancelled-edit-resend")) return;
  const userMessage = [...conversation.querySelectorAll(".message-user")]
    .find(node => node.dataset.requestId === requestId);
  const source = userMessage?.querySelector(".message-text");
  if (!source) return;
  const edit = document.createElement("button");
  edit.type = "button";
  edit.className = "cancelled-edit-resend";
  edit.textContent = t("thread.editResend");
  edit.addEventListener("click", () => {
    if (conversationId !== threadId || chatView !== "thread") return;
    resendDraft = {sourceConversationId: threadId, targetConversationId: createConversationId(globalThis.crypto)};
    input.value = source.textContent ?? "";
    updateThreadComposer();
    input.focus();
  });
  assistantMessage.append(edit);
}

function appendCollectionMembers(article, members) {
  if (!Array.isArray(members) || !members.length) return;
  const disclosure = document.createElement("details");
  disclosure.className = "message-collection-members";
  const summary = document.createElement("summary");
  summary.textContent = t("journey.members");
  const chips = document.createElement("div");
  chips.className = "collection-member-list";
  for (const member of members) {
    const resolved = member.kind === "identity" && typeof member.stable_note_id === "string" &&
      /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(member.stable_note_id);
    const pending = member.kind === "identity" && member.stable_note_id === null;
    const chip = document.createElement(resolved ? "button" : "span");
    chip.className = `reference-chip collection-member${pending ? " is-pending" : ""}`;
    chip.textContent = member.value;
    if (resolved) {
      chip.type = "button";
      chip.setAttribute("aria-label", t("feed.openNote", {name: member.value}));
      chip.addEventListener("click", () => {
        selectSurface("notes");
        document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: member.stable_note_id}}));
      });
    } else if (pending) {
      chip.setAttribute("role", "status");
      chip.setAttribute("aria-label", `${t("references.pending")}: ${member.value}`);
      chip.title = t("references.pending");
    }
    chips.append(chip);
  }
  disclosure.append(summary, chips);
  article.append(disclosure);
}

function appendClarificationCard(article, clarification) {
  if (!clarification?.options?.length) return;
  article.dataset.continuation = clarification.continuation === "resume" ? "resume" : "new_request";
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
    inspect.append(createIcon("eye"));
    inspect.setAttribute("aria-label", `Ver nota ${option.label}`);
    inspect.title = `Ver nota ${option.label}`;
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
  notice.textContent = clarification.continuation === "resume"
    ? t("feed.clarifyResume")
    : t("feed.clarifyNew");
  article.append(list, notice);
}

function resultLabel(result) {
  return {
    acknowledgement: result.note_result_snapshot?.kind === "affected_notes" ? t("feed.resultSaved") : t("feed.resultDone"),
    clarification: t("feed.resultClarify"),
    cancelled: t("feed.cancelled"),
    note_set: t("feed.resultNotes"),
    cannot_answer: t("feed.resultCannotAnswer"),
    empty: t("feed.resultEmpty"),
    error: t("feed.resultError"),
  }[result.kind] ?? "Odyssey";
}

async function sendSubmission(submission, isRetry = false, activeRecoveryControl = null) {
  const targetConversationId = submission.conversationId || conversationId;
  const isVisibleThread = () => chatView === "thread" && conversationId === targetConversationId;
  let stopProgress = null;
  const clearActiveProgress = () => {
    stopProgress?.();
    stopProgress = null;
    const active = activeSubmissionsByConversation.get(targetConversationId);
    active?.delete(submission.requestId);
    if (active && !active.size) activeSubmissionsByConversation.delete(targetConversationId);
    const progress = activeProgressByConversation.get(targetConversationId);
    progress?.delete(submission.requestId);
    if (progress && !progress.size) activeProgressByConversation.delete(targetConversationId);
    progressViewsByRequest.delete(submission.requestId);
    updateThreadComposer();
  };
  if (targetConversationId) {
    const active = activeSubmissionsByConversation.get(targetConversationId) ?? new Map();
    active.set(submission.requestId, submission);
    activeSubmissionsByConversation.set(targetConversationId, active);
    threadStates.set(targetConversationId, {
      requestId: submission.requestId, mode: threadStates.get(targetConversationId)?.mode ?? "unknown",
      terminal: null, active: true, cancelRequested: false,
    });
  }
  updateThreadComposer();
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
  if (!isRetry && isVisibleThread()) appendMessage("user", submission.request, "", {conversationId: targetConversationId, requestId: submission.requestId});
  const loading = isVisibleThread() ? appendLoading(targetConversationId, submission.requestId) : null;
  setBusy(true);
  try {
    if (!targetConversationId) throw new ProductRequestError("No se pudo crear el hilo de conversación.", true);
    await requestConversation({
      endpoint: conversationEndpoint,
      operation: "create",
      payload: {conversation_id: targetConversationId},
    });
    void refreshFeed().catch(() => {});
    const pendingResult = requestProductResult({endpoint, submission, conversationId: targetConversationId});
    if (targetConversationId) {
      stopProgress = startProgressPolling({
        requestId: submission.requestId,
        requestProgress: (requestId) => requestConversation({
          endpoint: conversationEndpoint, operation: "progress", payload: {request_id: requestId},
        }),
        onProgress: (snapshot) => {
          const progress = activeProgressByConversation.get(targetConversationId) ?? new Map();
          const previous = progress.get(submission.requestId);
          if (Number.isSafeInteger(snapshot.sequence) && Number.isSafeInteger(previous?.sequence) && snapshot.sequence <= previous.sequence) return;
          progress.set(submission.requestId, snapshot);
          activeProgressByConversation.set(targetConversationId, progress);
          threadStates.set(targetConversationId, {
            requestId: submission.requestId, mode: snapshot.thread_mode ?? "unknown",
            terminal: snapshot.terminal_status,
            active: ["received", "preparing", "prepared", "executing"].includes(snapshot.queue_status),
            cancelRequested: snapshot.cancel_requested === true ||
              threadStates.get(targetConversationId)?.cancelRequested === true,
            requireNewThread: snapshot.product_reason === "READ_THREAD_WRITE_REQUIRES_NEW_THREAD" ||
              threadStates.get(targetConversationId)?.requireNewThread === true,
          });
          updateThreadComposer();
          progressViewsByRequest.get(submission.requestId)?.update(snapshot);
          const journey = journeyViewsByRequest.get(submission.requestId);
          if (journey) {
            journey.progress = snapshot;
            renderJourneyRecord(journey);
          }
          if (feed && !feed.hidden) renderFeed(feedConversations);
        },
      });
    }
    let result;
    let alreadyPersisted = false;
    try {
      result = await pendingResult;
    } catch (error) {
      if (!(error instanceof ProductRequestError && error.retryable)) throw error;
      try {
        const loaded = await requestConversation({
          endpoint: conversationEndpoint,
          operation: "load",
          payload: {conversation_id: targetConversationId, limit: 40, request_id: submission.requestId},
        });
        if (loaded.conversation_id === targetConversationId) {
          const userTurn = loaded.turns?.find(turn => turn.role === "user" && turn.request_id === submission.requestId);
          const recovered = userTurn?.saved_result;
          if (recovered?.request_id === submission.requestId) {
            result = recovered;
            alreadyPersisted = loaded.turns.some(turn => turn.role === "assistant" && turn.request_id === submission.requestId);
          }
        }
      } catch {
        // A missing/unavailable read result remains an uncertain delivery, never a business failure.
      }
      if (!result) throw error;
    }
    const finalProgress = activeProgressByConversation.get(targetConversationId)?.get(submission.requestId) ?? null;
    const journey = journeyViewsByRequest.get(submission.requestId) ?? null;
    clearActiveProgress();
    submissionErrors.delete(targetConversationId);
    retrySubmissions.delete(submission.requestId);
    if (result.note_result_snapshot?.kind === "affected_notes") {
      document.dispatchEvent(new CustomEvent("odyssey:notes-mutated"));
      notesController?.markStale?.();
      if (notesSurface && !notesSurface.hidden) notesController?.refreshIfStale?.();
      if (insightsSurface && !insightsSurface.hidden) void insightsController?.refresh();
    }
    threadStates.set(targetConversationId, {
      requestId: submission.requestId, mode: result.thread_mode ?? finalProgress?.thread_mode ?? threadStates.get(targetConversationId)?.mode ?? "unknown",
      terminal: result.kind === "clarification" ? "clarification" : result.product_reason?.startsWith("CANCELLED") ? "cancelled" : result.status,
      conversationalSupport: isGuideResponse(result), active: false, cancelRequested: false,
    });
    localConversations.set(targetConversationId, {
      ...(localConversations.get(targetConversationId) ?? {}),
      conversation_id: targetConversationId,
      initial_message: submission.request,
      status: result.status,
      response_count: 1,
      created_at: localConversations.get(targetConversationId)?.created_at ?? new Date().toISOString(),
    });
    renderFeed(feedConversations);
    removeRecoveryControl(activeRecoveryControl);
    await renderProductResultWithContinuity({
      result,
      renderResult: (value) => {
        if (isVisibleThread()) renderProductResult(value, targetConversationId, {journey, progress: finalProgress, message: journey?.message ?? loading});
      },
      persistAssistantTurn: async () => {
        if (!targetConversationId || alreadyPersisted) return;
        // Browser elapsed time is local presentation data, not part of the idempotent stored turn.
        const requestDetail = result.request_detail ? {
          ...result.request_detail, operational: {...result.request_detail.operational},
        } : (result.product_reason ? {product_reason: result.product_reason} : null);
        if (result.product_reason && requestDetail) requestDetail.product_reason = result.product_reason;
        if (requestDetail?.operational) delete requestDetail.operational.browser_product_duration_ms;
        await requestConversation({
          endpoint: conversationEndpoint,
          operation: "turn",
          payload: {
            conversation_id: targetConversationId,
            request_id: submission.requestId,
            role: "assistant",
            text: result.message,
            status: result.status,
            request_detail: requestDetail,
            note_result_snapshot: result.note_result_snapshot,
            speaker_id: result.speaker_id,
            feedback_report: result.feedback_report,
            presentations: result.presentations,
          },
        });
      },
      warnContinuity: () => { if (isVisibleThread()) appendContinuityWarning(targetConversationId); },
    });
    void refreshFeed().catch(() => {});
  } catch (error) {
    const retryable = error instanceof ProductRequestError && error.retryable;
    const finalProgress = activeProgressByConversation.get(targetConversationId)?.get(submission.requestId) ?? null;
    const journey = journeyViewsByRequest.get(submission.requestId) ?? null;
    clearActiveProgress();
    if (retryable) retrySubmissions.set(submission.requestId, submission);
    else retrySubmissions.delete(submission.requestId);
    const visibleLoading = journey?.message ?? loading;
    if (visibleLoading && isVisibleThread()) {
      visibleLoading.classList.remove("message-loading");
      if (!retryable) visibleLoading.classList.add("message-error");
      const body = visibleLoading.querySelector(".message-text");
      if (body) body.textContent = retryable
      ? t("feed.recoverError")
        : t("feed.resultError");
    } else loading?.remove();
    localConversations.set(targetConversationId, {
      ...(localConversations.get(targetConversationId) ?? {}),
      conversation_id: targetConversationId,
      initial_message: submission.request,
      status: retryable ? "in_progress" : "failed",
      response_count: 0,
      created_at: new Date().toISOString(),
    });
    submissionErrors.set(targetConversationId, {
          message: retryable ? t("feed.recoverError") : t("feed.resultError"),
      retryable,
      submission: retryable ? submission : null,
    });
    if (activeRecoveryControl) {
      const journeyRecord = attachJourney(visibleLoading, submission.requestId, null, {view: journey, progress: finalProgress, terminal: retryable ? null : {kind: "error", message: t("journey.terminal.error")}});
      if (journeyRecord) { journeyRecord.live = false; journeyRecord.indicator?.complete(); renderJourneyRecord(journeyRecord); }
      if (retryable) {
        restoreRecoveryControl(activeRecoveryControl);
      } else {
        failRecoveryControl(activeRecoveryControl);
      }
      return;
    }
    if (isVisibleThread()) {
      const message = visibleLoading ?? appendMessage("odyssey", submissionErrors.get(targetConversationId).message, "", {conversationId: targetConversationId});
      if (!retryable) message.classList.add("message-error");
      const body = message.querySelector(".message-text");
      if (body) body.textContent = submissionErrors.get(targetConversationId).message;
      const journeyRecord = attachJourney(message, submission.requestId, null, {view: journey, progress: finalProgress, terminal: retryable ? null : {kind: "error", message: t("journey.terminal.error")}});
      if (journeyRecord) { journeyRecord.live = false; journeyRecord.indicator?.complete(); renderJourneyRecord(journeyRecord); }
      if (retryable) appendRetryControl(submission);
    }
    renderFeed(feedConversations);
    void refreshFeed().catch(() => {});
  } finally {
    clearActiveProgress();
    setBusy(false);
    input.focus();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  let submission;
  try {
    const editing = resendDraft?.sourceConversationId === conversationId ? resendDraft : null;
    const targetConversationId = editing?.targetConversationId ??
      (chatView === "thread" && conversationId ? conversationId : createConversationId(globalThis.crypto));
    submission = createSubmission(input.value, globalThis.crypto, targetConversationId);
    if (editing) {
      resendDraft = null;
      conversationId = targetConversationId;
      conversation.replaceChildren();
      olderCursor = null;
      hasOlder = false;
      threadStates.delete(targetConversationId);
      showThread();
    }
  } catch {
    input.focus();
    return;
  }
  input.value = "";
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
