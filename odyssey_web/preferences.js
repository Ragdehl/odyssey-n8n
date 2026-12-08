const STRINGS = Object.freeze({
  es: {insights: "Análisis", feed: "Feed", notes: "Notas", calendar: "Calendario", menu: "Abrir menú", close: "Cerrar menú", preferences: "Preferencias", appearance: "Apariencia", dark: "Oscuro", light: "Claro", language: "Idioma de interfaz", "interface-language": "Idioma de interfaz", today: "Ir a hoy", previous: "Mes anterior", next: "Mes siguiente", searchNotes: "Buscar notas…", filterNotes: "Filtrar notas", send: "Enviar", backFeed: "Volver al feed", newMessage: "Nuevo mensaje", requestPlaceholder: "Pregunta o dile algo a Odyssey", "conversation-title": "Conversación con Odyssey", "request-label": "Pregunta o dile algo a Odyssey", "input-hint": "Enter para enviar · Mayús+Enter para nueva línea", sort: "Ordenar", relevance: "Relevancia", "updated-recently": "Actualizadas recientemente", "created-recently": "Creadas recientemente", "created-first": "Creadas primero"},
  ca: {insights: "Anàlisi", feed: "Feed", notes: "Notes", calendar: "Calendari", menu: "Obrir menú", close: "Tancar menú", preferences: "Preferències", appearance: "Aparença", dark: "Fosc", light: "Clar", language: "Idioma de la interfície", "interface-language": "Idioma de la interfície", today: "Ves a avui", previous: "Mes anterior", next: "Mes següent", searchNotes: "Cerca notes…", filterNotes: "Filtra les notes", send: "Envia", backFeed: "Torna al feed", newMessage: "Missatge nou", requestPlaceholder: "Pregunta o parla amb Odyssey", "conversation-title": "Conversa amb Odyssey", "request-label": "Pregunta o parla amb Odyssey", "input-hint": "Retorn per enviar · Majúscules+Retorn per fer una línia nova", sort: "Ordena", relevance: "Rellevància", "updated-recently": "Actualitzades recentment", "created-recently": "Creats recentment", "created-first": "Creats primer"},
  fr: {insights: "Analyses", feed: "Fil", notes: "Notes", calendar: "Calendrier", menu: "Ouvrir le menu", close: "Fermer le menu", preferences: "Préférences", appearance: "Apparence", dark: "Sombre", light: "Clair", language: "Langue de l’interface", "interface-language": "Langue de l’interface", today: "Aller à aujourd’hui", previous: "Mois précédent", next: "Mois suivant", searchNotes: "Rechercher des notes…", filterNotes: "Filtrer les notes", send: "Envoyer", backFeed: "Retour au fil", newMessage: "Nouveau message", requestPlaceholder: "Posez une question à Odyssey", "conversation-title": "Conversation avec Odyssey", "request-label": "Posez une question à Odyssey", "input-hint": "Entrée pour envoyer · Maj+Entrée pour un retour à la ligne", sort: "Trier", relevance: "Pertinence", "updated-recently": "Modifiées récemment", "created-recently": "Créées récemment", "created-first": "Créées en premier"},
  en: {insights: "Insights", feed: "Feed", notes: "Notes", calendar: "Calendar", menu: "Open menu", close: "Close menu", preferences: "Preferences", appearance: "Appearance", dark: "Dark", light: "Light", language: "Interface language", "interface-language": "Interface language", today: "Go to today", previous: "Previous month", next: "Next month", searchNotes: "Search notes…", filterNotes: "Filter notes", send: "Send", backFeed: "Back to feed", newMessage: "New message", requestPlaceholder: "Ask Odyssey something", "conversation-title": "Conversation with Odyssey", "request-label": "Ask Odyssey a question", "input-hint": "Enter to send · Shift+Enter for a new line", sort: "Sort", relevance: "Relevance", "updated-recently": "Recently updated", "created-recently": "Recently created", "created-first": "Oldest first"},
});

const KEYS = Object.freeze({theme: "odyssey.appearance", language: "odyssey.interface-language"});

function readPreference(storage, key, fallback, allowed) {
  try {
    const value = storage?.getItem(key);
    return allowed.includes(value) ? value : fallback;
  } catch { return fallback; }
}

export function mountPreferences({documentImpl = document, storage = globalThis.localStorage} = {}) {
  const root = documentImpl.documentElement;
  const menu = documentImpl.querySelector("#menu-button");
  const drawer = documentImpl.querySelector("#navigation-drawer");
  const backdrop = documentImpl.querySelector("#drawer-backdrop");
  const close = documentImpl.querySelector("#drawer-close");
  const themeSelect = documentImpl.querySelector("#appearance-select");
  const languageSelect = documentImpl.querySelector("#language-select");
  let returnFocus = null;

  function applyLanguage(language) {
    const labels = STRINGS[language] ?? STRINGS.es;
    root.lang = language;
    documentImpl.title = "Odyssey";
    for (const element of documentImpl.querySelectorAll?.("[data-i18n]") ?? []) {
      const key = element.dataset?.i18n;
      if (key && labels[key]) element.textContent = labels[key];
    }
    const text = (selector, value) => { const element = documentImpl.querySelector(selector); if (element) element.textContent = value; };
    const attr = (selector, name, value) => { const element = documentImpl.querySelector(selector); if (element) element.setAttribute(name, value); };
    for (const [id, key] of [["chat-tab", "feed"], ["notes-tab", "notes"], ["calendar-tab", "calendar"]]) {
      const button = documentImpl.querySelector(`#${id}`);
      if (button) { button.setAttribute("aria-label", labels[key]); button.title = labels[key]; }
    }
    attr("#menu-button", "aria-label", labels.menu);
    attr("#drawer-close", "aria-label", labels.close);
    attr("#calendar-prev", "aria-label", labels.previous);
    attr("#calendar-next", "aria-label", labels.next);
    attr("#calendar-today", "aria-label", labels.today);
    attr("#notes-filters", "aria-label", labels.filterNotes);
    attr("#send-button", "aria-label", labels.send);
    const search = documentImpl.querySelector("#notes-search"); if (search) search.placeholder = labels.searchNotes;
    const input = documentImpl.querySelector("#request-input"); if (input) input.placeholder = `${labels.requestPlaceholder}…`;
    const back = documentImpl.querySelector("#back-to-feed"); if (back) { back.setAttribute("aria-label", labels.backFeed); back.title = labels.backFeed; }
    const newMessage = documentImpl.querySelector("#new-request"); if (newMessage) { newMessage.setAttribute("aria-label", labels.newMessage); newMessage.title = labels.newMessage; }
    text("#chat-title", labels.feed);
    text("#notes-title", labels.notes);
    text("#calendar-title", labels.calendar);
    text("#insights-title", labels.insights);
  }

  function applyTheme(theme) {
    root.dataset.theme = theme;
    const colorScheme = documentImpl.querySelector('meta[name="color-scheme"]');
    colorScheme?.setAttribute("content", theme);
  }

  function persist(key, value) { try { storage?.setItem(key, value); } catch { /* Preferences remain usable for this page. */ } }
  const theme = readPreference(storage, KEYS.theme, "dark", ["dark", "light"]);
  const language = readPreference(storage, KEYS.language, "es", Object.keys(STRINGS));
  if (themeSelect) themeSelect.value = theme;
  if (languageSelect) languageSelect.value = language;
  applyTheme(theme);
  applyLanguage(language);
  themeSelect?.addEventListener("change", () => { const next = ["dark", "light"].includes(themeSelect.value) ? themeSelect.value : "dark"; applyTheme(next); persist(KEYS.theme, next); });
  languageSelect?.addEventListener("change", () => {
    const next = STRINGS[languageSelect.value] ? languageSelect.value : "es";
    applyLanguage(next);
    persist(KEYS.language, next);
    documentImpl.dispatchEvent?.(new CustomEvent("odyssey:interface-language-change", {detail: {language: next}}));
  });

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
  for (const button of drawer?.querySelectorAll?.("[data-view]") ?? []) {
    button.addEventListener("click", () => {
      const target = documentImpl.querySelector(`#${button.dataset.view}-tab`);
      if (target) target.click();
      else documentImpl.dispatchEvent?.(new CustomEvent("odyssey:navigate", {detail: {view: button.dataset.view}}));
      setOpen(false);
    });
  }
  return {applyLanguage, applyTheme, close: () => setOpen(false)};
}

export const preferenceStrings = STRINGS;
