import assert from "node:assert/strict";
import test from "node:test";

import {mountPreferences} from "../odyssey_web/preferences.js";

class Element {
  constructor(dataset = {}) {
    this.dataset = dataset; this.attributes = {}; this.listeners = new Map(); this.value = ""; this.textContent = "";
    this.classList = {values: new Set(), toggle: (name, force) => force ? this.classList.values.add(name) : this.classList.values.delete(name), contains: (name) => this.classList.values.has(name)};
  }
  addEventListener(type, fn) { this.listeners.set(type, fn); }
  emit(type, event = {}) { this.listeners.get(type)?.(event); }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  click() { this.listeners.get("click")?.({}); }
  focus() { this.focused = true; }
  querySelector() { return this.firstFocusable ?? null; }
  querySelectorAll(selector) { return selector === "svg" ? (this.icons ?? []) : selector === "[data-language]" ? (this.buttons ?? []) : []; }
  closest(selector) { return selector === "[data-language]" && this.dataset.language ? this : null; }
}

function fixture() {
  const selectors = new Map();
  const root = new Element();
  const doc = {documentElement: root, title: "Odyssey", listeners: new Map(), querySelector: (selector) => selectors.get(selector) ?? null,
    querySelectorAll: (selector) => selector === "[data-i18n]" ? translated : [],
    addEventListener(type, fn) { this.listeners.set(type, fn); }};
  const translated = [new Element({i18n: "feed"}), new Element({i18n: "preferences"}), new Element({i18n: "dark"}),
    new Element({i18n: "realm.hades"}), new Element({i18n: "realm.hades.subtitle"}), new Element({i18n: "realm.orfeo"}),
    new Element({i18n: "realm.orfeo.subtitle"}), new Element({i18n: "realm.kronos.subtitle"}), new Element({i18n: "realm.iris.subtitle"})];
  const add = (selector, element = new Element()) => (selectors.set(selector, element), element);
  const menu = add("#menu-button"), drawer = add("#navigation-drawer"), backdrop = add("#drawer-backdrop"), close = add("#drawer-close");
  const theme = add("#appearance-toggle");
  theme.icons = [new Element(), new Element()]; theme.icons[0].classList.values.add("icon-sun"); theme.icons[1].classList.values.add("icon-moon");
  const language = add("#language-options");
  language.buttons = ["es", "ca", "fr", "en"].map((language) => new Element({language}));
  language.emitLanguage = (code) => language.listeners.get("click")?.({target: language.buttons.find((button) => button.dataset.language === code)});
  drawer.firstFocusable = new Element();
  let routed = 0;
  drawer.querySelectorAll = () => [];
  for (const id of ["#chat-tab", "#notes-tab", "#calendar-tab", "#insights-tab", "#calendar-prev", "#calendar-next", "#calendar-today", "#notes-filters", "#send-button", "#notes-search", "#chat-title", "#calendar-title"]) add(id);
  for (const id of ["#new-chat", "#conversation-search", "#conversation-filter", "#odyssey-feed", "#preferences-open"]) add(id);
  for (const key of ["chat.conversations", "chat.search", "chat.filter", "chat.active", "chat.completed", "chat.all", "chat.archived"]) translated.push(new Element({i18n:key}));
  const values = new Map(); const storage = {getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value)};
  return {doc, root, menu, drawer, backdrop, close, theme, language, translated, storage, values, routed: () => routed};
}

test("drawer preserves preferences and focus without screen navigation", () => {
  const page = fixture();
  mountPreferences({documentImpl: page.doc, storage: page.storage});
  assert.equal(page.root.dataset.theme, "dark");
  assert.equal(page.root.lang, "es");
  page.menu.emit("click");
  assert.equal(page.drawer.classList.contains("is-open"), true);
  assert.equal(page.drawer.getAttribute("aria-hidden"), "false");
  assert.equal(page.menu.getAttribute("aria-expanded"), "true");
  assert.equal(page.drawer.querySelectorAll("[data-view]").length, 0);
  assert.equal(page.routed(), 0);

  page.menu.emit("click");
  page.theme.emit("click");
  page.language.emitLanguage("fr");
  assert.equal(page.root.dataset.theme, "light");
  assert.equal(page.root.lang, "fr");
  assert.equal(page.theme.getAttribute("aria-pressed"), "true");
  assert.equal(page.theme.getAttribute("aria-label"), "Passer au mode sombre");
  assert.equal(page.language.buttons.find((button) => button.dataset.language === "fr").getAttribute("aria-pressed"), "true");
  assert.equal(page.translated[0].textContent, "Fil");
  assert.equal(page.translated[1].textContent, "Préférences");
  assert.equal(page.translated[3].textContent, "Hadès");
  assert.equal(page.translated[4].textContent, "Le royaume de la mémoire");
  assert.equal(page.translated[5].textContent, "Orphée");
  assert.equal(page.values.get("odyssey.appearance"), "light");
  assert.equal(page.values.get("odyssey.interface-language"), "fr");
  const reloaded = fixture();
  mountPreferences({documentImpl: reloaded.doc, storage: page.storage});
  assert.equal(reloaded.root.dataset.theme, "light");
  assert.equal(reloaded.root.lang, "fr");
  let prevented = false;
  page.doc.listeners.get("keydown")({key: "Escape", preventDefault() { prevented = true; }});
  assert.equal(prevented, true);
  assert.equal(page.drawer.classList.contains("is-open"), false);
  assert.equal(page.menu.focused, true);
});

test("section identity names, subtitles, and action labels cover ES, CA, FR, and EN", () => {
  const page = fixture();
  const preferences = mountPreferences({documentImpl: page.doc, storage: page.storage});
  const expected = {
    es: ["El comienzo de cada viaje", "El reino de la memoria", "El curso del tiempo", "Los colores del conocimiento"],
    ca: ["El començament de cada viatge", "El regne de la memòria", "El curs del temps", "Els colors del coneixement"],
    fr: ["Le début de chaque voyage", "Le royaume de la mémoire", "Le cours du temps", "Les couleurs du savoir"],
    en: ["The beginning of every journey", "The realm of memory", "The course of time", "The colors of knowledge"],
  };
  for (const [language, subtitles] of Object.entries(expected)) {
    preferences.applyLanguage(language);
    assert.equal(page.translated[3].textContent, language === "fr" ? "Hadès" : "Hades");
    assert.equal(page.translated[4].textContent, subtitles[1]);
    assert.equal(page.translated[5].textContent, {es:"Orfeo", ca:"Orfeu", fr:"Orphée", en:"Orpheus"}[language]);
    assert.equal(page.translated[6].textContent, subtitles[0]);
    assert.equal(page.translated[7].textContent, subtitles[2]);
    assert.equal(page.translated[8].textContent, subtitles[3]);
    assert.equal(page.doc.querySelector("#send-button").getAttribute("title"), expectedActionLabels[language].send);
  }
});

test("rapid language choices serialize account saves and apply only the latest confirmed choice", async () => {
  const page = fixture();
  const saves = [];
  const finish = new Map();
  const preferences = mountPreferences({
    documentImpl: page.doc,
    storage: page.storage,
    saveLanguage: (language) => {
      saves.push(language);
      return new Promise((resolve) => finish.set(language, resolve));
    },
  });

  const french = preferences.chooseLanguage("fr");
  const english = preferences.chooseLanguage("en");
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(saves, ["fr"]);
  assert.equal(page.root.lang, "es", "the UI keeps the last saved locale while a save is pending");

  finish.get("fr")();
  await french;
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(saves, ["fr", "en"]);
  assert.equal(page.root.lang, "es", "a stale save cannot apply over the newer selection");

  finish.get("en")();
  await english;
  assert.equal(page.root.lang, "en");
  assert.equal(page.values.get("odyssey.interface-language"), "en");
});

const expectedActionLabels = {
  es: {send:"Enviar"}, ca: {send:"Envia"}, fr: {send:"Envoyer"}, en: {send:"Send"},
};

test("sidebar labels and controls use the shared locale catalog", () => {
  const page = fixture();
  const preferences = mountPreferences({documentImpl:page.doc, storage:page.storage});
  const expected = {
    es:["Conversaciones","Buscar conversaciones","Filtrar conversaciones","Activas","Completadas","Todas","Archivadas"],
    ca:["Converses","Cerca converses","Filtra les converses","Actives","Completades","Totes","Arxivades"],
    fr:["Conversations","Rechercher des conversations","Filtrer les conversations","Actives","Terminées","Toutes","Archivées"],
    en:["Conversations","Search conversations","Filter conversations","Active","Completed","All","Archived"],
  };
  for (const [locale, labels] of Object.entries(expected)) {
    preferences.applyLanguage(locale);
    assert.deepEqual(page.translated.slice(9).map(e=>e.textContent),labels);
    assert.equal(page.doc.querySelector("#conversation-search").placeholder,labels[1]+"…");
    assert.equal(page.doc.querySelector("#conversation-filter").getAttribute("aria-label"),labels[2]);
    assert.equal(page.doc.querySelector("#odyssey-feed").getAttribute("aria-label"),labels[0]);
    assert.equal(page.doc.querySelector("#new-chat").getAttribute("aria-label"),{es:"Nuevo mensaje",ca:"Missatge nou",fr:"Nouveau message",en:"New message"}[locale]);
  }
});
