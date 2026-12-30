import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";

import {
  ProductRequestError,
  PRODUCT_REQUEST_TIMEOUT_MS,
  createConversationId,
  createRequestId,
  createSubmission,
  findRecoverableSubmission,
  renderProductResultWithContinuity,
  requestConversation,
  requestProductResult,
  validateProductResponse,
} from "../odyssey_web/client.js";
import {
  NotesRequestError,
  requestNotes,
  validateNotesResponse,
} from "../odyssey_web/notes-client.js";

const fakeCrypto = {randomUUID: () => "11111111-2222-4333-8444-555555555555"};

function response({ok = true, status = 200, payload}) {
  return {
    ok,
    status,
    async json() {
      return payload;
    },
  };
}

test("new submissions trim text and receive a safe web request id", () => {
  assert.equal(createRequestId(fakeCrypto), "web-11111111-2222-4333-8444-555555555555");
  assert.deepEqual(createSubmission("  ¿Dónde trabaja Marta?  ", fakeCrypto), {
    request: "¿Dónde trabaja Marta?",
    requestId: "web-11111111-2222-4333-8444-555555555555",
  });
});

test("thread identity and request delivery identity are independently allocated", () => {
  const threadId = createConversationId(fakeCrypto);
  const submission = createSubmission("Añade un dato", fakeCrypto, threadId);
  assert.equal(threadId, "thread-11111111-2222-4333-8444-555555555555");
  assert.equal(submission.conversationId, threadId);
  assert.notEqual(submission.requestId, threadId);
  assert.match(submission.requestId, /^web-/);
});

test("empty submissions fail before transport", () => {
  assert.throws(() => createSubmission("   ", fakeCrypto), ProductRequestError);
});

test("reload offers the newest unmatched logical delivery without resending it", () => {
  const turns = [
    {request_id: "web-complete", role: "user", text: "first"},
    {request_id: "web-complete", role: "assistant", text: "done"},
    {request_id: "web-recover", role: "user", text: "remember this"},
  ];

  assert.deepEqual(findRecoverableSubmission(turns), {
    request: "remember this",
    requestId: "web-recover",
    conversationId: "main",
  });
  assert.equal(findRecoverableSubmission([...turns, {
    request_id: "web-recover", role: "assistant", text: "saved",
  }]), null);
  assert.equal(findRecoverableSubmission([
    {request_id: "../unsafe", role: "user", text: "x"},
  ]), null);
});

test("a missing secure identifier source fails closed", () => {
  assert.throws(() => createRequestId(null), ProductRequestError);
});

test("main-conversation transport accepts only an object response", async () => {
  let captured;
  const loaded = await requestConversation({
    operation: "load_main",
    payload: {conversation_id: "main"},
    fetchImpl: async (endpoint, options) => {
      captured = {endpoint, options};
      return response({payload: {conversation_id: "main", turns: []}});
    },
  });

  assert.equal(captured.endpoint, "/api/conversation");
  assert.deepEqual(JSON.parse(captured.options.body), {
    conversation_id: "main",
    operation: "load_main",
  });
  assert.equal(loaded.conversation_id, "main");
  await assert.rejects(
    requestConversation({operation: "load_main", fetchImpl: async () => response({payload: []})}),
    ProductRequestError,
  );
});

test("conversation load accepts an exact saved delivery alongside an assistant turn", async () => {
  const saved = {request_id: "req-exact", status: "completed", kind: "acknowledgement", message: "Guardado."};
  const loaded = await requestConversation({
    operation: "load",
    payload: {conversation_id: "thread-1", request_id: "req-exact"},
    fetchImpl: async () => response({payload: {conversation_id: "thread-1", turns: [
      {request_id: "req-exact", role: "user", text: "Guarda esto", saved_result: saved},
      {request_id: "req-exact", role: "assistant", text: "Guardado.", status: "completed"},
    ]}}),
  });
  assert.deepEqual(loaded.turns[0].saved_result, saved);
  await assert.rejects(requestConversation({
    operation: "load", payload: {conversation_id: "thread-1", request_id: "req-exact"},
    fetchImpl: async () => response({payload: {conversation_id: "thread-1", turns: [
      {request_id: "req-exact", role: "user", text: "Guarda esto", saved_result: {...saved, request_id: "other"}},
    ]}}),
  }), ProductRequestError);
});

test("a successful product result renders once when assistant continuity persists", async () => {
  const rendered = [];
  let persisted = 0;
  let warned = 0;
  const result = {request_id: "web-success", message: "Marta vive en Lyon."};

  await renderProductResultWithContinuity({
    result,
    renderResult: (value) => rendered.push(value),
    persistAssistantTurn: async () => { persisted += 1; },
    warnContinuity: () => { warned += 1; },
  });

  assert.deepEqual(rendered, [result]);
  assert.equal(persisted, 1);
  assert.equal(warned, 0);
});

test("a continuity persistence failure keeps the valid product result visible", async () => {
  const rendered = [];
  let warned = 0;
  const result = {request_id: "web-continuity", message: "Marta vive en Lyon."};

  await renderProductResultWithContinuity({
    result,
    renderResult: (value) => rendered.push(value),
    persistAssistantTurn: async () => { throw new Error("conversation unavailable"); },
    warnContinuity: () => { warned += 1; },
  });

  assert.deepEqual(rendered, [result]);
  assert.equal(warned, 1);
});

test("closed planner clarification is a normal bounded product result", () => {
  const result = validateProductResponse({
    request_id: "web-clarify",
    status: "needs_attention",
    kind: "clarification",
    message: "No he podido interpretar la solicitud.",
  });

  assert.equal(result.status, "needs_attention");
  assert.equal(result.kind, "clarification");
});

test("rich clarification requires bounded canonical candidate evidence", () => {
  const value = {
    request_id: "web-rich", status: "needs_attention", kind: "clarification",
    message: "No puedo identificar con seguridad a “mi hijo mayor”.",
    clarification: {
      request_id: "web-rich", requested_reference: "mi hijo mayor",
      options: [
        {id: "cloe", label: "Cloe", note_type: "person", evidence: "Mis hijos son Cloe y Bruno."},
        {id: "bruno", label: "Bruno", note_type: "person", evidence: "Mis hijos son Cloe y Bruno."},
      ],
    },
  };
  assert.equal(validateProductResponse(value).clarification.options.length, 2);
  assert.throws(() => validateProductResponse({
    ...value,
    clarification: {...value.clarification, options: [
      {...value.clarification.options[0], evidence: ""},
      value.clarification.options[1],
    ]},
  }), ProductRequestError);
  assert.throws(() => validateProductResponse({
    ...value,
    clarification: {...value.clarification, options: [
      value.clarification.options[0], value.clarification.options[0],
    ]},
  }), ProductRequestError);
});

test("legacy basic clarification options remain compatible but hybrid shapes fail closed", () => {
  const value = {
    request_id: "web-basic", status: "needs_attention", kind: "clarification",
    message: "¿A cuál te refieres?",
    clarification: {
      request_id: "web-basic",
      options: [{id: "atlas", label: "Atlas"}, {id: "apollo", label: "Apollo"}],
    },
  };
  assert.deepEqual(validateProductResponse(value).clarification.options, value.clarification.options);
  assert.throws(() => validateProductResponse({
    ...value,
    clarification: {...value.clarification, options: [
      {...value.clarification.options[0], note_type: "project", evidence: "Current project."},
      value.clarification.options[1],
    ]},
  }), ProductRequestError);
  assert.throws(() => validateProductResponse({
    ...value,
    clarification: {...value.clarification, rank: 1},
  }), ProductRequestError);
});

test("bounded collection and cannot-answer results keep grounded public fields", () => {
  const result = validateProductResponse({
    request_id: "web-collection",
    status: "completed",
    kind: "answer",
    message: "one, two",
    collection_members: [
      {kind: "literal", value: "one", stable_note_id: null, source_note_id: "source-1"},
      {kind: "literal", value: "two", stable_note_id: null, source_note_id: "source-2"},
    ],
  });
  assert.equal(result.collection_members.length, 2);
  assert.equal(validateProductResponse({
    request_id: "web-absent", status: "failed", kind: "cannot_answer",
    message: "No encuentro información pertinente en tus notas.",
  }).kind, "cannot_answer");
  assert.throws(() => validateProductResponse({
    ...result,
    collection_members: [{kind: "literal", value: "invented", source_note_id: "", stable_note_id: null}],
  }), ProductRequestError);
});

test("product response validation accepts only the narrow browser contract", () => {
  const valid = {
    request_id: "web-1",
    status: "partial",
    kind: "answer",
    message: "Marta trabaja en Thales.",
  };
  assert.deepEqual(validateProductResponse(valid), valid);
  assert.throws(
    () => validateProductResponse({...valid, kind: "debug_dump"}),
    ProductRequestError,
  );
  assert.throws(
    () => validateProductResponse({...valid, message: ""}),
    ProductRequestError,
  );
});

test("product response keeps optional speaker identity presentation metadata", () => {
  const value = {
    request_id: "web-apolo",
    status: "completed",
    kind: "answer",
    message: "Respuesta observada.",
    speaker_id: "apolo",
  };
  assert.deepEqual(validateProductResponse(value), value);
  assert.equal(validateProductResponse({...value, speaker_id: "not a valid id"}).speaker_id, undefined);
  const mixed = {...value, presentations: [
    {unit_id: "0", text: "READ result", speaker_id: "atlas"},
    {unit_id: "1", text: "SUPPORT result", speaker_id: "athena_guide"},
  ]};
  assert.deepEqual(validateProductResponse(mixed).presentations, mixed.presentations);
  const forge = {...value, presentations: [{unit_id: "2", text: "Diseñemos un tipo.", speaker_id: "athena_guide", forge_proposal: {scope: {kind: "edit_property", type_id: "person", property_id: "birth_date"}}}]};
  assert.deepEqual(validateProductResponse(forge).presentations, forge.presentations);
  const demos = {...value, presentations: [{text:"Here are examples.", speaker_id:"athena_guide", visualization_demos:["bar","line","donut","kpi","map","graph","heatmap","timeline","gantt","bubble","treemap","stacked_bar","scatter"]}]};
  assert.deepEqual(validateProductResponse(demos).presentations, demos.presentations);
  assert.equal(validateProductResponse({...value, presentations:[{text:"bad demo", visualization_demos:["invented"]}]}).presentations, undefined);
  // «@Iris» (Quirón v1): her illustration travels as data in the bubble; anything else is refused.
  const illustration = {...value, presentations: [{text: "Una neurona.", speaker_id: "iris", visual: {origin: "iris", viewBox: [0, 0, 100, 60], params: [], derived: [], elements: [{type: "circle", cx: 10, cy: 10, r: 5}]}}]};
  assert.deepEqual(validateProductResponse(illustration).presentations, illustration.presentations);
  assert.equal(validateProductResponse({...value, presentations: [{text: "x", visual: "<svg/>"}]}).presentations, undefined);
  assert.equal(validateProductResponse({...value, presentations: [{text: "x", visual: {elements: "no"}}]}).presentations, undefined);
  const visualization = {state: "ready", chart: {type: "kpi", title: "Observed", x_column: null,
    value_column: "value", series_column: null, x_label: "", value_label: "Notes", unit: ""},
    columns: ["value"], rows: [[7]], origin: "Atlas READ", scope: "current workspace index",
    workspace: "workspace-fixture", observed_at: "2026-12-14T12:00:00+01:00", explanation: "Observed."};
  const ganttVisualization={...visualization,chart:{...visualization.chart,type:"gantt",x_column:"task",value_column:null,start_date_column:"planned_start",end_date_column:"planned_end",actual_start_column:"actual_start",actual_end_column:"actual_end",note_id_column:"task_id",dependency_column:"depends_on",y_label:"Actual"},columns:["task_id","task","planned_start","planned_end","actual_start","actual_end","depends_on"],rows:[["t1","Task","2026-12-01","2026-12-10",null,null,null]]};
  assert.deepEqual(validateProductResponse({...value,presentations:[{text:"Schedule",speaker_id:"iris",visualization:ganttVisualization}]}).presentations[0].visualization,ganttVisualization);
  const invalidGantt={...ganttVisualization,chart:{...ganttVisualization.chart,end_date_column:null}};
  assert.equal(validateProductResponse({...value,presentations:[{text:"Schedule",speaker_id:"iris",visualization:invalidGantt}]}).presentations,undefined);
  const undatedGantt={...ganttVisualization,rows:[["t1","Task",null,null,null,null,null]]};
  assert.equal(validateProductResponse({...value,presentations:[{text:"Schedule",speaker_id:"iris",visualization:undatedGantt}]}).presentations,undefined);
  const cChart={...visualization,chart:{...visualization.chart,type:"scatter",value_column:null,x_column:null,x_measure_column:"x",y_measure_column:"y",area_column:"area",series_column:"series",x_label:"X",y_label:"Y"},columns:["x","y","area","series"],rows:[[-2,0,4,"A"],[0,3,0,"B"]]};
  assert.ok(validateProductResponse({...value,presentations:[{text:"Scatter",speaker_id:"iris",visualization:cChart}]}).presentations,"negative and zero Cartesian values remain valid");
  assert.ok(validateProductResponse({...value,presentations:[{text:"Scatter",speaker_id:"iris",visualization:{...cChart,rows:[[-2,0,null,"A"]]}}]}).presentations,"missing optional area remains missing");
  assert.equal(validateProductResponse({...value,presentations:[{text:"Scatter",speaker_id:"iris",visualization:{...cChart,rows:[[-2,0,-1,"A"]]}}]}).presentations,undefined,"negative area is rejected");
  const stacked={...visualization,chart:{...visualization.chart,type:"stacked_bar",x_column:"category",value_column:"amount",series_column:"series"},columns:["category","series","amount"],rows:[["A","Up",4],["A","Down",-2],["B","Up",null],["B","Down",0]]};
  assert.ok(validateProductResponse({...value,presentations:[{text:"Totals",speaker_id:"iris",visualization:stacked}]}).presentations,"stacked bars retain signs, missing values, and observed zeros");
  const chartTurn = {...value, presentations: [{text: "Observed.", speaker_id: "iris", visualization}]};
  assert.deepEqual(validateProductResponse(chartTurn).presentations[0].visualization, visualization);
  const mapVisualization = {state: "ready", chart: {type: "map", title: "Places", x_column: "longitude",
    value_column: "latitude", series_column: null, x_label: "", value_label: "", unit: "",
    latitude_column: "latitude", longitude_column: "longitude", note_id_column: "note_id", label_column: "label"},
    columns: ["note_id", "label", "latitude", "longitude"],
    rows: [["balma", "Balma", 43.6, 1.4]], omitted_rows: 1,
    origin: "Atlas READ", scope: "rows materialized by this READ", workspace: "workspace-fixture",
    observed_at: "2026-12-15T12:00:00+01:00", explanation: "Coordinates observed."};
  const mapTurn = {...value, presentations: [{text: "Places.", speaker_id: "iris", visualization: mapVisualization}]};
  assert.deepEqual(validateProductResponse(mapTurn).presentations[0].visualization, mapVisualization);
  assert.equal(validateProductResponse({...value, presentations: [{text: "Invalid map", speaker_id: "iris",
    visualization: {...mapVisualization, rows: [["balma", "Balma", 91, 1.4]]}}]}).presentations, undefined);
  assert.equal(validateProductResponse({...value, presentations: [{text: "Invalid chart", speaker_id: "iris",
    visualization: {...visualization, chart: {...visualization.chart, type: "tree"}}}]}).presentations, undefined);
  assert.equal(validateProductResponse({...value, presentations: [{text: "Invalid scope", forge_proposal: {scope: {kind: "edit_property", type_id: "person", property_id: "https://bad"}}}]}).presentations, undefined);
  assert.equal(validateProductResponse({...value, presentations: [{text: "Forged", speaker_id: "bad id"}]}).presentations, undefined);
});

test("invalid optional request detail does not invalidate a functional product response", () => {
  const result = validateProductResponse({
    request_id: "web-cost",
    status: "completed",
    kind: "answer",
    message: "Hecho.",
    request_detail: {
      request_id: "web-cost",
      operational: {total_duration_ms: 10, stages: []},
      estimated_cost: {status: "estimated", amount_usd: 0.000123, pricing_basis: "2026-09-07"},
    },
  });
  assert.equal(result.request_detail.estimated_cost.amount_usd, 0.000123);
  const degraded = validateProductResponse({
    request_id: "web-cost",
    status: "completed",
    kind: "answer",
    message: "Hecho.",
    request_detail: {
      request_id: "web-cost",
      operational: {total_duration_ms: 10, stages: []},
      estimated_cost: {status: "estimated", amount_usd: 0, pricing_basis: "unknown"},
    },
  });
  assert.equal(degraded.status, "completed");
  assert.equal(degraded.kind, "answer");
  assert.equal(degraded.message, "Hecho.");
  assert.equal(degraded.request_detail, undefined);
  const detailed = validateProductResponse({
    request_id: "web-cost", status: "completed", kind: "answer", message: "Hecho.",
    request_detail: {
      request_id: "web-cost", operational: {total_duration_ms: 10, stages: []},
      estimated_cost: {
        status: "partial", amount_usd: 0.002, pricing_basis: "2026-12-22", replayed: true,
        tokens: {input: 10, cached_input: 5, output: 2},
        by_agent: [{agent: "hefesto", status: "unavailable", amount_usd: null, calls: 1, unknown_calls: 1}],
      },
    },
  });
  assert.deepEqual(detailed.request_detail.estimated_cost.by_agent, [{agent: "hefesto", status: "unavailable", amount_usd: null, calls: 1, unknown_calls: 1}]);
  assert.equal(detailed.request_detail.estimated_cost.replayed, true);
  for (const estimated_cost of [
    {status: "unavailable", amount_usd: 0, pricing_basis: "2026-12-22"},
    {status: "partial", amount_usd: null, pricing_basis: "2026-12-22"},
    {status: "estimated", amount_usd: 0.1, pricing_basis: "2026-12-22", by_agent: [{agent: "x", status: "estimated", amount_usd: null, calls: 1, unknown_calls: 0}]},
  ]) {
    const dropped = validateProductResponse({
      request_id: "web-cost", status: "completed", kind: "answer", message: "Hecho.",
      request_detail: {request_id: "web-cost", operational: {total_duration_ms: 10, stages: []}, estimated_cost},
    });
    assert.equal(dropped.request_detail, undefined);
  }
  assert.throws(() => validateProductResponse({
    request_id: "web-cost", status: "completed", kind: "answer", message: "Hecho.",
    note_result_snapshot: {version: 99},
  }), ProductRequestError);
});

test("intelligent Notes preserves bounded planner attempts through its transport", () => {
  const page = {
    kind: "page", mode: "intelligent", sort: "relevance", ranking_version: "ui2-feed-v1",
    as_of: "2026-09-22T10:00:00Z", applied_filters: [], items: [], total: 0,
    next_cursor: null,
    operational: {total_duration_ms: 9000, coverage: {attributed_ms: 8000,
      unattributed_ms: 1000, coverage_pct: 88.888, overlapping_ms: 0}, stages: [{
      name: "planner", outcome: "completed", duration_ms: 8000, provider_calls: [{
        name: "planner.luna", outcome: "failed", duration_ms: 3000, model: "gpt-5.6-luna",
        reasoning_effort: "low", validation_stage: "SELECTION", validation_code: "EMPTY_QUERY",
        ordinal: 1, input_sizes: {fixed_instructions_bytes: 100}, provider_calls: [],
      }, {
        name: "planner.sol_fallback", outcome: "completed", duration_ms: 5000,
        model: "gpt-5.6-sol", reasoning_effort: "low", ordinal: 2, provider_calls: [],
      }],
    }]},
  };
  const result = validateNotesResponse(page);
  assert.equal(result.operational.stages[0].provider_calls.length, 2);
  assert.equal(result.operational.stages[0].provider_calls[0].validation_code, "EMPTY_QUERY");
  assert.equal(result.operational.stages[0].provider_calls[1].ordinal, 2);
});

test("intelligent Notes measures only its browser product transport wall", async () => {
  const moments = [100, 135];
  const value = {
    kind: "page", mode: "intelligent", sort: "relevance", ranking_version: "ui2-feed-v1",
    as_of: "2026-09-22T10:00:00Z", applied_filters: [], items: [], total: 0,
    next_cursor: null, operational: {total_duration_ms: 10, stages: []},
  };
  const result = await requestNotes({operation: "intelligent", payload: {query: "Marta"},
    fetchImpl: async () => response({payload: value}), monotonicImpl: () => moments.shift()});
  assert.equal(result.operational.browser_product_duration_ms, 35);
});

test("invalid Notes telemetry is discarded while valid page and detail data survive", () => {
  const page = validateNotesResponse({...notePage(), operational: {total_duration_ms: "bad", stages: []}});
  assert.equal(page.items[0].name, "Marta");
  assert.equal(page.operational, undefined);
  const detail = validateNotesResponse({kind: "detail", note: noteSummary(), body: "Marta",
    body_blocks: [{kind: "paragraph", segments: [{text: "Marta"}]}], links: [],
    operational: {stages: "invalid"}});
  assert.equal(detail.body, "Marta");
  assert.equal(detail.operational, undefined);
  assert.throws(() => validateNotesResponse({...notePage(), items: [{...noteSummary(), id: ""}]}), NotesRequestError);
});

test("request detail retains only validated bounded operational evidence", () => {
  const result = validateProductResponse({
    request_id: "web-detail",
    status: "completed",
    kind: "acknowledgement",
    message: "Hecho.",
    request_detail: {
      request_id: "web-detail",
      operational: {
        total_duration_ms: null,
        activity: [{name: "nova_facts", outcome: "completed", summary: {fact: "Synthetic fact.", explanation: "Evidence-based reason."}}],
        stages: [{
          name: "planner",
          outcome: "completed",
          duration_ms: 12,
          estimated_cost_usd: 0.00002,
          model: "gpt-5.6-luna",
          reasoning_effort: "low",
          error_category: null,
          usage: {input_tokens: 3, output_tokens: 2},
          provider_calls: [{
            name: "provider",
            outcome: "completed",
            duration_ms: null,
            model: null,
            reasoning_effort: null,
            error_category: null,
            response_id: "resp-safe-1",
            output_text_chars: 8,
            input_sizes: {request_bytes: 247},
            provider_calls: [],
          }],
        }],
      },
      changes: {
        affected_stable_note_ids: ["note-1", 4],
        units: [{status: "updated", operation: "update", stable_note_id: "note-1"}],
      },
      estimated_cost: {status: "unavailable", pricing_basis: "2026-09-07"},
    },
  });

  assert.deepEqual(result.request_detail.changes.affected_stable_note_ids, ["note-1"]);
  assert.equal(result.request_detail.operational.stages[0].usage.output_tokens, 2);
  assert.equal(result.request_detail.operational.stages[0].estimated_cost_usd, 0.00002);
  assert.equal(result.request_detail.operational.stages[0].provider_calls[0].response_id, "resp-safe-1");
  assert.equal(result.request_detail.operational.stages[0].provider_calls[0].input_sizes.request_bytes, 247);
  assert.equal(result.request_detail.operational.activity[0].summary.explanation, "Evidence-based reason.");
  assert.equal(result.request_detail.estimated_cost.amount_usd, null);
});

test("the live request_bytes provider-call fixture is allowed through the n8n projection", async () => {
  const workflow = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  assert.match(workflow, /'structured_output_schema_bytes', 'request_bytes'/);
  assert.match(workflow, /'turn', 'feedback', 'progress', 'cancel', 'archive', 'restore', 'preferences'/);
  assert.match(workflow, /\(\(operation === 'archive' \|\| operation === 'restore'\) && \(!conversation_id/);
  assert.match(workflow, /operation === 'progress' && \(!request_id \|\| !safeId\(request_id\)\)/);
  const helperSource = workflow.match(/const detailHelpers = String\.raw`([\s\S]*?)`;\nconst productPresentation =/u)?.[1];
  assert.equal(typeof helperSource, "string");
  const {safeOperational} = new Function(`${helperSource}; return {safeOperational};`)();
  const projected = safeOperational({total_duration_ms: null, queue_wait_duration_ms: 17, stages: [{
    name: "planner.preparation", outcome: "completed", duration_ms: 4, provider_calls: [{
      name: "orfeo", outcome: "completed", duration_ms: 3, model: "model-orfeo",
      input_sizes: {request_bytes: 247}, provider_calls: [],
    }],
  }], activity: [
    {name: "orfeo", outcome: "completed", summary: {units: [{unit: 1, operation: "WRITE", fact: "Mara estudia.", instructions: ""}], explanation: "Una unidad factual observada."}},
    {name: "atlas", outcome: "completed", unit_id: "0", summary: {references: [{mention: "Mara", status: "resolved", ref: "r0", stable_id: "private-id"}]}},
    {name: "vesta_properties", outcome: "completed", summary: {properties: [{field: "birth_date", value: "1995-11-17"}]}},
  ]});
  assert.equal(projected.stages.length, 1);
  assert.equal(projected.stages[0].provider_calls[0].input_sizes.request_bytes, 247);
  assert.equal(projected.queue_wait_duration_ms, 17);
  assert.equal(projected.activity.length, 3);
  const many = safeOperational({stages: Array.from({length: 24}, () => ({name: "stage", outcome: "completed", provider_calls: []})), activity: [
    {name: "atlas", outcome: "completed", summary: {references: [{mention: "Mara", status: "resolved", name: "Mara", type: "person"}], explanation: "Evidence"}},
  ]});
  assert.equal(many.stages.length, 16);
  assert.equal(many.activity[0].summary.explanation, "Evidence");
  assert.equal(many.activity[0].summary.references[0].name, "Mara");
  assert.equal(projected.activity[0].summary.explanation, "Una unidad factual observada.");
  assert.deepEqual(projected.activity[1].summary.references[0], {mention: "Mara", status: "resolved"});
  assert.deepEqual(projected.activity[2].summary.properties[0], {property: "birth_date", value: "1995-11-17"});
});

test("n8n conversation node validates cancel IDs and projects real cancellation/control outcomes", async () => {
  const workflow = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  const validatorSource = workflow.match(/const conversationValidate = node\([\s\S]*?jsCode: `([\s\S]*?)` \}, position: \[240, 700\]/u)?.[1];
  const helperSource = workflow.match(/const detailHelpers = String\.raw`([\s\S]*?)`;\nconst productPresentation =/u)?.[1];
  const presentationSource = workflow.match(/const productPresentation = `([\s\S]*?)`;\nconst routeCode =/u)?.[1];
  const routeSource = workflow.match(/const routeCode = `([\s\S]*?)`;\n\nconst authenticatedActor/u)?.[1];
  assert.equal(typeof validatorSource, "string");
  assert.equal(typeof helperSource, "string");
  assert.equal(typeof presentationSource, "string");
  assert.equal(typeof routeSource, "string");

  const executableValidator = validatorSource
    .replace("${conversationIdentity}", 'const authenticated_actor = { stable_user_id: "synthetic-actor" };')
    .replace("${deploymentEnvironment === 'DEV' ? ', authenticated_actor' : ', external_principal'}", ", authenticated_actor")
    .replace(/\$\{deploymentEnvironment === 'DEV' && devExistingAccountWelcome \? ".*?" : ''\}/u, ", ...(operation === 'list' && welcome_language !== undefined ? { allow_existing_account_welcome: true } : {})");
  const validate = new Function("$input", executableValidator);
  const accepted = validate({first: () => ({json: {body: {operation: "cancel", conversation_id: "thread-synthetic", request_id: "web-synthetic"}}})})[0].json;
  assert.equal(accepted.operation, "cancel");
  assert.equal(accepted.conversation_id, "thread-synthetic");
  assert.equal(accepted.request_id, "web-synthetic");
  assert.equal(accepted.authenticated_actor.stable_user_id, "synthetic-actor");
  assert.equal(validate({first: () => ({json: {body: {operation: "cancel", request_id: "web-synthetic"}}})})[0].json.invalid, true);
  const restored = validate({first: () => ({json: {body: {operation: "restore", conversation_id: "thread-synthetic"}}})})[0].json;
  assert.equal(restored.operation, "restore");
  const preferences = validate({first: () => ({json: {body: {operation: "preferences", language: "fr"}}})})[0].json;
  assert.equal(preferences.language, "fr");
  assert.equal(validate({first: () => ({json: {body: {operation: "preferences", language: "de"}}})})[0].json.invalid, true);
  const archived = validate({first: () => ({json: {body: {operation: "list", include_archived: true}}})})[0].json;
  assert.equal(archived.include_archived, true);
  const feedback = validate({first: () => ({json: {body: {
    operation: "feedback", conversation_id: "thread-synthetic", request_id: "web-synthetic",
    feedback_report: "Synthetic edit", unit_id: "support-unit",
  }}})})[0].json;
  assert.equal(feedback.operation, "feedback");
  assert.equal(feedback.feedback_report, "Synthetic edit");
  assert.equal(feedback.unit_id, "support-unit");
  const welcome = validate({first: () => ({json: {body: {operation: "list", welcome_language: "en"}}})})[0].json;
  assert.equal(welcome.allow_existing_account_welcome, true);
  const browserCannotEnableWelcome = validate({first: () => ({json: {body: {
    operation: "list", welcome_language: "en", allow_existing_account_welcome: false,
  }}})})[0].json;
  assert.equal(browserCannotEnableWelcome.allow_existing_account_welcome, true);

  const executablePresentation = presentationSource.replace("${detailHelpers}", helperSource);
  const projectBodyStart = workflow.indexOf("const value = $input.first().json; const payload = value.body || value;");
  const projectBodyEnd = workflow.indexOf("return [{ json: payload }];", projectBodyStart);
  const conversationTail = projectBodyStart >= 0 && projectBodyEnd >= 0
    ? workflow.slice(projectBodyStart, projectBodyEnd + "return [{ json: payload }];".length)
    : undefined;
  assert.equal(typeof conversationTail, "string");
  const conversationProject = new Function("$input", `${executablePresentation}\n${conversationTail}`);
  const projected = conversationProject({first: () => ({json: {turns: [{request_id: "web-synthetic", role: "user", text: "synthetic original", delivery_result: {
    request_id: "web-synthetic", status: "cancelled", product_outcome: "CANCELLED", product_reason: "CANCELLED_NO_EFFECTS",
    message: "Request cancelled before any effects were made.", affected_stable_note_ids: [], actions: [],
  }}]}})})[0].json;
  assert.equal(projected.turns[0].saved_result.kind, "cancelled");
  assert.equal(projected.turns[0].saved_result.product_reason, "CANCELLED_NO_EFFECTS");

  const routeCode = routeSource.replace("${productPresentation}", executablePresentation);
  const route = new Function("$input", "$", routeCode);
  for (const [status, reason, expected] of [
    ["cancelled", "CANCELLED_NO_EFFECTS", "cancelled"],
    ["partial", "CANCELLED_WITH_EFFECTS", "partial"],
  ]) {
    const response = route(
      {first: () => ({json: {request_id: "web-synthetic", status, product_outcome: "CANCELLED", product_reason: reason,
        message: "Synthetic cancellation", affected_stable_note_ids: []}})},
      () => ({item: {json: {body: {request: "original synthetic text", request_id: "web-synthetic"}}}}),
    )[0].json;
    assert.equal(response.status, expected);
    assert.equal(response.product_reason, reason);
    assert.equal(response.kind, "cancelled");
  }
});

test("final thread mode survives n8n live and saved-result projections and browser validation", async () => {
  const workflow = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  const helperSource = workflow.match(/const detailHelpers = String\.raw`([\s\S]*?)`;\nconst productPresentation =/u)[1];
  const presentationSource = workflow.match(/const productPresentation = `([\s\S]*?)`;\nconst routeCode =/u)[1];
  const executablePresentation = presentationSource.replace("${detailHelpers}", helperSource);
  const present = new Function(`${executablePresentation}; return presentProduct;`)();
  const directSource = workflow.match(/name: 'Return product response', parameters: \{[^\n]*?jsCode: ("[^"\n]*")/u)[1];
  const direct = new Function("$input", "$", JSON.parse(directSource));
  const projectStart = workflow.indexOf("const value = $input.first().json; const payload = value.body || value;");
  const projectEnd = workflow.indexOf("return [{ json: payload }];", projectStart) + "return [{ json: payload }];".length;
  const conversationProject = new Function("$input", `${executablePresentation}\n${workflow.slice(projectStart, projectEnd)}`);
  for (const mode of ["READ", "WRITE", "mixed", "unknown", "invalid", undefined]) {
    const raw = {request_id: "web-mode", status: "completed", product_outcome: "ANSWER", message: "Synthetic result", thread_mode: mode,
      actions: [{retrieval: {items: [{id: "n", type: "person", path: "n.md", content: "synthetic", primary_name: "N"}]}}]};
    const projected = present(raw, "synthetic", raw.request_id)[0].json;
    const live = direct({first: () => ({json: {}})}, () => ({item: {json: projected}}))[0].json;
    const saved = conversationProject({first: () => ({json: {turns: [{request_id: raw.request_id, role: "user", text: "synthetic", delivery_result: raw}]}})})[0].json.turns[0].saved_result;
    const expected = ["READ", "WRITE", "mixed", "unknown"].includes(mode) ? mode : undefined;
    assert.equal(validateProductResponse(live).thread_mode, expected);
    assert.equal(validateProductResponse(saved).thread_mode, expected);
  }
});

test("n8n keeps an explicit speaker through live delivery, transcript persistence, and recovery", async () => {
  const workflow = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  const helperSource = workflow.match(/const detailHelpers = String\.raw`([\s\S]*?)`;\nconst productPresentation =/u)[1];
  const presentationSource = workflow.match(/const productPresentation = `([\s\S]*?)`;\nconst routeCode =/u)[1];
  const routeSource = workflow.match(/const routeCode = `([\s\S]*?)`;\n\nconst authenticatedActor/u)[1];
  const directSource = workflow.match(/name: 'Return product response', parameters: \{[^\n]*?jsCode: ("[^"\n]*")/u)[1];
  const executablePresentation = presentationSource.replace("${detailHelpers}", helperSource);
  const route = new Function("$input", "$", routeSource.replace("${productPresentation}", executablePresentation));
  const direct = new Function("$input", "$", JSON.parse(directSource));
  const raw = {
    request_id: "web-apolo",
    status: "completed",
    product_outcome: "ANSWER",
    message: "Respuesta escrita por Apolo.",
    speaker_id: "apolo",
    actions: [{retrieval: {items: [{id: "note-1", type: "document", path: "note.md", content: "synthetic", primary_name: "Nota"}]}}],
  };
  const route$ = () => ({item: {json: {body: {request: "Pregunta sintética", request_id: "web-apolo"}}}});
  const liveResult = route({first: () => ({json: raw})}, route$)[0].json;
  assert.equal(liveResult.speaker_id, "apolo");
  assert.equal(direct({first: () => ({json: liveResult})}, route$)[0].json.speaker_id, "apolo");

  const projectStart = workflow.indexOf("const value = $input.first().json; const payload = value.body || value;");
  const projectEnd = workflow.indexOf("return [{ json: payload }];", projectStart) + "return [{ json: payload }];".length;
  const conversationProject = new Function("$input", `${executablePresentation}\n${workflow.slice(projectStart, projectEnd)}`);
  const saved = conversationProject({first: () => ({json: {turns: [{request_id: raw.request_id, role: "user", text: "Pregunta sintética", delivery_result: raw}]}})})[0].json.turns[0].saved_result;
  assert.equal(saved.speaker_id, "apolo");
  assert.match(workflow, /speaker_id: \$\('Route bounded product result'\)\.item\.json\.speaker_id/u);
});

test("n8n Notes transport admits and forwards revision-bound metadata edits", async () => {
  const workflow = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  assert.match(workflow, /reference_atlas_search: new Set\(\['operation', 'note_id', 'mention', 'query', 'fact'\]\)/);
  assert.match(workflow, /operation !== 'reference_atlas_search' \|\| \(note_id && note_id\.length <= 128 && mention\.length <= 1024 && query\.length <= 2048 && fact\.length <= 4096\)/);
  assert.match(workflow, /operation === 'reference_atlas_search'\) Object\.assign\(forwarded, \{ note_id, mention, query, fact \}\)/);
  assert.match(workflow, /edit_metadata: new Set\(\['operation', 'note_id', 'changes', 'expected_revision', 'expected_source_hash', 'request_id'\]\)/);
  assert.match(workflow, /const changes = body\.changes && typeof body\.changes === 'object' && !Array\.isArray\(body\.changes\)/);
  assert.match(workflow, /const mutation = \['delete_fact', 'delete_note', 'edit_metadata', 'update_fact_reference', 'anchor_fact_span', 'create_note_for_reference', 'undo_create_note_for_reference'\]\.includes\(operation\)/);
  assert.match(workflow, /operation !== 'edit_metadata' \|\| \(changes && Object\.keys\(changes\)\.length > 0 && Object\.keys\(changes\)\.length <= 16\)/);
  assert.match(workflow, /operation === 'edit_metadata' \? \{ changes \} : \{\}/);
});

test("clarification route keeps the runtime message and separates resumable choices from a new request", async () => {
  const workflow = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  const helperSource = workflow.match(/const detailHelpers = String\.raw`([\s\S]*?)`;\nconst productPresentation =/u)?.[1];
  const routeSource = workflow.match(/const routeCode = `([\s\S]*?)`;\n\nconst authenticatedActor/u)?.[1];
  assert.equal(typeof helperSource, "string");
  assert.equal(typeof routeSource, "string");
  const presentationSource = workflow.match(/const productPresentation = `([\s\S]*?)`;\nconst routeCode =/u)?.[1];
  const executable = routeSource.replace("${productPresentation}", presentationSource.replace("${detailHelpers}", helperSource));
  const route = new Function("$input", "$", executable);
  const request = {request: "original", request_id: "web-clarification"};
  const result = route(
    {first: () => ({json: {request_id: "web-clarification", product_outcome: "CLARIFY", message: "No se pudo confirmar la referencia.", speaker_id: "apolo", clarification: {options: [], pending_record_id: "private-pending-id"}}})},
    (name) => ({item: {json: {body: request}}}),
  )[0].json;
  assert.equal(result.message, "No se pudo confirmar la referencia.");
  assert.equal(result.speaker_id, "apolo");
  assert.deepEqual(result.clarification.options, []);
  assert.equal(result.clarification.continuation, "new_request");
  assert.equal(Object.hasOwn(result.clarification, "pending_record_id"), false);
  assert.match(workflow, /Persist assistant turn before delivery/);
  assert.match(workflow, /\/conversation\/turn/);
  assert.match(workflow, /add\(persistAssistant\.onError\(direct\)\)/);
});

test("transport sends only request and request_id through same-origin JSON", async () => {
  const submission = {request: "Hola", requestId: "web-test"};
  let captured;
  const fetchImpl = async (endpoint, options) => {
    captured = {endpoint, options};
    return response({
      payload: {
        request_id: "web-test",
        status: "completed",
        kind: "acknowledgement",
        message: "Hecho.",
      },
    });
  };

  const result = await requestProductResult({
    endpoint: "/api/request",
    submission,
    fetchImpl,
  });

  assert.equal(captured.endpoint, "/api/request");
  assert.equal(captured.options.method, "POST");
  assert.equal(captured.options.credentials, "same-origin");
  assert.deepEqual(JSON.parse(captured.options.body), {
    request: "Hola",
    request_id: "web-test",
  });
  assert.equal(result.kind, "acknowledgement");
});

test("main-conversation transport remains correlated before history reload completes", async () => {
  const submission = createSubmission("Hola", fakeCrypto, "main");
  let captured;
  const fetchImpl = async (_endpoint, options) => {
    captured = options;
    return response({
      payload: {
        request_id: submission.requestId,
        status: "completed",
        kind: "acknowledgement",
        message: "Hecho.",
      },
    });
  };

  await requestProductResult({endpoint: "/api/request", submission, fetchImpl});

  assert.equal(JSON.parse(captured.body).conversation_id, "main");
});

test("network failure is retryable so caller can reuse the same submission id", async () => {
  const submission = {request: "Hola", requestId: "web-retry"};
  const fetchImpl = async () => {
    throw new Error("offline");
  };

  await assert.rejects(
    requestProductResult({endpoint: "/api/request", submission, fetchImpl}),
    (error) => error instanceof ProductRequestError && error.retryable === true,
  );
  assert.equal(submission.requestId, "web-retry");
});

test("transport timeout aborts the same delivery and leaves it retryable", async () => {
  const submission = {request: "Hola", requestId: "web-timeout"};
  let timeoutCallback;
  let aborted = false;
  class FakeAbortController {
    constructor() {
      this.signal = {};
    }
    abort() {
      aborted = true;
    }
  }
  const fetchImpl = async (_endpoint, options) => {
    timeoutCallback();
    assert.equal(options.signal instanceof Object, true);
    throw new Error("aborted");
  };

  await assert.rejects(
    requestProductResult({
      endpoint: "/api/request",
      submission,
      fetchImpl,
      AbortControllerImpl: FakeAbortController,
      setTimeoutImpl: (callback, delay) => {
        assert.equal(delay, PRODUCT_REQUEST_TIMEOUT_MS);
        timeoutCallback = callback;
        return "timer";
      },
      clearTimeoutImpl: (timer) => assert.equal(timer, "timer"),
    }),
    (error) => error instanceof ProductRequestError && error.retryable === true,
  );
  assert.equal(aborted, true);
  assert.equal(submission.requestId, "web-timeout");
});

test("client fails closed if server returns a different request id", async () => {
  const submission = {request: "Hola", requestId: "web-original"};
  const fetchImpl = async () => response({
    payload: {
      request_id: "web-other",
      status: "completed",
      kind: "answer",
      message: "Respuesta",
    },
  });

  await assert.rejects(
    requestProductResult({endpoint: "/api/request", submission, fetchImpl}),
    (error) => error instanceof ProductRequestError && error.retryable === false,
  );
});

function noteSummary(id = "marta") {
  return {
    id,
    name: "Marta",
    type: "person",
    tags: ["trabajo"],
    created_at: "2026-09-01T10:00:00Z",
    updated_at: "2026-09-02T10:00:00Z",
    properties: {company: "Thales"},
  };
}

function notePage({mode = "feed", unavailable_ids = [], snapshot_offset = undefined} = {}) {
  return {
    kind: "page",
    mode,
    sort: "relevance",
    ranking_version: "ui2-feed-v1",
    as_of: "2026-09-03T10:00:00Z",
    applied_filters: [{field: "type", op: "eq", value: "person"}],
    items: [noteSummary()],
    total: 1,
    next_cursor: null,
    ...(unavailable_ids.length ? {unavailable_ids} : {}),
    ...(snapshot_offset === undefined ? {} : {snapshot_offset}),
  };
}

test("Notes transport sends only the allowed same-origin operation envelope", async () => {
  let captured;
  const result = await requestNotes({
    operation: "capabilities",
    fetchImpl: async (endpoint, options) => {
      captured = {endpoint, options};
      return response({payload: {
        kind: "capabilities",
        types: [{id: "person", name: "Persona"}],
        fields: [
          {id: "tags", value_type: "array[string]", operators: ["contains"], applies_to: []},
          {id: "updated_at", value_type: "string", operators: ["gte", "lte"], applies_to: [], format: "date-time"},
        ],
      }});
    },
  });

  assert.equal(captured.endpoint, "/api/notes");
  assert.equal(captured.options.credentials, "same-origin");
  assert.equal(captured.options.cache, "no-store");
  assert.deepEqual(JSON.parse(captured.options.body), {operation: "capabilities"});
  assert.equal(result.types[0].id, "person");
  assert.equal(result.fields[1].format, "date-time");
  await assert.rejects(requestNotes({operation: "unsupported"}), NotesRequestError);
});

test("Forge transport persists an actor-scoped draft revision through Notes", async () => {
  let captured;
  const document = {schema_version: 3, metadata_fields: [], types: []};
  const result = await requestNotes({
    operation: "forge_update",
    payload: {draft_id: "synthetic-draft", expected_revision: 4, document, entry: {role: "user", text: "Manual edit"}},
    fetchImpl: async (endpoint, options) => {
      captured = {endpoint, options};
      return response({payload: {
        kind: "forge_update", draft_id: "synthetic-draft", revision: 5, document,
        workspace: "fixture", actor: "synthetic-reviewer", scope: {kind: "edit_type", type_id: "person"},
        base_revision: "schema-r1", approved_revision: null, approved_by: null, history: [],
      }});
    },
  });
  assert.equal(captured.endpoint, "/api/notes");
  assert.equal(captured.options.credentials, "same-origin");
  assert.deepEqual(JSON.parse(captured.options.body), {
    operation: "forge_update", draft_id: "synthetic-draft", expected_revision: 4,
    document, entry: {role: "user", text: "Manual edit"},
  });
  assert.equal(result.revision, 5);
});

test("Forge transport keeps a useful turn when its diagnostic explanation is absent", async () => {
  const draft = {draft_id: "synthetic-draft", revision: 5, document: {types: []}};
  const result = await requestNotes({
    operation: "forge_turn",
    fetchImpl: async () => response({payload: {
      kind: "forge_turn", assistant_text: "La propuesta está disponible.", draft,
    }}),
  });
  assert.equal(result.assistant_text, "La propuesta está disponible.");
  assert.equal(result.draft.revision, 5);
  assert.equal(Object.hasOwn(result, "explanation"), false);
});

test("Forge grouped localization save uses the same durable draft contract", async () => {
  const draft = {draft_id: "synthetic-draft", revision: 6, document: {types: []}};
  let captured;
  const result = await requestNotes({
    operation: "forge_translate",
    payload: {draft_id: "synthetic-draft", expected_revision: 5, language: "fr"},
    fetchImpl: async (_endpoint, options) => {
      captured = JSON.parse(options.body);
      return response({payload: {kind: "forge_translate", draft}});
    },
  });
  assert.deepEqual(captured, {operation: "forge_translate", draft_id: "synthetic-draft", expected_revision: 5, language: "fr"});
  assert.equal(result.draft.revision, 6);
});

test("explicit intelligent Notes transport preserves visible user filters", async () => {
  let captured;
  await requestNotes({
    operation: "intelligent",
    payload: {query: "personas relacionadas con Toulouse", filters: [{field: "type", op: "eq", value: "person"}]},
    fetchImpl: async (_endpoint, options) => {
      captured = JSON.parse(options.body);
      return response({payload: notePage({mode: "intelligent"})});
    },
  });
  assert.deepEqual(captured, {
    operation: "intelligent",
    query: "personas relacionadas con Toulouse",
    filters: [{field: "type", op: "eq", value: "person"}],
  });
});

test("Notes browser validation accepts typed pages, detail, and explicit backlinks", () => {
  assert.equal(validateNotesResponse(notePage()).items[0].name, "Marta");
  assert.deepEqual(validateNotesResponse({
    kind: "detail",
    note: noteSummary(),
    body: "Marta trabaja en Thales.",
    body_blocks: [{kind: "paragraph", segments: [
      {text: "Marta trabaja en "},
      {text: "Thales", source_text: "Thales Histórico", target_id: "thales", target_type: "project"},
      {text: "."},
    ]}],
    links: [{target_id: "project", target_name: "Proyecto", target_type: "project", label: "Proyecto", occurrences: 1}],
  }).body_blocks[0].segments[1], {text: "Thales", source_text: "Thales Histórico", target_id: "thales", target_type: "project"});
  const backlinks = validateNotesResponse({
    kind: "backlinks",
    target_id: "marta",
    total: 1,
    next_cursor: null,
    items: [{source: noteSummary("alice"), occurrences: 2, snippets_truncated: false, snippets: [{
      recorded_date: "2026-12-07",
      heading: [{text: "21/09/2026"}],
      block: {kind: "list_item", segments: [
        {text: "Con "}, {text: "Marta", target_id: "marta", target_type: "person"},
      ]},
    }]}],
  });
  assert.equal(backlinks.items[0].occurrences, 2);
  assert.equal(backlinks.items[0].snippets[0].recorded_date, "2026-12-07");
});

test("Notes browser validation accepts only bounded direct-mutation metadata", () => {
  const detail = validateNotesResponse({
    kind: "detail",
    note: noteSummary(),
    body: "Marta trabaja en Thales.",
    body_blocks: [{kind: "paragraph", segments: [{text: "Marta trabaja en Thales."}]}],
    links: [],
    mutation: {
      revision: 3,
      source_hash: "a".repeat(64),
    },
  });
  assert.equal(detail.mutation.revision, 3);
  assert.deepEqual(validateNotesResponse({
    kind: "mutation", operation: "fact_deleted", note_id: "marta", history: {status: "COMMITTED"},
  }).history.status, "COMMITTED");
  assert.throws(() => validateNotesResponse({
    kind: "detail", note: noteSummary(), body: "", body_blocks: [], links: [],
    mutation: {revision: 3, source_hash: "wrong"},
  }), NotesRequestError);
});

test("Notes detail validates a visible atomic locator without exposing canonical fact text", () => {
  const detail = validateNotesResponse({
    kind: "detail", note: noteSummary(), body: "Axel y Denis", links: [],
    body_blocks: [{kind: "list_item", deletable: true, fact_locator: "request-1:0", segments: [
      {text: "Axel", target_id: "axel", target_type: "person"}, {text: " y "},
      {text: "Denis", target_id: "denis", target_type: "person"},
    ]}],
    mutation: {revision: 3, source_hash: "a".repeat(64)},
  });
  assert.equal(detail.body_blocks[0].fact_locator, "request-1:0");
  assert.equal(detail.body_blocks[0].segments[0].text, "Axel");
  assert.throws(() => validateNotesResponse({
    ...detail, body_blocks: [{kind: "paragraph", deletable: true, fact_locator: "request-1:0", segments: [{text: "unsafe"}]}],
  }), NotesRequestError);
});

test("product transport accepts the closed v2 affected-note snapshot but rejects hybrids", () => {
  const base = {request_id: "web-affected", status: "completed", kind: "acknowledgement", message: "Guardado."};
  const payload = {...base, note_result_snapshot: {
    version: 2, kind: "affected_notes", executed_at: "2026-09-21T10:00:00Z",
    note_ids: ["first", "second"], total: 2, truncated: false,
  }};
  assert.deepEqual(validateProductResponse(payload).note_result_snapshot.note_ids, ["first", "second"]);
  assert.throws(() => validateProductResponse({...base, note_result_snapshot: {
    version: 2, kind: "affected_notes", executed_at: "2026-09-21T10:00:00Z",
    note_ids: ["first"], total: 1, truncated: false, query: "not allowed",
  }}), ProductRequestError);
  assert.throws(() => validateProductResponse({...base, note_result_snapshot: {
    version: 2, kind: "affected_notes", executed_at: "2026-09-21T10:00:00Z",
    note_ids: [], total: 0, truncated: false,
  }}), ProductRequestError);
});

test("product transport accepts per-note effects while keeping their facts attached to the note ID", () => {
  const response = validateProductResponse({
    request_id: "web-note-effects", status: "completed", kind: "acknowledgement", message: "Guardado.",
    note_result_snapshot: {
      version: 3, kind: "affected_notes", executed_at: "2026-09-21T10:00:00Z",
      note_ids: ["ana"], total: 1, truncated: false,
      notes: [{note_id: "ana", name: "Ana", type: "person", identity_role: "self", facts: ["Ana vive en Lisboa."], fact_occurrences: [{locator: "request-1:0", text: "Ana vive en Lisboa."}]}],
    },
  });
  assert.equal(response.note_result_snapshot.notes[0].note_id, "ana");
  assert.deepEqual(response.note_result_snapshot.notes[0].facts, ["Ana vive en Lisboa."]);
  assert.deepEqual(response.note_result_snapshot.notes[0].fact_occurrences, [{locator: "request-1:0", text: "Ana vive en Lisboa."}]);
  assert.equal(response.note_result_snapshot.notes[0].identity_role, "self");
  assert.throws(() => validateProductResponse({
    request_id: "web-note-effects", status: "completed", kind: "acknowledgement", message: "Guardado.",
    note_result_snapshot: {
      version: 3, kind: "affected_notes", executed_at: "2026-09-21T10:00:00Z",
      note_ids: ["ana"], total: 1, truncated: false,
      notes: [{note_id: "another-note", name: "Ana", type: "person", facts: ["Ana vive en Lisboa."]}],
    },
  }), ProductRequestError);
});

test("Notes detail accepts an empty canonical body but rejects unsafe presentation blocks", () => {
  const detail = validateNotesResponse({
    kind: "detail",
    note: noteSummary("empty"),
    body: "",
    body_blocks: [],
    links: [],
  });
  assert.equal(detail.body, "");
  assert.deepEqual(detail.body_blocks, []);
  assert.throws(() => validateNotesResponse({
    kind: "detail",
    note: noteSummary(),
    body: "",
    body_blocks: [{kind: "paragraph", segments: [{text: "Ada", target_id: "ada"}]}],
    links: [],
  }), NotesRequestError);
});

test("Notes transport retains read-only SELF and structural-title presentation fields", () => {
  const detail = validateNotesResponse({
    kind: "detail",
    note: {...noteSummary(), identity_role: "self"},
    body: "Familia",
    body_blocks: [
      {kind: "heading", structural_title: true, segments: [{text: "Odyssey DEV Synthetic User"}]},
      {kind: "heading", segments: [{text: "Familia"}, {text: "Usuario", target_id: "self", target_type: "person", identity_role: "self"}]},
    ],
    links: [],
  });
  assert.equal(detail.note.identity_role, "self");
  assert.equal(detail.body_blocks[0].structural_title, true);
  assert.equal(detail.body_blocks[1].segments[1].identity_role, "self");
});

test("Notes detail retains whitespace between Core-resolved inline links", () => {
  const detail = validateNotesResponse({
    kind: "detail",
    note: noteSummary(),
    body: "Ada y Bruno",
    body_blocks: [{kind: "paragraph", segments: [
      {text: "Ada", target_id: "ada", target_type: "person"},
      {text: " y "},
      {text: "Bruno", target_id: "bruno", target_type: "person"},
    ]}],
    links: [],
  });
  assert.equal(detail.body_blocks[0].segments[1].text, " y ");
});

test("historical Notes pages reject malformed unavailable-slot metadata", () => {
  const valid = notePage({mode: "snapshot", unavailable_ids: ["deleted-note"], snapshot_offset: 0});
  assert.deepEqual(validateNotesResponse(valid).unavailable_ids, ["deleted-note"]);
  assert.throws(
    () => validateNotesResponse(notePage({mode: "feed", unavailable_ids: ["deleted-note"]})),
    NotesRequestError,
  );
  assert.throws(
    () => validateNotesResponse({...valid, snapshot_offset: -1}),
    NotesRequestError,
  );
  assert.throws(
    () => validateNotesResponse({...valid, items: [{...noteSummary(), id: ""}]}),
    NotesRequestError,
  );
});

test("Notes transport fails closed for a stale cursor, malformed JSON, and network failure", async () => {
  await assert.rejects(
    requestNotes({
      operation: "query",
      fetchImpl: async () => response({ok: false, payload: {error: "STALE_CURSOR"}}),
    }),
    (error) => error instanceof NotesRequestError && error.code === "STALE_CURSOR",
  );
  await assert.rejects(
    requestNotes({operation: "query", fetchImpl: async () => { throw new Error("offline"); }}),
    NotesRequestError,
  );
  await assert.rejects(
    requestNotes({operation: "query", fetchImpl: async () => ({ok: true, async json() { throw new Error("bad json"); }}),
    }),
    NotesRequestError,
  );
});

test("Notes capability transport preserves canonical definitions and optional display summaries", () => {
  const property = {id: "description", name: "Physical appearance", value_type: "string", description: "Full canonical definition.", short_description: "Appearance.", presentation: {}, format: null, enum: []};
  const type = {id: "person", name: "Person", description: "Full type.", short_description: "Brief type.", presentation: {}, properties: [property]};
  assert.deepEqual(validateNotesResponse({kind: "capabilities", types: [type], fields: []}).types, [type]);
});


test("Forge transport preserves errors returned by the n8n JSON response envelope", async () => {
  for (const [status, error] of [[200, "draft unavailable"], [409, "draft unavailable"], [200, "invalid notes request"]]) {
    await assert.rejects(requestNotes({operation:"forge_load", payload:{scope:{kind:"edit_type",type_id:"person"}},
      fetchImpl:async()=>response({ok:status===200,status,payload:{error}})}),
      caught=>caught instanceof NotesRequestError && caught.code===error);
  }
});

test("Notes workflow returns bounded errors on the HTTP error output, including missing Forge drafts", async () => {
  const source = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  assert.ok(source.includes(".add(notesCall.onError(notesInvalidRespond))"));
  const definition = source.split("const notesInvalidRespond = ")[1].split("\n")[0];
  const expression = definition.match(/responseBody: expr\("\{\{ (.*?) \}\}"\)/u)[1];
  const project = new Function("$json", `return (${expression})`);
  for (const error of ["draft unavailable", "STALE_CURSOR", "STALE_NOTE", "FACT_UNAVAILABLE", "NOTE_UNAVAILABLE"]) {
    assert.deepEqual(project({error, operation:"forge_load", authenticated_actor:{stable_user_id:"synthetic"}}), {error});
  }
  assert.deepEqual(project({invalid:true,error:"invalid notes request"}), {error:"invalid notes request"});
  assert.deepEqual(project({error:{message:"internal details"},scope:{kind:"edit_type"}}), {error:"runtime failure"});
});

test("the actual Notes workflow forwards all Forge envelopes with transport-owned identity", async () => {
  const source = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  const identity = source.split("const conversationIdentity = ")[1].split(";\nconst conversationValidate")[0];
  const template = source.split("const notesValidate = ")[1].split("jsCode: ")[1].split(" }, position: [240, 1000]")[0];
  const render = new Function("conversationIdentity", "deploymentEnvironment", `return ${template}`);
  const identityFor = new Function("deploymentEnvironment", "devStableUserId", `return ${identity}`);
  const draft_id="forge-synthetic", expected_revision=1, scope={kind:"edit_property",type_id:"person",property_id:"birth_date"};
  const operations = [
    {operation:"forge_begin",draft_id,scope}, {operation:"forge_load",scope}, {operation:"forge_load",draft_id},
    {operation:"forge_update",draft_id,expected_revision,document:{types:[]},entry:{role:"user",text:"Synthetic edit"}},
    {operation:"forge_approve",draft_id,expected_revision},{operation:"forge_publish",draft_id,expected_revision},
    {operation:"forge_turn",draft_id,expected_revision,message:"Synthetic prompt",language:"es"},
    {operation:"forge_translate",draft_id,expected_revision,language:"es",target:{kind:"property",type_id:"person",property_id:"birth_date"}},
  ];
  for(const env of ["DEV", "PROD"]) {
    const run = new Function("$input", render(identityFor(env,"synthetic-user"),env));
    const assertion = [Buffer.from('{}').toString('base64url'),Buffer.from(JSON.stringify({iss:"synthetic-issuer",sub:"synthetic-subject"})).toString('base64url'),"test"].join(".");
    const headers={"cf-access-jwt-assertion":assertion};
    const invoke=(body,h=headers)=>run({first:()=>({json:{body,headers:h}})})[0].json;
    const actor=env==="DEV"?{authenticated_actor:{stable_user_id:"synthetic-user"}}:{external_principal:{issuer:"synthetic-issuer",subject:"synthetic-subject"}};
    for (const body of operations) {
      assert.deepEqual(invoke(body),{...body,...actor});
      assert.equal(invoke({...body,authenticated_actor:{stable_user_id:"forged"}}).invalid,true);
      assert.equal(invoke({...body,external_principal:{issuer:"forged",subject:"forged"}}).invalid,true);
    }
    assert.deepEqual(invoke({operation:"capabilities"}),{operation:"capabilities",...actor});
    assert.equal(invoke({operation:"forge_unknown"}).invalid,true);
    const batch={operation:"query_batch",queries:[{mode:"feed",query:"",filters:[{field:"type",op:"eq",value:"person"}],sort:"relevance",page_size:6},{filters:[]}]};
    assert.deepEqual(invoke(batch),{operation:"query_batch",queries:[batch.queries[0],{query:"",filters:[]}],...actor});
    for (const queries of [[], Array(33).fill({}), [{cursor:"next"}], [{page_size:41}], [{filters:Array(17).fill({})}], [{query:"x".repeat(4097)}], ["feed"]]) {
      assert.equal(invoke({operation:"query_batch",queries}).invalid,true);
    }
    assert.equal(invoke({...batch,authenticated_actor:{stable_user_id:"forged"}}).invalid,true);
    if(env==="PROD") assert.equal(invoke(operations[0],{}).invalid,true);
  }
});

test("n8n presents a completed guide response as an answer and preserves its report on recovery", async () => {
  const workflow = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  const helperSource = workflow.match(/const detailHelpers = String\.raw`([\s\S]*?)`;\nconst productPresentation =/u)[1];
  const presentationSource = workflow.match(/const productPresentation = `([\s\S]*?)`;\nconst routeCode =/u)[1];
  const routeSource = workflow.match(/const routeCode = `([\s\S]*?)`;\n\nconst authenticatedActor/u)[1];
  const executable = presentationSource.replace("${detailHelpers}", helperSource);
  const route = new Function("$input", "$", routeSource.replace("${productPresentation}", executable));
  const raw = {request_id: "web-guide", status: "completed", product_outcome: "ANSWER", message: "Guide answer",
    speaker_id: "athena_guide", feedback_report: "Bug draft", actions: [{kind: "guide", status: "completed"}],
    presentations: [{unit_id: "support-unit", text: "Guide answer", speaker_id: "athena_guide", feedback_report: "Bug draft", feedback_report_original: "Bug draft"}]};
  const route$ = () => ({item: {json: {body: {request: "Help", request_id: "web-guide"}}}});
  const live = route({first: () => ({json: raw})}, route$)[0].json;
  assert.equal(live.kind, "answer");
  assert.equal(live.speaker_id, "athena_guide");
  assert.equal(live.feedback_report, "Bug draft");
  assert.deepEqual(live.presentations, raw.presentations);
  const start = workflow.indexOf("const value = $input.first().json; const payload = value.body || value;");
  const end = workflow.indexOf("return [{ json: payload }];", start) + "return [{ json: payload }];".length;
  const project = new Function("$input", executable + "\n" + workflow.slice(start, end));
  const saved = project({first: () => ({json: {turns: [{request_id: raw.request_id, role: "user", text: "Help", delivery_result: raw}]}})})[0].json.turns[0].saved_result;
  assert.equal(saved.kind, "answer");
  assert.equal(saved.speaker_id, "athena_guide");
  assert.equal(saved.feedback_report, "Bug draft");
  assert.deepEqual(saved.presentations, raw.presentations);
});

test("completed Atlas aggregate answer remains an answer without individual note IDs", async () => {
  const workflow = await readFile(new URL("../workflows/odyssey-online.ts", import.meta.url), "utf8");
  const helperSource = workflow.match(/const detailHelpers = String\.raw`([\s\S]*?)`;\nconst productPresentation =/u)[1];
  const presentationSource = workflow.match(/const productPresentation = `([\s\S]*?)`;\nconst routeCode =/u)[1];
  const executable = presentationSource.replace("${detailHelpers}", helperSource);
  const present = new Function(executable + "; return presentProduct;")();
  const raw = {request_id:"web-aggregate", status:"completed", product_outcome:"ANSWER", message:"9 notes", thread_mode:"READ", speaker_id:"atlas",
    actions:[{kind:"retrieve",status:"completed",units:[],retrieval:{items:[],related_items:[]},apolo:{status:"resolved",source:"atlas",note_ids:[],answer:"9 notes"}}]};
  assert.equal(present(raw,"Count notes",raw.request_id)[0].json.kind,"answer");
  const start = workflow.indexOf("const value = $input.first().json; const payload = value.body || value;");
  const end = workflow.indexOf("return [{ json: payload }];",start) + "return [{ json: payload }];".length;
  const project = new Function("$input",executable+"\n"+workflow.slice(start,end));
  const saved = project({first:()=>({json:{turns:[{request_id:raw.request_id,role:"user",text:"Count notes",delivery_result:raw}]}})})[0].json.turns[0].saved_result;
  assert.equal(saved.kind,"answer");
  assert.equal(saved.message,"9 notes");
  assert.equal(present({...raw,product_outcome:"CANNOT_ANSWER",product_reason:"INCOMPLETE_EVIDENCE"},"Count notes",raw.request_id)[0].json.kind,"cannot_answer");
  assert.equal(present({...raw,actions:[{kind:"retrieve",status:"completed",apolo:{status:"incomplete",answer:"No evidence"}}]},"Count notes",raw.request_id)[0].json.kind,"cannot_answer");
});

test("a batched Notes response validates every page and rejects a foreign member", () => {
  const batch = validateNotesResponse({kind: "page_batch", pages: [notePage(), notePage()]});
  assert.equal(batch.kind, "page_batch");
  assert.equal(batch.pages.length, 2);
  assert.throws(() => validateNotesResponse({kind: "page_batch", pages: [notePage(), {kind: "detail"}]}));
  assert.throws(() => validateNotesResponse({kind: "page_batch", pages: "x"}));
});

test("product transport keeps Core-confirmed property changes and rejects contradictory ones", () => {
  const snapshot = (changes) => ({
    request_id: "web-property-effects", status: "completed", kind: "acknowledgement", message: "Guardado.",
    note_result_snapshot: {
      version: 3, kind: "affected_notes", executed_at: "2026-12-18T18:00:00Z",
      note_ids: ["ana"], total: 1, truncated: false,
      notes: [{note_id: "ana", name: "Ana", type: "person", facts: [], property_changes: changes}],
    },
  });
  const changes = [
    {property: "fecha_firma", change: "added", previous: null, current: "2026-12-18"},
    {property: "estado", change: "modified", previous: "borrador", current: "firmado"},
    {property: "profesion", change: "removed", previous: "ingeniero", current: null},
  ];
  assert.deepEqual(validateProductResponse(snapshot(changes)).note_result_snapshot.notes[0].property_changes, changes);
  for (const bad of [
    {property: "estado", change: "added", previous: "borrador", current: "firmado"},
    {property: "estado", change: "modified", previous: "x", current: "x"},
    {property: "estado", change: "removed", previous: "x", current: "y"},
    {property: "estado", change: "modified", previous: "x", current: "y", extra: 1},
  ]) assert.throws(() => validateProductResponse(snapshot([bad])), ProductRequestError);
});

test("notes responses keep note reference options and property backlinks through validation", () => {
  const detail = validateNotesResponse({kind: "detail", note: {id: "t1", name: "Tarea", type: "task", properties: {project: "faro"}, tags: [], created_at: "2026-12-01T10:00:00+01:00", updated_at: "2026-12-01T10:00:00+01:00"},
    body: "", body_blocks: [], links: [], editable_properties: [
      {id: "status", value_type: "string", required: false, enum: ["pending"]},
      {id: "project", value_type: "note", required: false, enum: [], target_types: ["project"], hierarchy: false,
        reference_options: [{id: "faro", name: "Proyecto Faro", type: "project"}, {id: "gone", name: "Unavailable note", type: null, unavailable: true}]},
    ]});
  assert.deepEqual(detail.editable_properties[0], {id: "status", value_type: "string", required: false, enum: ["pending"]});
  assert.deepEqual(detail.editable_properties[1].reference_options.map((item) => item.name), ["Proyecto Faro", "Unavailable note"]);
  assert.equal(detail.editable_properties[1].reference_options[1].unavailable, true);
  const backlinks = validateNotesResponse({kind: "backlinks", target_id: "faro", total: 1, next_cursor: null, items: [
    {source: {id: "t1", name: "Tarea", type: "task", properties: {}, tags: [], created_at: "2026-12-01T10:00:00+01:00", updated_at: "2026-12-01T10:00:00+01:00"},
      occurrences: 1, snippets: [], snippets_truncated: false, property_links: ["project"]}]});
  assert.deepEqual(backlinks.items[0].property_links, ["project"]);
  assert.throws(() => validateNotesResponse({kind: "backlinks", target_id: "faro", total: 1, next_cursor: null, items: [
    {source: {id: "t1", name: "Tarea", type: "task", properties: {}, tags: [], created_at: "2026-12-01T10:00:00+01:00", updated_at: "2026-12-01T10:00:00+01:00"},
      occurrences: 1, snippets: [], snippets_truncated: false, property_links: [7]}]}));
});

test("capability filter fields keep note target types so candidates can be paged by type", () => {
  const value = validateNotesResponse({kind: "capabilities", types: [{id: "location", name: "Location"}], fields: [
    {id: "contained_in", value_type: "note", operators: ["eq"], applies_to: ["location"], target_types: ["location"]},
    {id: "related", value_type: "array[note]", operators: ["contains"], applies_to: ["location"], target_types: null},
    {id: "county", value_type: "string", operators: ["eq"], applies_to: ["location"], target_types: ["ignored"]},
  ]});
  assert.deepEqual(value.fields.map((field) => field.target_types), [["location"], null, undefined]);
  assert.throws(() => validateNotesResponse({kind: "capabilities", types: [], fields: [
    {id: "contained_in", value_type: "note", operators: ["eq"], applies_to: [], target_types: [3]}]}));
});

test("capabilities and details keep declared facets and each property's facet", () => {
  const capabilities = validateNotesResponse({kind: "capabilities", fields: [], types: [{id: "person", name: "Person", description: "A person.", properties: [
    {id: "client_since", value_type: "string", description: "Year.", facet: "client"},
    {id: "relationship_to_user", value_type: "array[string]", description: "Relation.", facet: null},
  ], facets: [{id: "client", name: "Client", description: "Buys from the user.", presentation: {names: {es: "Cliente"}}}]}]});
  const person = capabilities.types[0];
  assert.deepEqual(person.facets, [{id: "client", name: "Client", description: "Buys from the user.", presentation: {names: {es: "Cliente"}}}]);
  assert.deepEqual(person.properties.map((field) => field.facet), ["client", undefined]);
  assert.throws(() => validateNotesResponse({kind: "capabilities", fields: [], types: [{id: "person", name: "Person", description: "", properties: [], facets: [{id: "client"}]}]}));
  const detail = validateNotesResponse({kind: "detail", note: {id: "ada", name: "Ada", type: "person", tags: [], created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", properties: {facets: ["client"]}},
    body: "", body_blocks: [], links: [], editable_properties: [{id: "client_since", value_type: "string", required: false, enum: [], facet: "client"}]});
  assert.equal(detail.editable_properties[0].facet, "client");
});

// Regression (DEV 20/12): the browser dropped every property constraint, so Hades could not tell
// which properties form a hierarchy. Only hierarchy and its target types are kept.
test("regression: capabilities keep the hierarchy constraint of note properties", () => {
  const field = (id, value_type, constraints) => ({id, value_type, description: "d", constraints});
  const value = validateNotesResponse({kind: "capabilities", fields: [], types: [{id: "location", name: "Lugar", description: "d", properties: [
    field("contained_in", "note", {target_types: ["location"], hierarchy: true, other: "x"}),
    field("lives_in", "note", {target_types: ["location"]}),
    field("region", "string", {hierarchy: true}),
  ]}]});
  const [containedIn, livesIn, region] = value.types[0].properties;
  assert.deepEqual(containedIn.constraints, {hierarchy: true, target_types: ["location"]});
  assert.equal(livesIn.constraints, undefined);
  assert.equal(region.constraints, undefined, "only note-valued properties form a hierarchy");
});

test("regression: a text property derived from the hierarchy keeps Core's named level", () => {
  const derived = (id, name, matches_stored) => ({id, name, type: "location", matches_stored});
  const value = validateNotesResponse({kind: "detail", note: noteSummary(), body: "x", body_blocks: [], links: [], editable_properties: [
    {id: "country", value_type: "string", required: false, enum: [], derived: derived("espana", "España", true)},
    {id: "municipality", value_type: "string", required: false, enum: [], derived: derived("pueblo-x", "Pueblo X", null)},
    {id: "street", value_type: "string", required: false, enum: []},
  ]});
  const [country, municipality, street] = value.editable_properties;
  assert.deepEqual(country.derived, derived("espana", "España", true));
  assert.equal(municipality.derived.matches_stored, null);
  assert.equal(street.derived, undefined);
  assert.throws(() => validateNotesResponse({kind: "detail", note: noteSummary(), body: "x", body_blocks: [], links: [], editable_properties: [
    {id: "country", value_type: "string", required: false, enum: [], derived: {id: "espana", name: "", type: "location"}},
  ]}), NotesRequestError);
});
