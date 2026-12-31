import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {readFile} from "node:fs/promises";
import test from "node:test";

import {
  ProductRequestError,
  findRecoverableSubmission,
  validateProductResponse,
} from "../odyssey_web/client.js";
import {createIcon} from "../odyssey_web/icons.js";
import {createFollowUpBadge, createFollowUpControl, createFollowUpMark, createHefestoThread, createReviewCard, isHefestoThread, isReviewThread, reviewTitle} from "../odyssey_web/notes.js";
import {createSpeakerAvatarFor, medalUrl, parseAgentMention, portraitUrl, speakerIdentity, suggestAgents} from "../odyssey_web/speaker-identities.js";
import {renderCostBreakdown, renderCostSummary, renderJourneyFlow} from "../odyssey_web/progress.js";
import {renderInsightsChart} from "../odyssey_web/insights-chart.js";
import {renderAthenaDemos} from "../odyssey_web/insights-chart.js";
import {uiPropertyLabel, uiText} from "../odyssey_web/ui-text.js";
import {agentOfThread, closeOlimpoSheet, createAgentThread, createJourneyHero, createPersonalAvatar, ensurePersonalAgents, isAgentThread, NATIVE_AGENTS, openGaiaDraft, PERSONAL_AGENTS, personalAgentMention, personalSpeaker, personalTurnExtras, renderOlimpo, suggestPersonalAgents} from "../odyssey_web/notes.js";

let fixtureNumber = 0;

class FakeElement {
  constructor(tagName = "div") {
    this.tagName = tagName;
    this.children = [];
    this.dataset = {};
    this.className = "";
    this.style = {};
    this.disabled = false;
    this.hidden = false;
    this.parentNode = null;
    this.scrollHeight = 100;
    this.scrollTop = 0;
    this._listeners = new Map();
    this._textContent = "";
    this.classList = {
      add: (...names) => {
        this.className = [...new Set([...this.className.split(" "), ...names])]
          .filter(Boolean)
          .join(" ");
      },
      remove: (...names) => {
        this.className = this.className.split(" ").filter((name) => name && !names.includes(name)).join(" ");
      },
    };
  }

  set textContent(value) {
    this._textContent = String(value);
    this.children = [];
  }

  get textContent() {
    return this._textContent + this.children.map((child) => child.textContent).join("");
  }

  append(...nodes) {
    for (const node of nodes) {
      if (node.parentNode) node.remove();
      node.parentNode = this;
      this.children.push(node);
    }
  }

  prepend(...nodes) {
    for (const node of [...nodes].reverse()) {
      if (node.parentNode) node.remove();
      node.parentNode = this;
      this.children.unshift(node);
    }
  }

  replaceChildren(...nodes) {
    for (const child of this.children) child.parentNode = null;
    this.children = [];
    this.append(...nodes);
  }

  before(...nodes) {
    if (!this.parentNode) return;
    const parent = this.parentNode;
    for (const node of nodes) {
      if (node.parentNode) node.remove();
      node.parentNode = parent;
      parent.children.splice(parent.children.indexOf(this), 0, node);
    }
  }

  replaceWith(node) {
    if (!this.parentNode) return;
    const parent = this.parentNode;
    const index = parent.children.indexOf(this);
    if (index >= 0) {
      this.parentNode = null;
      node.parentNode = parent;
      parent.children[index] = node;
    }
  }

  remove() {
    if (!this.parentNode) return;
    const index = this.parentNode.children.indexOf(this);
    if (index >= 0) this.parentNode.children.splice(index, 1);
    this.parentNode = null;
  }

  querySelector(selector) {
    for (const child of this.children) {
      if (matches(child, selector)) return child;
      const nested = child.querySelector(selector);
      if (nested) return nested;
    }
    return null;
  }

  querySelectorAll(selector) {
    const result = [];
    for (const child of this.children) {
      if (matches(child, selector)) result.push(child);
      result.push(...child.querySelectorAll(selector));
    }
    return result;
  }

  addEventListener(type, listener) {
    this._listeners.set(type, listener);
  }

  click() {
    this._listeners.get("click")?.({preventDefault() {}});
  }

  emit(type, event = {}) {
    this._listeners.get(type)?.(event);
  }

  setAttribute(name, value) {
    this[name] = value;
  }

  getAttribute(name) {
    return this[name] ?? null;
  }

  focus() {}
  showModal() { this.open = true; }
}

class FakeDocument {
  constructor() {
    this.documentElement = new FakeElement("html");
    this._elements = new Map();
    this._listeners = new Map();
    this.events = [];
    this._themeButtons = [];
  }

  createElement(tagName) {
    return new FakeElement(tagName);
  }

  createElementNS(_namespace, tagName) {
    return new FakeElement(tagName);
  }

  createTextNode(value) {
    const node = new FakeElement("#text");
    node.textContent = value;
    return node;
  }

  querySelector(selector) {
    return this._elements.get(selector) ?? null;
  }

  querySelectorAll(selector) {
    return selector === ".theme-toggle" ? this._themeButtons : [];
  }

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
  if (selector.startsWith(".")) return element.className.split(" ").includes(selector.slice(1));
  return element.tagName === selector;
}

function createPage() {
  const document = new FakeDocument();
  const elements = {
    form: new FakeElement("form"),
    input: new FakeElement("textarea"),
    send: new FakeElement("button"),
    conversation: new FakeElement("section"),
    feed: new FakeElement("section"),
    threadView: new FakeElement("section"),
    backToFeed: new FakeElement("button"),
    newRequest: new FakeElement("button"),
    cancelRequest: new FakeElement("button"),
    feedStatus: new FakeElement("p"),
    sheet: new FakeElement("dialog"),
    detailTitle: new FakeElement("h2"),
    detailContent: new FakeElement("div"),
    archiveDialog: new FakeElement("dialog"),
    archiveTitle: new FakeElement("h2"),
    archiveMessage: new FakeElement("p"),
    archiveCancel: new FakeElement("button"),
    archiveConfirm: new FakeElement("button"),
    chat: new FakeElement("section"),
    notes: new FakeElement("section"),
    calendar: new FakeElement("section"),
    insights: new FakeElement("section"),
    insights: new FakeElement("section"),
    chatTab: new FakeElement("button"),
    notesTab: new FakeElement("button"),
    calendarTab: new FakeElement("button"),
    insightsTab: new FakeElement("button"),
    olimpo: new FakeElement("section"),
    olimpoTab: new FakeElement("button"),
    forge: new FakeElement("section"),
    forgeTab: new FakeElement("button"),
    notesCalendarTab: new FakeElement("button"),
    calendarChatTab: new FakeElement("button"),
    calendarNotesTab: new FakeElement("button"),
    brand: new FakeElement("div"),
    clarificationStatus: new FakeElement("p"),
    conversationSearch: new FakeElement("input"), conversationFilter: new FakeElement("select"),
    activeRealmIcon: new FakeElement("span"), activeRealmTitle: new FakeElement("h1"), activeRealmSubtitle: new FakeElement("p"),
    threadFollowUp: new FakeElement("div"),
    threadOrigin: new FakeElement("button"),
    themeButtons: [new FakeElement("button"), new FakeElement("button"), new FakeElement("button")],
  };
  document._themeButtons = elements.themeButtons;
  for (const [selector, element] of [
    ["#odyssey-form", elements.form],
    ["#request-input", elements.input],
    ["#send-button", elements.send],
    ["#interaction", elements.conversation],
    ["#odyssey-feed", elements.feed],
    ["#thread-view", elements.threadView],
    ["#back-to-feed", elements.backToFeed],
    ["#new-request", elements.newRequest],
    ["#cancel-request", elements.cancelRequest],
    ["#feed-status", elements.feedStatus],
    ["#request-detail-sheet", elements.sheet],
    ["#request-detail-title", elements.detailTitle],
    ["#request-detail-content", elements.detailContent],
    ["#conversation-archive-dialog", elements.archiveDialog],
    ["#conversation-archive-title", elements.archiveTitle],
    ["#conversation-archive-message", elements.archiveMessage],
    ["#conversation-archive-cancel", elements.archiveCancel],
    ["#conversation-archive-confirm", elements.archiveConfirm],
    ["#chat-surface", elements.chat],
    ["#notes-surface", elements.notes],
    ["#calendar-surface", elements.calendar],
    ["#insights-surface", elements.insights],
    ["#insights-surface", elements.insights],
    ["#chat-tab", elements.chatTab],
    ["#notes-tab", elements.notesTab],
    ["#calendar-tab", elements.calendarTab],
    ["#insights-tab", elements.insightsTab],
    ["#olimpo-tab", elements.olimpoTab], ["#olimpo-surface", elements.olimpo],
    ["#forge-tab", elements.forgeTab], ["#forge-surface", elements.forge],
    ["#notes-calendar-tab", elements.notesCalendarTab],
    ["#calendar-chat-tab", elements.calendarChatTab],
    ["#calendar-notes-tab", elements.calendarNotesTab],
    [".brand", elements.brand],
    ["#clarification-status", elements.clarificationStatus],
    ["#conversation-search", elements.conversationSearch], ["#conversation-filter", elements.conversationFilter],
    ["#active-realm-icon", elements.activeRealmIcon], ["#chat-title", elements.activeRealmTitle], ["#realm-subtitle", elements.activeRealmSubtitle],
    ["#thread-follow-up", elements.threadFollowUp],
    ["#thread-origin", elements.threadOrigin],
  ]) {
    document._elements.set(selector, element);
  }
  document._elements.set('meta[name="odyssey-api-endpoint"]', {content: "/api/request"});
  document._elements.set('meta[name="odyssey-conversation-endpoint"]', {content: "/api/conversation"});
  document._elements.set('meta[name="odyssey-notes-endpoint"]', {content: "/api/notes"});
  document._elements.set('meta[name="odyssey-calendar-endpoint"]', {content: "/api/calendar"});
  document._elements.set('meta[name="odyssey-insights-endpoint"]', {content: "/api/insights"});
  document._elements.set('meta[name="odyssey-insights-endpoint"]', {content: "/api/insights"});
  return {document, elements};
}

async function mountApp({turns, olderTurns = [], conversations = [{conversation_id: "main"}], turnsByConversation = {}, requestProductResult, createSubmission, notesController = {}, environment = "DEV", progressSnapshot = {complete: true}, browserStorage = new Map(), followUps = {}}) {
  const {document, elements} = createPage();
  const persisted = [];
  const progressRequests = [];
  const createdThreads = [];
  const insightsCalls = [];
  const conversationOperations = [];
  let conversationRows = conversations;
  let threadSequence = 0;
  let renderedWithoutRecovery = false;
  globalThis.document = document;
  globalThis.getComputedStyle = () => ({getPropertyValue: () => "#6650a3"});
  globalThis.CustomEvent = class CustomEvent {
    constructor(type, init = {}) { this.type = type; this.detail = init.detail; }
  };
  globalThis.ODYSSEY_DEPLOYMENT = {environment};
  const storedTheme = {value: null};
  globalThis.localStorage = {
    getItem: (key) => browserStorage.get(key) ?? null,
    setItem: (key, value) => { browserStorage.set(key, value); storedTheme.value = value; },
  };
  globalThis.__odysseyTestClient = {
    ProductRequestError,
    createConversationId: () => `thread-created-${++threadSequence}`,
    createSubmission: createSubmission ?? (() => {
      throw new Error("submission is not exercised in this fixture");
    }),
    findRecoverableSubmission,
    validateProductResponse,
    requestProductResult,
    requestConversation: async ({operation, payload}) => {
      conversationOperations.push({operation, payload});
      if (operation === "preferences") return payload?.language ? {language: payload.language} : {language: conversationRows.length ? "es" : null};
      if (operation === "restore") { persisted.push({operation, ...payload}); conversationRows = conversationRows.map(item => item.conversation_id === payload.conversation_id ? {...item, archived: false} : item); return {conversation_id: payload.conversation_id, archived: false}; }
      if (operation === "list") {
        // Simulate server-owned initialization, not client-side assistant writes.
        if (payload?.welcome_language && !conversationRows.length) {
          const id = "athena-welcome-v1";
          const messages = ["Hola, soy Atenea.", "Hades (notas), Cronos, Iris y Forja.",
            "Ejemplo ficticio: Carlos y Lucía.", "Iris · ejemplo ficticio.", "Puedes responderme directamente."];
          turnsByConversation[id] = messages.map((text, i) => ({
            request_id: `athena-welcome-v1-0${i + 1}`, role: "assistant", text,
            status: "completed", speaker_id: "athena_guide",
          }));
          conversationRows = [{conversation_id: id, initial_message: messages[0], status: "completed", response_count: 5, has_conversational_support: true, last_speaker_id: "athena_guide"}];
          return {conversations: conversationRows, open_welcome: true};
        }
        return {conversations: conversationRows, open_welcome: false};
      }
      if (operation === "archive") {
        persisted.push({operation, ...payload});
        conversationRows = conversationRows.filter((item) => item.conversation_id !== payload.conversation_id);
        return {conversation_id: payload.conversation_id, archived: true};
      }
      if (operation === "create") {
        createdThreads.push(payload.conversation_id);
        turnsByConversation[payload.conversation_id] ??= [];
        if (!conversationRows.some((item) => item.conversation_id === payload.conversation_id)) {
          conversationRows = [{conversation_id: payload.conversation_id, initial_message: "Nueva solicitud", status: null, response_count: 0}, ...conversationRows];
        }
        return {conversation_id: payload.conversation_id};
      }
      if (operation === "load" && payload.before) return {conversation_id: payload.conversation_id, turns: olderTurns, has_older: false, before: null};
      if (operation === "load") return {follow_up: followUps[payload.conversation_id], conversation_id: payload.conversation_id, turns: turnsByConversation[payload.conversation_id] ?? turns, has_older: olderTurns.length > 0, before: olderTurns.length > 0 ? "older-page" : null};
      if (operation === "main" && payload.before) {
        return {conversation_id: "main", turns: olderTurns, has_older: false, before: null};
      }
      if (operation === "main") return {
        conversation_id: "main", turns, has_older: olderTurns.length > 0,
        before: olderTurns.length > 0 ? "older-page" : null,
      };
      if (operation === "progress") { progressRequests.push(payload); return {...progressSnapshot, request_id: payload.request_id}; }
      persisted.push({operation, ...payload});
      if (operation === "turn") {
        turnsByConversation[payload.conversation_id] ??= [];
        if (!turnsByConversation[payload.conversation_id].some((turn) => turn.request_id === payload.request_id && turn.role === payload.role)) {
          turnsByConversation[payload.conversation_id].push(payload);
        }
        return {conversation_id: payload.conversation_id, turn: payload};
      }
      if (operation === "feedback") {
        const turn = (turnsByConversation[payload.conversation_id] ?? []).find(item =>
          item.role === "assistant" && item.request_id === payload.request_id);
        if (turn && payload.unit_id) {
          const item = turn.presentations?.find(value => value.unit_id === payload.unit_id);
          if (item) item.feedback_report = payload.feedback_report;
        } else if (turn) turn.feedback_report = payload.feedback_report;
        return {conversation_id: payload.conversation_id, request_id: payload.request_id};
      }
      if (operation === "cancel") return {outcome: "requested"};
      return {};
    },
    renderProductResultWithContinuity: async ({result, renderResult, persistAssistantTurn}) => {
      renderedWithoutRecovery = elements.conversation.querySelector(".recovery-control") === null;
      renderResult(result);
      await persistAssistantTurn();
    },
  };
  globalThis.__odysseyTestReview = {createReviewCard, isReviewThread, reviewTitle};
  globalThis.__odysseyTestFollowUp = {createFollowUpBadge, createFollowUpControl, createFollowUpMark};
  globalThis.__odysseyTestOlimpo = {agentOfThread, closeOlimpoSheet, createAgentThread, createJourneyHero, createPersonalAvatar, ensurePersonalAgents, isAgentThread, openGaiaDraft, personalAgentMention, personalSpeaker, personalTurnExtras, renderOlimpo, suggestPersonalAgents};
  globalThis.__odysseyTestNotes = {
    mountNotes() { return notesController; },
    typeIcon() { return createIcon("notes"); },
    createReferenceChip(note, activate, options = {}) {
      const chip = document.createElement(options.tagName ?? "button");
      chip.className = options.className ?? "reference-chip";
      chip.setAttribute("aria-label", options.ariaLabel ?? note.name);
      const icon = globalThis.__odysseyTestNotes.typeIcon(note.type);
      icon.className += " reference-chip-icon";
      icon.setAttribute("aria-hidden", "true");
      const label = document.createElement("span");
      label.className = "reference-chip-label";
      label.textContent = note.name;
      chip.append(icon, label);
      chip.addEventListener("click", activate);
      return chip;
    },
    appendBodySegments(parent, segments, open) {
      for (const segment of segments) {
        if (!segment.target_id || !segment.target_type) {
          const text = document.createElement("span"); text.textContent = segment.text; parent.append(text); continue;
        }
        const link = document.createElement("a");
        link.className = `note-inline-link type-${segment.target_type}`;
        link.append(globalThis.__odysseyTestNotes.typeIcon(segment.target_type));
        const label = document.createElement("span"); label.textContent = segment.text; link.append(label);
        link.addEventListener("click", (event) => {
          event.preventDefault();
          if (segment.target_type === "calendar_day") document.dispatchEvent(new CustomEvent("odyssey:open-calendar-day", {detail: {date: segment.target_id.slice(5)}}));
          else open(segment.target_id);
        });
        parent.append(link);
      }
    },
    appendFactPresentation(parent, block, options) {
      globalThis.__odysseyTestNotes.appendBodySegments(parent, block.segments, options.open);
    },
    openFactReferenceEditor() {},
    requestNotes: notesController.requestNotes ?? (async () => { throw new Error("detail is unavailable in this fixture"); }),
  };
  globalThis.__odysseyTestCalendar = {mountCalendar() {}};
  globalThis.__odysseyTestInsights = {mountInsights() { return {refresh() { insightsCalls.push("refresh"); }}; }};
  globalThis.__odysseyTestInsightsChart = {renderInsightsChart};
  globalThis.__odysseyTestRichContent = await import("../odyssey_web/rich-content.js");
  globalThis.__odysseyTestAthenaDemos = {renderAthenaDemos};
  globalThis.__odysseyTestInsights = {mountInsights() { return {refresh() { insightsCalls.push("refresh"); }}; }};
  globalThis.__odysseyTestIcons = {createIcon};
  globalThis.__odysseyTestHefesto = {createHefestoThread, isHefestoThread};
  globalThis.__odysseyTestSpeakerIdentities = {createSpeakerAvatarFor, medalUrl, parseAgentMention, portraitUrl, speakerIdentity, suggestAgents};
  globalThis.__odysseyTestPreferences = {mountPreferences() { return {close() {}, open() {}, chooseLanguage: async (language) => language, promptLanguage: async () => "es", languageSelectionVersion: () => 0, settleLanguageSelection: async () => "es"}; }};
  globalThis.__odysseyTestUiText = {uiPropertyLabel, uiText};
  globalThis.__odysseyTestProgress = {
    createProcessingIndicator(doc) {
      const element = doc.createElement("section"); element.className = "live-progress";
      return {element, update(snapshot) { element.textContent = `${snapshot.progress ?? ""}${snapshot.stage ?? ""}`; }, complete() {}};
    },
    renderExecutionFlow(doc, operational) { const stages = operational?.stages ?? []; const activity = operational?.activity ?? []; const root = doc.createElement("section"); root.className = "execution-flow"; if (!stages.length && !activity.length) { const empty = doc.createElement("p"); empty.className = "execution-flow-empty"; empty.textContent = "El detalle recibido no incluye etapas; no se puede reconstruir el flujo a partir de las métricas de cola."; root.append(empty); return root; } if (stages.length) { const svg = doc.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.className = "execution-graph"; svg.setAttribute("aria-label", `Ejecución observada: ${stages.length} etapa${stages.length === 1 ? "" : "s"}`); root.append(svg); } if (activity.length) { const summary = doc.createElement("p"); summary.textContent = `Resultados observados por IA ${activity.map((entry) => entry.summary?.fact ?? "").join(" ")}`; root.append(summary); } return root; },
    renderJourneyFlow,
    renderCostBreakdown,
    renderCostSummary,
    startProgressPolling({onProgress}) { onProgress(progressSnapshot); return () => {}; },
  };
  const source = await readFile(new URL("../odyssey_web/app.js", import.meta.url), "utf8");
  const testable = source
    .replace(/import \{[\s\S]*?\} from "\.\/client\.js";/, "const {ProductRequestError, createConversationId, createSubmission, findRecoverableSubmission, validateProductResponse, requestProductResult, requestConversation, renderProductResultWithContinuity} = globalThis.__odysseyTestClient;")
    .replace('import {appendBodySegments, appendFactPresentation, openFactReferenceEditor, createReferenceChip, createHefestoThread, isHefestoThread, mountNotes, typeIcon} from "./notes.js";', "const {appendBodySegments, appendFactPresentation, openFactReferenceEditor, createReferenceChip, mountNotes, typeIcon} = globalThis.__odysseyTestNotes; const {createHefestoThread, isHefestoThread} = globalThis.__odysseyTestHefesto;")
    .replace('import {createReviewCard, isReviewThread, reviewTitle} from "./notes.js";', "const {createReviewCard, isReviewThread, reviewTitle} = globalThis.__odysseyTestReview;")
    .replace('import {createFollowUpBadge, createFollowUpControl} from "./notes.js";', "const {createFollowUpBadge, createFollowUpControl} = globalThis.__odysseyTestFollowUp;")
    .replace('import {agentOfThread, closeOlimpoSheet, createAgentThread, createJourneyHero, createPersonalAvatar, ensurePersonalAgents, isAgentThread, openGaiaDraft, personalAgentMention, personalSpeaker, personalTurnExtras, renderOlimpo, suggestPersonalAgents} from "./notes.js";', "const {agentOfThread, closeOlimpoSheet, createAgentThread, createJourneyHero, createPersonalAvatar, ensurePersonalAgents, isAgentThread, openGaiaDraft, personalAgentMention, personalSpeaker, personalTurnExtras, renderOlimpo, suggestPersonalAgents} = globalThis.__odysseyTestOlimpo;")
    .replace('import {requestNotes} from "./notes-client.js";', "const {requestNotes} = globalThis.__odysseyTestNotes;")
    .replace('import {createProcessingIndicator, renderCostBreakdown, renderCostSummary, renderJourneyFlow, startProgressPolling} from "./progress.js";', "const {createProcessingIndicator, renderCostBreakdown, renderCostSummary, renderJourneyFlow, startProgressPolling} = globalThis.__odysseyTestProgress;")
    .replace('import {mountCalendar} from "./calendar.js";', "const {mountCalendar} = globalThis.__odysseyTestCalendar;")
    .replace('import {createPushControl, createReminderPanel, mountReminderNotifier, reminderPropertyValue, requestReminders} from "./reminders.js";', "const {createPushControl, createReminderPanel, mountReminderNotifier, reminderPropertyValue, requestReminders} = globalThis.__odysseyTestReminders ?? {createPushControl: () => null, createReminderPanel: () => null, mountReminderNotifier: () => ({check: async () => {}}), reminderPropertyValue: () => null, requestReminders: async () => ({})};")
    .replace('import {mountInsights} from "./insights.js";', "const {mountInsights} = globalThis.__odysseyTestInsights;")
    .replace('import {renderInsightsChart} from "./insights-chart.js";', "const {renderInsightsChart} = globalThis.__odysseyTestInsightsChart;")
    .replace('import {renderAthenaDemos} from "./insights-chart.js";', "const {renderAthenaDemos} = globalThis.__odysseyTestAthenaDemos;")
    .replace('import {configurePhotoSources, messagePhotos, photoComposer, renderRichBlock, renderThreadText, saveToNoteButton, uploadPayload} from "./rich-content.js";', "const {configurePhotoSources, messagePhotos, photoComposer, renderRichBlock, renderThreadText, saveToNoteButton, uploadPayload} = globalThis.__odysseyTestRichContent;")
    .replace('import {mountInsights} from "./insights.js";', "const {mountInsights} = globalThis.__odysseyTestInsights;")
    .replace('import {createIcon} from "./icons.js";', "const {createIcon} = globalThis.__odysseyTestIcons;")
    .replace('import {createSpeakerAvatarFor, medalUrl, parseAgentMention, speakerIdentity, suggestAgents} from "./speaker-identities.js";', "const {createSpeakerAvatarFor, medalUrl, parseAgentMention, speakerIdentity, suggestAgents} = globalThis.__odysseyTestSpeakerIdentities;")
    .replace('import {mountPreferences} from "./preferences.js";', "const {mountPreferences} = globalThis.__odysseyTestPreferences;")
    .replace('import {uiPropertyLabel, uiText as t} from "./ui-text.js";', "const {uiPropertyLabel, uiText: t} = globalThis.__odysseyTestUiText;")
    .replace("void (async () => {", "globalThis.__odysseyAppReady = (async () => {");
  const fixtureSource = `${testable}\n// fixture ${fixtureNumber += 1}`;
  await import(`data:text/javascript;base64,${Buffer.from(fixtureSource).toString("base64")}`);
  await globalThis.__odysseyAppReady;
  return {document, elements, persisted, conversationOperations, progressRequests, createdThreads, insightsCalls, turnsByConversation, storedTheme, renderedWithoutRecovery: () => renderedWithoutRecovery};
}

async function flush() {
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
}

async function openConversation(page, conversationId = "main") {
  if (page.elements.conversationFilter) { page.elements.conversationFilter.value = "all"; page.elements.conversationFilter.emit("change"); }
  const card = page.elements.feed.children.find((item) => item.dataset.conversationId === conversationId);
  assert.ok(card, `feed card for ${conversationId} exists`);
  card.querySelector(".feed-open").click();
  await flush();
}

test("new actor gets one durable localized Atenea welcome with no user turn or product call", async () => {
  let productCalls = 0;
  const page = await mountApp({
    turns: [], conversations: [],
    requestProductResult: async () => { productCalls += 1; throw new Error("welcome must not call product runtime"); },
  });
  assert.deepEqual(page.createdThreads, []);
  assert.equal(page.elements.conversation.children.length, 0, "welcome does not open over Hades");
  const welcome = page.elements.feed.children.find(item => item.dataset.conversationId === "athena-welcome-v1");
  assert.ok(welcome, "welcome remains available in the thread list");
  assert.equal(page.persisted.filter((item) => item.operation === "turn").length, 0);
  assert.equal(productCalls, 0);
  const reloaded = await mountApp({
    turns: [], conversations: [{conversation_id: "athena-welcome-v1"}],
    turnsByConversation: page.turnsByConversation,
  });
  assert.deepEqual(reloaded.createdThreads, []);
  await openConversation(reloaded, "athena-welcome-v1");
  // Five welcome messages plus the journey image above the first one (22/12/2026).
  assert.equal(reloaded.elements.conversation.children.length, 6);
  assert.equal(reloaded.elements.conversation.children[0].className, "odyssey-journey-hero");
  assert.ok(reloaded.elements.conversation.querySelector(".welcome-demo"));
  assert.equal(reloaded.elements.conversation.querySelectorAll(".welcome-surface-card").length, 4);
  assert.equal(reloaded.elements.conversation.querySelectorAll(".welcome-demo-note").length, 3);
  assert.match(reloaded.elements.conversation.textContent, /Today.*I had lunch with Carlos/s);
  assert.match(reloaded.elements.conversation.textContent, /She is Carlos’s daughter.*She starts university in September/s);
  assert.match(reloaded.elements.conversation.textContent, /Linked from Lucía/);
  assert.equal(reloaded.elements.form.hidden, false, "welcome is conversational");
});

test("new chat opens the composer without persisting an empty conversation", async () => {
  const page = await mountApp({turns: [], conversations: []});
  page.elements.newRequest.click();
  await flush();
  assert.equal(page.elements.form.hidden, false);
  assert.deepEqual(page.createdThreads, []);
});

test("feed archive asks for confirmation and removes only the feed entry through the server operation", async () => {
  const page = await mountApp({
    turns: [],
    conversations: [{conversation_id: "thread-archive", initial_message: "A preserved request", status: "completed", response_count: 1}],
  });
  page.elements.conversationFilter.value = "all"; page.elements.conversationFilter.emit("change");
  const card = page.elements.feed.children.find((item) => item.dataset.conversationId === "thread-archive");
  const archive = card.querySelector(".feed-archive");
  assert.ok(archive);
  assert.equal(archive.disabled, false);
  archive.click();
  assert.equal(page.elements.archiveDialog.open, true);
  assert.match(page.elements.archiveMessage.textContent, /historial y sus datos se conservarán/i);
  assert.equal(page.persisted.length, 0, "opening the confirmation does not write anything");
  page.elements.archiveConfirm.click();
  await flush();
  assert.deepEqual(page.persisted, [{operation: "archive", conversation_id: "thread-archive"}]);
  assert.equal(page.elements.feed.children.some((item) => item.dataset.conversationId === "thread-archive"), false);
  assert.equal(page.elements.archiveDialog.open, false);
});

test("reload offers same-ID recovery only after runtime confirms its durable result", async () => {
  let resolveResult;
  let requests = 0;
  const page = await mountApp({
    turns: [{request_id: "web-recover", role: "user", text: "Guarda este recuerdo"}],
    progressSnapshot: {complete: true, terminal_status: "completed", observed_stages: [{name: "planner", outcome: "completed", provider_calls: [{name: "hermes", outcome: "completed"}]}], observed_activity: [{name: "hermes", outcome: "completed", summary: {references: [{mention: "Ada", cardinality: "single"}]}}]},
    requestProductResult: () => {
      requests += 1;
      return new Promise((resolve) => { resolveResult = resolve; });
    },
  });
  await openConversation(page);

  const userTurn = page.elements.conversation.children[0];
  const journey = userTurn.querySelector(".message-journey");
  assert.ok(journey, "retained progress is shown before recovering the response");
  assert.match(journey.textContent, /Hermes/);
  assert.match(journey.textContent, /hitos conservados/);
  assert.equal(journey.dataset?.loaded, undefined);
  const recovery = userTurn.querySelector(".recovery-control");
  const action = recovery.querySelector(".recovery-action");
  assert.equal(recovery.parentNode, userTurn);
  assert.equal(action.textContent, "Recuperar respuesta");
  assert.ok(action.querySelector("svg"));
  assert.equal(action.getAttribute("aria-label"), "Recuperar respuesta");
  assert.equal(action.title, "Recuperar respuesta");
  assert.equal(requests, 0);
  action.click();
  await flush();
  assert.equal(action.querySelector(".recovery-label").textContent, "Recuperando el resultado");
  assert.equal(action.getAttribute("aria-label"), "Recuperando el resultado");
  assert.equal(action.disabled, true);

  resolveResult({request_id: "web-recover", status: "completed", kind: "acknowledgement", message: "Guardado."});
  await flush();

  assert.equal(page.renderedWithoutRecovery(), true);
  assert.equal(page.elements.conversation.querySelector(".recovery-control"), null);
  assert.equal(userTurn.querySelector(".recovery-control"), null);
  assert.deepEqual(page.elements.conversation.children.map((node) => node.className), [
    "message message-user",
    "message message-odyssey",
  ]);
  assert.equal(page.elements.conversation.children[1].textContent.includes("Guardado."), true);
  assert.equal(page.persisted.length, 1);
  assert.equal(page.persisted[0].request_id, "web-recover");
});

test("an unmatched user turn still active in the runtime has no recovery control", async () => {
  const page = await mountApp({
    turns: [{request_id: "web-still-active", role: "user", text: "Guarda este recuerdo"}],
    progressSnapshot: {request_id: "web-still-active", complete: false, available: true, stage: "action.write.started", progress: 84},
  });
  await openConversation(page);
  assert.equal(page.progressRequests.length, 1);
  assert.equal(page.elements.conversation.querySelector(".recovery-control"), null);
});

test("the shell starts on Hades with five icon destinations (Forja, then Olimpo last) and thread controls in the drawer", async () => {
  const index = await readFile(new URL("../odyssey_web/index.html", import.meta.url), "utf8");
  const styles = await readFile(new URL("../odyssey_web/styles.css", import.meta.url), "utf8");
  assert.match(index, /<meta name="color-scheme" content="dark light">/);
  assert.match(index, /id="notes-tab"/);
  assert.match(index, /id="calendar-tab"/);
  assert.match(index, /id="insights-tab"/);
  assert.doesNotMatch(index, /id="chat-tab"|id="maps-tab"/);
  assert.match(index, /id="olimpo-tab"/);
  assert.match(index, /id="insights-tab"[^]*id="forge-tab"[^]*id="olimpo-tab"/);
  assert.equal((index.match(/class="app-nav-button"/g) ?? []).length, 5);
  // Type management moved to the Forge section: Hades keeps only note navigation controls.
  assert.doesNotMatch(index, /id="notes-create-type"|id="notes-schema-info"/);
  assert.match(index, /id="conversation-search"/);
  assert.match(index, /id="conversation-filter"/);
  assert.match(index, /id="new-chat"/);
  assert.match(index, /id="navigation-drawer"/);
  assert.match(index, /id="preferences-open"/);
  assert.match(index, /id="language-options"/);
  assert.match(index, /id="language-onboarding"/);
  assert.match(index, /id="calendar-view-select"/);
  assert.match(styles, /color-scheme: dark/);
  assert.match(styles, /:root\[data-theme="light"\]/);

  const page = await mountApp({turns: []});
  assert.equal(page.document.documentElement.dataset.activeView, "notes");
  assert.equal(page.elements.notes.hidden, false);
  assert.equal(page.elements.activeRealmTitle.textContent, "Hades");
  assert.equal(page.elements.notesTab.children[0].tagName, "svg");
  assert.equal(page.elements.calendarTab.children[0].tagName, "svg");
  assert.equal(page.elements.insightsTab.children[0].tagName, "svg");
  page.elements.insightsTab.click();
  assert.equal(page.elements.insights.hidden, false);
  assert.equal(page.elements.forgeTab.children[0].tagName, "svg");
  page.elements.forgeTab.click();
  assert.equal(page.document.documentElement.dataset.activeView, "forge");
  assert.equal(page.elements.forge.hidden, false);
  assert.equal(page.elements.notes.hidden, true);
  assert.equal(page.elements.forgeTab.getAttribute("aria-current"), "page");
  assert.equal(page.elements.activeRealmTitle.textContent, "Forja de Hefesto");
});

test("feed renders persisted status and response count, then opens the selected thread", async () => {
  const page = await mountApp({
    turns: [{request_id: "feed-1", role: "user", text: "Primer recuerdo"}],
    conversations: [{conversation_id: "main", initial_message: "Primer recuerdo", created_at: "2026-12-05T10:00:00Z", status: "completed", summary: "Guardado en una nota", response_count: 1}],
  });
  await openConversation(page);
  const card = page.elements.feed.children[0];
  assert.equal(card.className.includes("feed-completed"), true);
  assert.equal(card.textContent.includes("Completada"), true);
  assert.equal(card.textContent.includes("1 respuesta"), true);
  card.querySelector(".feed-open").click();
  await flush();
  assert.equal(page.elements.conversation.children[0].textContent.includes("Primer recuerdo"), true);
});

test("feed keeps the most recently active conversation first with stable ordering", async () => {
  const page = await mountApp({turns: [], conversations: [
    {conversation_id: "newer", initial_message: "Más reciente", created_at: "2026-12-09T10:00:00Z"},
    {conversation_id: "older", initial_message: "Más antigua", created_at: "2026-12-01T10:00:00Z"},
  ]});
  page.elements.conversationFilter.value = "all"; page.elements.conversationFilter.emit("change");
  assert.deepEqual(page.elements.feed.children.map((card) => card.dataset.conversationId), ["newer", "older"]);
});

test("persisted preparing, prepared, and executing states stay busy without the old donut", async () => {
  const page = await mountApp({
    turns: [],
    conversations: ["preparing", "prepared", "executing"].map((status, index) => ({
      conversation_id: `thread-${status}`, initial_message: `Request ${status}`,
      status, created_at: `2026-12-0${index + 1}T10:00:00Z`, response_count: 0,
    })),
  });
  for (const card of page.elements.feed.children.filter((item) => item.dataset.conversationId !== "existing-thread")) {
    assert.equal(card.querySelector(".feed-donut"), null);
    assert.equal(card.getAttribute("aria-busy"), "true");
    assert.equal(card.dataset.technicalState, "pending");
  }
});

test("technical details retain provider attempts without the redundant graph", async () => {
  const request_detail = {request_id: "req-graph", estimated_cost: {status: "unavailable", pricing_basis: "2026-12-05"}, operational: {total_duration_ms: 20, stages: [{
    name: "planner", outcome: "completed", duration_ms: 20, estimated_cost_usd: null,
    provider_calls: [
      {name: "planner", outcome: "failed", duration_ms: 5, model: "model-a", provider_calls: []},
      {name: "planner", outcome: "completed", duration_ms: 7, model: "model-a", provider_calls: []},
    ],
  }]}};
  const page = await mountApp({turns: [{request_id: "req-graph", role: "assistant", text: "Hecho.", request_detail}], conversations: [{conversation_id: "main", initial_message: "Consulta", request_detail}]});
  assert.equal(page.elements.feed.children[0].querySelector(".feed-detail"), null);
  await openConversation(page);
  page.elements.conversation.children[0].querySelector(".detail-button").click();
  assert.match(page.elements.conversation.children[0].querySelector(".observed-milestone").textContent, /1 etapa observada/);
  assert.equal(page.elements.detailContent.querySelector(".execution-graph"), null);
  assert.equal(page.elements.detailContent.querySelector(".execution-flow"), null);
  assert.equal(page.elements.detailContent.querySelector(".detail-stage").textContent.includes("model-a"), true);
  assert.equal(page.elements.detailContent.textContent.includes("No disponible"), true);
  // The cost is visible beside the journey title without opening anything; unknown, never zero.
  assert.equal(page.elements.conversation.children[0].querySelector(".journey-cost").textContent, "coste desconocido");
});

test("production feed keeps details private and the technical state as text", async () => {
  const page = await mountApp({environment: "PROD", turns: [], conversations: [{conversation_id: "public", initial_message: "Consulta", status: "executing", request_detail: {
    request_id: "req-public", operational: {stages: [{name: "planner.preparation", provider_calls: [{name: "hermes"}]}]},
  }}]});
  const card = page.elements.feed.children[0];
  assert.equal(card.querySelector(".feed-donut"), null);
  assert.equal(card.dataset.technicalState, "pending");
  assert.equal(card.querySelector(".feed-detail"), null);
  assert.equal(card.querySelector(".feed-notes"), null);
  assert.equal(card.querySelector(".observed-milestone"), null);
});

test("request details retain observed queue wait without requiring stages", async () => {
  const detail = {
    request_id: "req-empty", operational: {queue_wait_duration_ms: 12, stages: []},
  };
  const page = await mountApp({turns: [{request_id: "req-empty", role: "assistant", text: "Sin fases disponibles", request_detail: detail}], conversations: [{conversation_id: "empty-stages", initial_message: "Consulta", request_detail: detail}]});
  await openConversation(page, "empty-stages");
  page.elements.conversation.children[0].querySelector(".detail-button").click();
  assert.equal(page.elements.detailContent.querySelector(".execution-graph"), null);
  assert.match(page.elements.detailContent.textContent, /12 ms/);
});

test("opening technical details does not reload the journey or duplicate its graph", async () => {
  const detail = {request_id: "req-detail", operational: {stages: []}};
  const page = await mountApp({turnsByConversation: {"thread-detail": [{request_id: "req-detail", role: "assistant", text: "Resultado", request_detail: detail}]}, turns: [], conversations: [{conversation_id: "thread-detail", initial_message: "Consulta", request_detail: detail}], progressSnapshot: {observed_activity: [
    {name: "nova_facts", outcome: "completed", summary: {fact: "Ada joined the studio."}},
  ]}});
  await openConversation(page, "thread-detail");
  page.elements.conversation.children[0].querySelector(".detail-button").click();
  await flush();
  assert.deepEqual(page.progressRequests, []);
  assert.equal(page.elements.detailContent.querySelector(".execution-flow"), null);
  assert.doesNotMatch(page.elements.detailContent.textContent, /Ada joined the studio/);
});

test("Journey is folded in persisted threads and expands from structured actor-scoped receipts", async () => {
  const detail = {request_id: "req-journey", operational: {stages: [{name: "write", outcome: "completed", provider_calls: [
    {name: "hermes", outcome: "completed", model: "private-model-name"},
  ]}], activity: [{name: "luna", outcome: "completed", summary: {references: [{mention: "Ada", cardinality: "single"}]}}]}};
  const page = await mountApp({
    turnsByConversation: {"thread-journey": [{request_id: "req-journey", role: "assistant", text: "Guardado", status: "completed", request_detail: detail, note_result_snapshot: {kind: "affected_notes", total: 2}}]},
    turns: [],
    conversations: [{conversation_id: "thread-journey", initial_message: "Consulta", request_detail: detail}],
    progressSnapshot: {request_id: "req-journey", observed_activity: [
      {name: "nova_facts", outcome: "completed", summary: {fact: "La hermana estudia en el conservatorio."}},
    ]},
  });
  await openConversation(page, "thread-journey");
  const message = page.elements.conversation.children[0];
  const journey = message.querySelector(".message-journey");
  assert.ok(journey);
  assert.equal(Boolean(journey.open), false);
  assert.match(journey.textContent, /El viaje de tu mensaje/);
  journey.open = true;
  journey.emit("toggle");
  await flush();
  assert.deepEqual(page.progressRequests, [{request_id: "req-journey"}]);
  assert.match(journey.textContent, /Hermes/);
  assert.match(journey.textContent, /Nova/);
  assert.match(journey.textContent, /La hermana estudia en el conservatorio/);
  assert.match(journey.textContent, /Hades · 2 notas actualizadas/);
  assert.doesNotMatch(journey.textContent, /private-model-name|nova_facts|provider_calls/);
  assert.ok(journey.querySelector("svg"));
  page.document.documentElement.lang = "fr";
  page.document.dispatchEvent({type: "odyssey:interface-language-change"});
  assert.match(journey.textContent, /Le parcours de votre message/);
  assert.match(journey.textContent, /La hermana estudia en el conservatorio/);
});

test("Journey fold preference survives a thread reload", async () => {
  const browserStorage = new Map();
  const turn = {request_id: "folded-request", role: "assistant", text: "Respuesta", status: "completed", request_detail: {request_id: "folded-request", operational: {activity: [{name: "apolo", outcome: "completed", summary: {answer: "Respuesta"}}]}}};
  const options = {turns: [], conversations: [{conversation_id: "thread-folded"}], turnsByConversation: {"thread-folded": [turn]}, browserStorage};
  const first = await mountApp(options);
  await openConversation(first, "thread-folded");
  const journey = first.elements.conversation.querySelector(".message-journey");
  journey.querySelector("summary").click();
  journey.open = true;
  journey.emit("toggle");
  assert.equal(browserStorage.get("odyssey.journey.open.folded-request"), "true");
  const reloaded = await mountApp(options);
  await openConversation(reloaded, "thread-folded");
  assert.equal(reloaded.elements.conversation.querySelector(".message-journey").open, true);
});

test("Journey keeps one live bubble and preserves its open state after the product result", async () => {
  let resolveResult;
  const liveEvidence = {request_id: "live-journey", sequence: 1, observed_stages: [{name: "planner", outcome: "completed", provider_calls: [
    {name: "hermes", outcome: "completed", model: "private-model-name"},
  ]}], observed_activity: [{name: "hermes", outcome: "observed", summary: {references: [{mention: "Ada", cardinality: "single"}]}}]};
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "existing-thread"}],
    createSubmission: (request) => ({request, requestId: "live-journey", conversationId: "thread-live-journey"}),
    requestProductResult: () => new Promise((resolve) => { resolveResult = resolve; }),
    progressSnapshot: liveEvidence,
  });
  page.elements.input.value = "Ada es mi amiga";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  await openConversation(page, "thread-live-journey");
  const loading = page.elements.conversation.querySelector(".message-loading");
  const journey = loading.querySelector(".message-journey");
  assert.ok(journey);
  assert.equal(journey.open, true);
  assert.match(journey.textContent, /Hermes/);
  assert.match(journey.textContent, /Ada · individual/);
  assert.doesNotMatch(journey.textContent, /private-model-name/);
  assert.ok(journey.querySelector(".live-progress"));
  assert.equal(loading.children.some((child) => child.className === "live-progress"), false);
  resolveResult({request_id: "live-journey", status: "completed", kind: "acknowledgement", message: "Hecho."});
  await flush();
  const finalMessage = page.elements.conversation.children.find((message) => message.className.includes("message-odyssey") && !message.className.includes("message-loading"));
  assert.ok(finalMessage);
  assert.equal(finalMessage, loading);
  assert.equal(Boolean(finalMessage.querySelector(".message-journey").open), true);
  assert.equal(finalMessage.querySelector(".message-journey").querySelector(".message-journey"), null);
});

test("mixed WRITE and SUPPORT keeps the saved result and Atenea voice in live delivery and reload", async () => {
  const snapshot = {version: 2, kind: "affected_notes", executed_at: "2026-12-14T10:00:00Z", note_ids: ["alex"], total: 1, truncated: false};
  const presentations = [
    {unit_id: "write", text: "Core: el dato quedó guardado.", feedback_report: undefined},
    {unit_id: "support", text: "En Notes, abre el detalle para revisar los datos entrantes.", speaker_id: "athena_guide", forge_proposal: {scope: {kind: "create_property", type_id: "person"}}},
  ];
  const forgeCalls = [];
  let resolveResult;
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "existing-thread"}],
    createSubmission: request => ({request, requestId: "write-support", conversationId: "thread-write-support"}),
    requestProductResult: () => new Promise(resolve => {resolveResult = resolve;}),
    notesController: {openForgeFromGuide: async scope => forgeCalls.push(scope)},
  });
  page.elements.input.value = "Guardar y explicar";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  await openConversation(page, "thread-write-support");
  resolveResult({request_id: "write-support", status: "completed", kind: "acknowledgement",
    message: presentations.map(item => item.text).join("\\n\\n"), presentations, note_result_snapshot: snapshot});
  await flush();
  const live = page.elements.conversation.children.filter(node => node.className.includes("message-odyssey"));
  assert.deepEqual(live.map(node => node.querySelector(".message-text").textContent), presentations.map(item => item.text));
  assert.equal(live[0].querySelector(".message-text").textContent, "Core: el dato quedó guardado.");
  assert.equal(live[1].dataset.speakerId, "athena_guide");
  assert.equal(live[1].querySelector(".speaker-name").textContent, "Athena");
  assert.ok(live[1].querySelector(".athena-forge-action"));
  assert.equal(live[0].querySelector(".athena-forge-action"), null);
  assert.deepEqual(forgeCalls, []);
  live[1].querySelector(".athena-forge-action").click();
  await flush();
  assert.deepEqual(forgeCalls, [{kind: "create_property", type_id: "person"}]);
  assert.equal(page.document.documentElement.dataset.activeView, "forge");
  page.document.dispatchEvent(new CustomEvent("odyssey:forge-return-to-chat"));
  assert.equal(page.document.documentElement.dataset.activeView, "chat");
  assert.ok(live[0].querySelector(".note-set-button"));
  assert.equal(page.persisted.find(turn => turn.role === "assistant").presentations.length, 2);

  const reloaded = await mountApp({
    turns: [], conversations: [{conversation_id: "thread-write-support"}],
    turnsByConversation: {"thread-write-support": [
      {request_id: "write-support", role: "user", text: "Guardar y explicar"},
      {request_id: "write-support", role: "assistant", text: presentations.map(item => item.text).join("\\n\\n"),
        status: "completed", kind: "acknowledgement", presentations, note_result_snapshot: snapshot},
    ]},
    notesController: {openForgeFromGuide: async scope => forgeCalls.push(scope)},
  });
  await openConversation(reloaded, "thread-write-support");
  const restored = reloaded.elements.conversation.children.filter(node => node.className.includes("message-odyssey"));
  assert.deepEqual(restored.map(node => node.querySelector(".message-text").textContent), presentations.map(item => item.text));
  assert.equal(restored[1].dataset.speakerId, "athena_guide");
  assert.ok(restored[1].querySelector(".athena-forge-action"));
  assert.ok(restored[0].querySelector(".note-set-button"));
});

test("thread visualizations reuse the chart renderer and restore observed provenance", async () => {
  const visualization = {
    state: "ready",
    chart: {type: "kpi", title: "Observed notes", x_column: null, value_column: "value", series_column: null,
      x_label: "", value_label: "Notes", unit: ""},
    columns: ["value"], rows: [[7]], origin: "Atlas READ / Insights read-only query",
    scope: "current workspace index", workspace: "workspace-fixture", observed_at: "2026-12-14T12:00:00+01:00",
    explanation: "Seven notes were observed in the workspace index.",
  };
  const assistant = {request_id: "chart-request", role: "assistant", text: "Seven notes were found.", status: "completed",
    presentations: [{unit_id: "read", speaker_id: "atlas", text: "Seven notes were found."},
      {unit_id: "read", speaker_id: "iris", text: visualization.explanation, visualization}]};
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "thread-chart"}],
    turnsByConversation: {"thread-chart": [
      {request_id: "chart-request", role: "user", text: "Show the count."}, assistant,
    ]},
  });
  await openConversation(page, "thread-chart");
  const irisMessage = page.elements.conversation.children.find(node => node.dataset.speakerId === "iris");
  assert.ok(irisMessage);
  assert.equal(irisMessage.querySelector(".thread-visualization").querySelector("svg").getAttribute("role"), "img");
  assert.match(irisMessage.textContent, /Atlas READ \/ Insights read-only query/);
  assert.match(irisMessage.textContent, /current workspace index/);
  assert.match(irisMessage.textContent, /2026-12-14T12:00:00\+01:00/);
  assert.equal(irisMessage.querySelector(".thread-visualization").querySelector("svg").children.find(node => node.getAttribute("class") === "insight-kpi-value").textContent, "7");

  const failed = await mountApp({
    turns: [], conversations: [{conversation_id: "thread-chart-failure"}],
    turnsByConversation: {"thread-chart-failure": [
      {request_id: "chart-failure", role: "user", text: "Show it."},
      {request_id: "chart-failure", role: "assistant", text: "Read answer kept.", status: "completed",
        presentations: [{unit_id: "read", speaker_id: "atlas", text: "Read answer kept."},
          {unit_id: "read", text: "Visualization unavailable.", visualization: {state: "unavailable"}}]},
    ]},
  });
  await openConversation(failed, "thread-chart-failure");
  const unavailableMessage = failed.elements.conversation.children.find(node => node.querySelector(".message-text")?.textContent.includes("visualización completa"));
  assert.ok(unavailableMessage);
  assert.match(unavailableMessage.querySelector(".message-text").textContent, /respuesta de lectura se conserva/i);
  assert.equal(unavailableMessage.querySelector(".thread-visualization"), null);
});

test("Iris map markers use observed coordinates and open their source note", async () => {
  const visualization = {
    state: "ready",
    chart: {type: "map", title: "Locations", x_column: "longitude", value_column: "latitude", series_column: null,
      x_label: "", value_label: "", unit: "", latitude_column: "latitude", longitude_column: "longitude",
      note_id_column: "note_id", label_column: "label"},
    columns: ["note_id", "label", "latitude", "longitude"],
    rows: [["balma-id", "Balma", 43.611, 1.499], ["lyon-id", "Lyon", 45.764, 4.835]],
    omitted_rows: 1,
    origin: "Atlas READ evidence", scope: "rows materialized by this READ", observed_at: "2026-12-15T12:00:00Z",
  };
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "thread-map"}],
    turnsByConversation: {"thread-map": [
      {request_id: "map-request", role: "user", text: "Show the locations on a map."},
      {request_id: "map-request", role: "assistant", text: "Locations found.", status: "completed",
        presentations: [{unit_id: "read", speaker_id: "atlas", text: "Locations found."},
          {unit_id: "read", speaker_id: "iris", text: "Approximate locations.", visualization}]},
    ]},
  });
  await openConversation(page, "thread-map");
  const irisMessage = page.elements.conversation.children.find(node => node.dataset.speakerId === "iris");
  const markers = irisMessage.querySelectorAll("a");
  assert.equal(markers.length, 2);
  assert.match(irisMessage.textContent, /Approximate coordinates/);
  assert.match(irisMessage.textContent, /Rows omitted: 1/);
  assert.equal(markers[0].getAttribute("aria-label"), "Balma · 43.611, 1.499");
  assert.match(irisMessage.textContent, /Atlas READ evidence/);
  markers[0].click();
  assert.equal(page.document.events.find(event => event.type === "odyssey:open-note")?.detail.note_id, "balma-id");
  assert.equal(page.document.documentElement.dataset.activeView, "notes");
});

test("Journey falls back to structured activity stored with the assistant turn", async () => {
  const detail = {request_id: "saved-journey", operational: {stages: [], activity: [
    {name: "apolo", outcome: "completed", summary: {answer: "Necesito saber qué fecha quieres decir."}},
  ]}};
  const page = await mountApp({
    turnsByConversation: {"thread-saved-journey": [{request_id: "saved-journey", role: "assistant", text: "Necesito una precisión.", status: "clarification", request_detail: detail}]},
    turns: [],
    conversations: [{conversation_id: "thread-saved-journey", initial_message: "¿Cuándo fue?", request_detail: detail}],
  });
  await openConversation(page, "thread-saved-journey");
  const journey = page.elements.conversation.children[0].querySelector(".message-journey");
  journey.open = true;
  journey.emit("toggle");
  await flush();
  assert.match(journey.textContent, /Apolo/);
  assert.match(journey.textContent, /Necesito saber qué fecha quieres decir/);
  assert.ok(journey.querySelector(".journey-terminal-clarification"));
});

test("thread keeps the group's original wording and exposes only observed members in an expandable bubble", async () => {
  let resolveResult;
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "thread-group"}],
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "group-write", conversationId}),
    requestProductResult: () => new Promise((resolve) => { resolveResult = resolve; }),
  });
  page.elements.input.value = "Ari vino con mis amigos";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  await openConversation(page, "thread-created-1");
  resolveResult({request_id: "group-write", status: "completed", kind: "acknowledgement", message: "Guardado.",
      note_result_snapshot: {version: 3, kind: "affected_notes", executed_at: "2026-12-11T10:00:00Z", note_ids: ["person-ari"], total: 1, truncated: false,
        notes: [{note_id: "person-ari", name: "Ari", type: "person", facts: ["Ari vino con mis amigos."]}]},
      collection_members: [
        {value: "Ari", kind: "identity", source_note_id: "source", stable_note_id: "ari"},
        {value: "mis amigos", kind: "identity", source_note_id: "source", stable_note_id: null},
        {value: "los viernes", kind: "literal", source_note_id: "source", stable_note_id: null},
      ]});
  await flush();
  const result = page.elements.conversation.children.find((message) => message.className.includes("message-odyssey"));
  assert.equal(result.querySelector(".message-text").textContent, "Guardado");
  assert.equal(result.querySelector(".message-note-effect-facts").textContent, "Ari vino con mis amigos.");
  const members = result.querySelector(".message-collection-members");
  assert.ok(members);
  assert.equal(members.open, undefined);
  assert.equal(members.querySelector("summary").textContent, "Miembros");
  assert.deepEqual(members.querySelectorAll(".collection-member").map((chip) => chip.textContent), ["Ari", "mis amigos", "los viernes"]);
  const pendingGroup = members.querySelectorAll(".collection-member")[1];
  assert.match(pendingGroup.className, /is-pending/);
  assert.match(pendingGroup.className, /collection-member/);
  assert.equal(result.querySelector(".message-note-effect-facts").textContent.includes("("), false);
});

test("cancelled no-effect request edits into a new thread only after explicit submit", async () => {
  const originalTurn = {
    request_id: "cancelled-original", role: "user", text: "Texto original que no se modifica",
    saved_result: {
      request_id: "cancelled-original", status: "cancelled", kind: "cancelled",
      product_reason: "CANCELLED_NO_EFFECTS", message: "Cancelada sin efectos.",
      affected_stable_note_ids: [], actions: [],
    },
  };
  const submissions = [];
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "cancelled-thread"}],
    turnsByConversation: {"cancelled-thread": [
      originalTurn,
      {request_id: "cancelled-original", role: "assistant", text: "Cancelada sin efectos.", status: "cancelled"},
    ]},
    createSubmission: (request, _crypto, conversationId) => {
      const submission = {request, requestId: `resend-${submissions.length + 1}`, conversationId};
      submissions.push(submission);
      return submission;
    },
    requestProductResult: () => new Promise(() => {}),
  });
  await openConversation(page, "cancelled-thread");
  const edit = page.elements.conversation.querySelector(".cancelled-edit-resend");
  assert.ok(edit);
  assert.equal(page.elements.conversation.querySelectorAll(".cancelled-edit-resend").length, 1);
  edit.click();
  assert.equal(page.elements.input.value, originalTurn.text);
  assert.equal(submissions.length, 0, "opening the editor does not send automatically");
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  assert.equal(submissions.length, 1);
  assert.equal(submissions[0].request, originalTurn.text);
  assert.notEqual(submissions[0].requestId, originalTurn.request_id);
  assert.notEqual(submissions[0].conversationId, "cancelled-thread");
  assert.equal(originalTurn.text, "Texto original que no se modifica");
});

test("persisted assistant uses the bounded durable progress projection after reload", async () => {
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "durable-cancel-thread"}],
    turnsByConversation: {"durable-cancel-thread": [
      {request_id: "durable-cancel", role: "user", text: "Durable original"},
      {request_id: "durable-cancel", role: "assistant", text: "Cancelada sin efectos.", status: "cancelled"},
    ]},
    progressSnapshot: {
      available: true, complete: true, terminal_status: "cancelled",
      product_reason: "CANCELLED_NO_EFFECTS", queue_status: "cancelled", thread_mode: "WRITE",
    },
  });
  await openConversation(page, "durable-cancel-thread");
  assert.equal(page.progressRequests.at(-1)?.request_id, "durable-cancel");
  assert.ok(page.elements.conversation.querySelector(".cancelled-edit-resend"));
});

test("partial or uncertain cancellation never offers edit and resend", async () => {
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "partial-thread"}],
    turnsByConversation: {"partial-thread": [
      {request_id: "partial", role: "user", text: "Petición parcial", saved_result: {
        request_id: "partial", status: "partial", kind: "cancelled", product_reason: "CANCELLED_WITH_EFFECTS",
      }},
      {request_id: "partial", role: "assistant", text: "Se conservó un efecto.", status: "partial"},
    ]},
    progressSnapshot: {available: true, complete: true, terminal_status: "cancelled", product_reason: "CANCELLED_WITH_EFFECTS"},
  });
  await openConversation(page, "partial-thread");
  assert.equal(page.elements.conversation.querySelector(".cancelled-edit-resend"), null);
});

test("edit and resend label exists in all four interface languages", () => {
  const labels = ["es", "ca", "fr", "en"].map((lang) =>
    uiText("thread.editResend", {}, {documentElement: {lang}}));
  assert.deepEqual(labels, ["Editar y reenviar", "Edita i torna a enviar", "Modifier et renvoyer", "Edit and resend"]);
});

test("active thread sends a durable cancel control bound to its request and conversation", async () => {
  let resolveResult;
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "existing-thread"}],
    progressSnapshot: {available: true, complete: false, queue_status: "executing", thread_mode: "WRITE"},
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "cancel-ui-request", conversationId}),
    requestProductResult: () => new Promise((resolve) => { resolveResult = resolve; }),
  });
  page.elements.input.value = "Petición sintética";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  const threadId = page.createdThreads[0];
  await openConversation(page, threadId);
  assert.equal(page.elements.cancelRequest.hidden, false);
  page.elements.cancelRequest.click();
  await flush();
  assert.deepEqual(page.persisted.find((item) => item.operation === "cancel"), {
    operation: "cancel", conversation_id: threadId, request_id: "cancel-ui-request",
  });
  assert.equal(page.elements.cancelRequest.disabled, true);
  resolveResult({request_id: "cancel-ui-request", status: "cancelled", kind: "cancelled", product_reason: "CANCELLED_NO_EFFECTS", message: "Cancelada sin efectos.", affected_stable_note_ids: [], actions: []});
  await flush();
});

test("persisting cancellation with product_reason only does not report a continuity warning", async () => {
  let resolveResult;
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "existing-thread"}],
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "cancel-detail-free", conversationId}),
    requestProductResult: () => new Promise((resolve) => { resolveResult = resolve; }),
  });
  page.elements.input.value = "Petición sintética";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  resolveResult({
    request_id: "cancel-detail-free", status: "cancelled", kind: "cancelled",
    product_reason: "CANCELLED_NO_EFFECTS", message: "Cancelada sin efectos.",
    affected_stable_note_ids: [], actions: [],
  });
  await flush();
  const saved = page.persisted.find((item) => item.operation === "turn" && item.role === "assistant");
  assert.deepEqual(saved.request_detail, {product_reason: "CANCELLED_NO_EFFECTS"});
  assert.equal(page.elements.conversation.querySelector(".continuity-warning"), null);
});

test("completed READ thread permits same-thread continuation while legacy unknown stays feed-only", async () => {
  const readPage = await mountApp({
    turns: [], conversations: [{conversation_id: "read-thread"}],
    turnsByConversation: {"read-thread": [
      {request_id: "read-1", role: "user", text: "Pregunta sintética"},
      {request_id: "read-1", role: "assistant", text: "Respuesta sintética", status: "completed"},
    ]},
    progressSnapshot: {available: true, complete: true, terminal_status: "completed", thread_mode: "READ"},
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "read-2", conversationId}),
    requestProductResult: () => new Promise(() => {}),
  });
  await openConversation(readPage, "read-thread");
  assert.equal(readPage.elements.form.hidden, false);
  readPage.elements.input.value = "Otra pregunta";
  readPage.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  assert.deepEqual(readPage.createdThreads, ["read-thread"]);
  assert.equal(readPage.progressRequests.at(-1)?.request_id, "read-1");

  const unknownPage = await mountApp({
    turns: [], conversations: [{conversation_id: "legacy-thread"}],
    turnsByConversation: {"legacy-thread": [
      {request_id: "legacy-1", role: "user", text: "Petición previa"},
      {request_id: "legacy-1", role: "assistant", text: "Respuesta previa", status: "completed"},
    ]},
    progressSnapshot: {available: true, complete: true, terminal_status: "completed", thread_mode: "unknown"},
  });
  await openConversation(unknownPage, "legacy-thread");
  assert.equal(unknownPage.elements.form.hidden, true);
});

test("terminal mode controls the composer even when progress is stale", async () => {
  for (const [mode, staleMode] of [["READ", "unknown"], ["WRITE", "READ"], ["mixed", "READ"]]) {
    let resolveResult;
    const requestId = `fast-${mode}`;
    const page = await mountApp({
      turns: [], conversations: [{conversation_id: "existing-thread"}],
      progressSnapshot: {available: true, complete: false, queue_status: "preparing", thread_mode: staleMode},
      createSubmission: (request, _crypto, conversationId) => ({request, requestId, conversationId}),
      requestProductResult: () => new Promise(resolve => {resolveResult = resolve;}),
    });
    page.elements.input.value = "Consulta sintética";
    page.elements.form.emit("submit", {preventDefault() {}});
    await flush();
    await openConversation(page, page.createdThreads[0]);
    resolveResult(validateProductResponse({request_id: requestId, status: "completed", kind: "answer", message: "Respuesta sintética", thread_mode: mode}));
    await flush();
    assert.equal(page.elements.form.hidden, mode !== "READ", `${mode} terminal result controls the composer without reopening`);
  }
});

test("Apolo clarification continues in the same thread; WRITE and mixed threads hide composer", async () => {
  const clarificationPage = await mountApp({
    turns: [], conversations: [{conversation_id: "clarify-thread"}],
    turnsByConversation: {"clarify-thread": [
      {request_id: "clarify-1", role: "user", text: "Petición por aclarar"},
      {request_id: "clarify-1", role: "assistant", text: "¿Cuál?", status: "needs_attention"},
    ]},
    progressSnapshot: {available: true, complete: true, terminal_status: "clarification", thread_mode: "WRITE"},
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "clarify-2", conversationId}),
    requestProductResult: () => new Promise(() => {}),
  });
  await openConversation(clarificationPage, "clarify-thread");
  assert.equal(clarificationPage.elements.form.hidden, false);
  clarificationPage.elements.input.value = "Respuesta editada";
  clarificationPage.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  assert.deepEqual(clarificationPage.createdThreads, ["clarify-thread"]);

  for (const mode of ["WRITE", "mixed"]) {
    const page = await mountApp({
      turns: [], conversations: [{conversation_id: `${mode}-thread`}],
      turnsByConversation: {[`${mode}-thread`]: [
        {request_id: `${mode}-1`, role: "user", text: "Solicitud previa"},
        {request_id: `${mode}-1`, role: "assistant", text: "Hecho", status: "completed"},
      ]},
      progressSnapshot: {available: true, complete: true, terminal_status: "completed", thread_mode: mode},
    });
    await openConversation(page, `${mode}-thread`);
    assert.equal(page.elements.form.hidden, true, `${mode} thread does not show general composer`);
  }
});

test("five messages keep distinct threads across out-of-order replies and reload", async () => {
  const requests = [];
  let requestSequence = 0;
  const page = await mountApp({
    turns: [],
    conversations: [{conversation_id: "existing-thread"}],
    createSubmission: (request, _crypto, conversationId) => ({
      request, requestId: `request-${++requestSequence}`, conversationId,
    }),
    requestProductResult: ({submission, conversationId}) => new Promise((resolve) => {
      requests.push({submission, conversationId, resolve});
    }),
  });
  for (let index = 1; index <= 5; index += 1) {
    page.elements.input.value = `Mensaje ${index}`;
    page.elements.form.emit("submit", {preventDefault() {}});
    await flush();
  }

  assert.equal(requests.length, 5);
  assert.deepEqual(page.createdThreads, Array.from({length: 5}, (_, index) => `thread-created-${index + 1}`));
  assert.equal(new Set(requests.map(({submission}) => submission.requestId)).size, 5);
  assert.equal(new Set(requests.map(({conversationId}) => conversationId)).size, 5);
  for (const {submission, conversationId} of requests) assert.notEqual(submission.requestId, conversationId);
  assert.equal(page.elements.input.disabled, false);
  for (const card of page.elements.feed.children.filter((item) => item.dataset.conversationId !== "existing-thread")) {
    assert.equal(card.textContent.includes("En curso"), true);
    assert.equal(card.getAttribute("aria-busy"), "true");
  }

  for (const index of [3, 0, 4, 1, 2]) {
    const request = requests[index];
    request.resolve({request_id: request.submission.requestId, status: "completed", kind: "answer", message: `Respuesta ${index + 1}`, ...(index === 0 ? {speaker_id: "apolo"} : {})});
    await flush();
  }
  const assistantTurns = page.persisted.filter((turn) => turn.role === "assistant");
  assert.equal(assistantTurns.length, 5);
  assert.equal(assistantTurns.find((turn) => turn.request_id === "request-1").speaker_id, "apolo");
  assert.deepEqual(new Set(assistantTurns.map((turn) => turn.conversation_id)), new Set(page.createdThreads));
  assert.equal(page.elements.conversation.children.length, 0, "out-of-order responses stay off unrelated open threads while feed is active");
  page.elements.conversationFilter.value = "all"; page.elements.conversationFilter.emit("change");
  assert.equal(page.elements.feed.children.length, 6, "All includes completed threads beside the existing thread");

  const conversations = page.createdThreads.map((conversation_id, index) => ({
    conversation_id, initial_message: `Mensaje ${index + 1}`, status: "completed", response_count: 1,
  }));
  const turnsByConversation = Object.fromEntries(page.createdThreads.map((conversation_id, index) => [conversation_id, [
    {request_id: `request-${index + 1}`, role: "user", text: `Mensaje ${index + 1}`},
    {request_id: `request-${index + 1}`, role: "assistant", text: `Respuesta ${index + 1}`, status: "completed"},
  ]]));
  const reloaded = await mountApp({turns: [], conversations, turnsByConversation});
  reloaded.elements.conversationFilter.value = "all"; reloaded.elements.conversationFilter.emit("change");
  assert.equal(reloaded.elements.feed.children.length, 5);
  for (const [index, card] of reloaded.elements.feed.children.entries()) {
    card.querySelector(".feed-open").click();
    await flush();
    assert.equal(reloaded.elements.conversation.children.some((node) => node.textContent.includes(`Mensaje ${index + 1}`)), true);
    assert.equal(reloaded.elements.conversation.children.some((node) => node.textContent.includes(`Respuesta ${index + 1}`)), true);
  }
});

test("retryable recovery failure restores its bounded action without a global error message", async () => {
  const page = await mountApp({
    turns: [{request_id: "web-recover", role: "user", text: "Guarda este recuerdo"}],
    requestProductResult: async () => {
      throw new ProductRequestError("network failed", true);
    },
  });
  await openConversation(page);

  const userTurn = page.elements.conversation.children[0];
  const recovery = userTurn.querySelector(".recovery-control");
  const action = recovery.querySelector(".recovery-action");
  action.click();
  await flush();

  assert.equal(recovery.parentNode, userTurn);
  assert.equal(recovery.dataset.state, "retryable");
  assert.equal(action.querySelector(".recovery-label").textContent, "Recuperar respuesta");
  assert.equal(action.getAttribute("aria-label"), "Recuperar respuesta");
  assert.equal(recovery.querySelector("p"), null);
  assert.equal(action.disabled, false);
  assert.equal(page.elements.conversation.children.length, 2);
  assert.equal(page.elements.conversation.children.filter((node) => node.className.includes("message-odyssey")).length, 1);
  assert.equal(page.elements.conversation.children[1].className.includes("message-error"), false);
  const failedJourney = page.elements.conversation.children[1].querySelector(".message-journey");
  assert.equal(failedJourney.querySelector(".journey-terminal-error"), null);
  assert.equal(page.elements.conversation.children[1].className.includes("message-error"), false);
  assert.equal(failedJourney.querySelector(".live-progress-donut")?.getAttribute("aria-valuenow") ?? null, null);
  assert.equal(failedJourney.textContent.includes("100%"), false);
});

test("lost product response recovers the exact saved result without resending or duplicating the assistant turn", async () => {
  const turnsByConversation = {"thread-delivery": []};
  const saved = {request_id: "delivery-exact", status: "completed", kind: "acknowledgement", message: "Respuesta aceptada."};
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "existing-thread"}], turnsByConversation,
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "delivery-exact", conversationId}),
    requestProductResult: async ({conversationId}) => {
      turnsByConversation[conversationId] = [
        {request_id: "delivery-exact", role: "user", text: "Guarda esto", saved_result: saved},
        {request_id: "delivery-exact", role: "assistant", text: saved.message, status: saved.status},
      ];
      throw new ProductRequestError("HTTP response lost", true);
    },
  });
  page.elements.input.value = "Guarda esto";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  await new Promise(resolve => setTimeout(resolve, 0));
  await openConversation(page, page.createdThreads[0]);
  await flush();
  assert.equal(page.elements.conversation.children.some(node => node.textContent.includes(saved.message)), true);
  assert.equal(page.elements.conversation.children.filter(node => node.textContent.includes(saved.message)).length, 1);
  assert.equal(page.persisted.filter(turn => turn.role === "assistant" && turn.request_id === saved.request_id).length, 0);
  assert.equal(page.elements.conversation.children.some(node => node.className.includes("message-error")), false);
});

test("resumable clarification presents grounded choices and keeps the composer usable", async () => {
  let resolveResult;
  const submissions = [];
  const page = await mountApp({
    turns: [{request_id: "web-rich", role: "user", text: "Guarda esto"}],
    createSubmission: (request) => ({request, requestId: `choice-${request}`}),
    requestProductResult: ({submission}) => {
      submissions.push(submission.request);
      return new Promise((resolve) => { resolveResult = resolve; });
    },
  });
  await openConversation(page);
  page.elements.conversation.querySelector(".recovery-action").click();
  await flush();
  resolveResult({
    request_id: "web-rich", status: "needs_attention", kind: "clarification",
    message: "Aclara la identidad.", clarification: {
      request_id: "web-rich", requested_reference: "mi hijo mayor", continuation: "resume",
      options: [
        {id: "cloe", label: "Cloe", note_type: "person", evidence: "Mis hijos son Cloe y Bruno."},
        {id: "bruno", label: "Bruno", note_type: "person", evidence: "Mis hijos son Cloe y Bruno."},
        {id: "marc", label: "Marc", note_type: "person", evidence: "Mis hijos son Cloe y Bruno."},
        {id: "noa", label: "Noa", note_type: "person", evidence: "Mis hijos son Cloe y Bruno."},
        {id: "luis", label: "Luis", note_type: "person", evidence: "Mis hijos son Cloe y Bruno."},
      ],
    },
  });
  await flush();

  const card = page.elements.conversation.querySelector(".message-clarification");
  assert.equal(card.querySelector(".clarification-options").children.length, 5);
  assert.equal(page.elements.clarificationStatus.hidden, false);
  assert.match(page.elements.clarificationStatus.textContent, /continuar esta solicitud/);
  assert.equal(page.elements.input.disabled, false);
  assert.equal(card.textContent.includes("todavía no puede continuarla con una respuesta"), false);
  assert.equal(card.textContent.includes("Responde en este hilo"), true);
  assert.equal(card.querySelector(".clarification-cancel"), null);
  const inspect = card.querySelector(".clarification-option").querySelector(".clarification-controls").children[0];
  inspect.click();
  assert.equal(page.elements.notes.hidden, false);
  assert.equal(page.document.events.at(-1).detail.note_id, "cloe");
  assert.deepEqual(submissions, ["Guarda esto"]);
});

test("non-resumable clarification does not claim that a pending operation will continue", async () => {
  let resolveResult;
  const page = await mountApp({
    turns: [{request_id: "web-free", role: "user", text: "Aclaración"}],
    requestProductResult: () => new Promise((resolve) => { resolveResult = resolve; }),
  });
  await openConversation(page);
  page.elements.conversation.querySelector(".recovery-action").click();
  await flush();
  resolveResult({request_id: "web-free", status: "needs_attention", kind: "clarification", message: "No se pudo confirmar la referencia.", clarification: {
    request_id: "web-free", options: [], continuation: "new_request",
  }});
  await flush();
  assert.equal(page.elements.clarificationStatus.hidden, false);
  assert.match(page.elements.clarificationStatus.textContent, /necesita una precisión/);
  assert.doesNotMatch(page.elements.clarificationStatus.textContent, /candidatos recuperados/);
  assert.equal(page.elements.conversation.querySelector(".clarification-options"), null);
  assert.equal(page.elements.input.disabled, false);
});

test("conversation reload renders the exact durable affected-note affordance", async () => {
  const page = await mountApp({
    turns: [
      {request_id: "web-write", role: "user", text: "Guarda esto"},
      {request_id: "web-write", role: "assistant", text: "La información se ha guardado.",
        note_result_snapshot: {
          version: 2, kind: "affected_notes", executed_at: "2026-09-21T10:00:00Z",
          note_ids: ["first", "second"], total: 2, truncated: false,
        }},
    ],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);

  const affordance = page.elements.conversation.children[1].querySelector(".note-set-button");
  assert.equal(affordance.textContent, "");
  assert.equal(affordance.getAttribute("aria-label"), "Ver 2 notas afectadas");
  assert.equal(affordance.children[0].tagName, "svg");
  assert.equal(page.elements.conversation.children[1].textContent.includes("first"), false);
});

test("conversation shows persisted facts beside each affected note", async () => {
  const page = await mountApp({
    turns: [
      {request_id: "web-note-effects", role: "user", text: "Guarda este dato"},
      {request_id: "web-note-effects", role: "assistant", text: "Guardado.", note_result_snapshot: {
        version: 3, kind: "affected_notes", executed_at: "2026-09-21T10:00:00Z",
        note_ids: ["ana"], total: 1, truncated: false,
        notes: [{note_id: "ana", name: "Ana", type: "person", facts: ["Ana vive en [[person-uuid|Lisboa]].", "[Documento](document-uuid)", "[[bare-uuid]]"]}],
      }},
    ],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);
  const bubble = page.elements.conversation.children[1].querySelector(".message-note-effect");
  assert.equal(bubble.textContent, "AnaAna vive en Lisboa.DocumentoNota enlazada");
  assert.equal(bubble.textContent.includes("uuid"), false);
  assert.equal(bubble.querySelector(".reference-chip-icon").tagName, "svg");
  bubble.querySelector(".message-note-effect-name").click();
  assert.equal(page.elements.notes.hidden, false);
  assert.equal(page.document.events.at(-1).detail.note_id, "ana");
});

test("every affected note says whether this request created or updated it, in a small top-right label", async () => {
  const page = await mountApp({
    turns: [
      {request_id: "web-status", role: "user", text: "Guarda esto"},
      {request_id: "web-status", role: "assistant", text: "Guardado.", note_result_snapshot: {
        version: 3, kind: "affected_notes", executed_at: "2026-12-21T10:00:00Z",
        note_ids: ["cena", "ana", "old"], total: 3, truncated: false,
        notes: [
          {note_id: "cena", name: "Cena", type: "event", change: "created", facts: ["Cena con Ana."]},
          {note_id: "ana", name: "Ana", type: "person", change: "updated", facts: ["Ana vino a cenar."]},
          {note_id: "old", name: "Antigua", type: "person", facts: ["Sin marca en turnos antiguos."]},
        ],
      }},
    ],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);
  const bubbles = page.elements.conversation.children[1].querySelectorAll(".message-note-effect");
  const label = (bubble) => bubble.querySelector(".note-status-badge")?.textContent ?? null;
  assert.deepEqual(bubbles.map(label), ["Nueva", "Modificada", null], "an older turn without the mark claims nothing");
  assert.deepEqual(bubbles.map((bubble) => bubble.dataset.noteStatus ?? null), ["created", "updated", null]);
  // The label is its own corner element, before the name, which keeps its place and text.
  assert.equal(bubbles[0].children[0].className, "message-note-status");
  assert.equal(bubbles[0].querySelector(".message-note-effect-name").textContent, "Cena");
});

test("a Hefesto conversation in the list shows its own state, not its last turn's", async () => {
  const page = await mountApp({
    turns: [],
    conversations: [
      {conversation_id: "hefesto-forge-a", initial_message: "Mejorar eventos", status: "completed", response_count: 2, conversation_state: "pending_validation"},
      {conversation_id: "hefesto-forge-b", initial_message: "Participantes", status: "completed", response_count: 3, conversation_state: "closed"},
    ],
  });
  page.elements.conversationFilter.value = "active"; page.elements.conversationFilter.emit("change");
  const active = page.elements.feed.children.filter((item) => item.dataset.conversationId);
  assert.deepEqual(active.map((item) => item.dataset.conversationId), ["hefesto-forge-a"], "a finished turn does not finish the conversation");
  assert.match(active[0].querySelector(".feed-meta").textContent, /Pendiente de validación/);
  page.elements.conversationFilter.value = "completed"; page.elements.conversationFilter.emit("change");
  const done = page.elements.feed.children.filter((item) => item.dataset.conversationId);
  assert.deepEqual(done.map((item) => item.dataset.conversationId), ["hefesto-forge-b"]);
  assert.match(done[0].querySelector(".feed-meta").textContent, /Cerrada/);
});

test("snapshot header label refreshes by stable note ID without changing historical snapshot text", async () => {
  const snapshot = {version: 3, kind: "affected_notes", executed_at: "2026-12-11T10:00:00Z", note_ids: ["stable-id"], total: 1, truncated: false,
    notes: [{note_id: "stable-id", name: "Axel Maxime Bonis", type: "person", facts: []}]};
  const page = await mountApp({
    turns: [{request_id: "snapshot-rename", role: "assistant", text: "Guardado", note_result_snapshot: snapshot}],
    notesController: {requestNotes: async ({operation, payload}) => operation === "detail" && payload.note_id === "stable-id"
      ? {kind: "detail", note: {id: "stable-id", name: "Axel", type: "person"}} : null},
  });
  await openConversation(page);
  await flush();
  const rendered = page.elements.conversation.querySelector(".message-note-effect-name");
  assert.equal(rendered.querySelector(".reference-chip-label").textContent, "Axel");
  assert.equal(snapshot.notes[0].name, "Axel Maxime Bonis");
  assert.equal(rendered.parentNode.dataset.noteId, "stable-id");
});

test("returning to a thread after renaming refreshes canonical labels but keeps the saved fact and user message", async () => {
  const original = "Conozco a [[people/axel|Axel Maxime Bonis]].";
  const locator = "stable-fact";
  let currentName = "Axel Maxime Bonis";
  const snapshot = {version: 3, kind: "affected_notes", executed_at: "2026-12-11T10:00:00Z", note_ids: ["source", "axel"], total: 2, truncated: false, notes: [
    {note_id: "source", name: "Denis", type: "person", facts: [original], fact_occurrences: [{locator, text: original}]},
    {note_id: "axel", name: "Axel Maxime Bonis", type: "person", facts: []},
  ]};
  const page = await mountApp({turns: [
    {role: "user", request_id: "rename", text: "Conozco a Axel Maxime Bonis."},
    {role: "assistant", request_id: "rename", text: "Guardado", note_result_snapshot: snapshot},
  ], notesController: {requestNotes: async ({payload}) => ({kind: "detail", note: {id: payload.note_id, name: payload.note_id === "source" ? "Denis" : currentName}, body_blocks: [{kind: "list_item", fact_locator: locator, segments: [
    {text: "Conozco a "}, {text: currentName, source_text: "Axel Maxime Bonis", target_id: "axel", target_type: "person"}, {text: "."},
  ]}]})}});
  await openConversation(page);
  await flush();
  page.elements.notesTab.click();
  currentName = "Axel";
  page.document.dispatchEvent(new CustomEvent("odyssey:notes-mutated", {detail: {source: "notes", operation: "rename"}}));
  page.document.dispatchEvent(new CustomEvent("odyssey:navigate", {detail: {view: "chat"}}));
  await flush();
  const bubbles = page.elements.conversation.querySelectorAll(".message-note-effect");
  assert.equal(bubbles[1].querySelector(".reference-chip-label").textContent, "Axel");
  assert.equal(bubbles[0].querySelector(".message-note-effect-facts").querySelector("a").textContent, "Axel");
  assert.equal(page.elements.conversation.children[0].querySelector(".message-text").textContent, "Conozco a Axel Maxime Bonis.");
  assert.equal(snapshot.notes[0].facts[0], original);
});

test("thread keeps all affected person and Calendar notes grouped without navigating automatically", async () => {
  const people = ["Bruno", "Mara"].map((name, index) => ({
    note_id: `person-${index + 1}`, name, type: "person", facts: [`${name} has a synthetic fact.`],
  }));
  const days = ["2026-12-09", "2026-12-10"].map((date) => ({
    note_id: `date:${date}`, name: date, type: "calendar_day", facts: [`Synthetic event on ${date}.`],
  }));
  const notes = [...people, ...days];
  const page = await mountApp({
    turns: [
      {request_id: "multi-effects", role: "user", text: "Guarda el resumen sintético"},
      {request_id: "multi-effects", role: "assistant", text: "Guardado.", note_result_snapshot: {
        version: 3, kind: "affected_notes", executed_at: "2026-12-10T10:00:00Z",
        note_ids: notes.map((note) => note.note_id), total: notes.length, truncated: false,
        notes: [...notes, people[0]],
      }},
    ],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);
  const message = page.elements.conversation.children[1];
  const groups = message.querySelectorAll(".message-note-effect-group");
  assert.equal(groups.length, 2);
  assert.deepEqual(groups.map((group) => group.dataset.noteType).sort(), ["calendar_day", "person"]);
  assert.equal(message.querySelectorAll(".message-note-effect").length, 4);
  assert.equal(message.querySelectorAll(".message-note-effect-facts").length, 4);
  assert.equal(page.elements.chat.hidden, false);
  assert.equal(page.elements.notes.hidden, true);
  assert.equal(page.elements.calendar.hidden, true);
  assert.equal(page.document.events.some((event) => event.type === "odyssey:open-note" || event.type === "odyssey:open-calendar-day"), false);
  message.querySelectorAll(".message-note-effect-name").find((button) => button.textContent.includes("date:") || button.title.includes("2026-12-09"))?.click();
  assert.equal(page.document.events.at(-1).type, "odyssey:open-calendar-day");
  assert.deepEqual(page.document.events.at(-1).detail, {date: "2026-12-09"});
  assert.equal(page.elements.calendar.hidden, false);
});

test("thread fact SVGs use the current text color in dark and light themes", async () => {
  const styles = await readFile(new URL("../odyssey_web/styles.css", import.meta.url), "utf8");
  assert.match(styles, /:root \.reference-chip \.note-type svg \{ color: currentColor; stroke: currentColor; \}/u);
  assert.match(styles, /\.note-inline-link\s*\{[^}]*color:\s*var\(--accent-strong\);/u);
});

test("Calendar Day note bubbles navigate through the existing date event", async () => {
  const page = await mountApp({
    turns: [
      {request_id: "day-link", role: "user", text: "Abre ese día"},
      {request_id: "day-link", role: "assistant", text: "Hecho.", note_result_snapshot: {
        version: 3, kind: "affected_notes", executed_at: "2026-10-01T10:00:00Z",
        note_ids: ["date:2026-10-01"], total: 1, truncated: false,
        notes: [{note_id: "date:2026-10-01", name: "01-10-2026", type: "calendar_day", facts: ["Compré una bici."]}],
      }},
    ],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);
  page.elements.conversation.querySelector(".message-note-effect-name").click();
  assert.equal(page.document.events.at(-1).type, "odyssey:open-calendar-day");
  assert.deepEqual(page.document.events.at(-1).detail, {date: "2026-10-01"});
  assert.equal(page.elements.calendar.hidden, false);
  assert.equal(page.elements.notes.hidden, true);
});

test("persisted fact links hydrate from canonical Notes detail and open typed targets", async () => {
  const detailsRequested = [];
  const resolvedSegments = [
    {text: "SELF "}, {text: "yo", target_id: "self-note", target_type: "person"},
    {text: " conoce a "}, {text: "Laura", target_id: "laura-note", target_type: "person"},
    {text: " desde "}, {text: "17-11-1995", target_id: "date:1995-11-17", target_type: "calendar_day"},
    {text: "."},
  ];
  const page = await mountApp({
    turns: [
      {request_id: "linked-effect", role: "user", text: "Guarda este hecho"},
      {request_id: "linked-effect", role: "assistant", text: "Guardado.", note_result_snapshot: {
        version: 3, kind: "affected_notes", executed_at: "2026-12-07T10:00:00Z",
        note_ids: ["laura-note"], total: 1, truncated: false,
        notes: [{note_id: "laura-note", name: "Laura", type: "person", facts: [
          "SELF [[self-key|yo]] conoce a [[laura-key|Laura]] desde [[date-key|17-11-1995]].",
          "Referencia [Laura](laura-key).",
        ]}],
      }},
    ],
    requestProductResult: async () => { throw new Error("not exercised"); },
    notesController: {requestNotes: async ({operation, payload}) => {
      detailsRequested.push({operation, payload});
      assert.equal(operation, "detail");
      assert.equal(payload.note_id, "laura-note");
      return {kind: "detail", note: {id: "laura-note"}, body_blocks: [
        {kind: "list_item", segments: resolvedSegments},
        {kind: "list_item", segments: [{text: "Referencia "}, {text: "Laura", target_id: "laura-note", target_type: "person"}, {text: "."}]},
      ]};
    }},
  });
  await openConversation(page);
  await flush();
  assert.deepEqual(detailsRequested.filter((call) => !["conversation_agent", "olimpo_agents"].includes(call.operation)), [{operation: "detail", payload: {note_id: "laura-note"}}]);
  const fact = page.elements.conversation.children[1].querySelector(".message-note-effect-facts").children[0];
  const [self, laura, calendarDay] = fact.children.filter((child) => child.tagName === "a");
  assert.equal(self.children[0].tagName, "svg");
  assert.equal(self.textContent.includes("yo"), true);
  assert.equal(laura.children[0].tagName, "svg");
  assert.equal(laura.textContent.includes("Laura"), true);
  assert.equal(calendarDay.children[0].tagName, "svg");
  const markdownFact = page.elements.conversation.children[1].querySelector(".message-note-effect-facts").children[1];
  const markdownLink = markdownFact.children.find((child) => child.tagName === "a");
  assert.equal(markdownLink.children[0].tagName, "svg");
  assert.equal(markdownLink.textContent.includes("Laura"), true);

  self.click();
  assert.deepEqual(page.document.events.at(-1).detail, {note_id: "self-note"});
  laura.click();
  assert.deepEqual(page.document.events.at(-1).detail, {note_id: "laura-note"});
  calendarDay.click();
  assert.equal(page.document.events.at(-1).type, "odyssey:open-calendar-day");
  assert.deepEqual(page.document.events.at(-1).detail, {date: "1995-11-17"});
});

test("a successful write marks Notes stale and refreshes it when selected again", async () => {
  const notesCalls = [];
  const notesController = {
    markStale() { notesCalls.push("stale"); },
    refreshIfStale() { notesCalls.push("refresh-if-stale"); },
  };
  const page = await mountApp({
    turns: [],
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "write-refresh", conversationId}),
    requestProductResult: async () => ({request_id: "write-refresh", status: "completed", kind: "acknowledgement", message: "Guardado.",
      note_result_snapshot: {version: 2, kind: "affected_notes", executed_at: "2026-10-01T10:00:00Z", note_ids: ["laura"], total: 1, truncated: false}}),
    notesController,
  });
  page.elements.input.value = "Laura nació en 1995";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  assert.ok(notesCalls.includes("stale"));
  page.elements.notesTab.click();
  assert.equal(notesCalls.at(-1), "refresh-if-stale");
});

test("a successful write refreshes Insights when its dashboard is visible", async () => {
  const page = await mountApp({
    turns: [],
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "write-insights", conversationId}),
    requestProductResult: async () => ({request_id: "write-insights", status: "completed", kind: "acknowledgement", message: "Saved.",
      note_result_snapshot: {version: 3, kind: "affected_notes", executed_at: "2026-12-08T10:00:00Z", note_ids: ["note-1"], total: 1, truncated: false}}),
  });
  page.document.dispatchEvent(new CustomEvent("odyssey:navigate", {detail: {view: "insights"}}));
  assert.deepEqual(page.insightsCalls, ["refresh"]);
  page.elements.input.value = "A synthetic note was created";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  assert.deepEqual(page.insightsCalls, ["refresh", "refresh"]);
});

test("older conversation pagination preserves an affected-note affordance", async () => {
  const page = await mountApp({
    turns: [{request_id: "web-current", role: "user", text: "Actual"}],
    olderTurns: [{request_id: "web-old", role: "assistant", text: "Guardado.", speaker_id: "apolo", note_result_snapshot: {
      version: 2, kind: "affected_notes", executed_at: "2026-09-21T10:00:00Z",
      note_ids: ["only"], total: 1, truncated: false,
    }}],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);

  page.elements.conversation.scrollTop = 0;
  page.elements.conversation.emit("scroll");
  await flush();

  const affordance = page.elements.conversation.children[0].querySelector(".note-set-button");
  assert.equal(affordance.textContent, "");
  assert.equal(affordance.getAttribute("aria-label"), "Ver nota afectada");
  assert.equal(affordance.children[0].tagName, "svg");
  assert.equal(page.elements.conversation.children[0].dataset.speakerId, "apolo");
  assert.equal(page.elements.conversation.children[0].querySelector(".speaker-name").textContent, "Apollo");
});

test("Calendar and Notes events switch only the visible application surface", async () => {
  const page = await mountApp({
    turns: [],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  assert.equal(page.elements.chat.hidden, true);
  assert.equal(page.elements.notes.hidden, false);
  assert.equal(page.elements.calendar.hidden, true);

  page.document.dispatchEvent(new CustomEvent("odyssey:open-calendar-day", {detail: {date: "2026-10-01"}}));
  assert.equal(page.elements.chat.hidden, true);
  assert.equal(page.elements.notes.hidden, true);
  assert.equal(page.elements.calendar.hidden, false);

  page.document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: "marta"}}));
  assert.equal(page.elements.chat.hidden, true);
  assert.equal(page.elements.notes.hidden, false);
  assert.equal(page.elements.calendar.hidden, true);
});

test("reload renders every saved delivery directly without sending a product request", async () => {
  const saved = (id) => ({
    request_id: id, status: "completed", kind: "acknowledgement", message: "Guardado " + id,
    request_detail: {request_id: id, operational: {total_duration_ms: null, stages: [], activity: [
      {name: "orfeo", outcome: "completed", summary: {units: [{unit: 1, operation: "WRITE", fact: "Test"}], explanation: "Explicación conservada."}},
    ]}},
    note_result_snapshot: {version: 2, kind: "affected_notes", executed_at: "2026-12-11T10:00:00Z", note_ids: ["ada"], total: 1, truncated: false},
  });
  const page = await mountApp({turns: ["req-one", "req-two"].map(id => ({
    request_id: id, role: "user", text: "Mensaje " + id, saved_result: saved(id),
  })), requestProductResult: () => { throw new Error("Must not reexecute"); }});
  await openConversation(page);
  assert.equal(page.elements.conversation.querySelectorAll(".message-journey").length, 2);
  assert.match(page.elements.conversation.textContent, /Explicación conservada/);
  assert.equal(page.elements.conversation.querySelector(".recovery-control"), null);
  assert.equal(page.persisted.length, 0);
});

test("conversation reload keeps explicit Apolo identity and legacy assistant turns use the main agent (Hermes)", async () => {
  const page = await mountApp({
    turns: [
      {request_id: "author-1", role: "user", text: "Pregunta"},
      {request_id: "author-1", role: "assistant", text: "Respuesta Apolo", status: "completed", speaker_id: "apolo"},
      {request_id: "legacy-1", role: "user", text: "Petición previa"},
      {request_id: "legacy-1", role: "assistant", text: "Respuesta antigua", status: "completed"},
    ],
    conversations: [{conversation_id: "main"}],
  });
  await openConversation(page);
  const messages = page.elements.conversation.querySelectorAll(".message-odyssey");
  assert.equal(messages.length, 2);
  assert.equal(messages[0].dataset.speakerId, "apolo");
  assert.equal(messages[0].querySelector(".speaker-name").textContent, "Apollo");
  assert.equal(messages[0].querySelector(".message-identity").children[0].className, "speaker-avatar speaker-avatar-apolo");
  assert.equal(messages[1].dataset.speakerId, "odyssey");
  assert.equal(messages[1].querySelector(".speaker-name").textContent, "Hermes", "the main agent's visible name; its ID stays odyssey");
});

test("mixed assistant units render in order with their real authors and feedback edits survive reload", async () => {
  const turns = [
    {request_id: "web-mixed", role: "user", text: "Synthetic mixed request"},
    {request_id: "web-mixed", role: "assistant", text: "READ result\n\nSUPPORT result", status: "completed",
      presentations: [
        {unit_id: "0", text: "READ result", speaker_id: "atlas"},
        {unit_id: "1", text: "SUPPORT result", speaker_id: "athena_guide", feedback_report: "Original fictional draft", feedback_report_original: "Original fictional draft", visualization_demos:["graph","heatmap","timeline"]},
      ], feedback_report: "Original fictional draft", feedback_report_original: "Original fictional draft"},
  ];
  const turnsByConversation = {"thread-mixed": turns};
  const conversations = [{conversation_id: "thread-mixed", initial_message: turns[0].text, status: "completed", response_count: 1}];
  const page = await mountApp({turns: [], conversations, turnsByConversation});
  await openConversation(page, "thread-mixed");
  const assistant = page.elements.conversation.children.filter(node => node.className.includes("message-odyssey"));
  assert.equal(assistant.length, 2);
  assert.deepEqual(assistant.map(node => node.dataset.speakerId), ["atlas", "athena_guide"]);
  assert.deepEqual(assistant.map(node => node.dataset.unitId), ["0", "1"]);
  assert.equal(assistant[1].querySelector(".athena-visualization-demos").children[0].textContent, "Fictional examples");
  assert.ok(assistant.every(node => node.dataset.requestId === "web-mixed"));
  const editor = assistant[1].querySelector(".feedback-report-editor");
  editor.value = "Edited fictional draft";
  assistant[1].querySelector(".feedback-report-save").click();
  await flush();
  assert.deepEqual(page.persisted.find(item => item.operation === "feedback"), {
    operation: "feedback", conversation_id: "thread-mixed", request_id: "web-mixed", feedback_report: "Edited fictional draft", unit_id: "1",
  });
  const reloaded = await mountApp({turns: [], conversations, turnsByConversation});
  await openConversation(reloaded, "thread-mixed");
  const restored = reloaded.elements.conversation.children.find(node => node.dataset.speakerId === "athena_guide");
  assert.equal(restored.querySelector(".feedback-report-editor").value, "Edited fictional draft");
  assert.equal(restored.querySelector(".feedback-report-original").textContent, "Original fictional draft");
});

test("speaker registry localizes declared identities and leaves historical Atenea neutral", () => {
  assert.equal(speakerIdentity("atlas", "es").name, "Atlas");
  assert.equal(speakerIdentity("atlas", "ca").name, "Atles");
  assert.equal(speakerIdentity("apolo", "es").name, "Apolo");
  assert.equal(speakerIdentity("apolo", "ca").name, "Apol·lo");
  assert.equal(speakerIdentity("hefesto", "fr").name, "Héphaïstos");
  assert.equal(speakerIdentity("iris", "en").name, "Iris");
  assert.equal(speakerIdentity("atenea", "es").id, "odyssey");
  for (const id of ["unknown", "constructor", "__proto__", "toString"]) {
    assert.equal(speakerIdentity(id, "es").id, "odyssey");
    assert.equal(speakerIdentity(id, "es").name, "Hermes");
  }
});

test("chat bubbles keep user-right and assistant-left alignment in the flex transcript", async () => {
  const styles = await readFile(new URL("../odyssey_web/styles.css", import.meta.url), "utf8");
  assert.match(styles, /\.message-user\s*\{[^}]*align-self:\s*flex-end/u);
  assert.match(styles, /\.message-odyssey\s*\{[^}]*align-self:\s*flex-start/u);
});

test("a saved interface language loads the conversation feed with one list request", async () => {
  const mounted = await mountApp({turns: [], conversations: [{conversation_id: "main", turn_count: 1}]});
  const lists = mounted.conversationOperations.filter(({operation}) => operation === "list");
  assert.equal(lists.length, 1);
  assert.equal(lists[0].payload.welcome_language, "es");
  assert.equal(lists[0].payload.include_archived, undefined);
});

test("historical thread shows Core-confirmed property changes with previous and new values", async () => {
  const page = await mountApp({
    turns: [
      {request_id: "web-property-effects", role: "user", text: "Mensaje sintético"},
      {request_id: "web-property-effects", role: "assistant", text: "Guardado.", note_result_snapshot: {
        version: 3, kind: "affected_notes", executed_at: "2026-12-18T18:00:00Z",
        note_ids: ["ana"], total: 1, truncated: false,
        notes: [{note_id: "ana", name: "Ana", type: "person", facts: ["Ana cumple años en abril."], property_changes: [
          {property: "birth_date", change: "added", previous: null, current: "1990-04-02"},
          {property: "location", change: "modified", previous: "[[places/lyon|Lyon]]", current: "[[places/cadiz|Cádiz]]"},
          {property: "status", change: "removed", previous: "activo", current: null},
        ]}],
      }},
    ],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);
  const bubble = page.elements.conversation.children[1].querySelector(".message-note-effect");
  const rows = bubble.querySelector(".message-note-effect-properties").children;
  assert.deepEqual(rows.map((row) => row.textContent), [
    "Fecha de nacimiento: sin valor → 1990-04-02",
    "Lugar: Lyon → Cádiz",
    "Estado: activo → sin valor",
  ]);
  assert.deepEqual(rows.map((row) => row.dataset.change), ["added", "modified", "removed"]);
  assert.equal(bubble.querySelector(".message-note-effect-facts").textContent, "Ana cumple años en abril.");
  assert.equal(bubble.textContent.includes("places/"), false);
});

test("thread without property evidence shows no property list", async () => {
  const page = await mountApp({
    turns: [{request_id: "web-no-properties", role: "assistant", text: "Guardado.", note_result_snapshot: {
      version: 3, kind: "affected_notes", executed_at: "2026-12-18T18:00:00Z", note_ids: ["ana"], total: 1, truncated: false,
      notes: [{note_id: "ana", name: "Ana", type: "person", facts: ["Hecho."]}],
    }}],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);
  assert.equal(page.elements.conversation.querySelector(".message-note-effect-properties"), null);
});

// Regression (DEV 20/12 18:10, tests/regression/README.md): the provider rejected the first
// preparation call for exhausted credit. The turn must end in a terminal error, never stay in
// progress, keep the composer usable and keep the technical reason available in the detail.
test("regression: provider credit exhaustion ends in a terminal error with its reason kept", async () => {
  const failed = {
    request_id: "quota-request", status: "failed", product_outcome: "CANNOT_ANSWER",
    product_reason: "PROVIDER_QUOTA_EXHAUSTED", presentation_intent: "answer", thread_mode: "unknown", message: "PROVIDER_QUOTA_EXHAUSTED",
    request_detail: {product_reason: "PROVIDER_QUOTA_EXHAUSTED", operational: {stages: [{name: "planner.preparation", outcome: "failed", error_category: "RateLimitError",
      provider_calls: [{name: "single_agent.prepare", outcome: "failed", error_category: "RateLimitError", attempt_count: 1}]}]}},
    affected_stable_note_ids: [], actions: [],
  };
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "existing-thread"}],
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "quota-request", conversationId}),
    requestProductResult: async () => failed,
  });
  await openConversation(page, "existing-thread");
  page.elements.input.value = "Mi abuela vive en Els Pinars Blaus, en Mataró.";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  await new Promise(resolve => setTimeout(resolve, 0));
  await flush();
  const nodes = page.elements.conversation.children;
  assert.equal(nodes.some(node => node.className.includes("message-loading")), false, "no turn stays in progress");
  assert.equal(nodes.some(node => node.querySelector(".journey-terminal-error")), true, "terminal error is shown");
  assert.equal(page.elements.input.disabled === true, false, "composer stays usable");
  assert.equal(page.persisted.some(turn => turn.request_id === "quota-request" && turn.role === "assistant" && turn.status === "in_progress"), false);
  const reply = nodes.find(node => node.className.includes("message-odyssey"));
  assert.ok(reply.querySelector(".detail-button"), "technical detail (reason, error category) stays reachable");
  assert.match(reply.textContent, /saldo o la cuota/, "visible reason names the provider rejection");
  assert.equal(reply.textContent.includes("PROVIDER_QUOTA_EXHAUSTED"), false, "raw code is not shown");
  const card = page.elements.feed.children.find(node => node.dataset.conversationId === page.createdThreads?.[0]);
  if (card) assert.equal(card.className.includes("feed-pending"), false, "thread card is not left pending");
});

test("regression: a reloaded failed turn shows its readable reason, never the raw code", async () => {
  const page = await mountApp({
    turns: [
      {request_id: "old-fail", role: "user", text: "Mensaje sintético"},
      {request_id: "old-fail", role: "assistant", status: "failed", text: "PROVIDER_QUOTA_EXHAUSTED"},
      {request_id: "older-fail", role: "user", text: "Otro mensaje"},
      {request_id: "older-fail", role: "assistant", status: "failed", text: "PLANNER_PREPARATION_FAILED"},
    ],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);
  const replies = page.elements.conversation.children.filter(node => node.className.includes("message-odyssey"));
  assert.match(replies[0].textContent, /saldo o la cuota/);
  assert.match(replies[1].textContent, /terminó con error/);
  assert.equal(replies.some(node => /[A-Z]+_[A-Z_]+/.test(node.querySelector(".message-text")?.textContent ?? "")), false);
});

// Regression (REG-READ-R15, 23/12/2026): a READ without answer text reaches the browser as a
// failed cannot_answer whose message is the bare reason code. It must read as "the notes did not
// answer this", localized, never as a generic request error, a resolved answer or the raw code.
test("regression: a READ without answer text says the notes did not answer, live and reloaded", async () => {
  const live = {
    request_id: "read-no-answer", status: "failed", kind: "cannot_answer", message: "INCOMPLETE_EVIDENCE",
    presentation_intent: "answer", thread_mode: "unknown", affected_stable_note_ids: [], actions: [],
  };
  const page = await mountApp({
    turns: [
      {request_id: "old-read", role: "user", text: "¿Cómo se llaman los padres de Laura?"},
      {request_id: "old-read", role: "assistant", status: "failed", text: "NO_RELEVANT_EVIDENCE"},
    ],
    conversations: [{conversation_id: "existing-thread"}],
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "read-no-answer", conversationId}),
    requestProductResult: async () => live,
  });
  await openConversation(page, "existing-thread");
  page.elements.input.value = "¿Cómo se llaman los padres de Laura?";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  await new Promise(resolve => setTimeout(resolve, 0));
  await flush();
  const replies = page.elements.conversation.children.filter(node => node.className.includes("message-odyssey"));
  assert.ok(replies.length >= 2);
  for (const reply of replies) {
    const text = reply.querySelector(".message-text")?.textContent ?? "";
    assert.match(text, /información suficiente para responder/);
    assert.equal(/terminó con error|_EVIDENCE/.test(text), false);
  }
});

// Regression (DEV 20/12, user capture; tests/regression/README.md): Core stores note-valued
// properties as stable IDs, so a contained_in change showed a raw UUID. Expected: a named,
// clickable reference for any note / array[note] property. Older turns without names get a
// neutral chip, never the identifier.
test("regression: note-valued property changes show named references, not stable IDs", async () => {
  const page = await mountApp({
    turns: [
      {request_id: "web-ref-change", role: "user", text: "Mensaje sintético"},
      {request_id: "web-ref-change", role: "assistant", text: "Guardado.", note_result_snapshot: {
        version: 3, kind: "affected_notes", executed_at: "2026-12-20T18:00:00Z",
        note_ids: ["11111111-1111-4111-8111-111111111111"], total: 1, truncated: false,
        notes: [{note_id: "11111111-1111-4111-8111-111111111111", name: "Els Pinars Blaus", type: "location", facts: [], property_changes: [
          {property: "contained_in", change: "added", previous: null, current: "22222222-2222-4222-8222-222222222222",
           current_refs: [{id: "22222222-2222-4222-8222-222222222222", name: "Mataró", type: "location"}]},
          {property: "location", change: "modified", previous: "33333333-3333-4333-8333-333333333333", current: "Calella"},
        ]}],
      }},
    ],
    requestProductResult: async () => { throw new Error("not exercised"); },
  });
  await openConversation(page);
  const row = page.elements.conversation.children[1].querySelector(".message-note-effect-properties").children[0];
  assert.equal(row.textContent.includes("22222222-"), false, "no raw stable ID");
  assert.equal(row.textContent.includes("Mataró"), true);
  assert.ok(row.querySelector(".reference-chip"), "clickable reference");
  const legacy = page.elements.conversation.children[1].querySelector(".message-note-effect-properties").children[1];
  assert.equal(legacy.textContent.includes("33333333-"), false, "legacy turn without names hides the ID");
  assert.ok(legacy.querySelector(".reference-chip"));
  assert.equal(legacy.textContent.includes("Calella"), true, "plain text values are unchanged");
});

// Regression (DEV 20/12 21:29, web-…): a completed multi-unit WRITE whose snapshot names
// note-valued targets must be recovered from the persisted result, once, without resending.
test("regression: a persisted multi-WRITE result with named references is recovered once without resending", async () => {
  const turnsByConversation = {"thread-refs": []};
  let sends = 0;
  const id = (n) => `${n}${n}${n}${n}${n}${n}${n}${n}-${n}${n}${n}${n}-4${n}${n}${n}-8${n}${n}${n}-${n.repeat(12)}`;
  const snapshot = {version: 3, kind: "affected_notes", executed_at: "2026-12-20T21:30:00Z",
    note_ids: [id("1"), id("2")], total: 2, truncated: false, notes: [
      {note_id: id("1"), name: "Els Pinars Blaus", type: "location", facts: [], property_changes: [
        {property: "contained_in", change: "added", previous: null, current: id("3"), current_refs: [{id: id("3"), name: "Premià de Mar", type: "location"}]}]},
      {note_id: id("2"), name: "Enviar informe", type: "task", facts: ["Depende de revisar el presupuesto."], property_changes: [
        {property: "depends_on", change: "modified", previous: [id("4")], current: [id("4"), id("5")],
          previous_refs: [{id: id("4"), name: "Revisar presupuesto", type: "task"}],
          current_refs: [{id: id("4"), name: "Revisar presupuesto", type: "task"}, {id: id("5"), name: "Pedir firma", type: "task"}]}]},
    ]};
  const saved = {request_id: "refs-exact", status: "completed", kind: "acknowledgement", message: "He guardado los cambios.", note_result_snapshot: snapshot};
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "existing-thread"}], turnsByConversation,
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "refs-exact", conversationId}),
    requestProductResult: async ({conversationId}) => {
      sends += 1;
      turnsByConversation[conversationId] = [
        {request_id: "refs-exact", role: "user", text: "Mensaje sintético", saved_result: saved},
        {request_id: "refs-exact", role: "assistant", text: saved.message, status: saved.status, note_result_snapshot: snapshot},
      ];
      throw new ProductRequestError("HTTP response lost", true);
    },
  });
  page.elements.input.value = "Mensaje sintético";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  await new Promise(resolve => setTimeout(resolve, 0));
  await openConversation(page, page.createdThreads[0]);
  await flush();
  const text = page.elements.conversation.children.map(node => node.textContent).join(" ");
  assert.equal(sends, 1, "the write is never resent");
  assert.equal(page.elements.conversation.children.filter(node => node.textContent.includes(saved.message)).length, 1);
  assert.equal(page.persisted.filter(turn => turn.role === "assistant" && turn.request_id === "refs-exact").length, 0);
  for (const name of ["Premià de Mar", "Revisar presupuesto", "Pedir firma"]) assert.equal(text.includes(name), true, name);
  assert.equal(/[0-9a-f]{8}-[0-9a-f]{4}-/.test(text), false, "no stable ID is shown");
  assert.equal(page.elements.conversation.children.some(node => node.className.includes("message-error")), false);
});

test("«Review result» opens an independent review thread with its case, and leads back to the exact message", async () => {
  // Design approved 21/12/2026: one visible action; a new review thread; no AI until the person explains.
  const notesCalls = [];
  let productCalls = 0;
  let reviewState = "open";
  const review = () => ({conversation_id: "review-0a1b2c", source_conversation_id: "main", request_id: "web-dinner",
    title: "Cena el sábado", state: reviewState, created_at: "2026-12-21T22:00:00Z", updated_at: "2026-12-21T22:00:00Z",
    case: {message: "Cena el sábado", created_at: "2026-12-20T20:00:00Z", answer: "Anotado.", status: "completed", saved: true,
      affected: {total: 1, notes: [{note_id: "note-7f3a9c1e", name: "Sábado 26", type: "date", change: "updated"}]},
      diagnostics: {available: true, explanations: [{stage: "single_agent.plan", explanation: "Plan dated fact."}], stages: []}, runtime_version: "83b145ca"}});
  const page = await mountApp({
    turns: [
      {request_id: "web-dinner", role: "user", text: "Cena el sábado"},
      {request_id: "web-dinner", role: "assistant", text: "Anotado.", note_result_snapshot: {
        version: 2, kind: "affected_notes", executed_at: "2026-12-20T20:00:00Z", note_ids: ["a"], total: 1, truncated: false}},
    ],
    turnsByConversation: {"review-0a1b2c": [{request_id: "review-opening", role: "assistant", speaker_id: "odyssey", status: "completed", text: "¿Qué ha pasado? ¿Qué esperabas?"}]},
    requestProductResult: async () => { productCalls += 1; throw new Error("no AI runs when a review opens"); },
    notesController: {requestNotes: async ({operation, payload}) => {
      if (operation === "conversation_agent") return {kind: "conversation_agent", conversation_id: payload.conversation_id, agent: "odyssey", draft_id: null};
      if (operation !== "olimpo_agents") notesCalls.push({operation, payload}); // the mount reads the person's agents
      if (operation === "review_state") reviewState = payload.state;
      if (operation.startsWith("review_")) return {kind: operation, review: review()};
      throw new Error("unexpected notes call");
    }},
  });
  await openConversation(page);
  const answer = page.elements.conversation.children[1];
  const action = answer.querySelector(".message-review");
  assert.ok(action, "the action is on the assistant answer");
  assert.equal(answer.children.at(-1), action, "it is the last thing of the answer");
  assert.equal(action.textContent, "Notificar un problema");
  assert.match(action.getAttribute("aria-label"), /Notificar un problema\. ¿No era lo que esperabas\?/);
  assert.doesNotMatch(action.textContent, /viaje/i, "never confused with the message journey");
  assert.equal(action.children[0].tagName, "svg");
  assert.equal(page.elements.conversation.children[0].querySelector(".message-review"), null, "not on the user's message");
  action.click();
  for (let i = 0; i < 6; i += 1) await flush();
  assert.deepEqual(notesCalls[0], {operation: "review_open", payload: {request_id: "web-dinner", conversation_id: "main"}});
  assert.equal(productCalls, 0, "opening a review runs no request");
  const card = page.elements.conversation.children[0];
  assert.match(card.className, /review-case/);
  assert.match(card.textContent, /Caso en revisión/);
  assert.match(card.textContent, /Cena el sábado/);
  assert.match(card.textContent, /Anotado\./);
  assert.match(card.textContent, /Sábado 26/);
  assert.doesNotMatch(card.textContent, /note-7f3a9c1e|review-0a1b2c|web-dinner/, "no IDs are shown");
  assert.match(page.elements.conversation.children[1].textContent, /¿Qué ha pasado\? ¿Qué esperabas\?/);
  assert.equal(page.elements.conversation.children[1].querySelector(".message-review"), null, "no review of a review");
  assert.equal(page.elements.form.hidden, false, "the review thread takes the person's explanation");
  // Closing is the review's own state; the card says so.
  card.querySelector(".review-case-toggle").click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.deepEqual(notesCalls.find((call) => call.operation === "review_state").payload, {conversation_id: "review-0a1b2c", state: "closed"});
  assert.match(page.elements.conversation.children[0].textContent, /Revisión cerrada/);
  // Back to the exact message of the original thread, which is unchanged.
  page.elements.conversation.children[0].querySelector(".review-case-source").click();
  for (let i = 0; i < 6; i += 1) await flush();
  const original = page.elements.conversation.children.find((node) => node.dataset.requestId === "web-dinner" && node.className.includes("message-odyssey"));
  assert.ok(original, "the original thread is shown again");
  assert.match(original.className, /message-focus/);
  assert.equal(page.elements.conversation.children.length, 2, "the original conversation gained nothing");
  assert.equal(productCalls, 0);
});

test("once a review exists the action opens it, with its own words in each language", async () => {
  const conversations = [
    {conversation_id: "main", initial_message: "Cena el sábado", status: "completed"},
    {conversation_id: "review-0a1b2c", status: "completed", review: {conversation_id: "review-0a1b2c", source_conversation_id: "main", request_id: "web-dinner", title: "Cena el sábado", state: "open"}},
  ];
  const turns = [
    {request_id: "web-dinner", role: "user", text: "Cena el sábado"},
    {request_id: "web-dinner", role: "assistant", text: "Anotado."},
    {request_id: "web-other", role: "user", text: "Otra cosa"},
    {request_id: "web-other", role: "assistant", text: "Hecho."},
  ];
  const page = await mountApp({turns, conversations});
  await openConversation(page);
  const actions = page.elements.conversation.children.map((node) => node.querySelector(".message-review")).filter(Boolean);
  assert.deepEqual(actions.map((item) => item.textContent), ["Ver revisión", "Notificar un problema"]);
  assert.match(actions[0].getAttribute("aria-label"), /Abre la revisión que ya empezaste/);
  assert.match(actions[0].className, /is-existing/);
  for (const [language, created, existing] of [["ca", "Notifica un problema", "Obre la revisió"], ["fr", "Signaler un problème", "Ouvrir la révision"], ["en", "Report a problem", "Open the review"]]) {
    assert.equal(uiText("review.action", {}, {documentElement: {lang: language}}), created);
    assert.equal(uiText("review.openExisting", {}, {documentElement: {lang: language}}), existing);
    assert.notEqual(uiText("review.action", {}, {documentElement: {lang: language}}), uiText("journey.title", {}, {documentElement: {lang: language}}));
  }
});

function mountBoundHefesto({productResult}) {
  const notesCalls = [];
  const productMessages = [];
  const state = {agent: "hefesto"};
  const draft = {kind: "forge_load", draft_id: "forge-bound1", revision: 2, document: {types: []}, published_revision: null,
    history: [{role: "user", request_id: "hefesto-relay1", text: "Quiero una propiedad acompañantes en los viajes", relayed_from: "web-trip"},
      {role: "assistant", request_id: "hefesto-relay1", text: "Propongo «acompañantes».", changes: [], simulations: []}]};
  const mounted = mountApp({
    turns: [],
    conversations: [{conversation_id: "thread-trip", initial_message: "Quiero una propiedad acompañantes en los viajes", status: "completed"}],
    turnsByConversation: {"thread-trip": [
      {request_id: "web-trip", role: "user", text: "Quiero una propiedad acompañantes en los viajes"},
      {request_id: "web-trip", role: "assistant", text: "Soy Hefesto: esto es diseño de tus notas.", speaker_id: "hefesto", status: "completed"},
      {request_id: "hefesto-relay1", role: "assistant", text: "Propongo «acompañantes».", speaker_id: "hefesto", status: "completed"},
    ]},
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: `web-${productMessages.length + 1}`, conversationId}),
    requestProductResult: async ({submission}) => { productMessages.push(submission.request); return productResult(state); },
    notesController: {requestNotes: async ({operation, payload}) => {
      if (operation !== "olimpo_agents") notesCalls.push({operation, payload}); // the mount reads the person's agents
      if (operation === "conversation_agent") {
        if (payload.agent) state.agent = payload.agent;
        return {kind: "conversation_agent", conversation_id: payload.conversation_id, agent: state.agent, draft_id: "forge-bound1"};
      }
      return draft;
    }},
  });
  return {mounted, notesCalls, productMessages, state};
}

test("an ordinary conversation handed to Hefesto keeps talking to it after reload, through Odyssey's single entry", async () => {
  // User decisions 21/12/2026: any conversation starts with Odyssey and every message reaches it first;
  // the agent its plan chose is explicit state. A continuation stays with Hefesto on the same draft.
  const harness = mountBoundHefesto({productResult: () => ({request_id: "web-more", status: "completed", kind: "answer",
    message: "Sigo con ello.", speaker_id: "hefesto", presentations: [{text: "Sigo con ello.", unit_id: "0", speaker_id: "hefesto"}]})});
  const page = await harness.mounted;
  const {notesCalls} = harness;
  // Opening (as after a reload) reads the explicit agent state, no provider call.
  await openConversation(page, "thread-trip");
  for (let i = 0; i < 3; i += 1) await flush();
  assert.deepEqual(notesCalls[0], {operation: "conversation_agent", payload: {conversation_id: "thread-trip"}});
  assert.deepEqual(notesCalls[1], {operation: "forge_load", payload: {draft_id: "forge-bound1"}});
  const bar = page.elements.form.querySelector(".agent-bar");
  assert.ok(bar, "the composer says who is talking");
  assert.match(bar.textContent, /Hablando con Hefesto/);
  const before = notesCalls.length;
  page.elements.input.value = "Y que sea una lista de personas";
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(harness.productMessages.length, 1, "the message goes to Odyssey first");
  assert.equal(notesCalls.some((call) => call.operation === "forge_turn"), false, "never straight to Hefesto");
  const after = notesCalls.slice(before).map((call) => call.operation);
  assert.ok(after.includes("conversation_agent") && after.includes("forge_load"), "it follows Hefesto's new turn on the same draft");
  assert.ok(page.elements.form.querySelector(".agent-bar"), "still talking with Hefesto");
  // Back to Odyssey: explicit, durable, and the composer is Odyssey's again.
  page.elements.form.querySelector(".agent-bar-back").click();
  for (let i = 0; i < 3; i += 1) await flush();
  assert.ok(notesCalls.some((call) => call.operation === "conversation_agent" && call.payload.agent === "odyssey"), "the choice is saved");
  assert.equal(page.elements.form.querySelector(".agent-bar"), null);
  assert.equal(page.elements.form.querySelector(".hefesto-vault"), null);
});

test("a message Odyssey's plan keeps for itself brings the conversation back from Hefesto", async () => {
  const harness = mountBoundHefesto({productResult: (state) => {
    state.agent = "odyssey"; // what the runtime records when no unit goes to Hefesto
    return {request_id: "web-note", status: "completed", kind: "acknowledgement", message: "He registrado el cine con Laia."};
  }});
  const page = await harness.mounted;
  await openConversation(page, "thread-trip");
  for (let i = 0; i < 3; i += 1) await flush();
  assert.ok(page.elements.form.querySelector(".agent-bar"));
  page.elements.input.value = "Apunta que el sábado fui al cine con Laia";
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(harness.productMessages.length, 1);
  assert.equal(page.elements.form.querySelector(".agent-bar"), null, "Odyssey is talking again");
  assert.equal(harness.notesCalls.some((call) => call.operation === "conversation_agent" && call.payload.agent), false,
    "the return is the plan's, not a click");
});

test("a Hefesto conversation opens in the chat view with its bubbles and its composer talks to Hefesto", async () => {
  const notesCalls = [];
  let productCalls = 0;
  const draft = {kind: "forge_load", draft_id: "forge-9", revision: 3, document: {types: []}, published_revision: null,
    history: [{role: "user", request_id: "hefesto-r1", text: "Vull participants"},
      {role: "assistant", request_id: "hefesto-r1", text: "Proposo participants.", changes: [], simulations: []}]};
  const page = await mountApp({
    turns: [],
    conversations: [{conversation_id: "hefesto-forge-9", initial_message: "Vull participants", status: "completed", has_conversational_support: true, last_speaker_id: "hefesto"}],
    turnsByConversation: {"hefesto-forge-9": [
      {request_id: "hefesto-welcome", role: "assistant", text: "Soc Hefest.", speaker_id: "hefesto", status: "completed"},
      {request_id: "hefesto-r1", role: "user", text: "Vull participants"},
      {request_id: "hefesto-r1", role: "assistant", text: "Proposo participants.", speaker_id: "hefesto", status: "completed"},
    ]},
    requestProductResult: async () => { productCalls += 1; throw new Error("Hefesto messages never go to the product pipeline"); },
    notesController: {requestNotes: async ({operation, payload}) => {
      if (operation !== "olimpo_agents") notesCalls.push({operation, payload}); // the mount reads the person's agents
      if (operation === "forge_turn") return {kind: "forge_turn", state: "running", assistant_text: "", draft};
      return draft;
    }},
  });
  await openConversation(page, "hefesto-forge-9");
  const bubbles = page.elements.conversation.children.filter((node) => String(node.className).includes("message-"));
  assert.deepEqual(bubbles.map((node) => node.dataset.speakerId), ["hefesto", "user", "hefesto"]);
  assert.equal(bubbles[2].querySelector(".message-hefesto"), null, "no «improve with Hefesto» on Hefesto itself");
  assert.equal(page.elements.form.hidden, false, "the composer stays available");
  assert.equal(notesCalls[0].operation, "forge_load");
  page.elements.input.value = "I també la data";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  const turn = notesCalls.find((call) => call.operation === "forge_turn");
  assert.equal(turn.payload.draft_id, "forge-9");
  assert.equal(turn.payload.message, "I també la data");
  assert.match(turn.payload.request_id, /^hefesto-[0-9a-f]{16}$/);
  assert.equal(productCalls, 0);
});

const FOLLOW_PENDING = {state: "pending", pending_references: 2, pending_groups: 1, reasons: ["references"], derivable: true};
const FOLLOW_RESOLVED = {state: "resolved", pending_references: 0, pending_groups: 0, reasons: [], derivable: true};
const FOLLOW_CLOSED = {state: "closed", pending_references: 2, pending_groups: 1, reasons: [], derivable: true};

test("follow-up marks differ by shape and say their state, apart from the technical donut", () => {
  globalThis.document = {documentElement: {lang: "es"}};
  const doc = {createElement: (tag) => new FakeElement(tag)};
  const t = (key, values) => uiText(key, values, globalThis.document);
  const pending = createFollowUpMark(doc, FOLLOW_PENDING, t);
  assert.equal(pending.className, "follow-up-mark is-pending");
  assert.equal(pending.getAttribute("role"), "img");
  assert.equal(pending.getAttribute("aria-label"), "Seguimiento: pendiente · 2 referencias sin resolver · 1 grupo con miembros sin confirmar");
  assert.equal(createFollowUpMark(doc, FOLLOW_RESOLVED, t).className, "follow-up-mark is-resolved");
  assert.equal(createFollowUpMark(doc, FOLLOW_CLOSED, t).getAttribute("aria-label").startsWith("Seguimiento: cerrado"), true);
  // An older conversation whose facts cannot be read again shows only its technical state.
  assert.equal(createFollowUpMark(doc, {...FOLLOW_RESOLVED, state: "unknown", derivable: false}, t), null);
  assert.equal(createFollowUpMark(doc, undefined, t), null);
  globalThis.document = {documentElement: {lang: "en"}};
  assert.equal(createFollowUpMark(doc, {...FOLLOW_RESOLVED, state: "pending", reasons: ["agent"]}, t).getAttribute("aria-label"), "Follow-up: pending · the agent awaits your reply");
});

test("the thread control opens a keyboard menu, says closing confirms nothing, and toggles state", async () => {
  globalThis.document = {documentElement: {lang: "es"}};
  const doc = {createElement: (tag) => new FakeElement(tag)};
  const t = (key, values) => uiText(key, values, globalThis.document);
  const calls = [];
  let shown = 0;
  const control = createFollowUpControl({document: doc, followUp: FOLLOW_PENDING, t, onState: async (state) => calls.push(state), onShowPending: () => { shown += 1; }});
  const [toggle, menu] = control.children;
  assert.equal(toggle.tagName, "button");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");
  assert.equal(menu.hidden, true);
  toggle.click();
  assert.equal(toggle.getAttribute("aria-expanded"), "true");
  assert.equal(menu.hidden, false);
  assert.deepEqual(menu.children.map((item) => item.textContent), [
    "Seguimiento: pendiente · 2 referencias sin resolver · 1 grupo con miembros sin confirmar",
    "Ver pendientes", "Cerrar seguimiento", "Cerrar no confirma ninguna referencia.",
  ]);
  control.emit("keydown", {key: "Escape"});
  assert.equal(menu.hidden, true);
  toggle.click();
  menu.children[1].click();
  assert.equal(shown, 1);
  toggle.click();
  menu.children[2].click();
  await flush();
  assert.deepEqual(calls, ["closed"]);
  const closed = createFollowUpControl({document: doc, followUp: FOLLOW_CLOSED, t, onState: async (state) => calls.push(state)});
  closed.children[0].click();
  assert.deepEqual(closed.children[1].children.map((item) => item.textContent).slice(1), ["Reabrir seguimiento"]);
  closed.children[1].children[1].click();
  await flush();
  assert.deepEqual(calls, ["closed", "open"]);
});

test("Activos keeps a completed write with grey references, and leaves closed or resolved ones out", async () => {
  const page = await mountApp({turns: [], conversations: [
    {conversation_id: "thread-grey", initial_message: "Playa con mi familia", status: "completed", created_at: "2026-12-22T10:00:00Z", follow_up: FOLLOW_PENDING},
    {conversation_id: "thread-done", initial_message: "Cena con Leo", status: "completed", created_at: "2026-12-22T09:00:00Z", follow_up: FOLLOW_RESOLVED},
    {conversation_id: "thread-closed", initial_message: "Viaje", status: "completed", created_at: "2026-12-22T08:00:00Z", follow_up: FOLLOW_CLOSED},
    {conversation_id: "thread-old", initial_message: "Antigua", status: "completed", created_at: "2026-12-01T08:00:00Z", follow_up: {...FOLLOW_RESOLVED, state: "unknown", derivable: false}},
  ]});
  const ids = () => page.elements.feed.children.map((card) => card.dataset.conversationId);
  page.elements.conversationFilter.value = "active"; page.elements.conversationFilter.emit("change");
  assert.deepEqual(ids(), ["thread-grey"]);
  page.elements.conversationFilter.value = "completed"; page.elements.conversationFilter.emit("change");
  assert.deepEqual(ids(), ["thread-done", "thread-closed", "thread-old"]);
  page.elements.conversationFilter.value = "all"; page.elements.conversationFilter.emit("change");
  const card = page.elements.feed.children[0];
  const badge = card.querySelector(".follow-up-badge");
  assert.equal(badge.dataset.followUp, "pending");
  assert.equal(badge.tagName.toLowerCase(), "button");
  page.elements.threadView.hidden = true;
  badge.click();
  await flush();
  assert.equal(page.elements.threadView.hidden, false, "the badge opens its thread");
  assert.equal(badge.querySelector(".follow-up-badge-text").textContent, "pendiente");
  assert.ok(badge.getAttribute("aria-label").startsWith("Seguimiento: pendiente"));
  assert.equal(card.querySelector(".feed-donut"), null, "only the follow-up is drawn");
  assert.equal(card.dataset.technicalState, "completed", "the technical state is kept, not drawn");
  assert.equal(page.elements.feed.children[1].querySelector(".follow-up-badge").dataset.followUp, "resolved");
  assert.ok(card.querySelector(".feed-meta").textContent.includes("2 referencias sin resolver"));
  assert.equal(page.elements.feed.children[3].querySelector(".follow-up-badge"), null);
});

test("the open thread shows its follow-up, closes it, and refreshes after notes change elsewhere", async () => {
  const followUps = {"thread-grey": FOLLOW_PENDING};
  const notesCalls = [];
  const page = await mountApp({
    turns: [], followUps,
    turnsByConversation: {"thread-grey": [{request_id: "r1", role: "user", text: "Playa con mi familia"}, {request_id: "r1", role: "assistant", text: "Guardado.", status: "completed"}]},
    // The server derives the listed follow-up again on every list, like the load.
    conversations: [{conversation_id: "thread-grey", initial_message: "Playa con mi familia", status: "completed", created_at: "2026-12-22T10:00:00Z", get follow_up() { return followUps["thread-grey"]; }}],
    notesController: {requestNotes: async ({operation, payload}) => {
      notesCalls.push({operation, payload});
      if (operation === "follow_up") { followUps["thread-grey"] = FOLLOW_CLOSED; return {kind: "follow_up", conversation_id: payload.conversation_id, follow_up: FOLLOW_CLOSED}; }
      if (operation === "conversation_agent") return {kind: "conversation_agent", conversation_id: payload.conversation_id, agent: "odyssey", draft_id: null};
      throw new Error("unexpected");
    }},
  });
  await openConversation(page, "thread-grey");
  const toggle = () => page.elements.threadFollowUp.querySelector(".follow-up-toggle");
  assert.equal(toggle().dataset.followUp, "pending");
  toggle().click();
  page.elements.threadFollowUp.querySelector(".follow-up-state").click();
  await flush(); await flush();
  assert.deepEqual(notesCalls.filter((item) => item.operation === "follow_up"), [{operation: "follow_up", payload: {conversation_id: "thread-grey", state: "closed"}}]);
  assert.equal(toggle().dataset.followUp, "closed");
  // A reference resolved from Notes: the thread reads its follow-up again without a reload.
  followUps["thread-grey"] = FOLLOW_RESOLVED;
  page.document.dispatchEvent(new CustomEvent("odyssey:notes-mutated", {detail: {source: "notes"}}));
  await flush(); await flush();
  assert.equal(toggle().dataset.followUp, "resolved");
  const loads = page.conversationOperations.filter((item) => item.operation === "load" && item.payload.limit === 1);
  assert.equal(loads.length, 1);
  // A new message thread: the previous thread's mark goes away with it.
  page.elements.newRequest.click();
  await flush();
  assert.equal(page.elements.threadFollowUp.children.length, 0);
});

test("Olimpo shows the native agents read-only, Quirón as a personal template and a new-agent card that opens Gaia", async () => {
  const page = await mountApp({turns: []});
  page.elements.olimpoTab.click();
  await flush();
  const surface = page.elements.olimpo;
  assert.equal(surface.hidden, false);
  assert.equal(page.elements.notes.hidden, true);
  assert.equal(page.elements.olimpoTab.getAttribute("aria-current"), "page");
  const cards = surface.querySelectorAll(".olimpo-card").filter(card => card.dataset.agent);
  assert.deepEqual(cards.map(card => card.dataset.agent), [...NATIVE_AGENTS, ...PERSONAL_AGENTS].map(agent => agent.id));
  assert.deepEqual(cards.map(card => card.dataset.agent), ["hermes", "hades", "cronos", "iris", "atenea", "hefesto", "gaia", "mnemosyne", "quiron"]);
  // Native cards only open a read-only sheet; the one other control creates an agent with Gaia.
  const enabled = surface.querySelectorAll("button").filter(button => !button.disabled);
  assert.equal(enabled.length, cards.length + 1);
  assert.ok(enabled.filter(button => !button.className.includes("olimpo-new")).every(button => button.className === "olimpo-card-open"));
  const create = surface.querySelector(".olimpo-new");
  assert.equal(create.disabled, false);
  assert.match(create.textContent, /Crear con Gaia/);
  // Every card shows its approved sculpture (card composition, local same-origin file).
  const sources = cards.map(card => card.querySelector("img")?.src);
  // Mnemósine (26/12) has no approved sculpture yet: her card shows the pending icon, no image.
  assert.deepEqual(sources, ["hermes", "hades", "cronos", "iris", "atenea", "hefesto", "gaia", "mnemosyne", "quiron"].map(name => `./portraits/${name}.webp`));
  // Hermes keeps the mythological reference in the compact role and in the full description.
  const hermes = cards.find(card => card.dataset.agent === "hermes");
  assert.match(hermes.textContent, /Hades|Hadès/);
  assert.match(hermes.title, /(Hades|Hadès).*(memoria|memory|mémoire|memòria)/);
  // Quirón (v1, 28/12) is a personal template: its card is personal, activated from its sheet.
  const quiron = cards.find(card => card.dataset.agent === "quiron");
  assert.match(quiron.querySelector(".olimpo-badge").textContent, /Personal/);
});

test("native template activation keeps its definition fixed, asks consent for permissions and leaves Gaia for custom agents", async () => {
  const backend = fakeOlimpoBackend();
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  await flush();
  const surface = page.elements.olimpo;
  surface.querySelectorAll(".olimpo-card").find(card => card.dataset.agent === "quiron").querySelector(".olimpo-card-open").click();
  surface.querySelector(".olimpo-sheet-action").click();
  await flush(); await flush();
  const activation = surface.querySelector(".gaia-panel");
  assert.equal(activation.dataset.nativeTemplate, "quiron");
  assert.equal(surface.querySelector(".gaia-chat"), null);
  assert.equal(surface.querySelector(".gaia-composer"), null);
  assert.match(activation.textContent, /Acompañar el aprendizaje definido por la persona/);
  assert.match(activation.textContent, /No redefinir esta misión/);
  assert.equal(surface.querySelector(".agent-template-definition")?.textContent, "Quirón");
  assert.ok(surface.querySelector("img").src.endsWith("/portraits/quiron.webp"));
  assert.equal(activation.querySelectorAll(".gaia-permission").length, 3);
  assert.equal(activation.querySelectorAll(".gaia-permission").find(row => row.dataset.capability === "reminders.create").querySelector("select").value, "propose");
  assert.equal(backend.calls.filter(call => call.operation === "gaia_save").length, 0);
  const activate = activation.querySelector(".gaia-primary");
  assert.equal(activate.textContent, "Activar Quirón");
  activate.click();
  await flush();
  assert.equal(backend.calls.filter(call => call.operation === "gaia_save").length, 0);
  const consentView = surface.querySelector(".gaia-panel");
  consentView.querySelector(".gaia-consent").querySelectorAll("input").forEach(box => { box.checked = true; });
  consentView.querySelector(".gaia-primary").click();
  await flush(); await flush();
  const saved = backend.calls.find(call => call.operation === "gaia_save");
  assert.ok(saved, JSON.stringify(backend.calls.map(call => call.operation)));
  assert.equal(saved.payload.consent.accepted, true);
  assert.equal(saved.payload.consent.permissions_digest, "digest-1");
  assert.equal(backend.calls.some(call => call.operation === "gaia_turn"), false);

  surface.querySelector(".olimpo-sheet-back").click();
  await flush();
  surface.querySelector(".olimpo-new").click();
  await flush(); await flush();
  assert.ok(surface.querySelector(".gaia-chat"));
  assert.ok(surface.querySelector(".gaia-composer"));
});

function fakeOlimpoBackend() {
  // In-memory stand-in for the runtime's Olimpo operations; the digest is opaque to the page.
  const calls = [];
  const capabilities = [
    {id: "notes.read", kind: "tool", effect: "read", modes: ["off", "consult"]},
    {id: "reminders.create", kind: "tool", effect: "bounded_write", modes: ["off", "propose", "autonomous"], limits: {max_per_day: {min: 1, max: 10, default: 3}}},
    {id: "delegate.hefesto.schema", kind: "delegation", effect: "schema_proposal", modes: ["off", "propose"], specialist: "hefesto", separate_approval: "schema_publication"},
  ];
  const off = () => Object.fromEntries(capabilities.map(c => [c.id, {mode: "off"}]));
  let draft = null;
  let agents = [];
  let memory = {revision: 0, entries: []};
  const chatTurns = [{role: "assistant", text: "Soy Euterpe. Te acompaño en tu práctica de piano.", speaker_id: "pa-0123456789abcdef"}];
  let proposals = [];
  let delegatedActions = [];
  let visuals = [];
  const view = () => ({...draft, capabilities, permissions_digest: `digest-${draft.revision}`, autonomous: Object.entries(draft.permissions).filter(([, g]) => g.mode === "autonomous").map(([id]) => id)});
  const handle = async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "conversation_agent") return {kind: "conversation_agent", conversation_id: payload.conversation_id, agent: "odyssey", draft_id: null};
    if (operation === "olimpo_agents") return {kind: operation, agents, capabilities};
    if (operation === "gaia_begin") {
      const native = payload.template_id === "quiron";
      draft = {draft_id: payload.draft_id, revision: 1, state: "drafting", agent_id: null,
        ...(native ? {template_id: "quiron"} : {}),
        definition: native
          ? {name: "Quirón", description: "Tu guía de aprendizaje.", mission: "Acompañar el aprendizaje definido por la persona.", instructions: "No redefinir esta misión.", portrait: {kind: "native", id: "quiron"}}
          : {name: "", description: "", mission: "", instructions: "", portrait: {kind: "placeholder", accent: "sage"}},
        permissions: off(), proposed_permissions: [], simulations: [], history: []};
      if (native) draft.permissions["reminders.create"] = {mode: "propose"};
      return {kind: operation, draft: view(), conversation_id: native ? null : `gaia-${payload.draft_id}`};
    }
    if (payload.expected_revision !== undefined && draft && operation.startsWith("gaia_") && payload.expected_revision !== draft.revision) throw new Error("stale");
    if (operation === "gaia_turn") {
      draft.history.push({role: "user", text: payload.message}, {role: "assistant", text: "Te propongo a Euterpe."});
      draft.definition = {...draft.definition, name: "Euterpe", mission: "Practicar piano."};
      draft.proposed_permissions = [{capability_id: "reminders.create", mode: "autonomous", reason: "Sesiones."}];
      draft.revision += 1;
      return {kind: operation, draft: {...view(), name_suggestions: ["Euterpe", "Orfeo"]}};
    }
    if (operation === "gaia_update") { if (payload.permissions) draft.permissions = {...off(), ...payload.permissions}; if (payload.definition) draft.definition = {...draft.definition, ...payload.definition}; draft.simulations = []; draft.revision += 1; return {kind: operation, draft: view()}; }
    if (operation === "gaia_simulate") {
      draft.simulations = [{effects: "none", capabilities: capabilities.map(c => ({capability_id: c.id, decision: {off: "not_granted", consult: "consult", propose: "proposal", autonomous: "autonomous"}[draft.permissions[c.id].mode], executor_exists: true})), scenarios: [{request: "Recuérdame practicar el jueves", capability_id: "reminders.create", decision: "autonomous"}]}];
      draft.revision += 1; return {kind: operation, draft: view()};
    }
    if (operation === "gaia_save") {
      if (payload.consent.permissions_digest !== `digest-${draft.revision}` || payload.consent.accepted !== true) throw new Error("consent");
      const agent = {agent_id: "pa-0123456789abcdef", revision: 1, ...draft.definition, ...(draft.template_id ? {template_id: draft.template_id} : {}), permissions: draft.permissions, consent: payload.consent, permission_history: [{at: "2026-12-23T10:00:00Z", by: "user", via: draft.template_id ? "sheet" : "gaia", changes: [{capability_id: "reminders.create"}]}]};
      agents = [agent]; draft.state = "saved"; draft.revision += 1;
      return {kind: operation, agent, draft: view()};
    }
    if (operation === "agent_memory") {
      if (payload.action === "add") memory = {revision: memory.revision + 1, entries: [...memory.entries, {id: "m-1", kind: payload.kind, text: payload.text, source: "user", status: "active"}]};
      return {kind: operation, memory};
    }
    if (operation === "personal_agent_permissions") { agents[0] = {...agents[0], revision: agents[0].revision + 1, permissions: {...off(), ...payload.permissions}}; return {kind: operation, agent: agents[0]}; }
    if (operation === "agent_chat_begin") return {kind: operation, conversation_id: `agent-${payload.agent_id}`, agent: agents[0], turns: chatTurns, journal: {revision: 1, proposals, actions: delegatedActions, visuals}};
    if (operation === "agent_chat_turn") {
      chatTurns.push({role: "user", text: payload.message}, {role: "assistant", text: "Claro.\n\nPropuesta de recordatorio, pendiente de tu confirmación: practicar (25/12/2026 18:00).", speaker_id: payload.agent_id});
      if (payload.message.startsWith("iris")) {
        visuals = [{visual_id: "v-1", state: "ready", title: "Prácticas", request: "prácticas por semana", chart: {chart: {type: "bar", title: "Prácticas", x_column: "w", value_column: "n"}, columns: ["w", "n"], rows: [["s1", 2]], state: "ready"}}];
        proposals = [];
      } else proposals = payload.message.startsWith("atenea")
        ? [{proposal_id: "p-3", kind: "delegation", capability_id: "delegate.atenea.support", specialist: "Atenea", addressed_agent: "athena_guide", separate_approval: "github_submission", request: "¿Cómo comparto una nota?", status: "pending"}]
        : payload.message.startsWith("tarea")
        ? [{proposal_id: "p-2", kind: "delegation", capability_id: "tasks.create", specialist: "Hermes", request: "Crea una tarea: repasar el preludio", status: "pending"}]
        : [{proposal_id: "p-1", spec: {text: "practicar", anchor: {kind: "absolute", at: "2026-12-25T18:00:00+01:00"}}, status: "pending"}];
      return {kind: operation, conversation_id: `agent-${payload.agent_id}`, turn: {answer: chatTurns.at(-1).text, outcomes: []}, journal: {revision: 2, proposals, actions: [], visuals}};
    }
    if (operation === "agent_chat_decide" && payload.proposal_id === "p-3") {
      proposals = [];
      const delegation = {conversation_id: "thread-3333333333333333333333333333aaaa", request_id: "delegation-333333333333333333333333", message: "¿Cómo comparto una nota?", specialist: "Atenea", addressed_agent: "athena_guide"};
      return {kind: operation, proposal: {proposal_id: payload.proposal_id, status: "accepted"}, journal: {revision: 3, proposals, actions: []}, delegation};
    }
    if (operation === "agent_chat_decide" && payload.proposal_id === "p-2") {
      proposals = [];
      const delegation = {conversation_id: "thread-0123456789abcdef0123456789abcdef", request_id: "delegation-0123456789abcdef01234567", message: "Crea una tarea: repasar el preludio", specialist: "Hermes"};
      delegatedActions = [{capability_id: "tasks.create", decision: "confirmed_by_user", outcome: "delegated", conversation_id: delegation.conversation_id}];
      return {kind: operation, proposal: {proposal_id: payload.proposal_id, status: "accepted"}, journal: {revision: 3, proposals, actions: delegatedActions}, delegation};
    }
    if (operation === "agent_chat_decide") { proposals = []; chatTurns.push({role: "assistant", text: "Te lo recordaré: practicar.", speaker_id: payload.agent_id}); return {kind: operation, proposal: {proposal_id: payload.proposal_id, status: "accepted"}, journal: {revision: 3, proposals, actions: []}}; }
    throw new Error(`unexpected ${operation}`);
  };
  // #190: the agent's thread is an ordinary conversation; the page loads its turns as any other.
  return {calls, handle, chatTurns, threads: {"agent-pa-0123456789abcdef": chatTurns}};
}

const find = (root, ...selectors) => selectors.reduce((node, selector) => node?.querySelector(selector) ?? null, root);

test("Gaia defines, simulates and saves a personal agent only with explicit consent; its sheet shows permissions and memory", async () => {
  const backend = fakeOlimpoBackend();
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  surface.querySelector(".olimpo-new").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const panel = () => surface.querySelector(".gaia-panel");
  assert.ok(panel(), "the new-agent card opens Gaia's panel");
  assert.match(panel().querySelector(".gaia-chat").textContent, /Soy Gaia/);
  const begin = backend.calls.find(call => call.operation === "gaia_begin");
  assert.match(begin.payload.draft_id, /^gaia-[0-9a-f]+$/);
  // A message to Gaia: she drafts the profile and proposes; permissions stay off.
  find(panel(), ".gaia-composer", "textarea").value = "Quiero practicar piano";
  panel().querySelector(".gaia-composer").emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(panel().querySelectorAll("input").find(input => input.name === "name").value, "Euterpe");
  const reminders = panel().querySelectorAll(".gaia-permission").find(row => row.dataset.capability === "reminders.create");
  assert.equal(reminders.querySelector("select").value, "off");
  assert.match(reminders.querySelector(".gaia-proposal").textContent, /Gaia propone: Autónomo/);
  // The person applies the proposal and saves permissions; then simulates without effects.
  find(reminders, ".gaia-proposal", ".gaia-chip").click();
  find(panel(), ".gaia-permissions").querySelectorAll(".gaia-secondary").at(-1).click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.deepEqual(backend.calls.find(call => call.operation === "gaia_update").payload.permissions, {"reminders.create": {mode: "autonomous", limits: {max_per_day: 3}}});
  find(panel(), ".gaia-simulation", ".gaia-secondary").click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.match(panel().querySelector(".gaia-simulation").textContent, /no se ha ejecutado nada/);
  assert.match(panel().querySelector(".gaia-simulation").textContent, /Recuérdame practicar el jueves/);
  // Saving needs both checks: the general consent and the named autonomous one.
  const checks = find(panel(), ".gaia-consent").querySelectorAll("input");
  assert.equal(checks.length, 2);
  assert.match(panel().querySelector(".gaia-consent").textContent, /Euterpe actúe sin preguntarme en «Crear recordatorios» \(máximo 3 al día\)/);
  panel().querySelector(".gaia-primary").click();
  await flush();
  assert.equal(backend.calls.some(call => call.operation === "gaia_save"), false, "no save without consent");
  for (const box of checks) box.checked = true;
  panel().querySelector(".gaia-primary").click();
  for (let i = 0; i < 6; i += 1) await flush();
  const save = backend.calls.find(call => call.operation === "gaia_save");
  assert.deepEqual(save.payload.consent, {accepted: true, permissions_digest: "digest-4", autonomous: ["reminders.create"]});
  // The saved agent's sheet: permissions it can only lower here, its trace and its own memory.
  const sheet = surface.querySelector(".personal-sheet");
  assert.ok(sheet, "saving opens the agent's sheet");
  assert.match(sheet.textContent, /Euterpe/);
  assert.match(sheet.querySelector(".olimpo-sheet-action").textContent, /Hablar con Euterpe/);
  assert.equal(sheet.querySelector(".olimpo-sheet-action").dataset.action, "talk");
  // #190: the everyday sheet holds its conversations; permissions and memory are its settings.
  assert.equal(sheet.dataset.view, "today");
  assert.equal(sheet.querySelector(".gaia-permission"), null);
  assert.ok(sheet.querySelector(".personal-new-conversation"));
  sheet.querySelector(".personal-view-toggle").click();
  await flush();
  const settings = surface.querySelector(".personal-sheet");
  assert.equal(settings.dataset.view, "settings");
  const lower = find(settings, ".gaia-permission", "select");
  assert.deepEqual(lower.children.map(option => option.value), ["off", "propose", "autonomous"]);
  assert.match(settings.textContent, /No son notas de Hades/);
  find(settings, ".memory-add", "input").value = "Prefiere sesiones cortas.";
  settings.querySelector(".memory-add").emit("submit", {preventDefault() {}});
  for (let i = 0; i < 6; i += 1) await flush();
  assert.match(surface.querySelector(".personal-sheet").textContent, /Prefiere sesiones cortas\./);
  assert.match(surface.querySelector(".personal-sheet").textContent, /Escrito por ti/);
  // Revoking from the sheet needs no consent.
  find(surface, ".personal-sheet", ".gaia-permission", "select").value = "off";
  find(surface, ".personal-sheet", ".gaia-permission", "select").emit("change");
  for (let i = 0; i < 4; i += 1) await flush();
  assert.deepEqual(backend.calls.find(call => call.operation === "personal_agent_permissions").payload.permissions, {});
  assert.equal(backend.calls.some(call => ["forge_turn", "query"].includes(call.operation)), false, "no other agent or note operation ran");
});

test("A saved personal agent talks in its own thread, in the ordinary chat, from its sheet or «@Name»; proposals wait for the person", async () => {
  const backend = fakeOlimpoBackend();
  let productCalls = 0;
  const page = await mountApp({turns: [], turnsByConversation: backend.threads, notesController: {requestNotes: backend.handle},
    requestProductResult: async () => { productCalls += 1; throw new Error("Hermes must not receive «@Euterpe»"); }});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  // Create and save Euterpe through the same Gaia flow (proposals stay proposals).
  surface.querySelector(".olimpo-new").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const gaia = () => surface.querySelector(".gaia-panel");
  find(gaia(), ".gaia-composer", "textarea").value = "Quiero practicar piano";
  gaia().querySelector(".gaia-composer").emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  for (const box of find(gaia(), ".gaia-consent").querySelectorAll("input")) box.checked = true;
  gaia().querySelector(".gaia-primary").click();
  for (let i = 0; i < 6; i += 1) await flush();
  // «Hablar con Euterpe» opens its thread in the ordinary chat (#190): the fixed welcome in its
  // own name, its scope, and the ordinary composer, which writes to Euterpe, never to Hermes.
  assert.equal(surface.querySelector(".agent-chat-panel"), null);
  find(surface, ".personal-sheet", ".olimpo-sheet-action").click();
  for (let i = 0; i < 6; i += 1) await flush();
  const chat = () => page.elements.conversation;
  assert.match(chat().textContent, /Soy Euterpe/);
  const welcome = chat().querySelectorAll(".message").find(node => node.dataset.speakerId === "pa-0123456789abcdef");
  assert.ok(welcome, "the agent speaks with its own identity");
  assert.equal(welcome.querySelector(".speaker-name").textContent, "Euterpe");
  assert.match(chat().querySelector(".agent-chat-scope").textContent, /Solo actúa cuando le escribes/);
  assert.equal(page.elements.form.hidden, false);
  // The composer names the agent (and hides the photo buttons: only Hermes receives photos).
  assert.equal(page.elements.input.placeholder, "Escribe a Euterpe…");
  page.elements.input.value = "Recuérdame practicar mañana a las 18";
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  const turn = backend.calls.find(call => call.operation === "agent_chat_turn");
  assert.equal(turn.payload.agent_id, "pa-0123456789abcdef");
  assert.equal(turn.payload.conversation_id, "agent-pa-0123456789abcdef");
  assert.equal(turn.payload.language, "es");
  assert.match(turn.payload.request_id, /^agent-[0-9a-f]+$/);
  assert.match(chat().textContent, /pendiente de tu confirmación/);
  const proposal = chat().querySelector(".agent-proposal");
  assert.equal(proposal.dataset.proposalId, "p-1");
  proposal.querySelector(".gaia-primary").click();
  for (let i = 0; i < 6; i += 1) await flush();
  assert.deepEqual(backend.calls.find(call => call.operation === "agent_chat_decide").payload, {agent_id: "pa-0123456789abcdef", proposal_id: "p-1", decision: "accept", language: "es"});
  assert.equal(chat().querySelector(".agent-proposal"), null);
  assert.match(chat().textContent, /Te lo recordaré: practicar/);
  // Typing «@Eu» suggests Euterpe (a personal agent) beside Odyssey's own agents.
  page.elements.form.append(page.elements.input);
  page.elements.input.value = "@Eu";
  page.elements.input.emit("input");
  const personalOption = page.elements.form.querySelectorAll(".mention-option").find(option => option.dataset.personal === "true");
  assert.equal(personalOption?.dataset.agent, "pa-0123456789abcdef");
  personalOption.click();
  assert.equal(page.elements.input.value, "@Euterpe ");
  // «@Euterpe …» in the main composer goes to Euterpe's own thread, not to Hermes.
  page.elements.input.value = "@euterpe recuérdame la escala el viernes";
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 6; i += 1) await flush();
  const routed = backend.calls.filter(call => call.operation === "agent_chat_turn").at(-1);
  assert.equal(routed.payload.message, "recuérdame la escala el viernes");
  assert.equal(productCalls, 0, "Hermes received nothing");
  assert.equal(backend.calls.some(call => ["forge_turn", "query"].includes(call.operation)), false);
});

test("A confirmed request for Hermes is sent once, as the person's own message, to a new conversation", async () => {
  const backend = fakeOlimpoBackend();
  const sent = [];
  const page = await mountApp({turns: [], turnsByConversation: backend.threads, notesController: {requestNotes: backend.handle},
    requestProductResult: async ({submission, conversationId}) => { sent.push({submission, conversationId}); return {status: "completed", reply: "Hecho."}; }});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  surface.querySelector(".olimpo-new").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const gaia = () => surface.querySelector(".gaia-panel");
  find(gaia(), ".gaia-composer", "textarea").value = "Quiero practicar piano";
  gaia().querySelector(".gaia-composer").emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  for (const box of find(gaia(), ".gaia-consent").querySelectorAll("input")) box.checked = true;
  gaia().querySelector(".gaia-primary").click();
  for (let i = 0; i < 6; i += 1) await flush();
  find(surface, ".personal-sheet", ".olimpo-sheet-action").click();
  for (let i = 0; i < 6; i += 1) await flush();
  const chat = () => page.elements.conversation;
  page.elements.input.value = "tarea: repasar el preludio";
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  // The card shows the exact request; nothing is sent before the person confirms.
  const proposal = chat().querySelector(".agent-proposal");
  assert.equal(proposal.dataset.operation, "delegation");
  assert.equal(proposal.querySelector(".agent-proposal-request").textContent, "Crea una tarea: repasar el preludio");
  assert.match(proposal.querySelector(".gaia-primary").textContent, /Enviar a Hermes/);
  assert.equal(sent.length, 0);
  proposal.querySelector(".gaia-primary").click();
  for (let i = 0; i < 8; i += 1) await flush();
  assert.equal(sent.length, 1, "the approved request is delivered once");
  assert.equal(sent[0].submission.request, "Crea una tarea: repasar el preludio");
  assert.equal(sent[0].submission.requestId, "delegation-0123456789abcdef01234567");
  assert.equal(sent[0].conversationId, "thread-0123456789abcdef0123456789abcdef");
});

test("Atenea gets the confirmed request by explicit selection, and Iris's real chart appears in the agent's thread", async () => {
  const backend = fakeOlimpoBackend();
  const sent = [];
  const page = await mountApp({turns: [], turnsByConversation: backend.threads, notesController: {requestNotes: backend.handle},
    requestProductResult: async ({submission, conversationId}) => { sent.push({submission, conversationId}); return {status: "completed", reply: "Hecho."}; }});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  surface.querySelector(".olimpo-new").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const gaia = () => surface.querySelector(".gaia-panel");
  find(gaia(), ".gaia-composer", "textarea").value = "Quiero practicar piano";
  gaia().querySelector(".gaia-composer").emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  for (const box of find(gaia(), ".gaia-consent").querySelectorAll("input")) box.checked = true;
  gaia().querySelector(".gaia-primary").click();
  for (let i = 0; i < 6; i += 1) await flush();
  find(surface, ".personal-sheet", ".olimpo-sheet-action").click();
  for (let i = 0; i < 6; i += 1) await flush();
  const chat = () => page.elements.conversation;
  const say = async (text) => { page.elements.input.value = text; page.elements.form.emit("submit", {preventDefault() {}}); for (let i = 0; i < 4; i += 1) await flush(); };
  await say("iris: prácticas por semana");
  const relay = chat().querySelector(".agent-relay");
  assert.equal(relay?.dataset.specialist, "iris");
  assert.match(relay.textContent, /Iris ha preparado esta visualización/);
  assert.equal(sent.length, 0, "consulting Iris sends nothing to a conversation");
  await say("atenea: ¿cómo comparto una nota?");
  const card = chat().querySelector(".agent-proposal");
  assert.equal(card.dataset.specialist, "athena_guide");
  assert.match(card.textContent, /Petición para Atenea/);
  assert.match(card.querySelector(".agent-proposal-approval").textContent, /enviar a GitHub/);
  card.querySelector(".gaia-primary").click();
  for (let i = 0; i < 8; i += 1) await flush();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].submission.addressedAgent, "athena_guide");
  assert.equal(sent[0].submission.request, "¿Cómo comparto una nota?");
  assert.equal(sent[0].conversationId, "thread-3333333333333333333333333333aaaa");
});

test("«@Name» names a personal agent only by its exact name, and a native or unknown name is not one", () => {
  const agents = [{agent_id: "pa-1", name: "Euterpe"}, {agent_id: "pa-2", name: "Clío Musa"}];
  assert.deepEqual(personalAgentMention("@Euterpe, hola", agents), {agent: agents[0], request: "hola"});
  assert.equal(personalAgentMention("@ClioMusa ve", agents).agent.agent_id, "pa-2");
  assert.equal(personalAgentMention("@Euter hola", agents), null);
  assert.equal(personalAgentMention("hola @Euterpe", agents), null);
  assert.equal(personalAgentMention("@Euterpe hola", null), null);
});

test("«@» suggestions list the person's own agents after Odyssey's, by name prefix", () => {
  const agents = [{agent_id: "pa-1", name: "Euterpe"}, {agent_id: "pa-2", name: "Clío Musa"}];
  assert.deepEqual(suggestPersonalAgents("@eu", agents).map(a => a.agent_id), ["pa-1"]);
  assert.deepEqual(suggestPersonalAgents("@clio", agents).map(a => a.agent_id), ["pa-2"]);
  assert.equal(suggestPersonalAgents("@", agents).length, 2);
  assert.deepEqual(suggestPersonalAgents("@eu hola", agents), []);
  assert.deepEqual(suggestPersonalAgents("@eu", null), []);
});

test("A Gaia thread from the conversation list opens her panel in Olimpo, never Hermes' composer", async () => {
  const calls = [];
  const draft = {draft_id: "gaia-abc123", revision: 3, state: "drafting", agent_id: null, definition: {name: "Clío", description: "", mission: "", instructions: "", portrait: {kind: "placeholder", accent: "sea"}},
    permissions: {"notes.read": {mode: "off"}}, proposed_permissions: [], simulations: [], history: [{role: "user", text: "Hola"}, {role: "assistant", text: "Hola, soy Gaia."}],
    capabilities: [{id: "notes.read", kind: "tool", effect: "read", modes: ["off", "consult"]}], permissions_digest: "d", autonomous: []};
  const page = await mountApp({turns: [], conversations: [{conversation_id: "gaia-gaia-abc123", initial_message: "Hola", status: "completed"}],
    notesController: {requestNotes: async ({operation, payload}) => {
      calls.push(operation);
      if (operation === "gaia_load") return {kind: operation, draft};
      if (operation === "olimpo_agents") return {kind: operation, agents: [], capabilities: draft.capabilities};
      return {kind: "conversation_agent", conversation_id: payload.conversation_id, agent: "odyssey", draft_id: null};
    }}});
  await openConversation(page, "gaia-gaia-abc123");
  for (let i = 0; i < 4; i += 1) await flush();
  assert.ok(calls.includes("gaia_load"));
  assert.equal(page.elements.olimpo.hidden, false);
  assert.match(page.elements.olimpo.querySelector(".gaia-chat").textContent, /Hola, soy Gaia\./);
});

const part = (sheet, name) => sheet.querySelectorAll(".olimpo-sheet-section").find(section => section.dataset.section === name);

test("An Olimpo card opens a generic read-only sheet with current and later capabilities and a way back", async () => {
  const page = await mountApp({turns: []});
  page.elements.olimpoTab.click();
  await flush();
  const surface = page.elements.olimpo;
  const openSheet = id => surface.querySelectorAll(".olimpo-card").find(card => card.dataset.agent === id).querySelector(".olimpo-card-open").click();
  openSheet("hades");
  let sheet = surface.querySelector(".olimpo-sheet");
  assert.equal(sheet?.dataset.agent, "hades");
  assert.equal(surface.querySelectorAll(".olimpo-card").length, 0);
  const sections = sheet.querySelectorAll(".olimpo-sheet-section").map(section => section.dataset.section);
  assert.deepEqual(sections, ["odyssey", "memory", "can", "myth"]);
  assert.match(part(sheet, "myth").textContent, /Cerbero|Cerberus|Cèrber|Cerbère/);
  assert.ok(part(sheet, "can").querySelectorAll("li").length >= 2);
  // Nothing in a sheet edits the agent; the only actions are going back and the agent's own action.
  assert.deepEqual(sheet.querySelectorAll("button").map(button => button.className), ["olimpo-sheet-back", "olimpo-sheet-action"]);
  // A language change keeps the open sheet, now localized.
  page.document.documentElement.lang = "fr";
  page.document.dispatchEvent({type: "odyssey:interface-language-change"});
  sheet = surface.querySelector(".olimpo-sheet");
  assert.equal(sheet?.dataset.agent, "hades");
  assert.match(sheet.querySelector(".olimpo-sheet-back").textContent, /Olympe/);
  page.document.documentElement.lang = "es";
  page.document.dispatchEvent({type: "odyssey:interface-language-change"});
  sheet.querySelector(".olimpo-sheet-back").click();
  assert.equal(surface.querySelector(".olimpo-sheet"), null);
  assert.equal(surface.querySelectorAll(".olimpo-card").filter(card => card.dataset.agent).length, 9);
  // Gaia (phase 2) creates agents: her sheet says what she does now and offers to start.
  openSheet("gaia");
  sheet = surface.querySelector(".olimpo-sheet");
  assert.equal(sheet.querySelector(".olimpo-sheet-action").dataset.action, "create");
  assert.equal(sheet.querySelector(".olimpo-sheet-action").disabled, false);
  assert.match(part(sheet, "can").textContent, /consentimiento explícito/);
  assert.match(part(sheet, "later").textContent, /Retratos personales/);
  sheet.querySelector(".olimpo-sheet-back").click();
  // Quirón (v1, 28/12): a guide the person activates through Gaia's draft and consent.
  for (const id of ["quiron"]) {
    openSheet(id);
    sheet = surface.querySelector(".olimpo-sheet");
    const action = sheet.querySelector(".olimpo-sheet-action");
    assert.equal(action.dataset.action, "activate");
    assert.equal(action.disabled, false);
    assert.match(action.textContent, /Activar a Quirón/);
    assert.match(part(sheet, "can").textContent, /itinerario que tú validas/);
    assert.doesNotMatch(sheet.textContent, /mentor|examen|evalúa|puntúa/i);
    sheet.querySelector(".olimpo-sheet-back").click();
  }
  // The header tab always returns to the catalogue.
  openSheet("iris");
  page.elements.olimpoTab.click();
  assert.equal(surface.querySelector(".olimpo-sheet"), null);
});

test("A sheet's action opens a realm, or a draft thread addressed with the existing @mention", async () => {
  const submissions = [];
  const page = await mountApp({
    turns: [],
    createSubmission: (request, _crypto, conversationId) => {
      const submission = {request, requestId: `o-${submissions.length + 1}`, conversationId};
      submissions.push(submission);
      return submission;
    },
    requestProductResult: () => new Promise(() => {}),
  });
  const surface = page.elements.olimpo;
  const action = id => {
    page.elements.olimpoTab.click();
    surface.querySelectorAll(".olimpo-card").find(card => card.dataset.agent === id).querySelector(".olimpo-card-open").click();
    return surface.querySelector(".olimpo-sheet-action");
  };
  // Realms without their own conversation open their section.
  for (const [id, view] of [["hades", "notes"], ["cronos", "calendar"], ["iris", "insights"]]) {
    const button = action(id);
    assert.equal(button.dataset.action, "realm");
    button.click();
    assert.equal(page.document.documentElement.dataset.activeView, view);
  }
  // Conversational agents: a new draft thread whose composer names them; nothing is sent or saved yet.
  const {form, input} = page.elements;
  form.append(input);
  page.document.documentElement.lang = "es";
  for (const [id, speaker, name] of [["hermes", "odyssey", "Hermes"], ["atenea", "athena_guide", "Atenea"], ["hefesto", "hefesto", "Hefesto"]]) {
    const button = action(id);
    assert.equal(button.dataset.action, "talk");
    button.click();
    await flush();
    assert.equal(page.document.documentElement.dataset.activeView, "chat");
    assert.equal(input.value, `@${name} `);
    assert.equal(form.querySelector(".mention-chip")?.dataset.agent, speaker);
    assert.equal(submissions.length, 0);
  }
  input.value = "@Atenea ¿qué es un fact?";
  input.emit("input");
  form.emit("submit", {preventDefault() {}});
  await flush();
  assert.equal(submissions.length, 1);
  assert.equal(submissions[0].addressedAgent, "athena_guide");
  assert.equal(submissions[0].request, "¿qué es un fact?");
});

test("The approved compass emblem marks Odyssey in the menu and the welcome, and nowhere else", async () => {
  const html = readFileSync(new URL("../odyssey_web/index.html", import.meta.url), "utf8");
  assert.match(html, /<img class="brand-mark drawer-mark brand-emblem" src="\.\/portraits\/odyssey-compass-96\.webp" alt="" width="32" height="32"/);
  assert.equal((html.match(/odyssey-compass/g) ?? []).length, 1, "only the menu heading in the page itself");
  const hero = createJourneyHero(new FakeDocument());
  const emblem = hero.querySelector(".odyssey-journey-emblem");
  assert.equal(emblem.src, "./portraits/odyssey-compass-96.webp");
  assert.equal(emblem.alt, "", "decorative: the word Odyssey beside it is the name");
  assert.match(hero.querySelector(".odyssey-journey-brand").textContent, /Odyssey/);
  // Hermes' portrait, the header's realm medallions and the nav icons keep their own images.
  for (const file of ["speaker-identities.js", "icons.js"]) {
    assert.doesNotMatch(readFileSync(new URL(`../odyssey_web/${file}`, import.meta.url), "utf8"), /odyssey-compass/);
  }
});

test("Realm headings show the realm's approved medal, Forja and Olimpo included", async () => {
  const page = await mountApp({turns: []});
  const icon = () => page.elements.activeRealmIcon;
  for (const [tab, god] of [["notesTab", "hades"], ["calendarTab", "cronos"], ["insightsTab", "iris"], ["forgeTab", "forge"], ["olimpoTab", "olimpo"]]) {
    page.elements[tab].click();
    const image = icon().querySelector("img");
    assert.equal(image?.className, "realm-medal");
    assert.equal(image.src, `./portraits/${god}-medal.webp`);
    // Edgar, 23/12: the medallion goes only beside the title, never on the navigation icons.
    for (const nav of ["notesTab", "calendarTab", "insightsTab", "olimpoTab"]) {
      assert.equal(page.elements[nav].querySelector("img"), null, `${nav} keeps its line icon`);
      assert.ok(page.elements[nav].querySelector("svg"), `${nav} keeps its line icon`);
    }
  }
  assert.equal(medalUrl("gaia"), null);
});

test("approved portraits: square avatars for threads and realm headings, full composition for cards", () => {
  assert.equal(portraitUrl("odyssey"), "./portraits/hermes-avatar.webp");
  assert.equal(portraitUrl("athena_guide"), "./portraits/atenea-avatar.webp");
  assert.equal(portraitUrl("hades", {card: true}), "./portraits/hades.webp");
  // Quirón has an approved card portrait for his «coming soon» card; he is not a conversational speaker.
  assert.equal(portraitUrl("quiron", {card: true}), "./portraits/quiron.webp");
  assert.equal(speakerIdentity("quiron").id, "odyssey");
  assert.equal(portraitUrl("__proto__"), null);
  const avatar = createSpeakerAvatarFor("hefesto");
  assert.equal(avatar.src, "./portraits/hefesto-avatar.webp");
  // Agents without an approved Olimpo portrait keep their earlier portrait.
  assert.match(createSpeakerAvatarFor("atlas").src, /^data:image\//);
});

test("Hermes is only a visible name: the persisted agent ID and the Gaia stage ID stay unchanged", () => {
  assert.equal(speakerIdentity("odyssey", "es").id, "odyssey");
  assert.equal(speakerIdentity("odyssey", "fr").name, "Hermès");
  assert.equal(uiText("journey.ai.gaia.name") === "Gaia", false, "Gaia is reserved for the agent creator");
});


test("@ in the composer: suggestions, a recipient chip, explicit sending and the chip after reload", async () => {
  const submissions = [];
  const page = await mountApp({
    turns: [], conversations: [{conversation_id: "mention-thread"}],
    turnsByConversation: {"mention-thread": [
      {request_id: "m0", role: "user", text: "¿cómo creo un tipo?", addressed_agent: "athena_guide"},
      {request_id: "m0", role: "assistant", text: "Así se crea.", status: "completed", speaker_id: "athena_guide"},
    ]},
    createSubmission: (request, _crypto, conversationId) => {
      const submission = {request, requestId: `m-${submissions.length + 1}`, conversationId};
      submissions.push(submission);
      return submission;
    },
    requestProductResult: () => new Promise(() => {}),
  });
  await openConversation(page, "mention-thread");
  // M-P10: the saved turn shows who it was addressed to.
  const saved = page.elements.conversation.querySelector(".message-mention");
  assert.equal(saved?.dataset.agent, "athena_guide");
  const {form, input} = page.elements;
  form.append(input);
  input.value = "@He";
  input.emit("input");
  const options = form.querySelectorAll(".mention-option").map(option => option.dataset.agent);
  assert.deepEqual(options, ["odyssey", "hefesto"]);
  form.querySelectorAll(".mention-option")[1].click();
  assert.equal(input.value, "@Hefesto ");
  input.value = "@Hefesto quiero un tipo Receta";
  input.emit("input");
  assert.equal(form.querySelector(".mention-chip")?.dataset.agent, "hefesto");
  // M-P6: two agents at the start send nothing.
  input.value = "@Atenea @Hefesto ayuda";
  input.emit("input");
  form.emit("submit", {preventDefault() {}});
  await flush();
  assert.equal(submissions.length, 0);
  assert.ok(form.querySelector(".mention-note"));
  // A chip with no message yet sends nothing either.
  input.value = "@Atenea";
  form.emit("submit", {preventDefault() {}});
  await flush();
  assert.equal(submissions.length, 0);
  // M-P8/M-P9: the request is the text without the mention, with the chosen stable ID.
  input.value = "@Atenea ¿cómo creo un tipo de nota?";
  form.emit("submit", {preventDefault() {}});
  await flush();
  assert.equal(submissions.length, 1);
  assert.equal(submissions[0].request, "¿cómo creo un tipo de nota?");
  assert.equal(submissions[0].addressedAgent, "athena_guide");
  // M-P5: an unknown agent is literal text routed automatically.
  input.value = "@Zeus hola";
  form.emit("submit", {preventDefault() {}});
  await flush();
  assert.equal(submissions[1].request, "@Zeus hola");
  assert.equal(submissions[1].addressedAgent, undefined);
});


test("a note's + opens a new thread whose origin is that note: text unchanged, the note travels apart", async () => {
  const submissions = [];
  const page = await mountApp({
    turns: [], conversations: [],
    createSubmission: (request, _crypto, conversationId) => {
      const submission = {request, requestId: `o-${submissions.length + 1}`, conversationId};
      submissions.push(submission);
      return submission;
    },
    requestProductResult: () => new Promise(() => {}),
  });
  page.document.dispatchEvent({type: "odyssey:add-fact-from-note", detail: {note: {note_id: "viladrau", name: "Viladrau", type: "location"}, text: "  Es un pueblo de Cataluña.  "}});
  await flush();
  assert.equal(submissions.length, 1);
  assert.equal(submissions[0].request, "Es un pueblo de Cataluña.");
  assert.equal(submissions[0].originNoteId, "viladrau");
  assert.ok(submissions[0].conversationId, "a new thread");
  assert.equal(page.document.documentElement.dataset.activeView, "chat");
  const origin = page.elements.threadOrigin;
  assert.equal(origin.hidden, false);
  assert.equal(origin.dataset.noteId, "viladrau");
  assert.match(origin.textContent, /Viladrau/);
  // An empty text or a missing note sends nothing.
  page.document.dispatchEvent({type: "odyssey:add-fact-from-note", detail: {note: {note_id: "x", name: "X"}, text: "  "}});
  page.document.dispatchEvent({type: "odyssey:add-fact-from-note", detail: {text: "hola"}});
  await flush();
  assert.equal(submissions.length, 1);
});

test("#187: «Crear con Iris» in a note opens that note's thread addressed to Iris, as «@Iris» would", async () => {
  const submissions = [];
  const page = await mountApp({
    turns: [], conversations: [],
    createSubmission: (request, _crypto, conversationId) => {
      const submission = {request, requestId: `i-${submissions.length + 1}`, conversationId};
      submissions.push(submission);
      return submission;
    },
    requestProductResult: () => new Promise(() => {}),
  });
  page.document.dispatchEvent({type: "odyssey:add-fact-from-note", detail: {note: {note_id: "proyecto", name: "Proyecto", type: "project"}, text: "Un esquema de las etapas", addressed_agent: "iris"}});
  // Only Iris can be chosen this way; any other value is the ordinary note thread.
  page.document.dispatchEvent({type: "odyssey:add-fact-from-note", detail: {note: {note_id: "proyecto", name: "Proyecto", type: "project"}, text: "Otra cosa", addressed_agent: "hefesto"}});
  await flush();
  assert.deepEqual(submissions.map((item) => [item.request, item.originNoteId, item.addressedAgent]), [
    ["Un esquema de las etapas", "proyecto", "iris"], ["Otra cosa", "proyecto", undefined],
  ]);
  assert.ok(submissions[0].conversationId, "a new thread, which Iris's addressed turn needs");
});

test("REG-IRIS-SAVE-SHAPE: Iris's illustration in a note's thread is kept in that note, in the shape Core accepts", async () => {
  const spec = {title: "Etapas", viewBox: [0, 0, 360, 120], elements: [{type: "rect", x: 10, y: 10, width: 80, height: 40, fill: "accent"}], origin: "iris"};
  const notes = [];
  let resolveResult;
  const page = await mountApp({
    turns: [], conversations: [],
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "iris-save", conversationId}),
    requestProductResult: () => new Promise((resolve) => { resolveResult = resolve; }),
    notesController: {requestNotes: async ({operation, payload}) => {
      notes.push({operation, payload});
      if (operation === "detail") return {mutation: {revision: 7, source_hash: "e".repeat(64)}};
      return {details: {block_id: "b0123456789abcde"}};
    }},
  });
  page.document.dispatchEvent({type: "odyssey:add-fact-from-note", detail: {note: {note_id: "proyecto", name: "Proyecto", type: "project"}, text: "Un esquema", addressed_agent: "iris"}});
  await flush();
  resolveResult({request_id: "iris-save", status: "completed", kind: "acknowledgement", message: "Un esquema de las etapas.",
    presentations: [{unit_id: "iris", speaker_id: "iris", text: "Un esquema de las etapas.", visual: spec}]});
  await flush();
  const figure = page.elements.conversation.querySelector(".thread-illustration");
  assert.ok(figure, "Iris's illustration is drawn in the thread");
  figure.querySelector(".rich-save-toggle").click();
  const suggested = figure.querySelector(".rich-save-suggested");
  assert.match(suggested.textContent, /Proyecto/);
  assert.equal(notes.some((item) => item.operation === "insert_rich_block"), false, "nothing saved until the person keeps it");
  suggested.click();
  await flush();
  const insert = notes.find((item) => item.operation === "insert_rich_block");
  // Core checks `data` as the specification itself (rich_block_markdown); `{spec}` was refused.
  assert.deepEqual([insert.payload.note_id, insert.payload.block], ["proyecto", {kind: "visual", data: spec}]);
});

// #177 (30/12/2026): several instances of a native agent, each with its scope. Synthetic data.
function fakeInstancesBackend({unavailable = false, rootUnreadable = false, storedExclude = [], unlisted = false, partial = false, rootReason = "invalid", legacy = false, pending = false, templates = null, offers = [], preferences = null} = {}) {
  const calls = [];
  let shownPreferences = preferences ? {...preferences} : null;
  const capabilities = [{id: "notes.read", kind: "tool", effect: "read", modes: ["off", "consult"]}];
  const base = {name: "Quirón", description: "Tu guía de aprendizaje.", template_id: "quiron", portrait: {kind: "native", id: "quiron"},
    permissions: {"notes.read": {mode: "consult"}}, permission_history: [], space: []};
  const agents = [
    {...base, agent_id: "pa-00000000000000a1", revision: 2, scope: {root: "ga", exclude: [...storedExclude]}, label: "Quirón · Aprender cerámica", scope_label: "Aprender cerámica"},
    {...base, agent_id: "pa-00000000000000b2", revision: 3, alias: "Maratón", scope: {root: "gb", exclude: []}, label: "Quirón · Maratón"},
  ];
  const candidates = [{id: "ga", name: "Aprender cerámica", type: "goal"}, {id: "gb", name: "Correr un maratón", type: "goal"}];
  let draft = null;
  const threads = [{conversation_id: "agent-pa-00000000000000a1", number: 1}, {conversation_id: "agent-pa-00000000000000a1_2", number: 2}];
  agents[0].threads = threads; // #190: Olimpo's list names each instance's conversations
  agents[0].grant_offers = offers.map(offer => ({...offer})); // 31/12: what the template lets the sheet grant
  const handle = async ({operation, payload}) => {
    calls.push({operation, payload});
    if (operation === "conversation_agent") return {kind: operation, conversation_id: payload.conversation_id, agent: "odyssey", draft_id: null};
    if (operation === "olimpo_agents") return {kind: operation, agents, capabilities, templates: templates ?? [{template_id: "quiron", name: "Quirón"}]};
    if (operation === "gaia_begin") {
      draft = {draft_id: payload.draft_id, revision: 1, state: "drafting", agent_id: null, template_id: "quiron",
        definition: {name: "Quirón", description: "Tu guía.", mission: "Acompañar.", instructions: "Guiar.", portrait: {kind: "native", id: "quiron"}},
        permissions: {"notes.read": {mode: "consult"}}, proposed_permissions: [], simulations: [], history: [], capabilities,
        permissions_digest: "digest-1", autonomous: []};
      return {kind: operation, draft, conversation_id: null, scope_candidates: candidates};
    }
    if (operation === "gaia_save") return {kind: operation, agent: {...base, agent_id: "pa-00000000000000c3", revision: 1}, draft: {...draft, state: "saved"}};
    if (operation === "agent_memory") return {kind: operation, memory: {revision: 0, entries: []}};
    if (operation === "personal_agent_permissions") {
      Object.assign(agents[0], {revision: agents[0].revision + 1, permissions: payload.permissions, grant_offers: [],
        permission_history: [...agents[0].permission_history, {at: "2026-12-31T12:00:00Z", by: "user", via: "sheet", changes: [{capability_id: "notes.editorial"}]}]});
      return {kind: operation, agent: agents[0]};
    }
    if (operation === "agent_activation") return {kind: operation, agent: agents[0], granted: false, preview: []};
    if (operation === "agent_instance") {
      // As the server: only the excluded notes the traversal meets now (ga2 and k1 are linked).
      const excluded = (payload.scope?.exclude ?? []).filter(id => ["ga2", "k1"].includes(id)).map(id => ({id, name: id === "ga2" ? "Torno básico" : id, type: "goal"}));
      if (unavailable) return {kind: operation, agent: agents[0], label: agents[0].label, scope_label: "Aprender cerámica", root_types: ["goal"], candidates,
        scope: {state: "unavailable", root: null, notes: [], count: 0, excluded: [], omitted: 0, unreadable: [], stale: 0}};
      if (rootUnreadable && !payload.scope) return {kind: operation, agent: agents[0], label: agents[0].label, scope_label: "Aprender cerámica", root_types: ["goal"],
        candidates: [candidates[1]], candidates_unreadable: 1,
        scope: {state: "root_unavailable", reason: rootReason, root: null, root_ref: {id: "ga", name: "Aprender cerámica", type: "goal"},
          notes: [], count: 0, excluded: [], omitted: 0, unreadable: [], stale: 0}};
      // #190: an instance from before scopes (whole account), or a root still to choose with the
      // goal its confirmed request created.
      if (legacy && !payload.scope) return {kind: operation, agent: {...agents[0], scope: null}, label: "Quirón · toda la cuenta", scope_label: "toda la cuenta", root_types: ["goal"], candidates, scope: null};
      if (pending && !payload.scope) return {kind: operation, agent: {...agents[0], scope: {root: null, exclude: []}}, label: "Quirón · ámbito por definir", scope_label: "ámbito por definir", root_types: ["goal"], candidates,
        suggested_root: candidates[1], scope: {state: "pending", root: null, notes: [], count: 0, excluded: [], omitted: 0, unreadable: [], stale: 0}};
      if (payload.scope) agents[0].scope = payload.scope;
      // 31/12: the instance's own text, or the template's default again with null.
      if (shownPreferences && "preferences" in payload) {
        agents[0].revision += 1;
        shownPreferences = payload.preferences === null ? {...preferences} : {...shownPreferences, text: payload.preferences, customized: true};
      }
      return {kind: operation, agent: agents[0], label: agents[0].label, root_types: ["goal"], candidates: unlisted ? null : candidates, preferences: shownPreferences,
        scope: {state: partial ? "partial" : "ok", root: candidates[0], notes: [{id: "ga2", name: "Torno básico", type: "goal"}, {id: "k1", name: "Esmaltes", type: "knowledge"}].filter(row => !excluded.some(other => other.id === row.id)),
          count: 2, excluded, omitted: 0, unreadable: partial ? [{id: "t1", name: "Apuntarse al taller", type: "task"}] : [], stale: 0}};
    }
    if (operation === "agent_chat_begin") {
      const id = payload.new_thread ? "agent-pa-00000000000000a1_3" : payload.conversation_id ?? "agent-pa-00000000000000a1";
      if (payload.new_thread) threads.push({conversation_id: id, number: 3});
      return {kind: operation, conversation_id: id, agent: agents[0], label: agents[0].label, threads: [...threads],
        turns: [{role: "assistant", text: "Hola, soy Quirón.", speaker_id: agents[0].agent_id}], journal: {revision: 1, proposals: [], actions: []}};
    }
    if (operation === "agent_chat_turn") return {kind: operation, conversation_id: payload.conversation_id, turn: {answer: "De acuerdo.", outcomes: []}, journal: {revision: 2, proposals: [], actions: []}};
    throw new Error(`unexpected ${operation}`);
  };
  return {calls, handle};
}

async function openInstance(surface, agentId, {settings = false} = {}) {
  surface.querySelectorAll(".olimpo-card").find(card => card.dataset.agent === "quiron").querySelector(".olimpo-card-open").click();
  for (let i = 0; i < 2; i += 1) await flush();
  surface.querySelector(".olimpo-instances").querySelectorAll(".olimpo-instance-row").find(row => row.dataset.agentId === agentId).click();
  for (let i = 0; i < 6; i += 1) await flush();
  if (!settings) return;
  surface.querySelector(".personal-sheet").querySelector(".personal-view-toggle").click();
  for (let i = 0; i < 2; i += 1) await flush();
}

test("Olimpo shows one portrait per template; its instances, named by their scope, are inside its sheet, which adds another", async () => {
  // #190 (mobile validation of #177): one portrait per template, its companions inside.
  const backend = fakeInstancesBackend();
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  const card = surface.querySelectorAll(".olimpo-card").filter(node => node.dataset.agent === "quiron");
  assert.equal(card.length, 1, "one portrait for the template");
  assert.equal(surface.querySelectorAll(".olimpo-personal-card").length, 0, "instances are not portraits of their own");
  assert.match(card[0].querySelector(".olimpo-card-count").textContent, /2 acompañamientos/);
  card[0].querySelector(".olimpo-card-open").click();
  await flush();
  const list = surface.querySelector(".olimpo-instances");
  assert.deepEqual(list.querySelectorAll(".olimpo-instance-row").map(row => row.querySelector("strong").textContent), ["Aprender cerámica", "Maratón"]);
  assert.deepEqual(list.querySelectorAll(".olimpo-instance-description").map(node => node.textContent), ["Tu guía de aprendizaje.", "Tu guía de aprendizaje."]);
  // «Add another» is inside the list of companions.
  const action = list.querySelector(".olimpo-sheet-action");
  assert.equal(action.textContent, "Añadir otro Quirón");
  action.click();
  for (let i = 0; i < 4; i += 1) await flush();
  // Activation: the root is a goal the person has (the first preselected) or a new one.
  const panel = surface.querySelector(".gaia-panel");
  const radios = panel.querySelector(".instance-scope-chooser").querySelectorAll("input");
  assert.deepEqual(radios.map(radio => radio.dataset.root), ["ga", "gb", "new"]);
  assert.equal(radios[0].checked, true);
  radios[2].checked = true; radios[2].emit("change");
  const alias = panel.querySelector(".instance-alias").querySelector("input");
  alias.value = "Torno"; alias.emit("input");
  panel.querySelector(".gaia-consent").querySelectorAll("input").forEach(box => { box.checked = true; });
  panel.querySelector(".gaia-consent").querySelector(".gaia-primary").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const saved = backend.calls.find(call => call.operation === "gaia_save");
  assert.deepEqual(saved.payload.instance, {scope: {root: null}, alias: "Torno"});
});

test("an instance's settings show its scope and leave a note out by the person's gesture; its conversations open in the ordinary chat", async () => {
  const backend = fakeInstancesBackend();
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  // #190: the everyday sheet names the goal; the scope is changed in the settings.
  await openInstance(surface, "pa-00000000000000a1");
  const today = surface.querySelector(".personal-sheet");
  assert.equal(today.dataset.view, "today");
  assert.equal(today.querySelector(".personal-goal-root").textContent, "Aprender cerámica");
  assert.equal(today.querySelector(".instance-scope"), null);
  today.querySelector(".personal-view-toggle").click();
  for (let i = 0; i < 2; i += 1) await flush();
  const sheet = surface.querySelector(".personal-sheet");
  assert.equal(sheet.querySelector(".olimpo-instance-scope").textContent, "Aprender cerámica");
  const scope = sheet.querySelector(".instance-scope");
  assert.match(scope.querySelector(".instance-scope-root").textContent, /Objetivo raíz: Aprender cerámica/);
  scope.querySelector(".instance-exclude").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const changed = backend.calls.filter(call => call.operation === "agent_instance").at(-1);
  assert.deepEqual(changed.payload.scope, {root: "ga", exclude: ["ga2"]});
  assert.equal(changed.payload.expected_revision, 2);
  assert.equal("permissions" in changed.payload, false); // a scope never sends permissions
  assert.match(surface.querySelector(".instance-scope-excluded").textContent, /Torno básico/);
  // Back on the everyday sheet: its conversations are links to ordinary threads.
  surface.querySelector(".personal-sheet").querySelector(".personal-view-toggle").click();
  for (let i = 0; i < 2; i += 1) await flush();
  const links = surface.querySelector(".personal-conversation-list").querySelectorAll(".personal-conversation");
  assert.deepEqual(links.map(link => link.textContent), ["Conversación 2", "Conversación 1"]);
  links[0].click();
  for (let i = 0; i < 6; i += 1) await flush();
  assert.equal(backend.calls.filter(call => call.operation === "agent_chat_begin").at(-1).payload.conversation_id, "agent-pa-00000000000000a1_2");
  assert.equal(page.elements.conversation.querySelector(".agent-thread-extras").dataset.conversationId, "agent-pa-00000000000000a1_2");
  // A new conversation is the person's gesture, and it is an ordinary thread too.
  surface.querySelector(".personal-new-conversation").click();
  for (let i = 0; i < 6; i += 1) await flush();
  assert.equal(backend.calls.filter(call => call.operation === "agent_chat_begin").at(-2).payload.new_thread, true);
  page.elements.input.value = "Hola";
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(backend.calls.find(call => call.operation === "agent_chat_turn").payload.conversation_id, "agent-pa-00000000000000a1_3");
});

test("a personal agent's threads are named in the feed by their instance: archetype, scope and number", async () => {
  const thread = (id, number) => ({conversation_id: id, initial_message: "Hola, soy Quirón.", created_at: "2026-12-30T10:00:00Z", status: "completed", response_count: 1,
    agent_thread: {agent_id: "pa-00000000000000a1", number, template_id: "quiron", label: "Quirón · Aprender cerámica"}});
  const page = await mountApp({turns: [], conversations: [thread("agent-pa-00000000000000a1", 1), thread("agent-pa-00000000000000a1_2", 2)]});
  page.elements.conversationFilter.value = "all"; page.elements.conversationFilter.emit("change");
  await flush();
  const titles = page.elements.feed.children.map(card => card.querySelector(".feed-open").textContent).sort();
  assert.deepEqual(titles, ["Quirón · Aprender cerámica", "Quirón · Aprender cerámica · conversación 2"]);
  assert.ok(page.elements.feed.children.every(card => card.dataset.agentId === "pa-00000000000000a1"));
});

test("an instance whose scope cannot be read says so and offers nothing that would replace its root; Olimpo sends the page language", async () => {
  // REG-AGENT-SCOPE-UNREADABLE and REG-AGENT-NAME-LANGUAGE (#177 review, 30/12).
  const backend = fakeInstancesBackend({unavailable: true});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1", {settings: true});
  const scope = surface.querySelector(".personal-sheet").querySelector(".instance-scope");
  assert.equal(scope.dataset.state, "unavailable");
  assert.match(scope.querySelector(".instance-scope-state").textContent, /No se puede leer el ámbito ahora/);
  assert.equal(scope.querySelector(".instance-save"), null);
  assert.equal(scope.querySelector(".instance-exclude"), null);
  for (const operation of ["olimpo_agents", "agent_instance"]) {
    assert.ok(backend.calls.filter(call => call.operation === operation).every(call => typeof call.payload.language === "string" && call.payload.language.length === 2), operation);
  }
});

test("the scope part comes from the server's scope_label when it sends one", async () => {
  const {instanceScopeText} = await import("../odyssey_web/notes.js");
  // The label need not start with the stored name (a template's name shown in the page's language).
  assert.equal(instanceScopeText({name: "Chiron", label: "Quirón · Aprender cerámica", scope_label: "Aprender cerámica"}), "Aprender cerámica");
  assert.equal(instanceScopeText({name: "Quirón", label: "Quirón · Maratón (2)", scope_label: "Maratón (2)"}), "Maratón (2)");
  assert.equal(instanceScopeText({name: "Quirón", label: "Quirón · Aprender cerámica"}), "Aprender cerámica");
  assert.equal(instanceScopeText({name: "Mi agente", label: "Mi agente", scope_label: ""}), "");
});

test("«@Name» shared by several of the person's agents waits for an explicit choice among them; nothing is chosen for the person", async () => {
  // #177 review B1: with two Quirón instances «@Quirón …» reached neither (and went to Hermes).
  const backend = fakeInstancesBackend();
  let productCalls = 0;
  const sent = [];
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle},
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "req-quiron", conversationId}),
    requestProductResult: async (options) => { productCalls += 1; sent.push(options); throw new Error("offline"); }});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  page.elements.form.append(page.elements.input);
  // The suggestions name each instance by its label.
  page.elements.input.value = "@Qui";
  page.elements.input.emit("input");
  const suggested = page.elements.form.querySelectorAll(".mention-option").filter(option => option.dataset.personal === "true");
  assert.deepEqual(suggested.map(option => option.textContent), ["Quirón · Aprender cerámica", "Quirón · Maratón"]);
  // Typed in full, the message is not sent: the person is asked which one, and keeps the text.
  page.elements.input.value = "@Quirón ¿qué me toca hoy?";
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(backend.calls.some(call => call.operation.startsWith("agent_chat")), false);
  assert.equal(productCalls, 0);
  assert.equal(page.elements.input.value, "@Quirón ¿qué me toca hoy?");
  const hint = page.elements.form.querySelector(".mention-hint");
  assert.equal(hint.dataset.kind, "choose");
  assert.match(hint.textContent, /Tienes varios Quirón/);
  const options = hint.querySelectorAll(".mention-option");
  assert.deepEqual(options.map(option => option.dataset.agent), ["pa-00000000000000a1", "pa-00000000000000b2"]);
  options[1].click();
  assert.equal(page.elements.input.value, "@Quirón ¿qué me toca hoy?");
  assert.equal(page.elements.form.querySelector(".mention-personal").dataset.agent, "pa-00000000000000b2");
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 6; i += 1) await flush();
  // #203: the chosen instance answers in this same ordinary thread (an explicit «@» selection
  // in the normal submission), never in a thread of its own.
  assert.equal(backend.calls.some(call => call.operation === "agent_chat_begin"), false);
  assert.equal(productCalls, 1);
  assert.equal(sent[0].submission.addressedAgent, "pa-00000000000000b2");
  assert.equal(sent[0].submission.request, "¿qué me toca hoy?");
});

test("#203: in an ordinary thread the person picks which instance answers; its content change offers «Open the note» and «Undo»", async () => {
  // Decision of the person (31/12/2026): with the note in the scope of two instances, Core asks
  // by name and objective and chooses none; the chosen one answers in this same thread.
  const backend = fakeInstancesBackend();
  const handle = backend.handle;
  const notesCalls = [];
  const requestNotes = async (call) => {
    notesCalls.push(call);
    if (call.operation === "undo_editorial_edit") return {kind: "mutation", operation: "note_content_restored", note_id: "ks", history: {status: "committed"}};
    return handle(call);
  };
  const sent = [];
  const answers = [
    {request_id: "req-1", status: "completed", kind: "answer", message: "¿Cuál quieres que te responda?",
      presentations: [{unit_id: "0", speaker_id: "athena_guide", text: "¿Cuál quieres que te responda?", agent_choice: [
        {agent_id: "pa-00000000000000a1", label: "Quirón · Aprender cerámica", objective: "Aprender cerámica", request: "Complétame la teoría"},
        {agent_id: "pa-00000000000000b2", label: "Quirón · Maratón", objective: "Correr un maratón", request: "Complétame la teoría"}]}]},
    {request_id: "req-2", status: "completed", kind: "answer", message: "Hecho.", speaker_id: "pa-00000000000000b2",
      presentations: [{unit_id: "0", speaker_id: "pa-00000000000000b2", text: "Hecho.",
        agent_turn: {agent_id: "pa-00000000000000b2", proposals: [], editorial_edit: {note_id: "ks", undo_id: "a".repeat(24), applied: 2}}}]},
  ];
  const page = await mountApp({turns: [], notesController: {requestNotes},
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: `req-${sent.length + 1}`, conversationId: conversationId ?? "thread-203"}),
    requestProductResult: ({submission}) => { sent.push(submission); const answer = answers[sent.length - 1];
      return sent.length === 1 ? new Promise((resolve) => { release = () => resolve(answer); }) : Promise.resolve(answer); }});
  let release = null;
  for (let i = 0; i < 4; i += 1) await flush();
  page.elements.form.append(page.elements.input);
  page.elements.input.value = "Complétame la teoría";
  page.elements.form.emit("submit", {preventDefault() {}});
  await flush();
  await openConversation(page, sent[0].conversationId);
  release();
  for (let i = 0; i < 6; i += 1) await flush();
  const options = page.elements.conversation.querySelectorAll(".personal-choice-option");
  assert.deepEqual(options.map(option => option.dataset.agentId), ["pa-00000000000000a1", "pa-00000000000000b2"]);
  assert.match(options[1].textContent, /Quirón · Maratón/);
  assert.match(options[1].textContent, /Objetivo: Correr un maratón/);
  assert.equal(sent.length, 1, "nothing is sent until the person picks one");
  options[1].click();
  for (let i = 0; i < 6; i += 1) await flush();
  assert.equal(sent.length, 2);
  assert.equal(sent[1].request, "Complétame la teoría");
  assert.equal(sent[1].addressedAgent, "pa-00000000000000b2");
  assert.equal(sent[1].conversationId, sent[0].conversationId, "the same ordinary thread");
  assert.equal(notesCalls.some(call => call.operation.startsWith("agent_chat")), false, "never an agent thread");
  const card = page.elements.conversation.querySelector(".personal-edit");
  assert.ok(card, "the content change is shown with the answer");
  assert.match(card.textContent, /2 bloques/);
  const [open, undo] = card.querySelectorAll("button");
  assert.match(open.textContent, /Abrir la nota/);
  undo.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const undone = notesCalls.find(call => call.operation === "undo_editorial_edit");
  assert.equal(undone.payload.undo_id, "a".repeat(24));
  assert.match(card.textContent, /Cambio deshecho/);
});

test("«@Name» resolution: one agent by its name; several only by the person's explicit choice", () => {
  const agents = [{agent_id: "pa-1", name: "Quirón"}, {agent_id: "pa-2", name: "Quirón"}, {agent_id: "pa-3", name: "Clío"}];
  assert.deepEqual(personalAgentMention("@Clio hola", agents), {agent: agents[2], request: "hola"});
  assert.deepEqual(personalAgentMention("@quiron hola", agents), {ambiguous: [agents[0], agents[1]], request: "hola"});
  assert.deepEqual(personalAgentMention("@quiron hola", agents, "pa-2"), {agent: agents[1], request: "hola"});
  // A choice that is not one of those agents settles nothing.
  assert.deepEqual(personalAgentMention("@quiron hola", agents, "pa-3"), {ambiguous: [agents[0], agents[1]], request: "hola"});
});

test("an instance's exclusions are kept as saved, also those not linked now; a gesture changes only its own note", async () => {
  // #177 review B2: «kgone» was left out earlier and is not linked to the goal now.
  const backend = fakeInstancesBackend({storedExclude: ["kgone"]});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1", {settings: true});
  surface.querySelector(".personal-sheet").querySelector(".instance-exclude").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const left = backend.calls.filter(call => call.operation === "agent_instance").at(-1);
  assert.deepEqual(left.payload.scope, {root: "ga", exclude: ["kgone", "ga2"]});
  surface.querySelector(".personal-sheet").querySelector(".instance-include").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const back = backend.calls.filter(call => call.operation === "agent_instance").at(-1);
  assert.deepEqual(back.payload.scope, {root: "ga", exclude: ["kgone"]});
});

test("a root note that cannot be read can be replaced from the sheet; unreadable candidates are counted, not shown", async () => {
  // #177 review B4: the person corrects the root; memory and threads are the server's and stay.
  const backend = fakeInstancesBackend({rootUnreadable: true});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1", {settings: true});
  const scope = surface.querySelector(".personal-sheet").querySelector(".instance-scope");
  assert.match(scope.querySelector(".instance-scope-state").textContent, /La nota raíz no se puede leer ahora/);
  assert.match(scope.querySelector(".instance-unreadable").textContent, /1 notas no se pueden leer/);
  // Nothing is replaced until the person saves: the chooser offers the readable goals.
  assert.equal(backend.calls.some(call => call.operation === "agent_instance" && call.payload.scope), false);
  const radio = scope.querySelectorAll("input").find(input => input.dataset.root === "gb");
  radio.checked = true; radio.emit("change");
  scope.querySelector(".instance-save").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const saved = backend.calls.filter(call => call.operation === "agent_instance").at(-1);
  assert.deepEqual(saved.payload.scope, {root: "gb", exclude: []});
  assert.equal("permissions" in saved.payload, false);
});

test("a root the index places where it no longer is says the index is behind, and another may be chosen", async () => {
  // #191 option A: Core reconciles the index; until then the sheet says so and offers a choice.
  const backend = fakeInstancesBackend({rootUnreadable: true, rootReason: "index_behind"});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1", {settings: true});
  const scope = surface.querySelector(".personal-sheet").querySelector(".instance-scope");
  assert.match(scope.querySelector(".instance-scope-state").textContent, /volverá al reconciliarse el índice/);
  assert.ok(scope.querySelector(".instance-scope-chooser"));
  // Nothing preselected; saving without a pick never stores «a new goal» nor drops exclusions.
  assert.equal(scope.querySelectorAll("input").some(input => input.checked), false);
  scope.querySelector(".instance-save").click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(backend.calls.some(call => call.operation === "agent_instance" && call.payload.scope), false);
});

test("a partial scope names the linked notes that cannot be read and keeps following the rest", async () => {
  // #191: an unreadable task is named (as the index recorded it), never silently left out.
  const backend = fakeInstancesBackend({partial: true});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1", {settings: true});
  const scope = surface.querySelector(".personal-sheet").querySelector(".instance-scope");
  assert.match(scope.querySelector(".instance-scope-root").textContent, /Aprender cerámica/);
  assert.deepEqual(scope.querySelector(".instance-scope-notes").querySelectorAll("li").map(item => item.dataset.noteId), ["ga2", "k1"]);
  assert.match(scope.querySelector(".instance-unreadable").textContent, /1 notas enlazadas no se pueden leer ahora; el progreso que depende de ellas es desconocido/);
  assert.deepEqual(scope.querySelector(".instance-scope-unreadable").querySelectorAll("li").map(item => item.textContent), ["Apuntarse al taller"]);
});

test("root candidates that cannot be listed are said so, never «you have no goals»", async () => {
  // #191 final review: without the index the chooser said the person had no goals.
  const backend = fakeInstancesBackend({unlisted: true});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1", {settings: true});
  const change = surface.querySelector(".personal-sheet").querySelector(".instance-change");
  assert.match(change.querySelector(".instance-candidates-unavailable").textContent, /No se pueden listar tus objetivos ahora/);
  assert.doesNotMatch(change.textContent, /Aún no tienes objetivos/);
});

test("a pick among agents sharing a name holds only for that mention: cleared, the next one asks again", async () => {
  // #191 final review: the earlier pick was reused for a later «@Quirón …» without asking.
  const backend = fakeInstancesBackend();
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle},
    requestProductResult: async () => { throw new Error("Hermes must not receive «@Quirón»"); }});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  page.elements.form.append(page.elements.input);
  page.elements.input.value = "@Quirón hola";
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  page.elements.form.querySelector(".mention-hint").querySelectorAll(".mention-option")[1].click();
  assert.equal(page.elements.form.querySelector(".mention-personal").dataset.agent, "pa-00000000000000b2");
  // The person clears the composer, then writes to «@Quirón» again: they are asked again.
  page.elements.input.value = "";
  page.elements.input.emit("input");
  page.elements.input.value = "@Quirón otra cosa";
  page.elements.input.emit("input");
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(page.elements.form.querySelector(".mention-hint").dataset.kind, "choose");
  assert.equal(backend.calls.some(call => call.operation.startsWith("agent_chat")), false);
});

test("an instance from before scopes says it follows the whole account and can be given a goal without losing anything", async () => {
  // #190: the legacy whole-account instance is shown and converted only by the person's gesture.
  const backend = fakeInstancesBackend({legacy: true});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1");
  const goal = surface.querySelector(".personal-goal");
  assert.equal(goal.dataset.state, "whole");
  assert.match(goal.textContent, /acompaña toda tu cuenta.*sin perder su memoria ni sus conversaciones/);
  assert.equal(backend.calls.some(call => call.operation === "agent_instance" && call.payload.scope), false, "nothing is converted by itself");
  goal.querySelector(".personal-goal-choose").click();
  for (let i = 0; i < 2; i += 1) await flush();
  const scope = surface.querySelector(".personal-sheet").querySelector(".instance-scope");
  const radio = scope.querySelectorAll("input").find(input => input.dataset.root === "gb");
  radio.checked = true; radio.emit("change");
  scope.querySelector(".instance-save").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const saved = backend.calls.filter(call => call.operation === "agent_instance").at(-1);
  assert.deepEqual(saved.payload.scope, {root: "gb", exclude: []});
  assert.equal(backend.calls.some(call => ["personal_agent_delete", "agent_memory"].includes(call.operation) && call.payload.action !== "list"), false);
});

test("a root still to choose offers the goal the instance's confirmed request created; the person decides", async () => {
  // #190 (review of #177): a new goal Hermes created stayed «to choose».
  const backend = fakeInstancesBackend({pending: true});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1");
  const goal = surface.querySelector(".personal-goal");
  assert.equal(goal.dataset.state, "pending");
  const use = goal.querySelector(".personal-goal-use");
  assert.equal(use.textContent, "Seguir «Correr un maratón»");
  assert.equal(backend.calls.some(call => call.operation === "agent_instance" && call.payload.scope), false, "never chosen for the person");
  use.click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.deepEqual(backend.calls.filter(call => call.operation === "agent_instance").at(-1).payload.scope, {root: "gb", exclude: []});
});

test("a template the server serves without a registry entry appears in Olimpo with the server's texts", async () => {
  // #190: Olimpo's templates came from a fixed list in the page.
  const backend = fakeInstancesBackend({templates: [{template_id: "quiron", name: "Quirón"}, {template_id: "musa", name: "Musa", description: "Tu compañera de escritura.", portrait: {kind: "native", id: "missing-portrait"}}]});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  const card = surface.querySelectorAll(".olimpo-card").find(node => node.dataset.agent === "musa");
  assert.ok(card, "the served template has its portrait");
  assert.equal(card.querySelector("h3").textContent, "Musa");
  assert.equal(card.querySelector(".olimpo-label").querySelector("p").textContent, "Tu compañera de escritura.");
  card.querySelector(".olimpo-card-open").click();
  await flush();
  const action = surface.querySelector(".olimpo-sheet-action");
  assert.equal(action.dataset.action, "activate");
  action.click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(backend.calls.find(call => call.operation === "gaia_begin").payload.template_id, "musa");
});

test("leaving a sheet does not read the person's agents again each time Olimpo opens", async () => {
  // #190 (review of #177): closeOlimpoSheet emptied the list, so every visit loaded it again.
  const backend = fakeInstancesBackend();
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const loads = () => backend.calls.filter(call => call.operation === "olimpo_agents").length;
  const first = loads();
  await openInstance(page.elements.olimpo, "pa-00000000000000a1");
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(loads(), first);
  assert.equal(page.elements.olimpo.querySelectorAll(".olimpo-card").filter(node => node.dataset.agent === "quiron").length, 1, "the list stays on screen");
});

test("«@Hermes …» written in an agent's thread starts an ordinary conversation, with the text kept", async () => {
  const backend = fakeInstancesBackend();
  const sent = [];
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle},
    createSubmission: (request, _crypto, conversationId) => ({request, requestId: "web-hermes-from-agent", conversationId}),
    requestProductResult: async ({submission, conversationId}) => { sent.push({submission, conversationId}); return {status: "completed", reply: "Hecho."}; }});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  await openInstance(page.elements.olimpo, "pa-00000000000000a1");
  page.elements.olimpo.querySelector(".personal-conversation").click();
  for (let i = 0; i < 6; i += 1) await flush();
  page.elements.input.value = "@Hermes apunta que hoy he ido al taller";
  page.elements.form.emit("submit", {preventDefault() {}});
  for (let i = 0; i < 6; i += 1) await flush();
  assert.equal(backend.calls.some(call => call.operation === "agent_chat_turn"), false);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].submission.request, "apunta que hoy he ido al taller");
  assert.equal(sent[0].submission.addressedAgent, "odyssey");
  assert.doesNotMatch(sent[0].conversationId, /^agent-/);
});


test("an earlier native instance is offered a new capability in its sheet and grants it only with explicit consent", async () => {
  // Mobile report 31/12/2026: a Quirón from before #203 never showed notes.editorial.
  const offered = {"notes.read": {mode: "consult"}, "notes.editorial": {mode: "autonomous"}};
  const backend = fakeInstancesBackend({offers: [{capability_id: "notes.editorial", mode: "autonomous", current_mode: "off",
    permissions: offered, permissions_digest: "digest-editorial", autonomous: ["notes.editorial"]}]});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1");
  // The everyday space has a clear way to the permissions, saying one waits to be granted.
  const access = surface.querySelector(".personal-sheet").querySelector(".personal-open-permissions");
  assert.ok(access, "a permissions access in the space view");
  assert.match(access.textContent, /Permisos · 1 por conceder/);
  access.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const sheet = surface.querySelector(".personal-sheet");
  assert.equal(sheet.dataset.view, "settings");
  const row = sheet.querySelector(".personal-grant");
  assert.equal(row.dataset.capability, "notes.editorial");
  const button = row.querySelector(".personal-grant-button");
  assert.equal(button.disabled, true, "nothing is granted before the consent box is ticked");
  button.click();
  for (let i = 0; i < 2; i += 1) await flush();
  assert.equal(backend.calls.some(call => call.operation === "personal_agent_permissions"), false);
  const box = row.querySelector("input");
  box.checked = true; box.emit("change", {});
  assert.equal(button.disabled, false);
  button.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const granted = backend.calls.find(call => call.operation === "personal_agent_permissions");
  assert.deepEqual(granted.payload.permissions, offered);
  assert.deepEqual(granted.payload.consent, {accepted: true, permissions_digest: "digest-editorial", autonomous: ["notes.editorial"]});
  const after = surface.querySelector(".personal-sheet");
  assert.equal(after.querySelector(".personal-grant"), null, "nothing left to grant");
  assert.ok(after.querySelectorAll(".gaia-permission").some(item => item.dataset.capability === "notes.editorial"), "now listed with the granted permissions");
});

test("a new native instance has nothing to grant; its scope is compact chips by type with × and a grey +", async () => {
  const backend = fakeInstancesBackend();
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1");
  assert.match(surface.querySelector(".personal-open-permissions").textContent, /^Permisos$/);
  surface.querySelector(".personal-sheet").querySelector(".personal-view-toggle").click();
  for (let i = 0; i < 4; i += 1) await flush();
  let sheet = surface.querySelector(".personal-sheet");
  assert.equal(sheet.querySelector(".personal-grantable"), null);
  const kept = sheet.querySelector(".instance-scope-notes").querySelectorAll(".instance-scope-chip");
  assert.deepEqual(kept.map(chip => chip.dataset.noteId), ["ga2", "k1"]);
  assert.ok(kept[0].className.split(" ").includes("reference-chip") && kept[0].className.split(" ").includes("type-goal"), "coloured by its type");
  assert.ok(kept[1].className.split(" ").includes("type-knowledge"));
  const leave = kept[1].querySelector(".instance-exclude");
  assert.equal(leave.textContent, "×");
  assert.equal(leave.getAttribute("aria-label"), "Dejar fuera «Esmaltes»");
  leave.click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.deepEqual(backend.calls.filter(call => call.operation === "agent_instance").at(-1).payload.scope, {root: "ga", exclude: ["k1"]});
  sheet = surface.querySelector(".personal-sheet");
  const out = sheet.querySelector(".instance-scope-excluded").querySelectorAll(".instance-scope-chip");
  assert.deepEqual(out.map(chip => chip.dataset.noteId), ["k1"]);
  assert.ok(out[0].className.split(" ").includes("is-excluded"), "a note left out is a grey chip");
  const back = out[0].querySelector(".instance-include");
  assert.equal(back.textContent, "+");
  back.click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.deepEqual(backend.calls.filter(call => call.operation === "agent_instance").at(-1).payload.scope, {root: "ga", exclude: []});
});

test("an instance's settings show its learning preferences with the default, save the person's text and go back to the default", async () => {
  // 31/12/2026: «Cómo quiero aprender…», editable per instance; it grants nothing.
  const preferences = {label: "Cómo quiero aprender y que redacte mis notas", hint: "No le da permisos.", default: "Empieza por un problema real.",
    text: "Empieza por un problema real.", customized: false, max: 3000};
  const backend = fakeInstancesBackend({preferences});
  const page = await mountApp({turns: [], notesController: {requestNotes: backend.handle}});
  page.elements.olimpoTab.click();
  for (let i = 0; i < 4; i += 1) await flush();
  const surface = page.elements.olimpo;
  await openInstance(surface, "pa-00000000000000a1", {settings: true});
  const section = () => surface.querySelector(".personal-sheet").querySelector(".instance-preferences");
  assert.ok(section(), "the preferences section in the settings");
  assert.equal(section().querySelector("h3").textContent, preferences.label);
  const area = section().querySelector(".instance-preferences-text");
  assert.equal(area.value, preferences.default);
  assert.equal(section().querySelector(".instance-reset-preferences"), null, "no reset while on the default");
  area.value = "Con analogías de cocina.";
  section().querySelector(".instance-save-preferences").click();
  for (let i = 0; i < 4; i += 1) await flush();
  const saved = backend.calls.filter(call => call.operation === "agent_instance" && "preferences" in call.payload);
  assert.equal(saved.at(-1).payload.preferences, "Con analogías de cocina.");
  assert.equal(saved.at(-1).payload.expected_revision, 2);
  assert.equal(section().querySelector(".instance-preferences-text").value, "Con analogías de cocina.");
  section().querySelector(".instance-reset-preferences").click();
  for (let i = 0; i < 4; i += 1) await flush();
  assert.equal(backend.calls.filter(call => "preferences" in (call.payload ?? {})).at(-1).payload.preferences, null);
  assert.equal(section().querySelector(".instance-preferences-text").value, preferences.default);
  // Saving preferences changes no permission.
  assert.ok(!backend.calls.some(call => call.operation === "personal_agent_permissions"));
});
