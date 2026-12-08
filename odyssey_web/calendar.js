import {CalendarRequestError, requestCalendar} from "./calendar-client.js";
import {typeBadge, typeLabel} from "./notes.js";
import {createIcon} from "./icons.js";
import {uiText as t} from "./ui-text.js";

export function mountCalendar(root, {endpoint = "/api/calendar"} = {}) {
  const monthView = root.querySelector("#calendar-month-view");
  const dayView = root.querySelector("#calendar-day-view");
  const title = root.querySelector("#calendar-month-title");
  const grid = root.querySelector("#calendar-grid");
  const status = root.querySelector("#calendar-status");
  const today = root.querySelector("#calendar-today");
  const previous = root.querySelector("#calendar-prev");
  const next = root.querySelector("#calendar-next");
  setIconOnly(previous, "chevron-left", t("calendar.previousMonth"));
  setIconOnly(next, "chevron-right", t("calendar.nextMonth"));
  const state = {month: localMonth(), monthValue: null, dayValue: null, dayCache: new Map(), loading: false};
  let dayRequestGeneration = 0;
  const inFlightDays = new Map();

  async function loadMonth(value = state.month) {
    if (state.loading) return;
    state.loading = true;
    status.textContent = t("calendar.loading");
    try {
      const month = await requestCalendar({endpoint, operation: "month", payload: {month: value}});
      state.month = month.month;
      state.monthValue = month;
      renderMonth();
      status.textContent = "";
    } catch (error) {
      status.textContent = error instanceof CalendarRequestError
        ? t("calendar.loadError")
        : t("calendar.unavailable");
    } finally {
      state.loading = false;
    }
  }

  function renderMonth() {
    if (!state.monthValue) return;
    status.textContent = "";
    monthView.hidden = false;
    dayView.hidden = true;
    title.textContent = monthLabel(state.monthValue.month, document.documentElement?.lang);
    const weekdayRow = document.createElement("div");
    weekdayRow.className = "calendar-weekdays";
    for (const weekday of weekdayLabels(document.documentElement?.lang)) {
      const label = document.createElement("span");
      label.textContent = weekday;
      weekdayRow.append(label);
    }
    const cells = document.createElement("div");
    cells.className = "calendar-cells";
    const first = state.monthValue.days[0]?.date;
    const padding = first ? mondayIndex(first) : 0;
    for (let index = 0; index < padding; index += 1) {
      const blank = document.createElement("span");
      blank.className = "calendar-blank";
      cells.append(blank);
    }
    for (const day of state.monthValue.days) cells.append(dayButton(day));
    grid.replaceChildren(weekdayRow, cells);
  }

  function dayButton(day) {
    const value = button(String(Number(day.date.slice(-2))), () => void openDay(day.date));
    value.className = "calendar-day-cell";
    value.dataset.date = day.date;
    if (day.date === localDate()) value.className += " calendar-day-today";
    if (day.materialized) value.className += " calendar-day-materialized";
    const number = document.createElement("span");
    number.className = "calendar-day-number";
    number.textContent = String(Number(day.date.slice(-2)));
    value.replaceChildren(number);
    const cachedDay = state.dayCache.get(day.date);
    if (cachedDay) {
      const previews = calendarPreviews(cachedDay);
      if (previews.length) {
        const previewList = document.createElement("span");
        previewList.className = "calendar-day-previews";
        for (const preview of previews.slice(0, 3)) {
          const item = document.createElement("span");
          item.className = "calendar-day-preview";
          item.textContent = preview;
          previewList.append(item);
        }
        if (previews.length > 3) {
          const more = document.createElement("span");
          more.className = "calendar-day-preview-more";
          more.textContent = t("calendar.more", {count: previews.length - 3});
          previewList.append(more);
        }
        value.append(previewList);
      }
    }
    const indicators = document.createElement("span");
    indicators.className = "calendar-day-indicators";
    if (day.has_content) indicators.append(indicator("contenido"));
    if (day.captured_fact_count) indicators.append(indicator("captura"));
    if (day.reference_count) indicators.append(indicator("referencia"));
    value.append(indicators);
    value.setAttribute("aria-label", dayAriaLabel(day));
    return value;
  }

  function requestDay(value) {
    const current = inFlightDays.get(value);
    if (current) return current;
    const pending = requestCalendar({endpoint, operation: "day", payload: {date: value}})
      .finally(() => { if (inFlightDays.get(value) === pending) inFlightDays.delete(value); });
    inFlightDays.set(value, pending);
    return pending;
  }

  async function openDay(value) {
    const generation = ++dayRequestGeneration;
    status.textContent = t("calendar.dayLoading");
    try {
      const day = await requestDay(value);
      if (generation !== dayRequestGeneration) return;
      state.dayCache.set(value, day);
      state.dayValue = day;
      if (state.month !== value.slice(0, 7)) {
        state.month = value.slice(0, 7);
        state.monthValue = null;
      }
      renderDay();
      status.textContent = "";
    } catch {
      if (generation !== dayRequestGeneration) return;
      status.textContent = t("calendar.dayOpenError");
    }
  }

  function renderDay() {
    const day = state.dayValue;
    if (!day) return;
    monthView.hidden = true;
    dayView.hidden = false;
    const header = document.createElement("header");
    header.className = "calendar-day-header";
    const back = iconButton("chevron-left", t("calendar.backMonth"), () => {
      dayRequestGeneration += 1;
      status.textContent = "";
      state.dayValue = null;
      if (state.monthValue?.month === state.month) renderMonth();
      else void loadMonth(state.month);
    });
    const navigation = document.createElement("div");
    navigation.className = "calendar-day-date-nav";
    const previousDay = iconButton("chevron-left", t("calendar.previousDay"), () => void openDay(shiftDate(day.date, -1)));
    previousDay.className = "calendar-day-step calendar-day-previous";
    const heading = document.createElement("h2");
    heading.textContent = dayLabel(day.date, document.documentElement?.lang);
    const nextDay = iconButton("chevron-right", t("calendar.nextDay"), () => void openDay(shiftDate(day.date, 1)));
    nextDay.className = "calendar-day-step calendar-day-next";
    navigation.append(previousDay, heading, nextDay);
    header.append(back, navigation);
    const sections = document.createElement("div");
    sections.className = "calendar-day-sections";
    if (day.content.length) sections.append(blockSection(t("calendar.dayContent"), day.content));
    if (day.captures.length) sections.append(captureSection(day.captures));
    if (day.references.length) sections.append(referenceSection(day.references));
    if (!sections.children.length) {
      const empty = document.createElement("p");
      empty.className = "calendar-day-empty";
      empty.textContent = t("calendar.dayEmpty");
      sections.append(empty);
    }
    dayView.replaceChildren(header, sections);
  }

  function blockSection(label, blocks) {
    const section = sectionWithHeading(label);
    const body = document.createElement("div");
    body.className = "calendar-blocks";
    renderBlocks(body, blocks);
    section.append(body);
    return section;
  }

  function captureSection(captures) {
    const section = sectionWithHeading(t("calendar.captured"));
    for (const capture of captures) {
      const group = document.createElement("article");
      group.className = "calendar-related-group";
      group.append(noteButton(capture.source));
      const facts = document.createElement("div");
      facts.className = "calendar-related-blocks";
      renderBlocks(facts, capture.facts);
      group.append(facts);
      section.append(group);
    }
    return section;
  }

  function referenceSection(references) {
    const section = sectionWithHeading(t("calendar.references"));
    for (const reference of references) {
      const group = document.createElement("article");
      group.className = "calendar-related-group";
      group.append(noteButton(reference.source));
      const blocks = document.createElement("div");
      blocks.className = "calendar-related-blocks";
      renderBlocks(blocks, reference.blocks);
      group.append(blocks);
      section.append(group);
    }
    return section;
  }

  function noteButton(note) {
    const value = button("", () => openNote(note.id));
    value.className = "calendar-note-link";
    value.append(typeBadge(note.type), document.createTextNode(note.name));
    value.setAttribute("aria-label", t("calendar.openNote", {type: typeLabel(note.type), name: note.name}));
    return value;
  }

  function openNote(noteId) {
    document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: noteId}}));
  }

  function renderBlocks(parent, blocks) {
    let list = null;
    for (const block of blocks) {
      if (block.kind === "list_item") {
        if (!list) {
          list = document.createElement("ul");
          parent.append(list);
        }
        const item = document.createElement("li");
        appendSegments(item, block.segments);
        list.append(item);
        continue;
      }
      list = null;
      const element = document.createElement(block.kind === "heading" ? "h4" : "p");
      appendSegments(element, block.segments);
      parent.append(element);
    }
  }

  function appendSegments(parent, segments) {
    for (const segment of segments) {
      if (!segment.target_id) {
        parent.append(document.createTextNode(segment.text));
        continue;
      }
      const link = document.createElement("a");
      link.href = "#";
      link.className = "calendar-inline-link";
      link.setAttribute("aria-label", t("calendar.linkLabel", {type: typeLabel(segment.target_type), text: segment.text}));
      link.append(typeBadge(segment.target_type), document.createTextNode(segment.text));
      link.addEventListener("click", (event) => {
        event.preventDefault();
        if (segment.target_type === "calendar_day" && segment.target_id.startsWith("date:")) {
          void openDay(segment.target_id.slice(5));
        } else {
          openNote(segment.target_id);
        }
      });
      parent.append(link);
    }
  }

  previous?.addEventListener("click", () => void loadMonth(shiftMonth(state.month, -1)));
  next?.addEventListener("click", () => void loadMonth(shiftMonth(state.month, 1)));
  today?.addEventListener("click", () => {
    state.month = localMonth();
    void openDay(localDate());
  });
  document.addEventListener("odyssey:open-calendar-day", (event) => {
    const value = event.detail?.date;
    if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) void openDay(value);
  });
  document.addEventListener("odyssey:interface-language-change", () => {
    setIconOnly(previous, "chevron-left", t("calendar.previousMonth"));
    setIconOnly(next, "chevron-right", t("calendar.nextMonth"));
    if (state.dayValue) renderDay(); else renderMonth();
  });
  void loadMonth();
  return {state, openDay, loadMonth};
}

function sectionWithHeading(label) {
  const section = document.createElement("section");
  section.className = "calendar-day-section";
  const heading = document.createElement("h3");
  heading.textContent = label;
  section.append(heading);
  return section;
}
function calendarPreviews(day) {
  const previews = [];
  const firstText = (blocks) => blocks
    .filter((block) => block.kind !== "heading")
    .map((block) => block.segments.map((segment) => segment.text).join("").replace(/\s+/g, " ").trim())
    .find(Boolean);
  const content = firstText(day.content);
  if (content) previews.push(content);
  for (const capture of day.captures) {
    const text = firstText(capture.facts);
    if (text) previews.push(text);
  }
  for (const reference of day.references) {
    const text = firstText(reference.blocks);
    if (text) previews.push(text);
  }
  return previews;
}
function indicator(kind) {
  const value = document.createElement("span");
  value.className = `calendar-indicator calendar-indicator-${kind}`;
  value.setAttribute("aria-hidden", "true");
  return value;
}
function dayAriaLabel(day) {
  const details = [];
  if (day.has_content) details.push(t("calendar.ownContent"));
  if (day.captured_fact_count) details.push(t("calendar.capturedCount", {count: day.captured_fact_count}));
  if (day.reference_count) details.push(t("calendar.referenceCount", {count: day.reference_count}));
  return `${dayLabel(day.date, document.documentElement?.lang)}${details.length ? `. ${details.join(", ")}` : ""}`;
}
function button(label, action) {
  const value = document.createElement("button");
  value.type = "button";
  value.textContent = label;
  value.addEventListener("click", action);
  return value;
}
function iconButton(iconName, label, action) {
  const value = document.createElement("button");
  value.type = "button";
  value.className = "calendar-icon-button";
  value.setAttribute("aria-label", label);
  value.title = label;
  value.append(createIcon(iconName));
  value.addEventListener("click", action);
  return value;
}
function setIconOnly(control, iconName, label) {
  if (!control) return;
  control.replaceChildren(createIcon(iconName));
  control.setAttribute("aria-label", label);
  control.title = label;
}
function shiftDate(value, offset) {
  const current = new Date(`${value}T00:00:00Z`);
  current.setUTCDate(current.getUTCDate() + offset);
  return current.toISOString().slice(0, 10);
}
function shiftMonth(value, offset) {
  const [year, month] = value.split("-").map(Number);
  const current = new Date(Date.UTC(year, month - 1 + offset, 1));
  return `${current.getUTCFullYear()}-${String(current.getUTCMonth() + 1).padStart(2, "0")}`;
}
function weekdayLabels(language = "es") {
  const monday = new Date("2026-01-05T00:00:00Z");
  return Array.from({length: 7}, (_, index) => {
    const date = new Date(monday); date.setUTCDate(monday.getUTCDate() + index);
    return new Intl.DateTimeFormat(language, {weekday: "short", timeZone: "UTC"}).format(date).replace(/\.$/u, "");
  });
}
function monthLabel(value, language = "es") { return new Intl.DateTimeFormat(language, {month: "long", year: "numeric", timeZone: "UTC"}).format(new Date(`${value}-01T00:00:00Z`)); }
function dayLabel(value, language = "es") { const label = new Intl.DateTimeFormat(language, {weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC"}).format(new Date(`${value}T00:00:00Z`)); return label.charAt(0).toLocaleUpperCase(language) + label.slice(1); }
function mondayIndex(value) { const weekday = new Date(`${value}T00:00:00Z`).getUTCDay(); return (weekday + 6) % 7; }
function localDate() {
  const now = new Date();
  const part = (number) => String(number).padStart(2, "0");
  return `${now.getFullYear()}-${part(now.getMonth() + 1)}-${part(now.getDate())}`;
}
function localMonth() { return localDate().slice(0, 7); }
