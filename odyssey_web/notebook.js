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
import {renderRichBlock, richComposer} from "./rich-content.js";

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
  area.addEventListener("input", () => {
    onInput();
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
  });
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

/**
 * The notebook editor. `save(items, status)` sends `edit_note_content`; `upload(file)` stores an
 * image and returns its asset name; `search(query)` lists notes for «@»; `preview(url)` is the
 * existing link preview. `start` opens an insertion menu: "empty" adds a first text block.
 */
export function notebookEditor({value, documentImpl = globalThis.document, translate: t, icon, save, upload, search, preview = null, onCancel, start = null, historyStart = () => false}) {
  const section = documentImpl.createElement("section");
  section.className = "note-notebook note-editorial-editor";
  section.setAttribute("aria-label", t("editorial.title"));
  const rows = rowsFrom(value, historyStart);
  const status = documentImpl.createElement("p");
  status.className = "note-editorial-status";
  status.setAttribute("role", "status");
  const list = documentImpl.createElement("ol");
  list.className = "note-editorial-list";
  let menuAt = start === "end" ? rows.length : null;
  let composer = null; // {at, kind}
  let focusAt = null;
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
  const insert = (at, row) => { rows.splice(at, 0, row); menuAt = null; composer = null; focusAt = at; paint(); };
  const newText = (kind) => ({key: null, kind, level: kind === "heading" ? "##" : null, text: "", original: null, mentions: new Map()});
  const choose = (at, kind) => {
    if (kind === "text" || kind === "heading") insert(at, newText(kind));
    else if (kind === "code") insert(at, {key: null, kind: "code", text: "", original: null, language: "", originalLanguage: null});
    else { composer = {at, kind}; menuAt = null; paint(); }
  };
  const insertPoint = (at) => {
    const wrap = documentImpl.createElement("li");
    wrap.className = "note-notebook-insert";
    if (composer?.at === at) {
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
          insert(at, {key: null, kind: block.kind, block, preview: block.kind === "visual" ? {kind: "visual", data: {spec: block.data}} : {kind: block.kind, data: block.data}});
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
      for (const kind of ["text", "heading", "image", "link_card", "code", "visual"]) {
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
    const fit = () => { area.rows = Math.min(14, Math.max(row.kind === "heading" ? 1 : 3, row.text.split("\n").reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / 34)), 0))); };
    fit();
    area.setAttribute("aria-label", label);
    const update = () => { row.text = area.value; fit(); };
    if (row.mentions) return [area, attachMentions(area, {documentImpl, search, translate: t, mentions: row.mentions, onChange: update})];
    area.addEventListener("input", update);
    return [area];
  };
  const paint = () => {
    const children = [insertPoint(0)];
    rows.forEach((row, index) => {
      const item = documentImpl.createElement("li");
      item.className = "note-editorial-row";
      item.dataset.kind = row.kind;
      const body = documentImpl.createElement("div");
      body.className = "note-notebook-block";
      if (row.kind === "text") {
        body.append(...textArea(row, index, t("editorial.textLabel", {number: index + 1}), "note-editorial-text"));
      } else if (row.kind === "heading") {
        body.append(...textArea(row, index, t("editorial.headingLabel", {number: index + 1}), "note-editorial-text note-editorial-heading"));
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
        body.append(language, area, note);
      } else {
        const label = documentImpl.createElement("p");
        label.className = "note-editorial-kind";
        label.textContent = row.label ? `${t(`editorial.kind.${row.kind}`)} · ${row.label}` : t(`editorial.kind.${row.kind}`);
        const shown = row.preview ? renderRichBlock(row.preview, {translate: t}) : null;
        body.append(...[label, shown].filter(Boolean));
      }
      const controls = documentImpl.createElement("div");
      controls.className = "note-editorial-controls";
      const move = (step) => { const [moved] = rows.splice(index, 1); rows.splice(index + step, 0, moved); focusAt = null; paint(); };
      const up = iconButton("chevron-up", t("editorial.up"), () => move(-1));
      const down = iconButton("chevron-down", t("editorial.down"), () => move(1));
      const remove = iconButton("trash", t("editorial.remove"), () => { rows.splice(index, 1); menuAt = null; paint(); });
      up.disabled = index === 0;
      down.disabled = index === rows.length - 1;
      remove.className = "icon-action note-danger-button";
      controls.append(up, down, remove);
      item.append(body, controls);
      children.push(item, insertPoint(index + 1));
    });
    list.replaceChildren(...children);
    if (focusAt !== null) {
      // Focus once the editor is in the page (a detached element cannot take focus, and on a
      // phone the keyboard would not open for the new block).
      const target = list.querySelectorAll?.(".note-editorial-row")?.[focusAt]?.querySelector?.("textarea, input, button");
      focusAt = null;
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
  const hint = documentImpl.createElement("p");
  hint.className = "note-editorial-hint";
  hint.textContent = t("editorial.hint");
  if (start === "empty" && !rows.length) { rows.push(newText("text")); focusAt = 0; }
  paint();
  section.append(hint, list, actions, status);
  return section;
}
