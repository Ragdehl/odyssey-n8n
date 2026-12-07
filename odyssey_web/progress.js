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
  gaia: {label: "Gaia", paths: ["M20 4C10 4 5 8 5 14a6 6 0 0 0 6 6c6 0 9-7 9-16Z", "M4 20c2-5 5-8 10-10"]},
  kronos: {label: "Kronos", paths: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M12 7v5l3 2"]},
  orfeo: {label: "Orfeo", paths: ["M4 9v6M8 6v12m4-16v20m4-16v12m4-9v6"]},
  atom: {label: "Atom", paths: ["M12 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M5 18a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M16 16a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M8 8 6 18m8-9 2 7m-8 3h8"]},
  apolo: {label: "Apolo", paths: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M12 7v10M7 12h10"]},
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
  const root = doc.createElement("section");
  root.className = "live-progress";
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
      label.textContent = hasObservedStage
        ? (snapshot.stage_view?.label || stageLabel(snapshot.stage))
        : "Esperando el primer hito real del runtime";
      observed.replaceChildren();
      if (Array.isArray(snapshot?.observed_stages) && snapshot.observed_stages.length) {
        observed.append(renderExecutionFlow(doc, {stages: snapshot.observed_stages}));
      }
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
  if (!stages.length) {
    const empty = doc.createElement("p");
    empty.className = "execution-flow-empty";
    empty.textContent = "El detalle recibido no incluye etapas; no se puede reconstruir el flujo a partir de las métricas de cola.";
    root.append(empty);
    return root;
  }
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
  return root;
}
