const ALLOWED_STATUSES = new Set(["completed", "partial", "needs_attention", "failed", "cancelled"]);
const ALLOWED_KINDS = new Set(["answer", "acknowledgement", "clarification", "cannot_answer", "empty", "error", "note_set", "cancelled"]);
// The private runtime has a 120-second n8n deadline. Leave five seconds for
// n8n to shape its bounded response before treating delivery as uncertain.
export const PRODUCT_REQUEST_TIMEOUT_MS = 125_000;

/**
 * Represents a browser-side request failure without exposing server internals.
 */
export class ProductRequestError extends Error {
  /**
   * Create a bounded request error.
   *
   * @param {string} message Human-safe diagnostic for client logic.
   * @param {boolean} retryable Whether retrying the same logical delivery is appropriate.
   */
  constructor(message, retryable = false) {
    super(message);
    this.name = "ProductRequestError";
    this.retryable = retryable;
  }
}

/**
 * Create a safe delivery identifier for one new browser submission.
 *
 * @param {Crypto} cryptoImpl Browser crypto implementation.
 * @returns {string} Safe `web-...` request identifier.
 * @throws {ProductRequestError} When a secure UUID source is unavailable.
 */
export function createRequestId(cryptoImpl = globalThis.crypto) {
  if (!cryptoImpl || typeof cryptoImpl.randomUUID !== "function") {
    throw new ProductRequestError("No secure request identifier source is available.");
  }
  return `web-${cryptoImpl.randomUUID()}`;
}

/**
 * Normalize one new user submission and assign its delivery identity.
 *
 * @param {string} rawRequest User-entered request text.
 * @param {Crypto} cryptoImpl Browser crypto implementation.
 * @returns {{request: string, requestId: string}} Submission ready for transport.
 * @throws {ProductRequestError} When the request is empty.
 */
export function createSubmission(rawRequest, cryptoImpl = globalThis.crypto, conversationId = null) {
  const request = String(rawRequest ?? "").trim();
  if (!request) {
    throw new ProductRequestError("The request is empty.");
  }
  const submission = {request, requestId: createRequestId(cryptoImpl)};
  if (typeof conversationId === "string" && conversationId) submission.conversationId = conversationId;
  return submission;
}

/** Allocate a thread identity distinct from the idempotent request delivery identity. */
export function createConversationId(cryptoImpl = globalThis.crypto) {
  if (!cryptoImpl || typeof cryptoImpl.randomUUID !== "function") {
    throw new ProductRequestError("This browser cannot create a secure conversation identifier.");
  }
  return `thread-${cryptoImpl.randomUUID()}`;
}

/**
 * Find the newest durable user turn whose same-ID assistant outcome is missing.
 *
 * The caller may offer this original logical delivery for explicit recovery after reload, but must
 * not automatically resend it.
 */
export function findRecoverableSubmission(turns, conversationId = "main") {
  if (!Array.isArray(turns) || typeof conversationId !== "string" || !conversationId) return null;
  const answered = new Set(
    turns
      .filter((turn) => turn && turn.role === "assistant" && typeof turn.request_id === "string")
      .map((turn) => turn.request_id),
  );
  for (let index = turns.length - 1; index >= 0; index -= 1) {
    const turn = turns[index];
    if (!turn || turn.role !== "user" || typeof turn.request_id !== "string" ||
        !/^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(turn.request_id) ||
        typeof turn.text !== "string" || !turn.text.trim() || answered.has(turn.request_id)) continue;
    // A recovered delivery keeps the agent it was addressed to (same request, same turn).
    return {
      request: turn.text, requestId: turn.request_id, conversationId,
      ...(typeof turn.addressed_agent === "string" ? {addressedAgent: turn.addressed_agent} : {}),
    };
  }
  return null;
}

/** Send one bounded conversation operation through the existing same-origin boundary. */
export async function requestConversation({endpoint = "/api/conversation", operation, payload = {}, fetchImpl = globalThis.fetch}) {
  const response = await fetchImpl(endpoint, {
    method: "POST",
    headers: {"Content-Type": "application/json", Accept: "application/json"},
    credentials: "same-origin",
    body: JSON.stringify({...payload, operation}),
  });
  if (!response.ok) throw new ProductRequestError("No se ha podido cargar la conversación.", false);
  const value = await response.json();
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new ProductRequestError("Odyssey devolvió una conversación inválida.", false);
  }
  if (value.turns === undefined) return value;
  if (!Array.isArray(value.turns)) {
    throw new ProductRequestError("Odyssey devolvió una conversación inválida.", false);
  }
  return {...value, turns: value.turns.map(validateConversationTurn)};
}

function validateConversationTurn(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new ProductRequestError("Odyssey devolvió una conversación inválida.", false);
  }
  const result = {...value};
  if (value.note_result_snapshot !== undefined) result.note_result_snapshot = validateNoteResultSnapshot(value.note_result_snapshot);
  if (value.presentations !== undefined) {
    const presentations = validatePresentations(value.presentations);
    if (presentations) result.presentations = presentations;
  }
  if (value.saved_result !== undefined) {
    result.saved_result = validateProductResponse(value.saved_result);
    if (result.saved_result.request_id !== value.request_id) throw new ProductRequestError("Odyssey returned a mismatched request identifier.");
  }
  return result;
}

function validatePresentations(value) {
  if (!Array.isArray(value) || value.length < 1 || value.length > 64) return null;
  const safeId = item => typeof item === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(item);
  const byteLength = item => new TextEncoder().encode(item).length;
  const items = [];
  for (const item of value) {
    if (!item || typeof item !== "object" || Array.isArray(item) ||
        Object.keys(item).some(key => !["text", "speaker_id", "unit_id", "feedback_report", "feedback_report_original", "forge_proposal", "visualization", "visualization_demos", "visual"].includes(key)) ||
        typeof item.text !== "string" || !item.text.trim() || byteLength(item.text) > 65536 ||
        (item.speaker_id !== undefined && !safeId(item.speaker_id)) ||
        (item.unit_id !== undefined && !safeId(item.unit_id)) ||
        (item.feedback_report !== undefined && (typeof item.feedback_report !== "string" || byteLength(item.feedback_report) > 8192))) return null;
    if (item.feedback_report_original !== undefined && (typeof item.feedback_report_original !== "string" || byteLength(item.feedback_report_original) > 8192)) return null;
    if (item.forge_proposal !== undefined) {
      const proposal = item.forge_proposal;
      if (!proposal || typeof proposal !== "object" || Array.isArray(proposal) || Object.keys(proposal).some(key => key !== "scope")) return null;
      const scope = proposal.scope;
      const safeId = id => typeof id === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(id);
      const validScope = scope === null || scope && typeof scope === "object" && !Array.isArray(scope) && (
        Object.keys(scope).length === 1 && scope.kind === "create_type" ||
        Object.keys(scope).length === 2 && ["edit_type", "create_property"].includes(scope.kind) && safeId(scope.type_id) ||
        Object.keys(scope).length === 3 && scope.kind === "edit_property" && safeId(scope.type_id) && safeId(scope.property_id)
      );
      if (!validScope) return null;
    }
    if (item.visualization !== undefined && !validThreadVisualization(item.visualization)) return null;
    // An Iris illustration is data for visual.js, which draws only its allowlisted elements.
    if (item.visual !== undefined && (!item.visual || typeof item.visual !== "object" || Array.isArray(item.visual) || !Array.isArray(item.visual.elements) || byteLength(JSON.stringify(item.visual)) > 131072)) return null;
    if (item.visualization_demos !== undefined && (!Array.isArray(item.visualization_demos) || item.visualization_demos.length > 13 || item.visualization_demos.some(type => !["bar", "line", "donut", "kpi", "map", "graph", "heatmap", "timeline", "gantt", "bubble", "treemap", "stacked_bar", "scatter"].includes(type)))) return null;
    items.push({...item});
  }
  return items;
}

function validThreadVisualization(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  if (value.state === "unavailable") return Object.keys(value).length === 1;
  const chart = value.chart;
  const columns = value.columns;
  const rows = value.rows;
  const columnRoles = {
    graph: ["row_kind_column", "node_id_column", "node_label_column", "node_type_column", "source_id_column", "source_label_column", "source_type_column", "target_id_column", "target_label_column", "target_type_column", "edge_label_column", "occurrence_count_column"],
    heatmap: chart?.mode === "matrix" ? ["x_column", "y_column", "value_column"] : ["x_column", "value_column"],
    timeline: ["x_column", "label_column"],
    gantt: ["x_column"],
    bubble: ["x_column", "value_column"], treemap: ["x_column", "value_column"],
    stacked_bar: ["x_column", "value_column", "series_column"],
    scatter: ["x_measure_column", "y_measure_column"],
  };
  const supportedTypes = ["kpi", "bar", "donut", "line", "map", "graph", "heatmap", "timeline", "gantt", "bubble", "treemap", "stacked_bar", "scatter"];
  const isMap = chart?.type === "map";
  const required = columnRoles[chart?.type] || (chart?.type === "kpi" ? ["value_column"] : ["x_column", "value_column"]);
  if (["timeline", "gantt", "bubble", "treemap", "stacked_bar", "scatter"].includes(chart?.type) && typeof chart?.note_id_column === "string") required.push("note_id_column");
  if (chart?.type === "gantt") {
    const planned = typeof chart.start_date_column === "string" && typeof chart.end_date_column === "string";
    const actual = typeof chart.actual_start_column === "string" && typeof chart.actual_end_column === "string";
    if (!planned && !actual) return false;
    if ((chart.start_date_column !== null) !== (chart.end_date_column !== null) ||
        (chart.actual_start_column !== null) !== (chart.actual_end_column !== null)) return false;
    if (planned) required.push("start_date_column", "end_date_column");
    if (actual) required.push("actual_start_column", "actual_end_column");
    if (typeof chart.dependency_column === "string") required.push("dependency_column");
  }
  if (chart?.type === "scatter" && typeof chart.area_column === "string") required.push("area_column");
  if (chart?.type === "scatter" && typeof chart.series_column === "string") required.push("series_column");
  if (chart?.type === "bubble" && typeof chart.series_column === "string") required.push("series_column");
  const columnsValid = required.every(role => typeof chart?.[role] === "string" && columns?.includes(chart[role]));
  const mapColumnsValid = !isMap || [chart.latitude_column, chart.longitude_column, chart.note_id_column, chart.label_column]
    .every(column => typeof column === "string" && columns?.includes(column));
  const omittedRowsValid = value.omitted_rows === undefined ||
    (Number.isInteger(value.omitted_rows) && value.omitted_rows > 0 && value.omitted_rows <= 200);
  if (value.state !== "ready" || !chart || typeof chart !== "object" || Array.isArray(chart) ||
      !supportedTypes.includes(chart.type) ||
      (chart.series_column !== null && !["stacked_bar", "bubble", "scatter"].includes(chart.type)) ||
      !Array.isArray(columns) || columns.length < 1 || columns.length > 32 || new Set(columns).size !== columns.length ||
      !Array.isArray(rows) || rows.length > 200 ||
      !["origin", "scope", "workspace", "observed_at", "explanation"].every(key => typeof value[key] === "string") ||
      !columnsValid ||
      !rows.every(row => Array.isArray(row) && row.length === columns.length && row.every(cell =>
        cell === null || typeof cell === "string" || typeof cell === "boolean" || Number.isFinite(cell))) ||
      !mapColumnsValid || !omittedRowsValid || (isMap && (!rows.length || !rows.every(row => {
        const latitude = row[columns.indexOf(chart.latitude_column)];
        const longitude = row[columns.indexOf(chart.longitude_column)];
        const noteId = row[columns.indexOf(chart.note_id_column)];
        const label = row[columns.indexOf(chart.label_column)];
        return typeof latitude === "number" && latitude >= -90 && latitude <= 90 &&
          typeof longitude === "number" && longitude >= -180 && longitude <= 180 &&
          typeof noteId === "string" && noteId.trim() && typeof label === "string" && label.trim();
      }))) ||
      new TextEncoder().encode(JSON.stringify(value)).length > 48 * 1024) return false;
  if (chart.type === "gantt" && !rows.every(row => ["start_date_column", "end_date_column", "actual_start_column", "actual_end_column", "dependency_column"].every(role => {
    const column=chart[role];if(typeof column!=="string")return true;const cell=row[columns.indexOf(column)];return cell===null||typeof cell==="string";
  }))) return false;
  if (chart.type === "gantt" && ![[chart.start_date_column,chart.end_date_column],[chart.actual_start_column,chart.actual_end_column]].some(([start,end]) =>
    typeof start === "string" && typeof end === "string" && columns.includes(start) && columns.includes(end) &&
    rows.some(row => typeof row[columns.indexOf(start)] === "string" && row[columns.indexOf(start)].trim() && typeof row[columns.indexOf(end)] === "string" && row[columns.indexOf(end)].trim()))) return false;
  const categoryRoles={bubble:["x_column"],treemap:["x_column"],stacked_bar:["x_column","series_column"]}[chart.type]||[];
  if(!categoryRoles.every(role=>typeof chart[role]==="string"&&rows.every(row=>{const cell=row[columns.indexOf(chart[role])];return cell!==null&&(typeof cell!=="string"||cell.trim());})))return false;
  return rows.every(row => ["value_column", "x_measure_column", "y_measure_column", "area_column", "occurrence_count_column"].every(role => {
    const column = chart[role];
    if (typeof column !== "string") return true;
    const cell = row[columns.indexOf(column)];
    const nullable = chart.type === "heatmap" || chart.type === "stacked_bar" ||
      chart.type === "scatter" && role === "area_column" || role === "occurrence_count_column";
    return (cell === null ? nullable : typeof cell === "number") &&
      !((chart.type === "bubble" || chart.type === "treemap") && role === "value_column" && typeof cell === "number" && cell < 0) &&
      !(chart.type === "scatter" && role === "area_column" && typeof cell === "number" && cell < 0);
  }));
}

/**
 * Render a valid product result before attempting optional transcript continuity persistence.
 *
 * @param {{result: object, renderResult: (result: object) => void, persistAssistantTurn: () => Promise<void>, warnContinuity: () => void}} options Rendering and persistence callbacks.
 * @returns {Promise<void>} Resolves after the best-effort persistence attempt.
 */
export async function renderProductResultWithContinuity({result, renderResult, persistAssistantTurn, warnContinuity}) {
  renderResult(result);
  try {
    await persistAssistantTurn();
  } catch {
    warnContinuity();
  }
}

/**
 * Validate the narrow browser response contract returned by Odyssey Online.
 *
 * @param {unknown} value Parsed response payload.
 * @returns {{request_id: string, status: string, kind: string, message: string}} Valid response.
 * @throws {ProductRequestError} When the payload does not satisfy the product contract.
 */
export function validateProductResponse(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new ProductRequestError("Odyssey returned an invalid response.");
  }

  const {request_id, status, kind, message} = value;
  if (typeof request_id !== "string" || request_id.length === 0) {
    throw new ProductRequestError("Odyssey returned an invalid request identifier.");
  }
  if (!ALLOWED_STATUSES.has(status)) {
    throw new ProductRequestError("Odyssey returned an unsupported status.");
  }
  if (!ALLOWED_KINDS.has(kind)) {
    throw new ProductRequestError("Odyssey returned an unsupported response kind.");
  }
  if (typeof message !== "string" || message.trim().length === 0) {
    throw new ProductRequestError("Odyssey returned an empty message.");
  }

  const result = {request_id, status, kind, message};
  if (typeof value.speaker_id === "string" && /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(value.speaker_id)) {
    result.speaker_id = value.speaker_id;
  }
  if (typeof value.feedback_report === "string" && value.feedback_report.length <= 8192) {
    result.feedback_report = value.feedback_report;
  }
  if (value.presentations !== undefined) {
    const presentations = validatePresentations(value.presentations);
    if (presentations) result.presentations = presentations;
  }
  if (["READ", "WRITE", "mixed", "unknown"].includes(value.thread_mode)) result.thread_mode = value.thread_mode;
  if (value.request_detail !== undefined) {
    try { result.request_detail = validateRequestDetail(value.request_detail, request_id); }
    catch { /* Optional inspector telemetry cannot invalidate the functional product result. */ }
  }
  if (value.note_result_snapshot !== undefined) {
    result.note_result_snapshot = validateNoteResultSnapshot(value.note_result_snapshot);
  }
  if (value.collection_members !== undefined) {
    if (!Array.isArray(value.collection_members) || value.collection_members.length > 64 ||
        value.collection_members.some((member) => !member || typeof member.value !== "string" ||
          !member.value.trim() || member.value.length > 512 ||
          (member.kind !== "literal" && member.kind !== "identity") ||
          typeof member.source_note_id !== "string" || !member.source_note_id ||
          member.source_note_id.length > 128 ||
          (member.stable_note_id !== null &&
            (typeof member.stable_note_id !== "string" || member.stable_note_id.length > 128)))) {
      throw new ProductRequestError("Odyssey returned an invalid collection.");
    }
    result.collection_members = value.collection_members;
  }
  if (["CANCELLED_NO_EFFECTS", "CANCELLED_WITH_EFFECTS", "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"].includes(value.product_reason)) {
    result.product_reason = value.product_reason;
  }
  if (value.clarification !== undefined) {
    result.clarification = validateClarification(value.clarification);
  }
  return result;
}

function validateClarification(clarification) {
  if (!clarification || typeof clarification !== "object" || Array.isArray(clarification) ||
      typeof clarification.request_id !== "string" ||
      !/^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(clarification.request_id) ||
      !Array.isArray(clarification.options) ||
      (clarification.options.length > 0 && clarification.options.length < 2) ||
      (clarification.continuation !== undefined && !["resume", "new_request"].includes(clarification.continuation))) {
    throw new ProductRequestError("Odyssey returned an invalid clarification.");
  }
  const shape = clarificationOptionShape(clarification.options);
  if (!shape || !validClarificationKeys(clarification, shape) ||
      !validClarificationMetadata(clarification, shape) ||
      clarification.options.some((option) => !validClarificationOption(option, shape)) ||
      new Set(clarification.options.map((option) => option.id)).size !== clarification.options.length) {
    throw new ProductRequestError("Odyssey returned an invalid clarification.");
  }
  return clarification;
}

function clarificationOptionShape(options) {
  if (options.length === 0) return "basic";
  if (options.every((option) => hasExactKeys(option, ["id", "label", "note_type", "evidence"]))) {
    return "rich";
  }
  if (options.every((option) => hasExactKeys(option, ["id", "label"]))) return "basic";
  return null;
}

function hasExactKeys(value, keys) {
  return value && typeof value === "object" && !Array.isArray(value) &&
    Object.keys(value).length === keys.length && keys.every((key) => Object.hasOwn(value, key));
}

function validClarificationKeys(value, shape) {
  const allowed = shape === "rich"
    ? new Set(["request_id", "options", "requested_reference", "continuation"])
    : new Set(["request_id", "options", "continuation"]);
  return Object.keys(value).every((key) => allowed.has(key));
}

function validClarificationMetadata(value, shape) {
  if (shape !== "rich") return true;
  return typeof value.requested_reference === "string" && value.requested_reference.trim() &&
    value.requested_reference.length <= 240;
}

function validClarificationOption(option, shape) {
  const basic = typeof option.id === "string" &&
    /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(option.id) &&
    typeof option.label === "string" && option.label.trim() && option.label.length <= 160;
  if (!basic || shape !== "rich") return Boolean(basic);
  return typeof option.note_type === "string" && option.note_type.trim() &&
    option.note_type.length <= 80 && typeof option.evidence === "string" &&
    option.evidence.trim() && option.evidence.length <= 320;
}

function validateNoteResultSnapshot(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new ProductRequestError("Odyssey returned an invalid Notes result set.");
  }
  if (value.version === 2 || value.version === 3) return validateAffectedNotesSnapshot(value);
  if (value.version !== 1 ||
      typeof value.query !== "string" || value.query.length === 0 || !Array.isArray(value.filters) ||
      !Array.isArray(value.note_ids) || !Number.isInteger(value.total) ||
      typeof value.truncated !== "boolean" || typeof value.sort !== "string" ||
      typeof value.ranking_version !== "string" || typeof value.executed_at !== "string" ||
      value.note_ids.length > 64 || new Set(value.note_ids).size !== value.note_ids.length ||
      utf8Bytes(value.query) > 512 || value.filters.length > 16 ||
      value.filters.some((filter) => !filter || typeof filter !== "object" || Array.isArray(filter) ||
        Object.keys(filter).length !== 3 || typeof filter.field !== "string" || typeof filter.op !== "string" || !("value" in filter)) ||
      value.note_ids.some((id) => typeof id !== "string" || !id) ||
      value.truncated !== (value.total > value.note_ids.length)) {
    throw new ProductRequestError("Odyssey returned an invalid Notes result set.");
  }
  return {version: 1, query: value.query, filters: value.filters, sort: value.sort,
    ranking_version: value.ranking_version, executed_at: value.executed_at,
    note_ids: value.note_ids, total: value.total, truncated: value.truncated};
}

function validateAffectedNotesSnapshot(value) {
  const isDetailed = value.version === 3;
  if (Object.keys(value).length !== (isDetailed ? 7 : 6) || value.kind !== "affected_notes" ||
      typeof value.executed_at !== "string" || !Array.isArray(value.note_ids) ||
      !Number.isInteger(value.total) || typeof value.truncated !== "boolean" ||
      value.note_ids.length > 64 || new Set(value.note_ids).size !== value.note_ids.length ||
      value.note_ids.some((id) => typeof id !== "string" || !id) ||
      value.total < 1 ||
      value.total < value.note_ids.length ||
      value.truncated !== (value.total > value.note_ids.length)) {
    throw new ProductRequestError("Odyssey returned an invalid Notes result set.");
  }
  if (isDetailed && (!Array.isArray(value.notes) || value.notes.length !== value.note_ids.length ||
      value.notes.some((note, index) => !note || typeof note !== "object" || Array.isArray(note) ||
        Object.keys(note).some((key) => !["note_id", "name", "type", "change", "facts", "fact_occurrences", "property_changes", "identity_role"].includes(key)) ||
        (note.change !== undefined && !["created", "updated"].includes(note.change)) ||
        (note.property_changes !== undefined && (!Array.isArray(note.property_changes) || note.property_changes.length > 64 ||
          note.property_changes.some((item) => !validPropertyChange(item)))) ||
        (note.identity_role !== undefined && note.identity_role !== "self") ||
        !["note_id", "name", "type", "facts"].every((key) => key in note) || note.note_id !== value.note_ids[index] ||
        typeof note.name !== "string" || !note.name.trim() || note.name.length > 240 ||
        typeof note.type !== "string" || !note.type.trim() || note.type.length > 80 ||
        !Array.isArray(note.facts) || note.facts.length > 64 ||
        note.facts.some((fact) => typeof fact !== "string" || !fact.trim() || utf8Bytes(fact) > 4096) ||
        (note.fact_occurrences !== undefined && (!Array.isArray(note.fact_occurrences) || note.fact_occurrences.length > 64 ||
          note.fact_occurrences.some((item) => !item || typeof item !== "object" || Array.isArray(item) ||
            Object.keys(item).length !== 2 || typeof item.locator !== "string" || !item.locator || item.locator.length > 256 ||
            typeof item.text !== "string" || !item.text.trim() || utf8Bytes(item.text) > 4096)))))) {
    throw new ProductRequestError("Odyssey returned an invalid Notes result set.");
  }
  if (isDetailed) return {version: 3, kind: "affected_notes", executed_at: value.executed_at,
    note_ids: value.note_ids, total: value.total, truncated: value.truncated,
    notes: value.notes.map(note => ({note_id: note.note_id, name: note.name, type: note.type, facts: note.facts,
      ...(note.change ? {change: note.change} : {}),
      ...(note.fact_occurrences ? {fact_occurrences: note.fact_occurrences} : {}),
      ...(note.property_changes?.length ? {property_changes: note.property_changes} : {}),
      ...(note.identity_role === "self" ? {identity_role: "self"} : {})}))};
  return {version: 2, kind: "affected_notes", executed_at: value.executed_at,
    note_ids: value.note_ids, total: value.total, truncated: value.truncated};
}

function utf8Bytes(value) { return new TextEncoder().encode(value).length; }

// Mirrors the server's snapshot contract (odyssey_core/note_result_snapshots.py): a Core-confirmed
// change with its previous and new value and, for note-valued properties, the optional named
// targets Core captured when the effect was confirmed (previous_refs / current_refs).
const PROPERTY_CHANGE_KEYS = new Set(["property", "change", "previous", "current", "previous_refs", "current_refs"]);
function validPropertyRefs(value) {
  return Array.isArray(value) && value.length <= 64 && value.every((ref) => ref && typeof ref === "object" && !Array.isArray(ref) &&
    Object.keys(ref).sort().join(",") === "id,name,type" &&
    typeof ref.id === "string" && ref.id.length > 0 && ref.id.length <= 128 &&
    typeof ref.name === "string" && ref.name.length > 0 && [...ref.name].length <= 240 &&
    typeof ref.type === "string" && ref.type.length > 0 && [...ref.type].length <= 80);
}
function validPropertyChange(item) {
  if (!item || typeof item !== "object" || Array.isArray(item)) return false;
  const keys = Object.keys(item);
  if (!["property", "change", "previous", "current"].every((key) => keys.includes(key)) ||
      keys.some((key) => !PROPERTY_CHANGE_KEYS.has(key))) return false;
  if (["previous_refs", "current_refs"].some((key) => key in item && !validPropertyRefs(item[key]))) return false;
  if (typeof item.property !== "string" || !item.property || item.property.length > 128) return false;
  if (!["added", "modified", "removed"].includes(item.change)) return false;
  if ((item.change === "added") !== (item.previous === null) || (item.change === "removed") !== (item.current === null)) return false;
  for (const value of [item.previous, item.current]) {
    let encoded;
    try { encoded = JSON.stringify(value); } catch { return false; }
    if (encoded === undefined || utf8Bytes(encoded) > 1024) return false;
  }
  return JSON.stringify(item.previous) !== JSON.stringify(item.current);
}

/**
 * Validate bounded diagnostic evidence for one logical request.
 *
 * @param {unknown} value Provider/runtime evidence projected by the product boundary.
 * @param {string} requestId Request identifier that must match the detail record.
 * @returns {object} Safe request detail suitable for text-only rendering.
 * @throws {ProductRequestError} When diagnostic evidence is malformed.
 */
export function validateRequestDetail(value, requestId) {
  if (!value || typeof value !== "object" || Array.isArray(value) || value.request_id !== requestId) {
    throw new ProductRequestError("Odyssey returned invalid request details.");
  }
  const operational = validateOperational(value.operational);
  const changes = value.changes === undefined ? undefined : validateDetailChanges(value.changes);
  const estimated_cost = value.estimated_cost === undefined ? undefined : validateEstimatedCost(value.estimated_cost);
  return {request_id: requestId, operational, changes, estimated_cost};
}

/** Validate the same bounded operational hierarchy for Chat and intelligent Notes. */
export function validateOperational(operational) {
  if (!operational || typeof operational !== "object" || Array.isArray(operational)) {
    throw new ProductRequestError("Odyssey returned invalid operational details.");
  }
  if (operational.total_duration_ms !== null && !validMs(operational.total_duration_ms)) {
    throw new ProductRequestError("Odyssey returned invalid request timing.");
  }
  if (!Array.isArray(operational.stages)) {
    throw new ProductRequestError("Odyssey returned invalid request stages.");
  }
  const stages = operational.stages.map((stage) => validateDetailStage(stage));
  const coverage = operational.coverage === undefined ? undefined : validateCoverage(operational.coverage);
  const productExecution = operational.product_execution_duration_ms;
  const browserProduct = operational.browser_product_duration_ms;
  const queueWait = operational.queue_wait_duration_ms;
  if (productExecution !== undefined && !validMs(productExecution)) {
    throw new ProductRequestError("Odyssey returned invalid product timing.");
  }
  if (browserProduct !== undefined && !validMs(browserProduct)) {
    throw new ProductRequestError("Odyssey returned invalid product timing.");
  }
  if (queueWait !== undefined && !validMs(queueWait)) {
    throw new ProductRequestError("Odyssey returned invalid queue timing.");
  }
  const activity = operational.activity === undefined ? undefined : validateJourneyActivity(operational.activity);
  return {total_duration_ms: operational.total_duration_ms, stages,
    ...(activity ? {activity} : {}),
    ...(coverage ? {coverage} : {}), ...(productExecution !== undefined ? {product_execution_duration_ms: productExecution} : {}),
    ...(browserProduct !== undefined ? {browser_product_duration_ms: browserProduct} : {}),
    ...(queueWait !== undefined ? {queue_wait_duration_ms: queueWait} : {})};
}

function validateJourneyActivity(value) {
  const safeValue = (item, depth = 0) => {
    if (item === null || typeof item === "boolean") return true;
    if (typeof item === "string") return utf8Bytes(item) <= 4096;
    if (typeof item === "number") return Number.isFinite(item);
    if (depth >= 4) return false;
    if (Array.isArray(item)) return item.length <= 64 && item.every(child => safeValue(child, depth + 1));
    return Boolean(item && typeof item === "object" && !Array.isArray(item) &&
      Object.keys(item).length <= 32 && Object.entries(item).every(([key, child]) => key.length <= 80 && safeValue(child, depth + 1)));
  };
  if (!Array.isArray(value) || value.length > 96 || value.some(entry =>
    !entry || typeof entry !== "object" || Array.isArray(entry) ||
    Object.keys(entry).some(key => !["name", "outcome", "unit_id", "summary"].includes(key)) ||
    typeof entry.name !== "string" || !entry.name.trim() || entry.name.length > 80 ||
    typeof entry.outcome !== "string" || entry.outcome.length > 40 ||
    (entry.unit_id !== undefined && (typeof entry.unit_id !== "string" || !/^\d{1,3}$/.test(entry.unit_id))) ||
    (entry.summary !== undefined && (!entry.summary || typeof entry.summary !== "object" || Array.isArray(entry.summary) || !safeValue(entry.summary))))) {
    throw new ProductRequestError("Odyssey returned invalid Journey activity.");
  }
  return value;
}

function validMs(value) { return typeof value === "number" && Number.isFinite(value) && value >= 0; }

function validateCoverage(value) {
  if (!value || typeof value !== "object" || Array.isArray(value) ||
      ["attributed_ms", "unattributed_ms", "coverage_pct", "overlapping_ms"].some(key => !validMs(value[key])) ||
      value.coverage_pct > 100) throw new ProductRequestError("Odyssey returned invalid timing coverage.");
  return {attributed_ms: value.attributed_ms, unattributed_ms: value.unattributed_ms,
    coverage_pct: value.coverage_pct, overlapping_ms: value.overlapping_ms};
}

function validateSpans(value) {
  if (!Array.isArray(value) || value.length > 128) throw new ProductRequestError("Odyssey returned invalid timing spans.");
  return value.map(span => {
    if (!span || typeof span !== "object" || Array.isArray(span) || typeof span.name !== "string" || span.name.length > 80 ||
        typeof span.outcome !== "string" || !validMs(span.start_offset_ms) || !validMs(span.duration_ms) ||
        (span.error_category != null && (typeof span.error_category !== "string" || span.error_category.length > 120))) {
      throw new ProductRequestError("Odyssey returned invalid timing spans.");
    }
    return {name: span.name, outcome: span.outcome, start_offset_ms: span.start_offset_ms,
      duration_ms: span.duration_ms, error_category: span.error_category ?? null};
  });
}

function validateInputSizes(value) {
  const allowed = new Set(["fixed_instructions_bytes", "retrieval_capabilities_bytes", "write_capabilities_bytes",
    "recent_context_bytes", "luna_rules_examples_bytes", "user_request_bytes", "structured_output_schema_bytes", "request_bytes"]);
  if (!value || typeof value !== "object" || Array.isArray(value) || Object.keys(value).length > 12 ||
      Object.entries(value).some(([key, size]) => !allowed.has(key) || !Number.isInteger(size) || size < 0)) {
    throw new ProductRequestError("Odyssey returned invalid input-size evidence.");
  }
  return {...value};
}

const COST_STATUSES = ["estimated", "partial", "unavailable"];

function validCostAmount(status, amount) {
  return status === "unavailable" ? amount === null || amount === undefined
    : typeof amount === "number" && Number.isFinite(amount) && amount >= 0;
}

function validateCostTokens(value) {
  if (!value || typeof value !== "object" || Array.isArray(value) ||
      Object.keys(value).some(key => !["input", "cached_input", "output"].includes(key)) ||
      Object.values(value).some(item => !Number.isInteger(item) || item < 0)) {
    throw new ProductRequestError("Odyssey returned invalid cost details.");
  }
  return {input: value.input ?? 0, cached_input: value.cached_input ?? 0, output: value.output ?? 0};
}

// Estimated cost: the known part with its status, never an invented zero.
function validateEstimatedCost(value) {
  if (!value || typeof value !== "object" || Array.isArray(value) ||
      !COST_STATUSES.includes(value.status) || typeof value.pricing_basis !== "string" ||
      !/^\d{4}-\d{2}-\d{2}$/.test(value.pricing_basis) || !validCostAmount(value.status, value.amount_usd) ||
      (value.replayed !== undefined && value.replayed !== true) ||
      (value.by_agent !== undefined && (!Array.isArray(value.by_agent) || value.by_agent.length > 8))) {
    throw new ProductRequestError("Odyssey returned invalid cost details.");
  }
  const cost = {status: value.status, amount_usd: value.status === "unavailable" ? null : value.amount_usd, pricing_basis: value.pricing_basis};
  if (value.tokens !== undefined) cost.tokens = validateCostTokens(value.tokens);
  if (value.replayed) cost.replayed = true;
  if (value.by_agent !== undefined) {
    cost.by_agent = value.by_agent.map(row => {
      if (!row || typeof row !== "object" || typeof row.agent !== "string" || !row.agent || row.agent.length > 40 ||
          !COST_STATUSES.includes(row.status) || !validCostAmount(row.status, row.amount_usd) ||
          !Number.isInteger(row.calls) || row.calls < 0 || !Number.isInteger(row.unknown_calls) || row.unknown_calls < 0) {
        throw new ProductRequestError("Odyssey returned invalid cost details.");
      }
      const item = {agent: row.agent, status: row.status, amount_usd: row.status === "unavailable" ? null : row.amount_usd, calls: row.calls, unknown_calls: row.unknown_calls};
      if (row.tokens !== undefined) item.tokens = validateCostTokens(row.tokens);
      return item;
    });
  }
  return cost;
}

function validateDetailStage(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new ProductRequestError("Odyssey returned invalid stage details.");
  }
  const textFields = ["name", "outcome", "model", "reasoning_effort", "error_category"];
  if (typeof value.name !== "string" || typeof value.outcome !== "string") {
    throw new ProductRequestError("Odyssey returned invalid stage metadata.");
  }
  for (const field of textFields) {
    if (value[field] !== null && value[field] !== undefined && typeof value[field] !== "string") {
      throw new ProductRequestError("Odyssey returned invalid stage metadata.");
    }
  }
  if (value.duration_ms !== null && value.duration_ms !== undefined && typeof value.duration_ms !== "number") {
    throw new ProductRequestError("Odyssey returned invalid stage timing.");
  }
  if (value.estimated_cost_usd !== null && value.estimated_cost_usd !== undefined &&
      (typeof value.estimated_cost_usd !== "number" || !Number.isFinite(value.estimated_cost_usd) || value.estimated_cost_usd < 0)) {
    throw new ProductRequestError("Odyssey returned invalid stage cost.");
  }
  if (!Array.isArray(value.provider_calls)) {
    throw new ProductRequestError("Odyssey returned invalid provider details.");
  }
  const usage = value.usage === null || value.usage === undefined ? undefined : validateUsage(value.usage);
  const providerCalls = value.provider_calls.map((call) => validateDetailStage({...call, provider_calls: []}));
  if (value.start_offset_ms !== undefined && !validMs(value.start_offset_ms)) throw new ProductRequestError("Odyssey returned invalid stage offset.");
  const substeps = value.substeps === undefined ? undefined : validateSpans(value.substeps);
  const coverage = value.coverage === undefined ? undefined : validateCoverage(value.coverage);
  const input_sizes = value.input_sizes === undefined ? undefined : validateInputSizes(value.input_sizes);
  const diagnostics = {};
  for (const key of ["validation_stage", "validation_code", "provider_status", "incomplete_reason", "parse_status", "result_kind"]) {
    if (value[key] == null) continue;
    if (typeof value[key] !== "string" || value[key].length > 120) throw new ProductRequestError("Odyssey returned invalid provider diagnostics.");
    diagnostics[key] = value[key];
  }
  for (const key of ["ordinal", "attempt_count", "output_text_chars", "output_text_bytes"]) {
    if (value[key] == null) continue;
    if (!Number.isInteger(value[key]) || value[key] < 0) throw new ProductRequestError("Odyssey returned invalid provider diagnostics.");
    diagnostics[key] = value[key];
  }
  if (value.response_id !== null && value.response_id !== undefined) {
    if (typeof value.response_id !== "string" || value.response_id.length > 160) throw new ProductRequestError("Odyssey returned invalid provider diagnostics.");
    diagnostics.response_id = value.response_id;
  }
  return {name: value.name, outcome: value.outcome, duration_ms: value.duration_ms, model: value.model,
    reasoning_effort: value.reasoning_effort, usage, error_category: value.error_category, provider_calls: providerCalls,
    ...(value.estimated_cost_usd !== undefined ? {estimated_cost_usd: value.estimated_cost_usd} : {}),
    ...(value.start_offset_ms !== undefined ? {start_offset_ms: value.start_offset_ms} : {}),
    ...(substeps ? {substeps} : {}), ...(coverage ? {coverage} : {}), ...(input_sizes ? {input_sizes} : {}), ...diagnostics};
}

function validateUsage(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new ProductRequestError("Odyssey returned invalid token details.");
  }
  const result = {};
  const allowed = new Set(["input_tokens", "cached_input_tokens", "cache_write_tokens", "output_tokens", "reasoning_tokens"]);
  for (const [key, count] of Object.entries(value)) {
    if (!allowed.has(key)) throw new ProductRequestError("Odyssey returned unsupported token details.");
    if (!Number.isInteger(count) || count < 0) throw new ProductRequestError("Odyssey returned invalid token details.");
    result[key] = count;
  }
  return result;
}

function validateDetailChanges(value) {
  if (!value || typeof value !== "object" || Array.isArray(value) || !Array.isArray(value.units)) {
    throw new ProductRequestError("Odyssey returned invalid change details.");
  }
  const units = value.units.map((unit) => {
    if (!unit || typeof unit !== "object" || typeof unit.status !== "string" ||
        (unit.stable_note_id !== null && typeof unit.stable_note_id !== "string")) {
      throw new ProductRequestError("Odyssey returned invalid change details.");
    }
    return {status: unit.status, operation: typeof unit.operation === "string" ? unit.operation : null,
      stable_note_id: unit.stable_note_id};
  });
  return {affected_stable_note_ids: Array.isArray(value.affected_stable_note_ids)
    ? value.affected_stable_note_ids.filter((id) => typeof id === "string") : [], units};
}

/**
 * Send one logical browser delivery through the same-origin Odyssey product endpoint.
 *
 * @param {object} options Transport options.
 * @param {string} options.endpoint Same-origin endpoint selected by the page.
 * @param {{request: string, requestId: string}} options.submission Logical submission to send.
 * @param {typeof fetch} options.fetchImpl Fetch-compatible transport implementation.
 * @param {number} options.timeoutMs Maximum time to wait for a bounded product response.
 * @param {typeof AbortController} options.AbortControllerImpl Abort controller implementation.
 * @param {typeof setTimeout} options.setTimeoutImpl Timer implementation for the deadline.
 * @param {typeof clearTimeout} options.clearTimeoutImpl Timer cleanup implementation.
 * @returns {Promise<{request_id: string, status: string, kind: string, message: string}>} Valid result.
 * @throws {ProductRequestError} On transport, HTTP, JSON, or product-contract failure.
 */
export async function requestProductResult({
  endpoint,
  submission,
  conversationId = submission?.conversationId,
  fetchImpl = globalThis.fetch,
  timeoutMs = PRODUCT_REQUEST_TIMEOUT_MS,
  AbortControllerImpl = globalThis.AbortController,
  setTimeoutImpl = globalThis.setTimeout,
  clearTimeoutImpl = globalThis.clearTimeout,
  monotonicImpl = globalThis.performance?.now?.bind(globalThis.performance),
}) {
  const controller = new AbortControllerImpl();
  const timeout = setTimeoutImpl(() => controller.abort(), timeoutMs);
  const started = typeof monotonicImpl === "function" ? monotonicImpl() : null;
  let response;
  try {
    response = await fetchImpl(endpoint, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        "Accept": "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        request: submission.request,
        request_id: submission.requestId,
        ...(conversationId ? {conversation_id: conversationId} : {}),
        ...(submission.replyToRequestId ? {reply_to_request_id: submission.replyToRequestId} : {}),
        // The agent chosen explicitly with «@Name»; the mention itself is not in `request`.
        ...(submission.addressedAgent ? {addressed_agent: submission.addressedAgent} : {}),
        // The note a thread was opened from with its «+»: explicit, authorized destination context.
        ...(submission.originNoteId ? {origin_note_id: submission.originNoteId} : {}),
        // Photos sent with the message (#188): names of photos already stored for this account.
        ...(submission.attachments?.length ? {attachments: submission.attachments} : {}),
      }),
      signal: controller.signal,
    });
  } catch {
    throw new ProductRequestError("The request outcome is unknown because the network failed.", true);
  } finally {
    clearTimeoutImpl(timeout);
  }

  if (!response.ok) {
    const retryable = response.status >= 500;
    throw new ProductRequestError("Odyssey rejected or could not complete the HTTP request.", retryable);
  }

  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new ProductRequestError("Odyssey returned an unreadable response.", true);
  }

  const result = validateProductResponse(payload);
  if (result.request_id !== submission.requestId) {
    throw new ProductRequestError("Odyssey returned a mismatched request identifier.");
  }
  const finished = typeof monotonicImpl === "function" ? monotonicImpl() : null;
  if (result.request_detail && validMs(started) && validMs(finished) && finished >= started) {
    result.request_detail.operational.browser_product_duration_ms = finished - started;
  }
  return result;
}
