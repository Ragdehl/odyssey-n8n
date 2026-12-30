// «@Name» explicit agent selection (Edgar, 22/12/2026; docs/architecture/agent-mentions.md).
// Deterministic cases M-P1..M-P6 of the design: reading the text, never interpreting meaning.
import test from "node:test";
import assert from "node:assert/strict";

import {ADDRESSABLE_AGENTS, parseAgentMention, suggestAgents} from "../odyssey_web/speaker-identities.js";
import {findRecoverableSubmission, requestProductResult} from "../odyssey_web/client.js";

test("M-P1 a leading @Hermes chooses the main agent and is removed from the request", () => {
  assert.deepEqual(parseAgentMention("@Hermes apunta que hoy he comido con Laia"), {
    kind: "agent", agent: "odyssey", request: "apunta que hoy he comido con Laia", handle: "Hermes",
  });
  assert.equal(parseAgentMention("  @Atenea, ¿cómo creo un tipo?").request, "¿cómo creo un tipo?");
  assert.equal(parseAgentMention("@Hefesto: quiero un tipo Receta").agent, "hefesto");
});

test("M-P2 handles match any interface language, case and accents insensitively", () => {
  for (const handle of ["hermes", "HERMES", "Hermès", "hermès"]) assert.equal(parseAgentMention(`@${handle} hola`).agent, "odyssey");
  for (const handle of ["Atenea", "Athéna", "athena"]) assert.equal(parseAgentMention(`@${handle} hola`).agent, "athena_guide");
  for (const handle of ["Hefest", "Héphaïstos", "Hephaestus"]) assert.equal(parseAgentMention(`@${handle} hola`).agent, "hefesto");
});

test("M-P3 an e-mail address is ordinary text", () => {
  assert.deepEqual(parseAgentMention("escribe a laia@prova.cat mañana"), {kind: "none", agent: null, request: "escribe a laia@prova.cat mañana"});
  assert.equal(parseAgentMention("@laia@prova.cat hola").kind, "none");
});

test("M-P4 an @ later in the text never changes the recipient", () => {
  assert.equal(parseAgentMention("dile a @Atenea que me ayude").kind, "none");
  assert.equal(parseAgentMention("Hoy he comido con Hermes y Laia").kind, "none");
});

test("M-P5 an unknown or not yet available agent stays literal text", () => {
  assert.deepEqual(parseAgentMention("@Zeus hola"), {kind: "unknown", agent: null, request: "@Zeus hola", handle: "Zeus"});
  for (const handle of ["Gaia", "Quirón", "Hades", "Cronos"]) assert.equal(parseAgentMention(`@${handle} hola`).kind, "unknown");
});

test("Iris is addressable since Quirón v1: «@Iris» asks her visual mode", () => {
  assert.deepEqual(parseAgentMention("@Iris dibuja un proceso").agent, "iris");
  assert.equal(parseAgentMention("@Iris dibuja un proceso").request, "dibuja un proceso");
});

test("M-P6 two leading agents ask the person to choose one", () => {
  assert.equal(parseAgentMention("@Atenea @Hefesto ayuda").kind, "multiple");
  // A second, unknown handle is just text of the message for the first agent.
  assert.deepEqual(parseAgentMention("@Atenea @Zeus ayuda").request, "@Zeus ayuda");
});

test("suggestions list the addressable agents whose visible name starts with what is typed", () => {
  assert.deepEqual(suggestAgents("@", "es").map(identity => identity.id), [...ADDRESSABLE_AGENTS]);
  assert.deepEqual(suggestAgents("@he", "es").map(identity => identity.name), ["Hermes", "Hefesto"]);
  assert.deepEqual(suggestAgents("@hé", "fr").map(identity => identity.name), ["Hermès", "Héphaïstos"]);
  assert.deepEqual(suggestAgents("@Atenea hola", "es"), []);
  assert.deepEqual(suggestAgents("hola @", "es"), []);
});

test("the product request carries the chosen agent, and a recovered delivery keeps it", async () => {
  const bodies = [];
  const fetchImpl = async (_url, init) => {
    const body = JSON.parse(init.body);
    bodies.push(body);
    return {ok: true, status: 200, headers: {get: () => "application/json"}, json: async () => ({request_id: body.request_id, status: "completed", kind: "answer", message: "ok"})};
  };
  await requestProductResult({endpoint: "/api/request", submission: {request: "hola", requestId: "r1", addressedAgent: "athena_guide"}, conversationId: "t", fetchImpl});
  await requestProductResult({endpoint: "/api/request", submission: {request: "hola", requestId: "r2"}, conversationId: "t", fetchImpl});
  assert.equal(bodies[0].addressed_agent, "athena_guide");
  assert.equal("addressed_agent" in bodies[1], false);
  const recovered = findRecoverableSubmission([{request_id: "r1", role: "user", text: "hola", addressed_agent: "hefesto"}], "t");
  assert.deepEqual(recovered, {request: "hola", requestId: "r1", conversationId: "t", addressedAgent: "hefesto"});
});

test("a thread opened from a note sends its origin note apart from the text", async () => {
  const bodies = [];
  const fetchImpl = async (_url, init) => {
    const body = JSON.parse(init.body);
    bodies.push(body);
    return {ok: true, status: 200, headers: {get: () => "application/json"}, json: async () => ({request_id: body.request_id, status: "completed", kind: "answer", message: "ok"})};
  };
  await requestProductResult({endpoint: "/api/request", submission: {request: "Es un pueblo.", requestId: "o1", originNoteId: "viladrau"}, conversationId: "t", fetchImpl});
  await requestProductResult({endpoint: "/api/request", submission: {request: "hola", requestId: "o2"}, conversationId: "t", fetchImpl});
  assert.equal(bodies[0].origin_note_id, "viladrau");
  assert.equal(bodies[0].request, "Es un pueblo.");
  assert.equal("origin_note_id" in bodies[1], false);
});
