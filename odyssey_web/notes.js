/** In-memory presentation/state controller for the dependency-free Notes application view. */
import {NotesRequestError, requestNotes} from "./notes-client.js";
import {createIcon} from "./icons.js";
import {createSpeakerAvatarFor, speakerIdentity} from "./speaker-identities.js";
import {uiPropertyLabel, uiText as t} from "./ui-text.js";
import {renderInsightsChart} from "./insights-chart.js";

const TYPE_PRESENTATION = Object.freeze({
  project: {label: "Proyecto", paths: ["m12 3 8 4.5-8 4.5L4 7.5 12 3Z", "m4 12.5 8 4.5 8-4.5", "m4 17 8 4.5 8-4.5"]},
  event: {label: "Evento", paths: ["M5 5h14v15H5z", "M8 3v4m8-4v4M5 9h14", "m9 14 2 2 4-4"]},
  task: {label: "Tarea", paths: ["M5 4h14v16H5z", "m8 12 2.5 2.5L16 9"]},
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
} = {}) {
  const state = {
    query: "", filters: [], sort: "relevance", items: [], cursor: null, loading: false,
    current: null, back: [], forward: [], feedScroll: 0, historical: false, mode: "feed",
    snapshot: null, total: 0, capabilities: {types: [], fields: []}, editing: false, metadataEditing: false,
    groups: new Map(), typeFilters: new Map(), openTypeFilter: null, expandedTypes: new Set(), collapsedTypes: new Set(), pendingGroupRefresh: false, refreshNeeded: false, detailRefreshNeeded: false,
    backlinks: new Map(), backlinkGeneration: 0, detailRequestVersion: 0,
    forgeDraft: null, forgeScope: null, forgeEditorTarget: null, forgeSourceType: null, forgePage: null, forgeRouteActive: false, forgeOpening: false, forgeReturnToChat: false, forgeSave: Promise.resolve(),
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
  let definitionDialog = null;

  function openDefinition(selected = null) {
    const types = state.capabilities.types.filter(type => typeof type.description === "string" && Array.isArray(type.properties));
    if (!types.length) return;
    if (definitionDialog?.open) definitionDialog.close();
    definitionDialog?.remove();
    const dialog = document.createElement("dialog");
    definitionDialog = dialog;
    dialog.className = "notes-filter-sheet notes-definition-sheet";
    const heading = document.createElement("header");
    heading.className = "notes-filter-sheet-header";
    const title = document.createElement("h2");
    title.id = "notes-definition-title";
    title.textContent = selected ? definitionTypeLabel(selected) : t("schema.catalog");
    dialog.setAttribute("aria-labelledby", title.id);
    if (selected) heading.append(typeBadge(selected.id, selected));
    heading.append(title, iconButton("close", t("ui.close"), () => dialog.close()));
    const content = document.createElement("div");
    content.className = "notes-definition-content";
    if (selected) {
      content.append(definitionText(selected));
      const subtitle = document.createElement("h3");
      subtitle.textContent = t("schema.properties");
      content.append(subtitle);
      if (!selected.properties.length) {
        const empty = document.createElement("p");
        empty.textContent = t("schema.noProperties");
        content.append(empty);
      }
      for (const field of selected.properties) {
        const row = document.createElement("section");
        row.className = "notes-definition-property";
        const name = document.createElement("strong");
        name.textContent = localizedName(field, field.name || uiPropertyLabel(field.id));
        const format = document.createElement("span");
        format.className = "notes-definition-format";
        const kind = field.enum?.length ? "enum" : field.format === "date-time" ? "date-time" : field.value_type;
        const key = `schema.format.${kind}`;
        format.textContent = t(key) === key ? kind : t(key);
        row.append(name, format, definitionText(field));
        if (!selected.managed_by) {
          const editProperty = button(forgeText("edit"), () => void startForge({kind: "edit_property", type_id: selected.id, property_id: field.id}, selected.id));
          editProperty.className = "forge-inline-action";
          row.append(editProperty);
        }
        content.append(row);
      }
      if (!selected.managed_by || state.forgeDraft) {
        const actions = document.createElement("div");
        actions.className = "forge-catalog-actions";
        if (!selected.managed_by) actions.append(
          button(forgeText("editType"), () => void startForge({kind: "edit_type", type_id: selected.id}, selected.id)),
          button(forgeText("newProperty"), () => void startForge({kind: "create_property", type_id: selected.id}, selected.id)),
        );
        if (state.forgeDraft) actions.append(button(forgeText("resume"), () => void resumeForge()));
        content.append(actions);
      }
    } else {
      for (const type of types) {
        const entry = button(definitionTypeLabel(type), () => openDefinition(type));
        entry.className = "notes-definition-catalog-entry";
        entry.prepend(typeBadge(type.id, type));
        content.append(entry, definitionText(type));
      }
      if (state.forgeDraft) {
        const resume = button(forgeText("resume"), () => void resumeForge());
        resume.className = "forge-catalog-resume";
        content.prepend(resume);
      }
    }
    const feedback = document.createElement("p");
    feedback.className = "forge-open-status";
    feedback.setAttribute("role", "status");
    feedback.hidden = true;
    content.prepend(feedback);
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
    const strings = {
      es: {newType:"Crear tipo",edit:"Editar",editType:"Editar tipo",newProperty:"Nueva propiedad",resume:"Continuar borrador",back:"Volver a Hades",chat:"Habla con Hefesto",send:"Enviar",save:"Guardar edición",manual:"Editar propuesta",chatView:"Volver al chat",apply:"Crear",name:"Nombre",short:"Significado breve",full:"Definición completa",property:"Propiedad",format:"Formato",text:"Texto",integer:"Número entero",date:"Fecha",dateTime:"Fecha y hora",textList:"Lista de textos",person:"Persona",required:"Las propiedades nuevas son opcionales.",scope:"Alcance",saved:"Cambios guardados.",saving:"Guardando…",publishDone:"Tipo creado y disponible.",definition:"Pide cambios o ajusta el borrador directamente.",properties:"propiedades",confirmCreate:"¿Crear"},
      ca: {newType:"Crear tipus",edit:"Editar",editType:"Editar tipus",newProperty:"Propietat nova",resume:"Continua l’esborrany",back:"Torna a Hades",chat:"Parla amb Hefest",send:"Envia",save:"Desa l’edició",manual:"Edita la proposta",chatView:"Torna al xat",apply:"Crear",name:"Nom",short:"Significat breu",full:"Definició completa",property:"Propietat",format:"Format",text:"Text",integer:"Nombre enter",date:"Data",dateTime:"Data i hora",textList:"Llista de textos",person:"Persona",required:"Les propietats noves són opcionals.",scope:"Abast",saved:"Canvis desats.",saving:"Desant…",publishDone:"Tipus creat i disponible.",definition:"Demana canvis o ajusta directament l’esborrany.",properties:"propietats",confirmCreate:"Crear"},
      fr: {newType:"Créer un type",edit:"Modifier",editType:"Modifier le type",newProperty:"Nouvelle propriété",resume:"Reprendre le brouillon",back:"Retour à Hadès",chat:"Parlez avec Héphaïstos",send:"Envoyer",save:"Enregistrer",manual:"Modifier",chatView:"Retour au chat",apply:"Créer",name:"Nom",short:"Sens en bref",full:"Définition complète",property:"Propriété",format:"Format",text:"Texte",integer:"Nombre entier",date:"Date",dateTime:"Date et heure",textList:"Liste de textes",person:"Personne",required:"Les nouvelles propriétés sont facultatives.",scope:"Portée",saved:"Modifications enregistrées.",saving:"Enregistrement…",publishDone:"Type créé et disponible.",definition:"Demandez une modification ou ajustez le brouillon.",properties:"propriétés",confirmCreate:"Créer"},
      en: {newType:"Create type",edit:"Edit",editType:"Edit type",newProperty:"New property",resume:"Resume draft",back:"Back to Hades",chat:"Talk with Hephaestus",send:"Send",save:"Save",manual:"Edit",chatView:"Back to chat",apply:"Create",name:"Name",short:"Brief meaning",full:"Complete definition",property:"Property",format:"Format",text:"Text",integer:"Whole number",date:"Date",dateTime:"Date and time",textList:"List of text",person:"Person",required:"New properties are optional.",scope:"Scope",saved:"Changes saved.",saving:"Saving…",publishDone:"Type created and available.",definition:"Ask for changes or edit the draft directly.",properties:"properties",confirmCreate:"Create"},
    };
    return strings[language]?.[key] || strings.en[key] || key;
  }

  function languageText(values) {
    const language = document.documentElement.lang || "en";
    return values[language] || values.en;
  }

  async function startForge(scope, sourceType = null, returnToChat = false) {
    if (state.forgeOpening) return;
    const dialog = definitionDialog?.open ? definitionDialog : null;
    const feedback = dialog?.querySelector(".forge-open-status") || status;
    const controls = dialog?.querySelectorAll(".forge-inline-action, .forge-catalog-actions button") || [];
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

  async function resumeForge() {
    if (!state.forgeDraft || !state.forgeScope) return;
    await startForge(state.forgeScope, state.forgeSourceType);
  }

  function enterForgeRoute() {
    if (state.forgeRouteActive) return;
    history.pushState({odysseyForgeDraft:state.forgeDraft.draft_id}, "", "#forge");
    state.forgeRouteActive = true;
  }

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
    heading.textContent = scope.kind === "create_type" ? forgeText("newType") :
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
        const name=document.createElement("strong"); name.textContent=localized(field)||field.name||field.id;
        const short=document.createElement("p"); short.textContent=localizedBrief(field)||field.description||"";
        const format=document.createElement("small"); format.className="forge-format-label"; format.textContent=`${humanFormat(field)}${humanConstraintSummary(field.constraints)}`;
        const fieldDetails=document.createElement("details"); const fieldSummary=document.createElement("summary"); fieldSummary.textContent=forgeText("full");
        const fieldBody=document.createElement("p"); fieldBody.textContent=field.semantic_definition||field.description||"";
      const pencil=button(forgeText("manual"),()=>{state.forgeEditorTarget={kind:"property",type_id:type.id,property_id:field.id};drawForgePage(sourceType);state.forgePage.classList.add("forge-manual-open");});
        pencil.className="forge-pencil"; pencil.replaceChildren(createIcon("edit")); pencil.setAttribute("aria-label",forgeText("manual"));
        fieldDetails.append(fieldSummary,fieldBody); row.append(name,short,format,fieldDetails,pencil); previewBody.append(row);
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
        const title=document.createElement("strong"); title.textContent=localized(currentType)||currentType.name;
        const brief=document.createElement("p"); brief.textContent=localizedBrief(currentType)||"";
        const full=document.createElement("details"); const summary=document.createElement("summary"); summary.textContent=forgeText("full"); const body=document.createElement("p"); body.textContent=currentType.semantic_definition||currentType.description||""; full.append(summary,body);
        const pencil=button(forgeText("manual"),()=>{state.forgeEditorTarget={kind:"type",type_id:currentType.id};drawForgePage(sourceType);state.forgePage.classList.add("forge-manual-open");}); pencil.className="forge-pencil"; pencil.replaceChildren(createIcon("edit")); pencil.setAttribute("aria-label",forgeText("manual"));
        typeCard.append(title,brief,full);
        if (scope.kind !== "create_type") typeCard.append(previewBody);
        typeCard.append(pencil);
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
        paintHistory();
        drawForgePage(sourceType);
      } catch (error) { status.textContent=error.message; send.disabled=false; }
    });
    const actions = document.createElement("div"); actions.className="forge-publication-actions";
    const createLabel = target
      ? `${languageText({es:"Crear",ca:"Crear",fr:"Créer",en:"Create"})} ${target.presentation?.names?.[document.documentElement.lang] || target.name} · ${target.properties?.length || 0} ${forgeText("properties")}`
      : forgeText("newType");
    const approve = button(scope.kind === "create_type" ? createLabel : forgeText("apply"), async () => {
      approve.disabled=true;
      try {
        if (!window.confirm(scope.kind === "create_type" ? `${forgeText("confirmCreate")} ${approve.textContent.replace(/^Crear\s|^Créer\s|^Create\s/, "")} ?` : `${forgeText("apply")} ?`)) { approve.disabled=false; return; }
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
    actions.append(approve); conversation.insertBefore(actions, messages);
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
      const results = await Promise.allSettled(types.map((type) => loadGroup(type.id, {reset, mode, render: false})));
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
    const hasDefinition = typeof type.description === "string" && Array.isArray(type.properties);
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
    if (state.current && detail && !detail.hidden) {
      if (state.detailRefreshNeeded) void open(state.current.note.id, {history: false});
      return;
    }
    if (!listView.hidden) void refreshCurrentList();
  }

  async function open(id, {history = true} = {}) {
    const requestVersion = ++state.detailRequestVersion;
    state.backlinks.clear();
    state.backlinkGeneration += 1;
    try {
      const value = await requestNotes({endpoint, operation: "detail", payload: {note_id: id}});
      if (requestVersion !== state.detailRequestVersion) return;
      if (history && state.current) {
        state.back.push(state.current.note.id);
        state.forward = [];
      }
      state.current = value;
      state.openTypeFilter = null;
      state.detailRefreshNeeded = false;
      state.editing = false;
      state.feedScroll = list.scrollTop;
      renderDetail();
    } catch {
      if (requestVersion !== state.detailRequestVersion) return;
      status.textContent = t("notes.openError");
    }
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
    const metadataForm = state.editing && value.mutation ? document.createElement("form") : null;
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
    headerControls.append(edit);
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
    const propertyKeys = metadataForm
      ? [...new Set([...Object.keys(value.note.properties), ...editableDefinitions.map((field) => field.id)])]
      : Object.keys(value.note.properties);
    for (const key of propertyKeys) {
      const definition = (value.editable_properties ?? []).find((field) => field.id === key);
      const raw = value.note.properties[key];
      if (metadataForm && definition) {
        property(properties, uiPropertyLabel(key), createMetadataField({
          ...definition, value: raw, present: key === "name" || Object.hasOwn(value.note.properties, key),
        }));
      } else if (definition && ["note", "array[note]"].includes(definition.value_type)) {
        const values = Array.isArray(raw) ? raw : raw == null ? [] : [raw];
        const rendered = document.createElement("span");
        rendered.dataset.propertyValue = "true";
        for (const id of values) {
          const option = definition.reference_options?.find((item) => item.id === id);
          const target = {id, name: option?.name ?? t("notes.unavailableTitle"), type: option?.type};
          rendered.append(createReferenceChip(target, () => { if (!option?.unavailable) void open(id); }, {className: "note-property-reference reference-chip", ariaLabel: target.name}));
        }
        property(properties, uiPropertyLabel(key), rendered);
      } else {
        property(properties, uiPropertyLabel(key), raw);
      }
    }
    property(properties, t("notes.createdAt"), readableDate(value.note.created_at));
    property(properties, t("notes.updatedAt"), readableDate(value.note.updated_at));
    const tags = document.createElement("p");
    tags.className = "note-tags";
    tags.textContent = value.note.tags.map((tag) => `#${tag}`).join(" ");
    const body = document.createElement("article");
    body.className = "note-body";
    const timeline = createFactTimeline(body, open);
    renderBody(body, value.body_blocks, open, metadataForm && value.mutation
      ? (locator, control) => void deleteFact(value, locator, control)
      : null, timeline, value.mutation
      ? (locator, reference, control, factText) => void editFactReference(value, locator, reference, control, factText)
      : null, Boolean(metadataForm));
    if (metadataForm) {
      metadataForm.append(header, controls, properties, tags, body);
      detail.replaceChildren(metadataForm);
      metadataForm.addEventListener("submit", (event) => {
        event.preventDefault();
        void saveMetadata(value, metadataForm);
      });
    } else detail.replaceChildren(header, controls, properties, tags, body);
    void appendBacklinks(timeline, value.note.id, Boolean(metadataForm));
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
    const viewVersion = state.detailRequestVersion;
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
      for (const optionData of field.reference_options ?? []) {
        const option = document.createElement("option");
        option.value = optionData.id;
        option.textContent = optionData.name;
        option.selected = selected.has(optionData.id);
        input.append(option);
      }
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
    return input;
  }

  function mutationErrorMessage(error) {
    if (error instanceof NotesRequestError && ["STALE_NOTE", "FACT_UNAVAILABLE", "NOTE_UNAVAILABLE"].includes(error.code)) return t("notes.staleMutation");
    return t("notes.mutationError");
  }

  async function appendBacklinks(timeline, id, editing = false) {
    const generation = state.backlinkGeneration;
    try {
      let value = state.backlinks.get(id);
      if (!value) {
        value = await requestNotes({endpoint, operation: "backlinks", payload: {note_id: id}});
        if (generation !== state.backlinkGeneration || state.current?.note?.id !== id) return;
        state.backlinks.set(id, value);
      }
      if (generation !== state.backlinkGeneration || state.current?.note?.id !== id) return;
      for (const item of value.items) {
        for (const field of item.property_links ?? []) {
          const entry = document.createElement("li");
          entry.className = `note-property-incoming type-${item.source.type}${item.source.identity_role === "self" ? " is-self" : ""}`;
          const content = document.createElement("span");
          content.className = "note-fact-content";
          content.textContent = `${uiPropertyLabel(field)} · ${state.current.note.name}`;
          const origin = createReferenceChip(
            {...item.source, name: t("notes.origin", {name: incomingSourceLabel(item.source)})},
            () => void open(item.source.id),
            {className: "note-fact-origin reference-chip", ariaLabel: t("notes.openOrigin", {name: item.source.name})},
          );
          entry.append(content, origin);
          timeline.ensure(null).list.append(entry);
        }
        for (const snippet of item.snippets) {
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
    } catch {
      if (generation !== state.backlinkGeneration || state.current?.note?.id !== id) return;
      const warning = document.createElement("p");
      warning.className = "note-fact-more";
      warning.textContent = t("notes.backlinksError");
      timeline.ensure(null).section.append(warning);
    }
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
        container.append(selectField(`filter-${field.id}`, filterLabel(field.id), field.reference_options ?? []));
      } else if (field.value_type === "array[note]" && field.operators.includes("contains")) {
        container.append(selectField(`filter-${field.id}`, filterLabel(field.id), field.reference_options ?? [], {multiple: true}));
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
      } else if (field.value_type === "array[note]") {
        const selected = new Set(filters.filter(f => f.field === field.id && f.op === "contains").map(f => f.value));
        for (const option of root.querySelector(`#${prefix}`)?.children ?? []) option.selected = selected.has(option.value);
      } else if (field.value_type === "note") {
        const value = filters.find(f => f.field === field.id && f.op === "eq")?.value;
        setFormValue(prefix, value === undefined ? "" : String(value), root);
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
        if (value) next.push({field: field.id, op: "eq", value});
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
  list.addEventListener("scroll", () => {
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
  return createReferenceChip(note, action, {
    tagName: "button",
    className: "note-row note-chip reference-chip",
    ariaLabel: `${typeLabel(note.type, definition)} · ${note.name}`,
  });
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
      root.replaceChildren(...nodes);
      return group;
    },
  };
}

function renderBody(parent, blocks, open, removeFact = null, timeline = null, editReference = null, editing = false) {
  if (!blocks.length) {
    const empty = document.createElement("p");
    empty.className = "note-empty-body";
    empty.textContent = t("notes.additionalEmpty");
    parent.append(empty);
    return;
  }
  let list = null;
  let captureHeading = null;
  for (const block of blocks) {
    if (block.kind === "heading" && captureDate(block.segments)) {
      captureHeading = block.segments;
      timeline.ensure(captureHeading);
      list = null;
      continue;
    }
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
        parent.append(list);
      }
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
      list.append(item);
      continue;
    }
    captureHeading = null;
    list = null;
    if (block.structural_title === true) continue;
    const element = document.createElement(block.kind === "heading" ? "h3" : "p");
    appendBodySegments(element, block.segments, open);
    parent.append(element);
  }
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
    } else parent.append(document.createTextNode(segment.text));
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
}

/** Shared revision-bound picker for Hades, Kronos and thread fact occurrences. */
export function openFactReferenceEditor({
  endpoint = "/api/notes", noteId, mutation, factLocator, reference, factText = "", control,
  beforeSave = () => true, onSaved = () => {}, onError = () => {},
}) {
  if (!mutation || !factLocator || !Number.isInteger(reference.reference_index)) return;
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
      await requestNotes({endpoint, operation: "update_fact_reference", payload: {
        note_id: noteId, fact_locator: factLocator, reference_index: reference.reference_index,
        target_id: targetId, ...(targetIds !== undefined ? {target_ids: targetIds} : {}),
        expected_revision: mutation.revision, expected_source_hash: mutation.source_hash,
        request_id: `notes-${Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("")}`,
      }});
      close();
      await onSaved();
    } catch (error) {
      showError();
      onError(error);
      if (control) control.disabled = false;
    } finally { saving = false; updateSaveControl(); }
  };
  if (Array.isArray(reference.targetIds)) { void save(null, reference.targetIds); return; }
  if (!reference.group_id && reference.status !== "pending") return;
  const dialog = document.createElement("dialog");
  dialog.className = "note-reference-dialog";
  const form = document.createElement("form");
  form.className = "note-reference-picker";
  const title = document.createElement("h2");
  title.textContent = reference.group_id && reference.memberIds?.length ? t("references.add") : t("references.resolve");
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
  actions.append(saveGroup, cancel);
  const feedback = document.createElement("p");
  feedback.className = "note-reference-feedback";
  showError = () => { feedback.textContent = t("notes.mutationError"); };
  form.append(title, description, fact, groupToggle, query, search, atlasSearch, results, selection, feedback, actions);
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
  renderSelection();
  dialog.showModal();
  query.focus();
  void lookup(reference.mention || "", {contextual: true});
}
export function appendBodySegments(parent, segments, open, onRendered = null) {
  appendReferenceSegments(parent, segments, {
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
} = {}) {
  for (const segment of segments ?? []) {
    const text = String(segment?.text ?? "");
    const targetId = typeof segment?.target_id === "string" ? segment.target_id : "";
    const type = typeof segment?.target_type === "string" ? segment.target_type : "";
    const pending = segment?.status === "pending";
    if ((!targetId && !pending) || !type) {
      parent.append(documentImpl.createTextNode(text));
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
function readableDate(value) { const parsed = new Date(value); return Number.isNaN(parsed.valueOf()) ? value : parsed.toLocaleDateString(); }
