export class CalendarRequestError extends Error {
  constructor(message) {
    super(message);
    this.name = "CalendarRequestError";
  }
}

export async function requestCalendar({
  endpoint = "/api/calendar", operation, payload = {}, fetchImpl = globalThis.fetch,
}) {
  if (!["month", "day", "schedule", "actionable"].includes(operation)) throw new CalendarRequestError("Operación de calendario no compatible.");
  let response;
  try {
    response = await fetchImpl(endpoint, {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: {Accept: "application/json", "Content-Type": "application/json"},
      body: JSON.stringify({operation, ...payload}),
    });
  } catch {
    throw new CalendarRequestError("No se ha podido cargar el calendario.");
  }
  let value;
  try { value = await response.json(); } catch { throw new CalendarRequestError("Odyssey devolvió un calendario inválido."); }
  if (!response.ok) throw new CalendarRequestError("No se ha podido completar la consulta de calendario.");
  return validateCalendarResponse(value);
}

export function validateCalendarResponse(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new CalendarRequestError("Calendario inválido.");
  if (value.kind === "calendar_month") {
    if (!month(value.month) || !Array.isArray(value.days)) throw new CalendarRequestError("Mes inválido.");
    const days = value.days.map(validateMonthDay);
    if (days.some((day) => day.date.slice(0, 7) !== value.month)) throw new CalendarRequestError("Mes inconsistente.");
    return {kind: "calendar_month", month: value.month, days};
  }
  if (value.kind === "calendar_day") {
    if (!isoDate(value.date) || typeof value.materialized !== "boolean" || !Array.isArray(value.content) ||
        !Array.isArray(value.captures) || !Array.isArray(value.references)) {
      throw new CalendarRequestError("Día inválido.");
    }
    return {
      kind: "calendar_day", date: value.date, materialized: value.materialized,
      content: value.content.map(validateBlock),
      ...(value.mutation ? {mutation: validateMutation(value.mutation)} : {}),
      captures: value.captures.map(validateCapture), references: value.references.map(validateReference),
    };
  }
  if (value.kind === "calendar_actionable") {
    if (typeof value.timezone !== "string" || !Array.isArray(value.overdue) || !Array.isArray(value.open)) {
      throw new CalendarRequestError("Lista de tareas inválida.");
    }
    return {kind: "calendar_actionable", timezone: value.timezone,
      overdue: value.overdue.map(validateActionableItem), open: value.open.map(validateActionableItem)};
  }
  if (value.kind === "calendar_schedule") {
    if (!isoDate(value.start_date) || ![1, 3, 7].includes(value.day_count) || typeof value.timezone !== "string" ||
        !Array.isArray(value.days)) throw new CalendarRequestError("Agenda inválida.");
    return {
      kind: "calendar_schedule", start_date: value.start_date, day_count: value.day_count, timezone: value.timezone,
      days: value.days.map((day) => {
        if (!day || !isoDate(day.date) || !Array.isArray(day.all_day) || !Array.isArray(day.timed)) {
          throw new CalendarRequestError("Día de agenda inválido.");
        }
        return {date: day.date, all_day: day.all_day.map(validateScheduleItem), timed: day.timed.map(validateScheduleItem)};
      }),
    };
  }
  throw new CalendarRequestError("Respuesta de calendario no compatible.");
}

const SCHEDULE_TIME = /^\d{2}:\d{2}$/;

function validateScheduleItem(value) {
  if (!value || typeof value.note_id !== "string" || typeof value.note_type !== "string" || typeof value.name !== "string" ||
      !["occurrence", "planned", "deadline", "target"].includes(value.role) ||
      (value.start_time != null && !SCHEDULE_TIME.test(value.start_time)) ||
      (value.end_time != null && !SCHEDULE_TIME.test(value.end_time)) ||
      (value.occurrence_date != null && !isoDate(value.occurrence_date))) {
    throw new CalendarRequestError("Elemento de agenda inválido.");
  }
  return {
    note_id: value.note_id, note_type: value.note_type, name: value.name, role: value.role,
    start_time: value.start_time ?? null, end_time: value.end_time ?? null, recurring: value.recurring === true,
    occurrence_date: value.occurrence_date ?? null, completed: value.completed === true,
    ...(value.identity_role === "self" ? {identity_role: "self"} : {}),
  };
}

function validateMonthDay(value) {
  if (!value || !isoDate(value.date) || typeof value.materialized !== "boolean" ||
      typeof value.has_content !== "boolean") throw new CalendarRequestError("Día mensual inválido.");
  return {
    date: value.date, materialized: value.materialized, has_content: value.has_content,
    captured_fact_count: count(value.captured_fact_count),
    reference_count: count(value.reference_count),
    previews: Array.isArray(value.previews) ? value.previews.map(validateBlock) : [],
    preview_total: value.preview_total === undefined ? 0 : count(value.preview_total),
  };
}
function validateCapture(value) {
  if (!value || !Array.isArray(value.facts)) throw new CalendarRequestError("Captura inválida.");
  return {source: validateSummary(value.source), facts: value.facts.map(validateBlock), ...(value.mutation ? {mutation: validateMutation(value.mutation)} : {})};
}
function validateReference(value) {
  if (!value || !Array.isArray(value.blocks)) throw new CalendarRequestError("Referencia inválida.");
  return {source: validateSummary(value.source), blocks: value.blocks.map(validateBlock), ...(value.mutation ? {mutation: validateMutation(value.mutation)} : {})};
}
function validateSummary(value) {
  if (!value || !text(value.id) || !text(value.name) || !text(value.type) || !Array.isArray(value.tags) ||
      !text(value.created_at) || !text(value.updated_at) || !value.properties || typeof value.properties !== "object" || Array.isArray(value.properties)) {
    throw new CalendarRequestError("Nota relacionada inválida.");
  }
  return {id: value.id, name: value.name, type: value.type, tags: value.tags.filter(text), created_at: value.created_at, updated_at: value.updated_at, properties: value.properties, ...(value.identity_role === "self" ? {identity_role: "self"} : {})};
}
function validateMutation(value) {
  if (!Number.isInteger(value.revision) || value.revision < 1 || !/^[a-f0-9]{64}$/.test(value.source_hash)) throw new CalendarRequestError("Metadatos de edición inválidos.");
  return {revision: value.revision, source_hash: value.source_hash};
}
function validateBlock(value) {
  if (!value || !["heading", "paragraph", "list_item"].includes(value.kind) || !Array.isArray(value.segments)) throw new CalendarRequestError("Contenido de calendario inválido.");
  const chips = value.reference_chips ?? [];
  if (!Array.isArray(chips)) throw new CalendarRequestError("Referencias de calendario inválidas.");
  if (value.fact_locator !== undefined && (!text(value.fact_locator) || value.kind !== "list_item" || value.deletable !== true)) throw new CalendarRequestError("Hecho editable inválido.");
  return {kind: value.kind, segments: value.segments.map(validateSegment),
    ...(value.fact_locator ? {fact_locator: value.fact_locator, deletable: true} : {}),
    reference_chips: chips.map(chip => {
    if (!chip || typeof chip.mention !== "string" || !["confirmed", "pending"].includes(chip.status) ||
        (chip.status === "confirmed" && (!text(chip.target_id) || !text(chip.target_type) || !text(chip.target_name)))) {
      throw new CalendarRequestError("Referencia de calendario inválida.");
    }
    if (chip.reference_index !== undefined && (!Number.isInteger(chip.reference_index) || chip.reference_index < 0)) throw new CalendarRequestError("Referencia de calendario inválida.");
    if (chip.group_id !== undefined && !text(chip.group_id)) throw new CalendarRequestError("Grupo de calendario inválido.");
    return {mention: chip.mention, status: chip.status, target_id: chip.target_id, target_type: chip.target_type,
      ...(chip.reference_index !== undefined ? {reference_index: chip.reference_index} : {}),
      ...(chip.role ? {role: chip.role} : {}), ...(chip.group_id ? {group_id: chip.group_id} : {}),
      target_name: chip.target_name, ...(chip.identity_role === "self" ? {identity_role: "self"} : {})};
  })};
}
function validateSegment(value) {
  if (!value || typeof value.text !== "string") throw new CalendarRequestError("Segmento de calendario inválido.");
  const linked = value.target_id !== undefined || value.target_type !== undefined;
  if (linked && (!text(value.target_id) || !text(value.target_type))) throw new CalendarRequestError("Enlace de calendario inválido.");
  return linked ? {text: value.text, target_id: value.target_id, target_type: value.target_type, ...(value.identity_role === "self" ? {identity_role: "self"} : {})} : {text: value.text};
}
function count(value) { if (!Number.isInteger(value) || value < 0) throw new CalendarRequestError("Conteo de calendario inválido."); return value; }
function text(value) { return typeof value === "string" && value.length > 0; }
function isoDate(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}
function month(value) { return typeof value === "string" && /^\d{4}-\d{2}$/.test(value) && isoDate(`${value}-01`); }

function validateActionableItem(value) {
  const text = (item) => item === null || item === undefined || typeof item === "string";
  if (!value || typeof value.note_id !== "string" || typeof value.note_type !== "string" || typeof value.name !== "string" ||
      typeof value.status !== "string" || !text(value.deadline) || !text(value.target_date) || !text(value.planned_start) ||
      (value.occurrence_date != null && !isoDate(value.occurrence_date)) || !text(value.completion_property)) {
    throw new CalendarRequestError("Tarea inválida.");
  }
  return {
    note_id: value.note_id, note_type: value.note_type, name: value.name, status: value.status,
    deadline: value.deadline ?? null, target_date: value.target_date ?? null, planned_start: value.planned_start ?? null,
    overdue: value.overdue === true, recurring: value.recurring === true, occurrence_date: value.occurrence_date ?? null,
    completion_property: value.completion_property ?? null,
    ...(value.identity_role === "self" ? {identity_role: "self"} : {}),
  };
}
