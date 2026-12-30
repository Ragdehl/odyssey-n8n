// Iris declarative visuals (Quirón v1, 28/12/2026): a spec of SVG primitives, controls and
// derived values in a closed expression grammar. Data only: no eval, no innerHTML, no external
// resources. Same grammar and limits as odyssey_core/visual_spec.py, which checks a spec first.

const SVG = "http://www.w3.org/2000/svg";
/** ``round`` of the visual grammar, the same in odyssey_core/visual_spec.py (contract
 * 28/12/2026): half away from zero on the double a·10^d, d truncated to [-15, 15]. The same double
 * operations in both languages, so both agree bit for bit (round(2.5) = 3, round(-1.5) = -2,
 * round(1.25, 1) = 1.3). */
export function roundHalfAway(value, digits = 0) {
  const places = Math.max(-15, Math.min(15, Math.trunc(digits)));
  const factor = 10 ** places;
  const scaled = value * factor;
  if (!Number.isFinite(scaled)) return 0;
  const rounded = Math.sign(scaled) * Math.floor(Math.abs(scaled) + 0.5) / factor;
  return Number.isFinite(rounded) ? rounded : 0;
}

const FUNCTIONS = {
  min: [2, 2, (a, b) => Math.min(a, b)], max: [2, 2, (a, b) => Math.max(a, b)],
  abs: [1, 1, Math.abs], exp: [1, 1, (a) => Math.exp(Math.min(a, 700))],
  log: [1, 1, (a) => (a > 0 ? Math.log(a) : 0)], sqrt: [1, 1, (a) => (a >= 0 ? Math.sqrt(a) : 0)],
  tanh: [1, 1, Math.tanh], sigmoid: [1, 1, (a) => 1 / (1 + Math.exp(-Math.max(Math.min(a, 700), -700)))],
  sin: [1, 1, Math.sin], cos: [1, 1, Math.cos],
  round: [1, 2, (a, d = 0) => roundHalfAway(a, d)],
  clamp: [3, 3, (a, lo, hi) => Math.min(Math.max(a, lo), hi)], if: [3, 3, (c, a, b) => (c ? a : b)],
};
const BINARY = {"||": 1, "&&": 2, "==": 3, "!=": 3, "<": 4, "<=": 4, ">": 4, ">=": 4, "+": 5, "-": 5, "*": 6, "/": 6, "^": 8};
const TOKEN = /\s*(?:(\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|(&&|\|\||<=|>=|==|!=|[-+*/^(),<>!]))/y;
const COLOR = /^(#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}|none|currentColor|accent|muted|ink|paper|auto)$/;
const HEX = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;
const THEME = {accent: "var(--accent)", muted: "var(--muted)", ink: "var(--ink)", paper: "var(--surface)"};
const GEOMETRY = ["x", "y", "width", "height", "rx", "ry", "cx", "cy", "r", "x1", "y1", "x2", "y2"];

export function parseExpression(source) {
  if (typeof source !== "string" || !source.trim() || source.length > 240) throw new Error("expression");
  const tokens = [];
  TOKEN.lastIndex = 0;
  while (TOKEN.lastIndex < source.length) {
    if (!source.slice(TOKEN.lastIndex).trim()) break;
    const at = TOKEN.lastIndex;
    const match = TOKEN.exec(source);
    if (!match || TOKEN.lastIndex === at) throw new Error("expression");
    tokens.push(match[1] !== undefined ? ["num", match[1]] : match[2] !== undefined ? ["name", match[2]] : ["op", match[3]]);
  }
  let index = 0;
  let nodes = 0;
  const node = (value) => { if (++nodes > 120) throw new Error("expression"); return value; };
  const peek = () => tokens[index];
  const take = () => { const token = tokens[index++]; if (!token) throw new Error("expression"); return token; };
  const isOp = (token, value) => token && token[0] === "op" && token[1] === value;
  function binary(minimum) {
    let left = unary();
    for (;;) {
      const token = peek();
      if (!token || token[0] !== "op" || !(token[1] in BINARY) || BINARY[token[1]] < minimum) return left;
      take();
      const right = binary(BINARY[token[1]] + (token[1] === "^" ? 0 : 1));
      left = node(["bin", token[1], left, right]);
    }
  }
  function unary() {
    const token = peek();
    if (token && token[0] === "op" && ["-", "!", "+"].includes(token[1])) { take(); return node(["un", token[1], unary()]); }
    return primary();
  }
  function primary() {
    const [kind, value] = take();
    if (kind === "num") return node(["num", Number(value)]);
    if (kind === "name") {
      if (isOp(peek(), "(")) {
        if (!Object.hasOwn(FUNCTIONS, value)) throw new Error("expression");
        take();
        const args = [];
        if (!isOp(peek(), ")")) {
          args.push(binary(0));
          while (isOp(peek(), ",")) { take(); args.push(binary(0)); }
        }
        if (!isOp(take(), ")")) throw new Error("expression");
        const [low, high] = FUNCTIONS[value];
        if (args.length < low || args.length > high) throw new Error("expression");
        return node(["call", value, args]);
      }
      if (value === "pi") return node(["num", Math.PI]);
      if (value === "e") return node(["num", Math.E]);
      return node(["var", value]);
    }
    if (kind === "op" && value === "(") {
      const inner = binary(0);
      if (!isOp(take(), ")")) throw new Error("expression");
      return inner;
    }
    throw new Error("expression");
  }
  const tree = binary(0);
  if (index !== tokens.length) throw new Error("expression");
  return tree;
}

export function evaluate(tree, values) {
  const finite = (value) => (Number.isFinite(value) ? value : 0);
  switch (tree[0]) {
    case "num": return finite(tree[1]);
    case "var": return finite(Number(Object.hasOwn(values, tree[1]) ? values[tree[1]] : 0));
    case "un": { const v = evaluate(tree[2], values); return tree[1] === "-" ? -v : tree[1] === "!" ? (v ? 0 : 1) : v; }
    case "bin": {
      const a = evaluate(tree[2], values); const b = evaluate(tree[3], values);
      const result = {
        "+": () => a + b, "-": () => a - b, "*": () => a * b, "/": () => (b ? a / b : 0), "^": () => a ** b,
        "<": () => +(a < b), "<=": () => +(a <= b), ">": () => +(a > b), ">=": () => +(a >= b),
        "==": () => +(a === b), "!=": () => +(a !== b), "&&": () => +(Boolean(a) && Boolean(b)), "||": () => +(Boolean(a) || Boolean(b)),
      }[tree[1]]();
      return finite(result);
    }
    default: return finite(FUNCTIONS[tree[1]][2](...tree[2].map((arg) => evaluate(arg, values))));
  }
}

function derivedOrder(derived) {
  const trees = new Map(derived.map((item) => [item.id, parseExpression(item.expr)]));
  const order = [];
  const names = (tree) => tree[0] === "var" ? [tree[1]] : tree[0] === "un" ? names(tree[2]) : tree[0] === "bin" ? [...names(tree[2]), ...names(tree[3])] : tree[0] === "call" ? tree[2].flatMap(names) : [];
  const visit = (id, depth = 0) => {
    if (order.includes(id) || !trees.has(id) || depth > 32) return;
    for (const used of names(trees.get(id))) visit(used, depth + 1);
    order.push(id);
  };
  for (const id of trees.keys()) visit(id);
  return order.map((id) => [id, trees.get(id)]);
}

/** Control values plus every derived value, as the spec defines them. */
export function computeValues(spec, controls) {
  const values = {};
  for (const param of spec.params || []) values[param.id] = Number(Object.hasOwn(controls, param.id) ? controls[param.id] : param.value);
  for (const [id, tree] of derivedOrder(spec.derived || [])) values[id] = evaluate(tree, values);
  return values;
}

function mix(pair, t) {
  const rgb = (hex) => { const h = hex.length === 4 ? [...hex.slice(1)].map((c) => c + c).join("") : hex.slice(1); return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)); };
  const k = Math.min(1, Math.max(0, Number.isFinite(t) ? t : 0));
  const [a, b] = pair.map(rgb);
  return "#" + a.map((c, i) => Math.round(c + (b[i] - c) * k).toString(16).padStart(2, "0")).join("");
}

function resolve(value, values, cache) {
  if (value && typeof value === "object") {
    if ("mix" in value) {
      if (!Array.isArray(value.mix) || value.mix.length !== 2 || !value.mix.every((c) => /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(c))) return "none";
      cache[value.t] ||= parseExpression(value.t);
      return mix(value.mix, evaluate(cache[value.t], values));
    }
    if ("bind" in value) return Number(values[value.bind] ?? 0);
    if ("expr" in value) { cache[value.expr] ||= parseExpression(value.expr); return evaluate(cache[value.expr], values); }
    if ("when" in value) { cache[value.when] ||= parseExpression(value.when); return evaluate(cache[value.when], values) ? value.then : value.else; }
  }
  return value;
}

function colour(value) {
  if (typeof value !== "string" || !COLOR.test(value)) return "none";
  if (value === "auto") return THEME.ink; // a shape's "auto"; text gets its own (see arrange)
  return THEME[value] || value;
}

function format(template, values, labels = {}) {
  return template.replace(/\{([a-z][a-z0-9_]{0,31})(?::\.(\d)f|(:label))?\}/g, (_, id, digits, label) => {
    const value = Number(values[id] ?? 0);
    if (label) return labels[id]?.find((option) => option.value === value)?.label ?? "";
    // The same rounding as round(): {x} keeps 3 decimals, {x:.nf} n, both half away from zero.
    return digits === undefined ? String(roundHalfAway(value, 3) + 0) : roundHalfAway(value, Number(digits)).toFixed(Number(digits));
  });
}

// The same element list Core accepts; anything else (script, foreignObject, a, animate…) is never
// created, even if a spec reaches the page without Core's check (e.g. in a thread message).
const DRAWABLE = new Set(["rect", "circle", "ellipse", "line", "polyline", "path", "text", "g", "arrow"]);

function draw(parent, element, values, cache, count, act = null, labels = {}, place = {layout: [], offset: [0, 0], turned: false}) {
  if (++count.n > 300) return;
  if (!element || !DRAWABLE.has(element.type)) return;
  if (element.visible) {
    cache[element.visible] ||= parseExpression(element.visible);
    if (!evaluate(cache[element.visible], values)) return;
  }
  // An arrow is a straight connector, or a routed one with bends when it lists points.
  const type = element.type === "arrow" ? (element.points ? "polyline" : "line") : element.type;
  const node = document.createElementNS(SVG, type);
  const geo = {};
  for (const key of GEOMETRY) if (key in element) { geo[key] = Number(resolve(element[key], values, cache)) || 0; node.setAttribute(key, String(geo[key])); }
  if ("fill" in element) node.setAttribute("fill", colour(resolve(element.fill, values, cache)));
  else if (["rect", "circle", "ellipse", "path", "polyline"].includes(type)) node.setAttribute("fill", type === "polyline" ? "none" : colour("muted"));
  if ("stroke" in element) node.setAttribute("stroke", colour(resolve(element.stroke, values, cache)));
  else if (["line", "polyline", "path"].includes(type) || element.type === "arrow") node.setAttribute("stroke", colour("ink"));
  if ("stroke_width" in element) node.setAttribute("stroke-width", String(Math.max(0, resolve(element.stroke_width, values, cache))));
  if ("opacity" in element) node.setAttribute("opacity", String(Math.min(1, Math.max(0, resolve(element.opacity, values, cache)))));
  if (element.dash) node.setAttribute("stroke-dasharray", "4 3");
  const points = element.points ? element.points.map(([x, y]) => [Number(resolve(x, values, cache)) || 0, Number(resolve(y, values, cache)) || 0]) : null;
  if (points) node.setAttribute("points", points.map(([x, y]) => `${x},${y}`).join(" "));
  if (element.d) node.setAttribute("d", element.d);
  if (element.type === "arrow") node.setAttribute("marker-end", "url(#odyssey-visual-arrow)");
  if (type === "text") {
    node.textContent = format(element.text || "", values, labels);
    if (/^(normal|bold|[1-9]00)$/.test(String(element.font_weight ?? ""))) node.setAttribute("font-weight", String(element.font_weight));
    if ("font_size" in element) node.setAttribute("font-size", String(resolve(element.font_size, values, cache)));
    node.setAttribute("text-anchor", element.anchor || "start");
    node.setAttribute("fill", colour("ink")); // replaced by arrange() once the background is known
  }
  const dx = "dx" in element ? Number(resolve(element.dx, values, cache)) || 0 : 0;
  const dy = "dy" in element ? Number(resolve(element.dy, values, cache)) || 0 : 0;
  const rotate = "rotate" in element ? Number(resolve(element.rotate, values, cache)) || 0 : 0;
  if (dx || dy || rotate) node.setAttribute("transform", `translate(${dx} ${dy}) rotate(${rotate})`);
  // What arrange() needs to know about this element, in painting order and in canvas units.
  const at = [place.offset[0] + dx, place.offset[1] + dy];
  const turned = place.turned || Boolean(rotate);
  const opacity = "opacity" in element ? Number(resolve(element.opacity, values, cache)) : 1;
  if (["rect", "circle", "ellipse"].includes(type)) {
    place.layout.push({kind: "shape", type, geo, at, turned, opaque: opacity >= 0.5,
      fill: "fill" in element ? resolve(element.fill, values, cache) : "muted"});
  } else if (type === "line") {
    place.layout.push({kind: "mark", xs: [geo.x1, geo.x2].map((v) => (v || 0) + at[0]), ys: [geo.y1, geo.y2].map((v) => (v || 0) + at[1])});
  } else if (points) {
    place.layout.push({kind: "mark", xs: points.map(([x]) => x + at[0]), ys: points.map(([, y]) => y + at[1])});
  } else if (type === "text") {
    place.layout.push({kind: "text", node, at, offset: place.offset, turned, x: (geo.x || 0) + at[0], y: (geo.y || 0) + at[1],
      size: "font_size" in element ? Number(resolve(element.font_size, values, cache)) || 16 : 16,
      anchor: element.anchor || "start", weight: element.font_weight, text: node.textContent,
      fill: "fill" in element ? resolve(element.fill, values, cache) : "auto", stroked: "stroke" in element, action: Boolean(element.action)});
  }
  if (element.label) { const title = document.createElementNS(SVG, "title"); title.textContent = element.label; node.append(title); }
  if (element.action && act) {
    // A mock-up control: clicking (or Enter/Space) changes a declared value, nothing else.
    node.setAttribute("role", "button");
    node.setAttribute("tabindex", "0");
    node.setAttribute("class", "visual-action");
    const run = (event) => { event.preventDefault?.(); act(element.action); };
    node.addEventListener("click", run);
    node.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") run(event); });
  }
  if (type === "g") {
    const inner = {layout: place.layout, offset: at, turned};
    for (const child of element.children || []) draw(node, child, values, cache, count, act, labels, inner);
  }
  parent.append(node);
}

// Legibility, after drawing (28/12/2026): generic rules over geometry and colours, the same for
// every visual; no knowledge of what a picture shows.
// - Text takes a colour that contrasts with the shape painted behind it ("auto", also the default).
//   A fixed (hex) fill gets near-black or white; a theme fill gets the theme colour made for it, so
//   it holds in the light and the dark theme. An explicit text colour is kept unless it cannot be
//   read there: under 3:1 against a fixed fill, or a theme colour over a fill that does not follow
//   the theme.
// - Labels are painted above connectors, with a halo of their background colour, and let clicks
//   through to what is beneath them. A label covered by a later shape stays where it is.
// - Text wider than the shape it sits in is reduced to fit (down to 65 %, then condensed).
// - The returned box covers everything drawn, so nothing is cut at the edges.
const DARK = "#17131f";
const LIGHT = "#ffffff";
const ON_THEME = {paper: THEME.ink, ink: THEME.paper, muted: THEME.paper, accent: LIGHT};
const KEEPS = {paper: ["ink", "muted", "accent", "currentColor"], ink: ["paper"]};

function rgb(hex) {
  const h = hex.length === 4 ? [...hex.slice(1)].map((c) => c + c).join("") : hex.slice(1);
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
}

function luminance(hex) {
  const [r, g, b] = rgb(hex).map((c) => { const v = c / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrastRatio(a, b) {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

/** The colour text takes over a background: a hex colour or a theme name ("paper" for the canvas).
 * ``canvas`` is the current theme's canvas colour when known (a hex colour), to check a fixed text
 * colour drawn straight on the canvas. */
export function textColour(value, background, canvas = null) {
  const fixed = HEX.test(background);
  const auto = fixed ? (contrastRatio(background, LIGHT) >= contrastRatio(background, DARK) ? LIGHT : DARK) : ON_THEME[background] || THEME.ink;
  if (value === undefined || value === "auto" || typeof value !== "string" || !COLOR.test(value) || value === "none") return auto;
  if (HEX.test(value)) {
    const against = fixed ? background : background === "paper" && HEX.test(canvas || "") ? canvas : null;
    return !against || contrastRatio(value, against) >= 3 ? value : auto;
  }
  return !fixed && (KEEPS[background] || []).includes(value) ? colour(value) : auto;
}

let measurer;
function textWidth(text, size, weight) {
  if (measurer === undefined) {
    try {
      const context = document.createElement("canvas").getContext?.("2d") || null;
      const family = (typeof getComputedStyle === "function" && document.body && getComputedStyle(document.body).fontFamily) || "sans-serif";
      measurer = context ? {context, family} : null;
    } catch { measurer = null; }
  }
  if (measurer) {
    measurer.context.font = `${weight || "normal"} ${size}px ${measurer.family}`;
    return measurer.context.measureText(text).width;
  }
  return text.length * size * (/^(bold|[6-9]00)$/.test(String(weight ?? "")) ? 0.62 : 0.58);
}

function covers(shape, x, y) {
  const [ox, oy] = shape.at;
  const g = shape.geo;
  if (shape.type === "rect") return x >= (g.x || 0) + ox && x <= (g.x || 0) + ox + (g.width || 0) && y >= (g.y || 0) + oy && y <= (g.y || 0) + oy + (g.height || 0);
  const [rx, ry] = shape.type === "circle" ? [g.r, g.r] : [g.rx, g.ry];
  if (!rx || !ry) return false;
  return ((x - (g.cx || 0) - ox) / rx) ** 2 + ((y - (g.cy || 0) - oy) / ry) ** 2 <= 1;
}

function span(shape) {
  const [ox] = shape.at;
  const g = shape.geo;
  if (shape.type === "rect") return [(g.x || 0) + ox, (g.x || 0) + ox + (g.width || 0)];
  const r = 0.85 * (shape.type === "circle" ? g.r || 0 : g.rx || 0);
  return [(g.cx || 0) + ox - r, (g.cx || 0) + ox + r];
}

function themeCanvas() {
  try {
    const value = getComputedStyle(document.documentElement).getPropertyValue("--surface").trim();
    return HEX.test(value) ? value : null;
  } catch { return null; }
}

function arrange(svg, layout, canvas = themeCanvas()) {
  const extent = {x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity};
  const grow = (xs, ys) => {
    for (const x of xs) if (Number.isFinite(x)) { extent.x0 = Math.min(extent.x0, x); extent.x1 = Math.max(extent.x1, x); }
    for (const y of ys) if (Number.isFinite(y)) { extent.y0 = Math.min(extent.y0, y); extent.y1 = Math.max(extent.y1, y); }
  };
  const lifted = [];
  layout.forEach((item, index) => {
    if (item.kind === "shape") {
      const [ox, oy] = item.at; const g = item.geo;
      if (item.type === "rect") grow([(g.x || 0) + ox, (g.x || 0) + ox + (g.width || 0)], [(g.y || 0) + oy, (g.y || 0) + oy + (g.height || 0)]);
      else { const [rx, ry] = item.type === "circle" ? [g.r || 0, g.r || 0] : [g.rx || 0, g.ry || 0]; grow([(g.cx || 0) + ox - rx, (g.cx || 0) + ox + rx], [(g.cy || 0) + oy - ry, (g.cy || 0) + oy + ry]); }
      return;
    }
    if (item.kind === "mark") { grow(item.xs, item.ys); return; }
    if (item.kind !== "text") return;
    const middle = item.y - 0.35 * item.size;
    const usable = (shape) => shape.kind === "shape" && shape.opaque && !shape.turned && shape.fill !== "none" && covers(shape, item.x, middle);
    const behind = item.turned ? undefined : layout.slice(0, index).reverse().find(usable);
    const background = behind ? (HEX.test(behind.fill) ? behind.fill : COLOR.test(behind.fill) && behind.fill !== "currentColor" ? (behind.fill === "auto" ? "ink" : behind.fill) : "paper") : "paper";
    const fill = textColour(item.fill, background, canvas);
    item.node.setAttribute("fill", fill);
    let size = item.size;
    let width = textWidth(item.text, size, item.weight);
    if (behind && !item.turned) {
      const [left, right] = span(behind);
      const pad = Math.min(6, 0.06 * (right - left));
      const room = item.anchor === "middle" ? 2 * Math.min(item.x - left - pad, right - pad - item.x) : item.anchor === "end" ? item.x - left - pad : right - pad - item.x;
      if (room > 0 && width > room) {
        size = Math.max(item.size * 0.65, item.size * room / width);
        item.node.setAttribute("font-size", String(Math.round(size * 10) / 10));
        width = textWidth(item.text, size, item.weight);
        if (width > room) { item.node.setAttribute("textLength", String(Math.round(room * 10) / 10)); item.node.setAttribute("lengthAdjust", "spacingAndGlyphs"); width = room; }
      }
    }
    const start = item.anchor === "middle" ? item.x - width / 2 : item.anchor === "end" ? item.x - width : item.x;
    grow([start, start + width], [item.y - 0.8 * size, item.y + 0.25 * size]);
    if (!item.stroked) {
      const halo = HEX.test(background) ? background : THEME[background] || THEME.paper;
      item.node.setAttribute("stroke", halo);
      item.node.setAttribute("stroke-width", String(Math.round(Math.max(1.5, 0.2 * size) * 10) / 10));
      item.node.setAttribute("stroke-linejoin", "round");
      item.node.setAttribute("paint-order", "stroke");
    }
    const covered = layout.slice(index + 1).some((later) => later.kind === "shape" && later.opaque && later.fill !== "none" && covers(later, item.x, middle));
    if (!item.action && !item.turned && !covered && typeof item.node.remove === "function") lifted.push(item);
  });
  if (lifted.length) {
    const labels = document.createElementNS(SVG, "g");
    labels.setAttribute("pointer-events", "none");
    for (const item of lifted) {
      item.node.remove();
      if (item.at[0] || item.at[1]) item.node.setAttribute("transform", `translate(${item.at[0]} ${item.at[1]})`);
      labels.append(item.node);
    }
    svg.append(labels);
  }
  return Number.isFinite(extent.x0) ? extent : null;
}

function control(param, value, onChange, translate) {
  const wrap = document.createElement("div");
  wrap.className = "visual-control";
  const label = document.createElement("label");
  label.textContent = param.label || param.id;
  wrap.append(label);
  if (param.kind === "slider") {
    const input = document.createElement("input");
    Object.assign(input, {type: "range", min: String(param.min), max: String(param.max), step: String(param.step), value: String(value)});
    const shown = document.createElement("output");
    shown.textContent = String(value);
    input.addEventListener("input", () => { shown.textContent = input.value; onChange(Number(input.value)); });
    label.append(input);
    wrap.append(shown);
  } else if (param.kind === "toggle") {
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = Boolean(value);
    input.addEventListener("change", () => onChange(input.checked ? 1 : 0));
    label.prepend(input);
  } else if (param.kind === "select") {
    const select = document.createElement("select");
    for (const option of param.options) {
      const item = document.createElement("option");
      item.value = String(option.value);
      item.textContent = option.label;
      item.selected = option.value === value;
      select.append(item);
    }
    select.addEventListener("change", () => onChange(Number(select.value)));
    label.append(select);
  } else {
    const group = document.createElement("div");
    group.className = "visual-buttons";
    group.setAttribute("role", "group");
    for (const option of param.options) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = option.label;
      button.dataset.value = String(option.value);
      button.setAttribute("aria-pressed", String(option.value === value));
      button.addEventListener("click", () => {
        for (const other of group.children) other.setAttribute("aria-pressed", String(other === button));
        onChange(option.value);
      });
      group.append(button);
    }
    wrap.append(group);
  }
  return wrap;
}

function syncControl(wrap, param, value) {
  const input = wrap.querySelector?.("input, select");
  if (param.kind === "toggle" && input) input.checked = Boolean(value);
  else if (input) input.value = String(value);
  const output = wrap.querySelector?.("output");
  if (output) output.textContent = String(value);
  for (const button of wrap.querySelectorAll?.("button") ?? []) button.setAttribute("aria-pressed", String(button.dataset.value === String(value)));
}

/** A figure with the drawn spec and its controls; moving a control redraws from data only. */
export function renderVisual(spec, {translate = (key) => key, canvas} = {}) {
  const figure = document.createElement("figure");
  figure.className = "note-visual";
  const svg = document.createElementNS(SVG, "svg");
  // The drawing area: the spec's, grown (never shrunk) to whatever a state draws past its edges.
  const box = (spec.viewBox || [0, 0, 400, 240]).map(Number);
  const frame = () => {
    svg.setAttribute("viewBox", box.join(" "));
    // On wide screens a small illustration is not blown up past 1.6× its logical size.
    if (svg.style) svg.style.maxWidth = `${Math.round(1.6 * box[2])}px`;
  };
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", spec.title || spec.description || translate("visual.label"));
  const controls = {};
  const cache = {};
  const labels = Object.fromEntries((spec.params || []).filter((param) => Array.isArray(param.options)).map((param) => [param.id, param.options]));
  const inputs = {};
  const act = (action) => {
    const id = action.toggle ?? action.set;
    if (!Object.hasOwn(controls, id)) return;
    controls[id] = action.toggle !== undefined ? (controls[id] ? 0 : 1) : Number(action.value);
    inputs[id]?.(controls[id]);
    redraw();
  };
  const redraw = () => {
    svg.replaceChildren();
    const defs = document.createElementNS(SVG, "defs");
    const marker = document.createElementNS(SVG, "marker");
    for (const [key, value] of Object.entries({id: "odyssey-visual-arrow", viewBox: "0 0 10 10", refX: "9", refY: "5", markerUnits: "userSpaceOnUse", markerWidth: "10", markerHeight: "10", orient: "auto-start-reverse"})) marker.setAttribute(key, value);
    const tip = document.createElementNS(SVG, "path");
    tip.setAttribute("d", "M0 0 L10 5 L0 10 z");
    tip.setAttribute("fill", colour("ink"));
    marker.append(tip);
    defs.append(marker);
    svg.append(defs);
    let values;
    try { values = computeValues(spec, controls); } catch { values = {}; }
    const count = {n: 0};
    const place = {layout: [], offset: [0, 0], turned: false};
    for (const element of spec.elements || []) {
      try { draw(svg, element, values, cache, count, act, labels, place); } catch { /* one undrawable element is skipped */ }
    }
    let extent = null;
    try { extent = arrange(svg, place.layout, canvas === undefined ? themeCanvas() : canvas); } catch { /* legibility is best effort; the drawing stays */ }
    if (extent) {
      const margin = 4;
      const x0 = Math.min(box[0], extent.x0 - margin); const y0 = Math.min(box[1], extent.y0 - margin);
      const x1 = Math.max(box[0] + box[2], extent.x1 + margin); const y1 = Math.max(box[1] + box[3], extent.y1 + margin);
      // Only content past an edge grows the area; a margin alone never does.
      if (extent.x0 < box[0] || extent.y0 < box[1] || extent.x1 > box[0] + box[2] || extent.y1 > box[1] + box[3]) box.splice(0, 4, x0, y0, x1 - x0, y1 - y0);
    }
    frame();
  };
  figure.append(svg);
  if ((spec.params || []).length) {
    const panel = document.createElement("div");
    panel.className = "visual-controls";
    for (const param of spec.params) {
      controls[param.id] = param.kind === "toggle" ? (param.value ? 1 : 0) : param.value;
      if (param.kind === "state") continue; // changed only by the visual's own actions
      const shown = control(param, controls[param.id], (value) => { controls[param.id] = value; redraw(); }, translate);
      inputs[param.id] = (value) => syncControl(shown, param, value);
      panel.append(shown);
    }
    if (panel.children.length) figure.append(panel);
  }
  if (spec.title || spec.description) {
    const caption = document.createElement("figcaption");
    caption.textContent = [spec.title, spec.description].filter(Boolean).join(" — ");
    figure.append(caption);
  }
  if (spec.origin === "iris") {
    // What Iris draws is an illustration she made, not data from the person's notes.
    const origin = document.createElement("p");
    origin.className = "visual-origin";
    origin.textContent = translate("visual.illustrative");
    figure.append(origin);
  }
  redraw();
  return figure;
}
