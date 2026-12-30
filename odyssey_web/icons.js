const SVG_NS = "http://www.w3.org/2000/svg";

const ICON_PATHS = Object.freeze({
  chat: ["M21 12a8 8 0 0 1-8 8H7l-4 2 1.3-4.2A8 8 0 1 1 21 12Z"],
  notes: ["M6 3h9l3 3v15H6z", "M14 3v5h4", "M9 12h6M9 16h6"],
  calendar: ["M5 5h14v14H5z", "M8 3v4M16 3v4M5 9h14", "M9 13h2v2H9z"],
  forge: ["M2 7h4l2 2h13v1a4 4 0 0 1-4 4H9C5 14 3 11 2 7Z", "M10 14v3m6-3v3", "M6 21h12l-1.5-4h-9Z"],
  bell: ["M6 16v-5a6 6 0 0 1 12 0v5l2 2H4z", "M10 20a2 2 0 0 0 4 0"],
  expand: ["M3 9V3h6M3 3l7 7", "M15 3h6v6M21 3l-7 7", "M3 15v6h6M3 21l7-7", "M21 15v6h-6m6 0-7-7"],
  collapse: ["M9 3v6H3M3 3l7 7", "M15 3v6h6m0-6-7 7", "M3 15h6v6M3 21l7-7", "M21 15h-6v6m6 0-7-7"],
  insights: ["M4 19V9h4v10zM10 19V4h4v15zM16 19v-7h4v7z"],
  olimpo: ["M3 9 12 4l9 5H3Z", "M5 9v9M9.5 9v9M14.5 9v9M19 9v9", "M3 20h18"],
  gaia: ["M12 21c-4.5-3-7-6.4-7-10a7 7 0 0 1 14 0c0 3.6-2.5 7-7 10Z", "M12 21V11M12 15l-3-3M12 13l3-3"],
  map: ["m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3z", "M9 3v15M15 6v15"],
  map: ["m3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3z", "M9 3v15M15 6v15"],
  send: ["M21.5 2.5 10 14", "m21.5 2.5-7 19-4.5-7.5-7.5-4.5 19-7Z"],
  orfeo: ["M4 9v6M8 6v12m4-16v20m4-16v12m4-9v6"],
  atlas: ["M3 5h18v14H3z", "M8 5v14M16 5v14M3 12h5m8 0h5"],
  iris: ["M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z"],
  filter: ["M3 5h18l-7 8v5l-4 2v-7L3 5Z"],
  flag: ["M5 21V4", "M5 4h12l-2.5 4 2.5 4H5"],
  alert: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M12 7.5v5.5", "M12 16.5v.5"],
  sparkle: ["m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3Z", "m19 15 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z"],
  info: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z", "M12 11v5", "M12 8h.01"],
  users: ["M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z", "M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"],
  plus: ["M12 5v14M5 12h14"],
  link: ["M10 14a5 5 0 0 0 7.07 0l3-3a5 5 0 0 0-7.07-7.07l-1 1", "M14 10a5 5 0 0 0-7.07 0l-3 3a5 5 0 0 0 7.07 7.07l1-1"],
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

const SPEAKER_MARKS = Object.freeze({
  atlas: ["M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17Z", "M3.5 12h17M12 3.5c-5 5-5 12 0 17m0-17c5 5 5 12 0 17", "M5.2 7.8h13.6M5.2 16.2h13.6"],
  athena_guide: ["M12 3.1c-4.4 0-7.5 3.1-7.5 7.2 0 1.5.5 2.8 1.3 3.9L5 20l5.2-1.6c.6.2 1.2.3 1.8.3 4.4 0 7.5-3.1 7.5-7.2S16.4 3.1 12 3.1Z", "M8 10.1a1.2 1.2 0 1 0 0 .01M16 10.1a1.2 1.2 0 1 0 0 .01", "M8.2 14c1.1 1.1 2.3 1.6 3.8 1.6s2.7-.5 3.8-1.6", "M4.6 7.3 12 4.4l7.4 2.9"],
  odyssey: ["M12 3.5 14.3 9.7 20.5 12l-6.2 2.3L12 20.5l-2.3-6.2L3.5 12l6.2-2.3L12 3.5Z", "M17.5 4.5v3M16 6h3"],
  apolo: ["M12 4.2a4.2 4.2 0 1 0 0 8.4 4.2 4.2 0 0 0 0-8.4Z", "M5.2 20v-1.6a6.8 6.8 0 0 1 13.6 0V20", "M19 5v3M17.5 6.5h3"],
  hefesto: ["M4 19h16M6 16h12l-1.5-5h-9L6 16Z", "m9 10 5-6 2 1-4 5", "M8 16v3M16 16v3"],
  iris: ["M3.3 12s3-5.3 8.7-5.3 8.7 5.3 8.7 5.3-3 5.3-8.7 5.3S3.3 12 3.3 12Z", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z", "M18.5 5.5l1-1"],
  user: ["M12 12a3.7 3.7 0 1 0 0-7.4 3.7 3.7 0 0 0 0 7.4Z", "M4.5 20a7.5 7.5 0 0 1 15 0"],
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

/** Build a small original SVG portrait using the same local SVG mechanism as Odyssey icons. */
export function createSpeakerAvatar(name, documentImpl = globalThis.document) {
  const paths = SPEAKER_MARKS[name] ?? SPEAKER_MARKS.odyssey;
  if (!documentImpl) throw new TypeError("A document is required to build a speaker avatar.");
  const svg = documentImpl.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `speaker-avatar speaker-avatar-${name in SPEAKER_MARKS ? name : "odyssey"}`);
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const disc = documentImpl.createElementNS(SVG_NS, "circle");
  disc.setAttribute("cx", "12");
  disc.setAttribute("cy", "12");
  disc.setAttribute("r", "11.25");
  disc.setAttribute("class", "speaker-avatar-disc");
  svg.append(disc);
  for (const data of paths) {
    const path = documentImpl.createElementNS(SVG_NS, "path");
    path.setAttribute("d", data);
    path.setAttribute("class", "speaker-avatar-mark");
    svg.append(path);
  }
  return svg;
}
