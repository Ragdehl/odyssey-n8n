const SVG_NS = "http://www.w3.org/2000/svg";

const ICON_PATHS = Object.freeze({
  chat: ["M21 12a8 8 0 0 1-8 8H7l-4 2 1.3-4.2A8 8 0 1 1 21 12Z"],
  notes: ["M6 3h9l3 3v15H6z", "M14 3v5h4", "M9 12h6M9 16h6"],
  calendar: ["M5 5h14v14H5z", "M8 3v4M16 3v4M5 9h14", "M9 13h2v2H9z"],
  expand: ["M3 9V3h6M3 3l7 7", "M15 3h6v6M21 3l-7 7", "M3 15v6h6M3 21l7-7", "M21 15v6h-6m6 0-7-7"],
  collapse: ["M9 3v6H3M3 3l7 7", "M15 3v6h6m0-6-7 7", "M3 15h6v6M3 21l7-7", "M21 15h-6v6m6 0-7-7"],
  insights: ["M4 19V9h4v10zM10 19V4h4v15zM16 19v-7h4v7z"],
  map: ["m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3z", "M9 3v15M15 6v15"],
  map: ["m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3z", "M9 3v15M15 6v15"],
  send: ["M21.5 2.5 10 14", "m21.5 2.5-7 19-4.5-7.5-7.5-4.5 19-7Z"],
  orfeo: ["M4 9v6M8 6v12m4-16v20m4-16v12m4-9v6"],
  atlas: ["M3 5h18v14H3z", "M8 5v14M16 5v14M3 12h5m8 0h5"],
  iris: ["M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z"],
  filter: ["M3 5h18l-7 8v5l-4 2v-7L3 5Z"],
  sparkle: ["m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3Z", "m19 15 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z"],
  info: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z", "M12 11v5", "M12 8h.01"],
  users: ["M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z", "M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"],
  plus: ["M12 5v14M5 12h14"],
  minus: ["M5 12h14"],
  drag: ["M8 5a1 1 0 1 0 0 .01M8 12a1 1 0 1 0 0 .01M8 19a1 1 0 1 0 0 .01M16 5a1 1 0 1 0 0 .01M16 12a1 1 0 1 0 0 .01M16 19a1 1 0 1 0 0 .01"],
  resize: ["M5 19 19 5", "M11 5h8v8", "M5 13v6h6"],
  edit: ["m4 16.5-.8 4.3 4.3-.8L20 7.5 16.5 4 4 16.5Z", "m14.8 5.7 3.5 3.5"],
  check: ["m5 12 4 4L19 6"],
  trash: ["M4 7h16", "M10 11v6M14 11v6", "m5 7 1 14h12l1-14", "M9 7V4h6v3"],
  archive: ["M4 5h16v4H4z", "M6 9v10h12V9", "M9 13h6"],
  refresh: ["M20 7v5h-5", "M4 17v-5h5", "M5.6 9A7 7 0 0 1 18 6l2 6", "M18.4 15A7 7 0 0 1 6 18l-2-6"],
  eye: ["M2.5 12s3.3-6 9.5-6 9.5 6 9.5 6-3.3 6-9.5 6-9.5-6-9.5-6Z", "M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z"],
  "chevron-down": ["m6 9 6 6 6-6"],
  "chevron-up": ["m6 15 6-6 6 6"],
  "chevron-up": ["m6 15 6-6 6 6"],
  today: ["M5 5h14v15H5z", "M8 3v4M16 3v4M5 9h14", "m9 14 2 2 4-4"],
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
