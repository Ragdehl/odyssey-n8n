import {uiText} from "./ui-text.js";

const STRINGS = Object.freeze({
  es: {insights: "Análisis", mapsSoon: "Maps · Próximamente", feed: "Feed", notes: "Notas", calendar: "Calendario", menu: "Abrir menú", close: "Cerrar menú", preferences: "Preferencias", appearance: "Apariencia", dark: "Oscuro", light: "Claro", switchToDark: "Cambiar a modo oscuro", switchToLight: "Cambiar a modo claro", language: "Idioma de interfaz", "interface-language": "Idioma de interfaz", today: "Ir a hoy", previous: "Mes anterior", next: "Mes siguiente", searchNotes: "Buscar notas…", filterNotes: "Filtrar notas", send: "Enviar", backFeed: "Volver al feed", newMessage: "Nuevo mensaje", requestPlaceholder: "Pregunta o dile algo a Odyssey", "conversation-title": "Conversación con Odyssey", "request-label": "Pregunta o dile algo a Odyssey", "input-hint": "Enter para enviar · Mayús+Enter para nueva línea", sort: "Ordenar", relevance: "Relevancia", "updated-recently": "Actualizadas recientemente", "created-recently": "Creadas recientemente", "created-first": "Creadas primero"},
  ca: {insights: "Anàlisi", mapsSoon: "Maps · Properament", feed: "Feed", notes: "Notes", calendar: "Calendari", menu: "Obrir menú", close: "Tancar menú", preferences: "Preferències", appearance: "Aparença", dark: "Fosc", light: "Clar", switchToDark: "Canvia al mode fosc", switchToLight: "Canvia al mode clar", language: "Idioma de la interfície", "interface-language": "Idioma de la interfície", today: "Ves a avui", previous: "Mes anterior", next: "Mes següent", searchNotes: "Cerca notes…", filterNotes: "Filtra les notes", send: "Envia", backFeed: "Torna al feed", newMessage: "Missatge nou", requestPlaceholder: "Pregunta o parla amb Odyssey", "conversation-title": "Conversa amb Odyssey", "request-label": "Pregunta o parla amb Odyssey", "input-hint": "Retorn per enviar · Majúscules+Retorn per fer una línia nova", sort: "Ordena", relevance: "Rellevància", "updated-recently": "Actualitzades recentment", "created-recently": "Creats recentment", "created-first": "Creats primer"},
  fr: {insights: "Analyses", mapsSoon: "Maps · Bientôt", feed: "Fil", notes: "Notes", calendar: "Calendrier", menu: "Ouvrir le menu", close: "Fermer le menu", preferences: "Préférences", appearance: "Apparence", dark: "Sombre", light: "Clair", switchToDark: "Passer au mode sombre", switchToLight: "Passer au mode clair", language: "Langue de l’interface", "interface-language": "Langue de l’interface", today: "Aller à aujourd’hui", previous: "Mois précédent", next: "Mois suivant", searchNotes: "Rechercher des notes…", filterNotes: "Filtrer les notes", send: "Envoyer", backFeed: "Retour au fil", newMessage: "Nouveau message", requestPlaceholder: "Posez une question à Odyssey", "conversation-title": "Conversation avec Odyssey", "request-label": "Posez une question à Odyssey", "input-hint": "Entrée pour envoyer · Maj+Entrée pour un retour à la ligne", sort: "Trier", relevance: "Pertinence", "updated-recently": "Modifiées récemment", "created-recently": "Créées récemment", "created-first": "Créées en premier"},
  en: {insights: "Insights", mapsSoon: "Maps · Coming soon", feed: "Feed", notes: "Notes", calendar: "Calendar", menu: "Open menu", close: "Close menu", preferences: "Preferences", appearance: "Appearance", dark: "Dark", light: "Light", switchToDark: "Switch to dark mode", switchToLight: "Switch to light mode", language: "Interface language", "interface-language": "Interface language", today: "Go to today", previous: "Previous month", next: "Next month", searchNotes: "Search notes…", filterNotes: "Filter notes", send: "Send", backFeed: "Back to feed", newMessage: "New message", requestPlaceholder: "Ask Odyssey something", "conversation-title": "Conversation with Odyssey", "request-label": "Ask Odyssey a question", "input-hint": "Enter to send · Shift+Enter for a new line", sort: "Sort", relevance: "Relevance", "updated-recently": "Recently updated", "created-recently": "Recently created", "created-first": "Oldest first"},
});

const EXTRA_STRINGS = Object.freeze({
  es: {"realm.orfeo.subtitle":"El comienzo de cada viaje", "realm.hades.subtitle":"El reino de la memoria", "realm.kronos.subtitle":"El curso del tiempo", "realm.iris.subtitle":"Los colores del conocimiento", "language.chooseTitle":"Elige el idioma", "language.chooseHint":"Podrás cambiarlo más adelante.", saveLanguageError:"No se pudo guardar el idioma de la cuenta.", atlasSearch:"Buscar en la memoria con Atlas", createChart:"Crear gráfico con Iris", souls:"almas", soulsLabel:"Almas en la memoria: {count}"},
  ca: {"realm.orfeo.subtitle":"El començament de cada viatge", "realm.hades.subtitle":"El regne de la memòria", "realm.kronos.subtitle":"El curs del temps", "realm.iris.subtitle":"Els colors del coneixement", "language.chooseTitle":"Tria l’idioma", "language.chooseHint":"El podràs canviar més endavant.", saveLanguageError:"No s’ha pogut desar l’idioma del compte.", atlasSearch:"Cerca a la memòria amb Atlas", createChart:"Crea un gràfic amb Iris", souls:"ànimes", soulsLabel:"Ànimes a la memòria: {count}"},
  fr: {"realm.orfeo.subtitle":"Le début de chaque voyage", "realm.hades.subtitle":"Le royaume de la mémoire", "realm.kronos.subtitle":"Le cours du temps", "realm.iris.subtitle":"Les couleurs du savoir", "language.chooseTitle":"Choisissez une langue", "language.chooseHint":"Vous pourrez la modifier plus tard.", saveLanguageError:"La langue du compte n’a pas pu être enregistrée.", atlasSearch:"Rechercher dans la mémoire avec Atlas", createChart:"Créer un graphique avec Iris", souls:"âmes", soulsLabel:"Âmes dans la mémoire : {count}"},
  en: {"realm.orfeo.subtitle":"The beginning of every journey", "realm.hades.subtitle":"The realm of memory", "realm.kronos.subtitle":"The course of time", "realm.iris.subtitle":"The colors of knowledge", "language.chooseTitle":"Choose your language", "language.chooseHint":"You can change it later.", saveLanguageError:"The account language could not be saved.", atlasSearch:"Search memory with Atlas", createChart:"Create a chart with Iris", souls:"souls", soulsLabel:"Souls in memory: {count}"},
});

const KEYS = Object.freeze({theme: "odyssey.appearance", language: "odyssey.interface-language"});

function readPreference(storage, key, fallback, allowed) {
  try {
    const value = storage?.getItem(key);
    return allowed.includes(value) ? value : fallback;
  } catch { return fallback; }
}

export function mountPreferences({documentImpl = document, storage = globalThis.localStorage, saveLanguage = null} = {}) {
  const root = documentImpl.documentElement;
  const menu = documentImpl.querySelector("#menu-button");
  const drawer = documentImpl.querySelector("#navigation-drawer");
  const backdrop = documentImpl.querySelector("#drawer-backdrop");
  const close = documentImpl.querySelector("#drawer-close");
  const themeToggle = documentImpl.querySelector("#appearance-toggle");
  const languageOptions = documentImpl.querySelector("#language-options");
  const languageCurrent = documentImpl.querySelector("#language-current");
  const preferencesDialog = documentImpl.querySelector("#preferences-dialog");
  const preferencesOpen = documentImpl.querySelector("#preferences-open");
  const onboardingDialog = documentImpl.querySelector("#language-onboarding");
  const onboardingOptions = documentImpl.querySelector("#language-onboarding-options");
  let returnFocus = null;
  let languageSelection = 0;
  let languageSaveQueue = Promise.resolve();

  function applyLanguage(language) {
    const labels = {...STRINGS[language] ?? STRINGS.es, ...EXTRA_STRINGS[language]};
    root.lang = language;
    for (const key of ["orfeo", "hades", "kronos", "iris"]) labels[`realm.${key}`] = uiText(`journey.ai.${key}.name`, {}, documentImpl);
    documentImpl.title = "Odyssey";
    for (const element of documentImpl.querySelectorAll?.("[data-i18n]") ?? []) {
      const key = element.dataset?.i18n;
      if (!key) continue;
      const label = labels[key] ?? uiText(key, {}, documentImpl);
      if (label !== key) element.textContent = label;
    }
    const text = (selector, value) => { const element = documentImpl.querySelector(selector); if (element) element.textContent = value; };
    const attr = (selector, name, value) => { const element = documentImpl.querySelector(selector); if (element) element.setAttribute(name, value); };
    for (const [id, key] of [["chat-tab", "feed"], ["notes-tab", "notes"], ["calendar-tab", "calendar"], ["insights-tab", "insights"], ["maps-tab", "mapsSoon"]]) {
      const button = documentImpl.querySelector(`#${id}`);
      if (button) { button.setAttribute("aria-label", labels[key]); button.title = labels[key]; }
    }
    attr("#menu-button", "aria-label", labels.menu);
    attr("#language-options", "aria-label", labels.language);
    attr("#drawer-close", "aria-label", labels.close);
    attr("#new-chat", "aria-label", labels.newMessage);
    attr("#new-chat", "title", labels.newMessage);
    attr("#preferences-open", "aria-label", labels.preferences);
    attr("#preferences-open", "title", labels.preferences);
    attr("#odyssey-feed", "aria-label", uiText("chat.conversations", {}, documentImpl));
    attr("#conversation-filter", "aria-label", uiText("chat.filter", {}, documentImpl));
    const conversationSearch = documentImpl.querySelector("#conversation-search");
    if (conversationSearch) conversationSearch.placeholder = uiText("chat.search", {}, documentImpl) + "…";
    attr("#calendar-prev", "aria-label", labels.previous);
    attr("#calendar-next", "aria-label", labels.next);
    attr("#calendar-today", "aria-label", labels.today);
    attr("#notes-filters", "aria-label", labels.filterNotes);
    attr("#send-button", "aria-label", labels.send);
    attr("#send-button", "title", labels.send);
    attr("#notes-search-form", "aria-label", labels.atlasSearch);
    attr("#notes-search", "aria-label", labels.atlasSearch);
    const searchIcon = documentImpl.querySelector("#notes-search-icon");
    if (searchIcon) searchIcon.title = labels.atlasSearch;
    const search = documentImpl.querySelector("#notes-search"); if (search) search.placeholder = labels.searchNotes;
    const input = documentImpl.querySelector("#request-input"); if (input) input.placeholder = `${labels.requestPlaceholder}…`;
    const back = documentImpl.querySelector("#back-to-feed"); if (back) { back.setAttribute("aria-label", labels.backFeed); back.title = labels.backFeed; }
    const newMessage = documentImpl.querySelector("#new-request"); if (newMessage) { newMessage.setAttribute("aria-label", labels.newMessage); newMessage.title = labels.newMessage; }
    for (const element of documentImpl.querySelectorAll?.("[data-i18n]") ?? []) {
      const key = element.dataset?.i18n;
      if (!key) continue;
      const label = labels[key] ?? uiText(key, {}, documentImpl);
      if (label !== key) element.textContent = label;
    }
  }

  function applyTheme(theme) {
    root.dataset.theme = theme;
    const colorScheme = documentImpl.querySelector('meta[name="color-scheme"]');
    colorScheme?.setAttribute("content", theme);
    if (themeToggle) {
      const nextLabel = theme === "dark" ? labelsFor(root.lang).switchToLight : labelsFor(root.lang).switchToDark;
      themeToggle.setAttribute("aria-label", nextLabel);
      themeToggle.title = nextLabel;
      themeToggle.setAttribute("aria-pressed", String(theme === "light"));
      for (const icon of themeToggle.querySelectorAll?.("svg") ?? []) {
        const hidden = icon.classList?.contains(theme === "dark" ? "icon-moon" : "icon-sun") ?? false;
        icon.hidden = hidden;
        if (hidden) icon.setAttribute("hidden", "");
        else icon.removeAttribute?.("hidden");
      }
    }
  }

  function labelsFor(language) { return {...(STRINGS[language] ?? STRINGS.es), ...EXTRA_STRINGS[language]}; }

  function applyLanguageChoice(language) {
    let selected = null;
    for (const button of languageOptions?.querySelectorAll?.("[data-language]") ?? []) {
      button.setAttribute("aria-pressed", String(button.dataset.language === language));
      if (button.dataset.language === language) selected = button;
    }
    if (languageCurrent && selected) {
      languageCurrent.replaceChildren(...[...selected.children].filter(child => child.tagName?.toLowerCase() === "svg").map(child => child.cloneNode(true)));
      languageCurrent.setAttribute("aria-label", labelsFor(language).language);
      languageCurrent.title = labelsFor(language).language;
    }
  }

  async function chooseLanguage(language, {persistAccount = true} = {}) {
    if (!STRINGS[language]) return false;
    const selection = ++languageSelection;
    if (persistAccount && typeof saveLanguage === "function") {
      const previousLanguage = STRINGS[root.lang] ? root.lang : "es";
      try {
        await (languageSaveQueue = languageSaveQueue.catch(() => {}).then(() => saveLanguage(language)));
      } catch (error) {
        if (selection === languageSelection) {
          languageSaveQueue = languageSaveQueue.catch(() => {}).then(() => saveLanguage(previousLanguage));
          try { await languageSaveQueue; } catch { /* Keep the UI and local preference at the last confirmed locale. */ }
        }
        throw error;
      }
      if (selection !== languageSelection) return true;
    }
    applyLanguage(language);
    applyTheme(root.dataset.theme ?? "dark");
    applyLanguageChoice(language);
    persist(KEYS.language, language);
    documentImpl.dispatchEvent?.(new CustomEvent("odyssey:interface-language-change", {detail: {language}}));
    return true;
  }

  function persist(key, value) { try { storage?.setItem(key, value); } catch { /* Preferences remain usable for this page. */ } }
  const theme = readPreference(storage, KEYS.theme, "dark", ["dark", "light"]);
  const language = readPreference(storage, KEYS.language, "es", Object.keys(STRINGS));
  if (languageOptions) languageOptions.hidden = true;
  applyLanguage(language);
  applyTheme(theme);
  applyLanguageChoice(language);
  themeToggle?.addEventListener("click", () => {
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(next);
    persist(KEYS.theme, next);
  });
  languageOptions?.addEventListener("click", (event) => {
    const next = event.target?.closest?.("[data-language]")?.dataset?.language;
    if (!STRINGS[next]) return;
    void chooseLanguage(next).catch(() => {
      const status = documentImpl.querySelector("#language-status");
      if (status) status.textContent = labelsFor(next).saveLanguageError;
    });
    languageOptions.hidden = true;
    languageCurrent?.setAttribute("aria-expanded", "false");
  });

  languageCurrent?.addEventListener("click", () => {
    const open = languageOptions?.hidden !== false;
    if (languageOptions) languageOptions.hidden = !open;
    languageCurrent.setAttribute("aria-expanded", String(open));
    if (open) languageOptions?.querySelector?.('[aria-pressed="true"]')?.focus?.();
  });

  preferencesOpen?.addEventListener("click", () => {
    setOpen(false);
    if (preferencesDialog?.showModal) preferencesDialog.showModal();
    else if (preferencesDialog) preferencesDialog.open = true;
  });
  preferencesDialog?.addEventListener("close", () => preferencesOpen?.focus?.());

  let onboardingResolve = null;
  onboardingDialog?.addEventListener("cancel", event => event.preventDefault());
  if (onboardingOptions) {
    const nativeNames = {es: "Español", ca: "Català", fr: "Français", en: "English"};
    for (const language of Object.keys(STRINGS)) {
      const button = documentImpl.createElement("button");
      button.type = "button";
      button.dataset.language = language;
      button.setAttribute("aria-label", nativeNames[language]);
      const flag = languageOptions?.querySelector?.(`[data-language="${language}"] svg`);
      if (flag) button.append(flag.cloneNode(true));
      const name = documentImpl.createElement("span");
      name.textContent = nativeNames[language];
      button.append(name);
      button.addEventListener("click", async () => {
        try {
          await chooseLanguage(language);
          if (onboardingDialog?.close) onboardingDialog.close();
          else if (onboardingDialog) onboardingDialog.open = false;
          onboardingResolve?.(language);
          onboardingResolve = null;
        } catch {
          const status = documentImpl.querySelector("#language-onboarding-status");
          if (status) status.textContent = labelsFor(language).saveLanguageError;
        }
      });
      onboardingOptions.append(button);
    }
  }
  function promptLanguage(suggested = "es") {
    const language = STRINGS[suggested] ? suggested : "es";
    for (const button of onboardingOptions?.querySelectorAll?.("[data-language]") ?? []) {
      button.setAttribute("aria-pressed", String(button.dataset.language === language));
    }
    if (onboardingDialog?.showModal) onboardingDialog.showModal();
    else if (onboardingDialog) onboardingDialog.open = true;
    onboardingOptions?.querySelector?.(`[data-language="${language}"]`)?.focus?.();
    return new Promise(resolve => { onboardingResolve = resolve; });
  }

  function setOpen(open) {
    if (!drawer || !menu) return;
    drawer.classList.toggle("is-open", open);
    drawer.setAttribute("aria-hidden", String(!open));
    drawer.inert = !open;
    menu.setAttribute("aria-expanded", String(open));
    if (backdrop) backdrop.hidden = !open;
    if (open) (drawer.querySelector("button, select") ?? drawer).focus?.();
    else returnFocus?.focus?.();
  }
  menu?.addEventListener("click", () => { returnFocus = menu; setOpen(true); });
  close?.addEventListener("click", () => setOpen(false));
  backdrop?.addEventListener("click", () => setOpen(false));
  documentImpl.addEventListener?.("keydown", (event) => {
    if (event.key === "Escape" && drawer?.classList.contains("is-open")) { event.preventDefault?.(); setOpen(false); }
  });
  return {
    applyLanguage,
    applyTheme,
    chooseLanguage,
    promptLanguage,
    languageSelectionVersion: () => languageSelection,
    settleLanguageSelection: async () => {
      await languageSaveQueue.catch(() => {});
      return root.lang;
    },
    close: () => setOpen(false),
    open: () => { returnFocus = menu; setOpen(true); },
  };
}

export const preferenceStrings = STRINGS;
