import {createIcon} from "./icons.js";
import {uiText as t} from "./ui-text.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const palette = ["--accent", "--insight-series-2", "--insight-series-3", "--insight-series-4", "--insight-series-5", "--insight-series-6"];

export function mountInsights(surface, {endpoint = "/api/insights", fetchImpl = globalThis.fetch} = {}) {
  const grid = surface.querySelector("#insights-grid");
  const status = surface.querySelector("#insights-status");
  const layoutToggle = surface.querySelector("#insights-layout-toggle");
  const dialog = document.getElementById("insights-dialog");
  const dialogForm = document.getElementById("insights-dialog-form");
  const dialogQuestion = document.getElementById("insights-dialog-question");
  const dialogTitle = document.getElementById("insights-dialog-title");
  const dialogLabel = document.getElementById("insights-dialog-label");
  const dialogSave = document.getElementById("insights-dialog-save");
  const dialogCancel = document.getElementById("insights-dialog-cancel");
  const dialogDelete = document.getElementById("insights-dialog-delete");
  const suggestions = document.getElementById("insights-suggestions");
  const suggestionKeys = [
    "insights.suggest.createdWeekly", "insights.suggest.types",
    "insights.suggest.referenced", "insights.suggest.updatedRecent",
  ];
  let widgets = [];
  let busy = false;
  let editingId = null;
  let layoutMode = false;
  let pointerStart = null;
  let longPressTimer = null;
  let suppressNextClick = false;
  let draggedId = null;
  let dropTargetId = null;
  let migratingDefaults = false;
  let resizeState = null;

  function setStatus(message = "") {
    if (status) status.textContent = message;
  }

  function translateStatic() {
    surface.setAttribute("aria-label", t("insights.title"));
    if (layoutToggle) {
      const label = t(layoutMode ? "insights.layoutDone" : "insights.editLayout");
      layoutToggle.setAttribute("aria-label", label);
      layoutToggle.title = label;
      layoutToggle.replaceChildren(createIcon(layoutMode ? "check" : "drag"), Object.assign(document.createElement("span"), {className:"sr-only", textContent:label}));
    }
    if (dialog?.open) {
      dialogTitle.textContent = t(editingId ? "insights.editTitle" : "insights.createTitle");
      dialogLabel.textContent = t("insights.createLabel");
      dialogQuestion.placeholder = t("insights.createPlaceholder");
      dialogSave.textContent = t(editingId ? "insights.save" : "insights.create");
      dialogCancel.textContent = t("insights.cancel");
      dialogDelete.textContent = t("insights.delete");
    }
    renderSuggestions();
    render(widgets);
  }

  function renderSuggestions() {
    if (!suggestions) return;
    suggestions.setAttribute("aria-label", t("insights.suggestions"));
    suggestions.replaceChildren(...suggestionKeys.map((key) => {
      const control = document.createElement("button");
      control.type = "button";
      control.className = "insight-suggestion";
      control.textContent = t(key);
      control.addEventListener("click", () => {
        dialogQuestion.value = t(key);
        dialogQuestion.focus?.();
      });
      return control;
    }));
  }

  async function call(operation, values = {}) {
    if (typeof fetchImpl !== "function") throw new Error("Insights transport unavailable");
    const response = await fetchImpl(endpoint, {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({operation, ...values}),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body?.message || body?.error || "Insights request failed");
    return body;
  }

  function chartTitle(widget) {
    return widget.chart?.title_key ? t(widget.chart.title_key) : widget.chart?.title || t("insights.chartError");
  }

  function questionText(widget) {
    return typeof widget.question === "string" && widget.question.startsWith("insights.q.")
      ? t(widget.question) : widget.question || "";
  }

  function render(nextWidgets) {
    widgets = Array.isArray(nextWidgets) ? nextWidgets : [];
    if (!grid) return;
    grid.replaceChildren();
    for (const widget of widgets) grid.append(renderWidget(widget));
    grid.append(renderAddCard());
    if (!widgets.length) {
      const empty = document.createElement("p");
      empty.className = "insights-no-widgets";
      empty.textContent = t("insights.empty");
      grid.append(empty);
    }
  }

  function button(label, icon, action) {
    const control = document.createElement("button");
    control.type = "button";
    control.className = "insight-action";
    control.setAttribute("aria-label", label);
    control.title = label;
    if (icon) control.append(createIcon(icon));
    if (!icon) control.textContent = label;
    control.addEventListener("click", action);
    return control;
  }

  function renderWidget(widget) {
    const card = document.createElement("article");
    card.className = `insight-card insight-${widget.layout?.width || "normal"} insight-height-${widget.layout?.height || "normal"}${layoutMode ? " layout-mode" : ""}`;
    card.dataset.widgetId = widget.id;
    card.tabIndex = 0;
    card.setAttribute("role", "button");
    card.setAttribute("aria-label", `${chartTitle(widget)}. ${t("insights.openSettings")}`);
    const heading = document.createElement("header");
    heading.className = "insight-card-heading";
    const title = document.createElement("h2");
    title.textContent = chartTitle(widget);
    heading.append(title);
    const question = document.createElement("p");
    question.className = "insight-original-question";
    question.textContent = questionText(widget);
    card.append(heading, question);

    if (widget.state === "error") {
      const error = document.createElement("p");
      error.className = "insight-state-message";
      error.textContent = t("insights.chartError");
      card.append(error);
    } else if (widget.state === "empty") {
      const empty = document.createElement("p");
      empty.className = "insight-state-message";
      empty.textContent = t("insights.empty");
      card.append(empty);
    } else {
      card.append(renderChart(widget));
    }

    if (layoutMode) card.append(renderLayoutControls(widget));
    card.addEventListener("pointerdown", (event) => beginLongPress(event, widget.id));
    card.addEventListener("pointermove", cancelLongPressOnMove);
    card.addEventListener("pointerup", endLongPress);
    card.addEventListener("pointercancel", cancelLongPress);
    card.addEventListener("click", (event) => {
      if (suppressNextClick) { suppressNextClick = false; event.preventDefault(); return; }
      if (layoutMode || event.target?.closest?.("button")) return;
      openDialog(widget.id, card);
    });
    card.addEventListener("keydown", (event) => {
      if ((event.key === "Enter" || event.key === " ") && !layoutMode) { event.preventDefault(); openDialog(widget.id, card); }
    });
    return card;
  }

  function renderLayoutControls(widget) {
    const controls = document.createElement("div");
    controls.className = "insight-layout-controls";
    const grip = button(t("insights.dragHandle"), "drag", () => {});
    grip.classList?.add("insight-drag-handle");
    grip.addEventListener("pointerdown", (event) => {
      draggedId = widget.id;
      dropTargetId = null;
      event.stopPropagation();
      grip.setPointerCapture?.(event.pointerId);
    });
    grip.addEventListener("pointermove", (event) => {
      if (!draggedId) return;
      const target = document.elementFromPoint?.(event.clientX, event.clientY)?.closest?.("[data-widget-id]");
      if (target && target.dataset.widgetId !== draggedId) dropTargetId = target.dataset.widgetId;
    });
    grip.addEventListener("pointerup", () => {
      const source = draggedId;
      const target = dropTargetId;
      draggedId = null;
      dropTargetId = null;
      if (source && target) void reorderWidget(source, target);
    });
    const index = widgets.findIndex((item) => item.id === widget.id);
    const widthSelect = layoutSelect(t("insights.widthLabel"), ["compact", "normal", "wide"], widget.layout?.width || "normal", (value) => { void resizeWidget(widget.id, "width", value); });
    const heightSelect = layoutSelect(t("insights.heightLabel"), ["normal", "tall"], widget.layout?.height || "normal", (value) => { void resizeWidget(widget.id, "height", value); });
    controls.append(grip,
      button(t("insights.moveUp"), "chevron-up", () => { void moveWidget(index, -1); }),
      button(t("insights.moveDown"), "chevron-down", () => { void moveWidget(index, 1); }),
      widthSelect,
      heightSelect,
    );
    const hint = document.createElement("p");
    hint.className = "insight-layout-hint";
    hint.setAttribute("role", "status");
    hint.textContent = t("insights.resizeGuide");
    const handle = button(t("insights.resizeDrag"), "resize", () => {});
    handle.classList?.add("insight-resize-handle");
    handle.addEventListener("pointerdown", (event) => {
      const card = handle.closest?.("[data-widget-id]") || grid.querySelector?.(`[data-widget-id="${CSS.escape(widget.id)}"]`);
      const rect = card?.getBoundingClientRect?.();
      if (!rect) return;
      event.preventDefault?.();
      event.stopPropagation?.();
      resizeState = {
        id: widget.id, card, x: event.clientX, y: event.clientY, width: rect.width, height: rect.height,
        startWidth: widget.layout?.width || "normal", startHeight: widget.layout?.height || "normal",
        pointerId: event.pointerId,
      };
      handle.setPointerCapture?.(event.pointerId);
    });
    handle.addEventListener("pointermove", (event) => updateResizePreview(event));
    handle.addEventListener("pointerup", () => { void finishResize(true); });
    handle.addEventListener("pointercancel", () => { void finishResize(false); });
    controls.append(hint, handle);
    return controls;
  }

  function layoutSelect(label, values, current, onChange) {
    const wrapper = document.createElement("label");
    wrapper.className = "insight-layout-select-wrap";
    const caption = document.createElement("span");
    caption.textContent = label;
    const select = document.createElement("select");
    select.className = "insight-layout-select";
    select.setAttribute("aria-label", label);
    for (const value of values) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = t(`insights.${value === "compact" || value === "normal" || value === "wide" ? `width.${value}` : `height.${value}`}`);
      option.selected = value === current;
      select.append(option);
    }
    select.addEventListener("change", () => { if (values.includes(select.value)) onChange(select.value); });
    wrapper.append(caption, select);
    return wrapper;
  }

  function updateResizePreview(event) {
    if (!resizeState || (resizeState.pointerId !== undefined && event.pointerId !== resizeState.pointerId)) return;
    const widthValues = ["compact", "normal", "wide"];
    const widthIndex = widthValues.indexOf(resizeState.startWidth);
    const widthStep = Math.max(42, Math.min(72, resizeState.width * .32));
    const nextWidth = widthValues[Math.max(0, Math.min(2, widthIndex + Math.round((event.clientX - resizeState.x) / widthStep)))];
    const heightDelta = event.clientY - resizeState.y;
    const nextHeight = Math.abs(heightDelta) < Math.max(40, resizeState.height * .18)
      ? resizeState.startHeight : heightDelta > 0 ? "tall" : "normal";
    resizeState.card.dataset.resizePreviewWidth = nextWidth;
    resizeState.card.dataset.resizePreviewHeight = nextHeight;
    setStatus(t("insights.resizePreview", {width: t(`insights.width.${nextWidth}`), height: t(`insights.height.${nextHeight}`)}));
  }

  async function finishResize(commit) {
    if (!resizeState) return;
    const state = resizeState;
    const width = state.card.dataset.resizePreviewWidth || state.startWidth;
    const height = state.card.dataset.resizePreviewHeight || state.startHeight;
    delete state.card.dataset.resizePreviewWidth;
    delete state.card.dataset.resizePreviewHeight;
    resizeState = null;
    if (commit && (width !== state.startWidth || height !== state.startHeight)) {
      await mutate(async () => {
        const next = widgets.map((widget) => widget.id === state.id
          ? {...widget, layout: {...widget.layout, width, height}} : widget);
        await saveLayout(next);
        setStatus(t("insights.resized"));
      });
    } else {
      setStatus("");
    }
  }

  function renderAddCard() {
    const add = document.createElement("button");
    add.type = "button";
    add.className = "insight-add-card";
    add.setAttribute("aria-label", t("insights.addWidget"));
    add.append(createIcon("iris"), document.createTextNode(t("insights.addWidget")));
    add.title = t("insights.createByIris");
    add.setAttribute("aria-label", t("insights.createByIris"));
    add.addEventListener("click", () => openDialog(null, add));
    return add;
  }

  function beginLongPress(event, id) {
    if (event.target?.closest?.("button")) return;
    cancelLongPress();
    pointerStart = {id, x: event.clientX, y: event.clientY};
    longPressTimer = globalThis.setTimeout(() => {
      if (!pointerStart) return;
      layoutMode = true;
      suppressNextClick = true;
      globalThis.setTimeout(() => { suppressNextClick = false; }, 900);
      translateStatic();
      const card = grid.querySelector?.(`[data-widget-id="${CSS.escape(id)}"]`);
      card?.focus?.();
      pointerStart = null;
      longPressTimer = null;
    }, 550);
  }
  function cancelLongPressOnMove(event) {
    if (!pointerStart) return;
    if (Math.hypot(event.clientX - pointerStart.x, event.clientY - pointerStart.y) > 10) cancelLongPress();
  }
  function cancelLongPress() { if (longPressTimer) globalThis.clearTimeout(longPressTimer); longPressTimer = null; pointerStart = null; }
  function endLongPress() { if (longPressTimer) { globalThis.clearTimeout(longPressTimer); longPressTimer = null; pointerStart = null; } }

  function openDialog(id, returnFocus = null) {
    editingId = id;
    const widget = widgets.find((item) => item.id === id);
    dialogTitle.textContent = t(id ? "insights.editTitle" : "insights.createTitle");
    dialogLabel.textContent = t("insights.createLabel");
    dialogQuestion.value = widget ? questionText(widget) : "";
    dialogQuestion.placeholder = t("insights.createPlaceholder");
    dialogSave.textContent = t(id ? "insights.save" : "insights.create");
    dialogCancel.textContent = t("insights.cancel");
    dialogDelete.textContent = t("insights.delete");
    dialogDelete.hidden = !id;
    if (dialog.showModal) dialog.showModal(); else dialog.open = true;
    dialogQuestion.focus?.();
  }

  function renderChart(widget) {
    const chart = widget.chart || {};
    const columns = Array.isArray(widget.columns) ? widget.columns : [];
    const rows = Array.isArray(widget.rows) ? widget.rows : [];
    const xIndex = chart.x_column ? columns.indexOf(chart.x_column) : -1;
    const yIndex = columns.indexOf(chart.value_column);
    const items = rows.map((row) => ({
      label: xIndex >= 0 ? String(row[xIndex] ?? "") : "",
      value: Number(row[yIndex]),
    })).filter((item) => Number.isFinite(item.value));
    const figure = document.createElement("figure");
    figure.className = `insight-chart insight-chart-${chart.type}`;
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", chart.type === "kpi" ? "0 0 360 160" : "0 0 720 300");
    svg.setAttribute("role", "img");
    const title = document.createElementNS(SVG_NS, "title");
    title.textContent = chartTitle(widget);
    svg.append(title);
    if (chart.type === "kpi") drawKpi(svg, items[0]?.value ?? 0, chart.unit);
    else if (chart.type === "donut") drawDonut(svg, items);
    else if (chart.type === "line") drawLine(svg, items);
    else drawBars(svg, items);
    figure.append(svg);
    if (chart.type === "donut") {
      const legend = document.createElement("ul");
      legend.className = "insight-donut-legend";
      items.forEach((item, index) => {
        const row = document.createElement("li");
        const swatch = document.createElement("span");
        swatch.className = "insight-legend-swatch";
        swatch.style.backgroundColor = color(index);
        const label = document.createElement("span");
        label.textContent = `${item.label} · ${item.value}`;
        row.append(swatch, label);
        legend.append(row);
      });
      figure.append(legend);
    }
    const caption = document.createElement("figcaption");
    caption.textContent = `${chart.x_label_key ? t(chart.x_label_key) : chart.x_label || ""}${chart.x_label_key || chart.x_label ? " · " : ""}${chart.value_label_key ? t(chart.value_label_key) : chart.value_label || ""}${chart.unit ? ` (${chart.unit})` : ""}`;
    figure.append(caption);
    const accessible = document.createElement("p");
    accessible.className = "sr-only";
    accessible.textContent = items.map((item) => `${item.label}: ${item.value}`).join("; ");
    figure.append(accessible);
    return figure;
  }

  function svgElement(tag, attributes = {}) {
    const element = document.createElementNS(SVG_NS, tag);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
    return element;
  }
  function color(index) { return getComputedStyle(document.documentElement).getPropertyValue(palette[index % palette.length]).trim() || "#8e72d8"; }
  function drawKpi(svg, value, unit) {
    const number = svgElement("text", {x: 180, y: 92, "text-anchor": "middle", class: "insight-kpi-value"});
    number.textContent = new Intl.NumberFormat(document.documentElement.lang || "es").format(value);
    svg.append(number);
    if (unit) { const label = svgElement("text", {x: 180, y: 124, "text-anchor": "middle", class: "insight-kpi-unit"}); label.textContent = unit; svg.append(label); }
  }
  function drawBars(svg, items) {
    const data = items.slice(0, 12);
    const max = Math.max(1, ...data.map((item) => item.value));
    const gap = 12;
    const width = Math.max(18, (650 - gap * Math.max(0, data.length - 1)) / Math.max(1, data.length));
    svg.append(svgElement("path", {d: "M44 250H690", class: "insight-axis"}));
    data.forEach((item, index) => {
      const x = 48 + index * (width + gap);
      const height = Math.max(2, 190 * item.value / max);
      svg.append(svgElement("rect", {x, y: 245 - height, width, height, rx: 5, fill: color(index), class: "insight-bar"}));
      const value = svgElement("text", {x: x + width / 2, y: 235 - height, "text-anchor": "middle", class: "insight-value-label"});
      value.textContent = String(item.value);
      svg.append(value);
      const label = svgElement("text", {x: x + width / 2, y: 270, "text-anchor": "middle", class: "insight-category-label"});
      label.textContent = compactLabel(item.label);
      svg.append(label);
    });
  }
  function drawLine(svg, items) {
    const data = items.slice(-30);
    const max = Math.max(1, ...data.map((item) => item.value));
    const step = data.length > 1 ? 640 / (data.length - 1) : 0;
    const points = data.map((item, index) => `${40 + step * index},${240 - (190 * item.value / max)}`).join(" ");
    svg.append(svgElement("path", {d: "M40 250H680", class: "insight-axis"}));
    if (points) svg.append(svgElement("polyline", {points, class: "insight-line"}));
    data.forEach((item, index) => {
      const circle = svgElement("circle", {cx: 40 + step * index, cy: 240 - 190 * item.value / max, r: 3.5, class: "insight-line-point"});
      svg.append(circle);
    });
    for (const index of [0, Math.floor((data.length - 1) / 2), data.length - 1]) {
      const item = data[index];
      if (!item) continue;
      const label = svgElement("text", {x: 40 + step * index, y: 275, "text-anchor": index === 0 ? "start" : index === data.length - 1 ? "end" : "middle", class: "insight-category-label"});
      label.textContent = item.label;
      svg.append(label);
    }
  }
  function drawDonut(svg, items) {
    const total = items.reduce((sum, item) => sum + Math.max(0, item.value), 0);
    if (!total) return drawKpi(svg, 0, "");
    svg.setAttribute("viewBox", "0 0 220 220");
    const circumference = 2 * Math.PI * 72;
    let offset = 0;
    items.forEach((item, index) => {
      const segment = circumference * Math.max(0, item.value) / total;
      const ring = svgElement("circle", {cx: 110, cy: 110, r: 72, fill: "none", stroke: color(index), "stroke-width": 24,
        "stroke-dasharray": `${segment} ${circumference - segment}`, "stroke-dashoffset": -offset, transform: "rotate(-90 110 110)", class: "insight-donut-ring"});
      svg.append(ring);
      offset += segment;
    });
    const center = svgElement("text", {x: 110, y: 118, "text-anchor": "middle", class: "insight-donut-total"});
    center.textContent = new Intl.NumberFormat(document.documentElement.lang || "es").format(total);
    svg.append(center);
  }
  function compactLabel(value) { return String(value).length > 16 ? `${String(value).slice(0, 15)}…` : String(value); }

  async function refresh() {
    setStatus(t("insights.loading"));
    try {
      let result = await call("dashboard");
      if (!migratingDefaults && isUntouchedDefaultLayout(result.widgets)) {
        migratingDefaults = true;
        const desired = applyDefaultLayout(result.widgets);
        await call("layout", {widgets: desired.map((widget, order) => ({id: widget.id, order, width: widget.layout.width, height: widget.layout.height}))});
        result = await call("dashboard");
        migratingDefaults = false;
      }
      render(result.widgets);
      setStatus("");
      return result;
    } catch {
      render([]);
      setStatus(t("insights.loadError"));
      return null;
    }
  }
  async function mutate(action) {
    if (busy) return;
    busy = true;
    if (dialogSave) dialogSave.disabled = true;
    try { await action(); }
    catch { setStatus(t("insights.createError")); }
    finally { busy = false; if (dialogSave) dialogSave.disabled = false; }
  }
  async function saveLayout(next) {
    const payload = next.map((widget, order) => ({id: widget.id, order, width: widget.layout?.width || "normal", height: widget.layout?.height || "normal"}));
    await call("layout", {widgets: payload});
    await refresh();
  }
  async function moveWidget(index, delta) {
    const target = index + delta;
    if (index < 0 || target < 0 || target >= widgets.length) return;
    const next = [...widgets];
    [next[index], next[target]] = [next[target], next[index]];
    await mutate(() => saveLayout(next));
  }
  async function resizeWidget(id, field, value) {
    const next = widgets.map((widget) => widget.id === id ? {...widget, layout: {...widget.layout, [field]: value}} : widget);
    await mutate(() => saveLayout(next));
  }
  async function removeWidget(id) {
    await mutate(async () => { await call("delete", {widget_id: id}); await refresh(); });
  }
  async function reorderWidget(sourceId, targetId) {
    const from = widgets.findIndex((widget) => widget.id === sourceId);
    const to = widgets.findIndex((widget) => widget.id === targetId);
    if (from < 0 || to < 0 || from === to) return;
    const next = [...widgets];
    const [item] = next.splice(from, 1);
    next.splice(to, 0, item);
    widgets = next;
    render(widgets);
    await mutate(() => saveLayout(next));
  }
  function isUntouchedDefaultLayout(list) {
    if (!Array.isArray(list) || list.length !== 4 || new Set(list.map((item) => item.kind)).size !== 4) return false;
    const old = {
      created_30_days: [0, "wide", "tall", "insights.q.created"], by_type: [1, "normal", "normal", "insights.q.types"],
      most_referenced: [2, "normal", "normal", "insights.q.referenced"], total: [3, "compact", "normal", "insights.q.total"],
    };
    return list.every((item) => {
      const expected = old[item.kind];
      return expected && item.layout?.order === expected[0] && item.layout?.width === expected[1] && item.layout?.height === expected[2] && item.question === expected[3];
    });
  }
  function applyDefaultLayout(list) {
    const desired = {
      total: [0, "compact", "normal"], by_type: [1, "compact", "normal"],
      created_30_days: [2, "wide", "normal"], most_referenced: [3, "wide", "normal"],
    };
    return [...list].sort((a, b) => desired[a.kind][0] - desired[b.kind][0]).map((item) => ({
      ...item, layout: {...item.layout, order: desired[item.kind][0], width: desired[item.kind][1], height: desired[item.kind][2]},
    }));
  }
  dialogForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = dialogQuestion.value.trim();
    if (!question) return;
    const operation = editingId ? "edit" : "create";
    const values = editingId ? {widget_id: editingId, question} : {question};
    await mutate(async () => {
      const result = await call(operation, values);
      dialog.close?.();
      await refresh();
      if (result.explanation) setStatus(result.explanation);
    });
  });
  dialogCancel?.addEventListener("click", () => dialog.close?.());
  dialogDelete?.addEventListener("click", () => {
    if (!editingId || !globalThis.confirm(t("insights.confirmDelete"))) return;
    const id = editingId;
    dialog.close?.();
    void removeWidget(id);
  });
  dialog?.addEventListener("close", () => {
    const focus = grid.querySelector?.(`[data-widget-id="${CSS.escape(editingId || "")}"]`);
    focus?.focus?.();
    editingId = null;
  });
  layoutToggle?.addEventListener("click", () => {
    layoutMode = !layoutMode;
    translateStatic();
  });
  document.addEventListener("odyssey:interface-language-change", translateStatic);
  translateStatic();
  return {refresh, render};
}
