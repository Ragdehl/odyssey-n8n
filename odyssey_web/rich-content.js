// Rich blocks of a note body or a thread (Quirón v1, 28/12/2026): code, tables, images, link
// cards, Iris visuals and saved Iris charts. Every value is placed with textContent or a safe
// attribute; images come only as data: URLs Core attached, so the page never loads a third party.
import {renderInsightsChart} from "./insights-chart.js";
import {renderVisual} from "./visual.js";

export const RICH_KINDS = new Set(["code", "table", "image", "link_card", "visual", "iris_snapshot"]);
const SAFE_IMAGE = /^data:image\/(png|jpeg|webp|gif|svg\+xml);base64,[A-Za-z0-9+/=]+$/;

function safeUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

function code(data, translate) {
  const figure = document.createElement("figure");
  figure.className = "note-code";
  if (data.language) {
    const label = document.createElement("figcaption");
    label.textContent = data.language === "mermaid" ? translate("rich.mermaid") : data.language;
    figure.append(label);
  }
  const pre = document.createElement("pre");
  const element = document.createElement("code");
  element.textContent = data.text || "";
  pre.append(element);
  figure.append(pre);
  return figure;
}

function table(data) {
  const wrap = document.createElement("div");
  wrap.className = "note-table";
  const element = document.createElement("table");
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const cell of data.header || []) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = cell;
    headRow.append(th);
  }
  head.append(headRow);
  const body = document.createElement("tbody");
  for (const row of data.rows || []) {
    const tr = document.createElement("tr");
    for (const cell of row) {
      const td = document.createElement("td");
      td.textContent = cell;
      tr.append(td);
    }
    body.append(tr);
  }
  element.append(head, body);
  wrap.append(element);
  return wrap;
}

function image(data, translate) {
  const figure = document.createElement("figure");
  figure.className = "note-image";
  if (typeof data.src === "string" && SAFE_IMAGE.test(data.src)) {
    const img = document.createElement("img");
    img.src = data.src;
    img.alt = data.alt || "";
    img.loading = "lazy";
    img.decoding = "async";
    figure.append(img);
  } else {
    const missing = document.createElement("p");
    missing.className = "note-image-missing";
    missing.textContent = translate("rich.imageUnavailable");
    figure.append(missing);
  }
  if (data.alt) {
    const caption = document.createElement("figcaption");
    caption.textContent = data.alt;
    figure.append(caption);
  }
  return figure;
}

function linkCard(data, translate) {
  const card = document.createElement("article");
  card.className = "note-link-card";
  const href = safeUrl(data.url);
  if (typeof data.thumbnail_src === "string" && SAFE_IMAGE.test(data.thumbnail_src)) {
    const img = document.createElement("img");
    img.src = data.thumbnail_src;
    img.alt = "";
    img.loading = "lazy";
    card.append(img);
  }
  const text = document.createElement("div");
  text.className = "note-link-card-text";
  const title = document.createElement(href ? "a" : "span");
  title.className = "note-link-card-title";
  title.textContent = data.title || data.url || "";
  if (href) {
    title.href = href;
    title.target = "_blank";
    title.rel = "noopener noreferrer";
  }
  text.append(title);
  if (data.source) {
    const source = document.createElement("span");
    source.className = "note-link-card-source";
    source.textContent = data.source;
    text.append(source);
  }
  if (data.summary) {
    const summary = document.createElement("p");
    summary.textContent = data.summary;
    text.append(summary);
  }
  if ((data.tags || []).length) {
    const tags = document.createElement("ul");
    tags.className = "note-link-card-tags";
    tags.setAttribute("aria-label", translate("rich.tags"));
    for (const tag of data.tags) {
      const item = document.createElement("li");
      item.textContent = tag;
      tags.append(item);
    }
    text.append(tags);
  }
  const url = document.createElement("span");
  url.className = "note-link-card-url";
  url.textContent = data.url || "";
  text.append(url);
  card.append(text);
  return card;
}

function snapshot(data, translate) {
  const figure = renderInsightsChart({chart: data.chart, columns: data.columns, rows: data.rows}, translate);
  figure.classList?.add("note-iris-snapshot");
  if (data.captured_at) {
    const when = document.createElement("p");
    when.className = "note-iris-snapshot-date";
    when.textContent = translate("rich.snapshotAt", {date: data.captured_at.slice(0, 10)});
    figure.append(when);
  }
  return figure;
}

/** The element for one rich block, or null when the kind is not a rich one. */
export function renderRichBlock(block, {translate = (key) => key} = {}) {
  const data = block && block.data;
  if (!data || !RICH_KINDS.has(block.kind)) return null;
  if (block.kind === "code") return code(data, translate);
  if (block.kind === "table") return table(data);
  if (block.kind === "image") return image(data, translate);
  if (block.kind === "link_card") return linkCard(data, translate);
  if (block.kind === "visual") return renderVisual(data.spec, {translate});
  return snapshot(data, translate);
}

const FENCE_LINE = /^ {0,3}(`{3,}|~{3,})\s*([^`\s]*)[^`]*$/;

/** Split thread text into plain text and fenced code, by the same line rules as Core. */
export function threadTextParts(text) {
  const parts = [];
  const lines = String(text ?? "").split("\n");
  let buffer = [];
  let fence = null;
  const flushText = () => { if (buffer.join("\n").trim()) parts.push({kind: "text", text: buffer.join("\n").replace(/^\n+|\n+$/g, "")}); buffer = []; };
  for (const line of lines) {
    if (fence) {
      const closing = line.trim();
      if (closing.length >= fence.marker.length && [...closing].every((char) => char === fence.marker[0])) {
        parts.push({kind: "code", language: fence.language, text: fence.lines.join("\n")});
        fence = null;
      } else fence.lines.push(line);
      continue;
    }
    const match = FENCE_LINE.exec(line);
    if (match) { flushText(); fence = {marker: match[1], language: match[2].toLowerCase(), lines: []}; continue; }
    buffer.push(line);
  }
  if (fence) parts.push({kind: "code", language: fence.language, text: fence.lines.join("\n")});
  flushText();
  return parts;
}

/** A thread message body: plain paragraphs as text, fenced code as code figures. */
function threadVisual(part, translate, save) {
  if (part.language !== "odyssey-visual") return null;
  let spec;
  try { spec = JSON.parse(part.text); } catch { return null; }
  if (!spec || typeof spec !== "object" || Array.isArray(spec) || !Array.isArray(spec.elements)) return null;
  const figure = renderVisual(spec, {translate});
  if (save) figure.append(saveToNoteButton({kind: "visual", data: spec}, {...save, translate}));
  return figure;
}

/** Thread text with fenced code; an ``odyssey-visual`` fence is drawn and can be kept in a note. */
export function renderThreadText(body, text, {translate = (key) => key, save = null} = {}) {
  const parts = threadTextParts(text);
  if (!parts.some((part) => part.kind === "code")) { body.textContent = text; return body; }
  body.replaceChildren();
  for (const part of parts) {
    const visual = part.kind === "code" ? threadVisual(part, translate, save) : null;
    if (visual) body.append(visual);
    else if (part.kind === "code") body.append(code({language: part.language, text: part.text}, translate));
    else { const p = document.createElement("p"); p.textContent = part.text; body.append(p); }
  }
  return body;
}

// Quirón v1 (28/12/2026): what the person adds to a note by hand. The page only collects what the
// person writes or uploads; Core checks the shape and inserts it exactly (with undo).
const MAX_UPLOAD = 680_000;

function field(documentImpl, labelText, input) {
  const label = documentImpl.createElement("label");
  label.className = "rich-composer-field";
  const caption = documentImpl.createElement("span");
  caption.textContent = labelText;
  label.append(caption, input);
  return label;
}

function input(documentImpl, name, type = "text", max = 300) {
  const element = documentImpl.createElement(type === "textarea" ? "textarea" : "input");
  if (type !== "textarea") element.type = type;
  element.name = name;
  if (max) element.maxLength = max;
  return element;
}

/** Read a file as base64 (without the data: prefix). */
export async function fileBase64(file) {
  const buffer = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let index = 0; index < buffer.length; index += 0x8000) binary += String.fromCharCode(...buffer.subarray(index, index + 0x8000));
  return globalThis.btoa(binary);
}

/** A raster photo shrunk in the page until it fits the upload bound; SVG and small files as they are. */
export async function uploadPayload(file, {createBitmap = globalThis.createImageBitmap, documentImpl = globalThis.document} = {}) {
  const type = String(file?.type || "");
  if (type === "image/svg+xml" || (file.size <= MAX_UPLOAD && /^image\/(png|jpeg|webp|gif)$/.test(type))) {
    return {media_type: type, data_base64: await fileBase64(file)};
  }
  if (!/^image\//.test(type) || typeof createBitmap !== "function") throw new Error("ASSET_UNSUPPORTED");
  const bitmap = await createBitmap(file);
  for (const side of [2048, 1600, 1200, 900]) {
    const scale = Math.min(1, side / Math.max(bitmap.width, bitmap.height));
    const canvas = documentImpl.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale); canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/webp", 0.82));
    if (blob && blob.size <= MAX_UPLOAD) return {media_type: "image/webp", data_base64: await fileBase64(blob)};
  }
  throw new Error("ASSET_TOO_LARGE");
}

/**
 * The «add to this note» panel: a link card, an image or SVG, or code. ``onSubmit`` receives
 * ``{kind, data}`` (an image arrives as ``{kind: "image", file, alt}`` for the caller to upload);
 * ``onPreview(url)`` is optional and may return ``{title, source, kind, thumbnail, thumbnail_src}``.
 */
export function richComposer({translate = (key) => key, onSubmit, onPreview = null, onCancel = null, documentImpl = globalThis.document, kind: initialKind = "link_card"} = {}) {
  const form = documentImpl.createElement("form");
  form.className = "rich-composer";
  const kind = documentImpl.createElement("select");
  kind.name = "kind";
  // An Iris visual is never typed as JSON here (#187, 31/12/2026): the person asks Iris in words.
  for (const value of ["link_card", "image", "code"]) {
    const option = documentImpl.createElement("option");
    option.value = value; option.textContent = translate(`richAdd.kind.${value}`);
    kind.append(option);
  }
  kind.value = ["link_card", "image", "code"].includes(initialKind) ? initialKind : "link_card";
  const fields = {
    url: input(documentImpl, "url", "url", 2000), title: input(documentImpl, "title"),
    source: input(documentImpl, "source", "text", 120), summary: input(documentImpl, "summary", "textarea", 1200),
    tags: input(documentImpl, "tags", "text", 300), file: input(documentImpl, "file", "file", 0),
    alt: input(documentImpl, "alt"), language: input(documentImpl, "language", "text", 30),
    code: input(documentImpl, "code", "textarea", 20000),
  };
  fields.file.accept = "image/png,image/jpeg,image/webp,image/gif,image/svg+xml";
  let thumbnail = null;
  const preview = documentImpl.createElement("button");
  preview.type = "button"; preview.className = "gaia-secondary"; preview.textContent = translate("richAdd.preview");
  preview.hidden = typeof onPreview !== "function";
  const note = documentImpl.createElement("p"); note.className = "rich-composer-note";
  preview.addEventListener("click", async () => {
    preview.disabled = true;
    try {
      const found = await onPreview(fields.url.value.trim());
      if (found?.available) {
        if (found.title && !fields.title.value) fields.title.value = found.title;
        if (found.source && !fields.source.value) fields.source.value = found.source;
        thumbnail = found.thumbnail || null;
        note.textContent = translate(thumbnail ? "richAdd.previewThumb" : "richAdd.previewTitle");
      } else note.textContent = translate("richAdd.previewNone");
    } catch { note.textContent = translate("richAdd.previewNone"); }
    preview.disabled = false;
  });
  const groups = {
    link_card: [field(documentImpl, translate("richAdd.url"), fields.url), preview, field(documentImpl, translate("richAdd.title"), fields.title),
      field(documentImpl, translate("richAdd.source"), fields.source), field(documentImpl, translate("richAdd.summary"), fields.summary),
      field(documentImpl, translate("richAdd.tags"), fields.tags)],
    image: [field(documentImpl, translate("richAdd.file"), fields.file), field(documentImpl, translate("richAdd.alt"), fields.alt)],
    code: [field(documentImpl, translate("richAdd.language"), fields.language), field(documentImpl, translate("richAdd.code"), fields.code)],
  };
  const body = documentImpl.createElement("div"); body.className = "rich-composer-body";
  const show = () => { body.replaceChildren(...groups[kind.value]); note.textContent = kind.value === "link_card" ? translate("richAdd.linkHint") : ""; };
  kind.addEventListener("change", show);
  const actions = documentImpl.createElement("div"); actions.className = "rich-composer-actions";
  const save = documentImpl.createElement("button"); save.type = "submit"; save.textContent = translate("richAdd.save");
  const cancel = documentImpl.createElement("button"); cancel.type = "button"; cancel.className = "gaia-secondary"; cancel.textContent = translate("richAdd.cancel");
  cancel.addEventListener("click", () => onCancel?.());
  actions.append(save, cancel);
  form.addEventListener("submit", (event) => {
    event.preventDefault?.();
    if (kind.value === "link_card") {
      const data = {url: fields.url.value.trim()};
      for (const key of ["title", "source", "summary"]) if (fields[key].value.trim()) data[key] = fields[key].value.trim();
      const tags = fields.tags.value.split(",").map((tag) => tag.trim()).filter(Boolean);
      if (tags.length) data.tags = tags;
      if (thumbnail) data.thumbnail = thumbnail;
      onSubmit({kind: "link_card", data});
    } else if (kind.value === "image") {
      onSubmit({kind: "image", file: fields.file.files?.[0] ?? null, alt: fields.alt.value.trim()});
    } else {
      onSubmit({kind: "code", data: {language: fields.language.value.trim(), text: fields.code.value}});
    }
  });
  form.append(field(documentImpl, translate("richAdd.what"), kind), body, note, actions);
  show();
  return form;
}

/**
 * Save one block into a note the person picks (Quirón v1): an Iris chart or a visual from a thread
 * or the board. ``request(operation, payload)`` is the Notes transport. Nothing is written until
 * the person picks a note; the insert is the same exact, undoable ``insert_rich_block``.
 */
export function saveToNotePanel(block, {request, translate = (key) => key, documentImpl = globalThis.document, onDone = null, suggest = null} = {}) {
  const panel = documentImpl.createElement("div");
  panel.className = "rich-save-panel";
  const search = documentImpl.createElement("input");
  search.type = "search"; search.name = "note-search"; search.maxLength = 200;
  search.setAttribute("aria-label", translate("richSave.search"));
  search.placeholder = translate("richSave.search");
  const results = documentImpl.createElement("ul"); results.className = "rich-save-results";
  const message = documentImpl.createElement("p"); message.className = "rich-composer-note";
  let generation = 0;
  const pick = async (item, button) => {
    button.disabled = true;
    try {
      const detail = await request("detail", {note_id: item.id});
      if (!detail?.mutation) throw new Error("NOT_EDITABLE");
      const bytes = new Uint8Array(16); globalThis.crypto?.getRandomValues?.(bytes);
      const requestId = `rich-${[...bytes].map((value) => value.toString(16).padStart(2, "0")).join("") || Date.now()}`;
      const result = await request("insert_rich_block", {note_id: item.id, block, expected_revision: detail.mutation.revision,
        expected_source_hash: detail.mutation.source_hash, request_id: requestId});
      message.textContent = translate("richSave.saved", {name: item.name});
      results.replaceChildren();
      if (suggested) suggested.hidden = true;
      if (item.offerOpen) {
        // Back to the note the request came from, where the block can be moved like any other.
        const open = documentImpl.createElement("button");
        open.type = "button"; open.className = "gaia-secondary rich-save-open"; open.textContent = translate("richSave.openNote");
        open.addEventListener("click", () => documentImpl.dispatchEvent?.(new CustomEvent("odyssey:open-note", {detail: {note_id: item.id}})));
        panel.append(open);
      }
      onDone?.({note_id: item.id, block_id: result?.details?.block_id});
    } catch {
      button.disabled = false;
      message.textContent = translate("richSave.error");
    }
  };
  const find = async () => {
    const mine = ++generation;
    const text = search.value.trim();
    if (!text) { results.replaceChildren(); return; }
    try {
      const page = await request("query", {query: text, filters: [], page_size: 8});
      if (mine !== generation) return;
      results.replaceChildren(...(page?.items ?? []).map((item) => {
        const li = documentImpl.createElement("li");
        const button = documentImpl.createElement("button");
        button.type = "button"; button.textContent = item.name; button.className = "rich-save-pick";
        button.addEventListener("click", () => void pick(item, button));
        li.append(button);
        return li;
      }));
      if (!page?.items?.length) message.textContent = translate("richSave.none");
      else message.textContent = "";
    } catch { message.textContent = translate("richSave.error"); }
  };
  search.addEventListener("input", () => void find());
  // A thread opened from a note (e.g. «Crear con Iris» in its content) offers that note first:
  // the same insert, at the end of its content, after the person has seen the result.
  const origin = typeof suggest === "function" ? suggest() : suggest;
  let suggested = null;
  if (origin && typeof origin.note_id === "string" && typeof origin.name === "string") {
    suggested = documentImpl.createElement("button");
    suggested.type = "button"; suggested.className = "rich-save-suggested";
    suggested.textContent = translate("richSave.toOrigin", {name: origin.name});
    suggested.addEventListener("click", () => void pick({id: origin.note_id, name: origin.name, offerOpen: true}, suggested));
    panel.append(suggested);
  }
  panel.append(search, results, message);
  return panel;
}

/** A «save to a note» toggle placed under a chart or visual. */
export function saveToNoteButton(block, options = {}) {
  const documentImpl = options.documentImpl ?? globalThis.document;
  const translate = options.translate ?? ((key) => key);
  const wrap = documentImpl.createElement("div");
  wrap.className = "rich-save";
  const toggle = documentImpl.createElement("button");
  toggle.type = "button"; toggle.className = "gaia-secondary rich-save-toggle"; toggle.textContent = translate("richSave.open");
  let panel = null;
  toggle.addEventListener("click", () => {
    if (panel) { panel.remove?.(); panel = null; return; }
    panel = saveToNotePanel(block, options);
    wrap.append(panel);
    (panel.querySelector?.(".rich-save-suggested") ?? panel.querySelector?.("input"))?.focus?.();
  });
  wrap.append(toggle);
  return wrap;
}

// --- Photos in Hermes messages (#188) ---------------------------------------------------------
//
// Kept in this module (already served) so no new public route is needed: pick from the camera or the gallery, see them before sending,
// remove any, and show them in the thread and inside the facts they were recorded with.
//
// A photo is uploaded once when picked (the page shrinks it; Core re-encodes it to WebP without
// metadata and stores it by the hash of its bytes), so only its stable name travels with the
// message. Removing a photo before sending only drops that name. Sources are read in batches
// through the notes endpoint and cached for the page.

export const MAX_PHOTOS = 4;
const PHOTO_NAME = /^[0-9a-f]{24}\.webp$/;
const INLINE_PHOTO = /!\[([^\]\n]{0,300})\]\(assets\/([0-9a-f]{24}\.webp)\)/g;

let fetchSources = null;
const sources = new Map();
const waiting = new Map();
let scheduled = false;

/** How the page reads stored photos: ``fetcher(names)`` resolves to ``{name: src}``. */
export function configurePhotoSources(fetcher) {
  fetchSources = typeof fetcher === "function" ? fetcher : null;
}

function flush() {
  scheduled = false;
  const names = [...waiting.keys()].filter(name => !sources.has(name)).slice(0, 16);
  if (!names.length || !fetchSources) return;
  const pending = new Map(names.map(name => [name, waiting.get(name)]));
  for (const name of names) waiting.delete(name);
  Promise.resolve(fetchSources(names)).then((found) => {
    for (const [name, images] of pending) {
      const src = found?.[name];
      if (typeof src !== "string" || !src.startsWith("data:image/")) continue;
      sources.set(name, src);
      for (const image of images) image.src = src;
    }
  }, () => {}).finally(() => { if (waiting.size) schedule(); });
}

function schedule() {
  if (scheduled) return;
  scheduled = true;
  queueMicrotask(flush);
}

/** One stored photo as an image whose source is read when needed. */
export function photoElement(name, {alt = "", documentImpl = globalThis.document, className = "photo"} = {}) {
  const image = documentImpl.createElement("img");
  image.className = className;
  image.alt = alt;
  image.loading = "lazy";
  image.decoding = "async";
  image.dataset.asset = name;
  if (sources.has(name)) image.src = sources.get(name);
  else {
    waiting.set(name, [...(waiting.get(name) ?? []), image]);
    schedule();
  }
  return image;
}

/** Text that may carry ``![alt](assets/<photo>)`` (a fact with its photos): text and images. */
export function appendTextWithPhotos(parent, text, documentImpl = globalThis.document) {
  const value = String(text ?? "");
  let last = 0;
  for (const match of value.matchAll(INLINE_PHOTO)) {
    if (match.index > last) parent.append(documentImpl.createTextNode(value.slice(last, match.index)));
    parent.append(photoElement(match[2], {alt: match[1], documentImpl, className: "photo photo-inline"}));
    last = match.index + match[0].length;
  }
  if (last < value.length) parent.append(documentImpl.createTextNode(value.slice(last)));
}

// The inline Markdown a person writes in a note's content (#187, 31/12/2026): **bold**, *italic*
// or _italic_, `code` and [text](https://…). Each part is placed with textContent; a link opens
// only http(s), in a new tab. Anything else stays literal, as it is stored.
const INLINE_MARKDOWN = /\*\*([^*\n]+?)\*\*|`([^`\n]+)`|(?<!!)\[([^\]\n]+)\]\((https?:\/\/[^\s()]+)\)|(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])|(?<![\w])_(?!\s)([^_\n]+?)(?<!\s)_(?!\w)/g;

export function appendInlineMarkdown(parent, text, documentImpl = globalThis.document) {
  const value = String(text ?? "");
  let last = 0;
  for (const match of value.matchAll(INLINE_MARKDOWN)) {
    if (match.index > last) appendTextWithPhotos(parent, value.slice(last, match.index), documentImpl);
    const [, bold, code, label, url, starred, underscored] = match;
    let element;
    if (bold !== undefined) { element = documentImpl.createElement("strong"); element.textContent = bold; }
    else if (code !== undefined) { element = documentImpl.createElement("code"); element.textContent = code; }
    else if (label !== undefined) {
      element = documentImpl.createElement("a");
      element.href = url; element.target = "_blank"; element.rel = "noopener noreferrer";
      element.className = "note-text-link";
      element.textContent = label;
    } else { element = documentImpl.createElement("em"); element.textContent = starred ?? underscored; }
    parent.append(element);
    last = match.index + match[0].length;
  }
  if (last < value.length) appendTextWithPhotos(parent, value.slice(last), documentImpl);
}

/** The photos sent with a message, under its text. */
export function messagePhotos(names, {documentImpl = globalThis.document, alt = ""} = {}) {
  const valid = (Array.isArray(names) ? names : []).filter(name => typeof name === "string" && PHOTO_NAME.test(name));
  if (!valid.length) return null;
  const strip = documentImpl.createElement("div");
  strip.className = "message-photos";
  for (const name of valid) strip.append(photoElement(name, {alt, documentImpl, className: "photo message-photo"}));
  return strip;
}

const SVG_NS = "http://www.w3.org/2000/svg";
const ATTACH_SOURCES = Object.freeze([
  {key: "camera", accept: "image/*", capture: true},
  {key: "gallery", accept: "image/*", capture: false},
]);

/** A paperclip, drawn inline (the page's CSP allows no external image for it). */
function attachIcon(documentImpl) {
  if (typeof documentImpl.createElementNS !== "function") return null;
  const svg = documentImpl.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.setAttribute("class", "attach-icon");
  const path = documentImpl.createElementNS(SVG_NS, "path");
  path.setAttribute("d", "M20.5 11.6 12.3 19.8a5 5 0 0 1-7.1-7.1l8.6-8.6a3.4 3.4 0 0 1 4.8 4.8l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9");
  path.setAttribute("fill", "none");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", "1.9");
  path.setAttribute("stroke-linecap", "round");
  path.setAttribute("stroke-linejoin", "round");
  svg.append(path);
  return svg;
}

/**
 * The composer's photo controls: one attach icon whose menu offers the camera and the gallery,
 * and a tray of previews, each with a remove button. ``upload(file)`` stores one photo and
 * resolves to its name.
 */
export function photoComposer({upload, translate = (key) => key, documentImpl = globalThis.document, onChange = () => {}} = {}) {
  const items = [];
  const controls = documentImpl.createElement("div");
  controls.className = "photo-controls";
  const tray = documentImpl.createElement("div");
  tray.className = "photo-tray";
  tray.hidden = true;
  const status = documentImpl.createElement("p");
  status.className = "photo-status";
  status.setAttribute("role", "status");
  status.hidden = true;

  const say = (key) => { status.textContent = key ? translate(key) : ""; status.hidden = !key; };
  const paint = () => {
    tray.replaceChildren();
    for (const item of items) {
      const cell = documentImpl.createElement("figure");
      cell.className = "photo-preview" + (item.name ? "" : " is-uploading");
      if (item.name) cell.dataset.asset = item.name;
      const image = documentImpl.createElement("img");
      image.alt = translate("photo.alt");
      if (item.preview) image.src = item.preview;
      const remove = documentImpl.createElement("button");
      remove.type = "button";
      remove.className = "photo-remove";
      remove.textContent = "×";
      remove.setAttribute("aria-label", translate("photo.remove"));
      remove.title = translate("photo.remove");
      remove.addEventListener("click", () => {
        const index = items.indexOf(item);
        if (index >= 0) items.splice(index, 1);
        if (item.preview?.startsWith("blob:")) globalThis.URL?.revokeObjectURL?.(item.preview);
        say("");
        paint();
      });
      cell.append(image, remove);
      tray.append(cell);
    }
    tray.hidden = !items.length;
    onChange(items.length);
  };

  const add = async (files) => {
    for (const file of [...(files ?? [])]) {
      if (items.length >= MAX_PHOTOS) { say("photo.limit"); break; }
      if (!/^image\//.test(String(file?.type || ""))) { say("photo.unsupported"); continue; }
      const item = {name: null, preview: globalThis.URL?.createObjectURL?.(file) ?? ""};
      items.push(item);
      paint();
      try {
        item.name = await upload(file);
        if (!PHOTO_NAME.test(String(item.name))) throw new Error("ASSET_INVALID");
        if (items.includes(item) && items.some(other => other !== item && other.name === item.name)) items.splice(items.indexOf(item), 1);
      } catch {
        const index = items.indexOf(item);
        if (index >= 0) items.splice(index, 1);
        say("photo.failed");
      }
      paint();
    }
  };

  // One attach control (#188 feedback): an icon that opens a small menu of sources. A future
  // source (documents) is one more entry in ATTACH_SOURCES.
  const toggle = documentImpl.createElement("button");
  toggle.type = "button";
  toggle.className = "attach-toggle";
  toggle.setAttribute("aria-label", translate("attach.label"));
  toggle.title = translate("attach.label");
  toggle.setAttribute("aria-haspopup", "true");
  toggle.setAttribute("aria-expanded", "false");
  const icon = attachIcon(documentImpl);
  if (icon) toggle.append(icon);
  const menu = documentImpl.createElement("div");
  menu.className = "attach-menu";
  menu.setAttribute("role", "group");
  menu.setAttribute("aria-label", translate("attach.menu"));
  menu.hidden = true;
  const setOpen = (open) => {
    menu.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open) [...(menu.children ?? [])].find((node) => node.tagName?.toLowerCase() === "button")?.focus?.();
  };
  toggle.addEventListener("click", () => setOpen(menu.hidden));
  controls.addEventListener?.("keydown", (event) => {
    if (event.key === "Escape" && !menu.hidden) { setOpen(false); toggle.focus?.(); }
  });
  controls.addEventListener?.("focusout", (event) => {
    if (event.relatedTarget && !controls.contains?.(event.relatedTarget)) setOpen(false);
  });
  const fields = [];
  for (const source of ATTACH_SOURCES) {
    const field = documentImpl.createElement("input");
    field.type = "file";
    field.accept = source.accept;
    field.hidden = true;
    if (source.capture) field.setAttribute("capture", "environment"); else field.multiple = true;
    field.addEventListener("change", () => { void add(field.files); field.value = ""; });
    const item = documentImpl.createElement("button");
    item.type = "button";
    item.className = `photo-pick photo-${source.key}`;
    item.textContent = translate(`photo.${source.key}Label`);
    item.addEventListener("click", () => { setOpen(false); field.click(); });
    menu.append(item);
    fields.push(field);
  }
  controls.append(toggle, menu, ...fields);

  return {
    controls, tray, status, add,
    /** Names of the photos ready to send, in the order they were picked. */
    names: () => items.filter(item => item.name).map(item => item.name),
    busy: () => items.some(item => !item.name),
    count: () => items.length,
    say,
    clear() {
      for (const item of items.splice(0)) if (item.preview?.startsWith("blob:")) globalThis.URL?.revokeObjectURL?.(item.preview);
      say("");
      paint();
    },
  };
}

/**
 * The note's content as a notebook (#187, Edgar's mobile review of 31/12/2026).
 *
 * Blocks in order: text, headings, images, links, code (shown, never run) and Iris visuals. A
 * block can be inserted above, between or below the others, edited, moved or removed; everything
 * is saved in one exact `edit_note_content` change (revision/hash guard, vault history, undo).
 * Storage stays the note's Markdown: text blocks are Markdown, headings are `##`, rich blocks
 * are the same fenced blocks `insert_rich_block` writes, checked by Core with the same rules.
 *
 * «@» mentions: typing @ and a name lists existing notes from the ordinary notes query (the same
 * one the reference pickers use, with its permissions). Choosing one writes `[[@<id>|Name]]`,
 * which Core turns into the stable wikilink it already writes for fact references, so backlinks
 * see it. Nothing chosen means the text stays literal. No AI call and no other reference store.
 */
const HEADING = /^(#{2,6}) (\S.*)$/;
const WIKILINK = /\[\[([^\]|\n]+)(?:\|([^\]\n]*))?\]\]/g;
const RICH_PREVIEW_KINDS = ["image", "code", "link_card", "visual", "iris_snapshot"];
const MENTION_QUERY = /(^|[\s(])@([^\s@[\]|]{0,40})$/;

function button(documentImpl, className, text, action) {
  const element = documentImpl.createElement("button");
  element.type = "button";
  element.className = className;
  element.textContent = text;
  element.addEventListener("click", action);
  return element;
}

/** Editable text with its links shown as «@Name»; `mentions` maps each shown label back. */
export function mentionDisplay(markdown) {
  const mentions = new Map();
  const text = markdown.replace(WIKILINK, (whole, target, label) => {
    const shown = (label ?? target).trim();
    if (!shown || (mentions.has(shown) && mentions.get(shown) !== whole)) return whole;
    mentions.set(shown, whole);
    return `@${shown}`;
  });
  return {text, mentions};
}

/** The Markdown to save: every «@Label» the person kept goes back to its link or mention. */
export function mentionMarkdown(text, mentions) {
  let result = text;
  for (const [label, token] of [...mentions].sort((a, b) => b[0].length - a[0].length)) {
    result = result.split(`@${label}`).join(token);
  }
  return result;
}

/**
 * «@» autocomplete on a textarea. `search(query)` returns notes `{id, name, type, typeLabel,
 * detail}`; choosing one replaces «@query» by «@Name» and records the mention for this row.
 */
export function attachMentions(area, {documentImpl, search, translate: t, mentions, onChange = () => {}, onInput = onChange}) {
  const list = documentImpl.createElement("ul");
  list.className = "note-mention-list";
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", t("editorial.mentionList"));
  list.hidden = true;
  let items = [];
  let active = 0;
  let generation = 0;
  let timer = null;
  const close = () => { list.hidden = true; items = []; area.setAttribute("aria-expanded", "false"); };
  const pending = () => MENTION_QUERY.exec(area.value.slice(0, area.selectionEnd ?? area.value.length));
  const pick = (item) => {
    const match = pending();
    if (!match) return close();
    const end = area.selectionEnd ?? area.value.length;
    const start = end - match[2].length - 1;
    let label = item.name;
    const token = `[[@${item.id}|${item.name}]]`;
    // Two different notes with the same name in one text block: the label says which.
    if (mentions.has(label) && mentions.get(label) !== token) label = `${item.name} (${item.typeLabel || item.type})`;
    mentions.set(label, token.replace(`|${item.name}]]`, `|${label}]]`));
    area.value = `${area.value.slice(0, start)}@${label} ${area.value.slice(end)}`;
    const caret = start + label.length + 2;
    area.setSelectionRange?.(caret, caret);
    close();
    onChange();
    area.focus?.();
  };
  const paint = () => {
    list.replaceChildren(...items.map((item, index) => {
      const option = documentImpl.createElement("li");
      option.className = "note-mention-option";
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", String(index === active));
      option.dataset.noteId = item.id;
      const name = documentImpl.createElement("span");
      name.className = "note-mention-name";
      name.textContent = item.name;
      const meta = documentImpl.createElement("small");
      meta.className = "note-mention-meta";
      meta.textContent = [item.typeLabel || item.type, item.detail].filter(Boolean).join(" · ");
      option.append(name, meta);
      // Keep the textarea focused on touch and mouse: choose on press.
      option.addEventListener("mousedown", (event) => event.preventDefault?.());
      option.addEventListener("click", () => pick(item));
      return option;
    }));
    list.hidden = !items.length;
    area.setAttribute("aria-expanded", String(!list.hidden));
  };
  area.setAttribute("aria-autocomplete", "list");
  const lookup = () => {
    const match = pending();
    clearTimeout(timer);
    if (!match) return close();
    const current = ++generation;
    timer = setTimeout(async () => {
      let found = [];
      try { found = await search(match[2]); } catch { found = []; }
      if (current !== generation) return;
      items = found.slice(0, 6);
      active = 0;
      paint();
    }, 180);
  };
  area.addEventListener("input", () => { onInput(); lookup(); });
  // The toolbar's «@» writes the sign and opens the same list.
  list.lookup = lookup;
  area.addEventListener("keydown", (event) => {
    if (list.hidden || !items.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault?.();
      active = (active + (event.key === "ArrowDown" ? 1 : items.length - 1)) % items.length;
      paint();
    } else if (event.key === "Enter" || event.key === "Tab") {
      event.preventDefault?.();
      pick(items[active]);
    } else if (event.key === "Escape") {
      event.preventDefault?.();
      close();
    }
  });
  area.addEventListener("blur", () => setTimeout(close, 150));
  return list;
}

function rowsFrom(value, historyStart) {
  const previews = [];
  let history = false;
  for (const block of value.body_blocks ?? []) {
    if (historyStart(block) || (block.kind === "list_item" && block.fact_locator)) history = true;
    if (!history && RICH_PREVIEW_KINDS.includes(block.kind)) previews.push(block);
  }
  let richIndex = 0;
  return (value.editorial ?? []).map((block) => {
    if (block.kind === "text") {
      const heading = HEADING.exec(block.text ?? "");
      const single = heading && !block.text.includes("\n");
      const source = single ? heading[2] : block.text ?? "";
      const {text, mentions} = mentionDisplay(source);
      return {key: block.key, kind: single ? "heading" : "text", level: single ? heading[1] : null,
        text, original: text, mentions};
    }
    const preview = previews[richIndex++] ?? null;
    if (block.kind === "code") {
      const code = preview?.data?.text ?? "";
      const language = preview?.data?.language ?? "";
      return {key: block.key, kind: "code", text: code, original: code, language, originalLanguage: language, preview, editable: Boolean(preview)};
    }
    return {key: block.key, kind: block.kind, preview};
  });
}

/** The ordered items `edit_note_content` takes, from the notebook's rows. */
export function notebookItems(rows) {
  const items = [];
  for (const row of rows) {
    if (row.kind === "text" || row.kind === "heading") {
      if (!row.text.trim()) continue;
      const unchanged = row.key && row.text === row.original;
      if (unchanged) { items.push({keep: row.key}); continue; }
      const markdown = mentionMarkdown(row.kind === "heading" ? row.text.replace(/\s*\n\s*/g, " ").trim() : row.text, row.mentions);
      items.push({text: row.kind === "heading" ? `${row.level || "##"} ${markdown}` : markdown});
    } else if (row.kind === "code" && row.editable !== false) {
      if (!row.text.trim()) continue;
      if (row.key && row.text === row.original && row.language === row.originalLanguage) items.push({keep: row.key});
      else items.push({block: {kind: "code", data: {language: row.language.trim(), text: row.text}}});
    } else if (row.block) items.push({block: row.block});
    else if (row.key) items.push({keep: row.key});
  }
  return items;
}

// The formatting bar of a text block (#187, 31/12/2026): only what the content's read mode draws
// (bold, italic, `##` headings, `-` lists, inline code, http(s) links) and «@» mentions. Markdown
// has no underline and the notes never store HTML, so there is no underline button.
const FORMATS = Object.freeze([
  {kind: "bold", glyph: "B"}, {kind: "italic", glyph: "I"}, {kind: "heading", glyph: "H"},
  {kind: "list", glyph: "•"}, {kind: "code", glyph: "</>"}, {kind: "link", icon: "link"}, {kind: "mention", glyph: "@"},
]);

/** Replace [start, end) of a textarea, through the browser's own editing when it can (its undo). */
function replaceRange(area, documentImpl, start, end, text, selectFrom, selectTo) {
  area.focus?.();
  area.setSelectionRange?.(start, end);
  let native = false;
  try {
    native = documentImpl.activeElement === area && typeof documentImpl.execCommand === "function"
      && documentImpl.execCommand("insertText", false, text) && area.value.slice(start, start + text.length) === text;
  } catch { native = false; }
  if (!native) area.value = `${area.value.slice(0, start)}${text}${area.value.slice(end)}`;
  area.setSelectionRange?.(start + selectFrom, start + selectTo);
  return native;
}

/** Apply one format to the selection (or the current line) of a text block. */
export function applyFormat(kind, area, {documentImpl = globalThis.document, translate: t = (key) => key, mentions = null} = {}) {
  const value = area.value;
  const from = area.selectionStart ?? value.length;
  const to = area.selectionEnd ?? value.length;
  const selected = value.slice(from, to);
  const wrap = (open, close) => {
    const inner = selected || t("editorial.format.sample");
    return replaceRange(area, documentImpl, from, to, `${open}${inner}${close}`, open.length, open.length + inner.length);
  };
  if (kind === "bold") return wrap("**", "**");
  if (kind === "italic") return wrap("*", "*");
  if (kind === "code") return wrap("`", "`");
  if (kind === "link") {
    const text = `[${selected || t("editorial.format.linkText")}](https://)`;
    return replaceRange(area, documentImpl, from, to, text, text.length - 9, text.length - 1);
  }
  if (kind === "mention") {
    const before = value.slice(0, from);
    const sign = before && !/[\s(]$/.test(before) ? " @" : "@";
    const native = replaceRange(area, documentImpl, from, to, sign, sign.length, sign.length);
    mentions?.lookup?.();
    return native;
  }
  // Headings and lists act on whole lines: a second press removes the mark.
  const lineStart = value.lastIndexOf("\n", Math.max(0, from - 1)) + 1;
  const found = value.indexOf("\n", Math.max(from, to - (to > from && value[to - 1] === "\n" ? 1 : 0)));
  const lineEnd = found < 0 ? value.length : found;
  const lines = value.slice(lineStart, lineEnd).split("\n");
  const mark = kind === "heading" ? "## " : "- ";
  const other = kind === "heading" ? /^(?:[-*+] |\d+[.)] )/ : /^#{2,6} /;
  const marked = kind === "heading" ? /^#{2,6} / : /^(?:[-*+] |\d+[.)] )/;
  const remove = lines.every((line) => !line.trim() || marked.test(line));
  const text = lines.map((line) => !line.trim() ? line : remove ? line.replace(marked, "") : `${mark}${line.replace(other, "").replace(marked, "")}`).join("\n");
  return replaceRange(area, documentImpl, lineStart, lineEnd, text, text.length, text.length);
}

/**
 * The notebook editor. `save(items, status)` sends `edit_note_content`; `upload(file)` stores an
 * image and returns its asset name; `search(query)` lists notes for «@»; `preview(url)` is the
 * existing link preview; `onIris(request)` asks Iris in a thread opened from this note (her
 * existing «@Iris» turn: she draws, the person sees it and keeps it with «Guardar en esta nota»).
 * `start` opens an insertion menu: "empty" adds a first text block.
 *
 * Compact on a phone (31/12/2026): the controls of a block (move, remove, formatting) and the
 * insertion points next to it show only for the block being edited; all stay keyboard-reachable,
 * because focusing a block shows its controls.
 */
export function notebookEditor({value, documentImpl = globalThis.document, translate: t, icon, save, upload, search, preview = null, onCancel, onIris = null, start = null, historyStart = () => false}) {
  const section = documentImpl.createElement("section");
  section.className = "note-notebook note-editorial-editor";
  section.setAttribute("aria-label", t("editorial.title"));
  const rows = rowsFrom(value, historyStart);
  const initial = JSON.stringify(notebookItems(rows));
  const status = documentImpl.createElement("p");
  status.className = "note-editorial-status";
  status.setAttribute("role", "status");
  const list = documentImpl.createElement("ol");
  list.className = "note-editorial-list";
  let menuAt = start === "end" ? rows.length : null;
  let composer = null; // {at, kind}
  let focus = null; // {index, selector}
  let active = null;
  let points = []; let rowItems = []; let rowControls = [];
  const iconButton = (name, label, action) => {
    const element = documentImpl.createElement("button");
    element.type = "button";
    element.className = "icon-action";
    element.setAttribute("aria-label", label);
    element.title = label;
    element.append(icon(name));
    element.addEventListener("click", action);
    return element;
  };
  const shown = (at) => menuAt === at || composer?.at === at || at === rows.length
    || (active === null ? at === 0 : at === active || at === active + 1);
  const refresh = () => {
    points.forEach((point, at) => { point.hidden = !shown(at); });
    rowItems.forEach((item, index) => { item.className = `note-editorial-row${index === active ? " is-active" : ""}`; });
    rowControls.forEach((controls, index) => { for (const part of controls) part.hidden = index !== active; });
  };
  const activate = (index) => { if (active !== index) { active = index; refresh(); } };
  const insert = (at, row) => { rows.splice(at, 0, row); menuAt = null; composer = null; focus = {index: at}; active = at; paint(); };
  const newText = (kind) => ({key: null, kind, level: kind === "heading" ? "##" : null, text: "", original: null, mentions: new Map()});
  const choose = (at, kind) => {
    if (kind === "text" || kind === "heading") insert(at, newText(kind));
    else if (kind === "code") insert(at, {key: null, kind: "code", text: "", original: null, language: "", originalLanguage: null});
    else { composer = {at, kind}; menuAt = null; paint(); }
  };
  const irisRequest = (at) => {
    const form = documentImpl.createElement("form");
    form.className = "note-iris-request";
    const label = documentImpl.createElement("label");
    label.className = "rich-composer-field";
    const caption = documentImpl.createElement("span");
    caption.textContent = t("editorial.iris.label");
    const area = documentImpl.createElement("textarea");
    area.name = "iris-request"; area.maxLength = 2000; area.rows = 3;
    area.className = "note-editorial-text";
    area.placeholder = t("editorial.iris.placeholder");
    label.append(caption, area);
    const hint = documentImpl.createElement("p");
    hint.className = "note-editorial-hint";
    hint.textContent = t("editorial.iris.hint");
    const actions = documentImpl.createElement("div");
    actions.className = "rich-composer-actions";
    const ask = documentImpl.createElement("button");
    ask.type = "submit"; ask.textContent = t("editorial.iris.ask");
    const cancel = button(documentImpl, "gaia-secondary", t("richAdd.cancel"), () => { composer = null; paint(); });
    actions.append(ask, cancel);
    // Said beside the button (mobile report 31/12/2026): the editor's own status sits after the
    // whole editor, out of sight on a phone and under its keyboard, so the button seemed to do
    // nothing. Nothing is saved for the person and nothing they wrote is lost.
    const notice = documentImpl.createElement("p");
    notice.className = "note-iris-notice";
    notice.setAttribute("role", "status");
    notice.hidden = true;
    form.addEventListener("submit", (event) => {
      event.preventDefault?.();
      const request = area.value.trim();
      notice.hidden = true; notice.textContent = "";
      if (!request) { area.focus?.(); return; }
      // The thread replaces this editor: what is not saved yet would be lost, so it is kept.
      if (JSON.stringify(notebookItems(rows)) !== initial) {
        notice.textContent = t("editorial.iris.saveFirst"); notice.hidden = false;
        notice.scrollIntoView?.({block: "nearest"});
        return;
      }
      onIris(request);
    });
    form.append(label, hint, actions, notice);
    focus = null;
    setTimeout(() => area.focus?.(), 0);
    return form;
  };
  const insertPoint = (at) => {
    const wrap = documentImpl.createElement("li");
    wrap.className = "note-notebook-insert";
    if (composer?.at === at) {
      if (composer.kind === "iris") { wrap.append(irisRequest(at)); return wrap; }
      wrap.append(richComposer({translate: t, documentImpl, kind: composer.kind, onPreview: preview,
        onCancel: () => { composer = null; paint(); },
        onSubmit: async (block) => {
          if (block.kind === "image") {
            if (!block.file) { status.textContent = t("richAdd.noFile"); return; }
            status.textContent = t("editorial.uploading");
            try {
              const asset = await upload(block.file);
              insert(at, {key: null, kind: "image", block: {kind: "image", data: {asset, alt: block.alt || ""}}, label: block.alt || block.file.name || ""});
              status.textContent = "";
            } catch { status.textContent = t("richAdd.invalid"); }
            return;
          }
          insert(at, {key: null, kind: block.kind, block, preview: {kind: block.kind, data: block.data}});
        }}));
      return wrap;
    }
    const open = iconButton("plus", t("editorial.insertHere"), () => { menuAt = menuAt === at ? null : at; composer = null; paint(); });
    open.className = "icon-action note-notebook-insert-toggle";
    open.setAttribute("aria-expanded", String(menuAt === at));
    wrap.append(open);
    if (menuAt === at) {
      const menu = documentImpl.createElement("div");
      menu.className = "note-notebook-menu";
      menu.setAttribute("role", "menu");
      for (const kind of ["text", "heading", "image", "link_card", "code", ...(typeof onIris === "function" ? ["iris"] : [])]) {
        const item = button(documentImpl, "note-notebook-menu-item", t(`editorial.insert.${kind}`), () => choose(at, kind));
        item.dataset.kind = kind;
        item.setAttribute("role", "menuitem");
        menu.append(item);
      }
      wrap.append(menu);
    }
    return wrap;
  };
  const textArea = (row, index, label, className) => {
    const area = documentImpl.createElement("textarea");
    area.className = className;
    area.value = row.text;
    const fit = () => { area.rows = Math.min(14, Math.max(row.kind === "text" ? 2 : 1, row.text.split("\n").reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / 34)), 0))); };
    fit();
    area.setAttribute("aria-label", label);
    const update = () => { row.text = area.value; fit(); };
    if (row.mentions) return [area, attachMentions(area, {documentImpl, search, translate: t, mentions: row.mentions, onChange: update}), update];
    area.addEventListener("input", update);
    return [area, null, update];
  };
  const toolbar = (area, mentionList, update) => {
    const bar = documentImpl.createElement("div");
    bar.className = "note-format-bar";
    bar.setAttribute("role", "toolbar");
    bar.setAttribute("aria-label", t("editorial.format.bar"));
    for (const format of FORMATS) {
      const control = documentImpl.createElement("button");
      control.type = "button";
      control.className = `note-format note-format-${format.kind}`;
      control.dataset.format = format.kind;
      control.setAttribute("aria-label", t(`editorial.format.${format.kind}`));
      control.title = t(`editorial.format.${format.kind}`);
      if (format.icon) control.append(icon(format.icon)); else control.textContent = format.glyph;
      // Keep the text's selection: act on press, not after the textarea lost it.
      control.addEventListener("mousedown", (event) => event.preventDefault?.());
      control.addEventListener("click", () => {
        const native = applyFormat(format.kind, area, {documentImpl, translate: t, mentions: mentionList});
        if (!native) update();
      });
      bar.append(control);
    }
    return bar;
  };
  const paint = () => {
    points = []; rowItems = []; rowControls = [];
    const first = insertPoint(0);
    points.push(first);
    const children = [first];
    rows.forEach((row, index) => {
      const item = documentImpl.createElement("li");
      item.dataset.kind = row.kind;
      const body = documentImpl.createElement("div");
      body.className = "note-notebook-block";
      const contextual = [];
      if (row.kind === "text") {
        const [area, mentionList, update] = textArea(row, index, t("editorial.textLabel", {number: index + 1}), "note-editorial-text");
        const bar = toolbar(area, mentionList, update);
        contextual.push(bar);
        body.append(bar, area, ...(mentionList ? [mentionList] : []));
      } else if (row.kind === "heading") {
        const [area, mentionList] = textArea(row, index, t("editorial.headingLabel", {number: index + 1}), "note-editorial-text note-editorial-heading");
        body.append(area, ...(mentionList ? [mentionList] : []));
      } else if (row.kind === "code" && row.editable !== false) {
        const language = documentImpl.createElement("input");
        language.className = "note-editorial-language";
        language.value = row.language;
        language.maxLength = 30;
        language.placeholder = t("richAdd.language");
        language.setAttribute("aria-label", t("richAdd.language"));
        language.addEventListener("input", () => { row.language = language.value; });
        const [area] = textArea(row, index, t("editorial.codeLabel", {number: index + 1}), "note-editorial-text note-editorial-code");
        area.spellcheck = false;
        const note = documentImpl.createElement("small");
        note.className = "note-editorial-hint";
        note.textContent = t("editorial.codeShown");
        contextual.push(note);
        body.append(language, area, note);
      } else {
        // A block that is not text (image, link, Iris visual) is selected to show its controls.
        body.tabIndex = 0;
        const label = documentImpl.createElement("p");
        label.className = "note-editorial-kind";
        label.textContent = row.label ? `${t(`editorial.kind.${row.kind}`)} · ${row.label}` : t(`editorial.kind.${row.kind}`);
        body.setAttribute("aria-label", label.textContent);
        const shownBlock = row.preview ? renderRichBlock(row.preview, {translate: t}) : null;
        body.append(...[label, shownBlock].filter(Boolean));
      }
      const controls = documentImpl.createElement("div");
      controls.className = "note-editorial-controls";
      const move = (step, selector) => {
        const [moved] = rows.splice(index, 1);
        rows.splice(index + step, 0, moved);
        active = index + step;
        focus = {index: index + step, selector};
        paint();
      };
      const up = iconButton("chevron-up", t("editorial.up"), () => move(-1, '[data-action="up"]'));
      const down = iconButton("chevron-down", t("editorial.down"), () => move(1, '[data-action="down"]'));
      const remove = iconButton("trash", t("editorial.remove"), () => {
        rows.splice(index, 1);
        menuAt = null;
        active = rows.length ? Math.min(index, rows.length - 1) : null;
        focus = active === null ? null : {index: active};
        paint();
      });
      up.dataset.action = "up"; down.dataset.action = "down"; remove.dataset.action = "remove";
      up.disabled = index === 0;
      down.disabled = index === rows.length - 1;
      remove.className = "icon-action note-danger-button";
      controls.append(up, down, remove);
      contextual.push(controls);
      item.append(body, controls);
      // A click that repainted the list (move, remove) still bubbles to this old row: ignore it.
      const select = () => { if (rowItems[index] === item) activate(index); };
      item.addEventListener("focusin", select);
      item.addEventListener("click", select);
      rowItems.push(item);
      rowControls.push(contextual);
      const after = insertPoint(index + 1);
      points.push(after);
      children.push(item, after);
    });
    list.replaceChildren(...children);
    refresh();
    if (focus !== null) {
      // Focus once the editor is in the page (a detached element cannot take focus, and on a
      // phone the keyboard would not open for the new block).
      const row = list.querySelectorAll?.(".note-editorial-row")?.[focus.index];
      // The text itself first: the formatting bar sits above it (REG-NOTEBOOK-FOCUS, 31/12).
      // After a move, the same arrow keeps the focus; at the top or bottom (disabled) the other one.
      const arrows = focus.selector ? [row?.querySelector?.(focus.selector), row?.querySelector?.('[data-action="up"]'), row?.querySelector?.('[data-action="down"]')] : [];
      const target = arrows.find((control) => control && !control.disabled) || row?.querySelector?.("textarea")
        || row?.querySelector?.("input, [tabindex], button");
      focus = null;
      setTimeout(() => target?.focus?.(), 0);
    }
  };
  const submit = button(documentImpl, "note-editorial-save", t("editorial.save"), async () => {
    submit.disabled = true;
    try { await save(notebookItems(rows), status); } finally { submit.disabled = false; }
  });
  const cancel = button(documentImpl, "note-editorial-cancel gaia-secondary", t("editorial.cancel"), () => onCancel?.());
  const actions = documentImpl.createElement("div");
  actions.className = "note-editorial-actions";
  actions.append(submit, cancel);
  if (start === "empty" && !rows.length) { rows.push(newText("text")); focus = {index: 0}; active = 0; }
  paint();
  section.append(list, actions, status);
  return section;
}
