// Parity: the Python edge port of the product presentation answers exactly as the n8n code nodes.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import test from "node:test";
import {fileURLToPath} from "node:url";
import {loadN8nPresentation} from "./support/n8n_presentation.mjs";
import {fuzzResults, makeRandom} from "./support/presentation_fuzz.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const PYTHON = process.env.ODYSSEY_TEST_PYTHON || "python3";

function runPython(cases) {
  const run = spawnSync(PYTHON, ["-m", "tests.support.presentation_parity_cli"], {cwd: ROOT, input: cases.map((c) => JSON.stringify(c)).join("\n") + "\n", maxBuffer: 1 << 28});
  assert.equal(run.status, 0, String(run.stderr));
  return String(run.stdout).trim().split("\n").map((line) => JSON.parse(line));
}

function oracle(fn) {
  try { return {ok: fn()}; } catch (error) { if (error instanceof TypeError) return {throw: true}; throw error; }
}

test("the Python product presentation matches the n8n code nodes on seeded fuzzed runtime results", async () => {
  const n8n = await loadN8nPresentation();
  const random = makeRandom(20261218);
  const cases = [];
  for (const r of fuzzResults(random, 4000)) {
    const body = {request: random.pick(["Pregunta sintética", " ", "", "x"]), request_id: random.pick(["web-fuzz", "web-fuzz", "other"])};
    cases.push({kind: "deliver", r, body});
    cases.push({kind: "project", value: {conversation_id: "c", turns: [{request_id: body.request_id, role: "assistant", text: body.request, delivery_result: r}, {request_id: "u", role: "user", text: "t"}]}});
  }
  cases.push({kind: "project", value: {body: {conversations: []}}}, {kind: "project", value: {preferences: {language: "es"}}});
  const expected = cases.map((c) => oracle(() => c.kind === "deliver" ? n8n.deliver(c.r, c.body) : n8n.projectConversation(c.value)));
  const actual = runPython(cases);
  let mismatches = 0;
  for (let index = 0; index < cases.length; index += 1) {
    try { assert.deepStrictEqual(actual[index], expected[index]); } catch (error) {
      mismatches += 1;
      if (mismatches <= 3) console.error(JSON.stringify({case: cases[index], expected: expected[index], actual: actual[index]}).slice(0, 4000));
    }
  }
  assert.equal(mismatches, 0, `${mismatches}/${cases.length} cases differ`);
  assert.ok(expected.some((e) => e.throw) && expected.some((e) => e.ok?.kind === "clarification"));
});
