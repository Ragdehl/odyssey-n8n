// Parity: the runtime edge validators accept, reject and forward exactly as the n8n Code nodes.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import test from "node:test";
import {fileURLToPath} from "node:url";
import {DEV_ENV, renderOnlineWorkflow} from "./support/n8n_workflow.mjs";
import {makeRandom} from "./support/presentation_fuzz.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const PYTHON = process.env.ODYSSEY_TEST_PYTHON || "python3";
const HASH = "a".repeat(64);
const templates = {
  request: [{request: " ¿Dónde vive Ana? ", request_id: "web-1", conversation_id: "thread-1"}, {request: "Mira", request_id: "web-9", conversation_id: "t", attachments: ["0123456789abcdef01234567.webp"]}, {request: "x", request_id: "web-2"}, {request: "hola", request_id: "web-3", conversation_id: "t", addressed_agent: "athena_guide"}, {request: "hola", request_id: "web-4", conversation_id: "t", addressed_agent: "a b"}, {request: "hola", request_id: "web-5", conversation_id: "t", addressed_agent: null}, {request: "hola", request_id: "web-6", conversation_id: "t", addressed_agent: 3}, {request: "Es un pueblo", request_id: "web-7", conversation_id: "t", origin_note_id: "viladrau"}, {request: "x", request_id: "web-8", conversation_id: "t", origin_note_id: "../a"}, {request: "x", request_id: "web-9", conversation_id: "t", origin_note_id: null}],
  conversation: [
    {operation: "main", limit: 20, before: "c"}, {operation: "load", conversation_id: "t1", limit: 40, before: "x"}, {operation: "create", conversation_id: "t2"},
    {operation: "list", include_archived: true}, {operation: "list", welcome_language: "es"}, {operation: "turn", conversation_id: "t1", request_id: "r1", role: "user", text: "hola", status: "pending", request_detail: {a: 1}, note_result_snapshot: {version: 1}, speaker_id: "s", presentations: []},
    {operation: "turn", conversation_id: "t1", request_id: "r1", role: "assistant", text: "ok", feedback_report: "fb"}, {operation: "feedback", conversation_id: "t1", request_id: "r1", feedback_report: "bad", unit_id: "u1"},
    {operation: "progress", request_id: "r1"}, {operation: "cancel", conversation_id: "t1", request_id: "r1"}, {operation: "archive", conversation_id: "t1"}, {operation: "restore", conversation_id: "t1"}, {operation: "preferences", language: "fr"}, {operation: "preferences"},
  ],
  notes: [
    {operation: "capabilities"}, {operation: "query", query: "Leo", filters: [{field: "type", op: "eq", value: "person"}], snapshot_ids: ["a"], page_size: 8, cursor: "c", sort: "relevance", mode: "feed"},
    {operation: "query_batch", queries: [{mode: "feed", query: "", filters: [], sort: "relevance", page_size: 6}, {filters: []}]}, {operation: "intelligent", query: "Leo", filters: [], page_size: 5, cursor: "x", sort: "relevance"},
    {operation: "reference_atlas_search", note_id: "n", mention: "Leo", query: "Leo", fact: "f"}, {operation: "detail", note_id: "n"}, {operation: "backlinks", note_id: "n", page_size: 10, cursor: "c"}, {operation: "hierarchy", note_id: "n", direction: "descendants", field: "contained_in", page_size: 10, cursor: "c"}, {operation: "hierarchy", note_id: "n", direction: "ancestors"},
    {operation: "delete_fact", note_id: "n", fact_locator: "r:0", expected_revision: 2, expected_source_hash: HASH, request_id: "r1"}, {operation: "delete_note", note_id: "n", expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "edit_metadata", note_id: "n", changes: {name: "Ana"}, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "update_fact_reference", note_id: "n", fact_locator: "r:0", reference_index: 0, target_id: "t", expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "update_fact_reference", note_id: "n", fact_locator: "r:0", reference_index: null, target_id: null, inline_target_id: "t", expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "update_fact_reference", note_id: "n", fact_locator: "r:0", reference_index: 1, target_id: null, target_ids: ["a", "b"], expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "anchor_fact_span", note_id: "n", fact_locator: "r:0", mention: "su familia", target_id: "t", expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "anchor_fact_span", note_id: "n", fact_locator: "r:0", mention: "su familia", target_ids: ["a", "b"], expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "anchor_fact_span", note_id: "n", fact_locator: "r:0", mention: "su familia", pending: true, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "anchor_fact_span", note_id: "n", fact_locator: "r:0", mention: "su familia", clear: true, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "anchor_fact_span", note_id: "n", fact_locator: "r:0", mention: "su familia", pending: true, clear: true, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "create_note_for_reference", note_id: "n", fact_locator: "r:0", reference_index: 0, new_note: {type: "person", name: "Tomeu"}, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "create_note_for_reference", note_id: "n", fact_locator: "r:0", reference_index: -1, new_note: {type: "person", name: "Tomeu"}, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "create_note_for_reference", note_id: "n", fact_locator: "r:0", reference_index: 0, new_note: {type: "person", name: "   "}, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "create_note_for_reference", note_id: "n", fact_locator: "r:0", reference_index: 0, new_note: {type: "person", name: "Tomeu", id: "x"}, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "create_note_for_reference", note_id: "n", fact_locator: "r:0", reference_index: 0, new_note: {type: "person", name: "Rafa"}, message: "Crear la nota «Rafa» (Persona)", expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "create_note_for_reference", note_id: "n", fact_locator: "r:0", reference_index: 0, new_note: {type: "person", name: "Rafa"}, message: "  ", expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "create_note_for_reference", note_id: "n", fact_locator: "r:0", reference_index: 0, new_note: {type: "person", name: "Rafa"}, message: 7, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "undo_reference_creation", creation_request_id: "notes-1", request_id: "notes-2"},
    {operation: "undo_reference_creation", creation_request_id: "notes-1", request_id: "notes-2", note_id: "n"},
    {operation: "undo_create_note_for_reference", note_id: "n", fact_locator: "r:0", reference_index: 0, created_note_id: "c", previous_reference: {role: "reference", reason: "ambiguous", candidate_ids: ["a"]}, expected_revision: 2, expected_source_hash: HASH, request_id: "r2"},
    {operation: "undo_create_note_for_reference", note_id: "n", fact_locator: "r:0", reference_index: 0, created_note_id: "c", previous_reference: {role: "reference", reason: null, candidate_ids: [7]}, expected_revision: 2, expected_source_hash: HASH, request_id: "r2"},
    {operation: "anchor_fact_span", note_id: "n", fact_locator: "r:0", mention: "su familia", pending: false, expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "anchor_fact_span", note_id: "n", fact_locator: "r:0", mention: "", target_ids: [], expected_revision: 1, expected_source_hash: HASH, request_id: "r1"},
    {operation: "forge_begin", draft_id: "d", scope: {kind: "x"}}, {operation: "forge_update", draft_id: "d", expected_revision: 1, document: {}, entry: {}}, {operation: "forge_turn", draft_id: "d", expected_revision: 1, message: "m", language: "es"},
    {operation: "review_open", request_id: "r1", conversation_id: "c"}, {operation: "review_load", conversation_id: "c"}, {operation: "review_state", conversation_id: "c", state: "closed"}, {operation: "conversation_agent", conversation_id: "c"}, {operation: "conversation_agent", conversation_id: "c", agent: "odyssey"}, {operation: "follow_up", conversation_id: "c", state: "closed"}, {operation: "follow_up", conversation_id: "c", state: "open"}, {operation: "olimpo_agents"}, {operation: "olimpo_agents", agent_id: "x"}, {operation: "gaia_begin", draft_id: "gaia-d1"}, {operation: "gaia_turn", draft_id: "gaia-d1", expected_revision: 1, message: "Hola", request_id: "gaia-turn-0001", language: "es"}, {operation: "gaia_save", draft_id: "gaia-d1", expected_revision: 3, consent: {accepted: true, permissions_digest: "a", autonomous: []}}, {operation: "gaia_save", draft_id: "gaia-d1", expected_revision: 3, consent: {}, extra: 1}, {operation: "personal_agent_permissions", agent_id: "pa-1", expected_revision: 1, permissions: {}}, {operation: "agent_memory", agent_id: "pa-1", action: "list"}, {operation: "agent_memory", agent_id: "pa-1", action: "add", expected_revision: 0, kind: "decision", text: "x", source: "agent"}, {operation: "agent_chat_begin", agent_id: "pa-1", language: "es"}, {operation: "agent_chat_turn", agent_id: "pa-1", message: "Hola", request_id: "agent-turn-0001", language: "es"}, {operation: "agent_chat_turn", agent_id: "pa-1", message: "Hola", request_id: "agent-turn-0001", source: "agent"}, {operation: "agent_chat_decide", agent_id: "pa-1", proposal_id: "p-1", decision: "accept"}, {operation: "agent_chat_decide", agent_id: "pa-1", proposal_id: "p-1", decision: "accept", permissions: {}},
  ],
  calendar: [{operation: "month", month: "2026-12"}, {operation: "day", date: "2026-12-18"}],
  reminders: [{operation: "list", status: "active"}, {operation: "create", reminder: {text: "x"}}, {operation: "update", id: "r", revision: 1, changes: {}}, {operation: "cancel", id: "r", revision: 1}, {operation: "fires", hours: 0}, {operation: "mark", id: "r", key: "k", state: "delivered"}, {operation: "mark", id: "r", key: "k", state: "snoozed", snooze_minutes: 10}, {operation: "push_key"}, {operation: "push_subscribe", subscription: {endpoint: "https://fcm.googleapis.com/fcm/send/x", keys: {}}, label: "Pixel"}, {operation: "push_unsubscribe", id: "sub-1"}, {operation: "push_devices"}],
  insights: [{operation: "dashboard"}, {operation: "refresh"}, {operation: "create", question: "¿Cuántos?"}, {operation: "edit", widget_id: "w", question: "q"}, {operation: "delete", widget_id: "w"}, {operation: "layout", widgets: [{id: "w", x: 1}]}],
};
const keys = ["operation", "direction", "field", "request", "request_id", "conversation_id", "addressed_agent", "origin_note_id", "attachments", "limit", "before", "include_archived", "welcome_language", "language", "role", "text", "status", "request_detail", "note_result_snapshot", "speaker_id", "feedback_report", "presentations", "unit_id",
  "query", "queries", "filters", "snapshot_ids", "page_size", "cursor", "sort", "mode", "note_id", "mention", "fact", "fact_locator", "expected_revision", "expected_source_hash", "changes", "reference_index", "target_id", "inline_target_id", "target_ids", "draft_id", "scope", "month", "date", "question", "widget_id", "widgets", "status", "reminder", "revision", "hours", "key", "state", "snooze_minutes", "subscription", "label", "id", "authenticated_actor", "external_principal", "allow_existing_account_welcome"];
const values = [undefined, null, "ancestors", "descendants", "hierarchy", true, false, 0, 1, -1, 2, 33, 40, 41, 50, 51, 1.5, "", " ", "x", "es", "de", "web-1", "bad id", "a".repeat(129), "a".repeat(257), "a".repeat(1025), "a".repeat(2049), "a".repeat(4097), "a".repeat(8193), "😀".repeat(1025),
  "2026-12", "2026-12-18", "26-1", "main", "list", "turn", "user", "assistant", "feedback", "query", "query_batch", "detail", "archive", "preferences", "month", "day", "create", "layout", HASH, "A".repeat(64),
  [], ["a"], ["a", ""], ["0123456789abcdef01234567.webp"], Array(5).fill("0123456789abcdef01234567.webp"), [{}], Array(17).fill({}), Array(33).fill({filters: []}), [{cursor: "c"}], [{page_size: 41}], [{id: "w"}, {}], {}, {a: 1}, {stable_user_id: "forged"}];

function fuzz(random, route) {
  const body = JSON.parse(JSON.stringify(random.pick(templates[route])));
  for (let step = 0, n = random.int(4); step < n; step += 1) {
    const key = random.next() < 0.6 && Object.keys(body).length ? random.pick(Object.keys(body)) : random.pick(keys);
    const value = random.pick(values);
    if (value === undefined) delete body[key]; else body[key] = JSON.parse(JSON.stringify(value));
  }
  return body;
}

test("runtime edge validators match the n8n DEV validators on seeded fuzzed bodies", async () => {
  const rendered = await renderOnlineWorkflow(DEV_ENV);
  const nodes = {request: "Validate browser request", conversation: "Validate conversation request", notes: "Validate Notes request", calendar: "Validate Calendar request", insights: "Validate Insights request", reminders: "Validate Reminders request"};
  const random = makeRandom(181220);
  const cases = [];
  for (const route of Object.keys(templates)) {
    for (const body of templates[route]) {
      cases.push({route, body});
      // Systematic single mutations: every field of every template with every probe value.
      for (const key of new Set([...Object.keys(body), "authenticated_actor", "external_principal", "operation"])) {
        for (const value of values) {
          const mutated = JSON.parse(JSON.stringify(body));
          if (value === undefined) delete mutated[key]; else mutated[key] = JSON.parse(JSON.stringify(value));
          cases.push({route, body: mutated});
        }
      }
    }
    for (let index = 0; index < 3000; index += 1) cases.push({route, body: fuzz(random, route)});
  }
  const expected = cases.map(({route, body}) => {
    const item = new Function("$input", rendered.code(nodes[route]))({first: () => ({json: {body, headers: {}}})})[0].json;
    if (route !== "request" && item.invalid) return "INVALID";
    return JSON.parse(JSON.stringify(item));
  });
  const run = spawnSync(PYTHON, ["-m", "tests.support.edge_validator_cli", DEV_ENV.ODYSSEY_DEV_STABLE_USER_ID], {cwd: ROOT, input: cases.map((c) => JSON.stringify(c)).join("\n") + "\n", maxBuffer: 1 << 28});
  assert.equal(run.status, 0, String(run.stderr));
  const actual = String(run.stdout).trim().split("\n").map((line) => JSON.parse(line));
  let mismatches = 0; const accepted = {};
  cases.forEach((c, index) => {
    if (expected[index] !== "INVALID" && expected[index].valid !== false) accepted[c.route] = (accepted[c.route] || 0) + 1;
    try { assert.deepStrictEqual(actual[index], expected[index]); } catch {
      mismatches += 1; if (mismatches <= 5) console.error(JSON.stringify({case: c, expected: expected[index], actual: actual[index]}).slice(0, 2000));
    }
  });
  assert.equal(mismatches, 0, `${mismatches}/${cases.length} differ`);
  for (const route of Object.keys(templates)) assert.ok(accepted[route] > 300, `${route} accepted ${accepted[route]}`);
});
