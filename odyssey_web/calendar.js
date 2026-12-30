import {CalendarRequestError, requestCalendar} from "./calendar-client.js";
import {appendFactPresentation, openFactReferenceEditor, createReferenceChip, typeBadge, typeLabel} from "./notes.js";
import {createIcon} from "./icons.js";
import {uiText as t} from "./ui-text.js";

export function mountCalendar(root, {endpoint = "/api/calendar", notesEndpoint = "/api/notes", deferInitialLoad = false} = {}) {
  const monthView = root.querySelector("#calendar-month-view");
  const dayView = root.querySelector("#calendar-day-view");
  const title = root.querySelector("#calendar-month-title");
  const grid = root.querySelector("#calendar-grid");
  const status = root.querySelector("#calendar-status");
  const today = root.querySelector("#calendar-today");
  const previous = root.querySelector("#calendar-prev");
  const next = root.querySelector("#calendar-next");
  const rangeView = root.querySelector("#calendar-range-view");
  const rangeGrid = root.querySelector("#calendar-range-grid");
  const rangeTitle = root.querySelector("#calendar-range-title");
  const rangePrevious = root.querySelector("#calendar-range-prev");
  const rangeNext = root.querySelector("#calendar-range-next");
  const rangeToday = root.querySelector("#calendar-range-today");
  const expand = root.querySelector("#calendar-expand");
  const viewSwitcher = root.querySelector("#calendar-view-switch");
  const viewSelect = root.querySelector("#calendar-view-select");
  const zoomOut = root.querySelector("#calendar-zoom-out");
  const zoomIn = root.querySelector("#calendar-zoom-in");
  const zoomValue = root.querySelector("#calendar-zoom-value");
  setIconOnly(previous, "chevron-left", t("calendar.previousMonth"));
  setIconOnly(next, "chevron-right", t("calendar.nextMonth"));
  setIconOnly(today, "today", t("calendar.today"));
  viewSwitcher?.setAttribute("aria-label", t("calendar.viewSelector"));
  const state = {
    month: localMonth(), monthValue: null, dayValue: null, editingDay: false,
    monthCache: new Map(), view: readPreference("odyssey.calendar.view", "month", CALENDAR_VIEWS),
    rangeStart: readPreference("odyssey.calendar.range-start", localDate()), returnView: "month", loading: false,
    zoom: clampZoom(readPreference("odyssey.calendar.zoom", 1)),
  };
  // The separate Tasks view was removed (Edgar, 25/12/2026): tasks and reminders live in Hades and
  // Hermes. A device that still remembers it opens the month instead, and forgets it.
  if (readPreference("odyssey.calendar.view", "month") === "tasks") persistPreference("odyssey.calendar.view", "month");
  applyZoom();
  setIconOnly(zoomOut, "minus", t("calendar.zoomOut"));
  setIconOnly(zoomIn, "plus", t("calendar.zoomIn"));
  updateZoomControls();
  let dayRequestGeneration = 0;
  let periodRequestGeneration = 0;
  const inFlightDays = new Map();
  const inFlightMonths = new Map();

  async function loadMonth(value = state.month) {
    const generation = ++periodRequestGeneration;
    dayRequestGeneration += 1;
    state.loading = true;
    status.textContent = t("calendar.loading");
    try {
      const month = await requestMonth(value);
      if (generation !== periodRequestGeneration) return;
      state.month = month.month;
      state.monthValue = month;
      state.monthCache.set(month.month, month);
      if (state.view === "month") renderMonth();
      status.textContent = "";
    } catch (error) {
      if (generation === periodRequestGeneration && state.view === "month") {
        status.textContent = error instanceof CalendarRequestError
          ? t("calendar.loadError")
          : t("calendar.unavailable");
      }
    } finally {
      if (generation === periodRequestGeneration) state.loading = false;
    }
  }

  function renderMonth() {
    if (!state.monthValue) return;
    status.textContent = "";
    monthView.hidden = false;
    if (rangeView) rangeView.hidden = true;
    dayView.hidden = true;
    state.view = "month";
    updateViewButtons();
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
    appendPreviews(value, day);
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

  function requestMonth(value) {
    const current = inFlightMonths.get(value);
    if (current) return current;
    const pending = requestCalendar({endpoint, operation: "month", payload: {month: value}})
      .finally(() => { if (inFlightMonths.get(value) === pending) inFlightMonths.delete(value); });
    inFlightMonths.set(value, pending);
    return pending;
  }

  async function openDay(value) {
    periodRequestGeneration += 1;
    if (!state.dayValue) state.returnView = state.view;
    if (state.dayValue?.date !== value) state.editingDay = false;
    const generation = ++dayRequestGeneration;
    status.textContent = t("calendar.dayLoading");
    try {
      const day = await requestDay(value);
      if (generation !== dayRequestGeneration) return;
      state.dayValue = day;
      if (state.month !== value.slice(0, 7)) {
        state.month = value.slice(0, 7);
        state.monthValue = state.monthCache.get(state.month) ?? null;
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
    if (rangeView) rangeView.hidden = true;
    dayView.hidden = false;
    const header = document.createElement("header");
    header.className = "calendar-day-header";
    const back = iconButton("calendar", t(state.returnView === "month" ? "calendar.backMonth" : "calendar.backPeriod"), () => {
      dayRequestGeneration += 1;
      status.textContent = "";
      state.dayValue = null;
      state.editingDay = false;
      if (state.returnView === "month") {
        if (state.monthValue?.month === state.month) renderMonth();
        else void loadMonth(state.month);
      } else {
        state.view = state.returnView;
        void loadRange();
      }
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
    const editable = (day.mutation && day.content.some(block => block.fact_locator))
      || day.captures.some(item => item.mutation && item.facts.some(block => block.fact_locator))
      || day.references.some(item => item.mutation && item.blocks.some(block => block.fact_locator));
    if (editable) {
      const edit = iconButton(state.editingDay ? "check" : "edit",
        t(state.editingDay ? "notes.finishEdit" : "notes.edit"), () => {
          state.editingDay = !state.editingDay;
          renderDay();
        });
      edit.className = "calendar-edit-toggle";
      header.append(edit);
      header.className += " has-edit";
    }
    const sections = document.createElement("div");
    sections.className = "calendar-day-sections";
    if (day.content.length) sections.append(blockSection(t("calendar.dayContent"), day.content, {id: `date:${day.date}`, mutation: day.mutation}));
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

  function blockSection(label, blocks, source) {
    const section = sectionWithHeading(label);
    const body = document.createElement("div");
    body.className = "calendar-blocks";
    renderBlocks(body, blocks, source);
    section.append(body);
    return section;
  }

  function captureSection(captures) {
    const section = sectionWithHeading(t("calendar.captured"));
    // One compact card per source note: its name and type head the card (opening the note) and its
    // facts captured that day sit underneath, never one card per fact (Edgar, 25/12/2026).
    for (const capture of captures) {
      const group = document.createElement("article");
      group.className = "calendar-related-group calendar-capture-card";
      group.append(noteButton(capture.source));
      const facts = document.createElement("div");
      facts.className = "calendar-related-blocks";
      renderBlocks(facts, capture.facts, {...capture.source, mutation: capture.mutation});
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
      renderBlocks(blocks, reference.blocks, {...reference.source, mutation: reference.mutation});
      group.append(blocks);
      section.append(group);
    }
    return section;
  }

  function noteButton(note) {
    return createReferenceChip(note, () => openNote(note.id), {
      className: "calendar-note-link reference-chip",
      ariaLabel: t("calendar.openNote", {type: typeLabel(note.type), name: note.name}),
    });
  }

  function openNote(noteId) {
    document.dispatchEvent(new CustomEvent("odyssey:open-note", {detail: {note_id: noteId}}));
  }

  function renderBlocks(parent, blocks, source) {
    let list = null;
    const date = state.dayValue?.date;
    const generation = dayRequestGeneration;
    const editReference = source?.mutation ? (factLocator, reference, control, factText) => {
      openFactReferenceEditor({endpoint: notesEndpoint, noteId: source.id, mutation: source.mutation,
        factLocator, reference, factText, control,
        beforeSave: () => state.dayValue?.date === date && dayRequestGeneration === generation && !dayView.hidden,
        onSaved: () => {
          document.dispatchEvent(new CustomEvent("odyssey:notes-mutated", {detail: {source: "calendar"}}));
          void refresh();
        },
        onError: () => { status.textContent = t("notes.mutationError"); },
      });
    } : null;
    for (const block of blocks) {
      let item;
      if (block.kind === "list_item") {
        if (!list) { list = document.createElement("ul"); parent.append(list); }
        item = document.createElement("li");
        list.append(item);
      } else {
        list = null;
        item = document.createElement(block.kind === "heading" ? "h4" : "p");
        parent.append(item);
      }
      appendFactPresentation(item, block, {open: openNote, editReference, editing: state.editingDay,
        className: "calendar-inline-link reference-chip", fallbackClassName: "calendar-fallback-reference reference-chip"});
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
    setIconOnly(rangePrevious, "chevron-left", t("calendar.previousPeriod"));
    setIconOnly(rangeNext, "chevron-right", t("calendar.nextPeriod"));
    setIconOnly(today, "today", t("calendar.today"));
    viewSwitcher?.setAttribute("aria-label", t("calendar.viewSelector"));
    updateExpandButton();
    setIconOnly(zoomOut, "minus", t("calendar.zoomOut"));
    setIconOnly(zoomIn, "plus", t("calendar.zoomIn"));
    updateZoomControls();
    if (state.dayValue) renderDay();
    else if (state.view === "month") renderMonth();
    else void loadRange();
  });
  viewSelect?.addEventListener("change", () => {
    const view = viewSelect.value;
    if (!CALENDAR_VIEWS.includes(view)) return;
    state.dayValue = null;
    state.editingDay = false;
    state.view = view;
    persistPreference("odyssey.calendar.view", view);
    if (view === "month") {
      const month = state.monthCache.get(state.month);
      if (month) { state.monthValue = month; renderMonth(); }
      else void loadMonth(state.month);
    } else {
      void loadRange();
    }
  });
  rangePrevious?.addEventListener("click", () => moveRange(-1));
  rangeNext?.addEventListener("click", () => moveRange(1));
  rangeToday?.addEventListener("click", () => { state.rangeStart = localDate(); void loadRange(); });
  expand?.addEventListener("click", () => void toggleFullscreen());
  zoomOut?.addEventListener("click", () => setZoom(state.zoom - .25));
  zoomIn?.addEventListener("click", () => setZoom(state.zoom + .25));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && document.fullscreenElement === root) {
      void document.exitFullscreen?.();
    }
  });
  document.addEventListener("fullscreenchange", updateExpandButton);
  setIconOnly(rangePrevious, "chevron-left", t("calendar.previousPeriod"));
  setIconOnly(rangeNext, "chevron-right", t("calendar.nextPeriod"));
  updateExpandButton();
  // Hades P4: a hidden Calendar loads on its first refresh instead of during page load.
  if (!deferInitialLoad) {
    if (state.view === "month") void loadMonth();
    else void loadRange();
  }
  return {state, openDay, loadMonth, loadRange, refresh};

  function setZoom(value) {
    state.zoom = clampZoom(value);
    persistPreference("odyssey.calendar.zoom", state.zoom);
    applyZoom();
    updateZoomControls();
  }

  function applyZoom() {
    root.style?.setProperty("--calendar-zoom", String(state.zoom));
    root.dataset.zoom = String(state.zoom);
  }

  function updateZoomControls() {
    if (zoomOut) zoomOut.disabled = state.zoom <= .75;
    if (zoomIn) zoomIn.disabled = state.zoom >= 2;
    const value = Math.round(state.zoom * 100);
    if (zoomValue) {
      zoomValue.textContent = `${value}%`;
      zoomValue.setAttribute("aria-label", t("calendar.zoomValue", {value}));
    }
  }

  function persistView() {
    persistPreference("odyssey.calendar.view", state.view);
    persistPreference("odyssey.calendar.range-start", state.rangeStart);
  }

  async function loadRange() {
    const count = Number(state.view);
    if (!Number.isInteger(count) || count < 1 || count > 7 || !rangeView) return;
    const generation = ++periodRequestGeneration;
    dayRequestGeneration += 1;
    state.dayValue = null;
    status.textContent = t("calendar.loading");
    try {
      const dates = Array.from({length: count}, (_, index) => shiftDate(state.rangeStart, index));
      const months = [...new Set(dates.map((date) => date.slice(0, 7)))];
      // The agenda is optional: a failure keeps the Calendar Day range usable.
      const schedulePromise = requestCalendar({
        endpoint, operation: "schedule", payload: {start_date: dates[0], day_count: count},
      }).catch(() => null);
      await Promise.all(months.map(async (month) => {
        if (!state.monthCache.has(month)) {
          const value = await requestMonth(month);
          if (generation !== periodRequestGeneration) return;
          state.monthCache.set(month, value);
        }
      }));
      const schedule = await schedulePromise;
      if (generation !== periodRequestGeneration) return;
      const agenda = new Map((schedule?.days ?? []).map((day) => [day.date, day]));
      state.month = dates[0].slice(0, 7);
      state.monthValue = state.monthCache.get(state.month);
      monthView.hidden = true;
      rangeView.hidden = false;
      dayView.hidden = true;
      state.view = String(count);
      updateViewButtons();
      rangeTitle.textContent = rangeLabel(dates[0], dates.at(-1), document.documentElement?.lang);
      rangeGrid.className = `calendar-range-grid calendar-range-${count}`;
      rangeGrid.replaceChildren(...dates.map((date) => rangeDayButton(date, agenda.get(date))));
      status.textContent = "";
    } catch (error) {
      if (generation !== periodRequestGeneration) return;
      status.textContent = error instanceof CalendarRequestError ? t("calendar.loadError") : t("calendar.unavailable");
    }
  }

  function rangeDayButton(date, agendaDay = null) {
    const day = state.monthCache.get(date.slice(0, 7))?.days.find((item) => item.date === date);
    const value = button("", () => void openDay(date));
    value.className = "calendar-range-day";
    value.dataset.date = date;
    if (date === localDate()) value.setAttribute("aria-current", "date");
    const label = document.createElement("span");
    label.className = "calendar-range-day-label";
    label.textContent = weekdayAndMonthLabel(date, document.documentElement?.lang);
    const number = document.createElement("span");
    number.className = "calendar-range-day-number";
    number.textContent = String(Number(date.slice(-2)));
    value.append(label, number);
    if (day) {
      const summary = document.createElement("span");
      summary.className = "calendar-range-summary";
      const parts = [];
      if (day.has_content) parts.push(t("calendar.ownContent"));
      if (day.captured_fact_count) parts.push(t("calendar.capturedCount", {count: day.captured_fact_count}));
      if (day.reference_count) parts.push(t("calendar.referenceCount", {count: day.reference_count}));
      if (parts.length) summary.textContent = parts.join(" · ");
      value.append(summary);
      appendPreviews(value, day, "calendar-range-preview");
      const indicators = document.createElement("span");
      indicators.className = "calendar-range-day-indicators";
      if (day.has_content) indicators.append(indicator("contenido"));
      if (day.captured_fact_count) indicators.append(indicator("captura"));
      if (day.reference_count) indicators.append(indicator("referencia"));
      value.append(indicators);
    }
    if (agendaDay && (agendaDay.all_day.length || agendaDay.timed.length)) value.append(agendaList(agendaDay));
    value.setAttribute("aria-label", day ? dayAriaLabel(day) : dayLabel(date, document.documentElement?.lang));
    return value;
  }

  function moveRange(direction) {
    const count = Number(state.view);
    if (!Number.isInteger(count)) return;
    state.rangeStart = shiftDate(state.rangeStart, direction * count);
    persistView();
    void loadRange();
  }

  async function refresh() {
    if (state.dayValue) {
      const date = state.dayValue.date;
      const month = date.slice(0, 7);
      state.monthCache.delete(month);
      inFlightMonths.delete(month);
      inFlightDays.delete(date);
      const generation = ++periodRequestGeneration;
      const refreshed = await requestMonth(month).catch(() => null);
      if (generation !== periodRequestGeneration) return;
      if (refreshed) { state.monthCache.set(month, refreshed); state.monthValue = refreshed; }
      await openDay(date);
      return;
    }
    if (state.view === "month") {
      state.monthCache.delete(state.month);
      inFlightMonths.delete(state.month);
      await loadMonth(state.month);
      return;
    }
    const count = Number(state.view);
    const dates = Array.from({length: count}, (_, index) => shiftDate(state.rangeStart, index));
    for (const month of new Set(dates.map((date) => date.slice(0, 7)))) {
      state.monthCache.delete(month);
      inFlightMonths.delete(month);
    }
    await loadRange();
  }

  function updateViewButtons() {
    if (viewSelect) viewSelect.value = state.view;
  }

  function updateExpandButton() {
    if (!expand) return;
    const active = document.fullscreenElement === root;
    expand.replaceChildren(createIcon(active ? "collapse" : "expand"));
    expand.setAttribute("aria-label", t(active ? "calendar.exitFullscreen" : "calendar.fullscreen"));
    expand.title = t(active ? "calendar.exitFullscreen" : "calendar.fullscreen");
    expand.setAttribute("aria-pressed", String(active));
  }

  async function toggleFullscreen() {
    try {
      if (document.fullscreenElement === root) await document.exitFullscreen?.();
      else await root.requestFullscreen?.();
    } catch {
      status.textContent = t("calendar.fullscreenUnavailable");
    }
  }
}

function agendaList(day) {
  const list = document.createElement("span");
  list.className = "calendar-agenda";
  const entry = (item, time) => {
    const row = document.createElement("span");
    row.className = `calendar-agenda-item calendar-agenda-${item.role}`;
    row.dataset.noteId = item.note_id;
    const when = document.createElement("span");
    when.className = "calendar-agenda-time";
    when.textContent = time;
    const name = document.createElement("span");
    name.className = "calendar-agenda-name";
    name.textContent = item.role === "occurrence" ? item.name : `${t(`calendar.role.${item.role}`)} · ${item.name}`;
    row.append(when, name);
    if (item.recurring) {
      const repeat = document.createElement("span");
      repeat.className = "calendar-agenda-recurring";
      repeat.textContent = "↻";
      repeat.title = t("calendar.recurring");
      repeat.setAttribute("aria-label", t("calendar.recurring"));
      row.append(repeat);
    }
    if (item.completed) {
      row.classList.add("calendar-agenda-completed");
      const done = document.createElement("span");
      done.className = "calendar-agenda-done";
      done.textContent = "✓";
      done.title = t("calendar.occurrenceDone");
      done.setAttribute("aria-label", t("calendar.occurrenceDone"));
      row.append(done);
    }
    return row;
  };
  for (const item of day.all_day) list.append(entry(item, t("calendar.allDay")));
  for (const item of day.timed) {
    list.append(entry(item, item.end_time ? `${item.start_time}–${item.end_time}` : item.start_time));
  }
  return list;
}

function sectionWithHeading(label) {
  const section = document.createElement("section");
  section.className = "calendar-day-section";
  const heading = document.createElement("h3");
  heading.textContent = label;
  section.append(heading);
  return section;
}
function appendPreviews(container, day, className = "calendar-day-previews") {
  const previews = day.previews ?? [];
  if (!previews.length) return;
  const previewList = document.createElement("span");
  previewList.className = className;
  for (const block of previews) {
    const item = document.createElement("span");
    item.className = "calendar-day-preview";
    appendFactPresentation(item, block, {interactive: false,
      className: "calendar-preview-reference reference-chip", fallbackClassName: "calendar-fallback-reference reference-chip"});
    previewList.append(item);
  }
  const total = day.preview_total ?? previews.length;
  if (total > previews.length) {
    const more = document.createElement("span");
    more.className = "calendar-day-preview-more";
    more.textContent = t("calendar.more", {count: total - previews.length});
    previewList.append(more);
  }
  container.append(previewList);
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
function rangeLabel(start, end, language = "es") {
  const formatter = new Intl.DateTimeFormat(language, {day: "numeric", month: "short", timeZone: "UTC"});
  return start === end ? dayLabel(start, language) : `${formatter.format(new Date(`${start}T00:00:00Z`))} – ${formatter.format(new Date(`${end}T00:00:00Z`))}`;
}
function weekdayAndMonthLabel(value, language = "es") {
  return new Intl.DateTimeFormat(language, {weekday: "short", month: "short", timeZone: "UTC"}).format(new Date(`${value}T00:00:00Z`)).replace(/\.$/u, "");
}
function dayLabel(value, language = "es") { const label = new Intl.DateTimeFormat(language, {weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC"}).format(new Date(`${value}T00:00:00Z`)); return label.charAt(0).toLocaleUpperCase(language) + label.slice(1); }
function mondayIndex(value) { const weekday = new Date(`${value}T00:00:00Z`).getUTCDay(); return (weekday + 6) % 7; }
function localDate() {
  const now = new Date();
  const part = (number) => String(number).padStart(2, "0");
  return `${now.getFullYear()}-${part(now.getMonth() + 1)}-${part(now.getDate())}`;
}
function localMonth() { return localDate().slice(0, 7); }
const CALENDAR_VIEWS = Object.freeze(["month", "7", "3", "1"]);

function readPreference(key, fallback, allowed = null) {
  try {
    const raw = globalThis.localStorage?.getItem(key);
    if (raw === null || raw === undefined) return fallback;
    const value = typeof fallback === "number" ? Number(raw) : raw;
    return allowed && !allowed.includes(value) ? fallback : value;
  } catch { return fallback; }
}
function persistPreference(key, value) {
  try { globalThis.localStorage?.setItem(key, String(value)); } catch { /* Calendar remains usable without local storage. */ }
}
function clampZoom(value) {
  if (!Number.isFinite(Number(value))) return 1;
  return Math.max(.75, Math.min(2, Math.round(Number(value) * 4) / 4));
}
