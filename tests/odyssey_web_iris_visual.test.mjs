// Iris's visual mode in the page (Quirón v1, 28/12/2026): the synthetic outputs in
// tests/fixtures/iris-visual stand in for what Iris returns; visual.js knows none of them.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {renderVisual} from "../odyssey_web/visual.js";
import {uiText} from "../odyssey_web/ui-text.js";

class NodeStub {
  constructor(tag = "div") {
    this.tagName = tag; this.children = []; this.listeners = new Map(); this.attributes = {};
    this.className = ""; this.textContent = ""; this.dataset = {}; this.value = "";
  }
  append(...items) { this.children.push(...items); }
  prepend(...items) { this.children.unshift(...items); }
  replaceChildren(...items) { this.children = [...items]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  querySelectorAll(selector) {
    const tags = selector.split(",").map((part) => part.trim());
    return visit(this).slice(1).filter((node) => tags.includes(node.tagName));
  }
}
const visit = (node) => [node, ...(node.children || []).flatMap(visit)];
const document = new NodeStub("document");
document.createElement = (tag) => new NodeStub(tag);
document.createElementNS = (_ns, tag) => new NodeStub(tag);
globalThis.document = document;
const spec = (name) => ({...JSON.parse(readFileSync(new URL(`./fixtures/iris-visual/${name}.json`, import.meta.url), "utf8")), origin: "iris"});
const svgOf = (figure) => figure.children.find((node) => node.tagName === "svg");
const texts = (figure) => visit(svgOf(figure)).filter((node) => node.tagName === "text").map((node) => node.textContent);
const t = (key, values) => uiText(key, values);

test("the neuron's weight slider changes the arrow's thickness and colour, the output colour and its text", () => {
  const figure = renderVisual(spec("neuron"), {translate: t});
  const arrow = () => visit(svgOf(figure)).find((node) => node.attributes["marker-end"] && node.attributes["stroke-width"]);
  const body = () => visit(svgOf(figure)).filter((node) => node.tagName === "circle")[1];
  assert.equal(arrow().attributes["stroke-width"], "4");
  assert.equal(arrow().attributes.stroke, "#2e8b57");
  const before = {fill: body().attributes.fill, r: body().attributes.r, text: texts(figure).at(-1)};
  const weight = visit(figure).filter((node) => node.tagName === "input")[1];
  weight.value = "-3"; weight.listeners.get("input")();
  assert.equal(arrow().attributes["stroke-width"], "7");
  assert.equal(arrow().attributes.stroke, "#d9534f");
  assert.notEqual(body().attributes.fill, before.fill);
  assert.ok(Number(body().attributes.r) < Number(before.r));
  assert.notEqual(texts(figure).at(-1), before.text);
  assert.match(visit(figure).map((node) => node.textContent).join(" "), /Ilustración de Iris: no son datos de tus notas/);
});

test("a form mock-up changes state when its own fields and button are clicked", () => {
  const figure = renderVisual(spec("form"), {translate: t});
  assert.ok(texts(figure).includes("Estado: Vacío"));
  const clickable = () => visit(svgOf(figure)).filter((node) => node.attributes.role === "button");
  clickable()[0].listeners.get("click")({});
  assert.ok(texts(figure).includes("Estado: Rellenado") && texts(figure).includes("Ana"));
  // The send button appears only when the terms are accepted (the toggle outside the picture).
  assert.equal(clickable().length, 2);
  const terms = visit(figure).find((node) => node.tagName === "input" && node.type === "checkbox");
  terms.checked = true; terms.listeners.get("change")();
  assert.equal(clickable().length, 3);
  clickable()[2].listeners.get("keydown")({key: "Enter"});
  assert.ok(texts(figure).includes("Cuenta creada") && texts(figure).includes("Estado: Enviado"));
  assert.ok(clickable().every((node) => node.attributes.tabindex === "0"));
});

test("a project panel filters with buttons and selects a row by clicking it", () => {
  const figure = renderVisual(spec("project_panel"), {translate: t});
  const rows = () => visit(svgOf(figure)).filter((node) => node.attributes.role === "button");
  assert.equal(rows().length, 4);
  const buttons = visit(figure).filter((node) => node.tagName === "button");
  assert.deepEqual(buttons.map((b) => b.textContent), ["Todas", "Activas", "Pausadas", "Hechas"]);
  buttons[1].listeners.get("click")();
  assert.equal(rows().length, 2);
  rows()[1].listeners.get("click")({});
  assert.ok(texts(figure).some((text) => text.includes("Filtro: Activas · Seleccionada: Pruebas")));
  assert.equal(rows()[1].attributes.fill, "var(--accent)");
});

test("diagrams, processes and simulations draw from data only, with no unsafe element", () => {
  for (const name of ["architecture", "process", "simulation"]) {
    const figure = renderVisual(spec(name), {translate: t});
    const tags = new Set(visit(figure).map((node) => node.tagName));
    for (const unsafe of ["script", "foreignObject", "a", "iframe", "image", "animate"]) assert.equal(tags.has(unsafe), false, `${name}: ${unsafe}`);
    assert.ok(visit(svgOf(figure)).length > 5, name);
  }
  const process = renderVisual(spec("process"), {translate: t});
  const before = texts(process);
  const fails = visit(process).find((node) => node.type === "checkbox");
  fails.checked = true; fails.listeners.get("change")();
  assert.ok(texts(process).includes("Reintento") && !texts(process).includes("Entregado") && before.includes("Entregado"));
  const simulation = renderVisual(spec("simulation"), {translate: t});
  const label = texts(simulation).at(-1);
  const base = visit(simulation).find((node) => node.tagName === "input");
  base.value = "4"; base.listeners.get("input")();
  assert.notEqual(texts(simulation).at(-1), label);
});

test("a visual the person made is not labelled as Iris's", () => {
  const own = spec("architecture"); delete own.origin;
  assert.doesNotMatch(visit(renderVisual(own, {translate: t})).map((node) => node.textContent).join(" "), /Ilustración de Iris/);
});

// Legibility rules (28/12/2026), checked on real synthetic outputs from the live run that were
// hard to read: the panel's selected row (light fill, theme text) and the process diagram.
class MovableStub extends NodeStub {
  append(...items) { for (const item of items) { item.remove?.(); item.parentNode = this; } super.append(...items); }
  remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter((node) => node !== this); this.parentNode = null; }
}
const withMovableNodes = (run) => {
  const [create, createNS] = [document.createElement, document.createElementNS];
  document.createElement = (tag) => new MovableStub(tag);
  document.createElementNS = (_ns, tag) => new MovableStub(tag);
  try { return run(); } finally { document.createElement = create; document.createElementNS = createNS; }
};
const DARK_CANVAS = "#211b2b";
const LIGHT_CANVAS = "#ffffff";
const textNode = (figure, words) => visit(svgOf(figure)).find((node) => node.tagName === "text" && node.textContent === words);

test("REG-IRIS-CONTRAST: text over a light row stays readable when the row is selected, in both themes", async () => {
  const {contrastRatio} = await import("../odyssey_web/visual.js");
  for (const canvas of [DARK_CANVAS, LIGHT_CANVAS]) {
    const figure = renderVisual(spec("live-panel-contrast"), {translate: t, canvas});
    // Selected row (light fixed fill): Iris wrote the theme "ink" text; it becomes a fixed dark colour.
    const selected = textNode(figure, "Preparar propuesta").attributes.fill;
    assert.match(selected, /^#/);
    assert.ok(contrastRatio(selected, "#dce9ff") >= 4.5);
    // An unselected row sits on the canvas: theme ink, which follows the theme.
    assert.equal(textNode(figure, "Diseñar pantalla").attributes.fill, "var(--ink)");
    // Selecting another row (the picture's own action) swaps both.
    textNode(figure, "Diseñar pantalla").listeners.get("click")({});
    assert.match(textNode(figure, "Diseñar pantalla").attributes.fill, /^#/);
    assert.equal(textNode(figure, "Preparar propuesta").attributes.fill, "var(--ink)");
  }
  // A fixed status colour on the canvas is kept where it reads and replaced where it does not.
  const status = (canvas) => textNode(renderVisual(spec("live-panel-contrast"), {translate: t, canvas}), "En curso").attributes.fill;
  assert.equal(status(LIGHT_CANVAS), "#245b49");
  assert.equal(status(DARK_CANVAS), "var(--ink)");
});

test("text colour: auto, theme and fixed colours over fixed and theme backgrounds", async () => {
  const {textColour, contrastRatio} = await import("../odyssey_web/visual.js");
  assert.equal(textColour("auto", "#1e3a8a"), "#ffffff");
  assert.equal(textColour(undefined, "#fef3c7"), "#17131f");
  assert.equal(textColour("auto", "paper"), "var(--ink)");
  assert.equal(textColour("auto", "ink"), "var(--surface)");
  assert.equal(textColour("auto", "accent"), "#ffffff");
  assert.equal(textColour("muted", "paper"), "var(--muted)");      // theme text on the canvas: kept
  assert.equal(textColour("ink", "#fef3c7"), "#17131f");           // theme text on a fixed fill: never
  assert.equal(textColour("#b91c1c", "#ffffff"), "#b91c1c");       // a meaningful colour that reads: kept
  assert.equal(textColour("#fde68a", "#ffffff"), "#17131f");       // one that does not: replaced
  assert.equal(textColour("paper", "paper"), "var(--ink)");        // the background's own colour
  assert.ok(contrastRatio("#ffffff", "#000000") > 20);
});

test("REG-IRIS-OVERLAP: labels are painted above connectors with a halo, fit their box and are not cut", () => {
  withMovableNodes(() => {
    const raw = spec("live-process-overlap");
    const figure = renderVisual(raw, {translate: t, canvas: DARK_CANVAS});
    const svg = svgOf(figure);
    const top = svg.children.at(-1);
    assert.equal(top.tagName, "g");
    assert.equal(top.attributes["pointer-events"], "none");
    const lifted = visit(top).filter((node) => node.tagName === "text");
    assert.ok(lifted.length >= 8);
    for (const label of lifted) {
      assert.equal(label.attributes["paint-order"], "stroke");
      assert.ok(label.attributes.stroke && label.attributes.stroke !== "none");
    }
    // Connectors are now underneath every lifted label.
    const order = visit(svg);
    const lastConnector = Math.max(...order.map((node, index) => (node.attributes?.["marker-end"] ? index : -1)));
    assert.ok(order.indexOf(lifted[0]) > lastConnector);
  });
});

test("text wider than its box is reduced, the drawing area grows to what is drawn, routed arrows bend", () => {
  const drawn = renderVisual({
    viewBox: [0, 0, 200, 100], params: [], derived: [], origin: "iris",
    elements: [
      {type: "rect", x: 10, y: 10, width: 80, height: 40, fill: "#e0f2fe"},
      {type: "text", x: 50, y: 35, anchor: "middle", font_size: 14, text: "Una etiqueta demasiado larga"},
      {type: "text", x: 150, y: 95, font_size: 14, text: "Nota que sale del borde derecho"},
      {type: "arrow", points: [[100, 30], [120, 30], [120, 80], [60, 80]]},
    ],
  }, {translate: t, canvas: DARK_CANVAS});
  const svg = svgOf(drawn);
  const inBox = textNode(drawn, "Una etiqueta demasiado larga");
  assert.ok(Number(inBox.attributes["font-size"]) < 14);
  assert.equal(inBox.attributes.textLength !== undefined, true); // 65 % is not enough: condensed to the box
  const [x, y, w, h] = svg.attributes.viewBox.split(" ").map(Number);
  assert.ok(x === 0 && y === 0 && w > 200 && h > 100);
  const routed = visit(svg).find((node) => node.tagName === "polyline");
  assert.equal(routed.attributes["marker-end"], "url(#odyssey-visual-arrow)");
  assert.equal(routed.attributes.fill, "none");
  // A spec that fits keeps its own viewBox.
  assert.equal(svgOf(renderVisual(spec("neuron"), {translate: t})).attributes.viewBox, spec("neuron").viewBox.join(" "));
});

test("expression parity with Python: the same values for the shared fixture (round half away from zero)", async () => {
  const {parseExpression, evaluate, roundHalfAway} = await import("../odyssey_web/visual.js");
  const {cases} = JSON.parse(readFileSync(new URL("./fixtures/visual-parity.json", import.meta.url), "utf8"));
  const mismatches = cases.filter((item) => {
    const got = evaluate(parseExpression(item.expr), item.values);
    return item.exact ? !Object.is(got + 0, item.expected + 0) : Math.abs(got - item.expected) > 1e-12 * Math.max(1, Math.abs(got));
  });
  assert.deepEqual(mismatches, []);
  assert.deepEqual([roundHalfAway(2.5), roundHalfAway(-1.5), roundHalfAway(1.25, 1)], [3, -2, 1.3]);
});

test("text placeholders round like round(): {x} to 3 decimals and {x:.1f} half away from zero", () => {
  const figure = renderVisual({viewBox: [0, 0, 100, 40], derived: [], params: [{id: "x", kind: "slider", label: "x", min: -5, max: 5, step: 0.05, value: 1.25}],
    elements: [{type: "text", x: 0, y: 20, text: "{x:.1f}|{x}"}]}, {translate: t, canvas: "#211b2b"});
  assert.equal(texts(figure)[0], "1.3|1.25");
});
