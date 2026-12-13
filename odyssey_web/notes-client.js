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

/** Request one typed Notes operation without granting browser-side semantic authority. */
export async function requestNotes({endpoint = "/api/notes", operation, payload = {}, fetchImpl = globalThis.fetch,
  monotonicImpl = globalThis.performance?.now?.bind(globalThis.performance)}) {
  if (!["capabilities", "query", "intelligent", "reference_atlas_search", "detail", "backlinks", "delete_fact", "delete_note", "edit_metadata", "update_fact_reference", "forge_begin", "forge_load", "forge_update", "forge_approve", "forge_publish", "forge_turn", "forge_translate"].includes(operation)) {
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
  if (value.kind === "reference_candidates") {
    if (!Array.isArray(value.items)) throw new NotesRequestError("Candidatos de referencia inválidos.");
    return {kind: "reference_candidates", items: value.items.map(validateSummary)};
  }
  if (value.kind === "detail") {
    if (!isString(value.body) || !Array.isArray(value.body_blocks) || !Array.isArray(value.links)) throw new NotesRequestError("Detalle inválido.");
    const operational = optionalOperational(value.operational);
    return {kind: "detail", note: validateSummary(value.note), body: value.body, body_blocks: value.body_blocks.map(validateBodyBlock), links: value.links.map(validateLink), editable_properties: (value.editable_properties ?? []).map(validateEditableProperty), mutation: value.mutation === undefined ? null : validateMutationMetadata(value.mutation), ...(operational ? {operational} : {})};
  }
  if (value.kind === "backlinks") {
    if (!isText(value.target_id) || !Array.isArray(value.items) || !Number.isInteger(value.total) || !cursor(value.next_cursor)) throw new NotesRequestError("Enlaces entrantes inválidos.");
    return {kind: "backlinks", target_id: value.target_id, total: value.total, next_cursor: value.next_cursor,
      items: value.items.map(validateBacklink)};
  }
  if (value.kind === "mutation") {
    if (!["fact_deleted", "note_deleted", "reference_updated", "reference_unchanged", "metadata_updated", "metadata_unchanged"].includes(value.operation) || !isText(value.note_id) || !value.history || !isText(value.history.status)) throw new NotesRequestError("Mutación de nota inválida.");
    return {kind: "mutation", operation: value.operation, note_id: value.note_id, history: {status: value.history.status}};
  }
  if (["forge_begin", "forge_load", "forge_update", "forge_approve", "forge_publish"].includes(value.kind)) {
    if (!isText(value.draft_id) || !Number.isInteger(value.revision) || !value.document || typeof value.document !== "object") throw new NotesRequestError("Borrador de Forge inválido.");
    return value;
  }
  if (value.kind === "forge_translate" && value.draft && typeof value.draft === "object") return value;
  if (value.kind === "forge_turn" && typeof value.assistant_text === "string" && value.draft && typeof value.draft === "object") return value;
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
function validateSummary(value) { if (!value || typeof value !== "object" || !isText(value.id) || !isText(value.name) || !isText(value.type) || !Array.isArray(value.tags) || !isText(value.created_at) || !isText(value.updated_at) || !value.properties || typeof value.properties !== "object" || Array.isArray(value.properties)) throw new NotesRequestError("Nota inválida."); return {id: value.id, name: value.name, type: value.type, tags: value.tags.filter(isText), created_at: value.created_at, updated_at: value.updated_at, properties: value.properties, ...(value.identity_role === "self" ? {identity_role: "self"} : {})}; }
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
        format: field.format ?? null, enum: Array.isArray(field.enum) ? field.enum : []};
    })};
}
function validateField(value) { if (!value || !isText(value.id) || !isText(value.value_type) || !Array.isArray(value.operators) || !Array.isArray(value.applies_to) || (value.format !== undefined && !isText(value.format) && value.format !== null) || (value.enum !== undefined && (!Array.isArray(value.enum) || value.enum.some(item => !isText(item))))) throw new NotesRequestError("Campo inválido."); return {id: value.id, value_type: value.value_type, operators: value.operators.filter(isText), applies_to: value.applies_to.filter(isText), format: value.format ?? null, enum: (value.enum ?? []).filter(isText)}; }
function validateFilter(value) { if (!value || !isText(value.field) || !isText(value.op)) throw new NotesRequestError("Filtro inválido."); return {field: value.field, op: value.op, value: value.value}; }
function validateLink(value) { if (!value || !isText(value.target_id) || !isText(value.target_name) || !isText(value.target_type) || !isText(value.label)) throw new NotesRequestError("Enlace inválido."); return {...value, occurrences: count(value.occurrences)}; }
function validateEditableProperty(value) {
  if (!value || !isText(value.id) || !isText(value.value_type)) throw new NotesRequestError("Propiedad editable inválida.");
  if (value.enum !== undefined && (!Array.isArray(value.enum) || value.enum.some(item => !isText(item)))) throw new NotesRequestError("Propiedad editable inválida.");
  return {id: value.id, value_type: value.value_type, required: value.required === true, enum: (value.enum ?? []).filter(isText)};
}
export function validateMutationMetadata(value) { if (!value || !Number.isInteger(value.revision) || value.revision < 1 || !/^[a-f0-9]{64}$/.test(value.source_hash) || Object.keys(value).some((key) => !["revision", "source_hash"].includes(key))) throw new NotesRequestError("Metadatos de edición inválidos."); return {revision: value.revision, source_hash: value.source_hash}; }
export function validateBodyBlock(value) {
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
    ...(value.description ? {description: value.description} : {}), ...(value.reason ? {reason: value.reason} : {})};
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
    snippets: value.snippets.map(validateBacklinkSnippet), snippets_truncated: value.snippets_truncated, ...(value.mutation ? {mutation: validateMutationMetadata(value.mutation)} : {})};
}
function validateBacklinkSnippet(value) {
  if (!value || typeof value !== "object" || !value.block || typeof value.block !== "object" ||
      (value.heading !== undefined && !Array.isArray(value.heading))) {
    throw new NotesRequestError("Enlace entrante inválido.");
  }
  return {heading: value.heading === undefined ? null : value.heading.map(validateBodySegment),
    recorded_date: isText(value.recorded_date) ? value.recorded_date : null,
    block: validateBodyBlock(value.block)};
}
function count(value) { if (!Number.isInteger(value) || value < 1) throw new NotesRequestError("Conteo inválido."); return value; }
function cursor(value) { return value === null || isText(value); }
function isString(value) { return typeof value === "string"; }
function isText(value) { return typeof value === "string" && value.length > 0; }
