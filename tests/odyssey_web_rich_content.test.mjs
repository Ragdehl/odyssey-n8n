import assert from "node:assert/strict";
import test from "node:test";
import {appendInlineMarkdown, applyFormat, renderRichBlock, renderThreadText, richComposer, saveToNotePanel, uploadPayload} from "../odyssey_web/rich-content.js";
import {computeValues, evaluate, parseExpression, renderVisual} from "../odyssey_web/visual.js";
import {uiText} from "../odyssey_web/ui-text.js";

class NodeStub {
  constructor(tag = "div") {
    this.tagName = tag; this.children = []; this.listeners = new Map(); this.attributes = {};
    this.className = ""; this.textContent = ""; this.style = {};
    this.classList = {add: (name) => { this.className += ` ${name}`; }};
  }
  append(...items) { this.children.push(...items); }
  prepend(...items) { this.children.unshift(...items); }
  replaceChildren(...items) { this.children = [...items]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
}
const visit = (node) => [node, ...(node.children || []).flatMap(visit)];
function dom() {
  const document = new NodeStub("document");
  document.documentElement = {lang: "es"};
  document.createElement = (tag) => new NodeStub(tag);
  document.createElementNS = (_ns, tag) => new NodeStub(tag);
  globalThis.document = document;
  globalThis.getComputedStyle = () => ({getPropertyValue: () => "#8866cc"});
}
const t = (key, values) => uiText(key, values);

test("code, tables and cards are placed as text, never as markup", () => {
  dom();
  const code = renderRichBlock({kind: "code", data: {language: "python", text: "<script>alert(1)</script>"}}, {translate: t});
  const codeNode = visit(code).find((node) => node.tagName === "code");
  assert.equal(codeNode.textContent, "<script>alert(1)</script>");
  assert.equal(visit(code).some((node) => node.tagName === "script"), false);
  const table = renderRichBlock({kind: "table", data: {header: ["A", "B"], rows: [["<b>1</b>", "2"]]}}, {translate: t});
  assert.deepEqual(visit(table).filter((node) => node.tagName === "td").map((node) => node.textContent), ["<b>1</b>", "2"]);
  const card = renderRichBlock({kind: "link_card", data: {url: "https://example.org/a", title: "Artículo", tags: ["rag"], thumbnail_src: "https://evil.example/x.png"}}, {translate: t});
  const anchor = visit(card).find((node) => node.tagName === "a");
  assert.equal(anchor.href, "https://example.org/a");
  assert.equal(anchor.rel, "noopener noreferrer");
  assert.equal(visit(card).some((node) => node.tagName === "img"), false, "only data: thumbnails Core attached are shown");
  const bad = renderRichBlock({kind: "link_card", data: {url: "javascript:alert(1)", title: "x"}}, {translate: t});
  assert.equal(visit(bad).some((node) => node.tagName === "a"), false);
  const image = renderRichBlock({kind: "image", data: {alt: "Esquema", asset: "a.webp"}}, {translate: t});
  assert.equal(visit(image).some((node) => node.tagName === "img"), false);
  assert.match(visit(image).map((node) => node.textContent).join(" "), /Imagen no disponible/);
  const shown = renderRichBlock({kind: "image", data: {alt: "Esquema", src: "data:image/webp;base64,AAAA"}}, {translate: t});
  assert.equal(visit(shown).find((node) => node.tagName === "img").alt, "Esquema");
  assert.equal(renderRichBlock({kind: "paragraph", segments: []}), null);
});

const NEURON = {
  title: "Neurona", description: "Peso y salida", viewBox: [0, 0, 300, 120],
  params: [{id: "w", kind: "slider", label: "Peso", min: -2, max: 2, step: 0.1, value: 1}],
  derived: [{id: "z", expr: "w * 0.8"}, {id: "y", expr: "tanh(z)"}],
  elements: [
    {type: "circle", cx: 40, cy: 60, r: 16, fill: "accent"},
    {type: "line", x1: 56, y1: 60, x2: 200, y2: 60, stroke_width: {expr: "1 + 3 * abs(w)"}, stroke: {when: "w < 0", then: "#b03030", else: "accent"}},
    {type: "text", x: 210, y: 64, text: "y = {y:.2f}"},
  ],
};

test("the neuron's slider recomputes the output and redraws from data only", () => {
  dom();
  const figure = renderVisual(NEURON, {translate: t});
  const text = () => visit(figure).find((node) => node.tagName === "text").textContent;
  const line = () => visit(figure).find((node) => node.tagName === "line");
  assert.equal(text(), `y = ${Math.tanh(0.8).toFixed(2)}`);
  assert.equal(line().attributes["stroke-width"], "4");
  const slider = visit(figure).find((node) => node.tagName === "input");
  slider.value = "-1.5";
  slider.listeners.get("input")();
  assert.equal(text(), `y = ${Math.tanh(-1.2).toFixed(2)}`);
  assert.equal(line().attributes["stroke-width"], "5.5");
  assert.equal(line().attributes.stroke, "#b03030");
  assert.equal(visit(figure).some((node) => node.tagName === "script" || node.tagName === "foreignObject"), false);
});

test("the expression grammar is closed and matches the Core reference", () => {
  assert.equal(evaluate(parseExpression("if(2 > 1, max(3, 4), 0) + 2 ^ 3"), {}), 12);
  assert.equal(evaluate(parseExpression("-x + !0"), {x: 2}), -1);
  assert.equal(evaluate(parseExpression("1 / 0"), {}), 0);
  for (const bad of ["alert(1)", "x.y", "constructor", "a[0]", "`x`", "1 +", "max(1)"]) {
    if (bad === "constructor") { assert.equal(evaluate(parseExpression(bad), {}), 0); continue; }
    assert.throws(() => parseExpression(bad), /expression/, bad);
  }
  assert.deepEqual(computeValues(NEURON, {w: 2}).y, Math.tanh(1.6));
});

test("thread text keeps prose as text and shows fenced code as code", async () => {
  dom();
  const {threadTextParts, renderThreadText} = await import("../odyssey_web/rich-content.js");
  assert.deepEqual(threadTextParts("Mira:\n```python\nx = [[a]]\n```\nListo."), [
    {kind: "text", text: "Mira:"}, {kind: "code", language: "python", text: "x = [[a]]"}, {kind: "text", text: "Listo."},
  ]);
  const plain = renderThreadText(new NodeStub("p"), "Sin código <b>", {translate: t});
  assert.equal(plain.textContent, "Sin código <b>");
  const body = renderThreadText(new NodeStub("div"), "a\n~~~\n<i>\n~~~", {translate: t});
  assert.deepEqual(body.children.map((node) => node.tagName), ["p", "figure"]);
});

test("the add panel sends exactly what the person wrote; a preview only fills empty fields", async () => {
  dom();
  const sent = [];
  const form = richComposer({translate: t, documentImpl: globalThis.document,
    onPreview: async () => ({available: true, title: "Título de YouTube", source: "YouTube", thumbnail: "assets/0123456789abcdef01234567.webp"}),
    onSubmit: (block) => sent.push(block)});
  const named = (name) => visit(form).find((node) => node.name === name);
  assert.match(visit(form).map((node) => node.textContent).join(" "), /no busca ni recomienda/);
  named("url").value = "https://youtu.be/dQw4w9WgXcQ";
  named("title").value = "Mi título";
  named("summary").value = "Lo que aprendí: X.";
  named("tags").value = "rag, embeddings";
  await visit(form).find((node) => node.textContent === uiText("richAdd.preview")).listeners.get("click")();
  form.listeners.get("submit")({preventDefault() {}});
  assert.deepEqual(sent, [{kind: "link_card", data: {url: "https://youtu.be/dQw4w9WgXcQ", title: "Mi título", source: "YouTube",
    summary: "Lo que aprendí: X.", tags: ["rag", "embeddings"], thumbnail: "assets/0123456789abcdef01234567.webp"}}]);
  const kind = named("kind");
  kind.value = "code"; kind.listeners.get("change")();
  named("language").value = "python"; named("code").value = "print(1)";
  form.listeners.get("submit")({preventDefault() {}});
  assert.deepEqual(sent.at(-1), {kind: "code", data: {language: "python", text: "print(1)"}});
});

test("small images and SVG upload as they are; other files are refused before any request", async () => {
  const file = (type, bytes) => ({type, size: bytes.length, arrayBuffer: async () => Uint8Array.from(bytes).buffer});
  assert.deepEqual(await uploadPayload(file("image/svg+xml", [60, 115])), {media_type: "image/svg+xml", data_base64: "PHM="});
  assert.equal((await uploadPayload(file("image/png", [1, 2, 3]))).media_type, "image/png");
  await assert.rejects(uploadPayload(file("text/html", [60]), {createBitmap: null}), /ASSET_UNSUPPORTED/);
});

test("regression REG-RICH-CLIENT: a note detail with rich blocks passes the client contract", async () => {
  const {validateNotesResponse} = await import("../odyssey_web/notes-client.js");
  const detail = validateNotesResponse({kind: "detail", note: {id: "n1", name: "Embeddings", type: "knowledge", tags: [], created_at: "2026-12-28T10:00:00Z", updated_at: "2026-12-28T10:00:00Z", properties: {}},
    body: "", links: [], body_blocks: [
      {kind: "paragraph", segments: [{text: "Mi definición."}]},
      {kind: "link_card", segments: [], data: {url: "https://youtu.be/dQw4w9WgXcQ", title: "Charla", block_id: "b0123456789abcde"}},
      {kind: "code", segments: [], data: {language: "python", text: "print(1)"}},
    ]});
  assert.deepEqual(detail.body_blocks.map((block) => block.kind), ["paragraph", "link_card", "code"]);
  assert.equal(detail.body_blocks[1].data.block_id, "b0123456789abcde");
  assert.throws(() => validateNotesResponse({kind: "detail", note: detail.note, body: "", links: [], body_blocks: [{kind: "image", segments: []}]}));
});

test("an Iris chart or visual is saved only into the note the person picks, with fresh tokens", async () => {
  dom();
  const calls = [];
  const request = async (operation, payload) => {
    calls.push([operation, payload]);
    if (operation === "query") return {items: [{id: "k1", name: "Embeddings"}]};
    if (operation === "detail") return {mutation: {revision: 3, source_hash: "a".repeat(64)}};
    return {details: {block_id: "b0123456789abcde"}};
  };
  const done = [];
  const block = {kind: "iris_snapshot", data: {chart: {type: "bar"}, columns: ["a", "b"], rows: [["x", 1]], title: "T", captured_at: "2026-12-28"}};
  const panel = saveToNotePanel(block, {request, translate: t, documentImpl: globalThis.document, onDone: (value) => done.push(value)});
  const search = visit(panel).find((node) => node.name === "note-search");
  search.value = "embed";
  await search.listeners.get("input")();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(calls.map(([operation]) => operation), ["query"]);
  await visit(panel).find((node) => node.textContent === "Embeddings").listeners.get("click")();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(calls.map(([operation]) => operation), ["query", "detail", "insert_rich_block"]);
  const insert = calls.at(-1)[1];
  assert.deepEqual([insert.note_id, insert.block, insert.expected_revision], ["k1", block, 3]);
  assert.match(insert.request_id, /^rich-/);
  assert.deepEqual(done, [{note_id: "k1", block_id: "b0123456789abcde"}]);
});

test("a visual in a thread is drawn without creating unsafe elements and can be saved", () => {
  dom();
  const body = new NodeStub("div");
  const spec = {viewBox: [0, 0, 100, 50], params: [{id: "w", kind: "slider", min: 0, max: 1, value: 0.5}],
    elements: [{type: "script", text: "alert(1)"}, {type: "foreignObject"}, {type: "circle", cx: 10, cy: 10, r: {expr: "5 + 10 * w"}}]};
  renderThreadText(body, "Aquí tienes el esquema:\n```odyssey-visual\n" + JSON.stringify(spec) + "\n```", {translate: t, save: {request: async () => ({})}});
  const tags = visit(body).map((node) => node.tagName);
  assert.ok(tags.includes("svg") && tags.includes("circle"));
  assert.equal(tags.includes("script") || tags.includes("foreignObject"), false);
  assert.ok(visit(body).some((node) => node.textContent === uiText("richSave.open")));
  const plain = new NodeStub("div");
  renderThreadText(plain, "```odyssey-visual\nno es json\n```", {translate: t});
  assert.ok(visit(plain).some((node) => node.tagName === "code"));
});

test("regression REG-RICH-MUTATION-CLIENT: inserted, removed and edited content answers pass the client", async () => {
  // Before #187 the client refused «rich_block_added»/«rich_block_removed» after Core had saved.
  const {validateNotesResponse} = await import("../odyssey_web/notes-client.js");
  const added = validateNotesResponse({kind: "mutation", operation: "rich_block_added", note_id: "n1", history: {status: "committed"}, details: {block_id: "b0123456789abcde"}});
  assert.equal(added.details.block_id, "b0123456789abcde");
  assert.equal(validateNotesResponse({kind: "mutation", operation: "rich_block_removed", note_id: "n1", history: {status: "committed"}}).operation, "rich_block_removed");
  assert.equal(validateNotesResponse({kind: "mutation", operation: "note_content_edited", note_id: "n1", history: {status: "committed"}}).operation, "note_content_edited");
  const note = {id: "n1", name: "Huerto", type: "project", tags: [], created_at: "2026-12-30T10:00:00Z", updated_at: "2026-12-30T10:00:00Z", properties: {}};
  const detail = validateNotesResponse({kind: "detail", note, body: "", links: [], body_blocks: [],
    editorial: [{key: "0123456789ab-1", kind: "text", text: "Plan."}, {key: "0123456789ac-1", kind: "visual"}]});
  assert.deepEqual(detail.editorial, [{key: "0123456789ab-1", kind: "text", text: "Plan."}, {key: "0123456789ac-1", kind: "visual"}]);
  assert.throws(() => validateNotesResponse({kind: "detail", note, body: "", links: [], body_blocks: [], editorial: [{key: "x", kind: "text", text: "a"}]}));
  assert.throws(() => validateNotesResponse({kind: "detail", note, body: "", links: [], body_blocks: [], editorial: [{key: "0123456789ab-1", kind: "visual", text: "a"}]}));
});

test("#187: a Hermes answer is kept as text only in the note the person picks", async () => {
  dom();
  const calls = [];
  const request = async (operation, payload) => {
    calls.push([operation, payload]);
    if (operation === "query") return {items: [{id: "p1", name: "Huerto"}]};
    if (operation === "detail") return {mutation: {revision: 2, source_hash: "b".repeat(64)}};
    return {details: {block_id: "t0123456789abcde"}};
  };
  const block = {kind: "text", data: {text: "Riega por la mañana."}};
  const panel = saveToNotePanel(block, {request, translate: t, documentImpl: globalThis.document});
  const search = visit(panel).find((node) => node.name === "note-search");
  search.value = "huer";
  await search.listeners.get("input")();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(calls.map(([operation]) => operation), ["query"]); // nothing saved by itself
  await visit(panel).find((node) => node.textContent === "Huerto").listeners.get("click")();
  await new Promise((resolve) => setTimeout(resolve, 0));
  const insert = calls.at(-1);
  assert.equal(insert[0], "insert_rich_block");
  assert.deepEqual([insert[1].note_id, insert[1].block, insert[1].expected_revision], ["p1", block, 2]);
});

// #187 (Edgar's mobile review, 31/12/2026) ---------------------------------------------------------

test("#187: the add panel never offers an Iris visual as JSON, nor the neuron example", () => {
  dom();
  const form = richComposer({translate: t, documentImpl: globalThis.document, kind: "visual", onSubmit: () => {}});
  const kinds = visit(form).find((node) => node.name === "kind");
  assert.deepEqual(kinds.children.map((option) => option.value), ["link_card", "image", "code"]);
  assert.equal(kinds.value, "link_card");
  assert.equal(visit(form).some((node) => node.name === "spec"), false);
  assert.equal(/neurona|JSON/i.test(visit(form).map((node) => node.textContent).join(" ")), false);
});

test("#187: the formatting bar writes the Markdown the content draws, on the selection or line", () => {
  const area = (value, from, to = from) => ({value, selectionStart: from, selectionEnd: to,
    setSelectionRange(a, b) { this.selectionStart = a; this.selectionEnd = b; }, focus() {}});
  const documentImpl = {activeElement: null};
  const run = (kind, value, from, to) => { const field = area(value, from, to); applyFormat(kind, field, {documentImpl, translate: t}); return [field.value, field.value.slice(field.selectionStart, field.selectionEnd)]; };
  assert.deepEqual(run("bold", "es clave", 3, 8), ["es **clave**", "clave"]);
  assert.deepEqual(run("italic", "x ", 2), ["x *texto*", "texto"], "an empty selection gets a word to type over");
  assert.deepEqual(run("code", "usa rag", 4, 7), ["usa `rag`", "rag"]);
  assert.deepEqual(run("link", "la guía", 3, 7), ["la [guía](https://)", "https://"]);
  assert.deepEqual(run("heading", "uno\ndos", 5), ["uno\n## dos", ""]);
  assert.deepEqual(run("heading", "uno\n## dos", 6)[0], "uno\ndos", "a second press removes it");
  assert.deepEqual(run("list", "a\nb\n\nc", 0, 3)[0], "- a\n- b\n\nc");
  assert.deepEqual(run("list", "- a\n- b", 0, 7)[0], "a\nb");
  assert.deepEqual(run("heading", "- a", 0)[0], "## a", "one line mark at a time");
  let looked = 0;
  const field = area("hola", 4);
  applyFormat("mention", field, {documentImpl, translate: t, mentions: {lookup: () => { looked += 1; }}});
  assert.deepEqual([field.value, field.selectionStart, looked], ["hola @", 6, 1]);
  // In a browser the edit goes through the page's own editing, so its undo keeps working.
  const native = area("abc", 0, 3);
  const browser = {activeElement: native, execCommand(command, _ui, text) {
    assert.equal(command, "insertText");
    native.value = native.value.slice(0, native.selectionStart) + text + native.value.slice(native.selectionEnd);
    return true;
  }};
  assert.equal(applyFormat("bold", native, {documentImpl: browser, translate: t}), true);
  assert.equal(native.value, "**abc**");
});

test("#187: inline Markdown is drawn with text nodes only; other links and marks stay literal", () => {
  dom();
  globalThis.document.createTextNode = (text) => ({tagName: "#text", textContent: text, children: []});
  const parent = new NodeStub("p");
  appendInlineMarkdown(parent, "a **b** _c_ `<i>d</i>` [e](https://x.org/y) [f](javascript:alert(1)) ![g](https://x.org/i.png) 2*3*4 **");
  const tags = parent.children.map((node) => node.tagName);
  assert.deepEqual(tags.filter((tag) => tag !== "#text"), ["strong", "em", "code", "a"]);
  assert.equal(parent.children.find((node) => node.tagName === "code").textContent, "<i>d</i>");
  const anchor = parent.children.find((node) => node.tagName === "a");
  assert.deepEqual([anchor.href, anchor.rel, anchor.target], ["https://x.org/y", "noopener noreferrer", "_blank"]);
  const text = parent.children.map((node) => node.textContent).join("");
  assert.match(text, /\[f\]\(javascript:alert\(1\)\)/);
  assert.match(text, /!\[g\]\(https:\/\/x\.org\/i\.png\)/);
  assert.match(text, /2\*3\*4 \*\*$/);
});

test("#187: a thread opened from a note offers that note first; saving is the same insert", async () => {
  dom();
  const events = [];
  globalThis.document.dispatchEvent = (event) => events.push(event);
  const calls = [];
  const request = async (operation, payload) => {
    calls.push([operation, payload]);
    if (operation === "detail") return {mutation: {revision: 5, source_hash: "c".repeat(64)}};
    return {details: {block_id: "v0123456789abcde"}};
  };
  const block = {kind: "visual", data: {spec: {viewBox: [0, 0, 10, 10], elements: []}}};
  const panel = saveToNotePanel(block, {request, translate: t, documentImpl: globalThis.document, suggest: () => ({note_id: "proyecto", name: "Proyecto"})});
  const suggested = visit(panel).find((node) => node.className === "rich-save-suggested");
  assert.equal(suggested.textContent, "Guardar en esta nota: «Proyecto»");
  assert.deepEqual(calls, [], "nothing saved until the person presses it");
  await suggested.listeners.get("click")();
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.deepEqual(calls.map(([operation]) => operation), ["detail", "insert_rich_block"]);
  assert.deepEqual([calls[1][1].note_id, calls[1][1].block, calls[1][1].expected_revision], ["proyecto", block, 5]);
  const open = visit(panel).find((node) => node.className === "gaia-secondary rich-save-open");
  open.listeners.get("click")();
  assert.deepEqual(events.map((event) => [event.type, event.detail.note_id]), [["odyssey:open-note", "proyecto"]]);
  // Without an origin note, the ordinary search alone.
  const plain = saveToNotePanel(block, {request, translate: t, documentImpl: globalThis.document, suggest: () => null});
  assert.equal(visit(plain).some((node) => node.className === "rich-save-suggested"), false);
});
