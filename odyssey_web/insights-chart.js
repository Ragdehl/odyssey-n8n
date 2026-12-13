import {uiText as t} from "./ui-text.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const palette = ["--accent", "--insight-series-2", "--insight-series-3", "--insight-series-4", "--insight-series-5", "--insight-series-6"];

function insightChartTitle(widget, translate) {
  return widget.chart?.title_key ? translate(widget.chart.title_key) : widget.chart?.title || translate("insights.chartError");
}

export function renderInsightsChart(widget, translate = t) {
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
  title.textContent = insightChartTitle(widget, translate);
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
  caption.textContent = `${chart.x_label_key ? translate(chart.x_label_key) : chart.x_label || ""}${chart.x_label_key || chart.x_label ? " · " : ""}${chart.value_label_key ? translate(chart.value_label_key) : chart.value_label || ""}${chart.unit ? ` (${chart.unit})` : ""}`;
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
