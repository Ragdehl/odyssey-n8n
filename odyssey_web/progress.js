import {uiPropertyLabel, uiText as t} from "./ui-text.js";

const POLL_MS = 350;
const SVG_NS = "http://www.w3.org/2000/svg";

const STAGE_LABELS = Object.freeze({
  received: "Solicitud recibida por la cola",
  starting: "Esperando el primer hito del runtime",
  "planner.started": "Preparación de la solicitud en curso",
  "planner.ready": "Preparación lista para ejecutar",
  "action.write.started": "Operación Core en ejecución",
  finalizing: "Finalizando y persistiendo el resultado",
  complete: "Resultado persistido",
});

const AI_PRESENTATION = Object.freeze({
  hermes: {paths: ["M21 3C14 3 6 6 4 12c-1 3 0 6 3 7 6 2 11-6 14-16Z", "M4 21c4-5 8-9 13-13", "m8 16-1-4m5 1-1-4m5 1-1-4"]},
  polaris: {paths: ["m12 2 2.4 7.6L22 12l-7.6 2.4L12 22l-2.4-7.6L2 12l7.6-2.4L12 2Z"]},
  nova: {paths: ["M12 2v20M2 12h20M4.9 4.9l14.2 14.2M19.1 4.9 4.9 19.1", "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z"]},
  vesta: {paths: ["M5 10 12 4l7 6v10H5z", "M9 20v-6h6v6"]},
  atlas: {paths: ["M3 5h18v14H3z", "M8 5v14M16 5v14M3 12h5m8 0h5"]},
  atenea: {paths: ["M12 3 4 7v5c0 4 3 7 8 9 5-2 8-5 8-9V7l-8-4Z", "M8 12h8M12 8v8"]},
  gaia: {paths: ["M20 4C10 4 5 8 5 14a6 6 0 0 0 6 6c6 0 9-7 9-16Z", "M4 20c2-5 5-8 10-10"]},
  kronos: {paths: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M12 7v5l3 2"]},
  orfeo: {paths: ["M4 9v6M8 6v12m4-16v20m4-16v12m4-9v6"]},
  atom: {paths: ["M12 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M5 18a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M16 16a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M8 8 6 18m8-9 2 7m-8 3h8"]},
  apolo: {paths: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M12 7v10M7 12h10"]},
  circe: {paths: ["M12 2 4 12l8 10 8-10L12 2Z", "M12 7v10M8 12h8"]},
  iris: {paths: ["M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z"]},
  agent: {paths: ["M4 5h16v11H9l-5 4V5Z", "M12 8l1 2 2 1-2 1-1 2-1-2-2-1 2-1 1-2Z"]},
});
const COLORED_NOTE_TYPES = new Set(["person", "project", "document", "calendar_day"]);

function svgIcon(doc, key) {
  const icon = AI_PRESENTATION[key === "athena_guide" ? "atenea" : key] ?? {paths: ["M5 5h14v14H5z", "M8 9h8M8 12h8M8 15h5"]};
  const svg = doc.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  for (const data of icon.paths) {
    const path = doc.createElementNS(SVG_NS, "path");
    path.setAttribute("d", data);
    svg.append(path);
  }
  return svg;
}

function aiKey(value = "") {
  if (String(value).toLowerCase() === "athena_guide") return "athena_guide";
  const tokens = String(value).toLowerCase().split(/[._-]/u);
  const found = tokens.find((token) => token === "luna" || Object.hasOwn(AI_PRESENTATION, token)) ?? null;
  return found === "luna" ? "hermes" : found;
}

function stageLabel(stage) {
  const label = STAGE_LABELS[stage] ?? String(stage ?? "").replaceAll("_", " ").replaceAll(".", " · ");
  return label || "Etapa observada";
}

export function createProcessingIndicator(doc = document) {
  const devPercentEnabled = globalThis.ODYSSEY_DEPLOYMENT?.environment === "DEV";
  const root = doc.createElement("section");
  root.className = "live-progress live-progress-public";
  root.setAttribute("aria-label", t("journey.progress"));
  const donut = doc.createElement("span");
  donut.className = "live-progress-donut";
  donut.setAttribute("role", "progressbar");
  donut.setAttribute("aria-valuemin", "0");
  donut.setAttribute("aria-valuemax", "100");
  const percent = doc.createElement("strong");
  percent.className = "live-progress-percent";
  donut.append(percent);
  root.append(donut);

  return {
    element: root,
    update(snapshot) {
      const progress = Number.isFinite(snapshot?.progress)
        ? Math.min(snapshot?.successful === true && snapshot.progress === 100 ? 100 : 94, Math.max(0, Math.round(snapshot.progress)))
        : null;
      donut.className = `live-progress-donut${progress === null || progress === 0 ? " is-indeterminate" : ""}`;
      if (progress === null) {
        donut.removeAttribute?.("aria-valuenow");
        percent.textContent = "";
      } else {
        donut.setAttribute("aria-valuenow", String(progress));
        percent.textContent = devPercentEnabled ? `${progress}%` : "";
        donut.style?.setProperty?.("--progress", `${progress}%`);
      }
    },
    complete({success = false} = {}) {
      donut.className = "live-progress-donut";
      if (success) {
        donut.setAttribute("aria-valuenow", "100");
        percent.textContent = devPercentEnabled ? "100%" : "";
        donut.style?.setProperty?.("--progress", "100%");
      } else {
        percent.textContent = "";
        donut.removeAttribute?.("aria-valuenow");
      }
    },
  };
}

export function startProgressPolling({
  requestId, requestProgress, onProgress,
  setTimeoutImpl = setTimeout, clearTimeoutImpl = clearTimeout,
}) {
  let stopped = false;
  let timer = null;
  let lastSequence = -1;
  const poll = async () => {
    if (stopped) return;
    try {
      const snapshot = await requestProgress(requestId);
      const sequence = snapshot?.sequence;
      if (!stopped && snapshot && typeof snapshot === "object" &&
          (snapshot.request_id === undefined || snapshot.request_id === requestId) &&
          (!Number.isSafeInteger(sequence) || sequence > lastSequence)) {
        if (Number.isSafeInteger(sequence)) lastSequence = sequence;
        onProgress(snapshot);
      }
    } catch {
      // Progress is optional presentation; the product request remains authoritative.
    }
    if (!stopped) {
      timer = setTimeoutImpl(poll, POLL_MS);
      timer?.unref?.();
    }
  };
  void poll();
  return () => { stopped = true; if (timer !== null) clearTimeoutImpl(timer); };
}

/** Render only recorded stages and provider calls, preserving their reported order and repetition. */
export function renderExecutionFlow(doc, operational = {}) {
  const root = doc.createElement("section");
  root.className = "execution-flow";
  const stages = Array.isArray(operational?.stages) ? operational.stages : [];
  const activity = Array.isArray(operational?.activity) ? operational.activity : [];
  if (!stages.length && !activity.length) {
    const empty = doc.createElement("p");
    empty.className = "execution-flow-empty";
    empty.textContent = "El detalle recibido no incluye etapas; no se puede reconstruir el flujo a partir de las métricas de cola.";
    root.append(empty);
    return root;
  }
  if (stages.length) {
    const hint = doc.createElement("p");
    hint.className = "execution-flow-hint";
    hint.textContent = "Secuencia observada · desliza horizontalmente para ver todas las etapas";
    const list = doc.createElement("ol");
    list.className = "execution-flow-stages";
  for (const stage of stages) {
    const card = doc.createElement("li");
    card.className = "execution-flow-stage";
    const title = doc.createElement("h4");
    title.append(svgIcon(doc, aiKey(stage.name)));
    const titleText = doc.createElement("span");
    titleText.textContent = stageLabel(stage.name);
    title.append(titleText);
    const status = doc.createElement("p");
    status.className = "execution-flow-status";
    status.textContent = [stage.outcome, typeof stage.duration_ms === "number" ? `${Math.round(stage.duration_ms)} ms` : ""].filter(Boolean).join(" · ");
    card.append(title, status);
    const calls = Array.isArray(stage.provider_calls) ? stage.provider_calls : [];
    if (calls.length) {
      const providers = doc.createElement("ol");
      providers.className = "execution-flow-providers";
      for (const call of calls) {
        const row = doc.createElement("li");
        row.className = "execution-flow-provider";
        const key = aiKey(call.name);
        row.append(svgIcon(doc, key));
        const agent = doc.createElement("strong");
        agent.textContent = key ? t(`journey.ai.${key}.name`, {}, doc) : (call.name || "IA observada");
        const detail = doc.createElement("span");
        detail.textContent = [call.model, call.outcome, typeof call.duration_ms === "number" ? `${Math.round(call.duration_ms)} ms` : ""].filter(Boolean).join(" · ");
        row.append(agent, detail);
        providers.append(row);
      }
      card.append(providers);
    }
    list.append(card);
  }
    root.append(hint, list);
  }
  if (activity.length) {
    const heading = doc.createElement("h4");
    heading.className = "execution-flow-summary-heading";
    heading.textContent = "Resultados observados por IA";
    const list = doc.createElement("ol");
    list.className = "execution-flow-summaries";
    for (const entry of activity) {
      if (!entry || typeof entry.name !== "string") continue;
      const item = doc.createElement("li");
      item.className = "execution-flow-summary";
      const key = aiKey(entry.name);
      item.append(svgIcon(doc, key));
      const content = doc.createElement("div");
      const title = doc.createElement("strong");
      title.textContent = key ? t(`journey.ai.${key}.name`, {}, doc) : entry.name.replaceAll("_", " ");
      const status = doc.createElement("span");
      status.className = "execution-flow-summary-status";
      status.textContent = outcomeLabel(entry.outcome);
      content.append(title, status);
      const summary = documentLine(doc, summarizeActivity(entry));
      if (summary) content.append(summary);
      item.append(content);
      list.append(item);
    }
    root.append(heading, list);
  }
  return root;
}

function outcomeLabel(value) {
  return ({completed: "Completada", failed: "Fallida", skipped: "Omitida", observed: "Resultado utilizado"})[value] ?? "Resultado registrado";
}

function documentLine(doc, text) {
  if (!text) return null;
  const line = doc.createElement("p");
  line.className = "execution-flow-summary-text";
  line.textContent = text;
  return line;
}

function summarizeActivity(entry) {
  const summary = entry.summary && typeof entry.summary === "object" ? entry.summary : {};
  if (entry.name === "hermes" && Array.isArray(summary.references)) {
    return summary.references.map((row) => [row.mention, row.cardinality === "set" ? "conjunto" : row.cardinality === "single" ? "individual" : ""].filter(Boolean).join(" · ")).filter(Boolean).join("; ");
  }
  if (entry.name === "kronos" && Array.isArray(summary.expressions)) {
    return summary.expressions.map((row) => [row.meaning, row.start, row.end, row.precision].filter(Boolean).join(" · ")).join("; ") || "Sin expresiones temporales observadas.";
  }
  if ((entry.name === "atlas_recovery" || entry.name === "atlas_bindings") && Array.isArray(summary.references || summary.bindings)) {
    return (summary.references || summary.bindings).map((row) => [row.mention || row.ref, row.name, row.type, row.state || row.status].filter(Boolean).join(" · ")).join("; ");
  }
  if (entry.name === "gaia" && Array.isArray(summary.identities)) {
    return summary.identities.map((row) => [row.decision === "create" ? "Crear" : row.decision, row.name, row.note_type].filter(Boolean).join(" · ")).join("; ");
  }
  if (entry.name === "polaris") return [summary.destination && `Destino: ${summary.destination}`, summary.calendar_date && `Fecha: ${summary.calendar_date}`].filter(Boolean).join(" · ");
  if (entry.name === "vesta_properties" && Array.isArray(summary.properties)) {
    return summary.properties.map((row) => [row.field, row.op === "set" ? "asignar" : row.op, Array.isArray(row.value) ? row.value.join(", ") : row.value].filter(Boolean).join(": ")).join("; ");
  }
  if (entry.name === "nova_facts") return summary.fact || "No se produjo un fact.";
  if (entry.name === "apolo") return summary.answer || "Sin respuesta de Apolo.";
  return "";
}

/** Present only durable, structured stage receipts; omit prompts, models, timings and raw JSON. */
export function renderJourneyFlow(doc, operational = {}) {
  const root = doc.createElement("ol");
  root.className = "journey-steps";
  const summaries = Array.isArray(operational?.activity) ? operational.activity : [];
  // Supplement structured summaries with agents evidenced by actual provider
  // receipts. Never infer an agent from a generic pipeline stage, nor duplicate
  // an agent already represented by a summary.
  const summarizedAgents = new Set(summaries.map(entry => aiKey(entry?.name)).filter(Boolean));
  const receipts = (Array.isArray(operational?.stages) ? operational.stages : [])
    .flatMap(stage => (Array.isArray(stage?.provider_calls) ? stage.provider_calls : [])
      .filter(call => call && aiKey(call.name) && !summarizedAgents.has(aiKey(call.name)) &&
        call.outcome !== "skipped" && call.outcome !== "not_called")
      .map(call => ({name: call.name, outcome: call.outcome, receiptOnly: true, summary: {}})));
  const activities = [...summaries, ...receipts];
  const groups = new Map();
  for (const [index, entry] of activities.entries()) {
    if (!entry || typeof entry.name !== "string") continue;
    if (entry.name.trim().toLowerCase() === "hades") continue;
    const key = aiKey(entry.name) ?? "other";
    const unitId = typeof entry.unit_id === "string" && /^\d+$/.test(entry.unit_id) ? entry.unit_id : null;
    const groupKey = `${key}\u0000${unitId ?? ""}`;
    const group = groups.get(groupKey) ?? {key, entries: [], unitId, lastIndex: index};
    group.entries.push(entry);
    group.lastIndex = index;
    groups.set(groupKey, group);
  }
  const append = ({key, entries, unitId, lastIndex}) => {
    const last = entries.at(-1);
    const card = doc.createElement("li");
    card.className = "journey-step";
    card.append(svgIcon(doc, key));
    const content = doc.createElement("div");
    content.className = "journey-step-content";
    const header = doc.createElement("div");
    header.className = "journey-step-heading";
    const title = doc.createElement("strong");
    title.textContent = key === "other" ? t("journey.ai.other") : t(`journey.ai.${key}.name`, {}, doc);
    const status = doc.createElement("span");
    status.className = "journey-step-status";
    // A finished request closes an agent whose last round never reported its end: it is not
    // still running. After a failure it reads as interrupted; otherwise as recorded.
    const terminalKind = operational?.terminal?.kind;
    const outcome = last?.outcome === "started" && terminalKind
      ? (["error", "cancelled"].includes(terminalKind) ? "interrupted" : "observed")
      : last?.outcome ?? "observed";
    const statusKey = `journey.outcome.${outcome}`;
    status.textContent = t(statusKey, {}, doc) === statusKey ? t("journey.outcome.observed", {}, doc) : t(statusKey, {}, doc);
    header.append(title, status);
    const description = doc.createElement("p");
    description.className = "journey-step-description";
    description.textContent = t(`journey.ai.${key}.description`, {}, doc);
    content.append(header, description);
    if (unitId !== null) {
      const unit = doc.createElement("span");
      unit.className = "journey-unit";
      unit.textContent = t("journey.unit", {value: Number(unitId) + 1});
      header.append(unit);
      const references = resolvedUnitContext(activities, unitId, key, lastIndex) ?? [];
      for (const reference of references) {
        const chip = doc.createElement("span");
        chip.className = `journey-reference${COLORED_NOTE_TYPES.has(reference.type) ? ` type-${reference.type}` : ""}`;
        chip.textContent = reference.name;
        chip.setAttribute("aria-label", reference.type ? `${localizedNoteType(reference.type)}: ${reference.name}` : reference.name);
        header.append(chip);
      }
    }
    const rendered = new Set();
    const explanations = new Set();
    for (const entry of entries) {
      const summary = entry.receiptOnly ? "" : summarizeJourneyActivity(entry, key);
      if (summary && !rendered.has(summary)) {
        rendered.add(summary);
        const output = doc.createElement("p");
        output.className = "journey-step-output";
        output.textContent = summary;
        content.append(output);
      }
      const explanation = entry?.summary?.explanation;
      if (typeof explanation === "string" && explanation.trim() && !explanations.has(explanation.trim())) {
        explanations.add(explanation.trim());
        const note = doc.createElement("p");
        note.className = "journey-step-explanation";
        note.textContent = `${t("journey.explanation")}: ${explanation}`;
        content.append(note);
      }
    }
    card.append(content);
    root.append(card);
  };
  for (const group of groups.values()) append(group);
  if (!root.children.length) {
    const empty = doc.createElement("li");
    empty.className = "journey-empty";
    empty.textContent = operational?.live ? t("journey.waiting") : t("journey.empty");
    root.append(empty);
  }
  return root;
}

function resolvedUnitContext(activities, unitId, stageKey, throughIndex) {
  if (stageKey === "hermes") return [];
  const mentions = new Set();
  for (const [index, entry] of activities.entries()) {
    if (index > throughIndex) break;
    if (aiKey(entry?.name) !== "hermes" || entry.unit_id !== unitId || !Array.isArray(entry.summary?.references)) continue;
    for (const reference of entry.summary.references) {
      if (typeof reference.mention === "string" && reference.mention.trim()) mentions.add(reference.mention.trim());
    }
  }
  if (!mentions.size) return null;
  const matches = [];
  for (const [index, entry] of activities.entries()) {
    if (index > throughIndex) break;
    const key = aiKey(entry?.name);
    if (!String(key ?? "").startsWith("atlas") || entry.unit_id !== unitId) continue;
    const references = entry.summary?.references ?? entry.summary?.bindings;
    if (!Array.isArray(references)) continue;
    for (const reference of references) {
      const state = reference.state ?? reference.status;
      const mention = typeof reference.mention === "string" ? reference.mention.trim() : "";
      if (state === "resolved" && mentions.has(mention) && typeof reference.name === "string" && reference.name.trim()) {
        matches.push({name: reference.name.trim(), type: typeof reference.type === "string" ? reference.type : null});
      }
    }
  }
  const unique = [...new Map(matches.map((match) => [`${match.name}\u0000${match.type ?? ""}`, match])).values()];
  return unique;
}

function summarizeJourneyActivity(entry, key) {
  if (!entry || !entry.summary || typeof entry.summary !== "object") return "";
  const summary = entry.summary;
  const display = (value) => {
    if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
    if (Array.isArray(value)) return value.filter((item) => ["string", "number", "boolean"].includes(typeof item)).map(String).join(", ");
    return "";
  };
  if (key === "hermes" && Array.isArray(summary.references)) {
    return summary.references.map((row) => {
      const cardinality = row.cardinality === "set" ? t("journey.set") : row.cardinality === "single" ? t("journey.single") : "";
      return [display(row.mention), cardinality].filter(Boolean).join(" · ");
    }).filter(Boolean).join("; ");
  }
  if (key === "kronos" && Array.isArray(summary.expressions)) {
    return summary.expressions.map((row) => [display(row.meaning), display(row.start) && t("journey.from", {value: display(row.start)}), display(row.end) && t("journey.to", {value: display(row.end)}), display(row.precision)].filter(Boolean).join(" · ")).join("; ");
  }
  if (key === "orfeo" && Array.isArray(summary.units)) {
    return summary.units.map((row) => [t("journey.unit", {value: display(row.unit)}), localizedOperation(row.operation), row.fact && t("journey.fact", {value: display(row.fact)}), row.instructions && t("journey.instructions", {value: display(row.instructions)})].filter(Boolean).join(" · ")).filter(Boolean).join("; ");
  }
  if (key === "circe") {
    return [summary.status && localizedOutcome(summary.status), summary.instructions && t("journey.instructions", {value: display(summary.instructions)})].filter(Boolean).join(" · ");
  }
  if ((key === "atlas" || key === "atlas_recovery" || key === "atlas_bindings") && Array.isArray(summary.references || summary.bindings)) {
    return (summary.references || summary.bindings).map((row) => [display(row.mention), localizedOutcome(row.state || row.status)].filter(Boolean).join(" · ")).filter(Boolean).join("; ");
  }
  if (key === "gaia" && Array.isArray(summary.identities)) {
    return summary.identities.map((row) => [localizedOutcome(row.decision), display(row.name), localizedNoteType(row.note_type)].filter(Boolean).join(" · ")).join("; ");
  }
  if (key === "polaris") return [localizedDestination(summary.destination) && t("journey.destination", {value: localizedDestination(summary.destination)}), display(summary.calendar_date) && t("journey.date", {value: display(summary.calendar_date)})].filter(Boolean).join(" · ");
  if (key === "vesta" || key === "vesta_properties") {
    if (!Array.isArray(summary.properties)) return "";
    return summary.properties.map((row) => {
      const propertyLabel = uiPropertyLabel(display(row.property)) || t("journey.propertyChange");
      return [propertyLabel, display(row.value)].filter(Boolean).join(": ");
    }).filter(Boolean).join("; ");
  }
  if (key === "nova" || key === "nova_facts") return display(summary.fact);
  if (key === "apolo") return display(summary.answer);
  if (key === "agent") {
    const tools = Array.isArray(summary.tools) ? summary.tools.map(localizedTool).filter(Boolean) : [];
    return [Number.isSafeInteger(summary.round) && t("journey.round", {value: summary.round}), tools.join(", ")].filter(Boolean).join(" · ");
  }
  return "";
}

function localizedTool(value) {
  if (typeof value !== "string") return "";
  const key = `journey.tool.${value}`;
  return t(key) === key ? value : t(key);
}

function localizedOutcome(value) {
  const special = {resolved: "resolved", ambiguous: "ambiguous", incomplete: "incomplete", not_found: "notFound", not_required: "notRequired", create: "create", update: "update", clarify: "clarification", ready: "completed", no_op: "skipped"}[value];
  const key = `journey.outcome.${special ?? value}`;
  return t(key) === key ? "" : t(key);
}

function localizedOperation(value) {
  if (typeof value !== "string") return "";
  const normalized = value.toUpperCase();
  const key = `journey.operation.${normalized}`;
  return t(key) === key ? "" : t(key);
}

function localizedNoteType(value) {
  if (typeof value !== "string") return "";
  const key = `type.${value}`;
  return t(key) === key ? "" : t(key);
}

function localizedDestination(value) {
  if (typeof value !== "string") return "";
  const normalized = value.toLowerCase();
  if (normalized === "calendar") return t("journey.calendar");
  if (normalized === "self" || normalized === "user") return t("journey.self");
  const noteType = localizedNoteType(value);
  return noteType || value;
}

// Discreet estimated cost of one message: total beside the journey title, one line per agent.
// The numbers come from the server's estimate; nothing here prices or counts anything again.

export function formatUsd(amount, doc = globalThis.document) {
  const language = doc?.documentElement?.lang || "es";
  const digits = amount >= 1 ? {minimumFractionDigits: 2, maximumFractionDigits: 2} : {maximumSignificantDigits: 2};
  return new Intl.NumberFormat(language, {style: "currency", currency: "USD", ...digits}).format(amount);
}

export function compactTokens(count) {
  if (!Number.isInteger(count) || count < 0) return "?";
  if (count < 1000) return String(count);
  if (count < 1_000_000) return `${count < 10_000 ? (count / 1000).toFixed(1).replace(/\.0$/u, "") : Math.round(count / 1000)}K`;
  return `${(count / 1_000_000).toFixed(1).replace(/\.0$/u, "")}M`;
}

function amountLabel(value, doc) {
  if (value.status === "unavailable" || typeof value.amount_usd !== "number") return t("cost.unknown", {}, doc);
  return t(value.status === "partial" ? "cost.partial" : "cost.total", {amount: formatUsd(value.amount_usd, doc)}, doc);
}

// The short text shown beside the journey title, or null when no cost was recorded.
export function costSummaryText(cost, doc = globalThis.document) {
  if (!cost) return null;
  const amount = amountLabel(cost, doc);
  return cost.replayed ? `${amount} · ${t("cost.replayed", {}, doc)}` : amount;
}

export function renderCostSummary(doc, cost) {
  const text = costSummaryText(cost, doc);
  if (!text) return null;
  const element = doc.createElement("span");
  element.className = `journey-cost journey-cost-${cost.status}`;
  element.textContent = text;
  element.title = t("cost.basis", {date: cost.pricing_basis}, doc);
  return element;
}

export function renderCostBreakdown(doc, cost) {
  if (!cost || !Array.isArray(cost.by_agent) || !cost.by_agent.length) return null;
  const list = doc.createElement("ul");
  list.className = "journey-costs";
  list.setAttribute("aria-label", t("cost.title", {}, doc));
  for (const row of cost.by_agent) {
    const item = doc.createElement("li");
    item.className = `journey-cost-row journey-cost-${row.status}`;
    const key = `cost.agent.${row.agent}`;
    const name = t(key, {}, doc);
    const parts = [`${name === key ? row.agent : name} ${amountLabel(row, doc)}`];
    if (row.tokens) {
      parts.push(t("cost.tokens", {
        input: compactTokens(row.tokens.input), cached: compactTokens(row.tokens.cached_input), output: compactTokens(row.tokens.output),
      }, doc));
    }
    if (row.unknown_calls) parts.push(t("cost.partialNote", {count: row.unknown_calls}, doc));
    item.textContent = parts.join(" · ");
    list.append(item);
  }
  return list;
}
