import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";

import {
  ProductRequestError,
  findRecoverableSubmission,
  validateProductResponse,
} from "../odyssey_web/client.js";
import {createIcon} from "../odyssey_web/icons.js";
import {createSpeakerAvatarFor, speakerIdentity} from "../odyssey_web/speaker-identities.js";
import {renderJourneyFlow} from "../odyssey_web/progress.js";
import {renderInsightsChart} from "../odyssey_web/insights-chart.js";
import {renderAthenaDemos} from "../odyssey_web/insights-chart.js";
import {uiText} from "../odyssey_web/ui-text.js";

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
    notesCalendarTab: new FakeElement("button"),
    calendarChatTab: new FakeElement("button"),
    calendarNotesTab: new FakeElement("button"),
    brand: new FakeElement("div"),
    clarificationStatus: new FakeElement("p"),
    conversationSearch: new FakeElement("input"), conversationFilter: new FakeElement("select"),
    activeRealmIcon: new FakeElement("span"), activeRealmTitle: new FakeElement("h1"), activeRealmSubtitle: new FakeElement("p"),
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
    ["#notes-calendar-tab", elements.notesCalendarTab],
    ["#calendar-chat-tab", elements.calendarChatTab],
    ["#calendar-notes-tab", elements.calendarNotesTab],
    [".brand", elements.brand],
    ["#clarification-status", elements.clarificationStatus],
    ["#conversation-search", elements.conversationSearch], ["#conversation-filter", elements.conversationFilter],
    ["#active-realm-icon", elements.activeRealmIcon], ["#chat-title", elements.activeRealmTitle], ["#realm-subtitle", elements.activeRealmSubtitle],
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

async function mountApp({turns, olderTurns = [], conversations = [{conversation_id: "main"}], turnsByConversation = {}, requestProductResult, createSubmission, notesController = {}, environment = "DEV", progressSnapshot = {complete: true}, browserStorage = new Map()}) {
  const {document, elements} = createPage();
  const persisted = [];
  const progressRequests = [];
  const createdThreads = [];
  const insightsCalls = [];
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
      if (operation === "load") return {conversation_id: payload.conversation_id, turns: turnsByConversation[payload.conversation_id] ?? turns, has_older: olderTurns.length > 0, before: olderTurns.length > 0 ? "older-page" : null};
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
  globalThis.__odysseyTestAthenaDemos = {renderAthenaDemos};
  globalThis.__odysseyTestInsights = {mountInsights() { return {refresh() { insightsCalls.push("refresh"); }}; }};
  globalThis.__odysseyTestIcons = {createIcon};
  globalThis.__odysseyTestSpeakerIdentities = {createSpeakerAvatarFor, speakerIdentity};
  globalThis.__odysseyTestPreferences = {mountPreferences() { return {close() {}, open() {}, chooseLanguage: async (language) => language, promptLanguage: async () => "es", languageSelectionVersion: () => 0, settleLanguageSelection: async () => "es"}; }};
  globalThis.__odysseyTestUiText = {uiText};
  globalThis.__odysseyTestProgress = {
    createProcessingIndicator(doc) {
      const element = doc.createElement("section"); element.className = "live-progress";
      return {element, update(snapshot) { element.textContent = `${snapshot.progress ?? ""}${snapshot.stage ?? ""}`; }, complete() {}};
    },
    renderExecutionFlow(doc, operational) { const stages = operational?.stages ?? []; const activity = operational?.activity ?? []; const root = doc.createElement("section"); root.className = "execution-flow"; if (!stages.length && !activity.length) { const empty = doc.createElement("p"); empty.className = "execution-flow-empty"; empty.textContent = "El detalle recibido no incluye etapas; no se puede reconstruir el flujo a partir de las métricas de cola."; root.append(empty); return root; } if (stages.length) { const svg = doc.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.className = "execution-graph"; svg.setAttribute("aria-label", `Ejecución observada: ${stages.length} etapa${stages.length === 1 ? "" : "s"}`); root.append(svg); } if (activity.length) { const summary = doc.createElement("p"); summary.textContent = `Resultados observados por IA ${activity.map((entry) => entry.summary?.fact ?? "").join(" ")}`; root.append(summary); } return root; },
    renderJourneyFlow,
    startProgressPolling({onProgress}) { onProgress(progressSnapshot); return () => {}; },
  };
  const source = await readFile(new URL("../odyssey_web/app.js", import.meta.url), "utf8");
  const testable = source
    .replace(/import \{[\s\S]*?\} from "\.\/client\.js";/, "const {ProductRequestError, createConversationId, createSubmission, findRecoverableSubmission, validateProductResponse, requestProductResult, requestConversation, renderProductResultWithContinuity} = globalThis.__odysseyTestClient;")
    .replace('import {appendBodySegments, appendFactPresentation, openFactReferenceEditor, createReferenceChip, mountNotes, typeIcon} from "./notes.js";', "const {appendBodySegments, appendFactPresentation, openFactReferenceEditor, createReferenceChip, mountNotes, typeIcon} = globalThis.__odysseyTestNotes;")
    .replace('import {requestNotes} from "./notes-client.js";', "const {requestNotes} = globalThis.__odysseyTestNotes;")
    .replace('import {createProcessingIndicator, renderJourneyFlow, startProgressPolling} from "./progress.js";', "const {createProcessingIndicator, renderJourneyFlow, startProgressPolling} = globalThis.__odysseyTestProgress;")
    .replace('import {mountCalendar} from "./calendar.js";', "const {mountCalendar} = globalThis.__odysseyTestCalendar;")
    .replace('import {mountInsights} from "./insights.js";', "const {mountInsights} = globalThis.__odysseyTestInsights;")
    .replace('import {renderInsightsChart} from "./insights-chart.js";', "const {renderInsightsChart} = globalThis.__odysseyTestInsightsChart;")
    .replace('import {renderAthenaDemos} from "./insights-chart.js";', "const {renderAthenaDemos} = globalThis.__odysseyTestAthenaDemos;")
    .replace('import {mountInsights} from "./insights.js";', "const {mountInsights} = globalThis.__odysseyTestInsights;")
    .replace('import {createIcon} from "./icons.js";', "const {createIcon} = globalThis.__odysseyTestIcons;")
    .replace('import {createSpeakerAvatarFor, speakerIdentity} from "./speaker-identities.js";', "const {createSpeakerAvatarFor, speakerIdentity} = globalThis.__odysseyTestSpeakerIdentities;")
    .replace('import {mountPreferences} from "./preferences.js";', "const {mountPreferences} = globalThis.__odysseyTestPreferences;")
    .replace('import {uiText as t} from "./ui-text.js";', "const {uiText: t} = globalThis.__odysseyTestUiText;")
    .replace("void (async () => {", "globalThis.__odysseyAppReady = (async () => {");
  const fixtureSource = `${testable}\n// fixture ${fixtureNumber += 1}`;
  await import(`data:text/javascript;base64,${Buffer.from(fixtureSource).toString("base64")}`);
  await globalThis.__odysseyAppReady;
  return {document, elements, persisted, progressRequests, createdThreads, insightsCalls, turnsByConversation, storedTheme, renderedWithoutRecovery: () => renderedWithoutRecovery};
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
  assert.equal(reloaded.elements.conversation.children.length, 5);
  assert.ok(reloaded.elements.conversation.querySelector(".welcome-demo"));
  assert.equal(reloaded.elements.conversation.querySelectorAll(".welcome-surface-card").length, 3);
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

test("the shell starts on Hades with three icon destinations and thread controls in the drawer", async () => {
  const index = await readFile(new URL("../odyssey_web/index.html", import.meta.url), "utf8");
  const styles = await readFile(new URL("../odyssey_web/styles.css", import.meta.url), "utf8");
  assert.match(index, /<meta name="color-scheme" content="dark light">/);
  assert.match(index, /id="notes-tab"/);
  assert.match(index, /id="calendar-tab"/);
  assert.match(index, /id="insights-tab"/);
  assert.doesNotMatch(index, /id="chat-tab"|id="maps-tab"/);
  assert.equal((index.match(/class="app-nav-button"/g) ?? []).length, 3);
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

test("persisted preparing, prepared, and executing states keep an active donut", async () => {
  const page = await mountApp({
    turns: [],
    conversations: ["preparing", "prepared", "executing"].map((status, index) => ({
      conversation_id: `thread-${status}`, initial_message: `Request ${status}`,
      status, created_at: `2026-12-0${index + 1}T10:00:00Z`, response_count: 0,
    })),
  });
  for (const card of page.elements.feed.children.filter((item) => item.dataset.conversationId !== "existing-thread")) {
    assert.equal(card.querySelector(".feed-donut").className.includes("is-indeterminate"), true);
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
});

test("production feed keeps details private while retaining the compact state donut", async () => {
  const page = await mountApp({environment: "PROD", turns: [], conversations: [{conversation_id: "public", initial_message: "Consulta", status: "executing", request_detail: {
    request_id: "req-public", operational: {stages: [{name: "planner.preparation", provider_calls: [{name: "hermes"}]}]},
  }}]});
  const card = page.elements.feed.children[0];
  assert.ok(card.querySelector(".feed-donut"));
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
  assert.equal(page.document.documentElement.dataset.activeView, "notes");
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
    assert.equal(card.querySelector(".feed-donut").className.includes("is-indeterminate"), true);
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
  assert.deepEqual(detailsRequested, [{operation: "detail", payload: {note_id: "laura-note"}}]);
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

test("conversation reload keeps explicit Apolo identity and legacy assistant turns use Odyssey", async () => {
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
  assert.equal(messages[1].querySelector(".speaker-name").textContent, "Odyssey");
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
    assert.equal(speakerIdentity(id, "es").name, "Odyssey");
  }
});

test("chat bubbles keep user-right and assistant-left alignment in the flex transcript", async () => {
  const styles = await readFile(new URL("../odyssey_web/styles.css", import.meta.url), "utf8");
  assert.match(styles, /\.message-user\s*\{[^}]*align-self:\s*flex-end/u);
  assert.match(styles, /\.message-odyssey\s*\{[^}]*align-self:\s*flex-start/u);
});
