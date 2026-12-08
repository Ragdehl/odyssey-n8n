import {uiText as t} from "./ui-text.js";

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
  hermes: {label: "Hermes", paths: ["M12 3a7 7 0 0 0-7 7v2a7 7 0 0 0 14 0v-2a7 7 0 0 0-7-7Z", "M9 10h.01M15 10h.01M9 15h6"]},
  luna: {label: "Hermes", paths: ["M12 3a7 7 0 0 0-7 7v2a7 7 0 0 0 14 0v-2a7 7 0 0 0-7-7Z", "M9 10h.01M15 10h.01M9 15h6"]},
  polaris: {label: "Polaris", paths: ["m12 2 2.4 7.6L22 12l-7.6 2.4L12 22l-2.4-7.6L2 12l7.6-2.4L12 2Z"]},
  nova: {label: "Nova", paths: ["M12 2v20M2 12h20M4.9 4.9l14.2 14.2M19.1 4.9 4.9 19.1", "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z"]},
  vesta: {label: "Vesta", paths: ["M5 10 12 4l7 6v10H5z", "M9 20v-6h6v6"]},
  atlas: {label: "Atlas", paths: ["M3 5h18v14H3z", "M8 5v14M16 5v14M3 12h5m8 0h5"]},
  atenea: {label: "Atenea", paths: ["M12 3 4 7v5c0 4 3 7 8 9 5-2 8-5 8-9V7l-8-4Z", "M8 12h8M12 8v8"]},
  gaia: {label: "Gaia", paths: ["M20 4C10 4 5 8 5 14a6 6 0 0 0 6 6c6 0 9-7 9-16Z", "M4 20c2-5 5-8 10-10"]},
  kronos: {label: "Kronos", paths: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M12 7v5l3 2"]},
  orfeo: {label: "Orfeo", paths: ["M4 9v6M8 6v12m4-16v20m4-16v12m4-9v6"]},
  atom: {label: "Atom", paths: ["M12 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M5 18a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M16 16a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M8 8 6 18m8-9 2 7m-8 3h8"]},
  apolo: {label: "Apolo", paths: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M12 7v10M7 12h10"]},
  circe: {label: "Circe", paths: ["M12 2 4 12l8 10 8-10L12 2Z", "M12 7v10M8 12h8"]},
  iris: {label: "Iris", paths: ["M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z"]},
});

function svgIcon(doc, key) {
  const icon = AI_PRESENTATION[key] ?? {paths: ["M5 5h14v14H5z", "M8 9h8M8 12h8M8 15h5"]};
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
  const tokens = String(value).toLowerCase().split(/[._-]/u);
  return tokens.find((token) => Object.hasOwn(AI_PRESENTATION, token)) ?? null;
}

function stageLabel(stage) {
  const label = STAGE_LABELS[stage] ?? String(stage ?? "").replaceAll("_", " ").replaceAll(".", " · ");
  return label || "Etapa observada";
}

export function createProcessingIndicator(doc = document) {
  const devDetailsEnabled = globalThis.ODYSSEY_DEPLOYMENT?.environment === "DEV";
  const root = doc.createElement("section");
  root.className = `live-progress${devDetailsEnabled ? "" : " live-progress-public"}`;
  root.setAttribute("aria-label", "Progreso aproximado por hitos observados");
  const donut = doc.createElement("span");
  donut.className = "live-progress-donut";
  donut.setAttribute("role", "progressbar");
  donut.setAttribute("aria-valuemin", "0");
  donut.setAttribute("aria-valuemax", "100");
  const percent = doc.createElement("strong");
  percent.className = "live-progress-percent";
  const label = doc.createElement("span");
  label.className = "live-progress-stage";
  const note = doc.createElement("span");
  note.className = "live-progress-note";
  note.textContent = "Estimación aproximada por hitos observados; no estima tiempo restante.";
  const observed = doc.createElement("div");
  observed.className = "live-progress-observed";
  if (!devDetailsEnabled) {
    label.hidden = true;
    note.hidden = true;
    observed.hidden = true;
    root.setAttribute("aria-label", "Odyssey está trabajando");
  }
  donut.append(percent);
  root.append(donut, label, note, observed);

  return {
    element: root,
    update(snapshot) {
      const progress = Number.isFinite(snapshot?.progress) ? Math.min(94, Math.max(0, Math.round(snapshot.progress))) : null;
      const hasObservedStage = snapshot?.available !== false && Boolean(snapshot?.stage);
      donut.className = `live-progress-donut${progress === null || progress === 0 ? " is-indeterminate" : ""}`;
      if (progress === null) {
        donut.removeAttribute?.("aria-valuenow");
        percent.textContent = "";
      } else {
        donut.setAttribute("aria-valuenow", String(progress));
        percent.textContent = `${progress}%`;
        donut.style?.setProperty?.("--progress", `${progress}%`);
      }
      label.textContent = !devDetailsEnabled ? "" : hasObservedStage
        ? (snapshot.stage_view?.label || stageLabel(snapshot.stage))
        : "Esperando el primer hito real del runtime";
      observed.replaceChildren();
      if (devDetailsEnabled && ((Array.isArray(snapshot?.observed_stages) && snapshot.observed_stages.length) ||
          (Array.isArray(snapshot?.observed_activity) && snapshot.observed_activity.length))) {
        observed.append(renderExecutionFlow(doc, {stages: snapshot.observed_stages, activity: snapshot.observed_activity}));
      }
      if (!devDetailsEnabled) percent.textContent = "";
    },
    complete() {
      label.textContent = "Respuesta recibida";
      percent.textContent = "";
      donut.removeAttribute?.("aria-valuenow");
      donut.className = "live-progress-donut";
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
        agent.textContent = key ? AI_PRESENTATION[key].label : (call.name || "IA observada");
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
      title.textContent = key ? AI_PRESENTATION[key].label : entry.name.replaceAll("_", " ");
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
  const stages = Array.isArray(operational?.stages) ? operational.stages : [];
  const activities = Array.isArray(operational?.activity) ? operational.activity : [];
  const activityQueues = new Map();
  for (const entry of activities) {
    const key = aiKey(entry?.name) ?? "other";
    const queue = activityQueues.get(key) ?? [];
    queue.push(entry);
    activityQueues.set(key, queue);
  }
  const matched = new Set();
  const append = (name, outcome, entry = null) => {
    const key = aiKey(name) ?? "other";
    const card = doc.createElement("li");
    card.className = "journey-step";
    card.append(svgIcon(doc, key));
    const content = doc.createElement("div");
    content.className = "journey-step-content";
    const header = doc.createElement("div");
    header.className = "journey-step-heading";
    const title = doc.createElement("strong");
    title.textContent = key === "other" ? String(name || t("journey.ai.other")) : AI_PRESENTATION[key].label;
    const status = doc.createElement("span");
    status.className = "journey-step-status";
    const statusKey = `journey.outcome.${outcome}`;
    status.textContent = t(statusKey) === statusKey ? t("journey.outcome.observed") : t(statusKey);
    header.append(title, status);
    const description = doc.createElement("p");
    description.className = "journey-step-description";
    description.textContent = t(`journey.ai.${key}.description`);
    content.append(header, description);
    const summary = summarizeJourneyActivity(entry, key);
    if (summary) {
      const output = doc.createElement("p");
      output.className = "journey-step-output";
      const label = doc.createElement("span");
      label.className = "journey-output-label";
      label.textContent = `${t("journey.output")}: `;
      output.append(label, doc.createTextNode(summary));
      content.append(output);
    }
    card.append(content);
    root.append(card);
  };
  for (const stage of stages) {
    for (const call of Array.isArray(stage?.provider_calls) ? stage.provider_calls : []) {
      const key = aiKey(call?.name);
      // Provider/stage labels (for example "planner") are not proof of an AI identity.
      if (!key) continue;
      const entry = activityQueues.get(key)?.shift() ?? null;
      if (entry) matched.add(entry);
      append(call?.name, call?.outcome, entry);
    }
  }
  for (const entry of activities) if (!matched.has(entry)) append(entry.name, entry.outcome, entry);
  if (!root.children.length) {
    const empty = doc.createElement("li");
    empty.className = "journey-empty";
    empty.textContent = t("journey.empty");
    root.append(empty);
  }
  return root;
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
  if ((key === "atlas" || key === "atlas_recovery" || key === "atlas_bindings") && Array.isArray(summary.references || summary.bindings)) {
    return (summary.references || summary.bindings).map((row) => [display(row.mention || row.ref), display(row.name), display(row.type), display(row.state || row.status)].filter(Boolean).join(" · ")).join("; ");
  }
  if (key === "gaia" && Array.isArray(summary.identities)) {
    return summary.identities.map((row) => [display(row.decision), display(row.name), display(row.note_type)].filter(Boolean).join(" · ")).join("; ");
  }
  if (key === "polaris") return [display(summary.destination) && t("journey.destination", {value: display(summary.destination)}), display(summary.calendar_date) && t("journey.date", {value: display(summary.calendar_date)})].filter(Boolean).join(" · ");
  if (key === "vesta" || key === "vesta_properties") {
    if (!Array.isArray(summary.properties)) return "";
    return summary.properties.map((row) => [display(row.field), display(row.op), display(row.value)].filter(Boolean).join(": ")).filter(Boolean).join("; ");
  }
  if (key === "nova" || key === "nova_facts") return display(summary.fact);
  if (key === "apolo") return display(summary.answer);
  return "";
}
