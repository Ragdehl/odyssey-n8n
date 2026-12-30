// Seeded generator of runtime results for the presentation parity test.
export function makeRandom(seed) {
  let state = seed >>> 0;
  const next = () => { state = (state + 0x6d2b79f5) >>> 0; let t = state; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  return {next, pick: (items) => items[Math.floor(next() * items.length)], int: (n) => Math.floor(next() * n)};
}

const ID = "web-fuzz";
const stage = {name: "luna", outcome: "completed", duration_ms: 12.5, model: "m", reasoning_effort: "low", error_category: null, estimated_cost_usd: 0.001,
  usage: {input_tokens: 10, output_tokens: 2}, provider_calls: [{name: "call", outcome: "ok", duration_ms: 3, ordinal: 1, response_id: "resp", parse_status: "parsed"}],
  start_offset_ms: 0, substeps: [{name: "s", outcome: "ok", start_offset_ms: 0, duration_ms: 1, error_category: null}],
  coverage: {attributed_ms: 1, unattributed_ms: 0, coverage_pct: 100, overlapping_ms: 0}, input_sizes: {request_bytes: 10}};
const operational = {total_duration_ms: 40, stages: [stage], coverage: {attributed_ms: 1, unattributed_ms: 0, coverage_pct: 50, overlapping_ms: 0},
  product_execution_duration_ms: 30, queue_wait_duration_ms: 1, activity: [
    {name: "orfeo", outcome: "completed", unit_id: "1", summary: {units: [{fact: "f", instructions: "i", unit: 1, operation: "record"}], explanation: "e"}},
    {name: "hermes", summary: {references: [{mention: "Quique", cardinality: "single"}]}},
    {name: "kronos", summary: {expressions: [{meaning: "hoy", start: "2026-12-18", end: "2026-12-18", precision: "day"}]}},
    {name: "atlas", summary: {bindings: [{mention: "Quique", state: "resolved", name: "Quique Arana", type: "person"}]}},
    {name: "circe", summary: {instructions: ["x"], status: "plan"}},
    {name: "gaia", summary: {identities: [{decision: "create", name: "Ana", note_type: "person"}]}},
    {name: "polaris", summary: {destination: "Day", calendar_date: "2026-12-18"}},
    {name: "vesta_properties", summary: {properties: [{field: "city", value: "Lyon"}, {field: "n", value: 3}]}},
    {name: "nova_facts", summary: {fact: "fact"}}, {name: "apolo", summary: {answer: "a"}}]};
const searchSnapshot = {version: 1, query: "Quique", filters: [], note_ids: ["a", "b"], total: 2, truncated: false, sort: "relevance", ranking_version: "v1", executed_at: "t"};
const affectedSnapshot = {version: 3, kind: "affected_notes", executed_at: "t", note_ids: ["a"], total: 1, truncated: false};
const templates = [
  {request_id: ID, product_outcome: "ANSWER", message: "m", actions: [{kind: "retrieve", status: "completed", apolo: {status: "resolved", answer: "a"}, retrieval: {items: [{id: "n", type: "person", path: "n.md", content: " c ", primary_name: "N"}], related_items: [{id: "r", source_id: "s", source_type: "t", source_path: "p", content: "rc", source_name: "S"}]}}], operational, thread_mode: "READ", speaker_id: "apolo", note_result_snapshot: searchSnapshot},
  {request_id: ID, product_outcome: "ANSWER", actions: [{units: [{stable_note_id: "n", operation: "record", status: "completed"}]}], affected_stable_note_ids: ["n"], note_result_snapshot: affectedSnapshot, presentation_intent: "answer_and_note_set", feedback_report: "fb", presentations: [{kind: "x"}]},
  {request_id: ID, product_outcome: "ANSWER", presentation_intent: "note_set", note_result_snapshot: searchSnapshot, message: "set"},
  {request_id: ID, product_outcome: "ANSWER", actions: [{kind: "guide", status: "completed", collection: {outcome: "ANSWERABLE", members: [{value: "Ana"}, {value: "Quique"}]}}], message: "guide"},
  {request_id: ID, product_outcome: "CLARIFY", message: "¿Cuál?", product_reason: "ambiguous", clarification: {request_id: "c1", requested_reference: "Quique", pending_record_id: "p1", options: [{id: "quique-arana", label: "Quique Arana", note_type: "person", evidence: "e1"}, {id: "leo-ruiz", label: "Quique Ruiz", note_type: "person", evidence: "e2"}]}},
  {request_id: ID, product_outcome: "CANCELLED", status: "partial", product_reason: "user", note_result_snapshot: affectedSnapshot},
  {request_id: ID, product_control: "CANCEL"},
  {request_id: ID, product_outcome: "CANNOT_ANSWER", product_reason: "nothing", operational},
  {request_id: "other", product_outcome: "ANSWER"},
];
const values = [undefined, null, true, false, 0, -1, 1, 2, 3, 1.5, 101, 1e6, "", " ", "\u00a0", "\ufeff", "x", "x ", "😀", "😀".repeat(41), "a".repeat(81), "a".repeat(121), "a".repeat(161), "a".repeat(241), "a".repeat(321), "a".repeat(513), "a".repeat(1001), "a".repeat(8193),
  "123", "1234", "quique-arana", "bad id", "web-fuzz", "ANSWER", "CLARIFY", "CANCELLED", "CANNOT_ANSWER", "CANCEL", "partial", "completed", "succeeded", "guide", "retrieve", "resolved", "ANSWERABLE",
  "note_set", "answer_and_note_set", "READ", "WRITE", "affected_notes", [], [null], [{}], [1, 1], ["a", "a"], {}, {value: "v"}, {name: "x", outcome: "y"}];

const clone = (value) => value === undefined ? undefined : JSON.parse(JSON.stringify(value));
function containers(value, out = []) {
  if (value && typeof value === "object") { out.push(value); for (const item of Object.values(value)) containers(item, out); }
  return out;
}

export function fuzzResults(random, count) {
  const results = [];
  for (let index = 0; index < count; index += 1) {
    const r = clone(random.pick(templates));
    const mutations = 1 + random.int(4);
    for (let step = 0; step < mutations; step += 1) {
      const target = random.pick(containers(r));
      const keys = Object.keys(target);
      const key = Array.isArray(target) ? (keys.length ? random.int(keys.length + 1) : 0)
        : random.next() < 0.8 && keys.length ? random.pick(keys) : random.pick(["request_id", "message", "status", "kind", "units", "items", "name", "summary", "value", "id", "version", "total"]);
      const value = clone(random.pick(values));
      if (value === undefined && !Array.isArray(target)) delete target[key];
      else target[key] = value === undefined ? null : value;
    }
    results.push(r);
  }
  return results;
}
