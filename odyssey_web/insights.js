import {createIcon} from "./icons.js";
import {uiText as t} from "./ui-text.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const palette = ["--accent", "--insight-series-2", "--insight-series-3", "--insight-series-4", "--insight-series-5", "--insight-series-6"];

export function mountInsights(surface, {endpoint = "/api/insights", fetchImpl = globalThis.fetch} = {}) {
  const grid = surface.querySelector("#insights-grid");
  const status = surface.querySelector("#insights-status");
  const createForm = surface.querySelector("#insights-create-form");
  const questionInput = surface.querySelector("#insights-question");
  const createButton = createForm?.querySelector("button[type=submit]");
  const refreshButton = surface.querySelector("#insights-refresh");
  const mapButton = surface.querySelector("#insights-maps");
  let widgets = [];
  let busy = false;

  function setStatus(message = "") {
    if (status) status.textContent = message;
  }

  function translateStatic() {
    const text = (selector, key) => { const element = surface.querySelector(selector); if (element) element.textContent = t(key); };
    text("#insights-title", "insights.title");
    text(".insights-heading p", "insights.subtitle");
    text(".insights-create-form label", "insights.createLabel");
    text("#insights-create-form button[type=submit]", "insights.create");
    if (mapButton) mapButton.replaceChildren(createIcon("map"), document.createTextNode(t("insights.mapsSoon")));
    if (refreshButton) refreshButton.replaceChildren(createIcon("refresh"), document.createTextNode(t("ui.refresh")));
    if (questionInput) questionInput.placeholder = t("insights.createPlaceholder");
    render(widgets);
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
    card.className = `insight-card insight-${widget.layout?.width || "normal"} insight-height-${widget.layout?.height || "normal"}`;
    card.dataset.widgetId = widget.id;
    const heading = document.createElement("header");
    heading.className = "insight-card-heading";
    const title = document.createElement("h2");
    title.textContent = chartTitle(widget);
    const deleteButton = button(t("insights.delete"), "trash", () => { void removeWidget(widget.id); });
    heading.append(title, deleteButton);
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

    const controls = document.createElement("div");
    controls.className = "insight-layout-controls";
    const currentIndex = widgets.findIndex((item) => item.id === widget.id);
    controls.append(
      button(t("insights.moveUp"), "chevron-up", () => { void moveWidget(currentIndex, -1); }),
      button(t("insights.moveDown"), "chevron-down", () => { void moveWidget(currentIndex, 1); }),
    );
    for (const [field, values, labels] of [
      ["width", ["compact", "normal", "wide"], ["insights.widthCompact", "insights.widthNormal", "insights.widthWide"]],
      ["height", ["normal", "tall"], ["insights.heightNormal", "insights.heightTall"]],
    ]) {
      const select = document.createElement("select");
      select.setAttribute("aria-label", `${t("insights.resize")} · ${field === "width" ? t("insights.widthWide") : t("insights.heightTall")}`);
      values.forEach((value, index) => {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = t(labels[index]);
        select.append(option);
      });
      select.value = widget.layout?.[field] || values[0];
      select.addEventListener("change", () => { void resizeWidget(widget.id, field, select.value); });
      controls.append(select);
    }

    const edit = document.createElement("details");
    edit.className = "insight-edit";
    const summary = document.createElement("summary");
    summary.textContent = t("insights.edit");
    const form = document.createElement("form");
    const editQuestion = document.createElement("textarea");
    editQuestion.rows = 2;
    editQuestion.maxLength = 2048;
    editQuestion.required = true;
    editQuestion.value = questionText(widget);
    const save = document.createElement("button");
    save.type = "submit";
    save.textContent = t("insights.save");
    form.append(editQuestion, save);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      await mutate(async () => {
        await call("edit", {widget_id: widget.id, question: editQuestion.value});
        await refresh();
      });
    });
    edit.append(summary, form);
    card.append(controls, edit);
    return card;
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
    const circumference = 2 * Math.PI * 66;
    let offset = 0;
    items.forEach((item, index) => {
      const segment = circumference * Math.max(0, item.value) / total;
      const ring = svgElement("circle", {cx: 250, cy: 150, r: 66, fill: "none", stroke: color(index), "stroke-width": 30,
        "stroke-dasharray": `${segment} ${circumference - segment}`, "stroke-dashoffset": -offset, transform: "rotate(-90 250 150)", class: "insight-donut-ring"});
      svg.append(ring);
      offset += segment;
    });
    const center = svgElement("text", {x: 250, y: 156, "text-anchor": "middle", class: "insight-donut-total"});
    center.textContent = new Intl.NumberFormat(document.documentElement.lang || "es").format(total);
    svg.append(center);
    items.slice(0, 10).forEach((item, index) => {
      const y = 44 + index * 24;
      svg.append(svgElement("circle", {cx: 430, cy: y - 4, r: 5, fill: color(index)}));
      const label = svgElement("text", {x: 444, y, class: "insight-legend-label"});
      label.textContent = `${compactLabel(item.label)} · ${item.value}`;
      svg.append(label);
    });
  }
  function compactLabel(value) { return String(value).length > 16 ? `${String(value).slice(0, 15)}…` : String(value); }

  async function refresh() {
    setStatus(t("insights.loading"));
    try {
      const result = await call("dashboard");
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
    if (createButton) createButton.disabled = true;
    try { await action(); }
    catch { setStatus(t("insights.createError")); }
    finally { busy = false; if (createButton) createButton.disabled = false; }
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

  createForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = questionInput?.value.trim() || "";
    if (!question) return;
    await mutate(async () => {
      const result = await call("create", {question});
      if (questionInput) questionInput.value = "";
      await refresh();
      setStatus(result.explanation || "");
    });
  });
  refreshButton?.addEventListener("click", () => { void refresh(); });
  document.addEventListener("odyssey:interface-language-change", translateStatic);
  translateStatic();
  return {refresh, render};
}
