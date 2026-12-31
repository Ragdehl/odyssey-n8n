/** Narrow, validated same-origin transport for the read-only Notes surface. */
import {validateOperational} from "./client.js";

export class NotesRequestError extends Error {
  /** Create a bounded Notes transport/contract error. */
  constructor(message, code = null) {
    super(message);
    this.name = "NotesRequestError";
    this.code = code;
  }
}

const EDITORIAL_KINDS = new Set(["text", "image", "code", "link_card", "visual", "iris_snapshot"]);
/** The note's editorial content in order (#187): keys to keep blocks, text to edit them. */
function validateEditorial(value) {
  if (value == null) return [];
  if (!Array.isArray(value)) throw new NotesRequestError("Detalle inválido.");
  return value.map((block) => {
    if (!block || !/^[0-9a-f]{12}-[0-9]{1,3}$/.test(String(block.key)) || !EDITORIAL_KINDS.has(block.kind)
      || (block.kind === "text" ? typeof block.text !== "string" : block.text !== undefined)) throw new NotesRequestError("Detalle inválido.");
    return block.kind === "text" ? {key: block.key, kind: "text", text: block.text} : {key: block.key, kind: block.kind};
  });
}

/** Request one typed Notes operation without granting browser-side semantic authority. */
export async function requestNotes({endpoint = "/api/notes", operation, payload = {}, fetchImpl = globalThis.fetch,
  monotonicImpl = globalThis.performance?.now?.bind(globalThis.performance)}) {
  if (!["capabilities", "query", "query_batch", "intelligent", "reference_atlas_search", "detail", "backlinks", "hierarchy", "delete_fact", "delete_note", "edit_metadata", "update_fact_reference", "anchor_fact_span", "create_note_for_reference", "undo_create_note_for_reference", "undo_reference_creation", "undo_editorial_edit", "forge_begin", "forge_load", "forge_update", "forge_approve", "forge_publish", "forge_turn", "forge_translate", "forge_case", "forge_decide", "review_open", "review_load", "review_state", "conversation_agent", "follow_up", "olimpo_agents", "gaia_begin", "gaia_load", "gaia_update", "gaia_turn", "gaia_simulate", "gaia_save", "gaia_close", "agent_activation", "link_preview", "upload_note_asset", "asset_sources", "remove_rich_block", "insert_rich_block", "edit_note_content", "agent_space", "agent_instance", "agent_types", "personal_agent_permissions", "personal_agent_delete", "agent_memory", "agent_chat_begin", "agent_chat_turn", "agent_chat_decide", "mnemosyne_state", "mnemosyne_settings", "mnemosyne_dismiss", "mnemosyne_answer", "mnemosyne_read"].includes(operation)) {
    throw new NotesRequestError("Operación de notas no compatible.");
  }
  let response;
  const started = typeof monotonicImpl === "function" ? monotonicImpl() : null;
  try {
    response = await fetchImpl(endpoint, {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: {Accept: "application/json", "Content-Type": "application/json"},
      body: JSON.stringify({operation, ...payload}),
    });
  } catch {
    throw new NotesRequestError("No se han podido cargar las notas.");
  }
  let value;
  try { value = await response.json(); } catch { throw new NotesRequestError("Odyssey devolvió notas inválidas."); }
  if (!response.ok || (typeof value?.error === "string" && typeof value?.kind !== "string")) {
    throw new NotesRequestError("No se ha podido completar la consulta.", typeof value?.error === "string" ? value.error : null);
  }
  const result = validateNotesResponse(value);
  const finished = typeof monotonicImpl === "function" ? monotonicImpl() : null;
  if (result.operational && typeof started === "number" && Number.isFinite(started) &&
      typeof finished === "number" && Number.isFinite(finished) && finished >= started) {
    result.operational.browser_product_duration_ms = finished - started;
  }
  return result;
}

/** Validate the small public Notes response union before it reaches rendering code. */
export function validateNotesResponse(value) {
  if (!value || typeof value !== "object" || Array.isArray(value) || typeof value.kind !== "string") {
    throw new NotesRequestError("Odyssey devolvió notas inválidas.");
  }
  if (value.kind === "capabilities") {
    if (!Array.isArray(value.types) || !Array.isArray(value.fields)) throw new NotesRequestError("Capacidades inválidas.");
    return {kind: "capabilities", types: value.types.map(validateType), fields: value.fields.map(validateField)};
  }
  if (value.kind === "page") return validatePage(value);
  if (value.kind === "page_batch") {
    if (!Array.isArray(value.pages) || value.pages.some((page) => page?.kind !== "page")) throw new NotesRequestError("Páginas de notas inválidas.");
    return {kind: "page_batch", pages: value.pages.map(validatePage)};
  }
  if (value.kind === "reference_candidates") {
    if (!Array.isArray(value.items)) throw new NotesRequestError("Candidatos de referencia inválidos.");
    return {kind: "reference_candidates", items: value.items.map(validateSummary)};
  }
  if (value.kind === "detail") {
    if (!isString(value.body) || !Array.isArray(value.body_blocks) || !Array.isArray(value.links)) throw new NotesRequestError("Detalle inválido.");
    const operational = optionalOperational(value.operational);
    return {kind: "detail", note: validateSummary(value.note), ...(value.contains_progress == null ? {} : {contains_progress: progressItem(value.contains_progress)}), body: value.body, editorial: validateEditorial(value.editorial), body_blocks: value.body_blocks.map(validateBodyBlock), links: value.links.map(validateLink), editable_properties: (value.editable_properties ?? []).map(validateEditableProperty), mutation: value.mutation === undefined ? null : validateMutationMetadata(value.mutation), ...(isText(value.managed_by) ? {managed_by: value.managed_by} : {}), ...(operational ? {operational} : {})};
  }
  if (value.kind === "backlinks") {
    if (!isText(value.target_id) || !Array.isArray(value.items) || !Number.isInteger(value.total) || !cursor(value.next_cursor)) throw new NotesRequestError("Enlaces entrantes inválidos.");
    return {kind: "backlinks", target_id: value.target_id, total: value.total, next_cursor: value.next_cursor,
      items: value.items.map(validateBacklink)};
  }
  if (value.kind === "hierarchy") {
    if (!isText(value.note_id) || !["ancestors", "descendants"].includes(value.direction) || !Array.isArray(value.items) ||
        !Number.isInteger(value.total) || !cursor(value.next_cursor) || !value.depth_counts || typeof value.depth_counts !== "object" ||
        value.items.some(item => !item || !Number.isInteger(item.depth) || item.depth < 1 || !isText(item.field))) throw new NotesRequestError("Jerarquía inválida.");
    return {kind: "hierarchy", note_id: value.note_id, direction: value.direction, total: value.total, next_cursor: value.next_cursor,
      depth_counts: Object.fromEntries(Object.entries(value.depth_counts).filter(([, count]) => Number.isInteger(count))),
      cycle_detected: value.cycle_detected === true,
      items: value.items.map(item => ({note: validateSummary(item.note), depth: item.depth, field: item.field}))};
  }
  if (value.kind === "mutation") {
    if (!["fact_deleted", "note_deleted", "reference_updated", "reference_unchanged", "metadata_updated", "metadata_unchanged", "note_created_for_reference", "note_creation_undone", "reference_creation_undone", "rich_block_added", "rich_block_removed", "note_content_edited"].includes(value.operation) || !isText(value.note_id) || !value.history || !isText(value.history.status)) throw new NotesRequestError("Mutación de nota inválida.");
    const mutation = {kind: "mutation", operation: value.operation, note_id: value.note_id, history: {status: value.history.status}};
    // A rich block's id lets the same person remove exactly that block (undo). Before #187 the
    // client rejected these two answers although Core had already applied the change.
    if (value.operation === "rich_block_added" || value.operation === "rich_block_removed") {
      const blockId = value.details?.block_id;
      return typeof blockId === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(blockId) ? {...mutation, details: {block_id: blockId}} : mutation;
    }
    if (value.operation !== "note_created_for_reference") return mutation;
    const details = value.details;
    if (details?.undo === "reference_creation") {
      // Created by an ordinary WRITE with Hermes (26/12/2026): Runtime keeps the undo record.
      if (!isText(details.source_note_id) || !isText(details.created?.id) || typeof details.created.name !== "string"
        || !isText(details.created.type) || !isText(details.request_id)
        || (value.message != null && typeof value.message !== "string")) throw new NotesRequestError("Mutación de nota inválida.");
      return {...mutation, message: value.message ?? null, details: {source_note_id: details.source_note_id,
        created: {id: details.created.id, name: details.created.name, type: details.created.type},
        request_id: details.request_id, undo: "reference_creation"}};
    }
    const previous = details?.previous_reference;
    if (!isText(details?.source_note_id) || !isText(details?.created?.id) || typeof details.created.name !== "string" || !isText(details.created.type)
      || !isText(previous?.role) || (previous.reason !== null && typeof previous.reason !== "string")
      || !Array.isArray(previous.candidate_ids) || previous.candidate_ids.some(id => !isText(id))) throw new NotesRequestError("Mutación de nota inválida.");
    return {...mutation, details: {source_note_id: details.source_note_id,
      created: {id: details.created.id, name: details.created.name, type: details.created.type},
      previous_reference: {role: previous.role, reason: previous.reason, candidate_ids: [...previous.candidate_ids]}}};
  }
  if (["forge_begin", "forge_load", "forge_update", "forge_approve", "forge_publish", "forge_case", "forge_decide"].includes(value.kind)) {
    if (!isText(value.draft_id) || !Number.isInteger(value.revision) || !value.document || typeof value.document !== "object") throw new NotesRequestError("Borrador de Forge inválido.");
    return value;
  }
  if (value.kind === "conversation_agent") {
    if (!isText(value.conversation_id) || !isText(value.agent) || !(value.draft_id === null || isText(value.draft_id))) throw new NotesRequestError("Agente de conversación inválido.");
    return value;
  }
  if (["review_open", "review_load", "review_state"].includes(value.kind)) {
    const review = value.review;
    if (!review || typeof review !== "object" || !isText(review.conversation_id) || !["open", "closed"].includes(review.state) || !isText(review.title)) throw new NotesRequestError("Revisión inválida.");
    return value;
  }
  if (value.kind === "follow_up") {
    if (!isText(value.conversation_id) || !validFollowUp(value.follow_up)) throw new NotesRequestError("Seguimiento inválido.");
    return value;
  }
  // Olimpo phase 2: personal agents, Gaia's drafts and agent memory (shapes owned by the runtime).
  if (value.kind === "olimpo_agents") {
    if (!Array.isArray(value.agents) || !Array.isArray(value.capabilities)) throw new NotesRequestError("Agentes inválidos.");
    return value;
  }
  if (value.kind.startsWith("gaia_") && value.draft && typeof value.draft === "object" && isText(value.draft.draft_id)) return value;
  if (["personal_agent_permissions"].includes(value.kind) && value.agent && isText(value.agent.agent_id)) return value;
  if (value.kind === "personal_agent_delete" && isText(value.agent_id) && value.deleted === true) return value;
  if (value.kind === "agent_memory" && value.memory && Array.isArray(value.memory.entries)) return value;
  // An agent's space, the note types it needs and its periodic activation (Quirón v1, 28/12):
  // accepted here since 29/12; before, the browser refused them and the space never showed.
  if (value.kind === "agent_space" && isText(value.agent_id) && Array.isArray(value.sections)) return value;
  if (value.kind === "agent_types" && isText(value.agent_id) && Array.isArray(value.types)) return value;
  // #177: an instance's alias and scope (and the notes that may be its root).
  if (value.kind === "agent_instance" && value.agent && isText(value.agent.agent_id) && Array.isArray(value.root_types)) return value;
  if (value.kind === "agent_activation" && value.agent && isText(value.agent.agent_id)) return value;
  // Olimpo phase 3: a personal agent's own thread, its turn and the person's answer to a proposal.
  if (value.kind.startsWith("agent_chat_") && isText(value.conversation_id) && value.journal && Array.isArray(value.journal.proposals)) {
    if (value.kind === "agent_chat_begin" && (!value.agent || !isText(value.agent.agent_id) || !Array.isArray(value.turns))) throw new NotesRequestError("Agente inválido.");
    if (value.kind === "agent_chat_turn" && (!value.turn || typeof value.turn.answer !== "string")) throw new NotesRequestError("Turno inválido.");
    if (value.kind === "agent_chat_decide" && (!value.proposal || !isText(value.proposal.status))) throw new NotesRequestError("Propuesta inválida.");
    if (value.kind === "agent_chat_decide" && value.delegation != null && (!isText(value.delegation.conversation_id) || !isText(value.delegation.request_id) || !isText(value.delegation.message))) throw new NotesRequestError("Delegación inválida.");
    return value;
  }
  // Mnemósine (26/12/2026): its state, settings, a dismissal and the person's reply.
  if (value.kind === "mnemosyne_state" && value.settings && typeof value.settings === "object" && Array.isArray(value.messages) && Array.isArray(value.steps)) return value;
  if (value.kind === "mnemosyne_settings" && value.settings && typeof value.settings === "object") return value;
  if (value.kind === "mnemosyne_dismiss" && isText(value.status)) return value;
  if (value.kind === "mnemosyne_read" && Number.isInteger(value.read)) return value;
  if (value.kind === "mnemosyne_answer" && isText(value.conversation_id) && value.response && typeof value.response === "object") return value;
  if (value.kind === "forge_translate" && value.draft && typeof value.draft === "object") return value;
  if (value.kind === "forge_turn" && typeof value.assistant_text === "string" && value.draft && typeof value.draft === "object") return value;
  // A stored image and a link preview (rich note content). Until 30/12 the browser refused both
  // shapes, so adding an image or a link card failed after the runtime had answered (#188).
  if (value.kind === "note_asset" && /^[0-9a-f]{24}\.(?:webp|svg)$/.test(String(value.asset)) && isText(value.media_type) && Number.isInteger(value.size)) return value;
  if (value.kind === "link_preview" && typeof value.available === "boolean") return value;
  // #188: stored photos as page sources, by their stable names.
  if (value.kind === "asset_sources" && value.sources && typeof value.sources === "object" && !Array.isArray(value.sources) &&
      Object.entries(value.sources).every(([name, src]) => /^[0-9a-f]{24}\.(?:webp|svg)$/.test(name) && typeof src === "string" && src.startsWith("data:image/"))) return value;
  throw new NotesRequestError("Respuesta de notas no compatible.");
}

function validatePage(value) {
  if (!["feed", "local", "intelligent", "snapshot"].includes(value.mode) || !["relevance", "updated_desc", "created_desc", "created_asc"].includes(value.sort) || !isText(value.ranking_version) || !isText(value.as_of) || !Array.isArray(value.applied_filters) || !Array.isArray(value.items) || !Number.isInteger(value.total) || !cursor(value.next_cursor)) throw new NotesRequestError("Página de notas inválida.");
  const unavailable = value.unavailable_ids === undefined ? [] : value.unavailable_ids;
  const snapshotOffset = value.snapshot_offset === undefined ? null : value.snapshot_offset;
  if (!Array.isArray(unavailable) || unavailable.some((id) => !isText(id)) ||
      (snapshotOffset !== null && (!Number.isInteger(snapshotOffset) || snapshotOffset < 0)) ||
      (value.mode !== "snapshot" && (unavailable.length || snapshotOffset !== null))) {
    throw new NotesRequestError("Página histórica de notas inválida.");
  }
  const operational = optionalOperational(value.operational);
  return {kind: "page", mode: value.mode, sort: value.sort, ranking_version: value.ranking_version, as_of: value.as_of,
    applied_filters: value.applied_filters.map(validateFilter), items: value.items.map(validateSummary), total: value.total, next_cursor: value.next_cursor,
    unavailable_ids: unavailable, snapshot_offset: snapshotOffset, ...(operational ? {operational} : {})};
}
function optionalOperational(value) {
  if (value === undefined) return undefined;
  try { return validateOperational(value); } catch { return undefined; }
}
function validateSummary(value) { if (!value || typeof value !== "object" || !isText(value.id) || !isText(value.name) || !isText(value.type) || !Array.isArray(value.tags) || !isText(value.created_at) || !isText(value.updated_at) || !value.properties || typeof value.properties !== "object" || Array.isArray(value.properties)) throw new NotesRequestError("Nota inválida."); return {id: value.id, name: value.name, type: value.type, tags: value.tags.filter(isText), created_at: value.created_at, updated_at: value.updated_at, properties: value.properties, ...progressOf(value), ...(value.identity_role === "self" ? {identity_role: "self"} : {})}; }
// Declared progress computed by Core on read (constraints.progress); nothing is stored.
function progressOf(value) {
  if (value.progress == null) return {};
  if (typeof value.progress !== "object" || Array.isArray(value.progress)) throw new NotesRequestError("Nota inválida.");
  const progress = {};
  for (const [key, item] of Object.entries(value.progress)) progress[key] = progressItem(item);
  return {progress};
}
function progressItem(item) {
  if (!item || !["manual", "ratio", "relations"].includes(item.mode) || !["ok", "not_computable", "cycle", "unknown"].includes(item.state) ||
      (item.state === "ok" ? !Number.isInteger(item.value) : item.value !== null) ||
      (item.basis != null && (typeof item.basis !== "object" || Array.isArray(item.basis)))) throw new NotesRequestError("Nota inválida.");
  return {mode: item.mode, state: item.state, value: item.value, basis: item.basis ?? {}};
}
function validateType(value) {
  if (!value || !isText(value.id) || !isText(value.name)) throw new NotesRequestError("Tipo inválido.");
  const type = {id: value.id, name: value.name};
  if (isText(value.managed_by)) type.managed_by = value.managed_by;
  if (typeof value.description !== "string" || !Array.isArray(value.properties)) return type;
  return {...type, description: value.description, short_description: value.short_description ?? null,
    presentation: value.presentation && typeof value.presentation === "object" ? value.presentation : {},
    properties: value.properties.map(field => {
      if (!field || !isText(field.id) || !isText(field.value_type) || typeof field.description !== "string") throw new NotesRequestError("Definición inválida.");
      return {id: field.id, name: field.name ?? null, description: field.description,
        short_description: field.short_description ?? null, value_type: field.value_type,
        presentation: field.presentation && typeof field.presentation === "object" ? field.presentation : {},
        format: field.format ?? null, enum: Array.isArray(field.enum) ? field.enum : [], ...facetOf(field), ...hierarchyOf(field)};
    }), ...(value.facets == null || (Array.isArray(value.facets) && !value.facets.length) ? {} : {facets: validateFacets(value.facets)}),
    ...completionOf(value.completion)};
}
// Completion: which status value means done and which reopens, derived by Core from the schema.
function completionOf(value) {
  if (!value || typeof value !== "object" || !isText(value.status) || !isText(value.done) || !isText(value.reopen) ||
      !Array.isArray(value.open) || !value.open.every(isText) || (value.completed_at !== null && !isText(value.completed_at))) return {};
  return {completion: {status: value.status, done: value.done, reopen: value.reopen, open: value.open, completed_at: value.completed_at}};
}
// Hierarchy: the only constraints the browser needs to present derived ancestors/descendants.
function hierarchyOf(field) {
  const constraints = field.constraints;
  if (!constraints || typeof constraints !== "object" || constraints.hierarchy !== true ||
      !["note", "array[note]"].includes(field.value_type)) return {};
  const targets = Array.isArray(constraints.target_types) && constraints.target_types.every(isText) ? constraints.target_types : null;
  return {constraints: {hierarchy: true, ...(targets ? {target_types: targets} : {})}};
}
// Facets: optional roles a type declares; each facet property names its facet.
function validateFacets(value) {
  if (value == null) return [];
  if (!Array.isArray(value)) throw new NotesRequestError("Tipo inválido.");
  return value.map((facet) => {
    if (!facet || !isText(facet.id) || !isText(facet.name) || typeof facet.description !== "string") throw new NotesRequestError("Tipo inválido.");
    return {id: facet.id, name: facet.name, description: facet.description, presentation: facet.presentation && typeof facet.presentation === "object" ? facet.presentation : {}};
  });
}
function facetOf(value) {
  if (value.facet == null) return {};
  if (!isText(value.facet)) throw new NotesRequestError("Propiedad inválida.");
  return {facet: value.facet};
}
function validateField(value) { if (!value || !isText(value.id) || !isText(value.value_type) || !Array.isArray(value.operators) || !Array.isArray(value.applies_to) || (value.format !== undefined && !isText(value.format) && value.format !== null) || (value.enum !== undefined && (!Array.isArray(value.enum) || value.enum.some(item => !isText(item))))) throw new NotesRequestError("Campo inválido."); return {id: value.id, value_type: value.value_type, operators: value.operators.filter(isText), applies_to: value.applies_to.filter(isText), format: value.format ?? null, enum: (value.enum ?? []).filter(isText), ...referenceTargets(value)}; }
// Note-reference filter fields keep their declared target types so candidates can be paged by type.
function referenceTargets(value) {
  if (!["note", "array[note]"].includes(value.value_type)) return {};
  if (value.target_types != null && (!Array.isArray(value.target_types) || value.target_types.some((item) => !isText(item)))) throw new NotesRequestError("Campo inválido.");
  return {target_types: value.target_types ?? null};
}
function validateFilter(value) { if (!value || !isText(value.field) || !isText(value.op)) throw new NotesRequestError("Filtro inválido."); return {field: value.field, op: value.op, value: value.value}; }
function validateLink(value) { if (!value || !isText(value.target_id) || !isText(value.target_name) || !isText(value.target_type) || !isText(value.label)) throw new NotesRequestError("Enlace inválido."); return {...value, occurrences: count(value.occurrences)}; }
function validateEditableProperty(value) {
  if (!value || !isText(value.id) || !isText(value.value_type)) throw new NotesRequestError("Propiedad editable inválida.");
  if (value.enum !== undefined && (!Array.isArray(value.enum) || value.enum.some(item => !isText(item)))) throw new NotesRequestError("Propiedad editable inválida.");
  const result = {id: value.id, value_type: value.value_type, required: value.required === true, enum: (value.enum ?? []).filter(isText), ...facetOf(value), ...derivedOf(value)};
  if (!["note", "array[note]"].includes(value.value_type)) return result;
  // Note references keep their declared targets and the options that name current values.
  if (value.target_types != null && (!Array.isArray(value.target_types) || value.target_types.some((item) => !isText(item)))) throw new NotesRequestError("Propiedad editable inválida.");
  if (value.reference_options !== undefined && !Array.isArray(value.reference_options)) throw new NotesRequestError("Propiedad editable inválida.");
  return {...result, target_types: value.target_types ?? null, hierarchy: value.hierarchy === true,
    reference_options: (value.reference_options ?? []).map(validateReferenceOption)};
}
// A value the NoteSchema derives from a hierarchy chain (constraints.from_hierarchy): Core names
// the note of that level on read; nothing is stored. Kept so Hades can show it as a link.
function derivedOf(value) {
  if (value.derived == null) return {};
  const derived = value.derived;
  if (!isText(derived.id) || !isText(derived.name) || !isText(derived.type) ||
      ![true, false, null].includes(derived.matches_stored ?? null)) throw new NotesRequestError("Propiedad editable inválida.");
  return {derived: {id: derived.id, name: derived.name, type: derived.type, matches_stored: derived.matches_stored ?? null}};
}
function validateReferenceOption(value) {
  if (!value || !isText(value.id) || !isText(value.name) || (value.type != null && !isText(value.type)) ||
      (value.identity_role !== undefined && value.identity_role !== "self")) throw new NotesRequestError("Referencia de propiedad inválida.");
  return {id: value.id, name: value.name, type: value.type ?? null, ...(value.identity_role ? {identity_role: "self"} : {}), ...(value.unavailable === true ? {unavailable: true} : {})};
}
export function validateMutationMetadata(value) { if (!value || !Number.isInteger(value.revision) || value.revision < 1 || !/^[a-f0-9]{64}$/.test(value.source_hash) || Object.keys(value).some((key) => !["revision", "source_hash"].includes(key))) throw new NotesRequestError("Metadatos de edición inválidos."); return {revision: value.revision, source_hash: value.source_hash}; }
// Rich blocks (Quirón v1, 28/12/2026) carry Core-checked data; the renderer treats every field
// as text or checks it again (safe http(s) links, data:image sources only).
const RICH_BODY_KINDS = new Set(["code", "table", "image", "link_card", "visual", "iris_snapshot"]);

export function validateBodyBlock(value) {
  if (value && RICH_BODY_KINDS.has(value.kind)) {
    if (!value.data || typeof value.data !== "object" || Array.isArray(value.data)) throw new NotesRequestError("Cuerpo de nota inválido.");
    return {kind: value.kind, segments: [], data: value.data};
  }
  if (!value || !["heading", "paragraph", "list_item"].includes(value.kind) || !Array.isArray(value.segments)) throw new NotesRequestError("Cuerpo de nota inválido.");
  const deletable = value.deletable === true;
  if (deletable !== (value.fact_locator !== undefined) || (deletable && (!isText(value.fact_locator) || value.kind !== "list_item"))) throw new NotesRequestError("Hecho editable inválido.");
  const chips = value.reference_chips === undefined ? [] : value.reference_chips;
  if (!Array.isArray(chips)) throw new NotesRequestError("Referencias del hecho inválidas.");
  return {kind: value.kind, segments: value.segments.map(validateBodySegment), ...(value.structural_title === true ? {structural_title: true} : {}), ...(deletable ? {fact_locator: value.fact_locator, deletable: true} : {}), ...(chips.length ? {reference_chips: chips.map(validateReferenceChip)} : {})};
}
function validateReferenceChip(value) {
  if (!value || typeof value !== "object" || !Number.isInteger(value.reference_index) || value.reference_index < 0 || !isText(value.role) || !["pending", "confirmed"].includes(value.status) || !isString(value.mention)) throw new NotesRequestError("Referencia del hecho inválida.");
  const optionalText = ["target_id", "target_name", "target_type", "description", "reason", "group_id"];
  if (optionalText.some((key) => value[key] !== undefined && !isString(value[key]))) throw new NotesRequestError("Referencia del hecho inválida.");
  if (value.status === "confirmed" && !["target_id", "target_name", "target_type"].every((key) => isText(value[key]))) throw new NotesRequestError("Referencia confirmada inválida.");
  if (value.status === "pending" && ["target_id", "target_name", "target_type"].some((key) => key in value)) throw new NotesRequestError("Referencia pendiente inválida.");
  if (value.identity_role !== undefined && value.identity_role !== "self") throw new NotesRequestError("Referencia del hecho inválida.");
  return {reference_index: value.reference_index, role: value.role, status: value.status, mention: value.mention,
    ...(value.target_id ? {target_id: value.target_id, target_name: value.target_name, target_type: value.target_type} : {}),
    ...(value.identity_role ? {identity_role: value.identity_role} : {}),
    ...(value.group_id ? {group_id: value.group_id} : {}),
    ...(value.description ? {description: value.description} : {}), ...(value.reason ? {reason: value.reason} : {}),
    ...(value.status === "pending" && Array.isArray(value.candidate_types) && value.candidate_types.every(isText)
      ? {candidate_types: [...value.candidate_types]} : {})};
}
function validateBodySegment(value) {
  if (!value || !isString(value.text)) throw new NotesRequestError("Segmento de nota inválido.");
  if (value.source_text !== undefined && !isString(value.source_text)) throw new NotesRequestError("Segmento de nota inválido.");
  const linked = value.target_id !== undefined || value.target_type !== undefined;
  if (linked && (!isText(value.target_id) || !isText(value.target_type))) throw new NotesRequestError("Enlace de nota inválido.");
  return {...(linked ? {text: value.text, target_id: value.target_id, target_type: value.target_type} : {text: value.text}), ...(value.source_text !== undefined ? {source_text: value.source_text} : {}), ...(value.identity_role === "self" ? {identity_role: "self"} : {})};
}
function validateBacklink(value) {
  if (!value || typeof value !== "object" || !Array.isArray(value.snippets) ||
      typeof value.snippets_truncated !== "boolean") {
    throw new NotesRequestError("Enlaces entrantes inválidos.");
  }
  return {source: validateSummary(value.source), occurrences: count(value.occurrences),
    snippets: value.snippets.map(validateBacklinkSnippet), snippets_truncated: value.snippets_truncated,
    property_links: propertyLinks(value.property_links), ...(value.mutation ? {mutation: validateMutationMetadata(value.mutation)} : {})};
}
function validateBacklinkSnippet(value) {
  if (!value || typeof value !== "object" || !value.block || typeof value.block !== "object" ||
      (value.heading !== undefined && !Array.isArray(value.heading))) {
    throw new NotesRequestError("Enlace entrante inválido.");
  }
  return {heading: value.heading === undefined ? null : value.heading.map(validateBodySegment),
    recorded_date: isText(value.recorded_date) ? value.recorded_date : null,
    content: value.content === true,
    block: validateBodyBlock(value.block)};
}
function propertyLinks(value) {
  if (value === undefined) return [];
  if (!Array.isArray(value) || value.some((item) => !isText(item))) throw new NotesRequestError("Enlaces entrantes inválidos.");
  return [...value];
}
function count(value) { if (!Number.isInteger(value) || value < 1) throw new NotesRequestError("Conteo inválido."); return value; }
function cursor(value) { return value === null || isText(value); }
function isString(value) { return typeof value === "string"; }
function isText(value) { return typeof value === "string" && value.length > 0; }

const FOLLOW_UP_STATES = ["pending", "resolved", "closed", "unknown"];
const FOLLOW_UP_REASONS = ["references", "turn", "agent"];

/** A conversation's follow-up view: its state and counts only, never note text. */
export function validFollowUp(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value) &&
    FOLLOW_UP_STATES.includes(value.state) &&
    Number.isInteger(value.pending_references) && value.pending_references >= 0 &&
    Number.isInteger(value.pending_groups) && value.pending_groups >= 0 &&
    Array.isArray(value.reasons) && value.reasons.every(reason => FOLLOW_UP_REASONS.includes(reason)) &&
    typeof value.derivable === "boolean";
}
