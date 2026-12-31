/** In-memory presentation/state controller for the dependency-free Notes application view. */
import {NotesRequestError, requestNotes} from "./notes-client.js";
import {createIcon} from "./icons.js";
import {ADDRESSABLE_AGENTS, createSpeakerAvatarFor, portraitUrl, speakerIdentity} from "./speaker-identities.js";
import {uiPropertyLabel, uiText as t} from "./ui-text.js";
import {renderInsightsChart} from "./insights-chart.js";
import {appendInlineMarkdown, appendTextWithPhotos, notebookEditor, renderRichBlock, renderThreadText, saveToNoteButton, uploadPayload} from "./rich-content.js";
import {renderVisual} from "./visual.js";
import {mnemosynePanel} from "./mnemosyne.js";

const TYPE_PRESENTATION = Object.freeze({
  project: {label: "Proyecto", paths: ["m12 3 8 4.5-8 4.5L4 7.5 12 3Z", "m4 12.5 8 4.5 8-4.5", "m4 17 8 4.5 8-4.5"]},
  event: {label: "Evento", paths: ["M5 5h14v15H5z", "M8 3v4m8-4v4M5 9h14", "m9 14 2 2 4-4"]},
  task: {label: "Tarea", paths: ["M5 4h14v16H5z", "m8 12 2.5 2.5L16 9"]},
  goal: {label: "Objetivo", paths: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z", "M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10Z", "M12 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"]},
  knowledge: {label: "Conocimiento", paths: ["M3 5.5C5.5 4 9 4 12 6c3-2 6.5-2 9-.5V19c-2.5-1.5-6-1.5-9 .5-3-2-6.5-2-9-.5V5.5Z", "M12 6v13.5"]},
  store: {label: "Tienda", paths: ["M4 10h16v10H4z", "M3 6h18l-1 4H4L3 6Z", "M8 20v-6h5v6"]},
  product: {label: "Producto", paths: ["m4 7 8-4 8 4v10l-8 4-8-4V7Z", "m4 7 8 4 8-4", "M12 11v10"]},
  purchase: {label: "Compra", paths: ["M6 3h12v18H6z", "M9 8h6M9 12h6M9 16h4", "M8 3v3m8-3v3"]},
  recipe: {label: "Receta", paths: ["M4 12h16", "M6 12a6 6 0 0 0 12 0", "M8 5v4m4-5v5m4-4v4"]},
  document: {label: "Documento", paths: ["M7 3h7l4 4v14H7z", "M14 3v5h4", "M10 12h5M10 16h5"]},
  person: {label: "Persona", paths: ["M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z", "M5 21a7 7 0 0 1 14 0"]},
  location: {label: "Lugar", paths: ["M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0Z", "M12 10a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z"]},
});

const GENERAL_FIELDS = new Set(["type", "tags", "created_at", "updated_at"]);
const GROUP_PAGE_SIZE = 8;

function appendForgeIntroduction(messages) {
  try {
    if (globalThis.localStorage?.getItem("odyssey.forge.intro.seen") === "1") return;
  } catch { /* The guide remains available if browser storage is disabled. */ }
  const language = String(document.documentElement.lang || "en").toLowerCase().split("-")[0];
  const copy = ({
    es: "Soy Hefesto, el herrero de Odyssey. Aquí damos forma a tus notas: sus tipos y las propiedades que necesitas. Te propongo cambios y tú decides cuáles publicar. Para preguntas sobre Odyssey, habla con Atenea.",
    ca: "Soc Hefest, el ferrer d’Odyssey. Aquí donem forma a les notes: els tipus i les propietats que necessites. Et proposo canvis i tu decideixes quins publiques. Per preguntes sobre Odyssey, parla amb Atenea.",
    fr: "Je suis Héphaïstos, le forgeron d’Odyssey. Ici, nous façonnons vos notes : leurs types et les propriétés dont vous avez besoin. Je propose des changements et vous décidez lesquels publier. Pour les questions sur Odyssey, parlez à Athéna.",
    en: "I’m Hephaestus, Odyssey’s smith. Here we shape your notes: their types and the properties you need. I suggest changes, and you decide which ones to publish. For questions about Odyssey, talk to Athena.",
  })[language] || "I’m Hephaestus, Odyssey’s smith. Here we shape note types and properties. I suggest changes; you decide what to publish. For questions about Odyssey, talk to Athena.";
  const bubble = document.createElement("article");
  bubble.className = "forge-introduction";
  const identity = speakerIdentity("hefesto", language);
  bubble.append(createSpeakerAvatarFor("hefesto"));
  const body = document.createElement("div");
  const name = document.createElement("strong"); name.textContent = identity.name;
  const text = document.createElement("p"); text.textContent = copy;
  body.append(name, text); bubble.append(body); messages.append(bubble);
  try { globalThis.localStorage?.setItem("odyssey.forge.intro.seen", "1"); } catch { /* Presentation only. */ }
}

/** Mount the read-only Notes application while retaining its state while the view is inactive. */
export function mountNotes(root, {
  endpoint = "/api/notes",
  confirmImpl = (message) => globalThis.confirm?.(message) ?? false,
  reminderPanel = null,
  reminderPropertyValue = null,
  forgeSurface = null,
} = {}) {
  const state = {
    query: "", filters: [], sort: "relevance", items: [], cursor: null, loading: false,
    current: null, back: [], forward: [], feedScroll: 0, historical: false, mode: "feed",
    snapshot: null, total: 0, capabilities: {types: [], fields: []}, editing: false, metadataEditing: false, factDraft: null, contentEditing: null, noteTab: null,
    groups: new Map(), typeFilters: new Map(), openTypeFilter: null, expandedTypes: new Set(), collapsedTypes: new Set(), pendingGroupRefresh: false, refreshNeeded: false, detailRefreshNeeded: false,
    backlinks: new Map(), backlinkGeneration: 0, detailRequestVersion: 0, pendingOpenVersion: null,
    forgeDraft: null, forgeScope: null, forgePoll: null, forgeEditorTarget: null, forgeSourceType: null, forgePage: null, forgeRouteActive: false, forgeOpening: false, forgeReturnToChat: false, forgeSave: Promise.resolve(),
  };
  const search = root.querySelector("#notes-search");
  const searchForm = root.querySelector("#notes-search-form");
  const list = root.querySelector("#notes-list");
  const listView = root.querySelector("#notes-list-view");
  const detail = root.querySelector("#note-detail");
  const searchDock = root.querySelector("#notes-search-form");
  const sort = root.querySelector("#notes-sort");
  const status = root.querySelector("#notes-status");
  const chips = root.querySelector("#notes-filter-chips");
  const filterButton = root.querySelector("#notes-filters");
  const createTypeButton = root.querySelector("#notes-create-type");
  const schemaInfoButton = root.querySelector("#notes-schema-info");
  const filterSheet = document.querySelector("#notes-filter-sheet");
  const filterForm = document.querySelector("#notes-filter-form");
  const filterFields = document.querySelector("#notes-filter-fields");
  for (const [control, icon, key] of [[schemaInfoButton, "info", "notes.schemaInfoSoon"]]) {
    if (!control) continue;
    control.replaceChildren(createIcon(icon));
    control.disabled = true;
    control.setAttribute("aria-disabled", "true");
    control.setAttribute("aria-label", t(key));
    control.title = t(key);
  }

  if (createTypeButton) {
    createTypeButton.replaceChildren(createIcon("plus"));
    createTypeButton.disabled = false;
    createTypeButton.removeAttribute("aria-disabled");
    createTypeButton.setAttribute("aria-label", forgeText("newType"));
    createTypeButton.title = forgeText("newType");
    createTypeButton.addEventListener("click", () => void startForge({kind: "create_type"}));
  }
  if (schemaInfoButton) schemaInfoButton.addEventListener("click", () => openDefinition());
  for (const control of forgeSurface ? [createTypeButton, schemaInfoButton] : []) if (control) control.hidden = true;
  let definitionDialog = null;
  let forgeSelectedType = null;

  function openDefinition(selected = null) {
    const types = state.capabilities.types.filter(type => typeof type.description === "string" && Array.isArray(type.properties));
    if (!types.length) {
      if (forgeSurface) {
        const waiting = document.createElement("p"); waiting.className = "forge-surface-status"; waiting.textContent = t("forge.loading");
        forgeSurface.replaceChildren(waiting);
      }
      return;
    }
    if (definitionDialog?.open) definitionDialog.close();
    definitionDialog?.remove();
    definitionDialog = null;
    const inline = Boolean(forgeSurface);
    const dialog = inline ? null : document.createElement("dialog");
    definitionDialog = dialog;
    if (dialog) dialog.className = "notes-filter-sheet notes-definition-sheet";
    const heading = document.createElement("header");
    heading.className = inline ? "forge-surface-header" : "notes-filter-sheet-header";
    const title = document.createElement("h2");
    title.id = "notes-definition-title";
    title.textContent = selected ? definitionTypeLabel(selected) : t("schema.catalog");
    dialog?.setAttribute("aria-labelledby", title.id);
    if (inline && selected) heading.append(iconButton("chevron-left", t("forge.catalog"), () => openDefinition()));
    if (selected) heading.append(typeBadge(selected.id, selected));
    heading.append(title);
    if (dialog) heading.append(iconButton("close", t("ui.close"), () => dialog.close()));
    const content = document.createElement("div");
    content.className = "notes-definition-content";
    if (selected) {
      content.append(definitionText(selected));
      // Type actions sit at the top, before the property list, not after every property.
      if (!selected.managed_by) {
        const actions = document.createElement("div");
        actions.className = "forge-catalog-actions";
        actions.append(
          compactAction("edit", forgeText("editType"), () => void startForge({kind: "edit_type", type_id: selected.id}, selected.id)),
          compactAction("plus", forgeText("newProperty"), () => void startForge({kind: "create_property", type_id: selected.id}, selected.id)),
        );
        content.append(actions);
      }
      const subtitle = document.createElement("h3");
      subtitle.textContent = t("schema.properties");
      content.append(subtitle);
      const properties = document.createElement("div");
      properties.className = "forge-property-cards";
      if (!selected.properties.length) {
        const empty = document.createElement("p");
        empty.textContent = t("schema.noProperties");
        content.append(empty);
      }
      for (const field of selected.properties) {
        const row = document.createElement("section");
        row.className = "notes-definition-property";
        const line = document.createElement("div");
        line.className = "notes-definition-property-line";
        const name = document.createElement("strong");
        const propertyName = localizedName(field, field.name || uiPropertyLabel(field.id));
        name.textContent = propertyName;
        const format = document.createElement("span");
        format.className = "notes-definition-format";
        const kind = field.enum?.length ? "enum" : field.format === "date-time" ? "date-time" : field.value_type;
        const key = `schema.format.${kind}`;
        format.textContent = ` (${t(key) === key ? kind : t(key)})`;
        name.append(format);
        line.append(name);
        if (!selected.managed_by) {
          line.append(pencilButton(`${forgeText("edit")}: ${propertyName}`, () => void startForge({kind: "edit_property", type_id: selected.id, property_id: field.id}, selected.id)));
        }
        row.append(line, definitionText(field));
        properties.append(row);
      }
      if (selected.properties.length) content.append(properties);
    } else {
      // The catalogue as compact cards: type badge and name, its description, its property count.
      const cards = document.createElement("div");
      cards.className = "forge-type-cards";
      for (const type of types) {
        const card = document.createElement("article");
        card.className = "forge-type-card";
        const entry = button(definitionTypeLabel(type), () => openDefinition(type));
        entry.className = "notes-definition-catalog-entry";
        entry.prepend(typeBadge(type.id, type));
        const count = document.createElement("span");
        count.className = "forge-type-card-count";
        count.textContent = forgeText("propertyCount").replace("{count}", String(type.properties.length));
        card.append(entry, definitionText(type), count);
        cards.append(card);
      }
      content.append(cards);
    }
    // One global way in (Edgar, 25/12/2026): «Hablar con Hefesto» always starts a new, empty
    // conversation; earlier conversations and drafts stay in the history.
    if (inline) heading.append(compactAction("sparkle", forgeText("talk"), openNewHefesto));
    const feedback = document.createElement("p");
    feedback.className = "forge-open-status";
    feedback.setAttribute("role", "status");
    feedback.hidden = true;
    content.prepend(feedback);
    if (inline) {
      forgeSelectedType = selected?.id ?? null;
      forgeSurface.replaceChildren(heading, content);
      document.dispatchEvent(new CustomEvent("odyssey:forge-surface"));
      return;
    }
    dialog.append(heading, content);
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (definitionDialog === dialog) definitionDialog = null;
    });
    document.body.append(dialog);
    dialog.showModal();
  }

  function forgeText(key) {
    const language = document.documentElement.lang || "en";
    if (key === "draft") return ({es:"Borrador",ca:"Esborrany",fr:"Brouillon",en:"Draft"}[language] || "Draft");
    if (key === "selectBeforeEdit") return ({es:"Selecciona la propiedad para poder editarla.",ca:"Selecciona la propietat abans d’editar-la.",fr:"Sélectionnez la propriété avant de la modifier.",en:"Select this property before editing it."}[language] || "Select this property before editing it.");
    const guideText = {es:"Describe lo que necesitas",ca:"Descriu el que necessites",fr:"Décrivez votre besoin",en:"Describe what you need"};
    if (key === "guide") return guideText[language] || guideText.en;
    if (key === "talk") return ({es:"Hablar con Hefesto",ca:"Parla amb Hefest",fr:"Parler avec Héphaïstos",en:"Talk to Hephaestus"}[language] || "Talk to Hephaestus");
    if (key === "propertyCount") return ({es:"{count} propiedades",ca:"{count} propietats",fr:"{count} propriétés",en:"{count} properties"}[language] || "{count} properties");
    const strings = {
      es: {newType:"Crear tipo",edit:"Editar",editType:"Editar tipo",newProperty:"Nueva propiedad",resume:"Continuar borrador",back:"Volver a Hades",chat:"Habla con Hefesto",send:"Enviar",save:"Guardar edición",manual:"Editar propuesta",chatView:"Volver al chat",apply:"Crear",name:"Nombre",short:"Significado breve",full:"Definición completa",property:"Propiedad",format:"Formato",text:"Texto",integer:"Número entero",date:"Fecha",dateTime:"Fecha y hora",textList:"Lista de textos",person:"Persona",required:"Las propiedades nuevas son opcionales.",scope:"Alcance",saved:"Cambios guardados.",saving:"Guardando…",publishDone:"Tipo creado y disponible.",definition:"Pide cambios o ajusta el borrador directamente.",properties:"propiedades",confirmCreate:"¿Crear",evolve:"Probar y mejorar con Hefesto",publish:"Publicar cambios"},
      ca: {newType:"Crear tipus",edit:"Editar",editType:"Editar tipus",newProperty:"Propietat nova",resume:"Continua l’esborrany",back:"Torna a Hades",chat:"Parla amb Hefest",send:"Envia",save:"Desa l’edició",manual:"Edita la proposta",chatView:"Torna al xat",apply:"Crear",name:"Nom",short:"Significat breu",full:"Definició completa",property:"Propietat",format:"Format",text:"Text",integer:"Nombre enter",date:"Data",dateTime:"Data i hora",textList:"Llista de textos",person:"Persona",required:"Les propietats noves són opcionals.",scope:"Abast",saved:"Canvis desats.",saving:"Desant…",publishDone:"Tipus creat i disponible.",definition:"Demana canvis o ajusta directament l’esborrany.",properties:"propietats",confirmCreate:"Crear",evolve:"Prova i millora amb Hefest",publish:"Publica els canvis"},
      fr: {newType:"Créer un type",edit:"Modifier",editType:"Modifier le type",newProperty:"Nouvelle propriété",resume:"Reprendre le brouillon",back:"Retour à Hadès",chat:"Parlez avec Héphaïstos",send:"Envoyer",save:"Enregistrer",manual:"Modifier",chatView:"Retour au chat",apply:"Créer",name:"Nom",short:"Sens en bref",full:"Définition complète",property:"Propriété",format:"Format",text:"Texte",integer:"Nombre entier",date:"Date",dateTime:"Date et heure",textList:"Liste de textes",person:"Personne",required:"Les nouvelles propriétés sont facultatives.",scope:"Portée",saved:"Modifications enregistrées.",saving:"Enregistrement…",publishDone:"Type créé et disponible.",definition:"Demandez une modification ou ajustez le brouillon.",properties:"propriétés",confirmCreate:"Créer",evolve:"Tester et améliorer avec Héphaïstos",publish:"Publier les changements"},
      en: {newType:"Create type",edit:"Edit",editType:"Edit type",newProperty:"New property",resume:"Resume draft",back:"Back to Hades",chat:"Talk with Hephaestus",send:"Send",save:"Save",manual:"Edit",chatView:"Back to chat",apply:"Create",name:"Name",short:"Brief meaning",full:"Complete definition",property:"Property",format:"Format",text:"Text",integer:"Whole number",date:"Date",dateTime:"Date and time",textList:"List of text",person:"Person",required:"New properties are optional.",scope:"Scope",saved:"Changes saved.",saving:"Saving…",publishDone:"Type created and available.",definition:"Ask for changes or edit the draft directly.",properties:"properties",confirmCreate:"Create",evolve:"Test and improve with Hephaestus",publish:"Publish changes"},
    };
    return strings[language]?.[key] || strings.en[key] || key;
  }

  function languageText(values) {
    const language = document.documentElement.lang || "en";
    return values[language] || values.en;
  }

  /** Now as an ISO 8601 instant with the browser's explicit offset (date-time properties). */
  function localInstant(date = new Date()) {
    const pad = (value) => String(Math.trunc(Math.abs(value))).padStart(2, "0");
    const offset = -date.getTimezoneOffset();
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}${offset >= 0 ? "+" : "-"}${pad(offset / 60)}:${pad(offset % 60)}`;
  }

  /** Small icon-only edit control (same look as fact and note pencils); the label is its name. */
  function pencilButton(label, action) {
    const control = button("", action);
    control.type = "button";
    control.className = "forge-pencil forge-pencil-small";
    control.replaceChildren(createIcon("edit"));
    control.setAttribute("aria-label", label);
    control.title = label;
    return control;
  }

  /** Compact action: icon plus a short visible label. */
  function compactAction(icon, label, action) {
    const control = button("", action);
    control.type = "button";
    control.className = "forge-compact-action";
    const text = document.createElement("span");
    text.textContent = label;
    control.replaceChildren(createIcon(icon), text);
    return control;
  }

  /** Schema evolution is a conversation with Hefesto in the chat view (createHefestoThread, below). */
  function openNewHefesto() {
    if (definitionDialog?.open) definitionDialog.close();
    document.dispatchEvent(new CustomEvent("odyssey:new-hefesto"));
  }

  async function startForge(scope, sourceType = null, returnToChat = false) {
    if (state.forgeOpening) return;
    const dialog = definitionDialog?.open ? definitionDialog : null;
    const host = dialog || (forgeSurface && !forgeSurface.hidden ? forgeSurface : null);
    const feedback = host?.querySelector(".forge-open-status") || status;
    const controls = host?.querySelectorAll(".forge-inline-action, .forge-catalog-actions button, .forge-pencil-small, .forge-compact-action") || [];
    state.forgeOpening = true;
    if (feedback) {
      feedback.hidden = false;
      feedback.textContent = languageText({es:"Abriendo La Forja…",ca:"Obrint la Forja…",fr:"Ouverture de la Forge…",en:"Opening Forge…"});
    }
    for (const control of controls) control.disabled = true;
    try {
      let response = state.forgeDraft && JSON.stringify(state.forgeScope) === JSON.stringify(scope) ? state.forgeDraft : null;
      if (!response) {
        try { response = await requestNotes({endpoint, operation:"forge_load", payload:{scope}}); }
        catch (error) {
          if (!(error instanceof NotesRequestError) || error.code !== "draft unavailable") throw error;
          const draftId = `forge-${globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`}`;
          response = await requestNotes({endpoint, operation:"forge_begin", payload:{draft_id:draftId, scope}});
        }
      }
      if (dialog && (!dialog.open || definitionDialog !== dialog)) return;
      state.forgeDraft = response;
      state.forgeScope = scope;
      state.forgeReturnToChat = returnToChat;
      state.forgeEditorTarget = scope.kind === "edit_property" || scope.kind === "create_property"
        ? {kind:"property", type_id:scope.type_id, property_id:scope.property_id || response.scope?._created_property_id || null}
        : {kind:"type", type_id:scope.type_id || response.scope?._created_type_id || null};
      state.forgeSourceType = sourceType;
      enterForgeRoute();
      drawForgePage(sourceType);
      if (dialog?.open) dialog.close();
      if (feedback) feedback.textContent = "";
    } catch (error) {
      if (feedback) {
        feedback.textContent = languageText({es:"No se ha podido abrir La Forja. Vuelve a intentarlo.",ca:"No s'ha pogut obrir la Forja. Torna-ho a provar.",fr:"Impossible d’ouvrir la Forge. Réessayez.",en:"Could not open Forge. Please try again."});
        feedback.scrollIntoView?.({block:"nearest"});
      }
    } finally {
      state.forgeOpening = false;
      for (const control of controls) control.disabled = false;
    }
  }

  function enterForgeRoute() {
    if (state.forgeRouteActive) return;
    history.pushState({odysseyForgeDraft:state.forgeDraft.draft_id}, "", "#forge");
    state.forgeRouteActive = true;
  }

  /**
   * Schema evolution with Hefesto: the user explains an unexpected result, Hefesto proposes a
   * draft and simulates it (nothing saved); publication and saving an example are separate,
   * explicit decisions.
   */
  function drawForgePage(sourceType = null) {
    if (!state.forgeDraft) return;
    if (state.forgePopHandler) window.removeEventListener("popstate", state.forgePopHandler);
    state.forgePage?.remove();
    const scope = state.forgeScope;
    const doc = state.forgeDraft.document;
    let baseDoc = JSON.parse(JSON.stringify(doc));
    const activeTypeIds = new Set(state.capabilities.types.map(row => row.id));
    const target = doc.types.find(row => row.id === scope.type_id) ||
      (scope.kind === "create_type" ? doc.types.find(row => !activeTypeIds.has(row.id) && !row.managed_by) : null) || null;
    const activePropertyIds = new Set((state.capabilities.types.find(row=>row.id===scope.type_id)?.properties || []).map(row=>row.id));
    const prop = target?.properties.find(row => row.id === scope.property_id) ||
      (scope.kind === "create_property" ? target?.properties.find(row=>!activePropertyIds.has(row.id)) : null) || null;
    const page = document.createElement("section");
    page.className = "forge-page";
    page.setAttribute("aria-label", "Forge schema editor");
    page.dataset.forgeScope = scope.kind;
    state.forgePage = page;
    const header = document.createElement("header");
    header.className = "forge-page-header";
    const back = button(forgeText("back"), async () => {
      try { if (dirty) await persistManualAndTranslate(); await state.forgeSave; history.back(); }
      catch (error) { status.textContent=error.message; }
    });
    back.replaceChildren(createIcon("chevron-left"));
    back.className = "forge-back";
    back.setAttribute("aria-label", forgeText("back"));
    const title = document.createElement("div");
    title.className = "forge-title";
    const heading = document.createElement("h1");
    const scopeName = target?.presentation?.names?.[document.documentElement.lang] || target?.name || "";
    heading.textContent = scope.kind === "guide" ? forgeText("guide") :
      scope.kind === "add_facet" ? `${scopeName} · ${languageText({es:"Nueva faceta",ca:"Faceta nova",fr:"Nouvelle facette",en:"New facet"})}` :
      scope.kind === "create_type" ? forgeText("newType") :
      scope.kind === "edit_type" ? `${scopeName} · ${forgeText("editType")}` :
      `${scopeName} / ${scope.kind === "create_property" ? forgeText("newProperty") : (prop?.presentation?.names?.[document.documentElement.lang] || prop?.name || forgeText("property"))}`;
    title.append(heading);
    header.append(back, title);
    const grid = document.createElement("div");
    grid.className = "forge-workspace";
    const editor = document.createElement("form");
    editor.className = "forge-editor";
    editor.noValidate = true;
    const editorBack = button(forgeText("chatView"), async () => {
      try { await persistManualAndTranslate(); page.classList.remove("forge-manual-open"); paintHistory(); }
      catch (error) { status.textContent=error.message; }
    });
    editorBack.type = "button"; editorBack.className="forge-editor-back"; editor.append(editorBack);
    const preview = document.createElement("section");
    preview.className = "forge-preview forge-type-card";
    const previewHeading = document.createElement("h2");
    previewHeading.textContent = forgeText("draft");
    const previewEdit = button(forgeText("manual"), () => page.classList.toggle("forge-manual-open"));
    previewEdit.className = "forge-pencil";
    previewEdit.replaceChildren(createIcon("edit"));
    previewEdit.setAttribute("aria-label", forgeText("manual"));
    previewHeading.append(previewEdit);
    const previewBody = document.createElement("div");
    preview.append(previewHeading, previewBody);
    const conversation = document.createElement("section");
    conversation.className = "forge-conversation";
    const chatHeading = document.createElement("h2");
    chatHeading.textContent = forgeText("chat");
    const messages = document.createElement("div");
    messages.className = "forge-messages";
    appendForgeIntroduction(messages);
    const chatForm = document.createElement("form");
    chatForm.className = "forge-chat-form";
    const chatInput = document.createElement("textarea");
    chatInput.rows = 3;
    chatInput.placeholder = forgeText("definition");
    chatInput.setAttribute("aria-label", forgeText("chat"));
    const send = button(forgeText("send"), null);
    send.type = "submit";
    chatForm.append(chatInput, send);
    const status = document.createElement("p");
    status.className = "forge-status";
    status.setAttribute("role", "status");
    conversation.append(chatHeading, messages, status, chatForm);
    grid.append(editor, conversation);
    page.append(header, grid);
    document.body.append(page);
    const onPop = async () => {
      if (state.forgePage !== page) return;
      try {
        if (dirty) await persistManualAndTranslate();
        await state.forgeSave;
      } catch (error) {
        status.textContent=error.message;
        state.forgeRouteActive = false;
        enterForgeRoute();
        return;
      }
      page.remove();
      state.forgePage = null;
      state.forgePopHandler = null;
      state.forgeRouteActive = false;
      state.forgeEditorTarget = null;
      window.removeEventListener("popstate", onPop);
      if (state.forgeReturnToChat) {
        state.forgeReturnToChat = false;
        document.dispatchEvent(new CustomEvent("odyssey:forge-return-to-chat"));
      } else if (sourceType) openDefinition(state.capabilities.types.find(item => item.id === sourceType) || null);
      else openDefinition();
    };
    state.forgePopHandler = onPop;
    window.addEventListener("popstate", onPop);

    const editTarget = state.forgeEditorTarget || (scope.kind.endsWith("property")
      ? {kind:"property", type_id:scope.type_id, property_id:scope.property_id || scope._created_property_id}
      : {kind:"type", type_id:scope.type_id || scope._created_type_id});
    if (editTarget.kind === "property" && !editTarget.property_id && prop) {
      editTarget.property_id = prop.id;
      editTarget.type_id ||= target?.id;
    }
    const editingType = editTarget?.kind === "type"
      ? doc.types.find(row => row.id === (editTarget.type_id || target?.id)) || target
      : null;
    const editingPropertyType = editTarget?.kind === "property"
      ? doc.types.find(row => row.id === (editTarget.type_id || target?.id)) || target
      : null;
    const editingProperty = editingPropertyType?.properties.find(row => row.id === editTarget.property_id) ||
      (scope.kind === "create_type" ? [...(state.forgeDraft.history || [])].reverse().flatMap(item=>item?.property_suggestions || []).find(item=>item.id===editTarget.property_id) : null);
    const editingDefinition = editingType || editingProperty;
    const inputs = {};
    const localized = definition => definition?.presentation?.names?.[document.documentElement.lang] || definition?.name || "";
    const language = document.documentElement.lang || "en";
    inputs.names = {};
    inputs.name = addField(editor, forgeText("name"), "text",
      editingDefinition?.presentation?.names?.[language] || editingDefinition?.name || "");
    inputs.names[language] = inputs.name;
    const shortInput = addField(editor, forgeText("short"), "text", editingDefinition?.presentation?.short_descriptions?.[language] || editingDefinition?.presentation?.short_description || "");
    inputs.short = shortInput;
    const fullInput = addField(editor, forgeText("full"), "textarea", editingDefinition?.semantic_definition || editingDefinition?.description || "");
    inputs.full = fullInput;
    let formatInput = null;
    const editablePropertyIds = new Set((state.capabilities.types.find(row => row.id === (editTarget.type_id || scope.type_id))?.properties || []).map(row => row.id));
    const mayChangeFormat = editTarget.kind === "property" && editingProperty && !editablePropertyIds.has(editingProperty.id);
    if (scope.kind === "create_property" || mayChangeFormat) {
      formatInput = document.createElement("select");
      const formats = new Map();
      const fieldCapabilities = new Map((state.capabilities.fields || []).map(field=>[field.id,field]));
      for (const type of state.capabilities.types || []) for (const field of type.properties || []) {
        const supported=fieldCapabilities.get(field.id);
        const constraints={...(field.constraints || {})};
        if (!constraints.format && field.format) constraints.format=field.format;
        if (!constraints.enum?.length && Array.isArray(field.enum) && field.enum.length) constraints.enum=field.enum;
        if (!constraints.target_types && Array.isArray(supported?.target_types)) constraints.target_types=supported.target_types;
        const format = {value_type:field.value_type, constraints};
        formats.set(JSON.stringify(format), format);
      }
      // A new draft format need not exist in the active schema yet. Keep the
      // exact proposed format selected, rather than silently defaulting to text.
      const currentFormat = editingProperty ? {value_type:editingProperty.value_type, constraints:editingProperty.constraints || {}} : null;
      const current = currentFormat ? JSON.stringify(currentFormat) : null;
      if (current && !formats.has(current)) formats.set(current, currentFormat);
      const plainTextFormat=[...formats].find(([,format])=>format.value_type==="string"&&!Object.keys(format.constraints).length)?.[0];
      const formatEntries=[...formats];
      if(plainTextFormat) { const index=formatEntries.findIndex(([value])=>value===plainTextFormat); formatEntries.unshift(formatEntries.splice(index,1)[0]); }
      for (const [value, format] of formatEntries) {
        const option = document.createElement("option"); option.value = value;
        const sample = {value_type:format.value_type, constraints:format.constraints};
        const enumValues=format.constraints.enum;
        option.textContent = `${humanFormat(sample) || format.value_type}${humanConstraintSummary(format.constraints)}`;
        formatInput.append(option);
      }
      const selectedFormat = current || plainTextFormat;
      if (selectedFormat && [...formatInput.options].some(option => option.value === selectedFormat)) formatInput.value = selectedFormat;
      labelled(forgeText("format"), formatInput, editor);
      inputs.format = formatInput;
    }
    const note = document.createElement("p"); note.className = "forge-optionality"; note.textContent = forgeText("required"); editor.append(note);
    const save = button(forgeText("save"), null); save.type = "submit"; editor.append(save);
    function candidateFromInputs() {
      const candidate = JSON.parse(JSON.stringify(state.forgeDraft.document));
      const language = document.documentElement.lang || "en";
      const setPresentation = (item) => {
        item.presentation ||= {names:{}};
        item.presentation.names ||= {};
        item.presentation.short_descriptions ||= {};
        const value = inputs.name.value.trim();
        if (value) {
          item.name = value;
          item.presentation.names[language] = value;
        }
        item.presentation.short_description = inputs.short.value.trim();
        item.presentation.short_descriptions[language] = inputs.short.value.trim();
        item.description = inputs.full.value.trim();
        delete item.semantic_definition;
      };
      if (editTarget.kind === "type") {
        const name = inputs.name.value.trim();
        let row = candidate.types.find(item => item.id === editTarget.type_id) ||
          (scope.kind === "create_type" ? candidate.types.find(item=>!activeTypeIds.has(item.id) && !item.managed_by) : null);
        if (!row && !name) return candidate;
        if (!row) {
          const id = uniqueSchemaId(name, candidate.types.map(item=>item.id));
          row = {id, name, description:"", examples:[], properties:[], presentation:{names:{},short_description:""}};
          candidate.types.push(row);
          editTarget.type_id = id;
        }
        if (name) {
          row.name=name;
          row.presentation ||= {names:{}};
          row.presentation.names ||= {};
          row.presentation.names[language]=name;
        }
        setPresentation(row);
      } else {
        const row = candidate.types.find(item=>item.id===(editTarget.type_id || scope.type_id)) || target;
        if (!row) return candidate;
        let field = row.properties.find(item=>item.id===editTarget.property_id) ||
          (!editTarget.property_id && (scope.kind === "create_property" || scope.kind === "create_type") ? row.properties.find(item=>!activePropertyIds.has(item.id)) : null);
        const name = inputs.name.value.trim();
        if (!field && name) {
          const id = uniqueSchemaId(name, row.properties.map(item=>item.id));
          field = {id,value_type:"string",required:false,filterable:true,description:"",presentation:{names:{},short_description:""}};
          row.properties.push(field);
          editTarget.property_id = id;
          editTarget.type_id ||= row.id;
        }
        if (field) {
          if (inputs.format) {
            const fmt=JSON.parse(inputs.format.value);
            field.value_type=fmt.value_type;
            if (Object.keys(fmt.constraints).length) field.constraints=fmt.constraints; else delete field.constraints;
          }
          setPresentation(field);
        }
      }
      return candidate;
    }
    const paintPreview = () => {
      const value = candidateFromInputs();
      const type = value.types.find(item=>item.id===scope.type_id) || value.types.at(-1);
      previewBody.replaceChildren();
      if (!type) { previewBody.textContent = forgeText("definition"); return; }
      if (typeCardTitle) typeCardTitle.textContent=localized(type)||type.name;
      if (typeCardBrief) typeCardBrief.textContent=localizedBrief(type)||"";
      if (typeCardFull) typeCardFull.textContent=type.semantic_definition||type.description||"";
      for (const field of type.properties || []) {
        const row=document.createElement("section"); row.className="forge-preview-property";
        const line=document.createElement("div"); line.className="notes-definition-property-line";
        const fieldName=localized(field)||field.name||field.id;
        const name=document.createElement("strong"); name.textContent=fieldName;
        const format=document.createElement("span"); format.className="notes-definition-format forge-format-label"; format.textContent=` (${humanFormat(field)}${humanConstraintSummary(field.constraints)})`;
        name.append(format);
        const short=document.createElement("p"); short.textContent=localizedBrief(field)||field.description||"";
        const fieldDetails=document.createElement("details"); const fieldSummary=document.createElement("summary"); fieldSummary.textContent=forgeText("full");
        const fieldBody=document.createElement("p"); fieldBody.textContent=field.semantic_definition||field.description||"";
        const pencil=pencilButton(`${forgeText("manual")}: ${fieldName}`,()=>{state.forgeEditorTarget={kind:"property",type_id:type.id,property_id:field.id};drawForgePage(sourceType);state.forgePage.classList.add("forge-manual-open");});
        line.append(name,pencil);
        fieldDetails.append(fieldSummary,fieldBody); row.append(line,short,fieldDetails); previewBody.append(row);
      }
    };
    let dirty = false;
    let localizationDirty = false;
    let approvalButton = null;
    let typeCardTitle = null;
    let typeCardBrief = null;
    let typeCardFull = null;
    const manualEntry = () => {
      const entry={role:"user",text:`${forgeText("edit")}: ${inputs.name.value.trim() || heading.textContent}`};
      if (editTarget.kind === "property") {
        const candidate=candidateFromInputs();
        const owner=candidate.types.find(item=>item.id===editTarget.type_id);
        const property=owner?.properties.find(item=>item.id===editTarget.property_id);
        if (property) entry.property_snapshot={type_id:owner.id,property};
      }
      return entry;
    };
    const persist = (entry = null) => {
      if (!dirty && !entry) return state.forgeSave;
      const candidate = candidateFromInputs();
      state.forgeDraft.document = candidate;
      state.forgeSave = state.forgeSave.catch(() => {}).then(async () => {
        status.textContent = forgeText("saving");
        state.forgeDraft = await requestNotes({endpoint,operation:"forge_update",payload:{draft_id:state.forgeDraft.draft_id,expected_revision:state.forgeDraft.revision,document:candidate,entry}});
        baseDoc = JSON.parse(JSON.stringify(candidate));
        dirty = false;
        status.textContent = forgeText("saved");
        paintHistory();
      });
      return state.forgeSave;
    };
    async function persistManualAndTranslate() {
      if (dirty) await persist(manualEntry());
      if (!localizationDirty) return;
      state.forgeDraft = (await requestNotes({endpoint,operation:"forge_translate",payload:{draft_id:state.forgeDraft.draft_id,expected_revision:state.forgeDraft.revision,language:document.documentElement.lang || "en",target:editTarget}})).draft;
      baseDoc = JSON.parse(JSON.stringify(state.forgeDraft.document));
      localizationDirty = false;
      paintPreview();
    }
    let debounce = null;
    const editableInputs = [inputs.name, inputs.short, inputs.full, ...(inputs.format ? [inputs.format] : [])];
    for (const input of new Set(editableInputs)) input.addEventListener("input", () => {
      dirty = true;
      if (input !== inputs.format) localizationDirty = true;
      state.forgeDraft.document = candidateFromInputs(); paintPreview();
    });
    editor.addEventListener("submit", async event => {
      event.preventDefault(); clearTimeout(debounce);
      try {
        await persistManualAndTranslate();
        page.classList.remove("forge-manual-open");
      } catch (error) { status.textContent=error.message; }
    });
    function paintHistory() {
      messages.replaceChildren();
      const history = state.forgeDraft.history || [];
      const currentDoc = state.forgeDraft.document;
      const currentType = currentDoc.types.find(item=>item.id===scope.type_id) || currentDoc.types.find(item=>!activeTypeIds.has(item.id)&&!item.managed_by);
      const selectedNames = new Set((currentType?.properties || []).map(item=>item.id));
      let typeCard = null;
      if (currentType) {
        if (approvalButton && scope.kind === "create_type") approvalButton.textContent = `${languageText({es:"Crear",ca:"Crear",fr:"Créer",en:"Create"})} ${localized(currentType)||currentType.name} · ${currentType.properties.length} ${forgeText("properties")}`;
        typeCard=document.createElement("article"); typeCard.className="forge-message forge-type-card-message";
        const titleLine=document.createElement("div"); titleLine.className="notes-definition-property-line forge-type-card-title";
        const title=document.createElement("strong"); title.textContent=localized(currentType)||currentType.name;
        const brief=document.createElement("p"); brief.textContent=localizedBrief(currentType)||"";
        const full=document.createElement("details"); const summary=document.createElement("summary"); summary.textContent=forgeText("full"); const body=document.createElement("p"); body.textContent=currentType.semantic_definition||currentType.description||""; full.append(summary,body);
        const pencil=pencilButton(`${forgeText("manual")}: ${title.textContent}`,()=>{state.forgeEditorTarget={kind:"type",type_id:currentType.id};drawForgePage(sourceType);state.forgePage.classList.add("forge-manual-open");});
        titleLine.append(title,pencil);
        typeCard.append(titleLine,brief,full);
        if (scope.kind !== "create_type") typeCard.append(previewBody);
        if (scope.kind !== "create_type") messages.append(typeCard);
      }
      const propertyChoices = new Map();
      for (const item of history) {
        if (item?.role === "assistant" && Array.isArray(item.property_suggestions)) {
          for (const property of item.property_suggestions) {
            if (typeof property?.id === "string") {
              propertyChoices.set(property.id, {property, source:"proposal"});
            }
          }
        }
      }
      for (const item of history) {
        const snapshot = item?.property_snapshot;
        if (snapshot?.type_id === currentType?.id && typeof snapshot.property?.id === "string") {
          propertyChoices.set(snapshot.property.id, {property:snapshot.property, source:"snapshot"});
        }
      }
      for (const property of currentType?.properties || []) {
        if (typeof property?.id === "string") {
          propertyChoices.set(property.id, {property, source:"document"});
        }
      }
      for (const entry of history) {
        if (!entry || !["user","assistant"].includes(entry.role)) continue;
        const bubble=document.createElement("article"); bubble.className=`forge-message forge-${entry.role}`;
        const text=document.createElement("p"); text.textContent=entry.text || ""; bubble.append(text);
        if (entry.explanation) { const explain=document.createElement("small"); explain.textContent=entry.explanation; bubble.append(explain); }
        if (entry.role === "assistant" && Array.isArray(entry.filter_examples) && entry.filter_examples.length) {
          const examples = document.createElement("section"); examples.className = "forge-usage-examples";
          const heading = document.createElement("strong");
          heading.textContent = languageText({es:"Ejemplos de filtros Hades",ca:"Exemples de filtres d’Hadès",fr:"Exemples de filtres Hadès",en:"Hades filter examples"});
          examples.append(heading);
          for (const item of entry.filter_examples) {
            if (!item || typeof item.filter !== "string") continue;
            const line = document.createElement("p"); line.textContent = item.filter;
            if (typeof item.purpose === "string" && item.purpose) { const purpose = document.createElement("small"); purpose.textContent = item.purpose; line.append(document.createElement("br"), purpose); }
            examples.append(line);
          }
          bubble.append(examples);
        }
        if (entry.role === "assistant" && Array.isArray(entry.analytics_questions) && entry.analytics_questions.length) {
          const questions = document.createElement("section"); questions.className = "forge-usage-examples";
          const heading = document.createElement("strong"); heading.textContent = languageText({es:"Preguntas que podría responder",ca:"Preguntes que podria respondre",fr:"Questions auxquelles cela pourrait répondre",en:"Questions this could answer"});
          questions.append(heading);
          for (const item of entry.analytics_questions) if (typeof item === "string") { const line = document.createElement("p"); line.textContent = item; questions.append(line); }
          bubble.append(questions);
        }
        if (entry.role === "assistant" && entry.chart_preview) {
          const preview = document.createElement("section"); preview.className = "forge-chart-preview";
          const caption = document.createElement("strong"); caption.textContent = languageText({es:"Ejemplo ficticio · datos temporales",ca:"Exemple fictici · dades temporals",fr:"Exemple fictif · données temporaires",en:"Fictional example · temporary data"}); preview.append(caption);
          const requiredIds = new Set(Array.isArray(entry.chart_preview.depends_on) ? entry.chart_preview.depends_on : []);
          const requiredSuggestions = (entry.property_suggestions || []).filter(item => requiredIds.has(item.id));
          const removedDependency = requiredSuggestions.find(item => !selectedNames.has(item.id));
          if (removedDependency) {
            const message = document.createElement("p"); message.textContent = languageText({es:`La gráfica necesita «${removedDependency.name}». Selecciona de nuevo esa propiedad para mostrarla.`,ca:`El gràfic necessita «${removedDependency.name}». Torna a seleccionar aquesta propietat per mostrar-lo.`,fr:`Le graphique dépend de « ${removedDependency.name} ». Resélectionnez cette propriété pour l’afficher.`,en:`This chart needs “${removedDependency.name}”. Select that property again to show it.`}); preview.append(message);
          } else if (entry.chart_preview.state === "ready") {
            if (entry.chart_preview.chart_question || entry.chart_preview.question) { const question = document.createElement("p"); question.textContent = entry.chart_preview.chart_question || entry.chart_preview.question; preview.append(question); }
            preview.append(renderInsightsChart({chart:entry.chart_preview.chart,columns:entry.chart_preview.columns,rows:entry.chart_preview.rows,question:entry.chart_preview.question}, t));
            if (entry.chart_preview.explanation) { const explanation = document.createElement("small"); explanation.textContent = entry.chart_preview.explanation; preview.append(explanation); }
          } else {
            const message = document.createElement("p"); message.textContent = entry.chart_preview.message || languageText({es:"No se pudo preparar el gráfico de ejemplo.",ca:"No s’ha pogut preparar el gràfic d’exemple.",fr:"Le graphique d’exemple n’a pas pu être préparé.",en:"The example chart could not be prepared."}); preview.append(message);
          }
          bubble.append(preview);
        }
        if (scope.kind === "create_type" && entry.role === "assistant" && entry === history.filter(item=>item?.role==="assistant").at(-1) && propertyChoices.size) {
          const suggestions = document.createElement("div");
          suggestions.className = "forge-suggestions";
          const label = document.createElement("strong");
          label.textContent = languageText({es:"Propiedades del borrador",ca:"Propietats de l’esborrany",fr:"Propriétés du brouillon",en:"Draft properties"});
          suggestions.append(label);
          for (const {property:proposal, source} of propertyChoices.values()) {
            if (!proposal || typeof proposal.id !== "string") continue;
            const card = document.createElement("section"); card.className = "forge-suggestion";
            const labelControl = document.createElement("label"); labelControl.className="forge-property-choice";
            const choice=document.createElement("input"); choice.type="checkbox"; choice.checked=selectedNames.has(proposal.id);
            const proposalName = proposal.presentation?.names?.[document.documentElement.lang] || proposal.name || uiPropertyLabel(proposal.id);
            const name = document.createElement("strong"); name.textContent = proposalName;
            const meaning = document.createElement("p"); meaning.textContent = proposal.presentation?.short_descriptions?.[document.documentElement.lang] || proposal.meaning || proposal.description || "";
            const format = document.createElement("small"); format.textContent = `${humanFormat({value_type:proposal.value_type,constraints:proposal.constraints||{}})||languageText({es:"Formato no disponible",ca:"Format no disponible",fr:"Format non disponible",en:"Format unavailable"})}${humanConstraintSummary(proposal.constraints||{})}`;
            const pencil=button(forgeText("manual"),()=>{state.forgeEditorTarget={kind:"property",type_id:currentType?.id||scope.type_id,property_id:proposal.id};drawForgePage(sourceType);state.forgePage.classList.add("forge-manual-open");});
            pencil.className="forge-pencil"; pencil.replaceChildren(createIcon("edit")); pencil.setAttribute("aria-label",forgeText("manual"));
            pencil.disabled=!choice.checked;
            pencil.title=choice.checked?forgeText("manual"):forgeText("selectBeforeEdit");
            pencil.setAttribute("aria-description",pencil.title);
            const details=document.createElement("details"); const detailsSummary=document.createElement("summary"); detailsSummary.textContent=forgeText("full"); const detailsBody=document.createElement("p"); detailsBody.textContent=proposal.description||proposal.semantic_definition||proposal.definition||proposal.meaning||""; details.append(detailsSummary,detailsBody);
            choice.addEventListener("change", async () => {
              try {
                const current = JSON.parse(JSON.stringify(state.forgeDraft.document));
                const type = current.types.find(item => item.id === scope.type_id) || current.types.find(item => !activeTypeIds.has(item.id) && !item.managed_by);
                if (!type) throw new Error("El tipo aún no está en el borrador.");
                const index=type.properties.findIndex(item=>item.id===proposal.id);
                if (choice.checked && index<0) {
                  if (source !== "proposal") {
                    type.properties.push(JSON.parse(JSON.stringify(proposal)));
                  } else {
                    const language = document.documentElement.lang || "en";
                    const constraints = Object.fromEntries(Object.entries(proposal.constraints || {}).filter(([, value]) => value !== null && value !== undefined && value !== ""));
                    const presentation = JSON.parse(JSON.stringify(proposal.presentation || {names:{[language]:proposalName},short_descriptions:{[language]:proposal.meaning||""}}));
                    presentation.short_description = proposal.meaning || presentation.short_descriptions?.[language] || "";
                    type.properties.push({id:proposal.id,value_type:proposal.value_type,required:false,filterable:true,description:proposal.definition||proposal.description||"",constraints,presentation});
                  }
                }
                if (!choice.checked && index>=0) type.properties.splice(index,1);
                state.forgeDraft = await requestNotes({endpoint,operation:"forge_update",payload:{draft_id:state.forgeDraft.draft_id,expected_revision:state.forgeDraft.revision,document:current}});
                pencil.disabled=!choice.checked;
                pencil.title=choice.checked?forgeText("manual"):forgeText("selectBeforeEdit");
                pencil.setAttribute("aria-description",pencil.title);
                paintPreview(); paintHistory();
              } catch (error) { status.textContent = error.message; }
            });
            labelControl.append(choice,name); const headingRow=document.createElement("div"); headingRow.className="forge-suggestion-heading"; headingRow.append(labelControl,pencil); card.append(headingRow, meaning, format, details); suggestions.append(card);
          }
          bubble.insertBefore(suggestions, bubble.querySelector(".forge-usage-examples, .forge-chart-preview") || null);
        }
        if (scope.kind === "create_type" && entry.role === "assistant" && currentType && entry === history.filter(item=>item?.role==="assistant").at(-1)) {
          bubble.insertBefore(typeCard, bubble.querySelector(".forge-suggestions, .forge-usage-examples, .forge-chart-preview") || null);
        }
        messages.append(bubble);
      }
      const assistantMessages=messages.querySelectorAll(".forge-assistant");
      if (assistantMessages.length > 1) assistantMessages[assistantMessages.length - 1].scrollIntoView({block:"start"});
      else messages.scrollTop=0;
    }
    chatForm.addEventListener("submit", async event => {
      event.preventDefault(); const text=chatInput.value.trim(); if (!text) return;
      clearTimeout(debounce); send.disabled=true;
      try {
        if (dirty) await persist(manualEntry());
        const response = await requestNotes({endpoint,operation:"forge_turn",payload:{draft_id:state.forgeDraft.draft_id,expected_revision:state.forgeDraft.revision,message:text,language:document.documentElement.lang || "en"}});
        state.forgeDraft=response.draft; chatInput.value=""; status.textContent=response.explanation || forgeText("saved");
        // A guided draft becomes the ordinary scope of the object Hefesto chose.
        const resolved = state.forgeScope?.kind === "guide" ? response.draft?.scope?._resolved : null;
        if (resolved) {
          state.forgeScope = {...resolved};
          state.forgeEditorTarget = resolved.kind === "create_property"
            ? {kind:"property", type_id:resolved.type_id, property_id:response.draft.scope._created_property_id || null}
            : {kind:"type", type_id:resolved.type_id || response.draft.scope._created_type_id || null};
        }
        paintHistory();
        drawForgePage(sourceType);
      } catch (error) { status.textContent=error.message; send.disabled=false; }
    });
    const actions = document.createElement("div"); actions.className="forge-publication-actions";
    const createLabel = target
      ? `${languageText({es:"Crear",ca:"Crear",fr:"Créer",en:"Create"})} ${target.presentation?.names?.[document.documentElement.lang] || target.name} · ${target.properties?.length || 0} ${forgeText("properties")}`
      : forgeText("newType");
    const approve = button(scope.kind === "create_type" ? createLabel : forgeText("publish"), async () => {
      approve.disabled=true;
      try {
        if (!window.confirm(scope.kind === "create_type" ? `${forgeText("confirmCreate")} ${approve.textContent.replace(/^Crear\s|^Créer\s|^Create\s/, "")} ?` : `${forgeText("publish")} ?`)) { approve.disabled=false; return; }
        clearTimeout(debounce);
        if (dirty) await persist(manualEntry());
        await state.forgeSave;
        state.forgeDraft=await requestNotes({endpoint,operation:"forge_approve",payload:{draft_id:state.forgeDraft.draft_id,expected_revision:state.forgeDraft.revision}});
        state.forgeDraft=await requestNotes({endpoint,operation:"forge_publish",payload:{draft_id:state.forgeDraft.draft_id,expected_revision:state.forgeDraft.revision}});
        status.textContent=forgeText("publishDone");
        state.capabilities=await requestNotes({endpoint,operation:"capabilities"});
        renderList();
        state.forgeDraft=null; state.forgeScope=null;
        setTimeout(()=>history.back(),500);
      } catch(error) { status.textContent=error.message; approve.disabled=false; }
    });
    approvalButton = approve;
    // Publication sits in the page header, away from the conversation flow.
    actions.append(approve); header.append(actions);
    paintPreview(); paintHistory();
  }

  function addField(parent, labelText, kind, value) {
    const control = kind === "textarea" ? document.createElement("textarea") : document.createElement("input");
    if (kind !== "textarea") control.type = kind;
    control.value = value || "";
    return labelled(labelText, control, parent);
  }
  function labelled(labelText, control, parent = null) {
    const label = document.createElement("label"); label.className="forge-field";
    const title = document.createElement("span"); title.textContent=labelText; label.append(title,control);
    if (parent) parent.append(label);
    return control;
  }
  function uniqueSchemaId(label, used) {
    const base=label.normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().replace(/[^a-z0-9]+/g,"_").replace(/^_+|_+$/g,"").slice(0,40) || "new_item";
    let candidate=base; let suffix=2; while (used.includes(candidate)) candidate=`${base}_${suffix++}`; return candidate;
  }

  function definitionTypeLabel(type) {
    return localizedName(type, typeLabel(type.id));
  }

  // Localized name the NoteSchema declares for a type's property, or the generic UI label.
  function declaredPropertyName(typeId, field) {
    const definition = state.capabilities?.types?.find((item) => item.id === typeId)?.properties?.find((item) => item.id === field);
    return localizedName(definition, uiPropertyLabel(field));
  }

  function propertyLabelOf(typeId, field) { return declaredPropertyName(typeId, field); }

  function localizedName(definition, fallback) {
    const language = document.documentElement.lang || "en";
    return definition?.presentation?.names?.[language] || fallback;
  }

  function localizedBrief(definition) {
    const language = document.documentElement.lang || "en";
    return definition?.presentation?.short_descriptions?.[language] || definition?.presentation?.short_description || definition?.short_description || "";
  }

  function humanFormat(field) {
    const format = field.value_type === "date" ? "date" : field.constraints?.format || field.format || field.value_type;
    const labels = {
      es: {string:"Texto", integer:"Número entero", date:"Fecha", "date-time":"Fecha y hora", "array[string]":"Lista de textos", note:"Enlace a una nota", "array[note]":"Lista de enlaces a notas"},
      ca: {string:"Text", integer:"Nombre enter", date:"Data", "date-time":"Data i hora", "array[string]":"Llista de textos", note:"Enllaç a una nota", "array[note]":"Llista d’enllaços a notes"},
      fr: {string:"Texte", integer:"Nombre entier", date:"Date", "date-time":"Date et heure", "array[string]":"Liste de textes", note:"Lien vers une note", "array[note]":"Liste de liens vers des notes"},
      en: {string:"Text", integer:"Whole number", date:"Date", "date-time":"Date and time", "array[string]":"List of text", note:"Link to a note", "array[note]":"List of note links"},
    };
    return labels[document.documentElement.lang || "en"]?.[format] || labels.en[format] || "";
  }

  function humanConstraintSummary(constraints = {}) {
    const parts=[];
    if(Array.isArray(constraints.enum)&&constraints.enum.length) parts.push(`${languageText({es:"Valores",ca:"Valors",fr:"Valeurs",en:"Values"})}: ${constraints.enum.join(", ")}`);
    if(Number.isFinite(constraints.minimum)||Number.isFinite(constraints.maximum)) parts.push(`${constraints.minimum??"…"}–${constraints.maximum??"…"}`);
    if(constraints.unique_items===true) parts.push(languageText({es:"sin duplicados",ca:"sense duplicats",fr:"sans doublons",en:"without duplicates"}));
    if(Array.isArray(constraints.target_types)&&constraints.target_types.length) {
      const names=constraints.target_types.map(id=>{const type=(state.capabilities.types||[]).find(item=>item.id===id);return type?localizedName(type,type.name):id;});
      parts.push(`${languageText({es:"Notas de tipo",ca:"Notes del tipus",fr:"Notes de type",en:"Notes of type"})} ${names.join(", ")}`);
    }
    return parts.length?` · ${parts.join(" · ")}`:"";
  }

  function definitionText(definition) {
    const section = document.createElement("div");
    section.className = "notes-definition-text";
    const brief = document.createElement("p");
    brief.className = "notes-definition-brief";
    brief.textContent = localizedBrief(definition) || definition.description;
    section.append(brief);
    if (brief.textContent !== definition.description || !definition.short_description) {
      const full = document.createElement("details");
      const label = document.createElement("summary");
      label.textContent = t("schema.fullDefinition");
      const description = document.createElement("p");
      description.textContent = definition.semantic_definition || definition.description;
      full.append(label, description);
      section.append(full);
    }
    return section;
  }

  function fieldFormat(field) {
    return state.capabilities.fields.find((candidate) => candidate.id === field)?.format ?? null;
  }

  async function load({reset = false, mode = state.mode, snapshotIds = state.snapshot?.note_ids ?? [], throwOnError = false} = {}) {
    if (mode !== "snapshot" && !state.historical) {
      await loadGroups({reset, mode, throwOnError});
      return;
    }
    if (state.loading || (!reset && !state.cursor)) return;
    state.loading = true;
    status.textContent = t("notes.loading");
    try {
      const page = await requestNotes({endpoint, operation: "query", payload: {
        mode, query: state.query, filters: state.filters, sort: state.sort,
        cursor: reset ? null : state.cursor, snapshot_ids: snapshotIds,
      }});
      if (reset) state.items = [];
      if (page.mode === "snapshot" && state.snapshot) {
        const available = new Map(page.items.map((item) => [item.id, item]));
        const offset = page.snapshot_offset ?? 0;
        const ids = state.snapshot.note_ids.slice(offset, offset + 40);
        state.items.push(...ids.map((id) => available.get(id) ?? {id, unavailable: true}));
      } else {
        state.items.push(...page.items);
      }
      state.cursor = page.next_cursor;
      state.total = page.total;
      state.historical = page.mode === "snapshot";
      state.mode = page.mode;
      renderList();
      renderStatus(page.total);
    } catch (error) {
      if (error instanceof NotesRequestError && error.code === "STALE_CURSOR") {
        state.cursor = null;
        status.textContent = t("notes.changed");
      } else {
        status.textContent = t("notes.loadError");
      }
      if (throwOnError) throw error;
    } finally {
      state.loading = false;
    }
  }

  async function loadGroups({reset, mode, throwOnError}) {
    if (state.loading) {
      if (reset) {
        state.pendingGroupRefresh = true;
        state.mode = mode;
      }
      return;
    }
    state.loading = true;
    state.mode = mode;
    state.cursor = null;
    state.items = [];
    if (reset) state.groups = new Map();
    const types = eligibleTypes();
    status.textContent = t("notes.loading");
    try {
      const results = reset && types.length
        ? [await loadFirstPages(types, mode).then((value) => ({status: "fulfilled", value}), (reason) => ({status: "rejected", reason}))]
        : await Promise.allSettled(types.map((type) => loadGroup(type.id, {reset, mode, render: false})));
      state.total = types.reduce((total, type) => total + (state.groups.get(type.id)?.total ?? 0), 0);
      renderList();
      renderStatus(state.total);
      const failure = results.find((result) => result.status === "rejected");
      if (failure) {
        status.textContent = t("notes.groupsError");
        if (throwOnError) throw failure.reason;
      }
    } finally {
      state.loading = false;
      if (state.pendingGroupRefresh) {
        state.pendingGroupRefresh = false;
        void loadGroups({reset: true, mode: state.mode, throwOnError: false});
      }
    }
  }

  /** Load the first page of every type group in one Notes request (Hades P3). */
  async function loadFirstPages(types, mode) {
    const groups = types.map((type) => {
      const pending = {...(state.groups.get(type.id) ?? {items: [], cursor: null, total: 0}), loading: true, error: false};
      state.groups.set(type.id, pending);
      return {type, pending, hasSpecific: Boolean(state.typeFilters.get(type.id)?.length)};
    });
    const base = {mode, query: state.query, sort: state.sort};
    const queries = groups.flatMap(({type, hasSpecific}) => [
      {...base, filters: filtersForType(type.id), page_size: GROUP_PAGE_SIZE},
      ...(hasSpecific ? [{...base, filters: filtersForType(type.id, false), page_size: 1}] : []),
    ]);
    let pages;
    try {
      ({pages} = await requestNotes({endpoint, operation: "query_batch", payload: {queries}}));
      if (pages.length !== queries.length) throw new NotesRequestError("Páginas de notas inválidas.");
    } catch (error) {
      for (const {type, pending} of groups) {
        if (state.groups.get(type.id) === pending && !state.historical) state.groups.set(type.id, {...pending, loading: false, error: true});
      }
      throw error;
    }
    let index = 0;
    for (const {type, pending, hasSpecific} of groups) {
      const page = pages[index++];
      const baseline = hasSpecific ? pages[index++] : null;
      if (state.groups.get(type.id) !== pending || state.historical) continue;
      state.groups.set(type.id, {items: [...page.items], cursor: page.next_cursor, total: page.total,
        baseline: baseline ? baseline.total : page.total, loading: false, error: false});
    }
  }

  async function loadGroup(typeId, {reset = false, mode = state.mode, render = true} = {}) {
    const previous = state.groups.get(typeId) ?? {items: [], cursor: null, total: 0, loading: false};
    if (previous.loading || (!reset && !previous.cursor)) return;
    const pending = {...previous, loading: true, error: false};
    state.groups.set(typeId, pending);
    const filters = filtersForType(typeId);
    const hasSpecific = Boolean(state.typeFilters.get(typeId)?.length);
    const payload = {mode, query: state.query, filters, sort: state.sort,
      page_size: GROUP_PAGE_SIZE, cursor: reset ? null : previous.cursor, snapshot_ids: []};
    try {
      const [page, baseline] = hasSpecific && reset
        ? await Promise.all([
          requestNotes({endpoint, operation: "query", payload}),
          requestNotes({endpoint, operation: "query", payload: {
            ...payload, filters: filtersForType(typeId, false), page_size: 1, cursor: null,
          }}),
        ])
        : [await requestNotes({endpoint, operation: "query", payload}), null];
      if (state.groups.get(typeId) !== pending || state.historical) return;
      state.groups.set(typeId, {
        items: reset ? [...page.items] : [...previous.items, ...page.items],
        cursor: page.next_cursor, total: page.total, baseline: baseline?.total ?? (hasSpecific ? previous.baseline : page.total), loading: false, error: false,
      });
    } catch (error) {
      if (state.groups.get(typeId) !== pending || state.historical) return;
      if (error instanceof NotesRequestError && error.code === "STALE_CURSOR" && !reset) {
        state.groups.set(typeId, {...previous, cursor: null, loading: false});
        await loadGroup(typeId, {reset: true, mode, render});
        return;
      }
      state.groups.set(typeId, {...previous, loading: false, error: true});
      if (render) status.textContent = t("notes.groupUpdateError");
      throw error;
    }
    if (render) {
      state.total = eligibleTypes().reduce((total, type) => total + (state.groups.get(type.id)?.total ?? 0), 0);
      renderList();
      renderStatus(state.total);
    }
  }

  function eligibleTypes() {
    const selected = state.filters.find((filter) => filter.field === "type" && filter.op === "eq")?.value;
    return state.capabilities.types.filter(type => !selected || type.id === selected);
  }

  function filtersForType(typeId, includeSpecific = true) {
    return uniqueFilters([
      ...state.filters.filter(filter => filter.field !== "type" && GENERAL_FIELDS.has(filter.field)),
      {field: "type", op: "eq", value: typeId},
      ...(includeSpecific ? state.typeFilters.get(typeId) ?? [] : []),
    ]);
  }

  async function loadCapabilities() {
    try {
      state.capabilities = await requestNotes({endpoint, operation: "capabilities"});
      updateControlAvailability();
    } catch {
      filterButton.disabled = true;
    }
  }

  function renderStatus(total = state.total) {
    if (!state.historical || !state.snapshot) {
      const count = Number.isFinite(total) ? Math.max(0, total) : 0;
      const countText = document.createElement("span");
      countText.textContent = count ? t("notes.count", {count}) : t("notes.empty");
      const souls = document.createElement("span");
      souls.className = "notes-souls-count";
      souls.textContent = `${count} ${t("notes.souls")}`;
      souls.setAttribute("aria-label", t("notes.soulsLabel", {count}));
      status.replaceChildren(countText, souls);
      return;
    }
    const count = state.snapshot.truncated
      ? `${state.snapshot.note_ids.length} de ${state.snapshot.total}`
      : state.snapshot.total;
    if (state.snapshot.kind === "affected_notes") {
      status.replaceChildren(document.createTextNode(t("notes.snapshotAffected", {count})));
      appendSnapshotExit();
      return;
    }
    status.replaceChildren(document.createTextNode(t("notes.snapshotHistorical", {count})));
    status.append(document.createTextNode(" · "));
    appendSnapshotExit();
  }

  function appendSnapshotExit() {
    const all = iconButton("notes", t("notes.all"), () => void leaveSnapshot());
    all.className = "notes-show-all";
    status.append(all);
  }

  async function leaveSnapshot() {
    state.snapshot = null;
    state.historical = false;
    state.query = "";
    state.filters = [];
    state.typeFilters.clear();
    state.openTypeFilter = null;
    state.sort = "relevance";
    state.items = [];
    state.cursor = null;
    state.current = null;
    state.back = [];
    state.forward = [];
    state.feedScroll = 0;
    state.mode = "feed";
    search.value = "";
    sort.value = state.sort;
    showList();
    renderList();
    await load({reset: true, mode: "feed", snapshotIds: []});
  }

  function renderList() {
    const nodes = state.historical ? historicalGroupNodes() : groupedResultNodes();
    list.replaceChildren(...nodes);
    if (state.cursor) {
      const more = iconButton("chevron-down", t("notes.more"), () => void load());
      more.className = "notes-more";
      list.append(more);
    }
    renderFilterChips();
    updateControlAvailability();
  }

  function groupedResultNodes() {
    if (["feed", "local"].includes(state.mode) && !state.historical) {
      return eligibleTypes().map((type) => typeGroup(type, state.groups.get(type.id)));
    }
    const grouped = new Map(state.capabilities.types.map((type) => [type.id, []]));
    const loose = [];
    for (const note of state.items) {
      const items = grouped.get(note.type);
      if (items) items.push(note); else loose.push(note);
    }
    return [
      ...state.capabilities.types.filter((type) => grouped.get(type.id).length)
        .map((type) => typeGroup(type, {items: grouped.get(type.id), total: grouped.get(type.id).length})),
      ...loose.map((note) => note.unavailable ? unavailableRow(note.id) : noteRow(note, () => void open(note.id), state.capabilities.types.find(type => type.id === note.type))),
    ];
  }

  function historicalGroupNodes() {
    const types = new Map(state.capabilities.types.map((type) => [type.id, type]));
    const nodes = [];
    let run = [];
    let runType = null;
    const flush = () => {
      if (!run.length) return;
      nodes.push(typeGroup(types.get(runType), {items: run, total: run.length}));
      run = [];
    };
    for (const item of state.items) {
      const type = item.unavailable ? null : types.get(item.type);
      if (!type) {
        flush();
        runType = null;
        nodes.push(item.unavailable ? unavailableRow(item.id) : noteRow(item, () => void open(item.id), types.get(item.type)));
      } else if (runType === item.type) run.push(item);
      else { flush(); runType = item.type; run = [item]; }
    }
    flush();
    return nodes;
  }

  function typeGroup(type, group = {items: [], cursor: null, total: 0}) {
    const section = document.createElement("section");
    section.className = `notes-type-group type-${type.id}`;
    section.dataset.type = type.id;
    const header = document.createElement("header");
    header.className = "notes-type-group-header";
    const active = state.historical ? [] : state.typeFilters.get(type.id) ?? [];
    const collapsed = state.collapsedTypes.has(type.id) ||
      (!state.expandedTypes.has(type.id) && !group.total && !active.length && !group.error);
    const toggleGroup = () => {
      if (collapsed) {
        state.collapsedTypes.delete(type.id);
        state.expandedTypes.add(type.id);
      } else {
        state.collapsedTypes.add(type.id);
        state.expandedTypes.delete(type.id);
      }
      renderList();
    };
    const hasDefinition = !forgeSurface && typeof type.description === "string" && Array.isArray(type.properties);
    const toggle = button("", hasDefinition ? () => openDefinition(type) : toggleGroup);
    toggle.className = "notes-type-toggle";
    if (hasDefinition) toggle.setAttribute("aria-haspopup", "dialog");
    else toggle.setAttribute("aria-expanded", String(!collapsed));
    const name = document.createElement("span");
    name.className = "notes-type-name";
    name.textContent = localizedName(type, typeLabel(type.id));
    const count = document.createElement("span");
    count.className = "notes-type-count";
    count.textContent = active.length && Number.isInteger(group.baseline)
      ? `${group.total ?? 0}/${group.baseline}` : String(group.total ?? 0);
    const rule = document.createElement("span");
    rule.className = "notes-type-rule";
    toggle.append(typeBadge(type.id, type), name, count, rule);
    const chevron = createIcon("chevron-down");
    const arrow = button("", toggleGroup);
    arrow.className = "notes-type-chevron";
    arrow.setAttribute("aria-label", name.textContent);
    arrow.setAttribute("aria-expanded", String(!collapsed));
    arrow.append(chevron);
    header.append(toggle);
    if (!state.historical) {
      const filter = iconButton("filter", t("notes.typeFilters", {type: name.textContent}), () => {
        state.openTypeFilter = state.openTypeFilter === type.id ? null : type.id;
        renderList();
      });
      filter.className = "notes-type-filter";
      filter.setAttribute("aria-expanded", String(state.openTypeFilter === type.id));
      filter.setAttribute("aria-pressed", String(Boolean(active.length)));
      if (active.length) {
        const n = document.createElement("span");
        n.className = "notes-type-filter-count";
        n.textContent = String(active.length);
        filter.append(n);
      }
      header.append(filter);
    }
    header.append(arrow);
    section.append(header);
    if (!state.historical && state.openTypeFilter === type.id) section.append(typeFilterPanel(type));
    if (active.length) {
      const row = document.createElement("div");
      row.className = "notes-type-filter-chips";
      active.forEach((filter, index) => {
        const value = filterValueLabel(filter);
        const chip = button("", () => {
          state.typeFilters.set(type.id, active.filter((_, i) => i !== index));
          state.openTypeFilter = null;
          void refreshType(type.id);
        });
        chip.className = "notes-filter-chip notes-local-filter-chip";
        chip.setAttribute("aria-label", t("notes.deleteFilter", {field: filterLabel(filter.field), value}));
        chip.append(document.createTextNode(`${filterLabel(filter.field)}: ${value}`), createIcon("close"));
        row.append(chip);
      });
      section.append(row);
    }
    const body = document.createElement("div");
    body.className = "notes-type-group-body";
    body.hidden = collapsed;
    for (const note of group.items ?? []) body.append(noteRow(note, () => void open(note.id), type));
    if (!group.total && active.length && !group.error) {
      const empty = document.createElement("span");
      empty.className = "notes-type-specific-empty";
      empty.textContent = t("notes.empty");
      body.append(empty);
    }
    if (group.error) {
      const error = document.createElement("p");
      error.className = "notes-group-error";
      error.textContent = t("notes.groupUpdateError");
      body.append(error);
    }
    if (group.cursor) {
      const more = iconButton("chevron-down", t("notes.groupMore"), () => void loadGroup(type.id));
      more.className = "notes-group-more";
      body.append(more);
    }
    section.append(body);
    return section;
  }

  function typeFilterPanel(type) {
    const form = document.createElement("form");
    form.className = "notes-type-filter-panel";
    const heading = document.createElement("header");
    const title = document.createElement("strong");
    title.textContent = t("notes.typeFilters", {type: localizedName(type, typeLabel(type.id))});
    const close = iconButton("close", t("ui.close"), () => {
      state.openTypeFilter = null;
      renderList();
    });
    heading.append(title, close);
    const fields = document.createElement("div");
    fields.className = "notes-type-specific-filters";
    const definitions = renderTypeSpecificFields(type.id, fields);
    const values = state.typeFilters.get(type.id) ?? [];
    syncTypeSpecificFields(type.id, fields, values, definitions);
    const actions = document.createElement("div");
    actions.className = "notes-filter-actions";
    const clear = button(t("ui.clear"), () => {
      state.typeFilters.delete(type.id);
      state.openTypeFilter = null;
      void refreshType(type.id);
    });
    clear.className = "filter-secondary";
    const apply = document.createElement("button");
    apply.type = "submit";
    apply.textContent = t("ui.apply");
    apply.disabled = !definitions.length;
    actions.append(clear, apply);
    form.append(heading, fields, actions);
    form.addEventListener("submit", event => {
      event.preventDefault();
      const next = readSpecificFilters(definitions, fields);
      state.typeFilters.set(type.id, next);
      state.openTypeFilter = null;
      state.collapsedTypes.delete(type.id);
      state.expandedTypes.add(type.id);
      void refreshType(type.id);
    });
    return form;
  }

  async function refreshType(typeId) {
    if (state.historical) return;
    if (state.loading) {
      state.pendingGroupRefresh = true;
      return;
    }
    // Supersede an in-flight pagination request for this type only.
    state.groups.delete(typeId);
    renderList();
    try {
      await loadGroup(typeId, {reset: true});
    } catch {
      renderList();
      status.textContent = t("notes.groupUpdateError");
    }
  }

  function updateControlAvailability() {
    if (schemaInfoButton) {
      const ready = state.capabilities.types.some(type => typeof type.description === "string" && Array.isArray(type.properties));
      schemaInfoButton.disabled = !ready;
      schemaInfoButton.setAttribute("aria-disabled", String(!ready));
      schemaInfoButton.setAttribute("aria-label", t(ready ? "schema.catalog" : "notes.schemaInfoSoon"));
      schemaInfoButton.title = t(ready ? "schema.catalog" : "notes.schemaInfoSoon");
    }
    sort.disabled = state.historical;
    filterButton.disabled = state.historical || !state.capabilities.types.length;
    filterButton.setAttribute("aria-pressed", String(Boolean(state.filters.length) && !state.historical));
    sort.title = `${t("ui.sort")}: ${sort.selectedOptions?.[0]?.textContent ?? state.sort}`;
  }

  function renderFilterChips() {
    chips.replaceChildren(...state.filters.map((filter, index) => {
      const value = filterValueLabel(filter);
      if (state.historical) {
        const chip = document.createElement("span");
        chip.className = "notes-filter-chip";
        chip.textContent = `${filterLabel(filter.field)}: ${value}`;
        return chip;
      }
      const chip = button("", () => {
        state.filters.splice(index, 1);
        void refreshCurrentList();
      });
      chip.className = "notes-filter-chip";
      chip.setAttribute("aria-label", t("notes.deleteFilter", {field: filterLabel(filter.field), value}));
      chip.append(document.createTextNode(`${filterLabel(filter.field)}: ${value}`), createIcon("close"));
      return chip;
    }));
  }

  async function refreshCurrentList() {
    state.current = null;
    showList();
    try {
      await load({reset: true, mode: state.query.trim() ? "local" : "feed", throwOnError: true});
      state.refreshNeeded = false;
      state.detailRefreshNeeded = false;
    } catch {
      // Keep the stale marker so the next Notes visit can refresh again.
    }
  }

  function invalidateNoteData() {
    state.backlinks.clear();
    state.backlinkGeneration += 1;
    state.detailRequestVersion += 1;
    state.refreshNeeded = true;
    state.detailRefreshNeeded = true;
  }

  function refreshIfStale() {
    if (!state.refreshNeeded || state.historical) return;
    // A note being opened (e.g. from a thread card) wins: refreshing the stale list now
    // would show the list and discard that detail. The list refreshes when going back.
    if (state.pendingOpenVersion !== null && state.pendingOpenVersion === state.detailRequestVersion) return;
    if (state.current && detail && !detail.hidden) {
      if (state.detailRefreshNeeded) void open(state.current.note.id, {history: false});
      return;
    }
    if (!listView.hidden) void refreshCurrentList();
  }

  async function open(id, {history = true} = {}) {
    const requestVersion = ++state.detailRequestVersion;
    state.pendingOpenVersion = requestVersion;
    state.backlinks.clear();
    state.backlinkGeneration += 1;
    try {
      const value = await requestNotes({endpoint, operation: "detail", payload: {note_id: id}});
      if (requestVersion !== state.detailRequestVersion) return;
      if (history && state.current) {
        state.back.push(state.current.note.id);
        state.forward = [];
      }
      if (state.current?.note?.id !== value.note.id) { state.factDraft = null; state.contentEditing = null; }
      state.current = value;
      state.openTypeFilter = null;
      state.detailRefreshNeeded = false;
      state.editing = false;
      state.feedScroll = list.scrollTop;
      renderDetail();
    } catch {
      if (requestVersion !== state.detailRequestVersion) return;
      status.textContent = t("notes.openError");
    } finally {
      if (state.pendingOpenVersion === requestVersion) state.pendingOpenVersion = null;
    }
  }

  /** The compact composer under a note's header: local until Send, nothing at all on Cancel. */
  function noteFactComposer(note) {
    const form = document.createElement("form");
    form.className = "note-fact-composer";
    const field = document.createElement("textarea");
    field.rows = 2;
    field.value = state.factDraft.text;
    field.placeholder = t("noteFact.placeholder", {name: note.name});
    field.setAttribute("aria-label", t("noteFact.add", {name: note.name}));
    field.addEventListener("input", () => { if (state.factDraft) state.factDraft.text = field.value; });
    const actions = document.createElement("div");
    actions.className = "note-fact-actions";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "note-fact-cancel";
    cancel.textContent = t("noteFact.cancel");
    cancel.addEventListener("click", () => { state.factDraft = null; renderDetail(); });
    const send = document.createElement("button");
    send.type = "submit";
    send.className = "note-fact-send";
    send.textContent = t("noteFact.send");
    actions.append(cancel, send);
    form.append(field, actions);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const text = field.value.trim();
      if (!text) { field.focus(); return; }
      state.factDraft = null;
      // The chat opens a normal thread with this note as its explicit origin.
      document.dispatchEvent(new CustomEvent("odyssey:add-fact-from-note", {
        detail: {note: {note_id: note.id, name: note.name, type: note.type}, text},
      }));
      renderDetail();
    });
    field.addEventListener("keydown", (event) => {
      if (event.key === "Escape") { event.preventDefault(); cancel.click(); }
    });
    return form;
  }

  function showList() {
    state.detailRequestVersion += 1;
    state.editing = false;
    detail.hidden = true;
    listView.hidden = false;
    searchDock.hidden = false;
    list.scrollTop = state.feedScroll;
  }

  function renderDetail() {
    const value = state.current;
    if (!value) return;
    detail.hidden = false;
    listView.hidden = true;
    searchDock.hidden = true;
    const header = document.createElement("header");
    header.className = "note-view-header";
    const back = iconButton("chevron-left", t("notes.back"), () => {
      state.current = null;
      state.back = [];
      state.forward = [];
      if (state.refreshNeeded) {
        void refreshCurrentList();
        return;
      }
      showList();
      renderList();
      renderStatus();
    });
    // A Reminder note (Edgar, 24/12) keeps the structure of any note: type, properties, links
    // and backlinks. Its own controls (next alert, edit, cancel) come from the Reminders app,
    // which is the only writer; no generic property editor and no added facts.
    const appPanel = reminderPanel && value.managed_by === "reminders"
      ? reminderPanel({reminderId: value.note.id, controlsOnly: true}) : null;
    const appValue = value.managed_by === "reminders" ? reminderPropertyValue : null;
    const metadataForm = state.editing && value.mutation && !appPanel ? document.createElement("form") : null;
    if (metadataForm) metadataForm.className = "note-metadata-editor";
    const title = document.createElement("h2");
    title.append(typeBadge(value.note.type, state.capabilities.types.find(type => type.id === value.note.type)), metadataForm
      ? createMetadataField({id: "name", value: value.note.name})
      : document.createTextNode(value.note.name));
    const headerControls = document.createElement("div");
    headerControls.className = "note-edit-controls";
    const edit = iconButton(state.editing ? "check" : "edit", state.editing ? t("notes.finishEdit") : t("notes.edit"), () => {
      if (metadataForm) {
        void saveMetadata(value, metadataForm);
        return;
      }
      state.editing = !state.editing;
      state.metadataEditing = state.editing && Boolean(value.mutation);
      renderDetail();
    });
    edit.className = "note-edit-toggle";
    if (!metadataForm && !appPanel) {
      // «+»: add information about this note (Edgar, 22/12/2026). It only opens a local composer;
      // nothing is sent, and no thread exists, until Send.
      const add = iconButton("plus", t("noteFact.add", {name: value.note.name}), () => {
        state.factDraft = state.factDraft?.noteId === value.note.id ? null : {noteId: value.note.id, text: ""};
        renderDetail();
      });
      add.className = "note-add-fact-toggle";
      add.setAttribute("aria-expanded", String(state.factDraft?.noteId === value.note.id));
      headerControls.append(add);
      if (value.mutation) {
        // Quirón v1 (28/12/2026): add a card for a link, an image/SVG or code exactly as written.
        // #187: adding content (text, heading, image, link, code, visual) is the notebook's
        // insertion menu at the end of the Content tab; there is no second composer.
        const attach = iconButton("link", t("richAdd.open"), () => {
          state.noteTab = {id: value.note.id, tab: "content"};
          state.contentEditing = state.contentEditing?.id === value.note.id ? null : {id: value.note.id, start: "end"};
          renderDetail();
        });
        attach.className = "note-add-rich-toggle";
        attach.setAttribute("aria-expanded", String(state.contentEditing?.id === value.note.id));
        headerControls.append(attach);
      }
    }
    if (!appPanel) headerControls.append(edit);
    if (metadataForm) {
      headerControls.append(iconButton("close", t("notes.cancelProperties"), () => {
        state.editing = false;
        state.metadataEditing = false;
        renderDetail();
      }));
      const removeNote = iconButton("trash", t("notes.delete"), () => void deleteNote(value, removeNote));
      removeNote.className = "note-danger-button note-delete-button";
      headerControls.append(removeNote);
    }
    // Done checkbox for types whose schema declares open/done status values (status + completed_at).
    if (!metadataForm && value.mutation) {
      const completion = completionControl(value.note, value.mutation, () => void open(value.note.id, {history: false}));
      if (completion) title.prepend(completion);
    }
    header.append(back, title, headerControls);
    const controls = document.createElement("p");
    controls.className = "note-history";
    if (state.back.length || state.forward.length) {
      if (state.back.length) {
        controls.append(iconButton("chevron-left", t("notes.previous"), () => {
          const id = state.back.pop();
          if (id) {
            state.forward.push(value.note.id);
            void open(id, {history: false});
          }
        }));
      }
      if (state.forward.length) {
        controls.append(iconButton("chevron-right", t("notes.next"), () => {
          const id = state.forward.pop();
          if (id) {
            state.back.push(value.note.id);
            void open(id, {history: false});
          }
        }));
      }
    }
    const properties = document.createElement("dl");
    properties.className = "note-properties";
    const editableDefinitions = metadataForm ? (value.editable_properties ?? []) : [];
    // Facets: optional roles of the type. A property of an inactive facet keeps its stored value
    // but is not shown or edited until the facet is active again.
    const declaredFacets = state.capabilities.types?.find((item) => item.id === value.note.type)?.facets ?? [];
    const activeFacets = new Set(Array.isArray(value.note.properties.facets) ? value.note.properties.facets : []);
    const facetOf = (key) => (value.editable_properties ?? []).find((field) => field.id === key)?.facet;
    if (declaredFacets.length) properties.append(...facetRow(declaredFacets, activeFacets, Boolean(metadataForm), properties));
    const progressOf = value.note.progress ?? {};
    // A progress Core computes from other data has no editable value (manual progress has).
    const computedProgress = (key) => Boolean(progressOf[key]) && progressOf[key].mode !== "manual";
    const propertyKeys = (metadataForm
      ? [...new Set([...Object.keys(value.note.properties), ...editableDefinitions.map((field) => field.id)])].filter((key) => !computedProgress(key))
      : [...new Set([...Object.keys(value.note.properties), ...(value.editable_properties ?? []).filter((field) => field.derived).map((field) => field.id), ...Object.keys(progressOf)])]).filter((key) => key !== "facets" && (!facetOf(key) || metadataForm || activeFacets.has(facetOf(key))));
    const keptHidden = Object.keys(value.note.properties).filter((key) => facetOf(key) && !activeFacets.has(facetOf(key)));
    for (const key of propertyKeys) {
      const definition = (value.editable_properties ?? []).find((field) => field.id === key);
      const raw = value.note.properties[key];
      const rowStart = properties.children.length;
      if (metadataForm && definition) {
        property(properties, uiPropertyLabel(key), createMetadataField({
          ...definition, value: raw, present: key === "name" || Object.hasOwn(value.note.properties, key), noteId: value.note.id,
        }));
      } else if (progressOf[key]) {
        const label = propertyLabelOf(value.note.type, key);
        const meter = progressMeter(progressOf[key], {label});
        meter.dataset.propertyValue = "true";  // property() inserts it as a node, not as text
        property(properties, label, meter);
      } else if (definition && ["note", "array[note]"].includes(definition.value_type)) {
        if (!(Array.isArray(raw) ? raw.length : raw)) continue;
        const values = Array.isArray(raw) ? raw : raw == null ? [] : [raw];
        const rendered = document.createElement("span");
        rendered.dataset.propertyValue = "true";
        for (const id of values) {
          const option = definition.reference_options?.find((item) => item.id === id);
          const target = {id, name: option?.name ?? t("notes.unavailableTitle"), type: option?.type};
          rendered.append(createReferenceChip(target, () => { if (!option?.unavailable) void open(id); }, {className: "note-property-reference reference-chip", ariaLabel: target.name}));
        }
        property(properties, propertyLabelOf(value.note.type, key), rendered);
      } else if (definition?.derived) {
        property(properties, uiPropertyLabel(key), derivedPropertyValue(definition.derived, raw, open));
      } else {
        const shown = appValue?.(key, raw, value.note.properties);
        if (shown === "") continue;  // part of another row (e.g. recurrence details)
        property(properties, propertyLabelOf(value.note.type, key), shown ?? (definition?.format === "date-time" && typeof raw === "string" ? readableInstant(raw) : raw));
      }
      if (definition?.facet) {
        for (const row of Array.from(properties.children).slice(rowStart)) {
          row.dataset.facet = definition.facet;
          row.hidden = !activeFacets.has(definition.facet);
        }
      }
    }
    if (!metadataForm && keptHidden.length) {
      const kept = document.createElement("dd");
      kept.className = "note-facet-kept";
      kept.textContent = t("notes.facetKept", {count: keptHidden.length});
      properties.append(kept);
    }
    property(properties, t("notes.createdAt"), readableDate(value.note.created_at));
    property(properties, t("notes.updatedAt"), readableDate(value.note.updated_at));
    const tags = document.createElement("p");
    tags.className = "note-tags";
    tags.textContent = value.note.tags.map((tag) => `#${tag}`).join(" ");
    const referencedBy = document.createElement("section");
    referencedBy.className = "note-referenced-by";
    referencedBy.hidden = true;
    // Hierarchy (any property declared with constraints.hierarchy): derived on read, never stored.
    const ownHierarchyFields = hierarchyFieldsOf(value.note.type);
    const hierarchyPath = ownHierarchyFields.length || hierarchyTargetFields(value.note.type).length
      ? document.createElement("nav") : null;
    if (hierarchyPath) {
      hierarchyPath.className = "note-hierarchy-path";
      hierarchyPath.hidden = true;
      referencedBy.containsSlot = document.createElement("div");
      referencedBy.indirectSlot = document.createElement("div");
      referencedBy.append(referencedBy.containsSlot, referencedBy.indirectSlot);
    }
    const body = document.createElement("article");
    body.className = "note-body";
    const timeline = createFactTimeline(body, open);
    // #187 (Edgar, 31/12): real tabs in every note: Content, History and Relations. The header,
    // properties and tags above are common to the three and never repeated inside them.
    const contentPanel = document.createElement("div");
    contentPanel.className = "note-content-panel";
    const editingContent = Boolean(value.mutation && Array.isArray(value.editorial) && state.contentEditing?.id === value.note.id);
    renderBody(body, value.body_blocks, open, metadataForm && value.mutation
      ? (locator, control) => void deleteFact(value, locator, control)
      : null, timeline, value.mutation
      ? (locator, reference, control, factText) => void editFactReference(value, locator, reference, control, factText)
      : null, Boolean(metadataForm), !metadataForm && value.mutation
      ? (blockId, control) => void removeRichBlock(value, blockId, control)
      : null, editingContent, contentPanel);
    if (editingContent) {
      contentPanel.replaceChildren(notebookEditor({
        value, documentImpl: document, translate: t, icon: createIcon, start: state.contentEditing.start,
        historyStart: (block) => block.kind === "heading" && Boolean(captureDate(block.segments)),
        save: (items, editorStatus) => saveEditorial(value, items, editorStatus),
        upload: async (file) => (await requestNotes({endpoint, operation: "upload_note_asset", payload: await uploadPayload(file)})).asset,
        search: (query) => mentionCandidates(query, value.note.id),
        preview: async (url) => (await requestNotes({endpoint, operation: "link_preview", payload: {url}})),
        onCancel: () => { state.contentEditing = null; renderDetail(); },
        // «Crear con Iris»: the same thread a note's «+» opens, addressed to Iris (#187).
        onIris: (request) => {
          state.contentEditing = null;
          document.dispatchEvent(new CustomEvent("odyssey:add-fact-from-note", {
            detail: {note: {note_id: value.note.id, name: value.note.name, type: value.note.type}, text: request, addressed_agent: "iris"},
          }));
          renderDetail();
        },
      }));
    } else if (!contentPanel.children.length) {
      const empty = document.createElement("p");
      empty.className = "note-empty-body note-content-empty";
      empty.textContent = t("editorial.empty");
      contentPanel.append(empty);
    }
    if (!editingContent && value.mutation && Array.isArray(value.editorial)) {
      const write = document.createElement("button");
      write.type = "button";
      write.className = "note-content-edit";
      write.textContent = value.editorial.length ? t("editorial.edit") : t("editorial.write");
      write.addEventListener("click", () => {
        state.contentEditing = {id: value.note.id, start: value.editorial.length ? null : "empty"};
        renderDetail();
      });
      contentPanel.append(write);
    }
    const relationsPanel = document.createElement("div");
    relationsPanel.className = "note-relations-panel";
    const mentionedIn = document.createElement("section");
    mentionedIn.className = "note-mentioned-in";
    mentionedIn.hidden = true;
    const mentionedTitle = document.createElement("h3");
    mentionedTitle.className = "note-referenced-by-title";
    mentionedTitle.textContent = t("editorial.mentionedIn");
    const mentionedList = document.createElement("ul");
    mentionedList.className = "note-mentioned-list";
    mentionedIn.append(mentionedTitle, mentionedList);
    referencedBy.mentionedIn = {section: mentionedIn, list: mentionedList};
    const noRelations = document.createElement("p");
    noRelations.className = "note-empty-body note-relations-empty";
    noRelations.textContent = t("notes.relationsEmpty");
    relationsPanel.append(referencedBy, mentionedIn, noRelations);
    const hasFacts = value.body_blocks.some((block) => block.kind === "list_item" && block.fact_locator);
    const hasContent = Boolean(value.editorial?.length) || contentPanel.querySelector?.(".note-editorial");
    const chosen = state.noteTab?.id === value.note.id ? state.noteTab.tab : (hasContent || !hasFacts ? "content" : "history");
    const tabs = noteTabs([
      {id: "content", label: t("editorial.title"), panel: contentPanel},
      {id: "history", label: t("editorial.history"), panel: body},
      {id: "relations", label: t("notes.relations"), panel: relationsPanel},
    ], editingContent ? "content" : chosen, (tab) => { state.noteTab = {id: value.note.id, tab}; });
    if (metadataForm) {
      metadataForm.append(...[header, hierarchyPath, controls, properties, tags, tabs].filter(Boolean));
      detail.replaceChildren(metadataForm);
      metadataForm.addEventListener("submit", (event) => {
        event.preventDefault();
        void saveMetadata(value, metadataForm);
      });
    } else {
      const factComposer = state.factDraft?.noteId === value.note.id ? noteFactComposer(value.note) : null;
      detail.replaceChildren(...[header, factComposer, hierarchyPath, controls, properties, appPanel, tags, tabs].filter(Boolean));
      factComposer?.querySelector("textarea")?.focus();
    }
    const relationsLoaded = appendBacklinks(timeline, value.note.id, Boolean(metadataForm), referencedBy);
    const hierarchyLoaded = hierarchyPath ? appendHierarchy(hierarchyPath, referencedBy, value.note) : null;
    void Promise.allSettled([relationsLoaded, hierarchyLoaded]).then(() => {
      noRelations.hidden = !referencedBy.hidden || !mentionedIn.hidden
        || Boolean(referencedBy.containsSlot?.children?.length || referencedBy.indirectSlot?.children?.length);
      if (!body.children.length) {
        const empty = document.createElement("p");
        empty.className = "note-empty-body note-history-empty";
        empty.textContent = t("notes.historyEmpty");
        body.append(empty);
      }
    });
  }

  document.addEventListener("odyssey:interface-language-change", () => {
    if (createTypeButton) { createTypeButton.setAttribute("aria-label", forgeText("newType")); createTypeButton.title = forgeText("newType"); }
    if (schemaInfoButton) { schemaInfoButton.setAttribute("aria-label", t("schema.catalog")); schemaInfoButton.title = t("schema.catalog"); }
    updateControlAvailability();
    if (state.forgePage) drawForgePage(state.forgeSourceType);
    renderFilterFields();
    syncFilterForm();
    if (state.current) renderDetail();
    else {
      renderList();
      renderStatus();
    }
  });

  function mutationRequestId() {
    const bytes = new Uint8Array(16);
    if (!globalThis.crypto?.getRandomValues) throw new NotesRequestError(t("notes.requestIdError"));
    globalThis.crypto.getRandomValues(bytes);
    return `notes-${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
  }

  // «@» in the content: existing notes from the ordinary notes query (its permissions and
  // ranking), the type and creation date telling homonyms apart; never this note itself.
  async function mentionCandidates(query, selfId) {
    const result = await requestNotes({endpoint, operation: "query", payload: {
      mode: query ? "local" : "feed", query, filters: [], sort: "relevance", page_size: 8,
    }});
    const items = (result.items ?? []).filter((item) => item.id !== selfId);
    const names = new Map();
    for (const item of items) names.set(item.name.toLocaleLowerCase(), (names.get(item.name.toLocaleLowerCase()) ?? 0) + 1);
    return items.map((item) => ({
      id: item.id, name: item.name, type: item.type,
      typeLabel: typeLabel(item.type, state.capabilities.types?.find((type) => type.id === item.type)),
      detail: names.get(item.name.toLocaleLowerCase()) > 1 ? readableDate(item.created_at) : "",
    }));
  }

  async function saveEditorial(value, blocks, editorStatus) {
    try {
      await requestNotes({endpoint, operation: "edit_note_content", payload: {
        note_id: value.note.id, blocks, expected_revision: value.mutation.revision,
        expected_source_hash: value.mutation.source_hash, request_id: mutationRequestId(),
      }});
      state.contentEditing = null;
      invalidateNoteData();
      await open(value.note.id, {history: false});
      status.textContent = t("editorial.saved");
    } catch (error) {
      // Core's product code travels in `code` (REG-EDITORIAL-ERROR-CODE, mobile smoke 31/12).
      const reason = `${error?.code ?? ""} ${error?.message ?? ""}`;
      editorStatus.textContent = /EDITORIAL_UNCHANGED/.test(reason) ? t("editorial.unchanged")
        : /EDITORIAL_TEXT_INVALID/.test(reason) ? t("editorial.invalid")
        : /EDITORIAL_MENTION_UNAVAILABLE/.test(reason) ? t("editorial.mentionUnavailable")
        : /RICH_BLOCK_INVALID/.test(reason) ? t("richAdd.invalid") : mutationErrorMessage(error);
    }
  }

  async function removeRichBlock(value, blockId, control, confirmFirst = true) {
    if (confirmFirst && !confirmImpl(t("richAdd.confirmRemove"))) return;
    control.disabled = true;
    try {
      const current = state.current?.note.id === value.note.id ? state.current : value;
      await requestNotes({endpoint, operation: "remove_rich_block", payload: {
        note_id: value.note.id, block_id: blockId, expected_revision: current.mutation.revision,
        expected_source_hash: current.mutation.source_hash, request_id: mutationRequestId(),
      }});
      invalidateNoteData();
      await open(value.note.id, {history: false});
      status.textContent = t("richAdd.removed");
    } catch (error) {
      control.disabled = false;
      status.textContent = mutationErrorMessage(error);
    }
  }

  async function deleteFact(value, factLocator, control) {
    if (!confirmImpl(t("notes.confirmDeleteFact", {name: value.note.name}))) return;
    control.disabled = true;
    try {
      await requestNotes({endpoint, operation: "delete_fact", payload: {
        note_id: value.note.id, fact_locator: factLocator, expected_revision: value.mutation.revision,
        expected_source_hash: value.mutation.source_hash, request_id: mutationRequestId(),
      }});
      invalidateNoteData();
      await open(value.note.id, {history: false});
      status.textContent = t("notes.deletedFact");
    } catch (error) {
      control.disabled = false;
      status.textContent = mutationErrorMessage(error);
    }
  }

  function editFactReference(value, factLocator, reference, control, factText = "") {
    const viewedNoteId = state.current?.note.id;
    let viewVersion = state.detailRequestVersion;
    let editing = false;
    let draft = [];
    const stillViewing = () => state.current?.note.id === viewedNoteId &&
      state.detailRequestVersion === viewVersion && !detail.hidden;
    openFactReferenceEditor({endpoint, noteId: value.note.id, mutation: value.mutation,
      factLocator, reference, factText, control,
      beforeSave() {
        if (!stillViewing()) return false;
        editing = state.editing;
        draft = Array.from(detail.querySelectorAll("[data-metadata-field]"), field => ({
          key: field.dataset.metadataField, value: field.value, checked: field.checked,
        }));
        return true;
      },
      async onSaved() {
        const active = stillViewing();
        invalidateNoteData();
        document.dispatchEvent(new CustomEvent("odyssey:notes-mutated", {detail: {source: "notes"}}));
        if (!active) return;
        await open(viewedNoteId, {history: false});
        // This refresh is ours: a later undo of the same edit must still count as viewing the note.
        if (state.current?.note.id === viewedNoteId) viewVersion = state.detailRequestVersion;
        if (editing && state.current?.note.id === viewedNoteId) {
          state.editing = true;
          renderDetail();
          for (const field of detail.querySelectorAll("[data-metadata-field]")) {
            const saved = draft.find(item => item.key === field.dataset.metadataField);
            if (saved) { field.value = saved.value; field.checked = saved.checked; }
          }
        }
        status.textContent = t("references.saved");
      },
      onError(error) { status.textContent = mutationErrorMessage(error); },
    });
  }

  async function deleteNote(value, control) {
    if (!confirmImpl(t("notes.confirmDeleteNote", {name: value.note.name}))) return;
    control.disabled = true;
    try {
      await requestNotes({endpoint, operation: "delete_note", payload: {
        note_id: value.note.id, expected_revision: value.mutation.revision,
        expected_source_hash: value.mutation.source_hash, request_id: mutationRequestId(),
      }});
      invalidateNoteData();
      state.current = null;
      showList();
      await refreshCurrentList();
      status.textContent = t("notes.deletedNote");
    } catch (error) {
      control.disabled = false;
      status.textContent = mutationErrorMessage(error);
    }
  }

  function facetRow(declared, active, editable, container) {
    const term = document.createElement("dt");
    term.textContent = t("notes.facets");
    const description = document.createElement("dd");
    description.className = "note-facets";
    if (!editable) {
      description.textContent = declared.filter((facet) => active.has(facet.id)).map((facet) => localizedName(facet, facet.name)).join(", ") || t("notes.facetsNone");
      return [term, description];
    }
    const field = document.createElement("input");
    field.type = "hidden";
    field.dataset.metadataField = "facets";
    field.dataset.valueType = "array[string]";
    field.dataset.metadataPresent = String(active.size > 0);
    field.value = JSON.stringify(declared.map((facet) => facet.id).filter((id) => active.has(id)));
    field.dataset.metadataInitial = JSON.stringify(field.value);
    description.append(field);
    for (const facet of declared) {
      const label = document.createElement("label");
      label.className = "note-facet-toggle";
      label.title = facet.description;
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = active.has(facet.id);
      box.dataset.facetToggle = facet.id;
      box.addEventListener("change", () => {
        const chosen = Array.from(description.querySelectorAll("[data-facet-toggle]")).filter((item) => item.checked).map((item) => item.dataset.facetToggle);
        field.value = JSON.stringify(chosen);
        for (const row of container.querySelectorAll(`[data-facet="${facet.id}"]`)) row.hidden = !box.checked;
      });
      label.append(box, document.createTextNode(` ${localizedName(facet, facet.name)}`));
      description.append(label);
    }
    return [term, description];
  }

  async function saveMetadata(value, form) {
    const changes = {};
    const memberChanges = [];
    try {
      for (const field of form.querySelectorAll("[data-metadata-field]")) {
        const key = field.dataset.metadataField;
        const valueType = field.dataset.valueType;
        const present = field.dataset.metadataPresent === "true";
        const prior = key === "name" ? value.note.name : value.note.properties?.[key];
        const currentControlValue = field.type === "checkbox"
          ? field.checked
          : field.multiple
            ? Array.from(field.selectedOptions ?? field.children).filter(option => option.selected).map(option => option.value)
            : field.value;
        if (!present && JSON.stringify(currentControlValue) === field.dataset.metadataInitial) continue;
        let next;
        if (field.type === "checkbox") next = field.checked;
        else if (valueType === "note") next = field.value || (present ? null : undefined);
        else if (valueType === "array[note]") {
          const priorValue = value.note.properties?.[key];
          const priorMembers = Array.isArray(priorValue) ? priorValue : priorValue == null ? [] : [priorValue];
          const selectedMembers = Array.from(field.selectedOptions ?? field.children).filter(option => option.selected).map(option => option.value);
          for (const id of selectedMembers.filter(id => !priorMembers.includes(id))) memberChanges.push({field: key, op: "add_member", value: id});
          for (const id of priorMembers.filter(id => !selectedMembers.includes(id))) memberChanges.push({field: key, op: "remove_member", value: id});
          continue;
        }
        else if (valueType === "array[string]" || valueType === "object") {
          if (!present && field.value === "") continue;
          next = JSON.parse(field.value);
        }
        else if (valueType === "integer") {
          if (!present && field.value === "") continue;
          next = Number(field.value);
        }
        else if (field.dataset.enumField === "true") next = field.value || (present ? null : undefined);
        else next = field.value;
        if (next === undefined) continue;
        if (JSON.stringify(next) !== JSON.stringify(prior)) changes[key] = next;
      }
    } catch {
      status.textContent = t("notes.metadataValueInvalid");
      return;
    }
    if (!Object.keys(changes).length && !memberChanges.length) {
      state.editing = false;
      state.metadataEditing = false;
      renderDetail();
      return;
    }
    try {
      const payload = {
        note_id: value.note.id, changes,
        expected_revision: value.mutation.revision,
        expected_source_hash: value.mutation.source_hash,
        request_id: mutationRequestId(),
      };
      if (memberChanges.length) payload.member_changes = memberChanges;
      await requestNotes({endpoint, operation: "edit_metadata", payload});
      invalidateNoteData();
      if (Object.hasOwn(changes, "name")) document.dispatchEvent(new CustomEvent("odyssey:notes-mutated", {detail: {source: "notes", operation: "rename"}}));
      state.metadataEditing = false;
      await open(value.note.id, {history: false});
      status.textContent = t("notes.metadataSaved");
    } catch (error) {
      status.textContent = mutationErrorMessage(error);
    }
  }

  function createMetadataField(field) {
    let input;
    if (field.value_type === "note" || field.value_type === "array[note]") {
      input = document.createElement("select");
      input.multiple = field.value_type === "array[note]";
      if (field.value_type === "note" && !field.required) {
        const unset = document.createElement("option");
        unset.value = "";
        unset.textContent = "";
        input.append(unset);
      }
      const selected = new Set(Array.isArray(field.value) ? field.value : field.value ? [field.value] : []);
      // The detail only labels the current values; candidates are paged in on demand below.
      for (const optionData of field.reference_options ?? []) {
        const option = document.createElement("option");
        option.value = optionData.id;
        option.textContent = optionData.unavailable ? t("notes.unavailableTitle") : optionData.name;
        option.selected = selected.has(optionData.id);
        input.append(option);
      }
      if (!input.multiple) input.value = typeof field.value === "string" ? field.value : "";
    } else if (Array.isArray(field.enum) && field.enum.length) {
      input = document.createElement("select");
      if (!field.required) {
        const unset = document.createElement("option");
        unset.value = "";
        unset.textContent = "";
        input.append(unset);
      }
      for (const value of field.enum) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = value;
        input.append(option);
      }
      input.value = field.value ?? "";
      input.dataset.enumField = "true";
    } else if (field.value_type === "boolean") {
      input = document.createElement("input");
      input.type = "checkbox";
      input.checked = field.value;
    } else if (field.value_type === "array[string]" || field.value_type === "object") {
      input = document.createElement("textarea");
      input.rows = 1;
      input.value = field.value === undefined ? "" : JSON.stringify(field.value);
    } else {
      input = document.createElement("input");
      input.type = field.value_type === "date" ? "date" : field.value_type === "integer" ? "number" : "text";
      input.value = String(field.value ?? "");
    }
    input.dataset.metadataField = field.id;
    input.dataset.valueType = field.value_type ?? "string";
    input.dataset.metadataPresent = String(field.present === true);
    input.dataset.metadataInitial = JSON.stringify(input.type === "checkbox"
      ? input.checked
      : input.multiple
        ? Array.from(input.selectedOptions ?? input.children).filter(option => option.selected).map(option => option.value)
        : input.value);
    input.setAttribute("aria-label", field.id === "name" ? t("notes.metadataName") : uiPropertyLabel(field.id));
    if (field.value_type === "note" || field.value_type === "array[note]") return referencePicker(input, field);
    return input;
  }

  // A note-reference select with a search box. Candidates come from the ordinary paged notes
  // query filtered by the declared target types, so no payload carries every candidate note.
  function referencePicker(select, field) {
    const wrapper = document.createElement("span");
    wrapper.className = "note-reference-picker";
    wrapper.dataset.propertyValue = "true";
    const search = document.createElement("input");
    search.type = "search";
    search.className = "note-reference-search";
    search.placeholder = t("notes.referenceSearch");
    search.setAttribute("aria-label", t("notes.referenceSearch"));
    const hint = document.createElement("small");
    hint.className = "note-reference-hint";
    hint.hidden = true;
    const options = {excludeId: field.hierarchy ? field.noteId : null, hint};
    let timer = null;
    search.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => void loadReferenceOptions(select, field.target_types, {...options, query: search.value.trim()}), 250);
    });
    wrapper.append(search, select, hint);
    void loadReferenceOptions(select, field.target_types, options);
    return wrapper;
  }

  async function loadReferenceOptions(select, targetTypes, {query = "", excludeId = null, hint = null} = {}) {
    const generation = (select.referenceGeneration ?? 0) + 1;
    select.referenceGeneration = generation;
    const filters = Array.isArray(targetTypes) && targetTypes.length ? [{field: "type", op: "in", value: targetTypes}] : [];
    const items = [];
    let cursor = null;
    try {
      for (let page = 0; page < 5; page += 1) {
        const result = await requestNotes({endpoint, operation: "query", payload: {
          mode: query ? "local" : "feed", query, filters, sort: "relevance", page_size: 40, ...(cursor ? {cursor} : {}),
        }});
        if (select.referenceGeneration !== generation) return;
        items.push(...(result.items ?? []));
        cursor = result.next_cursor ?? null;
        if (!cursor) break;
      }
    } catch {
      if (select.referenceGeneration !== generation) return;
      if (hint) { hint.textContent = t("notes.referenceError"); hint.hidden = false; }
      return;
    }
    const current = Array.from(select.children);
    const selected = select.multiple
      ? new Set(current.filter((option) => option.selected).map((option) => option.value))
      : new Set(select.value ? [select.value] : []);
    const labels = new Map(current.map((option) => [option.value, option.textContent]));
    const blank = current.find((option) => option.value === "");
    const seen = new Set();
    const rows = [];
    for (const item of items) {
      if (item.id === excludeId || seen.has(item.id)) continue;
      seen.add(item.id);
      rows.push({id: item.id, name: item.name});
    }
    if (!query) rows.sort((a, b) => a.name.localeCompare(b.name));
    for (const id of selected) if (id && !seen.has(id)) rows.unshift({id, name: labels.get(id) ?? id});
    select.replaceChildren(...(blank ? [blank] : []), ...rows.map((row) => {
      const option = document.createElement("option");
      option.value = row.id;
      option.textContent = row.name;
      option.selected = selected.has(row.id);
      return option;
    }));
    if (!select.multiple) select.value = [...selected][0] ?? "";
    if (hint) {
      hint.hidden = !cursor && !(query && !rows.length);
      hint.textContent = cursor ? t("notes.referenceMore", {shown: seen.size}) : t("notes.referenceNone");
    }
  }

  function mutationErrorMessage(error) {
    if (error instanceof NotesRequestError && ["STALE_NOTE", "FACT_UNAVAILABLE", "NOTE_UNAVAILABLE"].includes(error.code)) return t("notes.staleMutation");
    return t("notes.mutationError");
  }

  async function appendBacklinks(timeline, id, editing = false, referencedBy = null) {
    const generation = state.backlinkGeneration;
    try {
      let value = state.backlinks.get(id);
      if (!value) {
        // Follow a bounded number of pages so a much-referenced note lists its origins instead of
        // silently stopping at the first page; any remainder is announced below.
        value = await requestNotes({endpoint, operation: "backlinks", payload: {note_id: id, page_size: 40}});
        for (let page = 1; value.next_cursor && page < 5; page += 1) {
          if (generation !== state.backlinkGeneration || state.current?.note?.id !== id) return;
          const next = await requestNotes({endpoint, operation: "backlinks", payload: {note_id: id, page_size: 40, cursor: value.next_cursor}});
          value = {...next, items: [...value.items, ...next.items]};
        }
        if (generation !== state.backlinkGeneration || state.current?.note?.id !== id) return;
        state.backlinks.set(id, value);
      }
      if (generation !== state.backlinkGeneration || state.current?.note?.id !== id) return;
      const referencedSources = new Set();
      for (const item of value.items) {
        appendPropertyReference(referencedBy, item, referencedSources);
        for (const snippet of item.snippets) {
          // A mention in another note's text (its content, not a fact) is a relation (#187).
          if (snippet.content === true && referencedBy?.mentionedIn) {
            const entry = document.createElement("li");
            entry.className = `note-mentioned-item type-${item.source.type}`;
            const origin = createReferenceChip(item.source, () => void open(item.source.id),
              {className: "note-fact-origin reference-chip", ariaLabel: t("notes.openOrigin", {name: item.source.name})});
            const quote = document.createElement("p");
            quote.className = "note-mentioned-text";
            appendBodySegments(quote, snippet.block.segments, open);
            entry.append(origin, quote);
            referencedBy.mentionedIn.list.append(entry);
            referencedBy.mentionedIn.section.hidden = false;
            continue;
          }
          const entry = document.createElement("li");
          entry.className = `note-fact-incoming type-${item.source.type}${item.source.identity_role === "self" ? " is-self" : ""}`;
          const content = document.createElement("span");
          content.className = "note-fact-content";
          const editReference = item.mutation && snippet.block.fact_locator
            ? (locator, reference, control, factText) => void editFactReference({note: item.source, mutation: item.mutation}, locator, reference, control, factText)
            : null;
          appendFactPresentation(content, snippet.block, {open, editReference, editing});
          const origin = createReferenceChip(
            {...item.source, name: t("notes.origin", {name: incomingSourceLabel(item.source)})},
            () => void open(item.source.id),
            {className: "note-fact-origin reference-chip", ariaLabel: t("notes.openOrigin", {name: item.source.name})},
          );
          entry.append(content, origin);
          timeline.ensure(snippet.heading, snippet.recorded_date).list.append(entry);
        }
        if (item.snippets_truncated) {
          const more = document.createElement("p");
          more.className = "note-fact-more";
          more.textContent = t("notes.mentions", {shown: item.snippets.length, total: item.occurrences});
          timeline.ensure(null).section.append(more);
        }
      }
      if (value.next_cursor) {
        const more = document.createElement("p");
        more.className = "note-fact-more";
        more.textContent = t("notes.moreSources", {shown: value.items.length, total: value.total});
        timeline.ensure(null).section.append(more);
      }
    } catch {
      if (generation !== state.backlinkGeneration || state.current?.note?.id !== id) return;
      const warning = document.createElement("p");
      warning.className = "note-fact-more";
      warning.textContent = t("notes.backlinksError");
      timeline.ensure(null).section.append(warning);
    }
  }

  // Notes that point to this one through a declared note property: one origin label per note,
  // with its property names, kept apart from the fact timeline and without copying content.
  function appendPropertyReference(section, item, seen) {
    const allFields = item.property_links ?? [];
    if (!section || !allFields.length || seen.has(item.source.id)) return;
    seen.add(item.source.id);
    // Direct children through a hierarchy property are listed under "Contains"; any other
    // reference from the same note stays under "Referenced by".
    const hierarchical = allFields.filter((field) => hierarchyFieldsOf(item.source.type).includes(field));
    if (hierarchical.length && section.containsSlot) appendContainedChild(section, item);
    const fields = section.containsSlot ? allFields.filter((field) => !hierarchical.includes(field)) : allFields;
    if (!fields.length) return;
    if (!section.referencedGroups) {
      const heading = document.createElement("h3");
      heading.className = "note-referenced-by-title";
      heading.textContent = t("notes.referencedBy");
      const groups = document.createElement("div");
      groups.className = "note-referenced-groups";
      section.append(heading, groups);
      section.referencedGroups = {element: groups, byType: new Map()};
    }
    const group = referencedGroup(section.referencedGroups, item.source.type);
    const entry = document.createElement("li");
    entry.className = `note-property-incoming type-${item.source.type}${item.source.identity_role === "self" ? " is-self" : ""}`;
    entry.dataset.sourceId = item.source.id;
    const origin = createReferenceChip(
      {...item.source, name: incomingSourceLabel(item.source)},
      () => void open(item.source.id),
      {className: "note-property-origin reference-chip", ariaLabel: t("notes.openOrigin", {name: item.source.name})},
    );
    appendProgress(origin, item.source);
    const via = document.createElement("span");
    via.className = "note-property-via";
    // An application-managed source type (not among the ordinary types) is already named by its
    // group; an ordinary one shows the declared property names that point here.
    const sourceType = state.capabilities.types?.find((type) => type.id === item.source.type);
    via.textContent = !sourceType || sourceType.managed_by
      ? "" : fields.map((field) => declaredPropertyName(item.source.type, field)).join(", ");
    entry.append(origin, via);
    group.list.append(entry);
    group.vias.push(via);
    group.count.textContent = String(group.vias.length);
    // The same relation for every note of the group is said once, in its header (Edgar, 25/12/2026).
    const shared = group.vias.every((candidate) => candidate.textContent === group.vias[0].textContent) ? group.vias[0].textContent : "";
    group.shared.textContent = shared ? `· ${shared}` : "";
    for (const candidate of group.vias) candidate.hidden = Boolean(shared) || !candidate.textContent;
    section.hidden = false;
  }

  // «Referenced by» grouped by the source note's type, in NoteSchema order, with the same header as
  // the Hades type groups. Groups start closed and open only through their own control; nothing
  // opens on scroll (Edgar, 25/12/2026).
  function referencedGroup(groups, typeId) {
    const existing = groups.byType.get(typeId);
    if (existing) return existing;
    const type = state.capabilities.types?.find((candidate) => candidate.id === typeId) ?? {id: typeId};
    const element = document.createElement("section");
    element.className = `notes-type-group note-referenced-group type-${typeId}`;
    element.dataset.type = typeId;
    const header = document.createElement("header");
    header.className = "notes-type-group-header";
    const list = document.createElement("ul");
    list.className = "note-referenced-by-list notes-type-group-body";
    list.hidden = true;
    const name = document.createElement("span");
    name.className = "notes-type-name";
    name.textContent = localizedName(type, typeLabel(typeId));
    const count = document.createElement("span");
    count.className = "notes-type-count";
    const shared = document.createElement("span");
    shared.className = "note-referenced-shared";
    const rule = document.createElement("span");
    rule.className = "notes-type-rule";
    const arrow = button("", () => toggle());
    const toggleButton = button("", () => toggle());
    function toggle() {
      list.hidden = !list.hidden;
      for (const control of [toggleButton, arrow]) control.setAttribute("aria-expanded", String(!list.hidden));
    }
    toggleButton.className = "notes-type-toggle";
    toggleButton.setAttribute("aria-expanded", "false");
    toggleButton.append(typeBadge(typeId, type), name, count, shared, rule);
    arrow.className = "notes-type-chevron";
    arrow.setAttribute("aria-label", name.textContent);
    arrow.setAttribute("aria-expanded", "false");
    arrow.append(createIcon("chevron-down"));
    header.append(toggleButton, arrow);
    element.append(header, list);
    const order = (state.capabilities.types ?? []).map((candidate) => candidate.id);
    const rank = (id) => (order.includes(id) ? order.indexOf(id) : order.length);
    const next = [...groups.byType.values()].filter((other) => rank(other.typeId) > rank(typeId))
      .sort((a, b) => rank(a.typeId) - rank(b.typeId))[0];
    if (next) groups.element.insertBefore(element, next.element); else groups.element.append(element);
    const value = {typeId, element, list, count, shared, vias: []};
    groups.byType.set(typeId, value);
    return value;
  }

  // A text property the NoteSchema derives from the hierarchy (constraints.from_hierarchy): when
// the chain gives it, show the level as a navigable link instead of repeating the text; a stored
// text that disagrees stays visible next to what the chain says. Derived on read, never saved.
function derivedPropertyValue(derived, raw, open) {
  const rendered = document.createElement("span");
  rendered.dataset.propertyValue = "true";
  rendered.className = "note-property-derived";
  const chip = () => createReferenceChip(derived, () => void open(derived.id), {className: "note-property-reference reference-chip", ariaLabel: derived.name});
  if (derived.matches_stored === false) {
    const stored = document.createElement("span");
    stored.textContent = String(raw);
    const hint = document.createElement("small");
    hint.className = "note-property-derived-hint";
    hint.textContent = t("notes.derived.differs");
    rendered.append(stored, hint, chip());
    return rendered;
  }
  rendered.append(chip());
  if (derived.matches_stored === null) {
    const hint = document.createElement("small");
    hint.className = "note-property-derived-hint";
    hint.textContent = t("notes.derived.fromHierarchy");
    rendered.append(hint);
  }
  return rendered;
}
function hierarchyFieldsOf(typeId) {
    const type = state.capabilities?.types?.find((item) => item.id === typeId);
    return (type?.properties ?? []).filter((field) => field.constraints?.hierarchy === true &&
      ["note", "array[note]"].includes(field.value_type)).map((field) => field.id);
  }

  // Types whose notes can be contained by a note of this type (e.g. a location contains
  // locations; a task contains subtasks), read from target_types of hierarchy properties.
  function hierarchyTargetFields(typeId) {
    return (state.capabilities?.types ?? []).flatMap((type) => (type.properties ?? [])
      .filter((field) => field.constraints?.hierarchy === true &&
        (!Array.isArray(field.constraints?.target_types) || field.constraints.target_types.includes(typeId)))
      .map((field) => field.id));
  }

  function hierarchyChip(note, className) {
    return createReferenceChip({...note, name: incomingSourceLabel(note)}, () => void open(note.id),
      {className: `${className} reference-chip`, ariaLabel: t("notes.openOrigin", {name: note.name})});
  }

  function appendContainedChild(section, item) {
    let list = section.containsList;
    if (!list) {
      const heading = document.createElement("h3");
      heading.className = "note-referenced-by-title note-contains-title";
      heading.textContent = t("notes.hierarchy.contains");
      list = document.createElement("ul");
      list.className = "note-referenced-by-list note-contains-list";
      section.containsSlot.append(heading, list);
      section.containsList = list;
    }
    const entry = document.createElement("li");
    entry.className = `note-property-incoming note-contained type-${item.source.type}`;
    entry.dataset.sourceId = item.source.id;
    const control = item.mutation ? completionControl(item.source, item.mutation, () => {
      const current = state.current?.note?.id;
      if (current) void open(current, {history: false});
    }) : null;
    if (control) entry.append(control);
    entry.append(hierarchyChip(item.source, "note-contained-origin"));
    list.append(entry);
    updateContainsProgress(section);
    section.hidden = false;
  }

  // «2/5» next to «Contains»: Core's count (property_progress.contained) of done over
  // done-or-open direct children, shown with the one progress component. Nothing is marked on
  // the parent automatically when its children are done.
  function updateContainsProgress(section) {
    const heading = section.containsSlot?.querySelector?.(".note-contains-title");
    if (!heading) return;
    const progress = state.current?.contains_progress;
    if (progress?.state !== "ok" || heading.querySelector?.(".note-contains-progress")) return;
    const {done = 0, counted = 0} = progress.basis ?? {};
    const badge = document.createElement("span");
    badge.className = "note-contains-progress";
    badge.textContent = " · ";
    badge.append(progressMeter(progress, {compact: true, fraction: true,
      ariaLabel: languageText({es:`${done} de ${counted} completadas`,ca:`${done} de ${counted} completades`,fr:`${done} sur ${counted} terminées`,en:`${done} of ${counted} done`})}));
    heading.append(badge);
  }

  function completionOfType(typeId) {
    return state.capabilities?.types?.find((type) => type.id === typeId)?.completion ?? null;
  }

  /**
   * A checkbox that marks a note done or reopens it through the existing revision-guarded
   * metadata edit: done sets the schema's done status and completed_at; reopening sets the first
   * open status and clears completed_at. A status that is neither open nor done (e.g. cancelled)
   * is shown but not toggled.
   */
  function completionControl(note, mutation, after) {
    const completion = completionOfType(note.type);
    if (!completion) return null;
    const value = note.properties?.[completion.status];
    const done = value === completion.done;
    const box = document.createElement("input");
    box.type = "checkbox";
    box.className = "note-completion";
    box.checked = done;
    box.disabled = !done && !completion.open.includes(value);
    const label = done
      ? languageText({es:`Reabrir ${note.name}`,ca:`Reobre ${note.name}`,fr:`Rouvrir ${note.name}`,en:`Reopen ${note.name}`})
      : languageText({es:`Completar ${note.name}`,ca:`Completa ${note.name}`,fr:`Terminer ${note.name}`,en:`Complete ${note.name}`});
    box.setAttribute("aria-label", label);
    box.title = label;
    box.addEventListener("click", (event) => event.stopPropagation?.());
    box.addEventListener("change", async () => {
      box.disabled = true;
      const changes = box.checked
        ? {[completion.status]: completion.done, ...(completion.completed_at ? {[completion.completed_at]: localInstant()} : {})}
        : {[completion.status]: completion.reopen,
          ...(completion.completed_at && note.properties?.[completion.completed_at] != null ? {[completion.completed_at]: null} : {})};
      try {
        const bytes = new Uint8Array(16);
        globalThis.crypto.getRandomValues(bytes);
        await requestNotes({endpoint, operation: "edit_metadata", payload: {
          note_id: note.id, changes, expected_revision: mutation.revision, expected_source_hash: mutation.source_hash,
          request_id: `notes-${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`,
        }});
        invalidateNoteData();
        document.dispatchEvent(new CustomEvent("odyssey:notes-mutated", {detail: {source: "notes", operation: "completion"}}));
        after?.();
      } catch (error) {
        box.checked = !box.checked;
        box.disabled = false;
        status.textContent = error instanceof NotesRequestError ? mutationErrorMessage(error) : t("notes.mutationError");
      }
    });
    return box;
  }

  async function requestHierarchy(id, direction, cursor = null) {
    return requestNotes({endpoint, operation: "hierarchy", payload: {note_id: id, direction, page_size: 40, ...(cursor ? {cursor} : {})}});
  }

  // Ancestors as a navigable path above the properties (root first); indirect descendants
  // (depth >= 2) in a collapsed block, loaded page by page. Direct children come from the
  // property backlinks above, so nothing is listed twice.
  async function appendHierarchy(path, section, note) {
    const generation = state.backlinkGeneration;
    const current = () => generation === state.backlinkGeneration && state.current?.note?.id === note.id;
    try {
      const [up, down] = await Promise.all([
        hierarchyFieldsOf(note.type).length ? requestHierarchy(note.id, "ancestors") : null,
        hierarchyTargetFields(note.type).length ? requestHierarchy(note.id, "descendants") : null,
      ]);
      if (!current()) return;
      if (up?.items.length) renderAncestorPath(path, note, up);
      const indirect = down ? down.total - (down.depth_counts["1"] ?? 0) : 0;
      if (down && indirect > 0) renderIndirectDescendants(section, note, down, indirect);
    } catch {
      if (!current()) return;
      const warning = document.createElement("p");
      warning.className = "note-fact-more";
      warning.textContent = t("notes.hierarchy.error");
      section.indirectSlot?.append(warning);
      section.hidden = false;
    }
  }

  function renderAncestorPath(path, note, page) {
    path.setAttribute("aria-label", t("notes.hierarchy.path", {name: note.name}));
    const fields = [...new Set(page.items.map((item) => item.field))];
    path.title = t("notes.hierarchy.derived", {property: fields.map((field) => declaredPropertyName(note.type, field)).join(", ")});
    const list = document.createElement("ol");
    list.className = "note-hierarchy-list";
    const byDepth = new Map();
    for (const item of page.items) byDepth.set(item.depth, [...(byDepth.get(item.depth) ?? []), item.note]);
    for (const depth of [...byDepth.keys()].sort((a, b) => b - a)) {
      const step = document.createElement("li");
      step.className = "note-hierarchy-step";
      step.dataset.depth = String(depth);
      byDepth.get(depth).forEach((ancestor, index) => {
        if (index) step.append(" / ");
        step.append(hierarchyChip(ancestor, "note-hierarchy-ancestor"));
      });
      list.append(step);
    }
    const self = document.createElement("li");
    self.className = "note-hierarchy-step is-current";
    self.setAttribute("aria-current", "page");
    self.textContent = note.name;
    list.append(self);
    if (page.cycle_detected) {
      const warning = document.createElement("p");
      warning.className = "note-hierarchy-warning";
      warning.textContent = t("notes.hierarchy.cycle");
      path.append(list, warning);
    } else path.append(list);
    path.hidden = false;
  }

  function renderIndirectDescendants(section, note, firstPage, indirect) {
    const block = document.createElement("details");
    block.className = "note-hierarchy-indirect";
    const summary = document.createElement("summary");
    summary.className = "note-referenced-by-title";
    summary.textContent = `${t("notes.hierarchy.indirect")} · ${indirect}`;
    const levels = document.createElement("div");
    levels.className = "note-hierarchy-levels";
    block.append(summary, levels);
    let page = firstPage;
    const more = document.createElement("button");
    more.type = "button";
    more.className = "note-hierarchy-more";
    more.textContent = t("notes.hierarchy.more");
    const draw = (items) => {
      for (const item of items) {
        if (item.depth < 2) continue;
        let level = Array.from(levels.children).find((child) => child.dataset.depth === String(item.depth));
        if (!level) {
          level = document.createElement("section");
          level.className = "note-hierarchy-level";
          level.dataset.depth = String(item.depth);
          const title = document.createElement("h4");
          title.textContent = `${t("notes.hierarchy.level", {depth: item.depth})} · ${page.depth_counts[String(item.depth)] ?? ""}`;
          const list = document.createElement("ul");
          list.className = "note-referenced-by-list";
          level.append(title, list);
          level.list = list;
          levels.append(level);
        }
        const entry = document.createElement("li");
        entry.className = `note-property-incoming type-${item.note.type}`;
        entry.dataset.sourceId = item.note.id;
        entry.append(hierarchyChip(item.note, "note-descendant-origin"));
        level.list.append(entry);
      }
      more.hidden = !page.next_cursor;
    };
    more.addEventListener("click", async () => {
      if (!page.next_cursor) return;
      more.disabled = true;
      try {
        page = await requestHierarchy(note.id, "descendants", page.next_cursor);
        draw(page.items);
      } catch {
        more.textContent = t("notes.hierarchy.error");
      } finally {
        more.disabled = false;
      }
    });
    draw(page.items);
    block.append(more);
    section.indirectSlot.append(block);
    section.hidden = false;
  }

  function openFilterSheet() {
    if (!filterSheet || !filterForm || !filterFields) return;
    syncFilterForm();
    filterSheet.showModal();
  }

  function syncFilterForm() {
    if (!filterForm || !filterFields) return;
    filterForm.reset();
    const type = state.filters.find(filter => filter.field === "type" && filter.op === "eq");
    const tags = state.filters.filter(filter => filter.field === "tags" && filter.op === "contains");
    setFormValue("filter-type", type?.value ?? "", filterFields);
    setFormValue("filter-tags", tags.map(filter => filter.value).join(", "), filterFields);
    syncRange("created_at", "filter-created", filterFields, state.filters);
    syncRange("updated_at", "filter-updated", filterFields, state.filters);
  }

  function syncRange(field, prefix, root, filters) {
    const lower = filters.find(filter => filter.field === field && filter.op === "gte");
    const upper = filters.find(filter => filter.field === field && ["lt", "lte"].includes(filter.op));
    const dateTime = fieldFormat(field) === "date-time";
    setFormValue(`${prefix}-from`, displayRangeValue(lower?.value, dateTime), root);
    setFormValue(`${prefix}-to`, upper?.op === "lt" && !dateTime ? previousDatePart(upper?.value) : displayRangeValue(upper?.value, dateTime), root);
  }

  function renderFilterFields() {
    filterFields.replaceChildren(
      selectField("filter-type", t("notes.filterNoteType"), state.capabilities.types.map(type => ({...type, name: localizedName(type, typeLabel(type.id))}))),
      textField("filter-tags", t("notes.filterTags"), t("notes.tagHint")),
      rangeField("filter-created", lifecycleLabel("created_at"), "created_at", fieldFormat("created_at") === "date-time" ? "datetime-local" : "date"),
      rangeField("filter-updated", lifecycleLabel("updated_at"), "updated_at", fieldFormat("updated_at") === "date-time" ? "datetime-local" : "date"),
    );
  }

  function renderTypeSpecificFields(noteType, container) {
    const fields = state.capabilities.fields.filter(field => !GENERAL_FIELDS.has(field.id) && field.applies_to.includes(noteType));
    const rendered = [];
    for (const field of fields) {
      if (field.value_type === "date" || field.format === "date-time") {
        container.append(rangeField(`filter-${field.id}`, filterLabel(field.id), field.id,
          field.format === "date-time" ? "datetime-local" : "date"));
      } else if (field.value_type === "integer") {
        container.append(numberRangeField(`filter-${field.id}`, filterLabel(field.id), field.id));
      } else if (field.value_type === "array[string]" && field.operators.includes("contains")) {
        container.append(textField(`filter-${field.id}`, filterLabel(field.id), t("notes.valuesHint"), field.id));
      } else if (field.value_type === "note" && field.operators.includes("eq")) {
        const wrapper = selectField(`filter-${field.id}`, filterLabel(field.id), []);
        container.append(wrapper);
        void loadReferenceOptions(wrapper.querySelector(`#filter-${field.id}`), field.target_types);
        if (field.operators.includes("within")) container.append(checkboxField(`filter-${field.id}-within`, t("notes.filter.within")));
      } else if (field.value_type === "array[note]" && field.operators.includes("contains")) {
        const wrapper = selectField(`filter-${field.id}`, filterLabel(field.id), [], {multiple: true});
        container.append(wrapper);
        void loadReferenceOptions(wrapper.querySelector(`#filter-${field.id}`), field.target_types);
      } else if (field.value_type === "string" && field.operators.includes("eq")) {
        container.append(field.enum?.length
          ? selectField(`filter-${field.id}`, filterLabel(field.id), (field.enum_by_type?.[noteType] ?? field.enum).map(value => ({id: value, name: value})))
          : textField(`filter-${field.id}`, filterLabel(field.id), t("notes.exactHint"), field.id));
      } else continue;
      rendered.push(field);
    }
    if (!rendered.length) {
      const message = document.createElement("p");
      message.className = "notes-type-specific-empty";
      message.textContent = t("notes.noTypeProperties");
      container.append(message);
    }
    return rendered;
  }

  function syncTypeSpecificFields(noteType, root, filters, fields) {
    for (const field of fields) {
      const prefix = `filter-${field.id}`;
      if (field.value_type === "date" || field.format === "date-time") {
        syncRange(field.id, prefix, root, filters);
      } else if (field.value_type === "integer") {
        setFormValue(`${prefix}-from`, filters.find(f => f.field === field.id && f.op === "gte")?.value ?? "", root);
        setFormValue(`${prefix}-to`, filters.find(f => f.field === field.id && f.op === "lte")?.value ?? "", root);
      } else if (field.value_type === "array[string]") {
        setFormValue(prefix, filters.filter(f => f.field === field.id && f.op === "contains").map(f => f.value).join(", "), root);
      } else if (field.value_type === "array[note]" || field.value_type === "note") {
        // Candidates arrive asynchronously; keep the active values selectable until they do.
        const selected = new Set(filters.filter(f => f.field === field.id && (f.op === (field.value_type === "note" ? "eq" : "contains") || f.op === "within")).map(f => String(f.value)));
        const within = root.querySelector(`#${prefix}-within`);
        if (within) within.checked = filters.some(f => f.field === field.id && f.op === "within");
        const select = root.querySelector(`#${prefix}`);
        for (const id of selected) {
          if (select && !Array.from(select.children).some((option) => option.value === id)) {
            const option = document.createElement("option");
            option.value = id;
            option.textContent = id;
            select.append(option);
          }
        }
        if (select && !select.multiple) select.value = [...selected][0] ?? "";
        else for (const option of select?.children ?? []) option.selected = selected.has(option.value);
      } else {
        const value = filters.find(f => f.field === field.id && f.op === "eq")?.value;
        setFormValue(prefix, value === undefined ? "" : String(value), root);
      }
    }
  }

  function readSpecificFilters(fields, root) {
    const next = [];
    for (const field of fields) {
      const prefix = `filter-${field.id}`;
      if (field.value_type === "date" || field.format === "date-time") {
        appendDateRange(next, field.id, prefix, root);
      } else if (field.value_type === "integer") {
        appendNumberRange(next, field.id, prefix, root);
      } else if (field.value_type === "array[string]") {
        for (const value of splitValues(formValue(prefix, root))) next.push({field: field.id, op: "contains", value});
      } else if (field.value_type === "array[note]") {
        for (const option of root.querySelector(`#${prefix}`)?.children ?? []) {
          if (option.selected) next.push({field: field.id, op: "contains", value: option.value});
        }
      } else {
        const value = formValue(prefix, root);
        const within = field.value_type === "note" && root.querySelector(`#${prefix}-within`)?.checked;
        if (value) next.push({field: field.id, op: within ? "within" : "eq", value});
      }
    }
    return next;
  }

  function applyFilters() {
    const next = [];
    const type = formValue("filter-type", filterFields);
    if (type) next.push({field: "type", op: "eq", value: type});
    for (const tag of splitValues(formValue("filter-tags", filterFields))) next.push({field: "tags", op: "contains", value: tag});
    appendDateRange(next, "created_at", "filter-created", filterFields);
    appendDateRange(next, "updated_at", "filter-updated", filterFields);
    state.filters = next;
    state.openTypeFilter = null;
    filterSheet?.close();
    void refreshCurrentList();
  }

  function appendDateRange(target, field, prefix, root) {
    const from = formValue(`${prefix}-from`, root);
    const to = formValue(`${prefix}-to`, root);
    const dateTime = fieldFormat(field) === "date-time";
    if (from) target.push({field, op: "gte", value: dateTime ? timezoneAwareDateTime(from) : from});
    if (to) target.push({field, op: dateTime ? "lte" : "lt", value: dateTime ? timezoneAwareDateTime(to) : nextDate(to)});
  }

  function appendNumberRange(target, field, prefix, root) {
    const from = formValue(`${prefix}-from`, root);
    const to = formValue(`${prefix}-to`, root);
    if (from !== "") target.push({field, op: "gte", value: Number(from)});
    if (to !== "") target.push({field, op: "lte", value: Number(to)});
  }

  function searchLocal() {
    state.query = search.value;
    state.current = null;
    state.historical = false;
    state.snapshot = null;
    showList();
    void load({reset: true, mode: state.query.trim() ? "local" : "feed"});
  }

  search.addEventListener("input", searchLocal);
  searchForm?.addEventListener("submit", (event) => {
    event.preventDefault();
    searchLocal();
  });
  sort.addEventListener("change", () => {
    state.sort = sort.value;
    void refreshCurrentList();
  });
  filterButton?.addEventListener("click", openFilterSheet);
  document.querySelector("#notes-filter-close")?.addEventListener("click", () => filterSheet?.close());
  document.querySelector("#notes-filter-clear")?.addEventListener("click", () => {
    state.filters = [];
    filterForm?.reset();
    filterSheet?.close();
    void refreshCurrentList();
  });
  filterForm?.addEventListener("submit", (event) => {
    event.preventDefault();
    applyFilters();
  });
  document.addEventListener("odyssey:open-note-snapshot", (event) => {
    const snapshot = event.detail;
    if (!snapshot || !Array.isArray(snapshot.note_ids)) return;
    const isAffected = snapshot.kind === "affected_notes";
    state.query = isAffected ? "" : snapshot.query;
    state.filters = isAffected ? [] : snapshot.filters;
    state.typeFilters.clear();
    state.openTypeFilter = null;
    state.sort = isAffected ? "relevance" : snapshot.sort;
    state.historical = true;
    state.snapshot = snapshot;
    state.current = null;
    showList();
    sort.value = state.sort;
    search.value = state.query;
    void load({reset: true, mode: "snapshot", snapshotIds: snapshot.note_ids});
  });
  document.addEventListener("odyssey:open-note", (event) => {
    const noteId = event.detail?.note_id;
    if (typeof noteId === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(noteId)) {
      void open(noteId);
    }
  });
  // Scrolling pages only the flat lists (a snapshot or historical view). The grouped catalogue keeps
  // a stable height: each type shows more notes only through its own arrow (loadGroup), never all
  // groups at once because the list reached its end (Edgar, 25/12/2026).
  list.addEventListener("scroll", () => {
    if (state.mode !== "snapshot" && !state.historical) return;
    if (list.scrollTop + list.clientHeight >= list.scrollHeight - 80) void load();
  });
  void (async () => {
    await loadCapabilities();
    renderFilterFields();
    await load({reset: true});
  })();
  return {
    state,
    refresh: () => refreshCurrentList(),
    markStale: invalidateNoteData,
    refreshIfStale,
    async showForge() {
      if (!state.capabilities.types.length) {
        openDefinition();
        await loadCapabilities();
      }
      openDefinition(state.capabilities.types.find(row => row.id === forgeSelectedType) || null);
    },
    async openForgeFromGuide(scope) {
      await loadCapabilities();
      const typeId = scope && typeof scope.type_id === "string" ? scope.type_id : null;
      const type = typeId ? state.capabilities.types.find(row => row.id === typeId && !row.managed_by) : null;
      const property = scope?.kind === "edit_property"
        ? type?.properties?.find(row => row.id === scope.property_id) : null;
      const valid = scope?.kind === "create_type" && Object.keys(scope).length === 1
        || ["edit_type", "create_property"].includes(scope?.kind) && type && Object.keys(scope).length === 2
        || scope?.kind === "edit_property" && type && property && Object.keys(scope).length === 3;
      if (!valid) {
        openDefinition();
        return;
      }
      await startForge(scope, typeId, true);
    },
  };
}

function noteRow(note, action, definition = null) {
  const row = createReferenceChip(note, action, {
    tagName: "button",
    className: "note-row note-chip reference-chip",
    ariaLabel: `${typeLabel(note.type, definition)} · ${note.name}`,
  });
  appendProgress(row, note, globalThis.document, definition);
  return row;
}
// The one progress component (constraints.progress, docs/architecture/property-progress.md):
// Core computes the value on read; this only shows it, in cards, rows, references and spaces.
export function progressMeter(progress, {documentImpl = globalThis.document, label = "", compact = false, fraction = false, ariaLabel = ""} = {}) {
  const meter = documentImpl.createElement("span");
  const state = ["ok", "cycle", "unknown"].includes(progress?.state) ? progress.state : "not_computable";
  const ok = state === "ok" && Number.isFinite(progress.value);
  meter.className = `progress-meter is-${ok ? "ok" : state}${compact ? " is-compact" : ""}`;
  const basis = progress?.basis ?? {};
  const detail = !ok ? t(state === "cycle" ? "notes.progress.cycle" : state === "unknown" ? "notes.progress.unknown" : "notes.progress.notComputable")
    : progress.mode === "ratio" ? t("notes.progress.ratio", {current: basis.current, total: basis.total})
    : progress.mode === "relations" ? t("notes.progress.relations", {counted: basis.counted}) : "";
  const text = documentImpl.createElement("span");
  text.className = "progress-meter-text";
  if (ok) {
    meter.setAttribute("role", "meter");
    meter.setAttribute("aria-valuemin", "0");
    meter.setAttribute("aria-valuemax", "100");
    meter.setAttribute("aria-valuenow", String(progress.value));
    const track = documentImpl.createElement("span");
    track.className = "progress-meter-track";
    const fill = documentImpl.createElement("span");
    fill.className = "progress-meter-fill";
    // CSSOM width (allowed by the CSP, unlike a style attribute).
    (fill.style ??= {}).width = `${Math.max(0, Math.min(100, progress.value))}%`;
    track.append(fill);
    // fraction: «done/counted» (the «Contains» counter) instead of the percentage.
    text.textContent = fraction ? `${basis.done ?? 0}/${basis.counted ?? 0}`
      : `${progress.value}%${detail && !compact ? ` · ${detail}` : ""}`;
    meter.append(track, text);
  } else {
    text.textContent = detail;
    meter.append(text);
  }
  const spoken = ok ? `${progress.value}%${detail ? ` · ${detail}` : ""}` : detail;
  const named = ariaLabel || (label ? `${label}: ${spoken}` : spoken);
  meter.setAttribute("aria-label", named);
  // Compact rows show the bare number: the tooltip names the property and its basis.
  if (label || compact) meter.title = compact ? named : label;
  return meter;
}
function appendProgress(parent, note, documentImpl = globalThis.document, definition = null) {
  // Compact rows show only computed values, named in the tooltip; the card explains the rest.
  const language = documentImpl?.documentElement?.lang || "en";
  for (const [key, progress] of Object.entries(note?.progress ?? {})) {
    if (progress?.state !== "ok") continue;
    const declared = definition?.properties?.find?.((field) => field?.id === key);
    const label = declared?.presentation?.names?.[language] || uiPropertyLabel(key);
    parent.append(progressMeter(progress, {documentImpl, compact: true, label}));
  }
}
function unavailableRow(id) {
  const row = document.createElement("div");
  row.className = "note-row note-unavailable";
  const title = document.createElement("strong");
  title.textContent = t("notes.unavailableTitle");
  const meta = document.createElement("span");
  meta.textContent = t("notes.historical");
  row.append(title, meta);
  row.dataset.noteId = id;
  return row;
}
function captureDate(segments) {
  if (!Array.isArray(segments)) return null;
  const raw = segments.map((segment) => segment.text).join("");
  const match = /^Added (\d{2})-(\d{2})-(\d{4})$/.exec(raw);
  if (!match) return null;
  const value = `${match[3]}-${match[2]}-${match[1]}`;
  const date = new Date(`${value}T12:00:00Z`);
  return Number.isNaN(date.valueOf()) || date.toISOString().slice(0, 10) !== value ? null : value;
}

function incomingSourceLabel(source) {
  const match = source.type === "calendar_day" && /^(?:date:)?(\d{4})-(\d{2})-(\d{2})$/.exec(source.name);
  if (!match) return source.name;
  const date = new Date(`${match[1]}-${match[2]}-${match[3]}T12:00:00Z`);
  return Number.isNaN(date.valueOf()) ? source.name
    : `${t("notes.day")} ${new Intl.DateTimeFormat(document.documentElement?.lang || "es", {day: "numeric", month: "short", timeZone: "UTC"}).format(date)}`;
}

function createFactTimeline(parent, open) {
  const groups = new Map();
  const root = document.createElement("section");
  root.className = "note-timeline";
  root.setAttribute("aria-label", t("editorial.history"));
  const title = document.createElement("h3");
  title.className = "note-history-title";
  title.textContent = t("editorial.history");
  return {
    ensure(segments, recordedDate = null) {
      parent.querySelector(".note-empty-body")?.remove();
      if (!root.parentNode) parent.append(root);
      const date = captureDate(segments) ?? (typeof recordedDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(recordedDate) ? recordedDate : null);
      const key = date ?? "undated";
      if (groups.has(key)) return groups.get(key);
      const section = document.createElement("section");
      section.className = "note-fact-group";
      section.dataset.date = key;
      const heading = document.createElement("h3");
      heading.className = "note-fact-heading";
      if (date) {
        const label = new Intl.DateTimeFormat(document.documentElement?.lang || "es", {day: "numeric", timeZone: "UTC"}).format(new Date(`${date}T12:00:00Z`));
        const target = segments?.find((segment) => segment.target_type === "calendar_day" && segment.target_id === `date:${date}`);
        if (target) appendBodySegments(heading, [{text: label, target_type: "calendar_day", target_id: target.target_id}], open);
        else heading.textContent = label;
      } else heading.textContent = t("notes.undated");
      const list = document.createElement("ul");
      list.className = "note-fact-list";
      section.append(heading, list);
      const group = {section, list};
      groups.set(key, group);
      const ordered = [...groups.keys()].sort((a, b) => a === "undated" ? 1 : b === "undated" ? -1 : b.localeCompare(a));
      const nodes = [];
      let previousMonth = null;
      for (const groupKey of ordered) {
        if (groupKey !== "undated" && groupKey.slice(0, 7) !== previousMonth) {
          previousMonth = groupKey.slice(0, 7);
          const month = document.createElement("h3");
          month.className = "note-month-heading";
          month.textContent = new Intl.DateTimeFormat(document.documentElement?.lang || "es", {month: "long", year: "numeric", timeZone: "UTC"}).format(new Date(`${groupKey}T12:00:00Z`));
          nodes.push(month);
        }
        nodes.push(groups.get(groupKey).section);
      }
      // With editorial content above, the history is named so the two read apart (#187).
      root.replaceChildren(...(parent.querySelector?.(".note-editorial") ? [title] : []), ...nodes);
      return group;
    },
  };
}

function renderBody(parent, blocks, open, removeFact = null, timeline = null, editReference = null, editing = false, removeRich = null, hideEditorial = false, editorialTarget = null) {
  if (!blocks.length) {
    if (editorialTarget) return; // the tabs say what is empty

    const empty = document.createElement("p");
    empty.className = "note-empty-body";
    empty.textContent = t("notes.additionalEmpty");
    parent.append(empty);
    return;
  }
  let list = null;
  let captureHeading = null;
  // #187: what comes before the history (first capture heading or first fact) is the note's
  // editorial content, shown in its own section; in edit mode the content editor replaces it.
  let inHistory = false;
  let editorialHost = null;
  const host = () => {
    if (inHistory) return parent;
    if (!editorialHost) {
      editorialHost = document.createElement("section");
      editorialHost.className = "note-editorial";
      editorialHost.setAttribute("aria-label", t("editorial.title"));
      (editorialTarget ?? parent).append(editorialHost);
    }
    return editorialHost;
  };
  for (const block of blocks) {
    if (block.kind === "heading" && captureDate(block.segments)) {
      inHistory = true;
      captureHeading = block.segments;
      timeline.ensure(captureHeading);
      list = null;
      continue;
    }
    if (block.kind === "list_item" && block.fact_locator) inHistory = true;
    if (!inHistory && hideEditorial) continue; // shown in the content editor instead
    if (block.kind === "list_item") {
      if (captureHeading) {
        const group = timeline.ensure(captureHeading);
        const item = document.createElement("li");
        if (removeFact && block.deletable) {
          item.className = "note-editable-fact";
          const content = document.createElement("span");
          content.className = "note-fact-content";
          appendFactPresentation(content, block, {open, editReference, editing});
          const remove = iconButton("trash", t("notes.deleteFact"), () => removeFact(block.fact_locator, remove));
          remove.className = "note-fact-delete note-danger-button";
          remove.setAttribute("aria-label", t("notes.deleteFact"));
          item.append(content, remove);
        } else {
          appendFactPresentation(item, block, {open, editReference, editing});
        }
        group.list.append(item);
        continue;
      }
      if (!list) {
        list = document.createElement("ul");
        host().append(list);
      }
      const item = document.createElement("li");
      if (!inHistory && !block.fact_locator) {
        // A list the person wrote in the content: its inline Markdown is drawn.
        appendBodySegments(item, block.segments, open, null, {markdown: true});
        list.append(item);
        continue;
      }
      if (removeFact && block.deletable) {
        item.className = "note-editable-fact";
        const content = document.createElement("span");
        content.className = "note-fact-content";
        appendFactPresentation(content, block, {open, editReference, editing});
        const remove = iconButton("trash", t("notes.deleteFact"), () => removeFact(block.fact_locator, remove));
        remove.className = "note-fact-delete note-danger-button";
        remove.setAttribute("aria-label", t("notes.deleteFact"));
        item.append(content, remove);
      } else {
        appendFactPresentation(item, block, {open, editReference, editing});
      }
      list.append(item);
      continue;
    }
    captureHeading = null;
    list = null;
    if (block.structural_title === true) continue;
    const rich = renderRichBlock(block, {translate: t});
    if (rich) {
      // Read mode stays clean (#187): content blocks are removed in the notebook editor; only a
      // block left after the facts before #187 keeps its own remove button in the history.
      if (removeRich && inHistory && typeof block.data?.block_id === "string") {
        const holder = document.createElement("div");
        holder.className = "note-rich-holder";
        const remove = iconButton("trash", t("richAdd.remove"), () => removeRich(block.data.block_id, remove));
        remove.className = "note-rich-remove note-danger-button";
        holder.append(rich, remove);
        host().append(holder);
      } else host().append(rich);
      continue;
    }
    const element = document.createElement(block.kind === "heading" ? "h3" : "p");
    appendBodySegments(element, block.segments, open, null, {markdown: !inHistory});
    host().append(element);
  }
}

/**
 * Real tabs for a note (#187): a tablist of buttons and one visible panel; arrow keys move
 * between tabs as the ARIA tabs pattern says. `onChange` remembers the choice for re-renders.
 */
function noteTabs(tabs, selected, onChange) {
  const wrap = document.createElement("section");
  wrap.className = "note-tabs";
  const bar = document.createElement("div");
  bar.className = "note-tab-bar";
  bar.setAttribute("role", "tablist");
  const buttons = [];
  const select = (id, focus = false) => {
    tabs.forEach((tab, index) => {
      const on = tab.id === id;
      buttons[index].setAttribute("aria-selected", String(on));
      buttons[index].tabIndex = on ? 0 : -1;
      tab.panel.hidden = !on;
      if (on && focus) buttons[index].focus?.();
    });
    onChange?.(id);
  };
  tabs.forEach((tab, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "note-tab";
    button.id = `note-tab-${tab.id}`;
    button.dataset.tab = tab.id;
    button.setAttribute("role", "tab");
    button.setAttribute("aria-controls", `note-panel-${tab.id}`);
    button.textContent = tab.label;
    button.addEventListener("click", () => select(tab.id));
    button.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      event.preventDefault?.();
      const next = tabs[(index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
      select(next.id, true);
    });
    buttons.push(button);
    tab.panel.id = `note-panel-${tab.id}`;
    tab.panel.setAttribute("role", "tabpanel");
    tab.panel.setAttribute("aria-labelledby", button.id);
    tab.panel.className = `${tab.panel.className} note-tab-panel`.trim();
  });
  bar.append(...buttons);
  wrap.append(bar, ...tabs.map((tab) => tab.panel));
  select(tabs.some((tab) => tab.id === selected) ? selected : tabs[0].id);
  return wrap;
}

/** Render one canonical fact with occurrence-scoped collection membership.
 * Only explicit groups are mutable; an unplaced pending mention remains a safe fallback.
 */
export function appendFactPresentation(parent, block, {
  open, editReference = null, editing = false, interactive = true,
  className = "note-inline-link reference-chip", fallbackClassName = "note-reference-fallback reference-chip",
} = {}) {
  const canEdit = interactive && typeof block.fact_locator === "string" && Boolean(editReference);
  const groups = new Map();
  const inline = [];
  const fallback = [];
  const segments = block.segments ?? [];
  const visible = segments.map(segment => segment.text).join("");
  for (const reference of block.reference_chips ?? []) {
    if (reference.group_id) {
      const group = groups.get(reference.group_id) ?? [];
      group.push(reference);
      groups.set(reference.group_id, group);
    } else if (reference.status === "pending" || (reference.mention && reference.role === "reference")) inline.push({reference});
    else fallback.push({reference});
  }
  for (const members of groups.values()) inline.push({reference: members[0], members});

  function navigate(id, type) {
    if (!interactive || !id) return;
    if (type === "calendar_day" && id.startsWith("date:")) {
      document.dispatchEvent(new CustomEvent("odyssey:open-calendar-day", {detail: {date: id.slice(5)}}));
    } else void open?.(id);
  }
  function ordinary(segment) {
    if (segment.target_id && segment.target_type) {
      parent.append(createReferenceChip({id: segment.target_id, name: segment.text,
        type: segment.target_type, identity_role: segment.identity_role},
        interactive ? () => navigate(segment.target_id, segment.target_type) : null,
        {tagName: interactive ? "a" : "span", className,
          href: interactive ? `#note-${encodeURIComponent(segment.target_id)}` : null}));
    } else appendTextWithPhotos(parent, segment.text, document);
  }
  function referenceChip(container, entry) {
    const {reference, members} = entry;
    if (!members) {
      const pending = reference.status === "pending";
      const activate = pending
        ? (canEdit ? () => editReference(block.fact_locator, reference, chip, visible) : null)
        : (interactive ? () => navigate(reference.target_id, reference.target_type) : null);
      const chip = createReferenceChip({
        id: reference.target_id, name: pending || entry.inline ? reference.mention : reference.target_name,
        type: reference.target_type ?? "pending", status: reference.status, identity_role: reference.identity_role,
      }, activate, {tagName: activate ? "button" : "span", className: fallbackClassName, pendingLabel: t("references.pending")});
      container.append(chip);
      return;
    }
    const resolved = members.filter(member => member.status === "confirmed");
    const memberIds = resolved.map(member => member.target_id);
    const memberNotes = resolved.map(member => ({id: member.target_id, name: member.target_name,
      type: member.target_type, identity_role: member.identity_role}));
    const pending = !resolved.length || members.some(member => member.status === "pending");
    const holder = document.createElement("span");
    holder.className = "fact-reference-group";
    const label = createReferenceChip({name: reference.mention, type: "collection",
      status: pending ? "pending" : "confirmed"}, interactive && (resolved.length || canEdit) ? () => {
        if (pending && canEdit && !resolved.length) {
          editReference(block.fact_locator, {...reference, memberIds, memberNotes}, label, visible);
          return;
        }
        panel.hidden = !panel.hidden;
        label.setAttribute("aria-expanded", String(!panel.hidden));
      } : null, {tagName: interactive ? "button" : "span",
        className: "reference-chip fact-group-label", pendingLabel: t("references.pending")});
    holder.append(label);
    if (!interactive) { container.append(holder); return; }
    const panel = document.createElement("span");
    panel.className = "fact-group-members";
    panel.hidden = !editing;
    label.setAttribute("aria-expanded", String(!panel.hidden));
    label.append(createIcon("chevron-down"));
    for (const member of resolved) {
      const wrapper = document.createElement("span");
      wrapper.className = "fact-group-member";
      const chip = createReferenceChip({id: member.target_id, name: member.target_name,
        type: member.target_type, identity_role: member.identity_role}, () => navigate(member.target_id, member.target_type),
        {className: "reference-chip fact-group-member-chip"});
      wrapper.append(chip);
      if (editing && canEdit) {
        const remove = iconButton("close", t("references.unlink"), () => editReference(block.fact_locator,
          {...reference, memberIds, targetIds: memberIds.filter(id => id !== member.target_id)}, remove, visible));
        remove.className = "note-reference-cross fact-group-member-remove";
        wrapper.append(remove);
      }
      panel.append(wrapper);
    }
    if (editing && canEdit) {
      const add = iconButton("plus", t("references.add"), () => editReference(block.fact_locator,
        {...reference, memberIds, memberNotes}, add, visible));
      add.className = "note-reference-add fact-group-member-add";
      panel.append(add);
    }
    holder.append(panel);
    container.append(holder);
  }

  // Render only an exact, uniquely grounded occurrence inline. Never guess which of
  // several identical mentions is a group or replace an independent linked identity.
  const ranges = [];
  for (const entry of inline) {
    const mention = entry.reference.mention;
    if (!mention) { fallback.push(entry); continue; }
    const start = visible.indexOf(mention);
    if (start < 0 || visible.indexOf(mention, start + mention.length) >= 0) { fallback.push(entry); continue; }
    let offset = 0;
    const segmentIndex = segments.findIndex(segment => {
      const end = offset + segment.text.length;
      const matches = !segment.target_id && start >= offset && start + mention.length <= end;
      offset = end;
      return matches;
    });
    if (segmentIndex < 0 || ranges.some(range => start < range.end && start + mention.length > range.start)) {
      fallback.push(entry);
      continue;
    }
    ranges.push({start, end: start + mention.length, segmentIndex, entry: {...entry, inline: true}});
  }
  let offset = 0;
  segments.forEach((segment, index) => {
    const matches = ranges.filter(range => range.segmentIndex === index).sort((a, b) => a.start - b.start);
    if (!matches.length) ordinary(segment);
    else {
      let cursor = 0;
      for (const range of matches) {
        const start = range.start - offset;
        const end = range.end - offset;
        if (start > cursor) ordinary({text: segment.text.slice(cursor, start)});
        referenceChip(parent, range.entry);
        cursor = end;
      }
      if (cursor < segment.text.length) ordinary({text: segment.text.slice(cursor)});
    }
    offset += segment.text.length;
  });
  for (const entry of fallback) {
    parent.append(document.createTextNode(" "));
    referenceChip(parent, entry);
  }
  // Explicit, AI-free anchoring of an exact fragment; ranges already linked stay unselectable.
  if (canEdit && editing && block.kind === "list_item") {
    const taken = [];
    let cursor = 0;
    for (const segment of segments) {
      if (segment.target_id) taken.push([cursor, cursor + segment.text.length]);
      cursor += segment.text.length;
    }
    for (const reference of block.reference_chips ?? []) {
      const mention = reference.mention;
      if (!mention) continue;
      for (let index = visible.indexOf(mention); index >= 0; index = visible.indexOf(mention, index + 1)) {
        taken.push([index, index + mention.length]);
      }
    }
    const link = iconButton("link", t("references.linkFragment"),
      () => editReference(block.fact_locator, {span: true, taken}, link, visible));
    link.className = "note-reference-add fact-span-link";
    parent.append(document.createTextNode(" "), link);
  }
}

/** Shared revision-bound picker for Hades, Kronos and thread fact occurrences. */
export function openFactReferenceEditor({
  endpoint = "/api/notes", noteId, mutation, factLocator, reference, factText = "", control,
  beforeSave = () => true, onSaved = () => {}, onError = () => {},
}) {
  const span = reference.span === true;
  if (!mutation || !factLocator || (!span && !Number.isInteger(reference.reference_index))) return;
  let saving = false;
  let close = () => {};
  let showError = () => {};
  let updateSaveControl = () => {};
  const save = async (targetId, targetIds) => {
    if (saving) return;
    if (!beforeSave()) { close(); return; }
    saving = true;
    updateSaveControl();
    if (control) control.disabled = true;
    try {
      const bytes = new Uint8Array(16);
      globalThis.crypto.getRandomValues(bytes);
      const requestId = `notes-${Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("")}`;
      if (span) {
        const mode = targetIds !== undefined ? {target_ids: targetIds}
          : targetId ? {target_id: targetId} : {pending: true};
        await requestNotes({endpoint, operation: "anchor_fact_span", payload: {
          note_id: noteId, fact_locator: factLocator, mention: reference.mention, ...mode,
          expected_revision: mutation.revision, expected_source_hash: mutation.source_hash, request_id: requestId,
        }});
      } else {
        await requestNotes({endpoint, operation: "update_fact_reference", payload: {
          note_id: noteId, fact_locator: factLocator, reference_index: reference.reference_index,
          target_id: targetId, ...(targetIds !== undefined ? {target_ids: targetIds} : {}),
          expected_revision: mutation.revision, expected_source_hash: mutation.source_hash, request_id: requestId,
        }});
      }
      close();
      await onSaved();
      if (span) offerSpanUndo({endpoint, noteId, factLocator, mention: reference.mention, onSaved, onError});
    } catch (error) {
      showError();
      onError(error);
      if (control) control.disabled = false;
    } finally { saving = false; updateSaveControl(); }
  };
  if (Array.isArray(reference.targetIds)) { void save(null, reference.targetIds); return; }
  if (!span && !reference.group_id && reference.status !== "pending") return;
  const dialog = document.createElement("dialog");
  dialog.className = "note-reference-dialog";
  const form = document.createElement("form");
  form.className = "note-reference-picker";
  const title = document.createElement("h2");
  title.textContent = span ? t("references.linkFragment")
    : reference.group_id && reference.memberIds?.length ? t("references.add") : t("references.resolve");
  const description = document.createElement("p");
  description.textContent = reference.mention || reference.description || "";
  const fact = document.createElement("p");
  fact.className = "note-reference-fact";
  fact.textContent = factText;
  const query = document.createElement("input");
  query.type = "search";
  query.className = "note-reference-search";
  query.value = reference.mention || "";
  query.autocomplete = "off";
  query.placeholder = t("references.search");
  query.setAttribute("aria-label", t("references.search"));
  const search = document.createElement("button");
  search.type = "submit";
  search.textContent = t("references.searchAction");
  const atlasSearch = document.createElement("button");
  atlasSearch.type = "button";
  atlasSearch.className = "note-reference-atlas-search";
  atlasSearch.textContent = t("references.searchAtlas");
  const results = document.createElement("div");
  results.className = "note-reference-results";
  const selected = new Set(reference.memberIds ?? []);
  const selectedNotes = new Map((reference.memberNotes ?? []).map(note => [note.id, note]));
  const selection = document.createElement("section");
  selection.className = "note-reference-selection";
  const selectionTitle = document.createElement("p");
  selectionTitle.className = "note-reference-selection-title";
  const selectedResults = document.createElement("div");
  selectedResults.className = "note-reference-selected";
  selection.append(selectionTitle, selectedResults);
  let group = Boolean(reference.group_id);
  const groupToggle = document.createElement("label");
  const check = document.createElement("input");
  check.type = "checkbox";
  check.className = "note-reference-group-toggle";
  check.checked = group;
  groupToggle.append(check, document.createTextNode(t("references.resolveAsGroup")));
  if (group) groupToggle.hidden = true;
  const saveGroup = document.createElement("button");
  saveGroup.type = "button";
  saveGroup.className = "note-reference-save-group";
  updateSaveControl = () => {
    saveGroup.textContent = group ? `${t("references.saveGroup")} (${selected.size})` : t("references.saveReference");
    saveGroup.disabled = saving || !selected.size || (!group && selected.size !== 1);
  };
  function renderSelection() {
    selectionTitle.textContent = `${t("references.selected")} (${selected.size})`;
    selectedResults.replaceChildren();
    for (const id of selected) {
      const note = selectedNotes.get(id) ?? {id, name: id, type: "pending"};
      const chip = createReferenceChip(note, () => {
        if (saving) return;
        selected.delete(id);
        selectedNotes.delete(id);
        renderSelection();
        syncCandidateSelection();
      }, {className: "reference-chip note-reference-selected-chip",
        ariaLabel: `${t("references.unlink")}: ${note.name}`});
      chip.append(createIcon("close"));
      selectedResults.append(chip);
    }
    updateSaveControl();
  }
  check.addEventListener("change", () => {
    if (saving) { check.checked = group; return; }
    group = check.checked;
    if (!group && selected.size > 1) {
      selected.clear();
      selectedNotes.clear();
    }
    renderSelection();
    renderCandidates();
  });
  saveGroup.addEventListener("click", () => {
    if (saving || !selected.size) return;
    if (group) void save(null, [...selected]);
    else if (selected.size === 1) void save([...selected][0]);
  });
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.textContent = t("notes.cancelProperties");
  const actions = document.createElement("div");
  actions.className = "note-reference-dialog-actions";
  const leavePending = document.createElement("button");
  leavePending.type = "button";
  leavePending.className = "note-reference-leave-pending";
  leavePending.textContent = t("references.leavePending");
  leavePending.hidden = !span;
  leavePending.addEventListener("click", () => { if (!saving && span && reference.mention) void save(null); });
  actions.append(saveGroup, ...(span ? [leavePending] : []), cancel);
  const feedback = document.createElement("p");
  feedback.className = "note-reference-feedback";
  showError = () => { feedback.textContent = t("notes.mutationError"); };
  const chooserSlot = document.createElement("div");
  const createSlot = document.createElement("div");
  form.append(title, description, fact, groupToggle, query, search, atlasSearch, results, selection, chooserSlot, createSlot, feedback, actions);
  const picker = [groupToggle, query, search, atlasSearch, results, selection, saveGroup, leavePending];
  dialog.append(form);
  document.body.append(dialog);
  let generation = 0;
  let debounce = null;
  const candidates = new Map();
  close = () => {
    generation += 1;
    clearTimeout(debounce);
    if (dialog.open) dialog.close();
    dialog.remove();
  };
  cancel.addEventListener("click", () => { if (!saving) close(); });
  dialog.addEventListener("cancel", event => { event.preventDefault(); if (!saving) close(); });
  dialog.addEventListener("click", event => { if (event.target === dialog && !saving) close(); });
  function syncCandidateSelection() {
    for (const option of results.querySelectorAll(".note-reference-option")) {
      option.setAttribute("aria-pressed", String(selected.has(option.dataset.noteId)));
    }
  }
  function renderCandidates() {
    results.replaceChildren();
    for (const note of candidates.values()) {
      if (!group && note.id === noteId) continue;
      if (selected.has(note.id)) selectedNotes.set(note.id, note);
      const option = createReferenceChip(note, () => {
        if (saving) return;
        if (selected.has(note.id)) {
          selected.delete(note.id);
          selectedNotes.delete(note.id);
        } else {
          if (!group) { selected.clear(); selectedNotes.clear(); }
          selected.add(note.id);
          selectedNotes.set(note.id, note);
        }
        renderSelection();
        syncCandidateSelection();
      }, {className: "reference-chip note-reference-option"});
      option.dataset.noteId = note.id;
      option.setAttribute("aria-pressed", String(selected.has(note.id)));
      results.append(option);
    }
    renderSelection();
  }
  async function lookup(term, {atlas = false, contextual = false} = {}) {
    const version = ++generation;
    if (!atlas) candidates.clear();
    renderCandidates();
    feedback.textContent = t("references.loading");
    const queryText = term.trim();
    const contextualQuery = [...new Set([
      reference.mention, reference.description, reference.reason, factText, queryText,
    ].filter(Boolean))].join(" ");
    if (!queryText && !contextual) { feedback.textContent = t("references.noResults"); return; }
    const requests = atlas
      ? [requestNotes({endpoint, operation: "reference_atlas_search", payload: {
        note_id: noteId, mention: reference.mention ?? "", query: contextualQuery, fact: factText,
      }})]
      : [
        ...(queryText ? [requestNotes({endpoint, operation: "query", payload: {
          mode: "local", query: queryText, filters: [], sort: "relevance", page_size: contextual ? 4 : 20,
        }})] : []),
        requestNotes({endpoint, operation: "query", payload: {
          mode: "intelligent", query: contextualQuery,
          filters: [], sort: "relevance", page_size: contextual ? 4 : 20,
        }}),
      ];
    const settled = await Promise.allSettled(requests);
    if (version !== generation || dialog.open === false) return;
    let successes = 0;
    for (const outcome of settled) {
      if (outcome.status !== "fulfilled") continue;
      successes += 1;
      for (const note of outcome.value.items ?? []) {
        if (contextual && candidates.size >= 4) break;
        if (!group && note.id === noteId) continue;
        if (!candidates.has(note.id)) candidates.set(note.id, note);
      }
    }
    renderCandidates();
    feedback.textContent = settled.some(outcome => outcome.status === "rejected")
      ? t("references.searchError") : successes === 0 ? t("references.searchError")
        : results.children.length ? "" : t("references.noResults");
    if (successes === 0) onError(settled.find(outcome => outcome.status === "rejected")?.reason);
  }
  form.addEventListener("submit", event => {
    event.preventDefault();
    clearTimeout(debounce);
    void lookup(query.value);
  });
  query.addEventListener("input", () => {
    generation += 1;
    clearTimeout(debounce);
    debounce = setTimeout(() => void lookup(query.value), 250);
  });
  atlasSearch.addEventListener("click", () => {
    clearTimeout(debounce);
    void lookup(query.value, {atlas: true});
  });
  if (!span && !reference.group_id && reference.status === "pending") {
    createSlot.append(createNoteForReferenceSection({
      endpoint, reference, candidates, isSaving: () => saving,
      async create(newNote, control, message) {
        if (saving) return;
        if (!beforeSave()) { close(); return; }
        saving = true;
        updateSaveControl();
        control.disabled = true;
        const idle = control.textContent;
        // Hermes completes the note with what the fact and the original message support (Edgar,
        // 26/12/2026): an ordinary WRITE, so it takes as long as one.
        control.textContent = t("references.creating");
        try {
          const result = await requestNotes({endpoint, operation: "create_note_for_reference", payload: {
            note_id: noteId, fact_locator: factLocator, reference_index: reference.reference_index, new_note: newNote,
            message, expected_revision: mutation.revision, expected_source_hash: mutation.source_hash,
            request_id: notesRequestId(),
          }});
          close();
          await onSaved();
          offerCreateUndo({endpoint, noteId, factLocator, referenceIndex: reference.reference_index,
            details: result.details, message: result.message, onSaved, onError});
        } catch (error) {
          showError();
          onError(error);
          control.disabled = false;
          control.textContent = idle;
        } finally { saving = false; updateSaveControl(); }
      },
    }));
  }
  renderSelection();
  dialog.showModal();
  if (span) {
    // Step 1: choose the exact fragment by tapping its first and last word (touch and mouse).
    for (const element of picker) element.hidden = true;
    fact.hidden = true;
    description.textContent = t("references.fragmentHint");
    const chooser = createSpanChooser(factText, reference.taken ?? [], chosen => {
      reference = {...reference, mention: chosen};
      chooserSlot.remove();
      fact.hidden = false;
      description.textContent = chosen;
      for (const element of picker) element.hidden = false;
      updateSaveControl();
      query.value = chosen;
      query.focus();
      void lookup(chosen, {contextual: true});
    });
    chooserSlot.append(chooser);
    return;
  }
  query.focus();
  void lookup(reference.mention || "", {contextual: true});
}

export function notesRequestId() {
  const bytes = new Uint8Array(16);
  globalThis.crypto.getRandomValues(bytes);
  return `notes-${Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("")}`;
}

/**
 * «Crear nueva nota» for one grey reference (Edgar, 25/12/2026): the mention and the candidates' type are
 * only a proposal; the person edits and confirms, and Core creates the note and the link atomically.
 * A note with the same name does not block: homonyms are allowed and nothing is merged by name.
 */
export function createNoteForReferenceSection({endpoint, reference, candidates, isSaving, create}) {
  const section = document.createElement("section");
  section.className = "note-reference-create";
  const open = document.createElement("button");
  open.type = "button";
  open.className = "note-reference-create-open";
  open.textContent = t("references.createNew");
  const fields = document.createElement("div");
  fields.className = "note-reference-create-fields";
  fields.hidden = true;
  const nameLabel = document.createElement("label");
  nameLabel.textContent = t("references.createName");
  const name = document.createElement("input");
  name.type = "text";
  name.className = "note-reference-create-name";
  name.maxLength = 200;
  name.autocomplete = "off";
  name.value = reference.mention || "";
  nameLabel.append(name);
  const typeLabelElement = document.createElement("label");
  typeLabelElement.textContent = t("references.createType");
  const type = document.createElement("select");
  type.className = "note-reference-create-type";
  typeLabelElement.append(type);
  const hint = document.createElement("p");
  hint.className = "note-reference-create-hint";
  hint.setAttribute("aria-live", "polite");
  const confirm = document.createElement("button");
  confirm.type = "button";
  confirm.className = "note-reference-create-confirm";
  confirm.textContent = t("references.createConfirm");
  fields.append(nameLabel, typeLabelElement, hint, confirm);
  section.append(open, fields);
  let definitions = [];
  const refresh = () => {
    const chosen = definitions.find(item => item.id === type.value);
    const label = name.value.trim();
    confirm.disabled = isSaving() || !label || !chosen;
    if (!label || !chosen) { hint.textContent = ""; return; }
    const typeName = typeLabel(chosen.id, chosen);
    const homonym = [...candidates.values()].some(note =>
      note.type === chosen.id && String(note.name ?? "").trim().toLocaleLowerCase() === label.toLocaleLowerCase());
    hint.textContent = [
      t("references.createHint", {name: label, type: typeName}),
      ...(homonym ? [t("references.createHomonym", {name: label})] : []),
    ].join(" ");
  };
  open.addEventListener("click", async () => {
    if (!fields.hidden) return;
    open.disabled = true;
    try {
      const capabilities = await requestNotes({endpoint, operation: "capabilities", payload: {}});
      definitions = (capabilities.types ?? []).filter(item => item && item.id && !item.managed_by);
    } catch {
      open.disabled = false;
      hint.textContent = t("notes.mutationError");
      return;
    }
    const proposed = (reference.candidate_types ?? []).length === 1 ? reference.candidate_types[0] : "";
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = t("references.createChooseType");
    type.replaceChildren(placeholder, ...definitions.map(item => {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = typeLabel(item.id, item);
      return option;
    }));
    type.value = definitions.some(item => item.id === proposed) ? proposed : "";
    open.hidden = true;
    fields.hidden = false;
    refresh();
    name.focus();
  });
  name.addEventListener("input", refresh);
  type.addEventListener("change", refresh);
  confirm.addEventListener("click", () => {
    const label = name.value.trim();
    if (isSaving() || !label || !type.value) return;
    const chosen = definitions.find(item => item.id === type.value);
    void create({type: type.value, name: label}, confirm,
      t("references.createRequest", {name: label, type: typeLabel(chosen.id, chosen)}));
  });
  return section;
}

export function offerCreateUndo({endpoint, noteId, factLocator, referenceIndex, details, message, onSaved, onError}) {
  const toast = document.createElement("div");
  toast.className = "fact-span-undo";
  toast.setAttribute("role", "status");
  const label = document.createElement("span");
  label.textContent = message || t("references.created", {name: details?.created?.name ?? ""});
  const undo = document.createElement("button");
  undo.type = "button";
  undo.textContent = t("references.undo");
  const viaWrite = details?.undo === "reference_creation";
  const timer = setTimeout(() => toast.remove(), viaWrite ? 20000 : 12000);
  undo.addEventListener("click", async () => {
    undo.disabled = true;
    try {
      if (viaWrite) {
        // Core restores exactly what that write changed, or refuses if anything changed since.
        await requestNotes({endpoint, operation: "undo_reference_creation", payload: {
          creation_request_id: details.request_id, request_id: notesRequestId(),
        }});
        clearTimeout(timer);
        toast.remove();
        await onSaved();
        return;
      }
      const current = await requestNotes({endpoint, operation: "detail", payload: {note_id: noteId}});
      await requestNotes({endpoint, operation: "undo_create_note_for_reference", payload: {
        note_id: noteId, fact_locator: factLocator, reference_index: referenceIndex,
        created_note_id: details.created.id, previous_reference: details.previous_reference,
        expected_revision: current.mutation.revision, expected_source_hash: current.mutation.source_hash,
        request_id: notesRequestId(),
      }});
      clearTimeout(timer);
      toast.remove();
      await onSaved();
    } catch (error) {
      label.textContent = t("references.undoUnavailable");
      onError(error);
    }
  });
  toast.append(label, undo);
  if (details?.created?.id && (viaWrite ? details.request_id : details.previous_reference)) {
    document.body.append(toast);
  }
}

/** Word-tap range chooser: unique, untaken fragments only; positions are never sent. */
export function createSpanChooser(text, taken, onChoose) {
  const root = document.createElement("div");
  root.className = "fact-span-chooser";
  const words = document.createElement("div");
  words.className = "fact-span-words";
  const hint = document.createElement("p");
  hint.className = "fact-span-hint";
  hint.setAttribute("aria-live", "polite");
  const next = document.createElement("button");
  next.type = "button";
  next.className = "fact-span-continue";
  next.textContent = t("references.continue");
  next.disabled = true;
  const tokens = [...String(text).matchAll(/\S+/gu)].map(match => ({start: match.index, end: match.index + match[0].length, text: match[0]}));
  let first = null;
  let last = null;
  let chosen = "";
  const buttons = tokens.map((token, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "fact-span-word";
    button.textContent = token.text;
    button.disabled = taken.some(([left, right]) => token.start < right && left < token.end);
    button.addEventListener("click", () => {
      if (first === null || last !== null) { first = index; last = null; }
      else last = index;
      update();
    });
    words.append(button);
    return button;
  });
  function update() {
    const from = last === null ? first : Math.min(first, last);
    const to = last === null ? first : Math.max(first, last);
    buttons.forEach((button, index) => {
      const on = from !== null && index >= from && index <= to;
      button.className = on ? "fact-span-word selected" : "fact-span-word";
      button.setAttribute("aria-pressed", String(on));
    });
    chosen = from === null ? "" : String(text).slice(tokens[from].start, tokens[to].end)
      .replace(/^[\p{P}\s]+|[\p{P}\s]+$/gu, "");
    const start = chosen ? String(text).indexOf(chosen, tokens[from].start) : -1;
    let count = 0;
    for (let index = String(text).indexOf(chosen); chosen && index >= 0; index = String(text).indexOf(chosen, index + 1)) count += 1;
    const overlaps = start >= 0 && taken.some(([left, right]) => start < right && left < start + chosen.length);
    const [tone, message] = !chosen ? ["", t("references.fragmentHint")]
      : overlaps ? ["warn", t("references.fragmentTaken")]
        : count > 1 ? ["warn", t("references.fragmentRepeated", {text: chosen, count})]
          : ["ok", t("references.fragmentUnique", {text: chosen})];
    hint.className = tone ? `fact-span-hint ${tone}` : "fact-span-hint";
    hint.textContent = message;
    next.disabled = !chosen || overlaps || count !== 1;
  }
  next.addEventListener("click", () => { if (!next.disabled) onChoose(chosen); });
  root.append(words, hint, next);
  update();
  return root;
}

// After an anchor, offer its exact inverse for a short time with fresh revision tokens.
function offerSpanUndo({endpoint, noteId, factLocator, mention, onSaved, onError}) {
  const toast = document.createElement("div");
  toast.className = "fact-span-undo";
  toast.setAttribute("role", "status");
  const label = document.createElement("span");
  label.textContent = t("references.saved");
  const undo = document.createElement("button");
  undo.type = "button";
  undo.textContent = t("references.undo");
  const timer = setTimeout(() => toast.remove(), 12000);
  undo.addEventListener("click", async () => {
    undo.disabled = true;
    try {
      const current = await requestNotes({endpoint, operation: "detail", payload: {note_id: noteId}});
      const bytes = new Uint8Array(16);
      globalThis.crypto.getRandomValues(bytes);
      await requestNotes({endpoint, operation: "anchor_fact_span", payload: {
        note_id: noteId, fact_locator: factLocator, mention, clear: true,
        expected_revision: current.mutation.revision, expected_source_hash: current.mutation.source_hash,
        request_id: `notes-${Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("")}`,
      }});
      clearTimeout(timer);
      toast.remove();
      await onSaved();
    } catch (error) {
      undo.disabled = false;
      onError(error);
    }
  });
  toast.append(label, undo);
  document.body.append(toast);
}
export function appendBodySegments(parent, segments, open, onRendered = null, {markdown = false} = {}) {
  appendReferenceSegments(parent, segments, {
    markdown,
    typeBadge,
    typeLabel,
    className: "note-inline-link reference-chip",
    pendingLabel: t("references.pending"),
    onRendered,
    open(targetId, targetType) {
      if (targetType === "calendar_day" && targetId.startsWith("date:")) {
        document.dispatchEvent(new CustomEvent("odyssey:open-calendar-day", {detail: {date: targetId.slice(5)}}));
        return;
      }
      void open(targetId);
    },
  });
}
export function appendReferenceSegments(parent, segments, {
  typeBadge: renderTypeBadge,
  typeLabel: renderTypeLabel,
  open,
  className = "reference-chip",
  pendingLabel = "Pending reference",
  onRendered = null,
  documentImpl = globalThis.document,
  markdown = false,
} = {}) {
  for (const segment of segments ?? []) {
    const text = String(segment?.text ?? "");
    const targetId = typeof segment?.target_id === "string" ? segment.target_id : "";
    const type = typeof segment?.target_type === "string" ? segment.target_type : "";
    const pending = segment?.status === "pending";
    if ((!targetId && !pending) || !type) {
      if (markdown) appendInlineMarkdown(parent, text, documentImpl);
      else appendTextWithPhotos(parent, text, documentImpl);
      continue;
    }
    const chip = createReferenceChip({
      id: targetId,
      name: text,
      type,
      identity_role: segment?.identity_role,
      status: segment?.status,
    }, pending ? null : () => open?.(targetId, type, segment), {
      documentImpl,
      tagName: pending ? "span" : "a",
      className,
      typeBadge: renderTypeBadge,
      typeLabel: renderTypeLabel,
      pendingLabel,
      href: pending ? null : `#note-${encodeURIComponent(targetId)}`,
      ariaLabel: pending ? `${pendingLabel}: ${text}` : `${renderTypeLabel(type)}: ${text}`,
    });
    parent.append(chip);
    onRendered?.(chip, segment);
  }
}
export function createReferenceChip(note, activate = null, {
  documentImpl = globalThis.document,
  tagName = "button",
  className = "reference-chip",
  typeBadge: renderTypeBadge = typeBadge,
  typeLabel: renderTypeLabel = typeLabel,
  pendingLabel = "Pending reference",
  href = null,
  ariaLabel = null,
} = {}) {
  const pending = note?.status === "pending";
  const chip = documentImpl.createElement(pending && !activate ? "span" : tagName);
  const type = String(note?.type ?? "");
  const name = String(note?.name ?? "");
  chip.className = `${className} type-${type}${pending ? " is-pending" : " is-resolved"}${note?.identity_role === "self" ? " is-self" : ""}`;
  if (pending) {
    if (activate && tagName === "button") chip.type = "button";
    else chip.setAttribute("role", "status");
    chip.setAttribute("aria-label", ariaLabel ?? `${pendingLabel}: ${name}`);
    chip.title = pendingLabel;
    if (activate && tagName === "button") chip.addEventListener("click", activate);
  } else {
    if (tagName === "a") chip.setAttribute("href", href ?? "#");
    if (tagName === "button") chip.type = "button";
    chip.setAttribute("aria-label", ariaLabel ?? `${renderTypeLabel(type)}: ${name}`);
    if (activate) chip.addEventListener("click", (event) => {
      if (chip.tagName?.toUpperCase() === "A") event.preventDefault();
      activate(event);
    });
  }
  const badge = renderTypeBadge(type);
  badge.className = `${badge.className ?? ""} reference-chip-icon`.trim();
  badge.setAttribute("aria-hidden", "true");
  const label = documentImpl.createElement("span");
  label.className = "reference-chip-label";
  label.textContent = name;
  chip.append(badge, label);
  return chip;
}
export function typeBadge(type, definition = null) {
  const badge = document.createElement("span");
  badge.className = `note-type type-${type}`;
  badge.append(typeIcon(type));
  badge.setAttribute("aria-label", typeLabel(type, definition));
  return badge;
}
export function typeIcon(type) {
  if (type === "calendar_day") return createIcon("calendar");
  if (type === "reminder") return createIcon("bell");
  if (type === "collection") return createIcon("users");
  const presentation = TYPE_PRESENTATION[type] ?? {paths: ["M5 5h14v14H5z", "M8 8h8M8 12h8M8 16h5"]};
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("aria-hidden", "true");
  icon.setAttribute("focusable", "false");
  for (const pathData of presentation.paths) {
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", pathData);
    icon.append(path);
  }
  return icon;
}
export function typeLabel(type, definition = null) {
  const fallback = type === "collection" ? t("references.group") : TYPE_PRESENTATION[type] ? t(`type.${type}`) : type.replaceAll("_", " ");
  const language = document.documentElement.lang || "en";
  return definition?.presentation?.names?.[language] || fallback;
}
function humanizeBacklinkHeading(segments) {
  const raw = segments.map((segment) => segment.text).join("");
  const match = /^Added (\d{2})-(\d{2})-(\d{4})$/.exec(raw);
  return match ? [{text: `${match[1]}/${match[2]}/${match[3]}`}] : segments;
}
function property(parent, key, value) {
  const term = document.createElement("dt");
  term.textContent = key.replaceAll("_", " ");
  const description = document.createElement("dd");
  if (value && typeof value === "object" && (value.dataset?.metadataField || value.dataset?.propertyValue)) description.append(value);
  else description.textContent = Array.isArray(value) ? value.join(", ") : String(value);
  parent.append(term, description);
}
function button(label, action) {
  const value = document.createElement("button");
  value.type = "button";
  value.textContent = label;
  value.addEventListener("click", action);
  return value;
}
function iconButton(iconName, label, action) {
  const value = document.createElement("button");
  value.type = "button";
  value.className = "icon-action";
  value.setAttribute("aria-label", label);
  value.title = label;
  value.append(createIcon(iconName));
  value.addEventListener("click", action);
  return value;
}
function checkboxField(id, label) {
  const wrapper = document.createElement("label");
  wrapper.className = "filter-field filter-checkbox";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.id = id;
  input.name = id;
  wrapper.append(input, label);
  return wrapper;
}
function selectField(id, label, options, {multiple = false} = {}) {
  const wrapper = document.createElement("label");
  wrapper.className = "filter-field";
  wrapper.textContent = label;
  const select = document.createElement("select");
  select.id = id;
  select.name = id;
  select.multiple = multiple;
  if (!multiple) {
    const blank = document.createElement("option");
    blank.value = "";
    blank.textContent = t("notes.allTypes");
    select.append(blank);
  }
  for (const option of options) {
    const item = document.createElement("option");
    item.value = option.id;
    item.textContent = option.name;
    select.append(item);
  }
  wrapper.append(select);
  return wrapper;
}
function textField(id, label, hint = "", field = "") {
  const wrapper = document.createElement("label");
  wrapper.className = "filter-field";
  wrapper.textContent = label;
  const input = document.createElement("input");
  input.id = id;
  input.name = id;
  input.type = "text";
  input.placeholder = hint;
  if (field) input.dataset.field = field;
  wrapper.append(input);
  return wrapper;
}
function rangeField(prefix, label, field = "", inputType = "date") {
  const group = document.createElement("fieldset");
  group.className = "filter-range";
  const legend = document.createElement("legend");
  legend.textContent = label;
  group.append(legend, dateInput(`${prefix}-from`, t("notes.from"), field, inputType), dateInput(`${prefix}-to`, t("notes.to"), field, inputType));
  return group;
}
function dateInput(id, label, field, inputType = "date") {
  const wrapper = document.createElement("label");
  wrapper.textContent = label;
  const input = document.createElement("input");
  input.id = id;
  input.name = id;
  input.type = inputType;
  if (field) input.dataset.field = field;
  wrapper.append(input);
  return wrapper;
}
function numberRangeField(prefix, label, field) {
  const group = document.createElement("fieldset");
  group.className = "filter-range";
  const legend = document.createElement("legend");
  legend.textContent = label;
  group.append(legend);
  for (const [suffix, text] of [["from", t("notes.minimum")], ["to", t("notes.maximum")]]) {
    const wrapper = document.createElement("label");
    wrapper.textContent = text;
    const input = document.createElement("input");
    input.id = `${prefix}-${suffix}`;
    input.name = input.id;
    input.type = "number";
    input.dataset.field = field;
    wrapper.append(input);
    group.append(wrapper);
  }
  return group;
}
function filterLabel(field) {
  const key = ({type: "notes.filterType", tags: "notes.filterTag", created_at: "notes.createdAt", updated_at: "notes.updatedAt"})[field];
  return key ? t(key) : uiPropertyLabel(field);
}
function filterValueLabel(filter) {
  if (filter.field === "type" && typeof filter.value === "string") return typeLabel(filter.value);
  return Array.isArray(filter.value) ? filter.value.join(", ") : String(filter.value);
}
function uniqueFilters(filters) {
  const seen = new Set();
  return filters.filter((filter) => {
    const key = JSON.stringify([filter.field, filter.op, filter.value]);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}
function lifecycleLabel(field) { return `${filterLabel(field)} · hora local`; }
function formValue(id, root = document) { return root.querySelector(`#${id}`)?.value?.trim() ?? ""; }
function setFormValue(id, value, root = document) { const input = root.querySelector(`#${id}`); if (input) input.value = value; }
function splitValues(value) { return value.split(",").map((item) => item.trim()).filter(Boolean); }
function nextDate(value) { const date = new Date(`${value}T00:00:00Z`); date.setUTCDate(date.getUTCDate() + 1); return date.toISOString().slice(0, 10); }
function datePart(value) { return typeof value === "string" ? value.slice(0, 10) : ""; }
function previousDatePart(value) { if (typeof value !== "string" || value.length < 10) return ""; const date = new Date(`${value.slice(0, 10)}T00:00:00Z`); date.setUTCDate(date.getUTCDate() - 1); return date.toISOString().slice(0, 10); }
function displayRangeValue(value, dateTime) { return dateTime ? localDateTimePart(value) : datePart(value); }
function localDateTimePart(value) { if (typeof value !== "string") return ""; const date = new Date(value); if (Number.isNaN(date.valueOf())) return ""; const part = (number) => String(number).padStart(2, "0"); return `${date.getFullYear()}-${part(date.getMonth() + 1)}-${part(date.getDate())}T${part(date.getHours())}:${part(date.getMinutes())}`; }
function timezoneAwareDateTime(value) { const date = new Date(value); return Number.isNaN(date.valueOf()) ? "" : date.toISOString(); }
function readableInstant(value) { const parsed = new Date(value); return Number.isNaN(parsed.valueOf()) ? value : parsed.toLocaleString([], {dateStyle: "medium", timeStyle: "short"}); }
function readableDate(value) { const parsed = new Date(value); return Number.isNaN(parsed.valueOf()) ? value : parsed.toLocaleDateString(); }

// ---------------------------------------------------------------------------
/**
 * Hefesto's schema-evolution conversation inside the ordinary chat thread view.
 *
 * The thread `hefesto-<draft_id>` is a normal conversation: the chat view loads and draws its
 * messages (bubbles, avatar, composer). This module adds what belongs to the draft beside
 * Hefesto's answers — proposal, simulations, cases, publication and the separate offer to save an
 * example — follows a running turn, and survives leaving, reloading and lost connections: the
 * server keeps the conversation and the turn, the page only reads them again.
 */

const HEFESTO_PREFIX = "hefesto-";

export function isHefestoThread(conversationId) {
  return typeof conversationId === "string" && conversationId.startsWith(HEFESTO_PREFIX);
}

function hefestoDraftIdOf(conversationId) {
  return isHefestoThread(conversationId) ? conversationId.slice(HEFESTO_PREFIX.length) : null;
}

function hefestoRandomId(prefix) {
  const bytes = new Uint8Array(8);
  globalThis.crypto.getRandomValues(bytes);
  return `${prefix}${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}

/**
 * @param {object} options
 * @param {Document} options.document
 * @param {HTMLElement} options.conversation  the thread's message list
 * @param {HTMLFormElement} options.form       the chat composer
 * @param {HTMLTextAreaElement} options.input
 * @param {Function} options.requestNotes
 * @param {string} options.endpoint            Notes endpoint (Forge operations)
 * @param {(conversationId: string) => Promise<void>} options.display  redraw a thread
 * @param {(text: string) => void} options.saveExample  send text as an ordinary new request
 * @param {(values: object) => string} options.text      pick the active language's text
 */
export function createHefestoThread({document, conversation, form, input, requestNotes, endpoint, display, saveExample, text: L, renderNoteEffects = null, stateLabel = null}) {
  const state = {conversationId: null, draft: null, timer: null, failures: 0, pending: null, vault: false};
  let vaultChoice = null;

  const T = {
    working: () => L({es: "Hefesto está trabajando…", ca: "Hefest està treballant…", fr: "Héphaïstos travaille…", en: "Hephaestus is working…"}),
    simulating: (event) => `${L({es: "Simulando", ca: "Simulant", fr: "Simulation", en: "Simulating"})} ${event.index}/${event.total}: «${event.message || ""}»…`,
    offline: () => L({es: "Sin conexión con Odyssey. La conversación y el trabajo de Hefesto se conservan; reintentando…", ca: "Sense connexió amb Odyssey. La conversa i la feina d’Hefest es conserven; reintentant…", fr: "Pas de connexion avec Odyssey. La conversation et le travail d’Héphaïstos sont conservés ; nouvel essai…", en: "No connection to Odyssey. The conversation and Hephaestus’s work are kept; retrying…"}),
    retryNow: () => L({es: "Reintentar ahora", ca: "Reintenta ara", fr: "Réessayer", en: "Retry now"}),
    interrupted: () => L({es: "Este turno se interrumpió antes de terminar (por ejemplo, por un reinicio del servicio). No se publicó ni guardó nada.", ca: "Aquest torn es va interrompre abans d’acabar (per exemple, per un reinici del servei). No s’ha publicat ni desat res.", fr: "Ce tour a été interrompu avant la fin (par exemple, redémarrage du service). Rien n’a été publié ni enregistré.", en: "This turn was interrupted before it finished (for example, by a service restart). Nothing was published or saved."}),
    retryTurn: () => L({es: "Reintentar este turno", ca: "Reintenta aquest torn", fr: "Relancer ce tour", en: "Retry this turn"}),
    sendFailed: () => L({es: "No se ha podido enviar el mensaje. No se ha perdido: puedes reintentarlo.", ca: "No s’ha pogut enviar el missatge. No s’ha perdut: el pots reintentar.", fr: "Le message n’a pas pu être envoyé. Il n’est pas perdu : vous pouvez réessayer.", en: "The message could not be sent. It is not lost: you can retry."}),
    vault: () => L({es: "Simular con una copia de mis notas (nunca se modifican)", ca: "Simula amb una còpia de les meves notes (mai es modifiquen)", fr: "Simuler avec une copie de mes notes (jamais modifiées)", en: "Simulate on a copy of my notes (never changed)"}),
    placeholder: () => L({es: "Cuéntale a Hefesto qué esperabas o qué necesitas…", ca: "Explica a Hefest què esperaves o què necessites…", fr: "Dites à Héphaïstos ce que vous attendiez ou ce dont vous avez besoin…", en: "Tell Hephaestus what you expected or what you need…"}),
    draft: () => L({es: "Borrador de esquema (sin publicar)", ca: "Esborrany d’esquema (sense publicar)", fr: "Brouillon de schéma (non publié)", en: "Schema draft (not published)"}),
    full: () => L({es: "Ver definición completa", ca: "Mostra la definició completa", fr: "Voir la définition complète", en: "Show full definition"}),
    publish: () => L({es: "Publicar cambios", ca: "Publica els canvis", fr: "Publier les changements", en: "Publish changes"}),
    publishConfirm: () => L({es: "¿Publicar estos cambios en tu esquema? Las notas existentes no se modifican.", ca: "Vols publicar aquests canvis a l’esquema? Les notes existents no es modifiquen.", fr: "Publier ces changements dans votre schéma ? Les notes existantes ne sont pas modifiées.", en: "Publish these changes to your schema? Existing notes are not changed."}),
    saveAsk: () => L({es: "¿Quieres guardar de verdad este ejemplo en tus notas? Se enviará como un mensaje normal, con tus notas actuales.", ca: "Vols desar de debò aquest exemple a les teves notes? S’enviarà com un missatge normal, amb les notes actuals.", fr: "Voulez-vous vraiment enregistrer cet exemple dans vos notes ? Il sera envoyé comme un message normal, avec vos notes actuelles.", en: "Do you want to really save this example in your notes? It will be sent as a normal message, with your current notes."}),
    saveYes: () => L({es: "Sí, guardar", ca: "Sí, desa-ho", fr: "Oui, enregistrer", en: "Yes, save it"}),
    saveNo: () => L({es: "No guardar", ca: "No ho desis", fr: "Ne pas enregistrer", en: "Don’t save"}),
    verdict: (value) => ({
      expected: L({es: "Prueba positiva", ca: "Prova positiva", fr: "Test positif", en: "Positive test"}),
      unexpected: L({es: "Prueba negativa", ca: "Prova negativa", fr: "Test négatif", en: "Negative test"}),
      technical_failure: L({es: "Fallo técnico", ca: "Error tècnic", fr: "Échec technique", en: "Technical failure"}),
      unreviewed: L({es: "Sin valorar", ca: "Sense valorar", fr: "Non évalué", en: "Not assessed"}),
    })[value],
    assessment: (value) => ({
      met: L({es: "Las pruebas muestran lo que buscabas.", ca: "Les proves mostren el que buscaves.", fr: "Les tests montrent ce que vous cherchiez.", en: "The tests show what you were after."}),
      partial: L({es: "Las pruebas lo consiguen solo en parte.", ca: "Les proves ho aconsegueixen només en part.", fr: "Les tests n’y parviennent qu’en partie.", en: "The tests only partly get there."}),
      not_met: L({es: "Las pruebas todavía no lo consiguen.", ca: "Les proves encara no ho aconsegueixen.", fr: "Les tests n’y parviennent pas encore.", en: "The tests do not get there yet."}),
      not_simulated: L({es: "Propuesta aún sin probar.", ca: "Proposta encara sense provar.", fr: "Proposition pas encore testée.", en: "Proposal not tested yet."}),
    })[value],
    untested: () => L({es: "Queda sin probar o sin conseguir", ca: "Queda sense provar o sense aconseguir", fr: "Reste à tester ou à obtenir", en: "Still untested or not achieved"}),
    technical: () => L({es: "Detalles técnicos", ca: "Detalls tècnics", fr: "Détails techniques", en: "Technical details"}),
    preview: () => L({es: "Vista previa temporal · simulación, no guardada", ca: "Vista prèvia temporal · simulació, no desada", fr: "Aperçu temporaire · simulation, non enregistrée", en: "Temporary preview · simulation, not saved"}),
    close: () => L({es: "Cerrar", ca: "Tanca", fr: "Fermer", en: "Close"}),
    closeConversation: () => L({es: "Cerrar conversación", ca: "Tanca la conversa", fr: "Fermer la conversation", en: "Close conversation"}),
    closeConfirm: () => L({es: "¿Cerrar esta conversación sin publicar nada más? Podrás reabrirla.", ca: "Vols tancar aquesta conversa sense publicar res més? La podràs reobrir.", fr: "Fermer cette conversation sans rien publier de plus ? Vous pourrez la rouvrir.", en: "Close this conversation without publishing anything else? You can reopen it."}),
    reopen: () => L({es: "Reabrir", ca: "Reobre", fr: "Rouvrir", en: "Reopen"}),
    conversation: () => L({es: "Conversación", ca: "Conversa", fr: "Conversation", en: "Conversation"}),
    stateName: (value) => stateLabel ? stateLabel(value) : value,
    error: () => L({es: "No se ha podido completar. Nada se ha publicado.", ca: "No s’ha pogut completar. No s’ha publicat res.", fr: "Impossible de terminer. Rien n’a été publié.", en: "It could not be completed. Nothing was published."}),
  };

  function button(label, onClick, className = "hefesto-action") {
    const node = document.createElement("button");
    node.type = "button";
    node.className = className;
    node.textContent = label;
    node.addEventListener("click", onClick);
    return node;
  }

  const show = (value) => Array.isArray(value) ? value.join(", ") : (value === null || value === undefined ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value));
  const typeName = (typeId) => {
    const row = (state.draft?.document?.types || []).find((item) => item.id === typeId);
    return row ? (row.presentation?.names?.[document.documentElement.lang] || row.name || typeId) : typeId;
  };

  function changeBlock(entry) {
    const rows = Array.isArray(entry.change_summary) ? entry.change_summary : [];
    if (!rows.length) return null;
    const block = document.createElement("details"); block.className = "hefesto-card hefesto-proposal"; block.open = true;
    const summary = document.createElement("summary"); summary.textContent = T.draft(); block.append(summary);
    const list = document.createElement("ul");
    for (const row of rows) {
      const item = document.createElement("li");
      const kind = {create_type: L({es: "Tipo nuevo", ca: "Tipus nou", fr: "Nouveau type", en: "New type"}), edit_type: L({es: "Definición de", ca: "Definició de", fr: "Définition de", en: "Definition of"}), create_property: L({es: "Propiedad nueva", ca: "Propietat nova", fr: "Nouvelle propriété", en: "New property"}), edit_property: L({es: "Definición de la propiedad", ca: "Definició de la propietat", fr: "Définition de la propriété", en: "Property definition"})}[row.kind] || row.kind;
      const head = document.createElement("strong");
      const targets = Array.isArray(row.target_types) && row.target_types.length ? ` → ${row.target_types.map(typeName).join(", ")}` : "";
      head.textContent = `${kind}: ${typeName(row.type_id)}${row.property_id ? ` · ${row.property_id}` : ""}${row.value_type ? ` (${row.value_type}${targets})` : ""}`;
      item.append(head);
      const diff = document.createElement("details"); diff.className = "hefesto-diff";
      const label = document.createElement("summary"); label.textContent = T.full(); diff.append(label);
      if (row.before) { const before = document.createElement("p"); const del = document.createElement("del"); del.textContent = row.before; before.append(del); diff.append(before); }
      const after = document.createElement("p"); after.textContent = row.after || ""; diff.append(after);
      item.append(diff); list.append(item);
    }
    block.append(list);
    return block;
  }

  /** A real request of this account, as kept: message, answer, receipt and diagnostics. */
  function caseBlock(item, attached) {
    const block = document.createElement("details"); block.className = "hefesto-card hefesto-case"; block.open = attached;
    const summary = document.createElement("summary");
    summary.textContent = `${attached ? L({es: "Caso aportado", ca: "Cas aportat", fr: "Cas apporté", en: "Attached case"}) : L({es: "Caso consultado", ca: "Cas consultat", fr: "Cas consulté", en: "Case read"})}: «${String(item.message || "").slice(0, 140)}»`;
    block.append(summary);
    const meta = document.createElement("p"); meta.className = "hefesto-meta";
    const when = item.created_at ? new Date(item.created_at).toLocaleString(document.documentElement.lang || undefined) : "";
    meta.textContent = [when, item.request_id, item.runtime_version ? `v ${String(item.runtime_version).slice(0, 8)}` : L({es: "versión no registrada", ca: "versió no registrada", fr: "version non enregistrée", en: "version not recorded"})].filter(Boolean).join(" · ");
    block.append(meta);
    const quote = document.createElement("p"); quote.textContent = `«${item.message || ""}»`; block.append(quote);
    if (item.answer) { const answer = document.createElement("p"); answer.textContent = `→ ${item.answer}`; block.append(answer); }
    const saved = document.createElement("p"); saved.className = "hefesto-meta";
    saved.textContent = item.saved
      ? L({es: "Este caso ya cambió tus notas; no se volverá a guardar.", ca: "Aquest cas ja va canviar les teves notes; no es tornarà a desar.", fr: "Ce cas a déjà modifié vos notes ; il ne sera pas réenregistré.", en: "This case already changed your notes; it will not be saved again."})
      : L({es: "Este caso no guardó cambios en tus notas.", ca: "Aquest cas no va desar canvis a les teves notes.", fr: "Ce cas n’a pas enregistré de changements dans vos notes.", en: "This case did not save changes to your notes."});
    block.append(saved);
    const diagnostics = item.diagnostics || {};
    if (diagnostics.available) {
      const list = document.createElement("ul");
      for (const row of diagnostics.explanations || []) { const li = document.createElement("li"); li.textContent = `${row.stage}: ${row.explanation}`; list.append(li); }
      block.append(list);
    } else {
      const none = document.createElement("p"); none.className = "hefesto-meta";
      none.textContent = L({es: "No constan trazas diagnósticas de esta petición.", ca: "No consten traces diagnòstiques d’aquesta petició.", fr: "Aucune trace de diagnostic pour cette demande.", en: "No diagnostic traces were kept for this request."});
      block.append(none);
    }
    return block;
  }

  /** The review Hefesto gave this simulation; a failed run is a technical failure, whatever it says. */
  function verdictOf(sim, entry) {
    if (sim.state === "failed") return "technical_failure";
    const review = (entry?.simulation_reviews || []).find((row) => row.message === sim.message && row.schema === sim.schema);
    return review?.verdict || "unreviewed";
  }

  /** A simulated note in the shape of Odyssey's note effects (never saved anywhere). */
  function simulatedNote(effect) {
    const changes = (effect.property_changes || []).map((change) => ({
      property: change.property,
      change: change.before == null ? "added" : change.after == null ? "removed" : "modified",
      previous: change.before ?? null,
      current: change.after_names ? change.after_names.join(", ") : change.after ?? null,
    })).filter((change) => change.previous !== change.current);
    return {note_id: effect.note_id, name: effect.name || typeName(effect.type), type: effect.type, change: effect.change,
      facts: effect.added_lines || [], ...(changes.length ? {property_changes: changes} : {}), after: effect.after};
  }

  /** Temporary detail of a simulated note: read from the simulation result, nothing is written. */
  function openPreview(note) {
    const dialog = document.createElement("dialog");
    dialog.className = "hefesto-preview is-simulated";
    const label = document.createElement("p"); label.className = "hefesto-preview-label"; label.textContent = T.preview(); dialog.append(label);
    const title = document.createElement("h3"); title.textContent = `${note.name} · ${typeName(note.type)}`; dialog.append(title);
    const after = note.after || {};
    const props = Object.entries(after.properties || {});
    if (props.length) {
      const list = document.createElement("dl");
      for (const [key, value] of props) {
        const term = document.createElement("dt"); term.textContent = key;
        const detail = document.createElement("dd"); detail.textContent = after.property_names?.[key]?.join(", ") || show(value);
        list.append(term, detail);
      }
      dialog.append(list);
    }
    if ((after.tags || []).length) { const tags = document.createElement("p"); tags.className = "hefesto-meta"; tags.textContent = after.tags.map((tag) => `#${tag}`).join(" "); dialog.append(tags); }
    const lines = document.createElement("ul");
    for (const line of after.lines || note.facts || []) { const item = document.createElement("li"); item.textContent = line; lines.append(item); }
    if (lines.children.length) dialog.append(lines);
    if (after.more_lines) { const more = document.createElement("p"); more.className = "hefesto-meta"; more.textContent = `+${after.more_lines}`; dialog.append(more); }
    dialog.append(button(T.close(), () => { dialog.close?.(); dialog.remove(); }));
    dialog.addEventListener?.("close", () => dialog.remove());
    document.body.append(dialog);
    if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "");
    return dialog;
  }

  function simulationBlock(sim, entry = null) {
    const verdict = verdictOf(sim, entry);
    const block = document.createElement("details"); block.className = `hefesto-card hefesto-simulation is-simulated verdict-${verdict}`;
    const summary = document.createElement("summary");
    const which = sim.schema === "published" ? L({es: "esquema actual", ca: "esquema actual", fr: "schéma actuel", en: "current schema"}) : L({es: "propuesta", ca: "proposta", fr: "proposition", en: "proposal"});
    const chip = document.createElement("span"); chip.className = `hefesto-verdict verdict-${verdict}`; chip.textContent = T.verdict(verdict);
    summary.append(chip, ` ${L({es: "Simulación", ca: "Simulació", fr: "Simulation", en: "Simulation"})} (${which}): «${sim.message || ""}»`);
    block.append(summary);
    const review = (entry?.simulation_reviews || []).find((row) => row.message === sim.message && row.schema === sim.schema);
    if (review?.comment) { const comment = document.createElement("p"); comment.textContent = review.comment; block.append(comment); }
    const note = document.createElement("p"); note.className = "hefesto-meta";
    note.textContent = sim.state === "simulated"
      ? (sim.context === "user_notes"
        ? L({es: "Probado en una copia de tus notas que se descarta; no se ha guardado nada.", ca: "Provat en una còpia de les teves notes que es descarta; no s’ha desat res.", fr: "Testé sur une copie de vos notes, ensuite supprimée ; rien n’a été enregistré.", en: "Tried on a copy of your notes that is thrown away; nothing was saved."})
        : L({es: "Probado sin tus notas, en un espacio vacío que se descarta; no se ha guardado nada.", ca: "Provat sense les teves notes, en un espai buit que es descarta; no s’ha desat res.", fr: "Testé sans vos notes, dans un espace vide ensuite supprimé ; rien n’a été enregistré.", en: "Tried without your notes, in an empty space that is thrown away; nothing was saved."}))
      : L({es: "La simulación falló por un problema técnico (también al reintentarla). No dice nada sobre la propuesta.", ca: "La simulació ha fallat per un problema tècnic (també en reintentar-la). No diu res sobre la proposta.", fr: "La simulation a échoué pour une raison technique (aussi au nouvel essai). Elle ne dit rien de la proposition.", en: "The simulation failed for a technical reason (also when retried). It says nothing about the proposal."});
    block.append(note);
    if (sim.response?.message) { const reply = document.createElement("p"); reply.textContent = `Odyssey: ${sim.response.message}`; block.append(reply); }
    const notes = (sim.effects || []).map(simulatedNote);
    if (notes.length && renderNoteEffects) {
      const holder = document.createElement("div"); holder.className = "hefesto-effects";
      renderNoteEffects(holder, notes, {simulated: true, onOpen: openPreview});
      block.append(holder);
    }
    const list = document.createElement("ul");
    if (!renderNoteEffects) {
      for (const effect of notes) {
        const item = document.createElement("li"); item.className = "is-simulated";
        const head = button(`${effect.name} (${typeName(effect.type)})`, () => openPreview(effect), "hefesto-link");
        item.append(head);
        for (const line of effect.facts) { const row = document.createElement("div"); row.textContent = `+ ${line}`; item.append(row); }
        list.append(item);
      }
    }
    for (const reminder of sim.reminders || []) {
      const item = document.createElement("li"); item.textContent = `${L({es: "Recordatorio", ca: "Recordatori", fr: "Rappel", en: "Reminder"})}: ${show(reminder.spec?.title || reminder.spec?.text || reminder.spec)}`; list.append(item);
    }
    if (!notes.length && sim.state === "simulated") { const item = document.createElement("li"); item.textContent = L({es: "Sin cambios en las notas.", ca: "Sense canvis a les notes.", fr: "Aucun changement dans les notes.", en: "No note changes."}); list.append(item); }
    if (list.children.length) block.append(list);
    if (sim.state === "failed" && sim.error) {
      const tech = document.createElement("details"); tech.className = "hefesto-tech";
      const label = document.createElement("summary"); label.textContent = T.technical(); tech.append(label);
      const detail = document.createElement("p"); detail.textContent = `${sim.error}${sim.attempts ? ` · ${sim.attempts}×` : ""}`; tech.append(detail);
      block.append(tech);
    }
    return block;
  }

  /** What this answer established: test outcome, what is still untested, folded technical detail. */
  function outcomeBlock(entry) {
    const box = document.createElement("section"); box.className = "hefesto-outcome";
    if (entry.assessment && T.assessment(entry.assessment)) {
      const line = document.createElement("p"); line.className = `hefesto-assessment assessment-${entry.assessment}`; line.textContent = T.assessment(entry.assessment); box.append(line);
    }
    if (entry.untested) {
      const line = document.createElement("p"); line.className = "hefesto-untested";
      const strong = document.createElement("strong"); strong.textContent = `${T.untested()}: `;
      line.append(strong, entry.untested); box.append(line);
    }
    if (entry.explanation) {
      const tech = document.createElement("details"); tech.className = "hefesto-tech";
      const label = document.createElement("summary"); label.textContent = T.technical(); tech.append(label);
      const detail = document.createElement("p"); detail.textContent = entry.explanation; tech.append(detail);
      box.append(tech);
    }
    return box.children.length ? box : null;
  }

  const history = () => state.draft?.history || [];
  const running = () => state.draft?.job?.state === "running";
  const messageFor = (requestId, role = "odyssey") => [...conversation.children].find((node) =>
    node.dataset?.requestId === requestId && String(node.className).split(" ").includes(`message-${role}`));

  function cardsHolder(message) {
    let holder = message.querySelector?.(".hefesto-cards");
    if (!holder) { holder = document.createElement("div"); holder.className = "hefesto-cards"; message.append(holder); }
    return holder;
  }

  /** Publish the latest proposal: one confirmed action, separate from saving any example. */
  function publishCard(entry) {
    const box = document.createElement("section"); box.className = "hefesto-card hefesto-publish";
    const action = button(T.publish(), async () => {
      if (!globalThis.confirm?.(T.publishConfirm())) return;
      action.disabled = true;
      try {
        const approved = await requestNotes({endpoint, operation: "forge_approve", payload: {draft_id: state.draft.draft_id, expected_revision: state.draft.revision}});
        await requestNotes({endpoint, operation: "forge_publish", payload: {draft_id: approved.draft_id, expected_revision: approved.revision}});
        document.dispatchEvent(new CustomEvent("odyssey:schema-published"));
        await display(state.conversationId);
      } catch (error) {
        action.disabled = false;
        note(box, error?.message || T.error());
      }
    }, "hefesto-action hefesto-primary");
    box.append(action);
    return box;
  }

  async function decide(decision, control = null) {
    if (control) control.disabled = true;
    try {
      state.draft = await requestNotes({endpoint, operation: "forge_decide", payload: {draft_id: state.draft.draft_id, expected_revision: state.draft.revision, decision}});
      await display(state.conversationId);
      return true;
    } catch (error) {
      if (control) { control.disabled = false; note(control.parentNode || conversation, error?.message || T.error()); }
      return false;
    }
  }

  /** After publication only: offer to save each example for real, through the ordinary chat. */
  function saveCard(examples) {
    const box = document.createElement("section"); box.className = "hefesto-card hefesto-save";
    const ask = document.createElement("p"); ask.textContent = T.saveAsk(); box.append(ask);
    for (const example of examples) {
      const quote = document.createElement("p"); quote.textContent = `«${example}»`; box.append(quote);
      const save = button(T.saveYes(), async () => { if (await decide("example_saved", save)) saveExample(example); }, "hefesto-action hefesto-primary");
      box.append(save);
    }
    const skip = button(T.saveNo(), () => void decide("example_declined", skip));
    box.append(skip);
    return box;
  }

  /** The conversation's own state, apart from the latest turn's; closing and reopening are explicit. */
  function paintState() {
    const value = state.draft?.conversation_state;
    let bar = conversation.querySelector?.(".hefesto-state");
    if (!value) { bar?.remove(); return; }
    if (!bar) { bar = document.createElement("div"); bar.className = "hefesto-state"; bar.setAttribute("role", "status"); }
    if (conversation.firstChild !== bar) conversation.prepend?.(bar);
    bar.dataset.state = value;
    bar.replaceChildren();
    const label = document.createElement("span"); label.className = "hefesto-state-label";
    label.textContent = `${T.conversation()}: ${T.stateName(value)}`;
    bar.append(label);
    if (running()) return;
    if (value === "closed") {
      const reopen = button(T.reopen(), () => void decide("reopened", reopen), "hefesto-action hefesto-state-action");
      bar.append(reopen);
    } else if (value !== "validated") {
      const close = button(T.closeConversation(), () => { if (globalThis.confirm?.(T.closeConfirm())) void decide("closed", close); }, "hefesto-action hefesto-state-action");
      bar.append(close);
    }
  }

  function note(parent, message) {
    let line = parent.querySelector?.(".hefesto-note");
    if (!line) { line = document.createElement("p"); line.className = "hefesto-note"; line.setAttribute("role", "status"); parent.append(line); }
    line.textContent = message;
    return line;
  }

  /** A temporary Hefesto bubble for what is happening now (working, interrupted, offline). */
  function statusBubble() {
    let bubble = conversation.querySelector?.(".hefesto-live");
    if (!bubble) {
      const template = [...conversation.children].find((node) => node.dataset?.speakerId === "hefesto");
      bubble = document.createElement("article");
      bubble.className = "message message-odyssey hefesto-live";
      bubble.dataset.speakerId = "hefesto";
      if (template?.style?.cssText) bubble.style.cssText = template.style.cssText;
      const avatar = template?.querySelector?.(".message-identity")?.cloneNode?.(true);
      if (avatar) bubble.append(avatar);
      const body = document.createElement("p"); body.className = "message-text"; bubble.append(body);
      conversation.append(bubble);
    }
    return bubble;
  }

  function clearLive() { conversation.querySelector?.(".hefesto-live")?.remove(); }

  function paintLive() {
    const job = state.draft?.job;
    if (state.pending) {
      const bubble = statusBubble();
      bubble.querySelector(".message-text").textContent = T.sendFailed();
      bubble.querySelector(".hefesto-actions")?.remove();
      const actions = document.createElement("div"); actions.className = "hefesto-actions";
      actions.append(button(T.retryNow(), () => void send(state.pending.text, state.pending.requestId)));
      bubble.append(actions);
      return;
    }
    if (!job || job.state === "done") { clearLive(); return; }
    const bubble = statusBubble();
    const text = bubble.querySelector(".message-text");
    bubble.querySelector(".hefesto-actions")?.remove();
    if (job.state === "running") {
      const event = job.events?.at(-1) || {};
      text.textContent = state.failures ? T.offline() : event.stage === "simulating" ? T.simulating(event) : T.working();
      bubble.classList?.add?.("hefesto-working");
      if (state.failures) {
        const actions = document.createElement("div"); actions.className = "hefesto-actions";
        actions.append(button(T.retryNow(), () => void poll()));
        bubble.append(actions);
      }
    } else if (job.state === "interrupted") {
      text.textContent = T.interrupted();
      const last = history().at(-1);
      const actions = document.createElement("div"); actions.className = "hefesto-actions";
      if (last?.role === "user") actions.append(button(T.retryTurn(), () => void send(last.text, last.request_id)));
      bubble.append(actions);
    } else {
      clearLive();
    }
  }

  function paintCards() {
    const entries = history();
    for (const stale of conversation.querySelectorAll?.(".hefesto-save") || []) stale.remove();
    const published = state.draft?.published_revision != null;
    let latestChange = null;
    for (const entry of entries) {
      if (entry.role === "assistant" && Array.isArray(entry.changes) && entry.changes.length) latestChange = entry;
    }
    for (const entry of entries) {
      const message = messageFor(entry.request_id);
      if (!message) continue;
      const holder = cardsHolder(message);
      holder.replaceChildren();
      if (entry.role === "case" && entry.case) holder.append(caseBlock(entry.case, true));
      if (entry.role !== "assistant") continue;
      for (const item of entry.cases || []) holder.append(caseBlock(item, false));
      const proposal = changeBlock(entry);
      if (proposal) holder.append(proposal);
      for (const sim of entry.simulations || []) holder.append(simulationBlock(sim, entry));
      const outcome = entry.failed ? null : outcomeBlock(entry);
      if (outcome) holder.append(outcome);
      if (entry === latestChange && !published && !running()) holder.append(publishCard(entry));
      if (entry.failed && !running()) {
        const user = entries.find((row) => row.role === "user" && row.request_id === entry.request_id);
        if (user) holder.append(button(T.retryTurn(), () => void send(user.text)));
      }
    }
    if (published && state.draft?.conversation_state === "example_pending") {
      const confirmation = [...conversation.children].filter((node) => String(node.dataset?.requestId || "").startsWith("hefesto-published-")).at(-1);
      const examples = (latestChange?.example_messages || []).filter((example) =>
        !entries.some((row) => row.role === "case" && row.case?.saved && row.case.message === example));
      if (confirmation && examples.length) {
        cardsHolder(confirmation).append(saveCard(examples));
      }
    }
  }

  // The chat composer is shared: keep Odyssey's own placeholder to give it back on leaving.
  let odysseyPlaceholder = null;

  function paintComposer() {
    if (!state.conversationId) return;
    // Re-read it whenever it is not Hefesto's, so a language change in between is kept.
    if (input.placeholder !== T.placeholder()) odysseyPlaceholder = input.placeholder;
    input.placeholder = T.placeholder();
    input.disabled = running();
    const submit = form.querySelector?.('button[type="submit"], .send-button');
    if (submit) submit.disabled = running();
    if (!vaultChoice) {
      vaultChoice = document.createElement("label");
      vaultChoice.className = "hefesto-vault";
      const box = document.createElement("input"); box.type = "checkbox";
      box.addEventListener("change", () => { state.vault = box.checked; });
      const span = document.createElement("span"); span.textContent = T.vault();
      vaultChoice.append(box, span);
    }
    vaultChoice.querySelector("input").checked = state.vault;
    vaultChoice.querySelector("span").textContent = T.vault();
    if (vaultChoice.parentNode !== form) {
      if (typeof form.prepend === "function") form.prepend(vaultChoice); else form.append(vaultChoice);
    }
  }

  function paint() {
    paintState();
    paintCards();
    paintLive();
    paintComposer();
    conversation.scrollTop = conversation.scrollHeight;
  }

  function schedule(delay) {
    clearTimeout(state.timer);
    if (!state.conversationId) return;
    state.timer = setTimeout(() => void poll(), delay);
  }

  async function poll() {
    const conversationId = state.conversationId;
    if (!conversationId || !state.draft) return;
    try {
      const loaded = await requestNotes({endpoint, operation: "forge_load", payload: {draft_id: state.draft.draft_id}});
      if (state.conversationId !== conversationId) return;
      const wasRunning = running();
      state.failures = 0;
      state.draft = loaded;
      if (wasRunning && !running()) { await display(conversationId); return; }
      paint();
      if (running()) schedule(2500);
    } catch {
      if (state.conversationId !== conversationId) return;
      // A lost connection is not a lost turn: keep the conversation, say so, keep trying.
      state.failures += 1;
      paint();
      schedule(Math.min(15000, 2500 * 2 ** Math.min(state.failures, 3)));
    }
  }

  async function send(raw, requestId = null) {
    const message = String(raw || "").trim();
    if (!message || !state.draft) return false;
    const id = requestId || hefestoRandomId(HEFESTO_PREFIX);
    state.pending = null;
    if (input.value.trim() === message) input.value = "";
    try {
      await requestNotes({endpoint, operation: "forge_turn", payload: {
        draft_id: state.draft.draft_id, expected_revision: state.draft.revision, message,
        language: document.documentElement.lang || "en", request_id: id, use_vault: state.vault,
      }});
    } catch (error) {
      // The turn may or may not have reached the server; resending the same ID is safe.
      state.pending = {text: message, requestId: id, error: error?.message};
      paint();
      return false;
    }
    await display(state.conversationId);
    return true;
  }

  /** Called by the chat view after it drew the thread's messages: Hefesto's own thread, or any
   * conversation whose agent is Hefesto, with the draft bound to it. */
  async function open(conversationId, draftId = hefestoDraftIdOf(conversationId)) {
    detach();
    if (!draftId) return;
    state.conversationId = conversationId;
    state.draftId = draftId;
    paintComposer();
    try {
      state.draft = await requestNotes({endpoint, operation: "forge_load", payload: {draft_id: draftId}});
    } catch {
      if (state.conversationId !== conversationId) return;
      state.draft = {draft_id: draftId, history: [], job: {state: "running", events: []}};
      state.failures = 1;
      paint();
      schedule(5000);
      return;
    }
    if (state.conversationId !== conversationId) return;
    paint();
    if (running()) schedule(2500);
  }

  function detach() {
    clearTimeout(state.timer);
    state.timer = null;
    state.conversationId = null;
    state.draftId = null;
    state.draft = null;
    state.failures = 0;
    state.pending = null;
    vaultChoice?.remove();
    conversation.querySelector?.(".hefesto-state")?.remove();
    if (odysseyPlaceholder !== null) input.placeholder = odysseyPlaceholder;
    odysseyPlaceholder = null;
    input.disabled = false;
    const submit = form.querySelector?.('button[type="submit"], .send-button');
    if (submit) submit.disabled = false;
  }

  async function begin() {
    return requestNotes({endpoint, operation: "forge_begin", payload: {draft_id: hefestoRandomId("forge-"), scope: {kind: "evolve"}}});
  }

  /** «Improve with Hefesto» on an answer: a new Hefesto conversation with that case attached. */
  async function openCase({request_id: requestId, conversation_id: conversationId = "main"} = {}) {
    const draft = await begin();
    const thread = draft.conversation_id ?? `${HEFESTO_PREFIX}${draft.draft_id}`;
    try {
      await requestNotes({endpoint, operation: "forge_case", payload: {
        draft_id: draft.draft_id, expected_revision: draft.revision, request_id: requestId, conversation_id: conversationId,
      }});
    } catch {
      // The conversation still opens; it says the case could not be read.
      await display(thread);
      note(statusBubble(), L({es: "No se ha podido leer ese caso. Puedes contarle a Hefesto qué pasó.", ca: "No s’ha pogut llegir aquest cas. Pots explicar a Hefest què va passar.", fr: "Impossible de lire ce cas. Vous pouvez raconter à Héphaïstos ce qui s’est passé.", en: "That case could not be read. You can tell Hephaestus what happened."}));
      return;
    }
    await display(thread);
  }

  /** «Hablar con Hefesto» (Edgar, 25/12/2026): always a new, empty schema conversation. Earlier
   * conversations and drafts are untouched and stay in the history. */
  async function openNew() {
    const draft = await begin();
    await display(draft.conversation_id ?? `${HEFESTO_PREFIX}${draft.draft_id}`);
  }

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && state.conversationId && (running() || state.failures)) void poll();
  });

  return {isThread: isHefestoThread, open, detach, attachedTo: () => state.conversationId, follow: () => poll(), send: (text) => send(text), openCase, openNew, running};
}

// «Review result» threads (design approved 21/12/2026): the case card shown at the top of a review
// conversation. Everything here is presentation of the actor's own history; IDs stay in data
// attributes for navigation and are never shown.

export const REVIEW_PREFIX = "review-";

export function isReviewThread(conversationId) {
  return typeof conversationId === "string" && conversationId.startsWith(REVIEW_PREFIX);
}

/** The review's visible title, e.g. «Revisión: viaje a Madrid». */
export function reviewTitle(review, t) {
  return t("review.title", {title: review?.title || t("feed.new")});
}

function formatDate(value, locale) {
  const parsed = Date.parse(value ?? "");
  if (!Number.isFinite(parsed)) return "";
  try {
    return new Intl.DateTimeFormat(locale, {dateStyle: "medium", timeStyle: "short"}).format(new Date(parsed));
  } catch {
    return new Date(parsed).toISOString();
  }
}

function element(document, tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/**
 * The persistent case card of a review thread.
 * `onOpenSource()` goes back to the reviewed message; `onOpenNote(noteId)` opens an affected
 * note; `onState(state)` closes or reopens the review.
 */
export function createReviewCard({document, review, t, locale = "es", onOpenSource, onOpenNote, onState}) {
  const card = element(document, "section", `review-case review-${review.state === "closed" ? "closed" : "open"}`);
  card.setAttribute("aria-label", t("review.caseLabel"));
  const header = element(document, "div", "review-case-header");
  header.append(element(document, "h2", "review-case-title", t("review.caseLabel")));
  const state = element(document, "span", "review-state", t(`review.state.${review.state === "closed" ? "closed" : "open"}`));
  header.append(state);
  card.append(header);
  const caseData = review.case;
  if (!caseData) {
    card.append(element(document, "p", "review-case-missing", t("review.caseUnavailable")));
  } else {
    const when = formatDate(caseData.created_at, locale);
    if (when) card.append(element(document, "p", "review-case-date", when));
    const asked = element(document, "blockquote", "review-case-message", caseData.message);
    card.append(element(document, "p", "review-case-label", t("review.youWrote")), asked);
    if (caseData.answer) {
      card.append(element(document, "p", "review-case-label", t("review.odysseyAnswered")),
        element(document, "p", "review-case-answer", caseData.answer));
    }
    const affected = caseData.affected ?? {total: 0, notes: []};
    if (affected.total > 0) {
      card.append(element(document, "p", "review-case-label", t("review.affectedNotes", {count: affected.total})));
      const list = element(document, "ul", "review-case-notes");
      for (const note of affected.notes ?? []) {
        const item = element(document, "li");
        const open = element(document, "button", "review-case-note", note.name);
        open.type = "button";
        open.dataset.noteId = note.note_id;
        open.addEventListener("click", () => onOpenNote?.(note.note_id));
        item.append(open);
        list.append(item);
      }
      if (list.children?.length) card.append(list);
    }
    const diagnostics = caseData.diagnostics ?? {};
    const explanations = diagnostics.explanations ?? [];
    const stages = diagnostics.stages ?? [];
    if (explanations.length || stages.length || caseData.runtime_version) {
      const details = element(document, "details", "review-case-technical");
      details.append(element(document, "summary", "", t("review.technical")));
      for (const row of explanations) {
        details.append(element(document, "p", "review-case-explanation", `${row.stage ? `${row.stage}: ` : ""}${row.explanation}`));
      }
      if (stages.length) {
        details.append(element(document, "p", "review-case-stages",
          stages.map((row) => `${row.name} → ${row.outcome}${row.tools?.length ? ` (${row.tools.join(", ")})` : ""}`).join(" · ")));
      }
      if (caseData.runtime_version) details.append(element(document, "p", "review-case-version", t("review.version", {version: caseData.runtime_version})));
      card.append(details);
    }
  }
  const actions = element(document, "div", "review-case-actions");
  const back = element(document, "button", "review-case-source", t("review.openOriginal"));
  back.type = "button";
  back.addEventListener("click", () => onOpenSource?.());
  const closed = review.state === "closed";
  const toggle = element(document, "button", "review-case-toggle", t(closed ? "review.reopen" : "review.close"));
  toggle.type = "button";
  toggle.addEventListener("click", () => onState?.(closed ? "open" : "closed"));
  actions.append(back, toggle);
  card.append(actions);
  return card;
}

const FOLLOW_UP_SHOWN = ["pending", "resolved", "closed"];

/** The accessible sentence for a conversation's follow-up, or null when it cannot be shown. */
export function followUpLabel(followUp, t) {
  if (!FOLLOW_UP_SHOWN.includes(followUp?.state)) return null;
  const parts = [t("followUp.label", {state: t(`followUp.state.${followUp.state}`)})];
  const references = Number.isInteger(followUp.pending_references) ? followUp.pending_references : 0;
  const groups = Number.isInteger(followUp.pending_groups) ? followUp.pending_groups : 0;
  if (references) parts.push(t(references === 1 ? "followUp.reference" : "followUp.references", {count: references}));
  if (groups) parts.push(t(groups === 1 ? "followUp.group" : "followUp.groups", {count: groups}));
  for (const reason of followUp.reasons ?? []) if (["turn", "agent"].includes(reason)) parts.push(t(`followUp.reason.${reason}`));
  return parts.join(" · ");
}

/** A small follow-up mark: amber ring pending, green check resolved, green lock closed. */
export function createFollowUpMark(documentImpl, followUp, t) {
  const label = followUpLabel(followUp, t);
  if (!label) return null;
  const mark = documentImpl.createElement("span");
  mark.className = `follow-up-mark is-${followUp.state}`;
  mark.dataset.followUp = followUp.state;
  mark.setAttribute("role", "img");
  mark.setAttribute("aria-label", label);
  mark.title = label;
  return mark;
}

/**
 * The follow-up in the conversation list: a small clickable badge with its colour and a word
 * (amber «Pendiente», green «Resuelto» or «Cerrado»), never colour alone. It opens the thread.
 */
export function createFollowUpBadge(documentImpl, followUp, t, onOpen) {
  const label = followUpLabel(followUp, t);
  if (!label) return null;
  const badge = documentImpl.createElement("button");
  badge.type = "button";
  badge.className = `follow-up-badge is-${followUp.state}`;
  badge.dataset.followUp = followUp.state;
  badge.setAttribute("aria-label", label);
  badge.title = label;
  const mark = documentImpl.createElement("span");
  mark.className = `follow-up-mark is-${followUp.state}`;
  mark.setAttribute("aria-hidden", "true");
  const text = documentImpl.createElement("span");
  text.className = "follow-up-badge-text";
  text.textContent = t(`followUp.state.${followUp.state}`);
  badge.append(mark, text);
  if (typeof onOpen === "function") badge.addEventListener("click", () => onOpen());
  return badge;
}

/**
 * The follow-up control at the top right of a thread: its mark opens a small menu to see what is
 * still pending, and to close or reopen the follow-up. Closing confirms no reference.
 */
export function createFollowUpControl({document: documentImpl, followUp, t, onState, onShowPending}) {
  const label = followUpLabel(followUp, t);
  if (!label) return null;
  const root = documentImpl.createElement("div");
  root.className = "follow-up-control";
  const toggle = documentImpl.createElement("button");
  toggle.type = "button";
  toggle.className = `follow-up-toggle is-${followUp.state}`;
  toggle.dataset.followUp = followUp.state;
  toggle.setAttribute("aria-label", label);
  toggle.setAttribute("aria-haspopup", "true");
  toggle.setAttribute("aria-expanded", "false");
  toggle.title = label;
  const menu = documentImpl.createElement("div");
  menu.className = "follow-up-menu";
  menu.setAttribute("role", "group");
  menu.setAttribute("aria-label", t("followUp.menu"));
  menu.hidden = true;
  const summary = documentImpl.createElement("p");
  summary.className = "follow-up-summary";
  summary.textContent = label;
  menu.append(summary);
  const close = () => { menu.hidden = true; toggle.setAttribute("aria-expanded", "false"); };
  if (followUp.pending_references > 0 && typeof onShowPending === "function") {
    const show = documentImpl.createElement("button");
    show.type = "button";
    show.className = "follow-up-show";
    show.textContent = t("followUp.showPending");
    show.addEventListener("click", () => { close(); onShowPending(); });
    menu.append(show);
  }
  const next = followUp.state === "closed" ? "open" : "closed";
  if (typeof onState === "function" && (next === "open" || followUp.state === "pending" || followUp.state === "resolved")) {
    const action = documentImpl.createElement("button");
    action.type = "button";
    action.className = "follow-up-state";
    action.textContent = t(next === "closed" ? "followUp.close" : "followUp.reopen");
    action.addEventListener("click", async () => {
      action.disabled = true;
      try { await onState(next); } finally { action.disabled = false; close(); }
    });
    menu.append(action);
    if (next === "closed" && (followUp.pending_references > 0 || followUp.pending_groups > 0)) {
      const note = documentImpl.createElement("p");
      note.className = "follow-up-note";
      note.textContent = t("followUp.closeNote");
      menu.append(note);
    }
  }
  toggle.addEventListener("click", () => {
    menu.hidden = !menu.hidden;
    toggle.setAttribute("aria-expanded", String(!menu.hidden));
    if (!menu.hidden) menu.querySelector?.("button")?.focus?.();
  });
  root.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !menu.hidden) { close(); toggle.focus?.(); }
  });
  root.append(toggle, menu);
  return root;
}

// Olimpo (phase 1, 22/12/2026): read-only catalogue of Odyssey's native agents and the place where
// personal agents will live. Visible identity only: no agent, prompt, model or persisted ID changes.
// Design: docs/architecture/olimpo-agents.md.

// Order follows the user's journey: write and find (Hermes), remember, time, see, help, shape, create.
// `speaker` is the persisted conversational ID (only when one exists); `realm` is the surface a god
// governs. The sheet's action derives from these data alone: talk through the existing @mention when
// the speaker is addressable, open the realm otherwise, and «coming soon» when neither exists yet.
export const NATIVE_AGENTS = Object.freeze([
  {id: "hermes", portrait: "odyssey", icon: "chat", speaker: "odyssey"},
  {id: "hades", portrait: "hades", icon: "notes", realm: "notes"},
  {id: "cronos", portrait: "cronos", icon: "calendar", realm: "calendar"},
  {id: "iris", portrait: "iris", icon: "insights", realm: "insights"},
  {id: "atenea", portrait: "athena_guide", icon: "info", speaker: "athena_guide"},
  {id: "hefesto", portrait: "hefesto", icon: "edit", speaker: "hefesto"},
  {id: "gaia", portrait: "gaia", icon: "gaia", creates: true},
  // Mnemósine (26/12/2026): her sheet holds her own panel (opt-in, frequency, messages); since
  // 27/12 she also talks when addressed. Talking and enabling her automation are separate.
  {id: "mnemosyne", portrait: "mnemosyne", icon: "info", speaker: "mnemosyne", panel: "mnemosyne"},
].map(Object.freeze));

// Native templates of personal agents (Quirón v1, 28/12/2026): activate from its fixed profile
// and explicit permissions consent; it then runs on the generic personal-agent engine.
export const PERSONAL_AGENTS = Object.freeze([
  {id: "quiron", portrait: "quiron", icon: "info", personal: true, template: "quiron"},
].map(Object.freeze));


/** What the sheet can offer for an agent: a direct thread, its realm, or nothing yet. */
export function olimpoAction(agent) {
  if (agent?.speaker && ADDRESSABLE_AGENTS.includes(agent.speaker)) return {kind: "talk", speaker: agent.speaker};
  if (agent?.realm) return {kind: "realm", surface: agent.realm};
  if (agent?.creates) return {kind: "create"};
  if (agent?.panel) return {kind: "panel"};
  if (agent?.template) return {kind: "activate", template: agent.template};
  return {kind: "soon"};
}

let openOlimpoAgent = null;

function portraitFigure(agent, documentImpl) {
  const figure = documentImpl.createElement("div");
  figure.className = "olimpo-portrait";
  // The approved card composition (3:4), cropped by CSS to the square card around the face.
  const source = portraitUrl(agent.portrait, {card: true});
  if (source) {
    const image = documentImpl.createElement("img");
    image.className = "olimpo-portrait-image";
    image.src = source; image.alt = ""; image.decoding = "async";
    image.width = 480; image.height = 640;
    figure.append(image);
  } else {
    figure.classList.add("olimpo-portrait-pending");
    figure.append(createIcon(agent.icon, documentImpl));
  }
  return figure;
}

// A template the server serves without an entry in this registry is shown with the server's own
// name and description (#190): a new template appears in Olimpo without changing the page.
const hasText = (key) => t(key) !== key;
function agentName(agent) {
  const key = `olimpo.agent.${agent.id}.name`;
  return !hasText(key) && agent.served ? agent.served.name : t(key);
}
function agentRole(agent) {
  const key = `olimpo.agent.${agent.id}.role`;
  return !hasText(key) && agent.served ? agent.served.description : t(key);
}

/** The person's instances of a native template (#177: several may be active). */
function instancesOf(archetype) {
  return (olimpoPersonal.agents ?? []).filter((item) => archetype?.template && item.template_id === archetype.template);
}

/** The scope part of an instance's label («Quirón · Aprender cerámica» → «Aprender cerámica»). */
export function instanceScopeText(agent) {
  // The server names the scope part (#177 review); older answers carry only the label.
  if (typeof agent?.scope_label === "string") return agent.scope_label;
  const label = typeof agent?.label === "string" ? agent.label : "";
  const prefix = `${agent?.name ?? ""} · `;
  return label.startsWith(prefix) ? label.slice(prefix.length) : "";
}

/** The page's language, as the agent chat already sends it (Olimpo shows texts in it). */
function pageLanguage() {
  const lang = globalThis.document?.documentElement?.lang;
  return typeof lang === "string" && lang ? lang.slice(0, 2) : "es";
}

/** The archetypes Olimpo offers: the server's templates when known (each presented by the
 * registry when it has an entry, else by the server's texts and portrait); the registry until then. */
function offeredArchetypes() {
  const served = olimpoPersonal.templates;
  if (!Array.isArray(served)) return PERSONAL_AGENTS;
  return served.map((template) => {
    const known = PERSONAL_AGENTS.find((agent) => agent.template === template.template_id);
    const portrait = template.portrait?.kind === "native" ? template.portrait.id : null;
    return Object.freeze({...(known ?? {id: template.template_id, portrait, icon: "info", personal: true, template: template.template_id}), served: template});
  });
}

function olimpoAgents() { return [...NATIVE_AGENTS, ...offeredArchetypes()]; }

function agentCard(agent, documentImpl, onOpen, count = 0) {
  const card = documentImpl.createElement("article");
  card.className = "olimpo-card";
  card.dataset.agent = agent.id;
  const badge = documentImpl.createElement("span");
  badge.className = "olimpo-badge";
  badge.textContent = t(agent.soon ? "olimpo.soonBadge" : agent.personal ? "olimpo.personalBadge" : "olimpo.native");
  const label = documentImpl.createElement("div"); label.className = "olimpo-label";
  const name = documentImpl.createElement("h3"); name.textContent = agentName(agent);
  const role = documentImpl.createElement("p"); role.textContent = agentRole(agent);
  label.append(name, role);
  // #190: one portrait per template; its instances live inside its sheet, counted here.
  if (count) label.append(element(documentImpl, "span", "olimpo-card-count",
    count === 1 ? t("olimpo.archetype.countOne") : t("olimpo.archetype.count", {count})));
  // An optional longer description is the card's tooltip and accessible text.
  const descriptionKey = `olimpo.agent.${agent.id}.description`;
  const description = t(descriptionKey);
  if (description && description !== descriptionKey) {
    card.title = description;
    card.setAttribute("aria-description", description);
  }
  // The whole card opens the agent's sheet (a stretched button keeps the heading semantics).
  const open = documentImpl.createElement("button");
  open.type = "button"; open.className = "olimpo-card-open";
  open.setAttribute("aria-label", t("olimpo.sheet.open", {name: agentName(agent)}));
  open.addEventListener("click", () => onOpen(agent));
  card.append(portraitFigure(agent, documentImpl), badge, label, open);
  return card;
}

function sheetList(documentImpl, key) {
  const text = t(key);
  if (!text || text === key) return null;
  const list = documentImpl.createElement("ul");
  for (const item of text.split("|")) {
    const entry = documentImpl.createElement("li"); entry.textContent = item; list.append(entry);
  }
  return list;
}

function sheetSection(documentImpl, titleKey, content, kind) {
  if (!content) return null;
  const block = documentImpl.createElement("section");
  block.className = "olimpo-sheet-section"; block.dataset.section = kind;
  const heading = documentImpl.createElement("h3"); heading.textContent = t(titleKey);
  if (typeof content === "string") {
    const paragraph = documentImpl.createElement("p"); paragraph.textContent = content; content = paragraph;
  }
  block.append(heading, content);
  return block;
}

/** Generic, read-only agent sheet: works for native and (future) personal agents alike. */
function agentSheet(agent, documentImpl, onBack, rerender = () => {}, onOpenInstance = null) {
  const sheet = documentImpl.createElement("article");
  sheet.className = "olimpo-sheet"; sheet.dataset.agent = agent.id;
  const back = documentImpl.createElement("button");
  back.type = "button"; back.className = "olimpo-sheet-back";
  back.append(createIcon("chevron-left", documentImpl));
  const backLabel = documentImpl.createElement("span"); backLabel.textContent = t("olimpo.sheet.back");
  back.append(backLabel);
  back.addEventListener("click", onBack);
  const head = documentImpl.createElement("header"); head.className = "olimpo-sheet-head";
  const portrait = portraitFigure(agent, documentImpl); portrait.classList.add("olimpo-sheet-portrait");
  const titles = documentImpl.createElement("div"); titles.className = "olimpo-sheet-titles";
  const name = documentImpl.createElement("h2"); name.textContent = agentName(agent);
  const role = documentImpl.createElement("p"); role.className = "olimpo-sheet-role"; role.textContent = agentRole(agent);
  const badge = documentImpl.createElement("span"); badge.className = "olimpo-sheet-badge";
  badge.textContent = t(agent.soon ? "olimpo.soonBadge" : agent.personal ? "olimpo.personalBadge" : "olimpo.native");
  titles.append(badge, name, role);
  const action = olimpoAction(agent);
  const button = documentImpl.createElement("button");
  if (action.kind === "panel") button.hidden = true; // the panel below is the action
  button.type = "button"; button.className = "olimpo-sheet-action"; button.dataset.action = action.kind;
  if (action.kind === "soon") {
    button.disabled = true; button.setAttribute("aria-disabled", "true");
    button.textContent = t("olimpo.sheet.soon");
  } else {
    button.append(createIcon(action.kind === "talk" ? "chat" : agent.icon, documentImpl));
    const label = documentImpl.createElement("span");
    label.textContent = action.kind === "create" ? t(`olimpo.sheet.${agent.id}.action`)
      : action.kind === "activate" ? t(instancesOf(agent).length ? "olimpo.sheet.addInstance" : "olimpo.sheet.activate", {name: agentName(agent)})
      : t(action.kind === "talk" ? "olimpo.sheet.talk" : "olimpo.sheet.openRealm", {name: agentName(agent)});
    button.append(label);
    button.addEventListener("click", () => documentImpl.dispatchEvent(new CustomEvent("odyssey:olimpo-action", {detail: {...action}})));
  }
  const instances = agent.template ? instancesOf(agent) : [];
  // #190: with instances, «add another» sits at the end of their list, inside this sheet.
  if (!instances.length) titles.append(button);
  head.append(portrait, titles);
  const can = sheetList(documentImpl, `olimpo.sheet.${agent.id}.can`);
  const notYet = documentImpl.createElement("p"); notYet.textContent = t("olimpo.sheet.notYet");
  const body = [
    instances.length ? instanceList(instances, documentImpl, onOpenInstance, button) : null,
    agent.panel === "mnemosyne" ? mnemosynePanel(documentImpl, {request: olimpoPersonal.request, rerender, devicePush: olimpoPersonal.devicePush}) : null,
    sheetSection(documentImpl, "olimpo.sheet.odyssey", t(`olimpo.sheet.${agent.id}.about`), "odyssey"),
    sheetSection(documentImpl, "olimpo.sheet.memory", t(`olimpo.sheet.${agent.id}.memory`), "memory"),
    sheetSection(documentImpl, "olimpo.sheet.can", can ?? notYet, "can"),
    sheetSection(documentImpl, "olimpo.sheet.later", sheetList(documentImpl, `olimpo.sheet.${agent.id}.later`), "later"),
    sheetSection(documentImpl, "olimpo.sheet.myth", t(`olimpo.sheet.${agent.id}.myth`), "myth"),
  ].filter(Boolean);
  sheet.append(back, head, ...body);
  return sheet;
}

/** #190: a template's instances, compact (portrait, alias or scope, description), each opening
 * its own sheet; the template's action adds another. */
function instanceList(instances, documentImpl, onOpen, addButton) {
  const block = element(documentImpl, "section", "olimpo-sheet-section olimpo-instances");
  block.dataset.section = "instances";
  block.append(element(documentImpl, "h3", "", t("olimpo.instances")));
  const list = element(documentImpl, "ul", "olimpo-instance-list");
  for (const agent of instances) {
    const item = element(documentImpl, "li", "");
    const row = element(documentImpl, "button", "olimpo-instance-row"); row.type = "button";
    row.dataset.agentId = agent.agent_id;
    const avatar = personalPortrait(agent, documentImpl); avatar.classList.add("olimpo-instance-avatar");
    const words = element(documentImpl, "span", "olimpo-instance-words");
    words.append(element(documentImpl, "strong", "", instanceScopeText(agent) || agent.label || agent.name),
      element(documentImpl, "span", "olimpo-instance-description", agent.description || ""));
    row.append(avatar, words);
    row.addEventListener("click", () => onOpen?.(agent));
    item.append(row);
    list.append(item);
  }
  addButton.classList.add("olimpo-instance-add");
  block.append(list, addButton);
  return block;
}

// Olimpo phase 2 (23/12/2026): personal agents with Gaia. Everything is a definition and a simulation:
// nothing here runs an agent, calls a specialist or touches notes. Design: docs/architecture/agent-capabilities.md.
const olimpoPersonal = {agents: null, capabilities: [], templates: null, loading: false, error: null, request: null, notice: null, devicePush: null, loadedAt: 0};
const PERSONAL_REFRESH_MS = 30000;
let openPersonalAgent = null;
let openGaia = null; // {draft, sending, error, pendingPermissions}
const personalView = new Map(); // agent_id → "today" | "settings" (#190)

function newClientId(prefix) {
  const bytes = new Uint8Array(8);
  globalThis.crypto?.getRandomValues?.(bytes);
  const random = [...bytes].map((value) => value.toString(16).padStart(2, "0")).join("") || String(Date.now());
  return `${prefix}-${random}`;
}

function capabilityName(id) { return t(`capability.${id}.name`); }

function personalPortrait(agent, documentImpl) {
  if (agent?.portrait?.kind === "native" && portraitUrl(agent.portrait.id)) {
    const native = element(documentImpl, "div", "olimpo-portrait personal-portrait personal-portrait-native");
    const image = documentImpl.createElement("img");
    image.className = "olimpo-portrait-image";
    image.src = portraitUrl(agent.portrait.id, {card: true}); image.alt = ""; image.decoding = "async";
    native.append(image);
    return native;
  }
  const figure = element(documentImpl, "div", `olimpo-portrait personal-portrait accent-${agent?.portrait?.accent ?? "sage"}`);
  const initial = element(documentImpl, "span", "personal-initial", (agent?.name || "?").trim().charAt(0).toUpperCase() || "?");
  initial.setAttribute("aria-hidden", "true");
  figure.append(initial);
  return figure;
}

function personalCard(agent, documentImpl, onOpen) {
  const card = element(documentImpl, "article", "olimpo-card olimpo-personal-card");
  card.dataset.agentId = agent.agent_id;
  const badge = element(documentImpl, "span", "olimpo-badge", t("personal.badge"));
  const label = element(documentImpl, "div", "olimpo-label");
  const scope = instanceScopeText(agent);
  label.append(element(documentImpl, "h3", "", agent.name));
  // #177: an instance of a template is told apart by its scope (alias or root), never by order.
  if (scope) label.append(element(documentImpl, "p", "olimpo-instance-scope", scope));
  else label.append(element(documentImpl, "p", "", agent.description || ""));
  const open = element(documentImpl, "button", "olimpo-card-open");
  open.type = "button";
  open.setAttribute("aria-label", t("olimpo.sheet.open", {name: agent.label || agent.name}));
  open.addEventListener("click", () => onOpen(agent));
  card.append(personalPortrait(agent, documentImpl), badge, label, open);
  return card;
}

function newAgentCard(documentImpl, onCreate) {
  const card = element(documentImpl, "button", "olimpo-card olimpo-new");
  card.type = "button";
  const enabled = typeof onCreate === "function";
  if (enabled) card.addEventListener("click", onCreate);
  else { card.disabled = true; card.setAttribute("aria-disabled", "true"); }
  card.title = t(enabled ? "olimpo.new.ready" : "olimpo.new.hint");
  const plus = element(documentImpl, "span", "olimpo-plus"); plus.append(createIcon("plus", documentImpl));
  card.append(plus, element(documentImpl, "strong", "", t("olimpo.new.title")),
    element(documentImpl, "span", "olimpo-soon", t(enabled ? "olimpo.new.action" : "olimpo.new.soon")));
  return card;
}

/** The page's Olimpo requests. Another request function is another page (or account): what
 * was loaded through the previous one is not kept. */
function useOlimpoRequest(request) {
  if (typeof request !== "function" || request === olimpoPersonal.request) return;
  const switched = olimpoPersonal.request !== null;
  olimpoPersonal.request = request;
  if (!switched) return;
  Object.assign(olimpoPersonal, {agents: null, templates: null, loadedAt: 0, loading: false});
  threadAgents.clear(); personalView.clear();
}

async function olimpoCall(operation, payload) {
  if (!olimpoPersonal.request) throw new Error("Olimpo requests are unavailable");
  return olimpoPersonal.request(operation, payload);
}

async function loadPersonalAgents(rerender) {
  if (olimpoPersonal.loading || !olimpoPersonal.request) return;
  olimpoPersonal.loading = true;
  try {
    const result = await olimpoCall("olimpo_agents", {language: pageLanguage()});
    olimpoPersonal.agents = result.agents;
    olimpoPersonal.capabilities = result.capabilities;
    olimpoPersonal.templates = Array.isArray(result.templates) ? result.templates : null;
    olimpoPersonal.error = null;
  } catch {
    // A failed background refresh keeps the list on screen; only a first load shows none.
    olimpoPersonal.agents ??= [];
    olimpoPersonal.error = t("personal.error");
  } finally {
    olimpoPersonal.loading = false;
    olimpoPersonal.loadedAt = Date.now();
  }
  rerender();
}

function backButton(documentImpl, onBack) {
  const back = element(documentImpl, "button", "olimpo-sheet-back");
  back.type = "button";
  back.append(createIcon("chevron-left", documentImpl), element(documentImpl, "span", "", t("olimpo.sheet.back")));
  back.addEventListener("click", onBack);
  return back;
}

function field(documentImpl, key, value, {multiline = false, max} = {}) {
  const wrap = element(documentImpl, "label", "gaia-field");
  wrap.append(element(documentImpl, "span", "gaia-field-label", t(`gaia.field.${key}`)));
  const input = element(documentImpl, multiline ? "textarea" : "input", "gaia-input");
  if (!multiline) input.type = "text";
  input.name = key; input.value = value ?? "";
  if (max) input.maxLength = max;
  wrap.append(input);
  return {wrap, input};
}

/** #177: the root of an instance — a note the person already has, or a new one defined with
 * the agent in its conversation (created only through its confirmed proposal). */
function scopeChooser(documentImpl, {name, candidates, current, onChange, legend = true}) {
  const block = element(documentImpl, "fieldset", "instance-scope-chooser");
  if (legend) block.append(element(documentImpl, "legend", "gaia-field-label", t("instance.scope")));
  block.append(element(documentImpl, "p", "gaia-hint", t("instance.scopeHint", {name})));
  const group = `instance-root-${Math.random().toString(36).slice(2, 8)}`;
  const option = (value, text, detail = null) => {
    const label = element(documentImpl, "label", "instance-root-option");
    const radio = element(documentImpl, "input"); radio.type = "radio"; radio.name = group; radio.value = value ?? "";
    radio.dataset.root = value ?? "new";
    radio.checked = (current ?? null) === (value ?? null);
    radio.addEventListener("change", () => { if (radio.checked) onChange(value ?? null); });
    label.append(radio, element(documentImpl, "span", "", text));
    if (detail) label.append(element(documentImpl, "small", "instance-root-detail", detail));
    return label;
  };
  if (candidates === null) {
    // They cannot be listed now: never «you have no goals» (#191 final review).
    block.append(element(documentImpl, "p", "gaia-hint instance-candidates-unavailable", t("instance.candidatesUnavailable")));
  } else if (candidates.length) {
    block.append(element(documentImpl, "p", "instance-root-heading", t("instance.rootExisting")));
    for (const row of candidates) block.append(option(row.id, row.name));
  } else block.append(element(documentImpl, "p", "gaia-hint", t("instance.noCandidates")));
  block.append(option(null, t("instance.rootNew", {name})));
  return block;
}

function aliasField(documentImpl, value, onInput) {
  const wrap = element(documentImpl, "label", "gaia-field instance-alias");
  wrap.append(element(documentImpl, "span", "gaia-field-label", t("instance.alias")));
  const input = element(documentImpl, "input", "gaia-input"); input.type = "text"; input.name = "alias";
  input.maxLength = 40; input.value = value ?? ""; input.placeholder = t("instance.aliasHint");
  input.addEventListener("input", () => onInput(input.value));
  wrap.append(input);
  return {wrap, input};
}

function modeSelect(documentImpl, capability, current, allowed = capability.modes) {
  const select = element(documentImpl, "select", "gaia-mode");
  select.name = capability.id;
  select.setAttribute("aria-label", capabilityName(capability.id));
  for (const mode of allowed) {
    const option = element(documentImpl, "option", "", t(`capability.mode.${mode}`));
    option.value = mode; option.selected = mode === current;
    select.append(option);
  }
  select.value = current;
  return select;
}

function kindLabel(capability) {
  if (capability.kind !== "delegation") return t("capability.kind.tool");
  return t("capability.kind.delegation", {name: speakerIdentity(capability.specialist).name});
}

function decisionText(row) {
  const parts = [t(`capability.decision.${row.decision}`)];
  if (row.separate_approval) parts.push(t("capability.approval", {what: t(`capability.approval.${row.separate_approval}`)}));
  if (row.executor_exists === false && row.decision !== "not_granted") parts.push(t("capability.noExecutor"));
  return parts.join(" ");
}

/** Gaia's panel: her chat thread beside the agent's live profile, permissions, simulation and consent. */
function gaiaPanel(state, documentImpl, rerender, onBack) {
  const draft = state.draft;
  const nativeTemplate = Boolean(draft.template_id);
  const panel = element(documentImpl, "article", "gaia-panel");
  panel.dataset.draftId = draft.draft_id;
  if (nativeTemplate) panel.dataset.nativeTemplate = draft.template_id;
  const head = element(documentImpl, "header", "gaia-head");
  if (nativeTemplate) {
    head.append(element(documentImpl, "h2", "", t("agentTemplate.activateTitle", {name: draft.definition.name})));
    head.append(element(documentImpl, "p", "gaia-hint", t("agentTemplate.activateHint")));
  } else {
    head.append(createSpeakerAvatarFor("gaia", documentImpl), element(documentImpl, "h2", "",
      draft.agent_id ? t("gaia.editTitle", {name: draft.definition.name}) : t("gaia.title")));
  }
  const editable = draft.state === "drafting";
  const call = async (operation, payload, after) => {
    state.error = null; state.sending = true; rerender();
    try {
      const result = await olimpoCall(operation, {draft_id: draft.draft_id, expected_revision: state.draft.revision, ...payload});
      state.draft = {...result.draft, name_suggestions: result.draft.name_suggestions ?? state.draft.name_suggestions ?? []};
      after?.(result);
    } catch {
      state.error = t("gaia.error");
    } finally {
      state.sending = false; rerender();
    }
  };

  // Only personal-agent creation and editing use Gaia's conversation.
  const chat = nativeTemplate ? null : element(documentImpl, "section", "gaia-chat");
  if (chat) {
  chat.setAttribute("role", "log");
  chat.setAttribute("aria-live", "polite");
  const bubble = (role, text) => {
    const item = element(documentImpl, "div", `gaia-bubble gaia-${role}`);
    if (role === "assistant") item.append(createSpeakerAvatarFor("gaia", documentImpl));
    item.append(element(documentImpl, "p", "", text));
    return item;
  };
  chat.append(bubble("assistant", t("gaia.welcome")));
  for (const row of draft.history ?? []) if (["user", "assistant"].includes(row.role)) chat.append(bubble(row.role, row.text));
  if (state.sending) chat.append(element(documentImpl, "p", "gaia-thinking", t("gaia.thinking")));
  if (state.error) { const error = element(documentImpl, "p", "gaia-error", state.error); error.setAttribute("role", "alert"); chat.append(error); }
  if (editable) {
    const form = element(documentImpl, "form", "gaia-composer");
    const input = element(documentImpl, "textarea", "gaia-input");
    input.name = "message"; input.placeholder = t("gaia.placeholder"); input.setAttribute("aria-label", t("gaia.placeholder"));
    input.maxLength = 4000;
    const send = element(documentImpl, "button", "gaia-send", t("gaia.send"));
    send.type = "submit"; send.disabled = Boolean(state.sending);
    form.append(input, send);
    form.addEventListener("submit", (event) => {
      event.preventDefault?.();
      const message = input.value.trim();
      if (!message || state.sending) return;
      void call("gaia_turn", {message, request_id: newClientId("gaia"), language: documentImpl.documentElement?.lang || "es"});
    });
    chat.append(form);
  }
  }

  // The agent's profile as it stands: the person's own edits are the source of truth.
  const sheet = element(documentImpl, "section", "gaia-sheet");
  sheet.append(element(documentImpl, "h3", "", t("gaia.sheet")));
  const preview = personalPortrait(draft.definition, documentImpl);
  preview.classList.add("gaia-portrait-preview");
  sheet.append(preview);
  const fields = {
    name: field(documentImpl, "name", draft.definition.name, {max: 60}),
    description: field(documentImpl, "description", draft.definition.description, {max: 280}),
    mission: field(documentImpl, "mission", draft.definition.mission, {multiline: true, max: 600}),
    instructions: field(documentImpl, "instructions", draft.definition.instructions, {multiline: true, max: 4000}),
  };
  if (nativeTemplate) {
    for (const key of ["name", "description", "mission", "instructions"]) {
      sheet.append(element(documentImpl, "h4", "gaia-field-label", t(`gaia.field.${key}`)));
      sheet.append(element(documentImpl, "p", "agent-template-definition", draft.definition[key]));
    }
  } else sheet.append(fields.name.wrap);
  const suggestions = (draft.name_suggestions ?? []).filter(Boolean);
  if (suggestions.length && editable) {
    const chips = element(documentImpl, "div", "gaia-suggestions");
    chips.append(element(documentImpl, "span", "gaia-field-label", t("gaia.suggestions")));
    for (const name of suggestions) {
      const chip = element(documentImpl, "button", "gaia-chip", name);
      chip.type = "button";
      chip.addEventListener("click", () => { fields.name.input.value = name; });
      chips.append(chip);
    }
    sheet.append(chips);
  }
  if (!nativeTemplate) sheet.append(fields.description.wrap, fields.mission.wrap, fields.instructions.wrap);
  const accentWrap = element(documentImpl, "label", "gaia-field");
  accentWrap.append(element(documentImpl, "span", "gaia-field-label", t("gaia.portrait")));
  const accent = element(documentImpl, "select", "gaia-accent");
  for (const name of ["sage", "sea", "dawn", "dusk", "stone", "laurel"]) {
    const option = element(documentImpl, "option", "", t(`gaia.accent.${name}`)); option.value = name; accent.append(option);
  }
  accent.value = draft.definition.portrait?.accent ?? "sage";
  accentWrap.append(accent, element(documentImpl, "small", "gaia-hint", t("gaia.portrait.hint")));
  if (!nativeTemplate) sheet.append(accentWrap);
  const saveSheet = element(documentImpl, "button", "gaia-secondary", t("gaia.saveSheet"));
  saveSheet.type = "button"; saveSheet.disabled = !editable || Boolean(state.sending);
  saveSheet.addEventListener("click", () => void call("gaia_update", {definition: {
    name: fields.name.input.value, description: fields.description.input.value, mission: fields.mission.input.value,
    instructions: fields.instructions.input.value, portrait: {kind: "placeholder", accent: accent.value}}}));
  if (!nativeTemplate) sheet.append(saveSheet);

  // Permissions: all off by default; Gaia's proposals are only suggestions the person applies.
  const permissions = element(documentImpl, "section", "gaia-permissions");
  permissions.append(element(documentImpl, "h3", "", t("gaia.permissions")), element(documentImpl, "p", "gaia-hint", t(nativeTemplate ? "agentTemplate.permissionsHint" : "gaia.permissions.hint")));
  const proposals = new Map((draft.proposed_permissions ?? []).map((item) => [item.capability_id, item]));
  const selects = new Map();
  const limits = new Map();
  for (const capability of draft.capabilities ?? olimpoPersonal.capabilities) {
    const row = element(documentImpl, "div", "gaia-permission");
    row.dataset.capability = capability.id;
    const text = element(documentImpl, "div", "gaia-permission-text");
    text.append(element(documentImpl, "strong", "", capabilityName(capability.id)), element(documentImpl, "small", "gaia-kind", kindLabel(capability)));
    const grant = draft.permissions?.[capability.id] ?? {mode: "off"};
    const select = modeSelect(documentImpl, capability, grant.mode);
    select.disabled = !editable;
    selects.set(capability.id, select);
    row.append(text, select);
    if (capability.limits?.max_per_day) {
      const limit = element(documentImpl, "input", "gaia-limit");
      limit.type = "number"; limit.min = String(capability.limits.max_per_day.min); limit.max = String(capability.limits.max_per_day.max);
      limit.value = String(grant.limits?.max_per_day ?? capability.limits.max_per_day.default);
      limit.setAttribute("aria-label", `${t("gaia.limit")} · ${capabilityName(capability.id)}`);
      limit.disabled = !editable;
      limits.set(capability.id, limit);
      row.append(limit);
    }
    const proposal = proposals.get(capability.id);
    if (proposal && proposal.mode !== grant.mode && capability.modes.includes(proposal.mode)) {
      const note = element(documentImpl, "p", "gaia-proposal", t("gaia.proposal", {mode: t(`capability.mode.${proposal.mode}`), reason: proposal.reason || ""}));
      if (editable) {
        const apply = element(documentImpl, "button", "gaia-chip", t("gaia.applyProposal"));
        apply.type = "button";
        apply.addEventListener("click", () => { select.value = proposal.mode; });
        note.append(apply);
      }
      row.append(note);
    }
    permissions.append(row);
  }
  const savePermissions = element(documentImpl, "button", "gaia-secondary", t("gaia.savePermissions"));
  savePermissions.type = "button"; savePermissions.disabled = !editable || Boolean(state.sending);
  savePermissions.addEventListener("click", () => {
    const chosen = {};
    for (const [id, select] of selects) {
      if (select.value === "off") continue;
      chosen[id] = {mode: select.value};
      if (select.value === "autonomous" && limits.has(id)) chosen[id].limits = {max_per_day: Number(limits.get(id).value)};
    }
    void call("gaia_update", {permissions: chosen});
  });
  permissions.append(savePermissions);

  // Simulation: decided by the same rule phase 3 enforces, with no effect at all.
  const simulation = element(documentImpl, "section", "gaia-simulation");
  const simulate = element(documentImpl, "button", "gaia-secondary", t("gaia.simulate"));
  simulate.type = "button"; simulate.disabled = !editable || Boolean(state.sending);
  simulate.addEventListener("click", () => void call("gaia_simulate", {}));
  simulation.append(simulate);
  const latest = draft.simulations?.[0];
  if (latest) {
    simulation.append(element(documentImpl, "p", "gaia-hint", t("gaia.simulation")));
    const list = element(documentImpl, "ul", "gaia-simulation-list");
    for (const row of latest.capabilities.filter((item) => item.decision !== "not_granted")) {
      const item = element(documentImpl, "li", `gaia-decision is-${row.decision}`);
      item.append(element(documentImpl, "strong", "", capabilityName(row.capability_id)), element(documentImpl, "span", "", ` — ${decisionText(row)}`));
      list.append(item);
    }
    if (latest.scenarios?.length) {
      list.append(element(documentImpl, "li", "gaia-scenarios-title", t("gaia.scenarios")));
      for (const row of latest.scenarios) {
        const item = element(documentImpl, "li", `gaia-decision is-${row.decision}`);
        item.append(element(documentImpl, "q", "", row.request), element(documentImpl, "span", "", ` → ${decisionText(row)}`));
        list.append(item);
      }
    }
    simulation.append(list);
  }

  // Explicit consent to exactly the permissions shown, each autonomous one named, then save.
  const consent = element(documentImpl, "section", "gaia-consent");
  if (editable) {
    const checks = [];
    const check = (text, key) => {
      const label = element(documentImpl, "label", "gaia-check");
      const box = element(documentImpl, "input"); box.type = "checkbox"; box.name = key;
      label.append(box, element(documentImpl, "span", "", text));
      checks.push(box); consent.append(label);
    };
    check(t("gaia.consent"), "consent");
    for (const id of draft.autonomous ?? []) {
      const limit = draft.permissions[id]?.limits?.max_per_day;
      // A capability with no daily limit (its own memory, the origin note's content) says so.
      check(t(limit === undefined ? "gaia.consentAutonomousNoLimit" : "gaia.consentAutonomous", {name: draft.definition.name || "…", capability: capabilityName(id),
        count: limit ?? "—"}), `autonomous:${id}`);
    }
    const save = element(documentImpl, "button", "gaia-primary", nativeTemplate ? t("agentTemplate.activate", {name: draft.definition.name}) : t("gaia.saveAgent"));
    save.type = "button"; save.disabled = Boolean(state.sending);
    save.addEventListener("click", () => {
      if (!draft.definition.name) { state.error = t("gaia.needName"); rerender(); return; }
      if (checks.some((box) => !box.checked)) return;
      const instance = nativeTemplate && state.scope
        ? {scope: {root: state.scope.root ?? null}, ...(state.scope.alias?.trim() ? {alias: state.scope.alias.trim()} : {})} : null;
      void call("gaia_save", {consent: {accepted: true, permissions_digest: draft.permissions_digest, autonomous: [...(draft.autonomous ?? [])]},
        ...(instance ? {instance} : {})},
        (result) => { olimpoPersonal.agents = null; openGaia = null; openPersonalAgent = result.agent.agent_id; });
    });
    const close = element(documentImpl, "button", "gaia-secondary", t("gaia.close"));
    close.type = "button"; close.disabled = Boolean(state.sending);
    close.addEventListener("click", () => void call("gaia_close", {}, () => { olimpoPersonal.notice = t("gaia.closed"); openGaia = null; }));
    consent.append(save, close);
  }
  // #177: a native template's instance chooses its root and, optionally, an alias.
  if (nativeTemplate && state.scope && editable) {
    const scope = element(documentImpl, "section", "instance-scope");
    scope.append(scopeChooser(documentImpl, {name: draft.definition.name, candidates: state.scope.candidates === null ? null : state.scope.candidates ?? [],
      current: state.scope.root ?? null, onChange: (root) => { state.scope.root = root; }}));
    if (state.scope.unreadable) scope.append(element(documentImpl, "p", "gaia-hint instance-unreadable", t("instance.unreadable", {count: state.scope.unreadable})));
    scope.append(aliasField(documentImpl, state.scope.alias, (value) => { state.scope.alias = value; }).wrap);
    sheet.append(scope);
  }
  sheet.append(permissions, simulation, consent);
  const body = element(documentImpl, "div", "gaia-body");
  if (chat) body.append(chat);
  body.append(sheet);
  panel.append(backButton(documentImpl, onBack), head, body);
  return panel;
}

function permissionSummary(agent, documentImpl, capabilities, onLower, onGrant) {
  const block = element(documentImpl, "section", "olimpo-sheet-section");
  block.dataset.section = "permissions";
  block.append(element(documentImpl, "h3", "", t("personal.permissions")));
  const active = Object.entries(agent.permissions ?? {}).filter(([, grant]) => grant.mode !== "off");
  if (!active.length) block.append(element(documentImpl, "p", "", t("personal.permissionsNone")));
  for (const [id, grant] of active) {
    const capability = capabilities.find((item) => item.id === id) ?? {id, modes: ["off", grant.mode]};
    const row = element(documentImpl, "div", "gaia-permission");
    row.dataset.capability = id;
    const text = element(documentImpl, "div", "gaia-permission-text");
    text.append(element(documentImpl, "strong", "", capabilityName(id)), element(documentImpl, "small", "gaia-kind", kindLabel(capability)));
    // Only lowering is offered here; widening goes through Gaia and a new consent.
    const allowed = capability.modes.slice(0, capability.modes.indexOf(grant.mode) + 1);
    const select = modeSelect(documentImpl, capability, grant.mode, allowed);
    select.addEventListener("change", () => onLower(id, select.value));
    row.append(text, select);
    block.append(row);
  }
  // A capability its native template offers that this instance does not hold (one added to the
  // template later, such as notes.editorial in #203): granted here, only with its own consent to
  // the exact set Core shows, and traced like any change from the sheet (31/12/2026).
  const offers = Array.isArray(agent.grant_offers) ? agent.grant_offers : [];
  if (offers.length && onGrant) {
    const grantable = element(documentImpl, "div", "personal-grantable");
    grantable.append(element(documentImpl, "h4", "gaia-field-label", t("personal.grantable")),
      element(documentImpl, "p", "gaia-hint", t("personal.grantableHint")));
    for (const offer of offers) {
      const capability = capabilities.find((item) => item.id === offer.capability_id) ?? {id: offer.capability_id};
      const row = element(documentImpl, "div", "gaia-permission personal-grant");
      row.dataset.capability = offer.capability_id;
      const text = element(documentImpl, "div", "gaia-permission-text");
      text.append(element(documentImpl, "strong", "", capabilityName(offer.capability_id)), element(documentImpl, "small", "gaia-kind", kindLabel(capability)));
      const consent = element(documentImpl, "label", "personal-grant-consent");
      const box = documentImpl.createElement("input"); box.type = "checkbox"; box.name = `grant-${offer.capability_id}`;
      consent.append(box, element(documentImpl, "span", "", t("personal.grantConsent", {
        name: agent.name, capability: capabilityName(offer.capability_id), mode: t(`capability.mode.${offer.mode}`)})));
      const grant = element(documentImpl, "button", "gaia-secondary personal-grant-button", t("personal.grant")); grant.type = "button";
      grant.disabled = true;
      box.addEventListener("change", () => { grant.disabled = !box.checked; });
      grant.addEventListener("click", () => { if (box.checked) { grant.disabled = true; onGrant(offer); } });
      row.append(text, consent, grant);
      grantable.append(row);
    }
    block.append(grantable);
  }
  block.append(element(documentImpl, "p", "gaia-hint", t("personal.revokeHint")));
  if (active.length) {
    const all = element(documentImpl, "button", "gaia-secondary", t("personal.revokeAll"));
    all.type = "button";
    all.addEventListener("click", () => onLower(null, "off"));
    block.append(all);
  }
  return block;
}

function memorySection(agent, memory, documentImpl, reload) {
  const block = element(documentImpl, "section", "olimpo-sheet-section personal-memory");
  block.dataset.section = "agent-memory";
  block.append(element(documentImpl, "h3", "", t("personal.memory")), element(documentImpl, "p", "gaia-hint", t("personal.memoryHint")));
  const act = async (payload) => {
    try { await olimpoCall("agent_memory", {agent_id: agent.agent_id, expected_revision: memory.revision, ...payload}); }
    catch { olimpoPersonal.notice = t("personal.error"); }
    await reload();
  };
  if (!memory.entries.length) block.append(element(documentImpl, "p", "", t("personal.memoryEmpty")));
  const list = element(documentImpl, "ul", "memory-list");
  for (const entry of memory.entries) {
    const item = element(documentImpl, "li", `memory-entry is-${entry.status}`);
    item.dataset.entryId = entry.id;
    const meta = element(documentImpl, "small", "memory-meta",
      `${t(`memory.kind.${entry.kind}`)} · ${t(entry.source === "user" ? "memory.source.user" : "memory.source.agent")}${entry.status === "done" ? ` · ${t("memory.done")}` : ""}`);
    const text = element(documentImpl, "p", "memory-text", entry.text);
    const edit = element(documentImpl, "button", "gaia-chip", t("memory.edit")); edit.type = "button";
    const remove = element(documentImpl, "button", "gaia-chip", t("memory.delete")); remove.type = "button";
    remove.addEventListener("click", () => void act({action: "delete", entry_id: entry.id}));
    edit.addEventListener("click", () => {
      const editor = element(documentImpl, "textarea", "gaia-input"); editor.value = entry.text; editor.maxLength = 1000;
      editor.setAttribute("aria-label", t("memory.edit"));
      const save = element(documentImpl, "button", "gaia-chip", t("memory.save")); save.type = "button";
      save.addEventListener("click", () => void act({action: "edit", entry_id: entry.id, text: editor.value}));
      text.replaceWith(editor); edit.replaceWith(save);
    });
    const actions = element(documentImpl, "div", "memory-actions");
    actions.append(edit, remove);
    item.append(meta, text, actions);
    list.append(item);
  }
  block.append(list);
  const form = element(documentImpl, "form", "memory-add");
  const kind = element(documentImpl, "select", "gaia-mode");
  kind.setAttribute("aria-label", t("memory.add"));
  for (const name of ["instruction", "decision", "criterion", "state", "pending"]) {
    const option = element(documentImpl, "option", "", t(`memory.kind.${name}`)); option.value = name; kind.append(option);
  }
  const input = element(documentImpl, "input", "gaia-input"); input.type = "text"; input.maxLength = 1000;
  input.placeholder = t("memory.addPlaceholder"); input.setAttribute("aria-label", t("memory.addPlaceholder"));
  const add = element(documentImpl, "button", "gaia-chip", t("memory.add")); add.type = "submit";
  form.append(kind, input, add);
  form.addEventListener("submit", (event) => {
    event.preventDefault?.();
    if (input.value.trim()) void act({action: "add", kind: kind.value, text: input.value});
  });
  block.append(form);
  return block;
}

/** A personal agent's sheet: definition, permissions (lower or revoke), their trace and its memory. */
function personalSheet(agent, state, documentImpl, rerender, onBack, onEdit, onTalk) {
  const sheet = element(documentImpl, "article", "olimpo-sheet personal-sheet");
  sheet.dataset.agentId = agent.agent_id;
  // #190: the everyday sheet (goal, progress, conversations, knowledge, plan) apart from the
  // configuration (scope, permissions, instructions, memory, activity).
  const settings = state.view === "settings";
  sheet.dataset.view = settings ? "settings" : "today";
  const head = element(documentImpl, "header", "olimpo-sheet-head");
  const portrait = personalPortrait(agent, documentImpl); portrait.classList.add("olimpo-sheet-portrait");
  const titles = element(documentImpl, "div", "olimpo-sheet-titles");
  const talk = element(documentImpl, "button", "olimpo-sheet-action");
  talk.type = "button"; talk.dataset.action = "talk";
  talk.append(createIcon("chat", documentImpl), element(documentImpl, "span", "", t("personal.talk", {name: agent.name})));
  // Talking continues the instance's latest conversation, in the ordinary chat.
  talk.addEventListener("click", () => onTalk(agent, latestThread(agent)));
  const toggle = element(documentImpl, "button", "gaia-secondary personal-view-toggle", t(settings ? "personal.backToToday" : "personal.settings"));
  toggle.type = "button"; toggle.dataset.view = settings ? "today" : "settings";
  toggle.addEventListener("click", () => state.setView(settings ? "today" : "settings"));
  const scopeText = instanceScopeText(agent);
  titles.append(element(documentImpl, "span", "olimpo-sheet-badge", t("personal.badge")), element(documentImpl, "h2", "", agent.name),
    ...(scopeText ? [element(documentImpl, "p", "olimpo-instance-scope", scopeText)] : []),
    element(documentImpl, "p", "olimpo-sheet-role", agent.description || ""), talk, toggle);
  head.append(portrait, titles);
  if (!settings) {
    // A clear way to the permissions from the everyday space, saying when one waits to be granted.
    const pending = Array.isArray(agent.grant_offers) ? agent.grant_offers.length : 0;
    const access = element(documentImpl, "button", `gaia-secondary personal-open-permissions${pending ? " has-offers" : ""}`,
      pending ? t("personal.openPermissionsNew", {count: pending}) : t("personal.openPermissions"));
    access.type = "button"; access.dataset.action = "permissions";
    access.addEventListener("click", () => { sheetFocus = "permissions"; state.setView("settings"); });
    titles.append(access);
    const body = [
      agent.template_id && state.instance ? sheetSection(documentImpl, "personal.goal", goalSummary(agent, state.instance, documentImpl, state), "goal") : null,
      state.space ? sheetSection(documentImpl, "agentSpace.title", agentSpaceSection(state.space, documentImpl, state.spaceActions), "space") : null,
      sheetSection(documentImpl, "personal.conversations", conversationList(agent, documentImpl, onTalk), "conversations"),
    ].filter(Boolean);
    sheet.append(backButton(documentImpl, onBack), head, ...body);
    return sheet;
  }
  const section = (key, text, kind) => sheetSection(documentImpl, key, text || null, kind);
  const lower = async (id, mode) => {
    const next = {};
    for (const [key, grant] of Object.entries(agent.permissions)) {
      if (grant.mode === "off") continue;
      if (id === null) continue;
      next[key] = key === id ? {mode, ...(mode === "autonomous" && grant.limits ? {limits: grant.limits} : {})} : grant;
      if (next[key].mode === "off") delete next[key];
    }
    try {
      const result = await olimpoCall("personal_agent_permissions", {agent_id: agent.agent_id, expected_revision: agent.revision, permissions: next});
      Object.assign(agent, result.agent);
    } catch { olimpoPersonal.notice = t("personal.error"); }
    rerender();
  };
  const grant = async (offer) => {
    try {
      const result = await olimpoCall("personal_agent_permissions", {agent_id: agent.agent_id, expected_revision: agent.revision,
        permissions: offer.permissions, consent: {accepted: true, permissions_digest: offer.permissions_digest, autonomous: offer.autonomous}});
      Object.assign(agent, result.agent);
    } catch { olimpoPersonal.notice = t("personal.error"); }
    rerender();
  };
  const history = element(documentImpl, "ul", "personal-history");
  for (const entry of [...(agent.permission_history ?? [])].reverse()) {
    const date = new Date(entry.at);
    history.append(element(documentImpl, "li", "", t(entry.changes.length === 1 ? "personal.historyEntryOne" : "personal.historyEntry", {
      date: Number.isNaN(date.valueOf()) ? entry.at : date.toLocaleString(documentImpl.documentElement?.lang || "es"),
      count: entry.changes.length, via: t(`personal.via.${entry.via}`)})));
  }
  const actions = element(documentImpl, "div", "personal-actions");
  const edit = element(documentImpl, "button", "gaia-secondary", t("personal.editWithGaia")); edit.type = "button";
  edit.addEventListener("click", () => onEdit(agent));
  const remove = element(documentImpl, "button", "gaia-danger", t("personal.delete")); remove.type = "button";
  remove.addEventListener("click", async () => {
    if (remove.dataset.confirm !== "true") { remove.dataset.confirm = "true"; remove.textContent = t("personal.deleteConfirm"); return; }
    try {
      await olimpoCall("personal_agent_delete", {agent_id: agent.agent_id, expected_revision: agent.revision});
      olimpoPersonal.notice = t("personal.deleted"); olimpoPersonal.agents = null; openPersonalAgent = null;
    } catch { olimpoPersonal.notice = t("personal.error"); }
    rerender();
  });
  actions.append(edit, remove);
  const body = [
    state.instance ? sheetSection(documentImpl, "instance.scope", instanceSection(agent, state.instance, documentImpl, state.saveInstance), "scope") : null,
    state.instance?.preferences ? preferencesSection(state.instance.preferences, documentImpl, state.saveInstance) : null,
    state.activation ? sheetSection(documentImpl, "activation.title", activationSection(agent, state.activation, documentImpl, {
      call: olimpoCall, reload: state.reloadActivation}), "activation") : null,
    section("personal.mission", agent.mission, "mission"),
    section("personal.instructions", agent.instructions, "instructions"),
    permissionSummary(agent, documentImpl, olimpoPersonal.capabilities, (id, mode) => void lower(id, mode), (offer) => void grant(offer)),
    agent.permission_history?.length ? sheetSection(documentImpl, "personal.history", history, "history") : null,
    state.memory ? memorySection(agent, state.memory, documentImpl, state.reloadMemory) : null,
  ].filter(Boolean);
  sheet.append(backButton(documentImpl, onBack), head, ...body, actions);
  if (sheetFocus) {
    const target = [...sheet.querySelectorAll(".olimpo-sheet-section")].find((item) => item.dataset.section === sheetFocus);
    sheetFocus = null;
    globalThis.setTimeout?.(() => target?.scrollIntoView?.({block: "start"}), 0);
  }
  return sheet;
}

/** How the person wants this instance to work with them (31/12/2026): a free text the template
 * offers with a default; the person rewrites it, or goes back to the default. It grants nothing. */
function preferencesSection(preferences, documentImpl, save) {
  const block = documentImpl.createElement("section");
  block.className = "olimpo-sheet-section instance-preferences"; block.dataset.section = "preferences";
  const heading = documentImpl.createElement("h3"); heading.textContent = preferences.label;
  const hint = element(documentImpl, "p", "gaia-hint", preferences.hint);
  const input = element(documentImpl, "textarea", "gaia-input instance-preferences-text");
  input.name = "preferences"; input.rows = 8; input.maxLength = preferences.max ?? 3000; input.value = preferences.text ?? "";
  input.setAttribute("aria-label", preferences.label);
  const actions = element(documentImpl, "div", "instance-preferences-actions");
  const keep = element(documentImpl, "button", "gaia-secondary instance-save-preferences", t("instance.savePreferences")); keep.type = "button";
  keep.addEventListener("click", () => void save({preferences: input.value}));
  actions.append(keep);
  if (preferences.customized) {
    const reset = element(documentImpl, "button", "gaia-secondary instance-reset-preferences", t("instance.resetPreferences")); reset.type = "button";
    reset.addEventListener("click", () => void save({preferences: null}));
    actions.append(reset);
  }
  block.append(heading, hint, input, actions);
  return block;
}

// The sheet section to bring into view after the next render (the «Permisos» access).
let sheetFocus = null;

/** The instance's newest conversation, if it has any (#190). */
function latestThread(agent) {
  const threads = Array.isArray(agent?.threads) ? agent.threads : [];
  return threads.reduce((last, row) => (!last || row.number > last.number ? row : last), null)?.conversation_id ?? null;
}

/** #190: the instance's conversations, each a link to its ordinary thread, and a new one. */
function conversationList(agent, documentImpl, onTalk) {
  const block = element(documentImpl, "div", "personal-conversations");
  const list = element(documentImpl, "ul", "personal-conversation-list");
  for (const row of [...(agent.threads ?? [])].sort((a, b) => b.number - a.number)) {
    const item = element(documentImpl, "li", "");
    const open = element(documentImpl, "button", "personal-conversation", t("agentChat.thread", {number: row.number})); open.type = "button";
    open.dataset.conversationId = row.conversation_id;
    open.addEventListener("click", () => onTalk(agent, row.conversation_id));
    item.append(open);
    list.append(item);
  }
  if (!agent.threads?.length) block.append(element(documentImpl, "p", "gaia-hint", t("personal.noConversations", {name: agent.name})));
  const fresh = element(documentImpl, "button", "gaia-secondary personal-new-conversation", t("agentChat.newThread")); fresh.type = "button";
  fresh.addEventListener("click", () => onTalk(agent, null, true));
  block.append(list, fresh);
  return block;
}

/** #190: the instance's root goal in the everyday sheet. A root still to choose may take the
 * goal this instance's confirmed request created (one gesture); choosing otherwise is in the
 * configuration. An instance from before scopes (the whole account) can get a goal there,
 * keeping its memory and conversations: nothing is converted or deleted by itself. */
function goalSummary(agent, view, documentImpl, state) {
  const block = element(documentImpl, "div", "personal-goal");
  const scope = view.scope;
  block.dataset.state = scope?.state ?? "whole";
  const toSettings = (key) => {
    const button = element(documentImpl, "button", "gaia-secondary personal-goal-choose", t(key)); button.type = "button";
    button.addEventListener("click", () => state.setView("settings"));
    return button;
  };
  if (!scope) {
    block.append(element(documentImpl, "p", "", t("personal.legacy", {name: agent.name})), toSettings("personal.assignGoal"));
  } else if (scope.state === "pending") {
    block.append(element(documentImpl, "p", "", t("personal.goalPending")));
    const suggested = view.suggested_root;
    if (suggested?.id) {
      const use = element(documentImpl, "button", "gaia-primary personal-goal-use", t("personal.useSuggested", {name: suggested.name})); use.type = "button";
      use.dataset.noteId = suggested.id;
      use.addEventListener("click", () => void state.saveInstance({scope: {root: suggested.id, exclude: []}}));
      block.append(use, element(documentImpl, "p", "gaia-hint", t("personal.suggestedHint")));
    }
    block.append(toSettings("personal.chooseGoal"));
  } else if (["ok", "partial"].includes(scope.state) && scope.root) {
    block.append(element(documentImpl, "p", "personal-goal-root", scope.root.name),
      element(documentImpl, "p", "gaia-hint", t("instance.count", {count: scope.count})));
  } else {
    block.append(element(documentImpl, "p", "", t("personal.goalUnreadable")), toSettings("personal.chooseGoal"));
  }
  return block;
}

const personalMemory = new Map();
const personalSpace = new Map();
const personalActivation = new Map();
const personalInstance = new Map();

/** #177: an instance's scope in its sheet — what it follows, what is left out, and its alias.
 * Every change is the person's gesture; the scope never changes a permission. */
/** A scope note as a chip: its type's colour (the reference tones), × to leave it out, or grey
 * with + when it is out. The button keeps its class and says what it does to screen readers. */
function scopeChip(documentImpl, row, excluded, onClick) {
  const item = element(documentImpl, "li", `instance-scope-chip reference-chip type-${typeClassToken(row.type)}${excluded ? " is-excluded" : ""}`);
  item.dataset.noteId = row.id;
  if (row.type) item.dataset.type = row.type;
  const button = element(documentImpl, "button", excluded ? "instance-include" : "instance-exclude", excluded ? "+" : "×");
  button.type = "button";
  const label = t(excluded ? "instance.includeNamed" : "instance.excludeNamed", {name: row.name});
  button.setAttribute("aria-label", label); button.title = label;
  button.addEventListener("click", onClick);
  item.append(element(documentImpl, "span", "reference-chip-label", row.name), button);
  return item;
}

function typeClassToken(type) {
  return typeof type === "string" && /^[a-z][a-z0-9_]*$/.test(type) ? type : "other";
}

function instanceSection(agent, view, documentImpl, save) {
  const block = element(documentImpl, "div", "instance-scope");
  block.dataset.state = view.scope?.state ?? "whole";
  const scope = view.scope;
  const stored = view.agent?.scope ?? agent.scope ?? null;
  const storedRoot = stored?.root ?? null;
  const rootUnavailable = scope?.state === "root_unavailable";
  // A root that cannot be read now stays the choice until the person picks another: nothing is
  // preselected, and saving without a pick changes nothing (#191 review).
  let chosen = scope?.root?.id ?? (rootUnavailable ? storedRoot : null);
  const chooser = () => scopeChooser(documentImpl, {name: agent.name, candidates: view.candidates === null ? null : view.candidates ?? [], current: chosen,
    onChange: (root) => { chosen = root; }, legend: false});
  const saveScope = (next) => void save({scope: next});
  // The exclusions the person saved, not only those met this time: a note left out that is not
  // linked now stays left out (#177 review B2). A gesture adds or removes only its own note.
  const savedExclude = Array.isArray(stored?.exclude) ? stored.exclude : [];
  const saveButton = () => {
    const button = element(documentImpl, "button", "gaia-primary instance-save", t("instance.save")); button.type = "button";
    // A root of null is «a new goal, to be chosen» (the chooser's last option).
    button.addEventListener("click", () => {
      if (rootUnavailable && chosen === storedRoot) return;
      saveScope({root: chosen, exclude: chosen && chosen === storedRoot ? savedExclude : []});
    });
    return button;
  };
  if (view.candidates_unreadable) block.dataset.unreadable = String(view.candidates_unreadable);
  const unreadableHint = () => view.candidates_unreadable
    ? [element(documentImpl, "p", "gaia-hint instance-unreadable", t("instance.unreadable", {count: view.candidates_unreadable}))] : [];
  if (scope?.state === "unavailable") {
    // The scope cannot be read now: say so and offer nothing that would replace the root.
    block.append(element(documentImpl, "p", "instance-scope-state", t("instance.unavailable", {name: agent.name})));
  } else if (!scope || !["ok", "partial"].includes(scope.state)) {
    // No scope, a root still to choose, or a root that cannot be read now (missing, deleted or
    // invalid): the person may choose another; memory, threads and exclusions are kept.
    const key = !scope ? "instance.whole" : scope.state === "pending" ? "instance.pending"
      : scope.reason === "invalid" ? "instance.rootUnreadable" : scope.reason === "index_behind" ? "instance.rootIndexBehind" : "instance.missing";
    block.append(element(documentImpl, "p", "instance-scope-state", t(key, {name: agent.name})), chooser(), ...unreadableHint(), saveButton());
  } else {
    block.append(element(documentImpl, "p", "instance-scope-root", t("instance.root", {name: scope.root.name})));
    block.append(element(documentImpl, "p", "gaia-hint", t("instance.count", {count: scope.count})));
    // Compact (mobile review 31/12/2026): one chip per note, coloured by its type as references
    // are; × leaves it out and a grey chip with + brings it back. Same scope as before.
    const list = element(documentImpl, "ul", "instance-scope-notes instance-scope-chips");
    for (const row of scope.notes) {
      list.append(scopeChip(documentImpl, row, false, () => saveScope({root: scope.root.id, exclude: [...new Set([...savedExclude, row.id])]})));
    }
    block.append(list);
    if (scope.omitted) block.append(element(documentImpl, "p", "gaia-hint", t("instance.omitted", {count: scope.omitted})));
    // partial: linked notes that cannot be read now, by the name the index last recorded; the
    // progress that depends on them is unknown, never computed from the rest (#177).
    const unreadable = Array.isArray(scope.unreadable) ? scope.unreadable : [];
    if (unreadable.length) {
      block.append(element(documentImpl, "p", "gaia-hint instance-unreadable", t("instance.partial", {count: unreadable.length})));
      const out = element(documentImpl, "ul", "instance-scope-unreadable");
      for (const row of unreadable) { const item = element(documentImpl, "li", "", row.name || row.id); item.dataset.noteId = row.id; out.append(item); }
      block.append(out);
    }
    if (scope.excluded.length) {
      block.append(element(documentImpl, "h4", "gaia-field-label", t("instance.excluded")));
      const out = element(documentImpl, "ul", "instance-scope-excluded instance-scope-chips");
      for (const row of scope.excluded) {
        out.append(scopeChip(documentImpl, row, true, () => saveScope({root: scope.root.id, exclude: savedExclude.filter((id) => id !== row.id)})));
      }
      block.append(out);
    }
    const change = element(documentImpl, "details", "instance-change");
    change.append(element(documentImpl, "summary", "", t("instance.choose")), chooser(), ...unreadableHint(), saveButton());
    block.append(change);
  }
  let alias = agent.alias ?? "";
  const aliasRow = element(documentImpl, "div", "instance-alias-row");
  const field = aliasField(documentImpl, alias, (value) => { alias = value; });
  const keep = element(documentImpl, "button", "gaia-secondary instance-save-alias", t("instance.saveAlias")); keep.type = "button";
  keep.addEventListener("click", () => void save({alias: alias.trim() || null}));
  aliasRow.append(field.wrap, keep);
  block.append(aliasRow);
  return block;
}

// Quirón v1 (28/12/2026): periodic follow-up, opt-in. The person consents to the permission
// Core offers (its digest), then chooses how often and when; nothing here runs the agent.
export function activationSection(agent, state, documentImpl, {call, reload}) {
  if (!state) return null;
  const wrap = element(documentImpl, "div", "agent-activation");
  const zone = Intl.DateTimeFormat?.().resolvedOptions?.().timeZone || "Europe/Madrid";
  const today = new Date().toISOString().slice(0, 10);
  const field = (label, control) => { const box = element(documentImpl, "label", "rich-composer-field"); box.append(element(documentImpl, "span", "", label), control); return box; };
  if (!state.granted) {
    wrap.append(element(documentImpl, "p", "", t("activation.offer", {name: agent.name})));
    const consent = element(documentImpl, "label", "activation-consent");
    const box = documentImpl.createElement("input"); box.type = "checkbox"; box.name = "activation-consent";
    consent.append(box, element(documentImpl, "span", "", t("activation.consent", {name: agent.name, count: 3})));
    const enable = element(documentImpl, "button", "gaia-secondary", t("activation.enable")); enable.type = "button";
    enable.addEventListener("click", async () => {
      if (!box.checked || !state.consent_offer) return;
      enable.disabled = true;
      const offer = state.consent_offer;
      await call("personal_agent_permissions", {agent_id: agent.agent_id, expected_revision: agent.revision, permissions: offer.permissions,
        consent: {accepted: true, permissions_digest: offer.permissions_digest, autonomous: offer.autonomous}});
      await reload();
    });
    wrap.append(consent, enable);
    return wrap;
  }
  const current = state.agent?.activation?.enabled ? state.agent.activation : null;
  const step = element(documentImpl, "select", "activation-step"); step.name = "activation-step";
  for (const value of ["off", ...state.steps]) {
    const option = element(documentImpl, "option", "", t(`activation.step.${value}`)); option.value = value; step.append(option);
  }
  step.value = current ? activationStepOf(current) : "off";
  const time = documentImpl.createElement("input"); time.type = "time"; time.name = "activation-time";
  time.value = current?.schedule?.times?.[0] || "19:00";
  const save = element(documentImpl, "button", "gaia-secondary", t("activation.save")); save.type = "button";
  save.addEventListener("click", async () => {
    save.disabled = true;
    const activation = step.value === "off"
      ? {...(state.agent.activation?.schedule ? state.agent.activation : {timezone: zone, schedule: {recurrence: {frequency: "weekly"}, times: ["19:00"], start: today}}), enabled: false}
      : {enabled: true, timezone: zone, ...activationSchedule(step.value, time.value, today)};
    await call("agent_activation", {agent_id: agent.agent_id, expected_revision: state.agent.revision, activation});
    await reload();
  });
  const row = element(documentImpl, "div", "activation-row");
  row.append(field(t("activation.how"), step), field(t("activation.time"), time), save);
  wrap.append(row);
  const upcoming = (state.preview ?? []).filter((row) => row.status === "scheduled" || row.status === "due").slice(0, 3);
  if (current && upcoming.length) {
    const list = element(documentImpl, "ul", "activation-preview");
    for (const row of upcoming) list.append(element(documentImpl, "li", "", new Date(row.at).toLocaleString(documentImpl.documentElement?.lang || "es", {weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"})));
    wrap.append(element(documentImpl, "p", "rich-composer-note", t("activation.next")), list);
  }
  if ((state.runs ?? []).length) {
    const log = element(documentImpl, "ul", "activation-runs");
    for (const row of state.runs.slice(-5).reverse()) log.append(element(documentImpl, "li", "", `${String(row.at).slice(0, 16).replace("T", " ")} · ${t(`activation.outcome.${row.outcome || row.state}`)}`));
    wrap.append(element(documentImpl, "p", "rich-composer-note", t("activation.log")), log);
  }
  wrap.append(element(documentImpl, "p", "rich-composer-note", t("activation.hint")));
  return wrap;
}

const ACTIVATION_STEPS = Object.freeze({
  several_daily: ["daily", 1, 3], twice_daily: ["daily", 1, 2], daily: ["daily", 1, 1], every_2_days: ["daily", 2, 1],
  every_3_days: ["daily", 3, 1], every_4_days: ["daily", 4, 1], every_5_days: ["daily", 5, 1], weekly: ["weekly", 1, 1],
  fortnightly: ["weekly", 2, 1], monthly: ["monthly", 1, 1],
});

/** The step a stored schedule corresponds to (weekly when it matches none). */
export function activationStepOf(activation) {
  const recurrence = activation?.schedule?.recurrence ?? {};
  const count = activation?.schedule?.times?.length ?? 1;
  const found = Object.entries(ACTIVATION_STEPS).find(([, [frequency, interval, times]]) =>
    recurrence.frequency === frequency && (recurrence.interval ?? 1) === interval && times === count);
  return found ? found[0] : "weekly";
}

/** The schedule one step stands for, with the person's time first (Core checks it). */
export function activationSchedule(step, time, start) {
  const [frequency, interval, count] = ACTIVATION_STEPS[step] ?? ACTIVATION_STEPS.weekly;
  const extra = {several_daily: ["14:00", "20:00"], twice_daily: ["20:00"]}[step] ?? [];
  const times = [time || "19:00", ...extra].slice(0, count);
  return {schedule: {recurrence: interval > 1 ? {frequency, interval} : {frequency}, times: [...new Set(times)], start}};
}

// Quirón v1 (28/12/2026): an agent's declarative space, composed by Core from existing views.
/** The note types an agent's space needs (28/12/2026): each role missing, present or served by
 * one of the person's types. «Usar …» stores that choice; «Preparar con Hefesto» opens Hefesto's
 * thread with the template's definitions, published only when the person publishes them. */
function agentTypesBlock(types, documentImpl, actions) {
  const pending = (types?.types ?? []).filter((row) => row.state !== "present");
  if (!pending.length) return null;
  const block = element(documentImpl, "section", "agent-space-section agent-space-types");
  block.append(element(documentImpl, "h4", "", t("agentSpace.typesTitle")));
  const list = element(documentImpl, "ul", "");
  for (const row of pending) {
    const li = element(documentImpl, "li", `agent-space-type agent-space-type-${row.state}`);
    li.dataset.role = row.id;
    if (row.state === "reused") {
      const bound = row.alternatives?.find((item) => item.id === row.bound_to)?.name ?? row.bound_to;
      li.append(element(documentImpl, "span", "", t("agentSpace.typeReused", {name: row.name, type: bound})));
      const stop = element(documentImpl, "button", "gaia-secondary", t("agentSpace.stopReuse", {type: bound}));
      stop.type = "button";
      stop.addEventListener("click", () => actions?.reuse?.(row.id, null));
      li.append(stop);
    } else {
      li.append(element(documentImpl, "span", "", t("agentSpace.typeMissing", {name: row.name})));
      for (const alternative of row.alternatives ?? []) {
        const use = element(documentImpl, "button", "gaia-secondary", t("agentSpace.useType", {type: alternative.name}));
        use.type = "button";
        use.dataset.type = alternative.id;
        use.addEventListener("click", () => actions?.reuse?.(row.id, alternative.id));
        li.append(use);
      }
    }
    list.append(li);
  }
  block.append(list);
  if (pending.some((row) => row.state === "missing" && row.preparable)) {
    const prepare = element(documentImpl, "button", "gaia-primary agent-space-prepare", t("agentSpace.prepare"));
    prepare.type = "button";
    prepare.addEventListener("click", () => { prepare.disabled = true; void actions?.prepare?.(); });
    block.append(prepare, element(documentImpl, "p", "agent-space-empty", t("agentSpace.prepareHint")));
  }
  return block;
}

export function agentSpaceSection(space, documentImpl, actions = null) {
  if (!space?.sections?.length) return null;
  const language = String(documentImpl.documentElement?.lang || "es").split("-")[0];
  const wrap = element(documentImpl, "div", "agent-space");
  const typesBlock = agentTypesBlock(space.types, documentImpl, actions);
  if (typesBlock) wrap.append(typesBlock);
  const openNote = (noteId) => documentImpl.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: noteId}}));
  // The same note chip and progress component as Hades rows: the space shows notes, it does
  // not keep a parallel model of them.
  const noteButton = (item, noteId = item.id, extra = "") => {
    const chip = createReferenceChip({id: noteId, name: item.name, type: item.type}, () => openNote(noteId), {
      documentImpl, className: "agent-space-note note-chip reference-chip", ariaLabel: item.name,
    });
    if (extra) chip.append(element(documentImpl, "span", "agent-space-note-extra", extra));
    appendProgress(chip, item, documentImpl);
    return chip;
  };
  for (const section of space.sections) {
    const block = element(documentImpl, "section", `agent-space-section agent-space-${section.kind}`);
    block.dataset.section = section.id;
    block.append(element(documentImpl, "h4", "", section.title?.[language] || section.title?.es || section.title?.en || section.id));
    const empty = () => block.append(element(documentImpl, "p", "agent-space-empty", t("agentSpace.empty")));
    if (section.unavailable) {
      block.append(element(documentImpl, "p", "agent-space-empty", t("agentSpace.unavailable")));
    } else if (section.kind === "notes") {
      if ((section.missing_types ?? []).length && !(section.items ?? []).length) {
        block.append(element(documentImpl, "p", "agent-space-empty", t("agentSpace.missingType")));
      } else if (!(section.items ?? []).length) empty();
      else if (section.group_by) {
        for (const option of [...section.group_options, null]) {
          const items = section.items.filter((item) => (item.properties?.[section.group_by] ?? null) === option);
          if (!items.length) continue;
          const group = element(documentImpl, "div", "agent-space-group");
          group.append(element(documentImpl, "h5", "", option === null ? t("agentSpace.noState") : t(`agentSpace.state.${option}`)));
          const list = element(documentImpl, "ul", "");
          for (const item of items) { const li = element(documentImpl, "li", ""); li.append(noteButton(item)); list.append(li); }
          group.append(list);
          block.append(group);
        }
      } else {
        const list = element(documentImpl, "ul", "");
        for (const item of section.items) {
          const li = element(documentImpl, "li", "");
          li.append(noteButton(item, item.id, item.properties?.target_date ? ` · ${item.properties.target_date}` : ""));
          list.append(li);
        }
        block.append(list);
      }
    } else if (section.kind === "schedule") {
      if (!(section.items ?? []).length) empty();
      else {
        const list = element(documentImpl, "ul", "");
        for (const item of section.items) {
          const li = element(documentImpl, "li", item.overdue ? "agent-space-overdue" : "");
          const when = item.deadline || item.target_date;
          li.append(noteButton(item, item.note_id, when ? ` · ${String(when).slice(0, 10)}` : ""));
          list.append(li);
        }
        block.append(list);
      }
    } else if (section.kind === "insights") {
      if (!(section.widgets ?? []).length) empty();
      for (const widget of section.widgets ?? []) block.append(renderInsightsChart(widget, t));
    } else {
      if (!(section.items ?? []).length) empty();
      else {
        const list = element(documentImpl, "ul", "");
        for (const item of section.items) list.append(element(documentImpl, "li", "", item.text + (item.next_fire_at ? ` · ${String(item.next_fire_at).slice(0, 16).replace("T", " ")}` : "")));
        block.append(list);
      }
    }
    // A section filtered by its relations says how many it left out (never hidden silently).
    if (section.unrelated > 0) block.append(element(documentImpl, "p", "agent-space-unrelated", t("agentSpace.unrelated", {count: section.unrelated})));
    wrap.append(block);
  }
  return wrap;
}

// Olimpo phase 3: the person talks with a saved personal agent in its own thread (agent-<id>).
// The agent only answers each message; Core decides what it may do with the sheet's permissions
// and the page shows the proposals that wait for the person's explicit answer.

/** The personal agent a leading «@Name» names (accent- and space-insensitive), or null. */
export function personalAgentMention(text, agents = olimpoPersonal.agents, chosen = null) {
  const match = /^\s*@([\p{L}\p{N}_-]+)(?=[\s,:;.!?]|$)[,:;.!?]?/u.exec(String(text ?? ""));
  if (!match || !Array.isArray(agents)) return null;
  const key = (value) => String(value).normalize("NFD").replace(/\p{M}/gu, "").replace(/\s+/g, "").toLowerCase();
  const found = agents.filter((agent) => key(agent.name) === key(match[1]));
  if (!found.length) return null;
  const request = String(text).slice(match[0].length).trim();
  if (found.length === 1) return {agent: found[0], request};
  // Several of the person's agents share that name (instances of one template, or homonyms):
  // only the one the person picked among the suggestions; never one chosen for them (#177).
  const picked = found.find((agent) => agent.agent_id === chosen);
  return picked ? {agent: picked, request} : {ambiguous: found, request};
}

/** The person's own agents whose name starts with what follows a lone leading «@» (suggestions). */
export function suggestPersonalAgents(text, agents = olimpoPersonal.agents) {
  const typing = /^\s*@([\p{L}\p{N}_-]*)$/u.exec(String(text ?? ""));
  if (!typing || !Array.isArray(agents)) return [];
  const key = (value) => String(value).normalize("NFD").replace(/\p{M}/gu, "").replace(/\s+/g, "").toLowerCase();
  return agents.filter((agent) => key(agent.name).startsWith(key(typing[1])));
}

/** A small tonal avatar of a personal agent (its initial), for suggestions and chips. */
export function createPersonalAvatar(agent, documentImpl = globalThis.document) {
  const avatar = personalPortrait(agent, documentImpl);
  avatar.classList.add("agent-chat-bubble-avatar", "mention-personal-avatar");
  return avatar;
}

/** Load the person's personal agents once (for «@Name» in the composer). */
export async function ensurePersonalAgents(request) {
  useOlimpoRequest(request);
  if (olimpoPersonal.agents !== null || !olimpoPersonal.request) return olimpoPersonal.agents;
  try {
    const result = await olimpoCall("olimpo_agents", {language: pageLanguage()});
    olimpoPersonal.agents = result.agents ?? [];
    olimpoPersonal.capabilities = result.capabilities ?? olimpoPersonal.capabilities;
    olimpoPersonal.templates = Array.isArray(result.templates) ? result.templates : olimpoPersonal.templates;
    olimpoPersonal.loadedAt = Date.now();
  } catch { /* the catalogue loads again when Olimpo opens */ }
  return olimpoPersonal.agents;
}

// #190: a personal agent's thread is an ordinary chat thread. Its turns are stored with every
// other conversation (``agent-<id>[_n]``), the ordinary thread view shows them and the ordinary
// composer writes to the agent; this controller adds only what the agent's thread has of its
// own (proposals waiting for the person, Iris's charts, the conversations it opened), like the
// Hefesto thread does. The old separate chat panel is gone; no conversation moved.
const AGENT_THREAD = /^agent-(pa-[a-z0-9][a-z0-9-]{1,60})(?:_([2-9]|[1-4][0-9]|50))?$/;

/** The instance a conversation id names, if it is one of a personal agent's threads. */
export function agentOfThread(conversationId) {
  const match = typeof conversationId === "string" ? AGENT_THREAD.exec(conversationId) : null;
  return match ? match[1] : null;
}

export function isAgentThread(conversationId) { return agentOfThread(conversationId) !== null; }

/** A personal agent speaking in a thread (``pa-…``), as the person's list names it. */
export function personalSpeaker(speakerId) {
  if (typeof speakerId !== "string" || !speakerId.startsWith("pa-")) return null;
  return (olimpoPersonal.agents ?? []).find((agent) => agent.agent_id === speakerId) ?? threadAgents.get(speakerId) ?? null;
}

const threadAgents = new Map(); // agents met in an open thread, before Olimpo's list loads

/** Ask the page to open an instance's thread (an existing one, its latest, or a new one). */
export function openAgentThread(documentImpl, agentId, {conversationId = null, newThread = false} = {}) {
  documentImpl.dispatchEvent?.(new CustomEvent("odyssey:open-agent-thread", {detail: {agent_id: agentId, conversation_id: conversationId, new_thread: newThread}}));
}

function rememberAgent(agent, result) {
  if (!agent?.agent_id) return;
  const fields = {...(result?.label ? {label: result.label} : {}), ...(typeof result?.scope_label === "string" ? {scope_label: result.scope_label} : {}),
    ...(Array.isArray(result?.threads) ? {threads: result.threads} : {})};
  threadAgents.set(agent.agent_id, {...agent, ...fields});
  const known = (olimpoPersonal.agents ?? []).find((item) => item.agent_id === agent.agent_id);
  if (known) Object.assign(known, fields);
}

/**
 * @param {object} options
 * @param {Document} options.document
 * @param {HTMLElement} options.conversation  the thread's message list
 * @param {Function} options.request          Olimpo's operations
 * @param {(conversationId: string) => Promise<void>} options.display  show a thread again
 * @param {Function} options.appendMessage    the ordinary bubble: (role, text, status, options)
 * @param {Function} [options.onChange]       after a turn or a decision
 */
export function createAgentThread({document: documentImpl, conversation, request, display, appendMessage, onChange = () => {}}) {
  useOlimpoRequest(request);
  const state = {conversationId: null, agent: null, journal: {proposals: []}, sending: false, error: null, label: "", scopeLabel: ""};
  let extras = null;

  function paint() {
    extras?.remove();
    extras = null;
    if (!state.conversationId || !conversation) return;
    extras = agentThreadExtras(state, documentImpl, (proposal, decision) => decide(proposal, decision));
    conversation.append(extras);
    conversation.scrollTop = conversation.scrollHeight;
  }

  /** Read the thread's agent and its cards (the page then draws the turns and calls paint). */
  async function open(conversationId) {
    const agentId = agentOfThread(conversationId);
    if (!agentId) return;
    Object.assign(state, {conversationId, agent: null, journal: {proposals: []}, sending: false, error: null});
    try {
      const result = await olimpoCall("agent_chat_begin", {agent_id: agentId, conversation_id: conversationId, language: pageLanguage()});
      if (state.conversationId !== conversationId) return;
      Object.assign(state, {agent: result.agent, journal: result.journal ?? {proposals: []}, label: result.label || result.agent?.name || "", scopeLabel: result.scope_label ?? ""});
      rememberAgent(result.agent, result);
    } catch {
      if (state.conversationId === conversationId) state.error = t("agentChat.error");
    }
  }

  function detach() {
    state.conversationId = null; state.agent = null;
    extras?.remove(); extras = null;
  }

  /** The person's message to the agent of the open thread; false when it was not sent. */
  async function send(text) {
    const message = String(text ?? "").trim();
    if (!message || !state.agent || state.sending) return false;
    const conversationId = state.conversationId;
    const requestId = newClientId("agent");
    state.sending = true; state.error = null;
    appendMessage("user", message, "", {conversationId, requestId});
    paint();
    try {
      const result = await olimpoCall("agent_chat_turn", {agent_id: state.agent.agent_id, message, request_id: requestId,
        language: pageLanguage(), conversation_id: conversationId});
      if (state.conversationId === conversationId) {
        appendMessage("assistant", result.turn.answer, "completed", {conversationId, requestId, speakerId: state.agent.agent_id});
        state.journal = result.journal ?? state.journal;
      }
    } catch {
      if (state.conversationId === conversationId) state.error = t("agentChat.error");
    } finally {
      state.sending = false;
    }
    if (state.conversationId === conversationId) paint();
    onChange(state);
    return true;
  }

  async function decide(proposal, decision) {
    if (!state.agent || state.sending) return;
    const conversationId = state.conversationId;
    state.error = null; state.sending = true; paint();
    let decided = null;
    try {
      decided = await olimpoCall("agent_chat_decide", {agent_id: state.agent.agent_id, proposal_id: proposal.proposal_id, decision, language: pageLanguage()});
    } catch {
      state.sending = false;
      if (state.conversationId === conversationId) { state.error = t("agentChat.error"); paint(); }
      return;
    }
    state.sending = false;
    // The thread again, with Core's line for the decision; then a confirmed request goes to its
    // new conversation, once, by its ID.
    await display(conversationId);
    if (decided?.delegation) documentImpl.dispatchEvent?.(new CustomEvent("odyssey:delegate-to-odyssey", {detail: decided.delegation}));
    onChange(state);
  }

  /** Open an instance's thread (its latest, a given one or a new one), optionally sending a first message. */
  async function start(agentId, {conversationId = null, newThread = false, message = null} = {}) {
    let result;
    try {
      result = await olimpoCall("agent_chat_begin", {agent_id: agentId, language: pageLanguage(),
        ...(conversationId ? {conversation_id: conversationId} : {}), ...(newThread ? {new_thread: true} : {})});
    } catch {
      return null;
    }
    rememberAgent(result.agent, result);
    await display(result.conversation_id);
    if (message && state.conversationId === result.conversation_id) await send(message);
    return result.conversation_id;
  }

  return {open, paint, detach, send, start, attachedTo: () => state.conversationId, sending: () => state.sending};
}

/**
 * What one of the person's own agents adds below its answer in an ordinary thread (#203): the
 * question of which agent should answer (one button each, by name and objective), its waiting
 * proposals (the same rows as in its own thread) and the change it made to the origin note's
 * content, with «Open the note» and «Undo». Nothing here decides anything for the person.
 */
export function personalTurnExtras(item, conversationId, documentImpl = globalThis.document, {request = null, onChoose = null} = {}) {
  useOlimpoRequest(request);
  const section = element(documentImpl, "section", "personal-turn");
  section.dataset.conversationId = conversationId ?? "";
  const choice = Array.isArray(item?.agent_choice) ? item.agent_choice.filter((row) => typeof row?.agent_id === "string") : [];
  const turn = item?.agent_turn && typeof item.agent_turn === "object" ? item.agent_turn : null;
  const proposals = Array.isArray(turn?.proposals) ? turn.proposals : [];
  const edit = turn?.editorial_edit;
  const edited = Boolean(edit && typeof edit.note_id === "string" && typeof edit.undo_id === "string");
  if (!choice.length && !(turn?.agent_id && proposals.length) && !edited) return null;
  if (choice.length) {
    const block = element(documentImpl, "div", "personal-choice");
    for (const row of choice) {
      const known = personalSpeaker(row.agent_id);
      const button = element(documentImpl, "button", "gaia-secondary personal-choice-option"); button.type = "button";
      button.dataset.agentId = row.agent_id;
      if (known) { const avatar = createPersonalAvatar(known, documentImpl); avatar.classList.add("speaker-avatar"); button.append(avatar); }
      button.append(element(documentImpl, "span", "personal-choice-name", row.label || known?.label || known?.name || ""));
      if (row.objective) button.append(element(documentImpl, "span", "personal-choice-objective", t("personalTurn.objective", {objective: row.objective})));
      button.addEventListener("click", () => { for (const option of block.querySelectorAll("button")) option.disabled = true; onChoose?.(row.agent_id); });
      block.append(button);
    }
    section.append(block);
  }
  if (turn?.agent_id && proposals.length) {
    const agent = personalSpeaker(turn.agent_id) ?? {agent_id: turn.agent_id, name: ""};
    const state = {conversationId, agent, journal: {proposals}, sending: false, error: null, label: agent.label, scopeLabel: agent.scope_label};
    const paint = () => {
      const block = agentThreadExtras(state, documentImpl, decide).querySelector(".agent-proposals");
      const current = section.querySelector(".agent-proposals");
      if (block && current) current.replaceWith(block); else if (block) section.append(block); else current?.remove();
    };
    const decide = async (proposal, decision) => {
      state.sending = true; paint();
      let decided = null;
      try {
        decided = await olimpoCall("agent_chat_decide", {agent_id: agent.agent_id, proposal_id: proposal.proposal_id, decision, language: pageLanguage()});
      } catch { state.sending = false; paint(); return; }
      state.sending = false;
      state.journal = {proposals: state.journal.proposals.filter((row) => row.proposal_id !== proposal.proposal_id)};
      paint();
      if (decided?.delegation) documentImpl.dispatchEvent?.(new CustomEvent("odyssey:delegate-to-odyssey", {detail: decided.delegation}));
    };
    paint();
  }
  if (edited) {
    const card = element(documentImpl, "section", "personal-edit");
    card.dataset.noteId = edit.note_id;
    const status = element(documentImpl, "p", "personal-edit-status", t(edit.applied === 1 ? "personalTurn.editedOne" : "personalTurn.edited", {count: edit.applied ?? 0}));
    status.setAttribute("role", "status");
    const open = element(documentImpl, "button", "gaia-secondary", t("personalTurn.openNote")); open.type = "button";
    open.addEventListener("click", () => documentImpl.dispatchEvent?.(new CustomEvent("odyssey:open-note", {detail: {note_id: edit.note_id}})));
    const undo = element(documentImpl, "button", "gaia-secondary", t("personalTurn.undo")); undo.type = "button";
    undo.addEventListener("click", async () => {
      undo.disabled = true;
      try {
        await olimpoCall("undo_editorial_edit", {undo_id: edit.undo_id, request_id: newClientId("undo")});
        status.textContent = t("personalTurn.undone");
        undo.remove();
      } catch {
        status.textContent = t("personalTurn.undoFailed");
        undo.disabled = false;
      }
    });
    const actions = element(documentImpl, "div", "agent-proposal-actions"); actions.append(open, undo);
    card.append(status, actions);
    section.append(card);
  }
  return section;
}

/** What an agent's thread shows below its turns: waiting proposals, charts and conversations. */
function agentThreadExtras(state, documentImpl, onDecide) {
  const extras = element(documentImpl, "section", "agent-thread-extras");
  extras.dataset.conversationId = state.conversationId;
  const agent = state.agent;
  if (!agent) {
    if (state.error) { const error = element(documentImpl, "p", "gaia-error", state.error); error.setAttribute("role", "alert"); extras.append(error); }
    return extras;
  }
  extras.dataset.agentId = agent.agent_id;
  const scopeText = instanceScopeText({...agent, label: state.label, scope_label: state.scopeLabel});
  if (state.sending) extras.append(element(documentImpl, "p", "gaia-thinking", t("agentChat.thinking", {name: agent.name})));
  if (state.error) { const error = element(documentImpl, "p", "gaia-error", state.error); error.setAttribute("role", "alert"); extras.append(error); }
  const pending = state.journal?.proposals ?? [];
  if (pending.length) {
    const block = element(documentImpl, "section", "agent-proposals");
    block.append(element(documentImpl, "h3", "", scopeText ? `${t("agentChat.proposals")} · ${scopeText}` : t("agentChat.proposals")));
    for (const proposal of pending) {
      const row = element(documentImpl, "div", "agent-proposal");
      row.dataset.proposalId = proposal.proposal_id;
      const delegation = proposal.kind === "delegation";
      if (delegation) {
        // A request for Hermes: shown exactly as it will be sent, as the person's own message.
        row.dataset.operation = "delegation";
        row.dataset.specialist = proposal.addressed_agent || "odyssey";
        const lang = documentImpl.documentElement?.lang || "es";
        row.append(element(documentImpl, "p", "", t("agentChat.proposalDelegation", {specialist: speakerIdentity(proposal.addressed_agent || "odyssey", lang).name})));
        row.append(element(documentImpl, "blockquote", "agent-proposal-request", proposal.request));
        if (proposal.separate_approval) row.append(element(documentImpl, "p", "agent-proposal-approval", t("capability.approval", {what: t(`capability.approval.${proposal.separate_approval}`)})));
      } else {
        const when = new Date(proposal.spec.anchor.at);
        const label = Number.isNaN(when.valueOf()) ? proposal.spec.anchor.at : when.toLocaleString(documentImpl.documentElement?.lang || "es", {dateStyle: "medium", timeStyle: "short"});
        const kind = {update: "agentChat.proposalUpdate", cancel: "agentChat.proposalCancel"}[proposal.operation] ?? "agentChat.proposal";
        row.dataset.operation = proposal.operation ?? "create";
        row.append(element(documentImpl, "p", "", t(kind, {text: proposal.spec.text, when: label})));
      }
      const decide = (decision) => () => void onDecide(proposal, decision);
      const acceptKey = delegation ? "agentChat.acceptDelegation" : proposal.operation === "cancel" ? "agentChat.acceptCancel" : proposal.operation === "update" ? "agentChat.acceptUpdate" : "agentChat.accept";
      const accept = element(documentImpl, "button", "gaia-primary", t(acceptKey, {specialist: speakerIdentity(proposal.addressed_agent || "odyssey", documentImpl.documentElement?.lang || "es").name})); accept.type = "button";
      const reject = element(documentImpl, "button", "gaia-secondary", t("agentChat.reject")); reject.type = "button";
      accept.disabled = reject.disabled = Boolean(state.sending);
      accept.addEventListener("click", decide("accept")); reject.addEventListener("click", decide("reject"));
      const buttons = element(documentImpl, "div", "agent-proposal-actions"); buttons.append(accept, reject);
      row.append(buttons);
      block.append(row);
    }
    extras.append(block);
  }
  // Iris's real charts for the agent's consultations (read only; nothing saved to her dashboard).
  for (const visual of (state.journal?.visuals ?? []).filter((row) => row.state === "ready" && (row.chart || row.spec))) {
    const relay = element(documentImpl, "section", "agent-relay");
    relay.dataset.specialist = "iris"; relay.dataset.visualId = visual.visual_id;
    const head = element(documentImpl, "p", "agent-relay-head");
    head.append(createSpeakerAvatarFor("iris", documentImpl), element(documentImpl, "span", "", t("agentChat.relayIris", {name: speakerIdentity("iris", documentImpl.documentElement?.lang || "es").name})));
    relay.append(head);
    try {
      if (visual.spec) {
        relay.append(renderVisual(visual.spec, {translate: t}));
        relay.append(saveToNoteButton({kind: "visual", data: visual.spec}, {request: olimpoPersonal.request, translate: t}));
      } else relay.append(renderInsightsChart(visual.chart, t));
    } catch { relay.append(element(documentImpl, "p", "", visual.title || visual.request)); }
    extras.append(relay);
  }
  const delegated = (state.journal?.actions ?? []).filter((row) => row.outcome === "delegated" && typeof row.conversation_id === "string");
  if (delegated.length) {
    const block = element(documentImpl, "section", "agent-delegations");
    for (const row of delegated.slice(-3)) {
      const target = {"tasks.create": "odyssey", "delegate.hermes.memory": "odyssey", "delegate.atenea.support": "athena_guide", "delegate.hefesto.schema": "hefesto"}[row.capability_id] ?? "odyssey";
      const open = element(documentImpl, "button", "gaia-secondary agent-delegation-open", t("agentChat.openDelegation", {name: speakerIdentity(target, documentImpl.documentElement?.lang || "es").name}));
      open.type = "button"; open.dataset.conversationId = row.conversation_id;
      open.addEventListener("click", () => documentImpl.dispatchEvent?.(new CustomEvent("odyssey:open-conversation", {detail: {conversation_id: row.conversation_id}})));
      block.append(open);
    }
    extras.append(block);
  }
  extras.append(element(documentImpl, "p", "agent-chat-scope", t("agentChat.scope")));
  return extras;
}

/** Open Gaia on a new draft (or on an existing one, or to edit a saved agent). */
export async function openGaiaDraft(surface, documentImpl = globalThis.document, {draftId = null, agentId = null, templateId = null, request = null} = {}) {
  useOlimpoRequest(request);
  const id = draftId ?? newClientId("gaia");
  openOlimpoAgent = null; openPersonalAgent = null;
  openGaia = {draft: null, sending: false, error: null};
  try {
    const result = draftId
      ? await olimpoCall("gaia_load", {draft_id: id})
      : await olimpoCall("gaia_begin", {draft_id: id, language: pageLanguage(), ...(agentId ? {agent_id: agentId} : {}), ...(templateId ? {template_id: templateId} : {})});
    openGaia.draft = result.draft;
    if (Array.isArray(result.scope_candidates) || (result.scope_candidates === null && "scope_candidates" in result)) {
      // #177: the first goal the person has is preselected; «a new goal» is always offered.
      // null: the goals cannot be listed now (said so; the root can be chosen later).
      const listed = result.scope_candidates;
      openGaia.scope = {candidates: listed, root: listed?.[0]?.id ?? null, alias: "",
        unreadable: result.scope_candidates_unreadable ?? 0};
    }
  } catch {
    openGaia = null;
    olimpoPersonal.notice = t("gaia.error");
  }
  renderOlimpo(surface, documentImpl);
}

/** Render the catalogue, an agent's sheet, or Gaia's panel. Native agents stay read-only. */
export function renderOlimpo(surface, documentImpl = globalThis.document, {request, devicePush} = {}) {
  if (!surface) return;
  useOlimpoRequest(request);
  if (typeof devicePush === "function") olimpoPersonal.devicePush = devicePush;
  const rerender = () => renderOlimpo(surface, documentImpl);
  const toCatalogue = () => { openOlimpoAgent = null; openPersonalAgent = null; openGaia = null; rerender(); surface.scrollTo?.(0, 0); };
  if (openGaia?.draft) {
    surface.replaceChildren(gaiaPanel(openGaia, documentImpl, rerender, toCatalogue));
    return;
  }
  if (openPersonalAgent) {
    const agent = olimpoPersonal.agents?.find((item) => item.agent_id === openPersonalAgent);
    if (agent) {
      const reloadMemory = async () => {
        try { personalMemory.set(agent.agent_id, (await olimpoCall("agent_memory", {agent_id: agent.agent_id, action: "list"})).memory); }
        catch { personalMemory.set(agent.agent_id, {revision: 0, entries: []}); }
        rerender();
      };
      if (!personalMemory.has(agent.agent_id)) void reloadMemory();
      // The space and the note types it needs (agent_types reads; it prepares only on a gesture).
      const reloadSpace = async () => {
        try {
          const [space, types] = await Promise.all([
            olimpoCall("agent_space", {agent_id: agent.agent_id}),
            olimpoCall("agent_types", {agent_id: agent.agent_id}).catch(() => null),
          ]);
          personalSpace.set(agent.agent_id, {...space, types});
          if (types?.revision !== undefined) agent.revision = types.revision;
        } catch { personalSpace.set(agent.agent_id, {sections: []}); }
        rerender();
      };
      if ((agent.space ?? []).length && !personalSpace.has(agent.agent_id)) {
        personalSpace.set(agent.agent_id, null);
        void reloadSpace();
      }
      const language = String(documentImpl.documentElement?.lang || "es").split("-")[0];
      const spaceActions = {
        reuse: async (role, typeId) => {
          try {
            const result = await olimpoCall("agent_types", {agent_id: agent.agent_id, expected_revision: agent.revision, bindings: {[role]: typeId}});
            agent.revision = result.revision;
          } catch { olimpoPersonal.notice = t("agentSpace.typesError"); }
          await reloadSpace();
        },
        prepare: async () => {
          try {
            const result = await olimpoCall("agent_types", {agent_id: agent.agent_id, prepare: true, language});
            personalSpace.delete(agent.agent_id);
            if (result.draft?.conversation_id) {
              documentImpl.dispatchEvent(new CustomEvent("odyssey:open-conversation", {detail: {conversation_id: result.draft.conversation_id}}));
              return;
            }
          } catch { olimpoPersonal.notice = t("agentSpace.typesError"); }
          await reloadSpace();
        },
      };
      const reloadActivation = async () => {
        try {
          const shown = await olimpoCall("agent_activation", {agent_id: agent.agent_id});
          personalActivation.set(agent.agent_id, shown);
          if (shown.agent) Object.assign(agent, shown.agent);
        } catch { personalActivation.set(agent.agent_id, null); olimpoPersonal.notice = t("personal.error"); }
        rerender();
      };
      if (!personalActivation.has(agent.agent_id)) { personalActivation.set(agent.agent_id, null); void reloadActivation(); }
      // #177: a native template's instance shows and edits its scope and alias.
      const reloadInstance = async () => {
        try { personalInstance.set(agent.agent_id, await olimpoCall("agent_instance", {agent_id: agent.agent_id, candidates: true, language: pageLanguage()})); }
        catch { personalInstance.set(agent.agent_id, null); }
        rerender();
      };
      const saveInstance = async (changes) => {
        try {
          const result = await olimpoCall("agent_instance", {agent_id: agent.agent_id, expected_revision: agent.revision, candidates: true, language: pageLanguage(), ...changes});
          Object.assign(agent, result.agent, {label: result.label, scope_label: result.scope_label});
          if (!("alias" in result.agent)) delete agent.alias;
          personalInstance.set(agent.agent_id, result);
          personalSpace.delete(agent.agent_id);
        } catch { olimpoPersonal.notice = t("instance.error"); }
        rerender();
      };
      if (agent.template_id && !personalInstance.has(agent.agent_id)) { personalInstance.set(agent.agent_id, null); void reloadInstance(); }
      const sheet = personalSheet(agent, {memory: personalMemory.get(agent.agent_id), space: personalSpace.get(agent.agent_id), spaceActions,
        instance: personalInstance.get(agent.agent_id), saveInstance,
        view: personalView.get(agent.agent_id) ?? "today",
        setView: (view) => { personalView.set(agent.agent_id, view); rerender(); surface.scrollTo?.(0, 0); },
        activation: personalActivation.get(agent.agent_id), reloadActivation, reloadMemory}, documentImpl, rerender, toCatalogue,
        (item) => void openGaiaDraft(surface, documentImpl, {agentId: item.agent_id}),
        (item, conversationId = null, newThread = false) => openAgentThread(documentImpl, item.agent_id, {conversationId, newThread}));
      surface.replaceChildren(sheet);
      if (olimpoPersonal.notice) { sheet.append(element(documentImpl, "p", "olimpo-notice", olimpoPersonal.notice)); olimpoPersonal.notice = null; }
      return;
    }
    if (olimpoPersonal.agents === null) void loadPersonalAgents(rerender);
    else openPersonalAgent = null;
  }
  const open = agent => { openOlimpoAgent = agent.id; renderOlimpo(surface, documentImpl); surface.scrollTo?.(0, 0); };
  const openPersonal = (agent) => { openOlimpoAgent = null; openPersonalAgent = agent.agent_id; personalView.delete(agent.agent_id); personalSpace.delete(agent.agent_id); personalActivation.delete(agent.agent_id); personalInstance.delete(agent.agent_id); rerender(); surface.scrollTo?.(0, 0); };
  // The person's agents load once; afterwards the list stays on screen and is read again in the
  // background, at most every half minute (#190: labels follow the root notes as they are now).
  const stale = olimpoPersonal.agents !== null && Date.now() - olimpoPersonal.loadedAt > PERSONAL_REFRESH_MS;
  if ((olimpoPersonal.agents === null || stale) && olimpoPersonal.request) void loadPersonalAgents(rerender);
  const current = olimpoAgents().find(agent => agent.id === openOlimpoAgent);
  if (current) {
    surface.replaceChildren(agentSheet(current, documentImpl, () => { openOlimpoAgent = null; renderOlimpo(surface, documentImpl); }, rerender, openPersonal));
    surface.querySelector?.(".olimpo-sheet-back")?.focus?.();
    return;
  }
  const section = (titleKey, hintKey, cards, lead = []) => {
    const block = documentImpl.createElement("section"); block.className = "olimpo-section";
    const heading = documentImpl.createElement("h2"); heading.textContent = t(titleKey);
    const grid = documentImpl.createElement("div"); grid.className = "olimpo-grid"; grid.append(...cards);
    const hint = documentImpl.createElement("p"); hint.className = "olimpo-hint"; hint.textContent = t(hintKey);
    block.append(heading, ...lead, grid, hint);
    return block;
  };
  const create = olimpoPersonal.request ? () => void openGaiaDraft(surface, documentImpl) : null;
  // #190: one portrait per template, its instances inside its sheet; Gaia's own agents follow,
  // with the card to create one.
  const archetypes = offeredArchetypes();
  const grouped = new Set(archetypes.map((agent) => agent.template));
  const personal = section("olimpo.personal", create ? "olimpo.personal.ready" : "olimpo.personal.hint", [
    ...archetypes.map((archetype) => agentCard(archetype, documentImpl, open, instancesOf(archetype).length)),
    ...(olimpoPersonal.agents ?? []).filter((agent) => !grouped.has(agent.template_id)).map((agent) => personalCard(agent, documentImpl, openPersonal)),
    newAgentCard(documentImpl, create),
  ]);
  if (olimpoPersonal.notice) { personal.append(element(documentImpl, "p", "olimpo-notice", olimpoPersonal.notice)); olimpoPersonal.notice = null; }
  surface.replaceChildren(
    section("olimpo.natives", "olimpo.natives.hint", NATIVE_AGENTS.map(agent => agentCard(agent, documentImpl, open))),
    personal,
  );
}

/** Leave any open sheet: the next render shows the catalogue, with the agents already loaded
 * (read again in the background when older than half a minute; #190). */
export function closeOlimpoSheet() {
  openOlimpoAgent = null; openPersonalAgent = null; openGaia = null;
}

const SVG_NS = "http://www.w3.org/2000/svg";
// [tag, attributes, children]: built with createElementNS, never parsed from markup.
const HERO_ART = [
  ["defs", {}, [
    ["linearGradient", {id: "odyssey-hero-sky", x1: "0", y1: "0", x2: "0", y2: "1"}, [
      ["stop", {offset: "0", "stop-color": "#2a2140"}], ["stop", {offset: ".55", "stop-color": "#7a5a7d"}],
      ["stop", {offset: ".72", "stop-color": "#e2a982"}], ["stop", {offset: ".73", "stop-color": "#3b4766"}],
      ["stop", {offset: "1", "stop-color": "#1b2033"}]]],
    ["linearGradient", {id: "odyssey-hero-sun", x1: "0", y1: "0", x2: "0", y2: "1"}, [
      ["stop", {offset: "0", "stop-color": "#fbe3b0"}], ["stop", {offset: "1", "stop-color": "#f0a77f", "stop-opacity": "0"}]]]]],
  ["rect", {width: "400", height: "240", fill: "url(#odyssey-hero-sky)"}],
  ["circle", {cx: "300", cy: "172", r: "26", fill: "url(#odyssey-hero-sun)", opacity: ".9"}],
  ["path", {d: "M0 176h400", stroke: "#f3c79e", "stroke-opacity": ".5"}],
  ["path", {d: "M40 190h18M88 202h32M136 214h18M184 190h32M232 202h18M280 214h32M328 190h18", stroke: "#f3c79e", "stroke-opacity": ".25"}],
  ["path", {d: "M18 168q30-10 52 0zM340 170q24-14 60-4v4z", fill: "#2b2a3c"}],
  ["path", {d: "M70 146C120 96 170 176 220 122S300 86 330 136", fill: "none", stroke: "#f6e7c8", "stroke-opacity": ".55", "stroke-dasharray": "2 5"}],
  ["path", {d: "M70 146h.01M132 130h.01M220 122h.01M276 100h.01M330 136h.01", stroke: "#fff4d8", "stroke-width": "4.4", "stroke-linecap": "round"}],
  ["g", {transform: "translate(150 150)"}, [
    ["path", {d: "M0 22h44l-6 7H6z", fill: "#3a2c2a"}], ["path", {d: "M22-14v36", stroke: "#3a2c2a", "stroke-width": "1.5"}],
    ["path", {d: "M23-12q16 14 0 30z", fill: "#f2e2c8"}], ["path", {d: "M21-8q-12 12 0 26z", fill: "#e8d2b4"}]]],
];

function svgNode(documentImpl, [tag, attributes, children = []]) {
  const node = documentImpl.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  for (const child of children) node.append(svgNode(documentImpl, child));
  return node;
}

/** The journey image of Athena's welcome: a calm sea at dusk, a small sail and a dotted route of memories. */
/** The approved Odyssey emblem, 96 px (shown at 24–44 px, sharp up to 2x). */
export const BRAND_EMBLEM_URL = "./portraits/odyssey-compass-96.webp";

export function createJourneyHero(documentImpl = globalThis.document) {
  const hero = documentImpl.createElement("section");
  hero.className = "odyssey-journey-hero";
  const art = svgNode(documentImpl, ["svg", {viewBox: "0 0 400 240", preserveAspectRatio: "xMidYMid slice", "aria-hidden": "true"}, HERO_ART]);
  const text = documentImpl.createElement("div"); text.className = "odyssey-journey-text";
  // The approved Odyssey emblem (Edgar, 23/12/2026): the golden compass on purple, as cut.
  const brand = documentImpl.createElement("p"); brand.className = "odyssey-journey-brand";
  const emblem = documentImpl.createElement("img");
  emblem.className = "brand-emblem odyssey-journey-emblem"; emblem.src = BRAND_EMBLEM_URL; emblem.alt = ""; emblem.width = 44; emblem.height = 44; emblem.decoding = "async";
  brand.append(emblem, documentImpl.createTextNode("Odyssey"));
  const tagline = documentImpl.createElement("p"); tagline.className = "odyssey-journey-tagline"; tagline.textContent = t("olimpo.tagline");
  text.append(brand, tagline);
  hero.append(art, text);
  return hero;
}
