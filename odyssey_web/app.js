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
import {appendBodySegments, appendFactPresentation, openFactReferenceEditor, createReferenceChip, createHefestoThread, isHefestoThread, mountNotes, typeIcon} from "./notes.js";
import {requestNotes} from "./notes-client.js";
import {mountCalendar} from "./calendar.js";
import {createPushControl, createReminderPanel, mountReminderNotifier, reminderPropertyValue, requestReminders} from "./reminders.js";
import {mountInsights} from "./insights.js";
import {renderInsightsChart} from "./insights-chart.js";
import {configurePhotoSources, messagePhotos, photoComposer, renderRichBlock, renderThreadText, saveToNoteButton, uploadPayload} from "./rich-content.js";
import {renderAthenaDemos} from "./insights-chart.js";
import {createIcon} from "./icons.js";
import {createReviewCard, isReviewThread, reviewTitle} from "./notes.js";
import {createFollowUpBadge, createFollowUpControl} from "./notes.js";
import {createSpeakerAvatarFor, medalUrl, parseAgentMention, speakerIdentity, suggestAgents} from "./speaker-identities.js";
import {agentOfThread, closeOlimpoSheet, createAgentThread, createJourneyHero, createPersonalAvatar, ensurePersonalAgents, isAgentThread, openGaiaDraft, personalAgentMention, personalSpeaker, personalTurnExtras, renderOlimpo, suggestPersonalAgents} from "./notes.js";
import {createProcessingIndicator, renderCostBreakdown, renderCostSummary, renderJourneyFlow, startProgressPolling} from "./progress.js";
import {mountPreferences} from "./preferences.js";
import {uiPropertyLabel, uiText as t} from "./ui-text.js";

const form = document.querySelector("#odyssey-form");
const input = document.querySelector("#request-input");
const sendButton = document.querySelector("#send-button");
const conversation = document.querySelector("#interaction");
let hefestoThread = null;
let agentThread = null; // a personal agent's thread in the ordinary chat (#190)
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
const notesEndpoint = document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes";
// Photos in Hermes messages (#188): sources are read in batches through the notes endpoint.
configurePhotoSources(async (names) =>
  (await requestNotes({endpoint: notesEndpoint, operation: "asset_sources", payload: {assets: names}}))?.sources ?? {});
const photoPicker = photoComposer({
  translate: t,
  async upload(file) {
    const stored = await requestNotes({endpoint: notesEndpoint, operation: "upload_note_asset", payload: await uploadPayload(file)});
    return stored?.asset;
  },
});
form.prepend(photoPicker.tray, photoPicker.status);
sendButton.before(photoPicker.controls);

const ATHENA_WELCOME_CONVERSATION_ID = "athena-welcome-v1";
const chatSurface = document.querySelector("#chat-surface");
const notesSurface = document.querySelector("#notes-surface");
const calendarSurface = document.querySelector("#calendar-surface");
const insightsSurface = document.querySelector("#insights-surface");
const notesTab = document.querySelector("#notes-tab");
const calendarTab = document.querySelector("#calendar-tab");
const insightsTab = document.querySelector("#insights-tab");
const forgeTab = document.querySelector("#forge-tab");
const forgeSurface = document.querySelector("#forge-surface");
const olimpoTab = document.querySelector("#olimpo-tab");
const olimpoSurface = document.querySelector("#olimpo-surface");
const activeRealmIcon = document.querySelector("#active-realm-icon");
const activeRealmTitle = document.querySelector("#chat-title");
const threadFollowUp = document.querySelector("#thread-follow-up");
const threadOrigin = document.querySelector("#thread-origin");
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
  [forgeTab, "forge", t("forge.title")],
  [olimpoTab, "olimpo", t("olimpo.title")],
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
// The agent each conversation talks with (explicit state from the runtime; Odyssey by default).
const conversationAgents = new Map();
let agentBar = null;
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
// The personal agent the person picked among the «@» suggestions: it settles a name several of
// their agents share (#177), and is used only while the mention still names it.
let chosenPersonalAgent = null;
let archiveTargetId = null;
let archiveReturnFocus = null;
let feedLongPress = null;
let feedLongPressTimer = null;

function showFeed() {
  conversationLoadVersion += 1;
  hefestoThread?.detach();
  agentThread?.detach();
  conversationId = null;
  threadFollowUp?.replaceChildren?.();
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

// Agents whose answer leaves the conversation open for the person's reply (Atenea's guide and,
// since 27/12/2026, Mnemósine: her messages are written to be answered).
const CONVERSATIONAL_SPEAKERS = new Set(["athena_guide", "mnemosyne"]);
function isGuideResponse(value) {
  return CONVERSATIONAL_SPEAKERS.has(value?.speaker_id) ||
    value?.presentations?.some(item => CONVERSATIONAL_SPEAKERS.has(item.speaker_id)) === true;
}

function activeAgent(id) {
  return isHefestoThread(id) ? "hefesto" : conversationAgents.get(id)?.agent ?? "odyssey";
}

function talksToHefesto(id) {
  return chatView === "thread" && activeAgent(id) === "hefesto";
}

/** «Talking with Hefesto · Back to Odyssey» above the composer of an ordinary conversation. */
function paintAgentBar() {
  if (!form) return;
  const show = chatView === "thread" && !isHefestoThread(conversationId) && activeAgent(conversationId) === "hefesto";
  if (!show) { agentBar?.remove(); return; }
  if (!agentBar) {
    agentBar = document.createElement("div");
    agentBar.className = "agent-bar";
    agentBar.setAttribute("role", "status");
    const label = document.createElement("span");
    label.className = "agent-bar-label";
    const back = document.createElement("button");
    back.type = "button";
    back.className = "agent-bar-back";
    back.addEventListener("click", () => { void setConversationAgent(conversationId, "odyssey"); });
    agentBar.append(label, back);
  }
  agentBar.querySelector(".agent-bar-label").textContent = t("agent.talkingWith", {name: speakerIdentity("hefesto", document.documentElement.lang || "es").name});
  agentBar.querySelector(".agent-bar-back").textContent = t("agent.backToOdyssey");
  if (agentBar.parentNode !== form) form.prepend(agentBar);
}

async function setConversationAgent(id, agent) {
  try {
    const state = await requestNotes({endpoint: notesEndpoint, operation: "conversation_agent", payload: {conversation_id: id, agent}});
    if (typeof state?.agent !== "string") return;
    conversationAgents.set(id, state);
  } catch {
    return;
  }
  if (id !== conversationId) return;
  if (agent !== "hefesto") hefestoThread?.detach();
  updateThreadComposer();
  input?.focus?.();
}

/** Read the conversation's agent; with Hefesto, follow its bound draft in this thread. */
async function syncConversationAgent(id, version) {
  if (!id || isHefestoThread(id)) return;
  let state;
  try {
    state = await requestNotes({endpoint: notesEndpoint, operation: "conversation_agent", payload: {conversation_id: id}});
  } catch {
    return;
  }
  if (typeof state?.agent !== "string" || version !== conversationLoadVersion || id !== conversationId) return;
  conversationAgents.set(id, state);
  if (state.agent === "hefesto" && state.draft_id) {
    if (hefestoThread?.attachedTo?.() !== id) await hefestoThread?.open(id, state.draft_id);
    else await hefestoThread?.follow?.();
  } else if (hefestoThread?.attachedTo?.() === id) {
    hefestoThread.detach();
  }
  updateThreadComposer();
}

// «@Name» explicit agent selection (Edgar, 22/12/2026; docs/architecture/agent-mentions.md):
// suggestions while typing a leading «@», then a recipient chip; unknown or misplaced @ is text.
let mentionHint = null;

function mentionsApply() {
  return !isHefestoThread(conversationId); // a Forge thread already talks to Hefesto only
}

function paintMentionHint() {
  if (!form || !input) return;
  const language = document.documentElement.lang || "es";
  // Odyssey's own agents first, then the person's own agents (Olimpo phase 3).
  const suggestions = mentionsApply() ? [
    ...suggestAgents(input.value, language).map(identity => ({id: identity.id, name: identity.name, handle: identity.name, avatar: () => createSpeakerAvatarFor(identity.id)})),
    ...suggestPersonalAgents(input.value).map(agent => ({id: agent.agent_id, name: agent.label || agent.name, handle: agent.name.replace(/\s+/g, ""), personal: true, avatar: () => createPersonalAvatar(agent, document)})),
  ] : [];
  const personal = mentionsApply() && parseAgentMention(input.value).kind === "unknown" ? personalAgentMention(input.value, undefined, chosenPersonalAgent) : null;
  // A pick holds only while the mention still names that agent (#191 final review): editing the
  // mention away, clearing the composer or sending forgets it.
  if (chosenPersonalAgent && personal?.agent?.agent_id !== chosenPersonalAgent) chosenPersonalAgent = null;
  // A name several of the person's agents share: they choose which one, among the same options.
  const choices = !suggestions.length && personal?.ambiguous ? personal.ambiguous.map(agent => ({id: agent.agent_id, name: agent.label || agent.name,
    handle: agent.name.replace(/\s+/g, ""), personal: true, keep: personal.request, avatar: () => createPersonalAvatar(agent, document)})) : [];
  const parsed = mentionsApply() ? parseAgentMention(input.value) : {kind: "none"};
  if (!suggestions.length && !choices.length && parsed.kind === "none") { mentionHint?.remove(); return; }
  if (!mentionHint) {
    mentionHint = document.createElement("div");
    mentionHint.className = "mention-hint";
    mentionHint.setAttribute("aria-live", "polite");
  }
  mentionHint.replaceChildren();
  mentionHint.dataset.kind = suggestions.length ? "suggestions" : choices.length ? "choose" : parsed.kind;
  if (suggestions.length || choices.length) {
    mentionHint.setAttribute("aria-label", t("mention.suggestions"));
    if (choices.length) {
      const note = document.createElement("span");
      note.className = "mention-note";
      note.textContent = t("mention.chooseInstance", {name: personal.ambiguous[0].name});
      mentionHint.append(note);
    }
    for (const identity of suggestions.length ? suggestions : choices) {
      const option = document.createElement("button");
      option.type = "button";
      option.className = "mention-option";
      option.dataset.agent = identity.id;
      if (identity.personal) option.dataset.personal = "true";
      const name = document.createElement("span");
      name.textContent = identity.name;
      option.append(identity.avatar(), name);
      option.addEventListener("click", () => {
        chosenPersonalAgent = identity.personal ? identity.id : null;
        input.value = identity.keep ? `@${identity.handle} ${identity.keep}` : `@${identity.handle} `;
        input.focus?.();
        paintMentionHint();
      });
      mentionHint.append(option);
    }
  } else if (parsed.kind === "agent") {
    const name = speakerIdentity(parsed.agent, language).name;
    const chip = document.createElement("span");
    chip.className = "mention-chip";
    chip.dataset.agent = parsed.agent;
    const label = document.createElement("span");
    label.textContent = parsed.request ? t("mention.to", {name}) : t("mention.empty", {name});
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "mention-remove";
    remove.setAttribute("aria-label", t("mention.remove"));
    remove.title = t("mention.remove");
    remove.append(createIcon("close"));
    remove.addEventListener("click", () => {
      input.value = parsed.request;
      input.focus?.();
      paintMentionHint();
    });
    chip.append(createSpeakerAvatarFor(parsed.agent), label, remove);
    mentionHint.append(chip);
  } else if (personal?.agent) {
    const chip = document.createElement("span");
    chip.className = "mention-chip mention-personal";
    chip.dataset.agent = personal.agent.agent_id;
    chip.textContent = t("mention.toPersonal", {name: personal.agent.label || personal.agent.name});
    mentionHint.append(chip);
  } else {
    const note = document.createElement("span");
    note.className = "mention-note";
    note.textContent = parsed.kind === "multiple" ? t("mention.multiple") : t("mention.unknown", {handle: parsed.handle});
    mentionHint.append(note);
  }
  if (mentionHint.parentNode !== form) input.before(mentionHint);
}

input?.addEventListener("input", paintMentionHint);

function updateThreadComposer() {
  if (!form) return;
  paintAgentBar();
  paintAgentComposer();
  if (talksToHefesto(conversationId) || (chatView === "thread" && isAgentThread(conversationId))) {
    // A Hefesto conversation always continues; its turn state lives in createHefestoThread (notes.js).
    // So does a personal agent's thread (#190; createAgentThread).
    form.hidden = false;
    if (cancelRequestButton) cancelRequestButton.hidden = true;
    if (newRequestButton) newRequestButton.hidden = false;
    return;
  }
  const active = conversationId ? activeSubmissionsByConversation.get(conversationId) : null;
  const state = conversationId ? threadStates.get(conversationId) : null;
  const activeSubmission = active ? [...active.values()].at(-1) : null;
  const currentRequestId = activeSubmission?.requestId ?? (state?.active ? state.requestId : null);
  const editingCancelled = resendDraft?.sourceConversationId === conversationId;
  // A review thread is a conversation about one result: it always continues.
  const mayContinue = isReviewThread(conversationId) || state?.draft === true || state?.terminal === "clarification" ||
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

/** In a personal agent's thread the composer names that agent, and offers no photos, which only
 * Hermes receives (#190); elsewhere it is Odyssey's as always. */
function paintAgentComposer() {
  if (!input) return;
  const agentId = chatView === "thread" ? agentOfThread(conversationId) : null;
  photoPicker.controls.hidden = agentId !== null;
  if (agentId !== null) {
    input.dataset.ordinaryPlaceholder ??= input.placeholder;
    input.placeholder = t("agentChat.placeholder", {name: personalSpeaker(agentId)?.name ?? ""});
  } else if (input.dataset.ordinaryPlaceholder !== undefined) {
    input.placeholder = input.dataset.ordinaryPlaceholder;
    delete input.dataset.ordinaryPlaceholder;
  }
}
// The page's language changed: Preferences wrote Odyssey's placeholder in it again.
document.addEventListener("odyssey:interface-language-change", () => {
  if (!input) return;
  delete input.dataset.ordinaryPlaceholder;
  paintAgentComposer();
});

function setRealmHeading(surface, speakerId = null) {
  if (!activeRealmTitle || !activeRealmSubtitle || !activeRealmIcon) return;
  const headings = {
    notes: ["notes", "journey.ai.hades.name", "realm.hades.subtitle"],
    calendar: ["calendar", "journey.ai.kronos.name", "realm.kronos.subtitle"],
    insights: ["insights", "journey.ai.iris.name", "realm.iris.subtitle"],
    forge: ["forge", "forge.title", "realm.forge.subtitle"],
    olimpo: ["olimpo", "olimpo.title", "realm.olimpo.subtitle"],
  };
  const personal = surface === "chat" ? personalSpeaker(speakerId) : null;
  if (personal) {
    activeRealmIcon.replaceChildren(createPersonalAvatar(personal, document));
    activeRealmTitle.textContent = t("chat.conversation");
    activeRealmSubtitle.textContent = t("chat.with", {name: personal.label || personal.name});
    return;
  }
  if (surface === "chat") {
    const speaker = speakerIdentity(speakerId ?? "odyssey");
    activeRealmIcon.replaceChildren(createSpeakerAvatarFor(speaker.id));
    activeRealmTitle.textContent = t("chat.conversation");
    activeRealmSubtitle.textContent = t("chat.with", {name: speaker.name});
    return;
  }
  const [icon, title, subtitle] = headings[surface] ?? headings.notes;
  // Each realm heading shows its approved medal (Hades, Cronos, Iris; Forja and Olimpo since 25/12/2026).
  const realm = {notes: "hades", calendar: "cronos", insights: "iris", forge: "forge", olimpo: "olimpo"}[surface] ?? null;
  const medal = realm ? medalUrl(realm) : null;
  if (medal) {
    const image = document.createElement("img");
    image.className = "realm-medal"; image.src = medal; image.alt = ""; image.width = 32; image.height = 32; image.decoding = "async";
    activeRealmIcon.replaceChildren(image);
  } else activeRealmIcon.replaceChildren(createIcon(icon));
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
      // A Hefesto conversation has its own state: open until validated or closed by the person.
      // A review has its own state too: open until the person closes it.
      const hefestoOpen = ["pending_validation", "example_pending"].includes(item.conversation_state) || item.review?.state === "open";
      const hefestoDone = ["validated", "closed"].includes(item.conversation_state) || item.review?.state === "closed";
      const active = hefestoOpen || (!hefestoDone && (["pending", "queued", "preparing", "prepared", "executing", "running", "in_progress", "needs_attention", "failed", "partial"].includes(item.status) || item.has_conversational_support === true || item.last_speaker_id === "athena_guide"));
      // The follow-up state (pending references, an explicit close) refines the technical one.
      const followUp = ["pending", "resolved", "closed"].includes(item.follow_up?.state) ? item.follow_up.state : null;
      const running = ["pending", "queued", "preparing", "prepared", "executing", "running", "in_progress"].includes(item.status);
      if (followUp && !running) {
        if (feedFilter === "active" && followUp !== "pending") return false;
        if (feedFilter === "completed" && followUp === "pending") return false;
        const locale = document.documentElement.lang || "es";
        const needle = feedSearch.trim().toLocaleLowerCase(locale);
        return !needle || `${item.initial_message ?? ""} ${item.latest_message ?? ""}`.toLocaleLowerCase(locale).includes(needle);
      }
      const completed = hefestoDone || (!hefestoOpen && ["completed", "cancelled"].includes(item.status));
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
    const conversationState = ["pending_validation", "example_pending", "validated", "closed"].includes(item.conversation_state) ? item.conversation_state : null;
    const review = ["open", "closed"].includes(item.review?.state) ? item.review : null;
    // An agent's own messages (Mnemósine) are read or unread, never a technical «completed».
    const agentMessages = item.agent_messages && typeof item.agent_messages.agent_id === "string" ? item.agent_messages : null;
    const agentName = agentMessages ? speakerIdentity(agentMessages.agent_id, document.documentElement.lang || "es").name : "";
    const state = conversationState ? t(`hefesto.state.${conversationState}`) : review ? t(`review.state.${review.state}`)
      : agentMessages ? t(agentMessages.unread > 0 ? "feed.agentUnread" : "feed.agentRead", {agent: agentName})
      : feedStatus(item.status);
    const stateClass = agentMessages ? (agentMessages.unread > 0 ? "attention" : "completed") : conversationState ? (["validated", "closed"].includes(conversationState) ? "completed" : "attention")
      : review ? (review.state === "closed" ? "completed" : "attention")
      : item.status === "completed" ? "completed"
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
    // #177: a personal agent's thread is named by its instance (archetype and scope).
    const agentThread = item.agent_thread && typeof item.agent_thread.label === "string" && item.agent_thread.label ? item.agent_thread : null;
    if (agentThread) card.dataset.agentId = agentThread.agent_id;
    open.textContent = review ? reviewTitle(review, t)
      : agentThread ? (agentThread.number > 1 ? t("feed.agentThread", {label: agentThread.label, number: agentThread.number}) : agentThread.label)
      : item.initial_message || item.latest_message || t("feed.new");
    open.addEventListener("click", () => { void displayConversation(item.conversation_id); });
    const active = ["pending", "queued", "preparing", "prepared", "executing", "running", "in_progress"].includes(item.status);
    // The technical state stays as text (and in the request journey); only the follow-up is drawn.
    card.dataset.technicalState = stateClass;
    if (active) card.setAttribute("aria-busy", "true");
    const meta = document.createElement("p");
    meta.className = "feed-meta";
    const updatedAt = item.updated_at ?? item.created_at;
    const date = typeof updatedAt === "string" ? new Date(updatedAt) : null;
    const dateText = date && !Number.isNaN(date.valueOf()) ? date.toLocaleString(document.documentElement.lang || "es") : t("feed.dateUnavailable");
    const responseCount = Number.isInteger(item.response_count) ? item.response_count : 0;
    meta.textContent = `${dateText} · ${state} · ${responseCount} ${t(responseCount === 1 ? "feed.reply" : "feed.replies")}`;
    const followUpBadge = createFollowUpBadge(document, item.follow_up, t, () => { void displayConversation(item.conversation_id); });
    heading.append(open, ...(followUpBadge ? [followUpBadge] : []));
    if (followUpBadge) meta.textContent += ` · ${followUpBadge.getAttribute("aria-label")}`;
    if (conversationId === item.conversation_id && chatView === "thread") renderThreadFollowUp(item.conversation_id, item.follow_up);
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

// Reminders are managed in Hades, as Reminder notes with their own panel, and by the agent (Cronos no
// longer has a separate Tasks view, 25/12/2026); other notes never show a reminder panel.
const remindersEndpoint = document.querySelector('meta[name="odyssey-reminders-endpoint"]')?.content ?? "/api/reminders";
// The same device control, shown where an agent's notices are switched on (Mnemósine, 27/12/2026):
// her switch decides whether she notifies; only this control subscribes this device.
const olimpoDevicePush = () => createPushControl({call: (operation, payload) => requestReminders({endpoint: remindersEndpoint, operation, payload})});
const reminderPanel = (context) => createReminderPanel({endpoint: remindersEndpoint, context});
mountReminderNotifier(document.querySelector("#reminder-alerts"), {endpoint: remindersEndpoint});
// App-closed alerts live in Preferences > Notifications: the one switch for this device. It reads the
// browser's state again whenever Preferences opens.
const pushPreferences = document.querySelector("#push-preferences");
if (pushPreferences) {
  const pushControl = createPushControl({call: (operation, payload) => requestReminders({endpoint: remindersEndpoint, operation, payload})});
  pushPreferences.replaceChildren(pushControl);
  document.querySelector("#preferences-open")?.addEventListener("click", () => void pushControl.refresh?.());
}

// Application controllers remain mounted for the page lifetime so each surface keeps its local state.
let notesController = null;
let calendarController = null;
if (notesSurface) {
  notesController = mountNotes(notesSurface, {endpoint: document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes", reminderPanel, reminderPropertyValue, forgeSurface});
}
if (conversation && form && input) hefestoThread = createHefestoThread({
  document, conversation, form, input, requestNotes,
  endpoint: document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes",
  display: (id) => displayConversation(id),
  // Saving an example is the ordinary chat circuit, in a new conversation, never Hefesto's.
  saveExample: (text) => { startNewChat(); input.value = text; form.requestSubmit(); },
  text: (values) => values[String(document.documentElement.lang || "en").split("-")[0]] ?? values.en,
  // The same note component as Odyssey's threads, marked as a simulation.
  renderNoteEffects: (container, notes, options) => appendNoteEffectGroups(container, notes, options),
  stateLabel: (value) => t(`hefesto.state.${value}`),
});
// #190: a personal agent's thread uses this same view and composer; the controller adds only
// the agent's own cards (proposals, charts, the conversations it opened).
if (conversation && form && input) agentThread = createAgentThread({
  document, conversation, request: olimpoRequest,
  display: (id) => displayConversation(id),
  appendMessage: (role, text, status, options) => appendMessage(role === "assistant" ? "odyssey" : "user", text, status, options),
  onChange: () => { updateThreadComposer(); void refreshFeed().catch(() => {}); },
});
if (calendarSurface) {
  calendarController = mountCalendar(calendarSurface, {endpoint: document.querySelector('meta[name="odyssey-calendar-endpoint"]')?.content ?? "/api/calendar", notesEndpoint: document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes", deferInitialLoad: true});
}
// Hades P4: the Calendar is loaded the first time it is shown; until then a mutation needs no refresh.
let calendarShown = false;
const insightsController = insightsSurface ? mountInsights(insightsSurface, {
  endpoint: document.querySelector('meta[name="odyssey-insights-endpoint"]')?.content ?? "/api/insights",
}) : null;
function selectSurface(surface, {refreshCalendar = true, renderForge = true} = {}) {
  const previous = document.documentElement.dataset.activeView;
  const active = ["chat", "notes", "calendar", "insights", "forge", "olimpo"].includes(surface) ? surface : "notes";
  if (chatSurface) chatSurface.hidden = active !== "chat";
  if (notesSurface) notesSurface.hidden = active !== "notes";
  if (calendarSurface) calendarSurface.hidden = active !== "calendar";
  if (insightsSurface) insightsSurface.hidden = active !== "insights";
  if (forgeSurface) forgeSurface.hidden = active !== "forge";
  if (olimpoSurface) olimpoSurface.hidden = active !== "olimpo";
  document.documentElement.dataset.activeView = active;
  setRealmHeading(active);
  if (active !== "chat") preferenceController.close?.();
  notesTab?.setAttribute("aria-current", active === "notes" ? "page" : "false");
  calendarTab?.setAttribute("aria-current", active === "calendar" ? "page" : "false");
  insightsTab?.setAttribute("aria-current", active === "insights" ? "page" : "false");
  forgeTab?.setAttribute("aria-current", active === "forge" ? "page" : "false");
  olimpoTab?.setAttribute("aria-current", active === "olimpo" ? "page" : "false");
  if (active === "forge" && renderForge) void notesController?.showForge?.();
  if (active === "notes") notesController?.refreshIfStale?.();
  if (active === "chat" && previous !== "chat" && threadNoteLabelsStale && chatView === "thread" && conversationId && !activeSubmissionsByConversation.has(conversationId)) {
    threadNoteLabelsStale = false;
    void displayConversation(conversationId);
  }
  if (active === "calendar" && previous !== "calendar" && refreshCalendar) void calendarController?.refresh?.();
  if (active === "calendar") calendarShown = true;
  if (active === "insights") void insightsController?.refresh();
  if (active === "olimpo") renderOlimpo(olimpoSurface, document, {request: olimpoRequest, devicePush: olimpoDevicePush});
}
notesTab?.addEventListener("click", () => selectSurface("notes"));
calendarTab?.addEventListener("click", () => selectSurface("calendar"));
insightsTab?.addEventListener("click", () => selectSurface("insights"));
forgeTab?.addEventListener("click", () => selectSurface("forge"));
// The type catalog draws itself in the Forge section (also when the editor closes): show it.
document.addEventListener("odyssey:forge-surface", () => {
  if (document.documentElement.dataset.activeView !== "forge") selectSurface("forge", {renderForge: false});
});
olimpoTab?.addEventListener("click", () => { closeOlimpoSheet(); selectSurface("olimpo"); });
// An agent sheet's action reuses what exists: a realm opens its section; a conversational god starts a
// draft thread whose composer already addresses it with the @mention, so nothing persists until sending.
document.addEventListener("odyssey:olimpo-action", event => {
  const action = event.detail ?? {};
  if (action.kind === "realm") { selectSurface(action.surface); return; }
  if (action.kind === "create") { void openGaiaDraft(olimpoSurface, document, {request: olimpoRequest}); return; }
  if (action.kind === "activate") { void openGaiaDraft(olimpoSurface, document, {request: olimpoRequest, templateId: action.template}); return; }
  if (action.kind !== "talk") return;
  startNewChat();
  input.value = `@${speakerIdentity(action.speaker).name} `;
  paintMentionHint();
  input.focus?.();
});
document.addEventListener("odyssey:interface-language-change", () => {
  for (const [button, label] of [[backToFeedButton, t("ui.backFeed")], [newRequestButton, t("ui.newMessage")],
    [notesTab, t("journey.ai.hades.name")], [calendarTab, t("journey.ai.kronos.name")],
    [insightsTab, t("journey.ai.iris.name")], [forgeTab, t("forge.title")], [olimpoTab, t("olimpo.title")],
    [sendButton, activeRequestCount ? t("feed.sendBusy", {count: activeRequestCount}) : t("feed.send")],
    [document.querySelector("#notes-filter-clear"), t("ui.clear")],
    [document.querySelector("#notes-filter-form button[type=submit]"), t("ui.apply")],
    [document.querySelector("#notes-filters"), t("ui.filter")],
    [document.querySelector("#notes-filter-close"), t("ui.close")],
    [document.querySelector("#request-detail-close"), t("ui.close")]]) {
    if (button) { button.setAttribute("aria-label", label); button.title = label; }
  }
  renderFeed(feedConversations);
  if (document.documentElement.dataset.activeView === "olimpo") { renderOlimpo(olimpoSurface, document, {request: olimpoRequest, devicePush: olimpoDevicePush}); setRealmHeading("olimpo"); }
  if (document.documentElement.dataset.activeView === "forge") { void notesController?.showForge?.(); setRealmHeading("forge"); }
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
  selectSurface("forge", {renderForge: false});
  await notesController?.openForgeFromGuide?.(event.detail?.scope ?? null);
});
document.addEventListener("odyssey:forge-return-to-chat", () => selectSurface("chat"));
document.addEventListener("odyssey:improve-with-hefesto", async (event) => {
  try {
    await hefestoThread?.openCase(event.detail ?? {});
  } catch {
    renderFeedStatus(t("feed.openThreadError"));
  }
});
// The Forge's «improve with Hefesto»: the open schema conversation, in the chat view.
document.addEventListener("odyssey:new-hefesto", async () => {
  try {
    await hefestoThread?.openNew();
  } catch {
    renderFeedStatus(t("feed.openThreadError"));
  }
});
// An explicit «save this example» from the Forge: the ordinary chat circuit, with current state.
document.addEventListener("odyssey:send-message", (event) => {
  const text = typeof event.detail?.text === "string" ? event.detail.text.trim() : "";
  if (!text) return;
  selectSurface("chat");
  input.value = text;
  form.requestSubmit();
});
document.addEventListener("odyssey:open-calendar-day", () => selectSurface("calendar", {refreshCalendar: false}));
document.addEventListener("odyssey:notes-mutated", (event) => {
  if (event.detail?.operation === "rename") threadNoteLabelsStale = true;
  if (["calendar", "thread"].includes(event.detail?.source)) notesController?.markStale?.();
  if (event.detail?.source !== "calendar" && calendarShown) void calendarController?.refresh?.();
  void refreshThreadFollowUp();
});
document.addEventListener("odyssey:navigate", (event) => selectSurface(event.detail?.view));
selectSurface("notes");

/** Show the open thread's follow-up at its top right; nothing when it cannot be derived. */
/** The note a thread was opened from, in its header: it opens that note. */
// The open thread's origin note, offered first by «Guardar en una nota» (#187).
let threadOriginNote = null;
function renderThreadOrigin(origin) {
  const valid = origin && typeof origin.note_id === "string" && typeof origin.name === "string";
  threadOriginNote = valid ? {note_id: origin.note_id, name: origin.name} : null;
  if (!threadOrigin) return;
  threadOrigin.hidden = !valid;
  threadOrigin.replaceChildren();
  threadOrigin.onclick = null;
  if (!valid) return;
  const label = document.createElement("span");
  label.textContent = t("thread.origin", {name: origin.name});
  threadOrigin.append(createIcon("notes"), label);
  threadOrigin.title = t("notes.openOrigin", {name: origin.name});
  threadOrigin.dataset.noteId = origin.note_id;
  threadOrigin.onclick = () => document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: origin.note_id}}));
}

function renderThreadFollowUp(threadId, followUp) {
  if (!threadFollowUp || threadId !== conversationId) return;
  const control = createFollowUpControl({
    document, followUp, t,
    onShowPending: () => {
      const chip = conversation.querySelector?.(".reference-chip.is-pending");
      chip?.scrollIntoView?.({block: "center", behavior: "smooth"});
      chip?.focus?.();
    },
    onState: async (state) => {
      let result;
      try {
        result = await requestNotes({endpoint: notesEndpoint, operation: "follow_up", payload: {conversation_id: threadId, state}});
      } catch {
        renderFeedStatus(t("followUp.error"));
        return;
      }
      renderThreadFollowUp(threadId, result.follow_up);
      void refreshFeed().catch(() => {});
    },
  });
  threadFollowUp.replaceChildren(...(control ? [control] : []));
}

/** Read the open thread's follow-up again: its facts may have been edited elsewhere. */
async function refreshThreadFollowUp() {
  const threadId = conversationId;
  if (!threadId || threadId === "main" || chatView !== "thread") return;
  try {
    const data = await requestConversation({endpoint: conversationEndpoint, operation: "load", payload: {conversation_id: threadId, limit: 1}});
    if (data.conversation_id === threadId) renderThreadFollowUp(threadId, data.follow_up);
  } catch {
    // The mark keeps its last known state; the next reload derives it again.
  }
}

function conversationPayload() {
  return conversationId ? {conversation_id: conversationId} : {};
}

/** Open a thread; in a review, show its case; optionally bring one message of it into view. */
// Olimpo phase 2: personal agents and Gaia's drafts go through the notes endpoint.
function olimpoRequest(operation, payload) {
  return requestNotes({endpoint: notesEndpoint, operation, payload});
}

// «@Name» for the person's own agents needs their names; loaded once, read-only.
if (notesEndpoint) void ensurePersonalAgents(olimpoRequest);

async function displayConversation(requestedId, {focusRequestId = null} = {}) {
  // Opening Mnemósine's thread means her messages are read (not answered).
  if (requestedId === "mnemosyne") {
    void requestNotes({endpoint: notesEndpoint, operation: "mnemosyne_read", payload: {}})
      .then((value) => (value?.read ? refreshFeed() : undefined)).catch(() => {});
  }
  // Gaia's threads open her panel in Olimpo, never Hermes' composer.
  if (typeof requestedId === "string" && /^gaia-[a-z0-9][a-z0-9-]{2,63}$/.test(requestedId)) {
    selectSurface("olimpo");
    await openGaiaDraft(olimpoSurface, document, {draftId: requestedId.slice(5), request: olimpoRequest});
    return;
  }
  // A personal agent's thread (``agent-<id>[_n]``, #177) opens here, in the ordinary thread
  // view, and its composer writes to that agent, never to Hermes (#190).
  const before = conversationLoadVersion;
  await renderConversation(requestedId);
  const version = before + 1;
  if (version !== conversationLoadVersion || conversationId !== requestedId) return;
  if (isAgentThread(requestedId)) { if (focusRequestId) await focusMessage(requestedId, focusRequestId, version); return; }
  if (isReviewThread(requestedId)) await showReviewCase(requestedId, version);
  await syncConversationAgent(requestedId, version);
  if (focusRequestId) await focusMessage(requestedId, focusRequestId, version);
}

async function showReviewCase(reviewId, version) {
  let review;
  try {
    review = (await requestNotes({endpoint: notesEndpoint, operation: "review_load", payload: {conversation_id: reviewId}})).review;
  } catch {
    return;
  }
  if (version !== conversationLoadVersion || conversationId !== reviewId) return;
  conversation.querySelector?.(".review-case")?.remove();
  const card = createReviewCard({
    document, review, t, locale: document.documentElement.lang || "es",
    onOpenSource: () => displayConversation(review.source_conversation_id, {focusRequestId: review.request_id}),
    onOpenNote: (noteId) => document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: noteId}})),
    onState: async (state) => {
      try {
        await requestNotes({endpoint: notesEndpoint, operation: "review_state", payload: {conversation_id: reviewId, state}});
      } catch {
        return;
      }
      void refreshFeed().catch(() => {});
      await showReviewCase(reviewId, conversationLoadVersion);
    },
  });
  conversation.prepend(card);
  if (activeRealmTitle) activeRealmTitle.textContent = reviewTitle(review, t);
}

async function focusMessage(threadId, requestId, version) {
  const find = () => {
    const nodes = [...conversation.children].filter((node) => node.dataset?.requestId === requestId);
    return nodes.find((node) => node.className?.includes?.("message-odyssey")) ?? nodes[0];
  };
  let target = find();
  for (let page = 0; !target && hasOlder && page < 10; page += 1) {
    await loadOlderConversation();
    if (version !== conversationLoadVersion || conversationId !== threadId) return;
    target = find();
  }
  if (!target) return;
  target.scrollIntoView?.({block: "center"});
  target.classList?.add("message-focus");
  target.setAttribute?.("tabindex", "-1");
  target.focus?.({preventScroll: true});
  setTimeout(() => target.classList?.remove("message-focus"), 2600);
}

async function renderConversation(requestedId) {
  const version = ++conversationLoadVersion;
  hefestoThread?.detach();
  agentThread?.detach();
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
  renderThreadOrigin(data.origin_note);
  renderThreadFollowUp(requestedId, data.follow_up);
  if (isAgentThread(requestedId)) {
    // A personal agent's thread: ordinary bubbles in its name, plus its own cards (#190).
    await agentThread?.open(requestedId);
    if (version !== conversationLoadVersion) return;
    setRealmHeading("chat", agentOfThread(requestedId));
    olderCursor = data.before ?? null;
    hasOlder = data.has_older === true;
    conversation.replaceChildren();
    for (const turn of data.turns ?? []) {
      appendMessage(turn.role === "assistant" ? "odyssey" : "user", turn.text, turn.status === "failed" ? "" : turn.status, {
        conversationId: requestedId, requestId: turn.request_id, speakerId: turn.speaker_id, scroll: false,
      });
    }
    updateThreadComposer();
    agentThread?.paint();
    conversation.scrollTop = conversation.scrollHeight;
    return;
  }
  if (isHefestoThread(requestedId)) {
    // Hefesto's schema conversation: ordinary bubbles, plus its draft's cards and live turn.
    setRealmHeading("chat", "hefesto");
    olderCursor = null;
    hasOlder = false;
    conversation.replaceChildren();
    for (const turn of data.turns ?? []) {
      appendMessage(turn.role === "assistant" ? "odyssey" : "user", turn.text, turn.status === "failed" ? "" : turn.status, {
        conversationId: requestedId, requestId: turn.request_id, speakerId: turn.speaker_id, scroll: false,
      });
    }
    updateThreadComposer();
    if (version === conversationLoadVersion) await hefestoThread?.open(requestedId);
    return;
  }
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
      : appendMessage(turn.role === "assistant" ? "odyssey" : "user", historicalTurnText(turn), turn.status, {
        conversationId: requestedId, requestId: turn.request_id, speakerId: turn.speaker_id, addressedAgent: turn.addressed_agent,
        attachments: turn.attachments,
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
      if (automaticWelcome && turn.request_id === `${ATHENA_WELCOME_CONVERSATION_ID}${refreshedWelcome ? "-redesign" : ""}-01` && !conversation.querySelector(".odyssey-journey-hero")) message.before(createJourneyHero());
      if (!turn.presentations?.some(item => typeof item.feedback_report === "string")) {
        appendFeedbackReport(message, turn.feedback_report, turn.feedback_report_original);
      }
      appendDetailButton(message, turn.request_detail);
      if (!automaticWelcome) attachJourney(message, turn.request_id, turn.request_detail, {snapshot: turn.note_result_snapshot, terminal: journeyTerminalForStatus(turn.status, isFailureCode(turn.text) ? turn.text.trim() : null)});
      appendNoteSetAffordance(message, turn.note_result_snapshot);
      appendSaveAnswer(message, turn.speaker_id, turn.status);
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
  const supported = new Set(["es", "ca", "fr", "en"]);
  const browserLanguage = String(globalThis.navigator?.language ?? "").toLowerCase().split("-")[0];
  let language = saved.language;
  // Hades P4: the account history (archived included) only decides a missing language, so it is
  // requested only then; the welcome-language list below is the feed in every case.
  let conversations = [];
  if (!supported.has(language) && preferenceController.languageSelectionVersion() === languageSelectionAtStart) {
    const index = await requestConversation({
      endpoint: conversationEndpoint,
      operation: "list",
      payload: {include_archived: true},
    });
    conversations = Array.isArray(index.conversations) ? index.conversations : [];
  }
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
    return;
  }
  // A tapped notification opens the thread its message is in (#190); the address is cleaned.
  const linked = notifiedConversation();
  if (linked) await displayConversation(linked);
})();

function notifiedConversation() {
  try {
    const url = new URL(globalThis.location?.href ?? "");
    const id = url.searchParams.get("conversation");
    if (!id) return null;
    url.searchParams.delete("conversation");
    globalThis.history?.replaceState?.(null, "", url.pathname + url.search + url.hash);
    return isSafeIdentifier(id) ? id : null;
  } catch {
    return null;
  }
}
// With the app already open, the notification's tap reaches it as a message (#190).
globalThis.navigator?.serviceWorker?.addEventListener?.("message", (event) => {
  const data = event.data ?? {};
  if (data.kind === "open-conversation" && isSafeIdentifier(data.conversation_id)) void displayConversation(data.conversation_id);
});

backToFeedButton?.addEventListener("click", () => preferenceController.open?.());
function startNewChat() {
  conversationLoadVersion += 1;
  hefestoThread?.detach();
  agentThread?.detach();
  conversationId = createConversationId(globalThis.crypto);
  threadFollowUp?.replaceChildren?.();
  renderThreadOrigin(null);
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
// A note's «+» (Edgar, 22/12/2026): a normal, persistent thread whose origin is that note. The text
// is sent as written; the note's stable ID travels apart, as explicit and authorized context.
document.addEventListener("odyssey:add-fact-from-note", (event) => {
  const note = event.detail?.note;
  const text = typeof event.detail?.text === "string" ? event.detail.text.trim() : "";
  if (!note || typeof note.note_id !== "string" || !text) return;
  startNewChat();
  renderThreadOrigin(note);
  let submission;
  try {
    submission = createSubmission(text, globalThis.crypto, conversationId);
  } catch {
    input.value = text;
    return;
  }
  submission.originNoteId = note.note_id;
  // «Crear con Iris» in the note's content (#187): the same explicit «@Iris» the person can type.
  if (event.detail?.addressed_agent === "iris") submission.addressedAgent = "iris";
  void sendSubmission(submission);
});
// A personal agent's request that the person confirmed (Olimpo, 24/12/2026): a normal thread
// with Odyssey/Hermes, whose IDs Core allocated, so a repeated confirmation is delivered once.
document.addEventListener("odyssey:delegate-to-odyssey", (event) => {
  const detail = event.detail ?? {};
  const text = typeof detail.message === "string" ? detail.message.trim() : "";
  if (!text || !isSafeIdentifier(detail.conversation_id) || !isSafeIdentifier(detail.request_id)) return;
  startNewChat();
  conversationId = detail.conversation_id;
  threadStates.set(conversationId, {mode: "unknown", draft: true, active: false});
  const submission = {request: text, requestId: detail.request_id, conversationId};
  // Atenea or Hefesto: the same explicit «@» selection the person can make by hand.
  if (["athena_guide", "hefesto"].includes(detail.addressed_agent)) submission.addressedAgent = detail.addressed_agent;
  void sendSubmission(submission);
});
document.addEventListener("odyssey:open-conversation", (event) => {
  const id = event.detail?.conversation_id;
  if (isSafeIdentifier(id)) void displayConversation(id);
});
// #190: Olimpo opens an instance's thread: a given one, its latest, or a new one.
document.addEventListener("odyssey:open-agent-thread", (event) => {
  const {agent_id: agentId, conversation_id: id, new_thread: newThread} = event.detail ?? {};
  if (isSafeIdentifier(id) && agentOfThread(id) === agentId) { void displayConversation(id); return; }
  if (isSafeIdentifier(agentId)) void agentThread?.start(agentId, {newThread: newThread === true});
});
function isSafeIdentifier(value) {
  return typeof value === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(value);
}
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
  const personal = isUser ? null : personalSpeaker(speakerId);
  if (personal) {
    // A personal agent speaks with its own portrait and its instance's name (#190).
    message.dataset.speakerId = personal.agent_id;
    const header = message.querySelector(".message-header");
    const avatar = createPersonalAvatar(personal, document); avatar.classList.add("speaker-avatar");
    header?.querySelector(".speaker-avatar")?.replaceWith(avatar);
    const name = header?.querySelector(".speaker-name");
    if (name) name.textContent = personal.label || personal.name;
    return;
  }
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

function appendMessage(role, message, status = "", {prepend = false, scroll = true, conversationId: threadId = null, requestId = null, speakerId = null, addressedAgent = null, attachments = null} = {}) {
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
  const fenced = typeof message === "string" && /^ {0,3}(`{3,}|~{3,})/m.test(message);
  const body = document.createElement(fenced ? "div" : "p");
  body.className = "message-text";
  if (fenced) renderThreadText(body, message, {translate: t, save: role === "user" ? null : {documentImpl: document,
    request: (operation, payload) => requestNotes({endpoint: notesEndpoint, operation, payload})}}); else body.textContent = message;
  const header = document.createElement("div");
  header.className = "message-header";
  header.append(identity, resultStatus);
  if (role === "user" && typeof addressedAgent === "string" && addressedAgent) {
    // The agent the person chose with «@Name», kept with the turn (shown again after reload).
    const chip = document.createElement("span");
    chip.className = "mention-chip message-mention";
    chip.dataset.agent = addressedAgent;
    const label = document.createElement("span");
    const own = personalSpeaker(addressedAgent); // one of the person's own agents (#203)
    label.textContent = t("mention.to", {name: own ? own.label || own.name : speakerIdentity(addressedAgent, document.documentElement.lang || "es").name});
    const avatar = own ? createPersonalAvatar(own, document) : createSpeakerAvatarFor(addressedAgent);
    avatar.classList?.add?.("speaker-avatar");
    chip.append(avatar, label);
    header.append(chip);
  }
  article.append(header, body);
  const photos = role === "user" ? messagePhotos(attachments, {alt: t("photo.alt")}) : null;
  if (photos) article.append(photos);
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
    if (item.visual && typeof item.visual === "object") appendThreadIllustration(message, item.visual);
    if (Array.isArray(item.visualization_demos) && item.visualization_demos.length) appendAthenaDemos(message, item.visualization_demos);
    if (typeof item.feedback_report === "string") appendFeedbackReport(message, item.feedback_report, item.feedback_report_original);
    appendForgeAction(message, item.forge_proposal, threadId);
    // #203: one of the person's own agents in this thread (which one answers, its proposals,
    // the note content it changed with «Undo»); its portrait once the person's agents load.
    const personalExtras = personalTurnExtras(item, threadId, document, {request: olimpoRequest,
      onChoose: (agentId) => sendToPersonalAgent(item.agent_choice?.find((row) => row.agent_id === agentId)?.request, threadId, agentId)});
    if (personalExtras) message.append(personalExtras);
    if (typeof item.speaker_id === "string" && item.speaker_id.startsWith("pa-") && !personalSpeaker(item.speaker_id)) {
      void ensurePersonalAgents(olimpoRequest).then(() => setMessageSpeaker(message, item.speaker_id));
    }
    if (message !== lead) continue;
    // The existing delivery shell owns status, snapshots, request IDs and recovery controls.
  }
  if (prepend && created.length) conversation.prepend(...created);
  return lead;
}

/** The person chose which of their agents answers (#203): the same message, to that agent,
 * in the same ordinary thread, as an explicit «@» selection. */
function sendToPersonalAgent(text, threadId, agentId) {
  if (typeof text !== "string" || !text.trim() || !isSafeIdentifier(threadId) || !isSafeIdentifier(agentId)) return;
  let submission;
  try {
    submission = createSubmission(text, globalThis.crypto, threadId);
  } catch {
    return;
  }
  submission.addressedAgent = agentId;
  void sendSubmission(submission);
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
    es: [["notes","Hades","el reino de la memoria donde tus notas se conservan y conectan."],["calendar","Cronos","el curso del tiempo y el calendario de lo que sucede."],["insights","Iris","los colores del conocimiento para visualizar y descubrir relaciones."],["olimpo","Olimpo","los agentes que te acompañan: Hermes, Atenea, Hefesto, Gaia y, pronto, los tuyos."]],
    ca: [["notes","Hades","el regne de la memòria on les notes es conserven i es connecten."],["calendar","Cronos","el curs del temps i el calendari del que passa."],["insights","Iris","els colors del coneixement per visualitzar i descobrir relacions."],["olimpo","Olimp","els agents que t’acompanyen: Hermes, Atena, Hefest, Gaia i, aviat, els teus."]],
    fr: [["notes","Hadès","le royaume de la mémoire où les notes sont conservées et reliées."],["calendar","Cronos","le cours du temps et le calendrier des événements."],["insights","Iris","les couleurs du savoir pour visualiser et découvrir des liens."],["olimpo","Olympe","les agents qui vous accompagnent : Hermès, Athéna, Héphaïstos, Gaïa et bientôt les vôtres."]],
    en: [["notes","Hades","the realm of memory where your notes are kept and connected."],["calendar","Cronos","the course of time and the calendar of what happens."],["insights","Iris","the colors of knowledge that help reveal connections."],["olimpo","Olympus","the agents who travel with you: Hermes, Athena, Hephaestus, Gaia and, soon, your own."]],
  })[language] ?? [];
  const section = document.createElement("section"); section.className = "welcome-surface-guide";
  for (const [iconName, name, description] of rows) {
    const card = document.createElement("div"); card.className = "welcome-surface-card";
    const heading = document.createElement("strong"); heading.append(createIcon(iconName), document.createTextNode(name));
    const text = document.createElement("span"); text.textContent = description;
    card.append(heading, text); section.append(card);
  }
  const forge = document.createElement("p"); forge.className = "welcome-forge-copy";
  forge.textContent = ({es:"La Forja es el taller de Hefesto para dar forma a tipos y propiedades; tiene su propia sección, con el yunque, en la barra superior.",ca:"La Forja és el taller d’Hefest per donar forma a tipus i propietats; té la seva pròpia secció, amb l’enclusa, a la barra superior.",fr:"La Forge est l’atelier d’Héphaïstos pour façonner types et propriétés ; elle a sa propre section, avec l’enclume, dans la barre du haut.",en:"Forge is Hephaestus’s workshop for shaping types and properties; it has its own section, the anvil, in the top bar."})[language] || "Forge is Hephaestus’s workshop for shaping types and properties.";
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
  // Quirón v1 (28/12/2026): the person may keep this chart in one of their notes, as it is now.
  figure.append(saveToNoteButton({kind: "iris_snapshot", data: {
    chart: visualization.chart, columns: visualization.columns, rows: visualization.rows,
    title: visualization.chart?.title || "", captured_at: visualization.observed_at || "",
  }}, {translate: t, documentImpl: document, suggest: () => threadOriginNote,
    request: (operation, payload) => requestNotes({endpoint: notesEndpoint, operation, payload})}));
  message.append(figure);
}

// «@Iris» in visual mode (Quirón v1, 28/12/2026): her illustration, interactive, which the person
// may keep in a note as an odyssey-visual block (reopened there with the same controls).
function appendThreadIllustration(message, spec) {
  if (message.querySelector(".thread-illustration")) return;
  const figure = renderRichBlock({kind: "visual", data: {spec}}, {translate: t});
  if (!figure) return;
  figure.classList.add("thread-illustration");
  figure.append(saveToNoteButton({kind: "visual", data: spec}, {translate: t, documentImpl: document, suggest: () => threadOriginNote,
    request: (operation, payload) => requestNotes({endpoint: notesEndpoint, operation, payload})}));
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
        : appendMessage(turn.role === "assistant" ? "odyssey" : "user", historicalTurnText(turn), turn.status, {
          prepend: true, scroll: false, speakerId: turn.speaker_id, conversationId: threadId, requestId: turn.request_id, addressedAgent: turn.addressed_agent,
        });
      if (turn.role === "assistant") {
        if (!turn.presentations?.some(item => typeof item.feedback_report === "string")) {
          appendFeedbackReport(message, turn.feedback_report, turn.feedback_report_original);
        }
        appendDetailButton(message, turn.request_detail);
        attachJourney(message, turn.request_id, turn.request_detail, {snapshot: turn.note_result_snapshot, terminal: journeyTerminalForStatus(turn.status, isFailureCode(turn.text) ? turn.text.trim() : null)});
        appendNoteSetAffordance(message, turn.note_result_snapshot);
        appendSaveAnswer(message, turn.speaker_id, turn.status);
      }
    }
    // A review's case card stays at the start of its thread.
    const reviewCard = conversation.querySelector?.(".review-case");
    if (reviewCard) conversation.prepend(reviewCard);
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

// A technical rejection named by the runtime gets its own visible reason; other failures
// keep the generic text. The raw code is never shown to the user.
const TECHNICAL_REASONS = new Set(["PROVIDER_QUOTA_EXHAUSTED", "PROVIDER_RATE_LIMITED", "PROVIDER_UNAVAILABLE"]);
// A READ that ended without an answer text is not an error of the request: say plainly that the
// notes did not answer it (REG-READ-R15, 23/12/2026), never the raw code or a resolved look.
const NO_ANSWER_REASONS = new Set(["INCOMPLETE_EVIDENCE", "NO_RELEVANT_EVIDENCE"]);
function failureText(reason) {
  if (NO_ANSWER_REASONS.has(reason)) return t("feed.reason.noAnswer");
  return TECHNICAL_REASONS.has(reason) ? t(`feed.reason.${reason}`) : t("journey.terminal.error");
}
// A failed turn saved before visible reasons existed stores the bare code as its text.
function historicalTurnText(turn) {
  if (turn.role !== "assistant" || !["failed", "error"].includes(turn.status)) return turn.text;
  return isFailureCode(turn.text) || !turn.text?.trim() ? failureText(turn.text?.trim()) : turn.text;
}
function isFailureCode(text) {
  return typeof text === "string" && /^[A-Z][A-Z0-9_]{3,}$/.test(text.trim());
}

function journeyTerminalForStatus(status, reason = null) {
  if (status === "cancelled") return {kind: "cancelled", message: t("journey.terminal.cancelled")};
  if (["clarification", "needs_attention"].includes(status)) return {kind: "clarification", message: t("journey.terminal.clarification")};
  if (["failed", "error", "cannot_answer"].includes(status)) return {kind: "error", message: failureText(reason)};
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

// «Review result» (design approved 21/12/2026): one visible action at the end of each finished
// answer. It opens (or reopens) an independent review thread about this request; the original
// conversation is not changed and no AI runs until the person explains what they expected.
function reviewOf(sourceConversationId, requestId) {
  return feedConversations.find((item) => item?.review?.request_id === requestId &&
    item.review.source_conversation_id === sourceConversationId) ?? null;
}

function appendReviewAction(message, requestId) {
  if (!message?.className?.split?.(" ").includes("message-odyssey") || message.querySelector?.(".message-review")) return;
  const source = message.dataset?.conversationId || conversationId || "main";
  if (isReviewThread(source) || isHefestoThread(source)) return;
  const action = document.createElement("button");
  action.type = "button";
  action.className = "message-review";
  const existing = reviewOf(source, requestId);
  const label = document.createElement("span");
  // A flag and «Notify a problem» (or «Open the review» once one exists): never confused with the
  // request journey, which only shows how the message was handled.
  label.textContent = t(existing ? "review.openExisting" : "review.action");
  const hint = t(existing ? "review.existingHint" : "review.actionHint");
  if (existing) action.classList?.add?.("is-existing");
  action.title = hint;
  action.setAttribute("aria-label", `${label.textContent}. ${hint}`);
  action.append(createIcon("flag"), label);
  action.addEventListener("click", async () => {
    action.disabled = true;
    message.querySelector?.(".message-review-error")?.remove();
    try {
      const result = await requestNotes({endpoint: notesEndpoint, operation: "review_open", payload: {request_id: requestId, conversation_id: source}});
      void refreshFeed().catch(() => {});
      await displayConversation(result.review.conversation_id);
    } catch {
      const error = document.createElement("p");
      error.className = "message-review-error";
      error.setAttribute("role", "status");
      error.textContent = t("review.openError");
      action.after?.(error);
    } finally {
      action.disabled = false;
    }
  });
  message.append(action);
}

function attachJourney(message, requestId, detail, {view = null, progress = null, snapshot = null, live = false, indicator = null, terminal = undefined} = {}) {
  if (!message || typeof requestId !== "string" || !requestId) return null;
  if (!live) appendReviewAction(message, requestId);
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
  renderJourneyTitle(record);
  if (record.indicator?.element && record.indicator.element.parentNode !== record.progressSlot) {
    record.progressSlot.replaceChildren(record.indicator.element);
  }
  if (record.details.parentNode !== message) message.append(record.details);
  // The review action stays the last thing of the answer.
  const reviewAction = message.querySelector?.(".message-review");
  if (reviewAction) message.append(reviewAction);
  renderJourneyRecord(record);
  if (live && !record.userToggled) record.details.open = true;
  return record;
}

function renderJourneyTitle(record) {
  // The estimated cost stays visible beside the title without opening the journey.
  record.title.textContent = t("journey.title");
  const costSummary = renderCostSummary(document, record.detail?.estimated_cost);
  if (costSummary) record.title.append(costSummary);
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
  record.flow.replaceChildren(renderJourneyFlow(document, {stages, activity, live: record.live, terminal: record.terminal}));
  if (record.terminal) {
    const terminal = document.createElement("p");
    terminal.className = `journey-terminal journey-terminal-${record.terminal.kind}`;
    terminal.textContent = record.terminal.message;
    record.flow.append(terminal);
  }
  const costs = renderCostBreakdown(document, record.detail?.estimated_cost);
  if (costs) record.flow.append(costs);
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
    renderJourneyTitle(record);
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

// Core-confirmed property changes of this historical turn: value read before and after.
function appendPropertyChanges(bubble, changes) {
  if (!Array.isArray(changes) || !changes.length) return;
  const list = document.createElement("ul");
  list.className = "message-note-effect-properties";
  for (const change of changes) {
    if (!change || typeof change.property !== "string" || !["added", "modified", "removed"].includes(change.change)) continue;
    const item = document.createElement("li");
    item.dataset.change = change.change;
    const label = document.createElement("span");
    label.className = "property-change-label";
    label.textContent = `${uiPropertyLabel(change.property)}: `;
    const previous = document.createElement("span");
    previous.className = "property-change-previous";
    appendPropertyValue(previous, change.previous, change.previous_refs);
    const arrow = document.createElement("span");
    arrow.className = "property-change-arrow";
    arrow.textContent = " → ";
    arrow.setAttribute("aria-label", t("feed.propertyChangedTo"));
    const current = document.createElement("span");
    current.className = "property-change-current";
    appendPropertyValue(current, change.current, change.current_refs);
    item.append(label, previous, arrow, current);
    list.append(item);
  }
  if (list.children.length) bubble.append(list);
}

// A note-valued property stores stable IDs. Core names them when the change is confirmed
// (`*_refs`); older turns without names get a neutral chip that is named from Notes when
// the note still exists. An identifier is never shown as text.
const STABLE_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function propertyReferenceChip(ref) {
  const chip = createReferenceChip({id: ref.id, name: ref.name ?? t("feed.linkedNote"), type: ref.type ?? null}, () => {
    selectSurface("notes");
    document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: ref.id}}));
  }, {tagName: "button", className: "property-change-reference reference-chip", ariaLabel: t("feed.openNote", {name: ref.name ?? t("feed.linkedNote")})});
  chip.dataset.noteId = ref.id;
  if (!ref.name) void nameReferenceChip(chip, ref.id);
  return chip;
}

async function nameReferenceChip(chip, noteId) {
  try {
    const detail = await requestNotes({
      endpoint: document.querySelector('meta[name="odyssey-notes-endpoint"]')?.content ?? "/api/notes",
      operation: "detail",
      payload: {note_id: noteId},
    });
    const label = chip.querySelector?.(".reference-chip-label");
    if (detail?.kind !== "detail" || detail.note?.id !== noteId || typeof detail.note.name !== "string") return;
    if (label) label.textContent = detail.note.name;
    chip.setAttribute("aria-label", t("feed.openNote", {name: detail.note.name}));
  } catch {
    // The neutral "linked note" chip stays: it still opens the note if it exists.
  }
}

function appendPropertyValue(parent, value, refs) {
  if (value === null || value === undefined || (Array.isArray(value) && !value.length)) {
    appendTextSpan(parent, t("feed.propertyEmpty"));
    parent.classList?.add?.("is-empty");
    return;
  }
  if (typeof value === "boolean") {
    appendTextSpan(parent, t(value ? "feed.propertyTrue" : "feed.propertyFalse"));
    return;
  }
  const named = new Map((Array.isArray(refs) ? refs : [])
    .filter(ref => ref && typeof ref.id === "string" && typeof ref.name === "string")
    .map(ref => [ref.id, ref]));
  const values = Array.isArray(value) ? value : [value];
  values.forEach((item, index) => {
    if (index) appendTextSpan(parent, ", ");
    if (typeof item === "string" && (named.has(item) || STABLE_ID.test(item))) {
      parent.append(propertyReferenceChip(named.get(item) ?? {id: item}));
    } else {
      appendVisibleFact(parent, item);
    }
  });
}

function appendTextSpan(parent, text) {
  const span = document.createElement("span");
  span.textContent = text;
  parent.append(span);
}

// One note touched by an intervention, shared by every thread (Odyssey's and Hefesto's
// simulations): name, facts and property changes, with small status labels in the top-right
// corner (created or updated by that intervention; "simulation" for a preview that was never
// saved). Labels sit in reserved space and never push the name or the text aside.
function noteStatusLabels(note, simulated) {
  const change = {created: t("feed.noteCreated"), updated: t("feed.noteUpdated"), deleted: t("feed.noteDeleted")}[note.change] ?? null;
  // One compact label: "Simulation · new" for a preview, "New" / "Updated" for a saved effect.
  const text = simulated
    ? [t("feed.noteSimulated"), change?.toLocaleLowerCase(document.documentElement.lang || undefined)].filter(Boolean).join(" · ")
    : change;
  if (!text) return null;
  const box = document.createElement("span");
  box.className = "message-note-status";
  const badge = document.createElement("span");
  badge.className = `note-status-badge note-status-${simulated ? "simulated" : note.change}`;
  badge.textContent = text;
  box.append(badge);
  return box;
}

function noteEffectBubble(note, {simulated = false, onOpen = null} = {}) {
  const bubble = document.createElement("section");
  bubble.className = `message-note-effect${simulated ? " is-simulated" : ""}`;
  bubble.dataset.noteId = note.note_id;
  const labels = noteStatusLabels(note, simulated);
  if (labels) {
    bubble.dataset.noteStatus = note.change ?? "simulated";
    bubble.append(labels);
  }
  const open = createReferenceChip(note, onOpen ?? (() => {
    if (note.type === "calendar_day" && /^date:\d{4}-\d{2}-\d{2}$/.test(note.note_id)) {
      document.dispatchEvent(new CustomEvent("odyssey:open-calendar-day", {detail: {date: note.note_id.slice(5)}}));
    } else {
      selectSurface("notes");
      document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: note.note_id}}));
    }
  }), {
    tagName: "button",
    className: "message-note-effect-name reference-chip",
    ariaLabel: t("feed.openNote", {name: note.name}),
  });
  open.title = t("feed.openNote", {name: note.name});
  bubble.append(open);
  const factRows = note.fact_occurrences?.length
    ? note.fact_occurrences
    : (note.facts ?? []).map((text) => ({text}));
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
  appendPropertyChanges(bubble, note.property_changes);
  // A simulated note lives only in a discarded copy: never hydrate it from the real notes.
  if (!simulated) void hydrateNoteEffectFacts(note, facts, factRows, bubble);
  return bubble;
}

function appendNoteEffectGroups(article, notes, options = {}) {
  const groups = new Map();
  const seen = new Set();
  for (const note of notes) {
    if (!note || typeof note.note_id !== "string" || seen.has(note.note_id)) continue;
    seen.add(note.note_id);
    const type = typeof note.type === "string" && note.type ? note.type : "unknown";
    const group = groups.get(type) ?? [];
    groups.set(type, group);
    group.push(noteEffectBubble(note, {simulated: options.simulated === true, onOpen: options.onOpen ? () => options.onOpen(note) : null}));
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
}

// #187: an answer Hermes gave from the notes may be kept in one note's editorial content. The
// person picks the note and confirms, exactly as for Iris charts; nothing is saved by itself.
const SAVABLE_ANSWER_SPEAKERS = new Set(["atlas", "apolo"]);
function appendSaveAnswer(article, speakerId, status) {
  if (status !== "completed" || !SAVABLE_ANSWER_SPEAKERS.has(speakerId) || article.querySelector(".rich-save-answer")) return;
  const text = article.querySelector(".message-text")?.textContent?.trim();
  if (!text || text.length > 8000) return;
  const save = saveToNoteButton({kind: "text", data: {text}}, {translate: t, documentImpl: document,
    request: (operation, payload) => requestNotes({endpoint: notesEndpoint, operation, payload})});
  save.classList.add("rich-save-answer");
  const toggle = save.querySelector(".rich-save-toggle");
  if (toggle) toggle.textContent = t("richSave.text");
  article.append(save);
}

function appendNoteSetAffordance(article, snapshot) {
  if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot) ||
      !Array.isArray(snapshot.note_ids) || !Number.isInteger(snapshot.total) ||
      typeof snapshot.truncated !== "boolean" ||
      (snapshot.version !== 1 && snapshot.version !== 2 && snapshot.version !== 3) ||
      (snapshot.version === 1 && typeof snapshot.query !== "string") ||
      ((snapshot.version === 2 || snapshot.version === 3) && (snapshot.kind !== "affected_notes" || snapshot.total < 1))) return;
  if (snapshot.version === 3 && Array.isArray(snapshot.notes)) {
    appendNoteEffectGroups(article, snapshot.notes);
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
  // The review action stays the last thing of the answer.
  const reviewAction = article.querySelector?.(".message-review");
  if (reviewAction) article.append(reviewAction);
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
      if (block.reference_chips?.length || editReference) appendFactPresentation(item, block, {open, editReference, editing: Boolean(editReference)});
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
  return typeof value?.amount_usd === "number"
    ? `${value.status === "partial" ? "≥" : "~"}$${value.amount_usd.toFixed(6)}`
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
  const failed = result.status === "failed";
  const displayMessage = result.product_reason === "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"
    ? t("thread.newThreadRequired")
    : failed && (TECHNICAL_REASONS.has(result.product_reason) || !result.message?.trim() || isFailureCode(result.message))
      ? failureText(result.product_reason ?? (isFailureCode(result.message) ? result.message.trim() : null)) : result.message;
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
      : result.status !== "completed" ? {kind: "error", message: failureText(result.product_reason)} : null;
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
  appendSaveAnswer(message, result.speaker_id, result.status);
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
  if (!isRetry && isVisibleThread()) appendMessage("user", submission.request, "", {conversationId: targetConversationId, requestId: submission.requestId, addressedAgent: submission.addressedAgent, attachments: submission.attachments});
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
    // The plan may have handed this conversation to another agent, kept it there or brought it
    // back to Odyssey: read the agent again (a local read, no provider) and follow it here.
    if (isVisibleThread()) void syncConversationAgent(targetConversationId, conversationLoadVersion);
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
  // A Forge thread talks to Hefesto directly; any other conversation reaches Odyssey first,
  // whose plan keeps the turn with Hefesto, hands it over or brings it back.
  if (photoPicker.count() && isHefestoThread(conversationId)) { photoPicker.say("photo.onlyHermes"); return; }
  if (photoPicker.busy()) { photoPicker.say("photo.uploading"); return; }
  if (isHefestoThread(conversationId)) {
    void hefestoThread?.send(input.value);
    return;
  }
  const mention = mentionsApply() ? parseAgentMention(input.value) : {kind: "none"};
  if (mention.kind === "multiple" || (mention.kind === "agent" && !mention.request)) {
    paintMentionHint();
    input.focus();
    return;
  }
  // «@Name» of one of the person's own agents (Olimpo phase 3; #203: it answers in this thread).
  const personal = mention.kind === "unknown" && mentionsApply() ? personalAgentMention(input.value, undefined, chosenPersonalAgent) : null;
  if (!personal?.ambiguous) chosenPersonalAgent = null; // any send forgets the pick
  if (personal?.ambiguous) {
    // Not sent until the person picks which of their agents with that name (nothing is lost).
    paintMentionHint();
    input.focus();
    return;
  }
  if (personal && photoPicker.count()) { photoPicker.say("photo.onlyHermes"); return; }
  // #190: in a personal agent's thread, the ordinary composer writes to that agent.
  const inAgentThread = chatView === "thread" && isAgentThread(conversationId);
  if (inAgentThread && (!personal || personal.agent.agent_id === agentOfThread(conversationId)) && mention.kind !== "agent") {
    if (photoPicker.count()) { photoPicker.say("photo.onlyHermes"); return; }
    if (agentThread?.sending()) return; // the agent is still answering; the text stays
    const text = personal ? personal.request : input.value;
    if (!text.trim()) { input.focus(); return; }
    input.value = "";
    chosenPersonalAgent = null;
    mentionHint?.remove();
    void agentThread?.send(text);
    return;
  }
  // «@Hermes …» (or another of Odyssey's agents) from an agent's thread starts an ordinary one.
  if (inAgentThread && mention.kind === "agent") { const text = input.value; startNewChat(); input.value = text; }
  // «@Name» of one of the person's own agents from an ordinary thread (#203): it answers here,
  // in this same thread, as Odyssey's agents do; its own threads stay in Olimpo.
  if (personal && !personal.request) { input.focus(); return; }
  if (personal) chosenPersonalAgent = null;
  let submission;
  try {
    const editing = resendDraft?.sourceConversationId === conversationId ? resendDraft : null;
    const targetConversationId = editing?.targetConversationId ??
      (chatView === "thread" && conversationId ? conversationId : createConversationId(globalThis.crypto));
    submission = createSubmission(personal ? personal.request : mention.kind === "agent" ? mention.request : input.value, globalThis.crypto, targetConversationId);
    if (mention.kind === "agent") submission.addressedAgent = mention.agent;
    if (personal) submission.addressedAgent = personal.agent.agent_id;
    const photoNames = photoPicker.names();
    if (photoNames.length) submission.attachments = photoNames;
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
  mentionHint?.remove();
  photoPicker.clear();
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
