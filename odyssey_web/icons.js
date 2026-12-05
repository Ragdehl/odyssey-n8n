const SVG_NS = "http://www.w3.org/2000/svg";

const ICON_PATHS = Object.freeze({
  chat: ["M20.5 11.5a8 8 0 0 1-8 8H7l-4 2 1.2-4A8 8 0 1 1 20.5 11.5Z", "M8 10h8M8 14h5"],
  notes: ["M6 3.5h12a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-13a2 2 0 0 1 2-2Z", "M8 8h8M8 12h8M8 16h5"],
  calendar: ["M5 4.5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-12a2 2 0 0 1 2-2Z", "M7.5 2.5v4M16.5 2.5v4M3 9h18", "M8 13h.01M12 13h.01M16 13h.01M8 17h.01M12 17h.01"],
  send: ["M21.5 2.5 10 14", "m21.5 2.5-7 19-4.5-7.5-7.5-4.5 19-7Z"],
  filter: ["M3 5h18l-7 8v5l-4 2v-7L3 5Z"],
  sparkle: ["m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3Z", "m19 15 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z"],
  info: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z", "M12 11v5", "M12 8h.01"],
  "chevron-left": ["m15 18-6-6 6-6"],
  "chevron-right": ["m9 18 6-6-6-6"],
  close: ["m18 6-12 12M6 6l12 12"],
  moon: ["M20.5 15.4A8.5 8.5 0 0 1 8.6 3.5 8.5 8.5 0 1 0 20.5 15.4Z"],
  sun: ["M12 3v2M12 19v2M3 12h2M19 12h2M5.64 5.64l1.42 1.42m9.88 9.88 1.42 1.42m0-12.72-1.42 1.42m-9.88 9.88-1.42 1.42", "M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z"],
});

/** Build a small, decorative Odyssey SVG from the shared action icon set. */
export function createIcon(name, documentImpl = globalThis.document) {
  const paths = ICON_PATHS[name];
  if (!paths || !documentImpl) throw new TypeError("Unknown Odyssey icon.");
  const svg = documentImpl.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `odyssey-icon icon-${name.replaceAll(" ", "-")}`);
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  for (const data of paths) {
    const path = documentImpl.createElementNS(SVG_NS, "path");
    path.setAttribute("d", data);
    svg.append(path);
  }
  return svg;
}
