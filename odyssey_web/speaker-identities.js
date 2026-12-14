import {createSpeakerAvatar} from "./icons.js";

const IDENTITIES = Object.freeze({
  odyssey: Object.freeze({
    id: "odyssey",
    names: {es: "Odyssey", ca: "Odyssey", fr: "Odyssey", en: "Odyssey"},
    color: "#6650a3",
    darkColor: "#c2b5ff",
    style: "neutral, clear, and grounded in the observed result",
  }),
  atlas: Object.freeze({
    id: "atlas",
    names: {es: "Atlas", ca: "Atles", fr: "Atlas", en: "Atlas"},
    color: "#356980",
    darkColor: "#8fcce5",
    style: "observant, curious, methodical, and concise when presenting retrieved knowledge",
  }),
  athena_guide: Object.freeze({
    id: "athena_guide",
    names: {es: "Atenea", ca: "Atenea", fr: "Athéna", en: "Athena"},
    color: "#7251a3",
    darkColor: "#c5b2ff",
    style: "serene, approachable, and pedagogical; brief, grounded in current product evidence",
  }),
  apolo: Object.freeze({
    id: "apolo",
    names: {es: "Apolo", ca: "Apol·lo", fr: "Apollon", en: "Apollo"},
    color: "#86620c",
    darkColor: "#f2d27b",
    style: "precise, elegant, and concise when addressing the user",
  }),
  hefesto: Object.freeze({
    id: "hefesto",
    names: {es: "Hefesto", ca: "Hefest", fr: "Héphaïstos", en: "Hephaestus"},
    color: "#985331",
    darkColor: "#f0aa82",
    style: "practical, direct, and constructive when addressing the user",
  }),
  iris: Object.freeze({
    id: "iris",
    names: {es: "Iris", ca: "Iris", fr: "Iris", en: "Iris"},
    color: "#426e94",
    darkColor: "#a9d8ff",
    style: "objective and visual when addressing the user",
  }),
  user: Object.freeze({
    id: "user",
    names: {es: "Tú", ca: "Tu", fr: "Vous", en: "You"},
    color: "#416b59",
    darkColor: "#a5dec1",
    style: null,
  }),
});

/** Return the registered presentation identity, falling back to neutral Odyssey. */
export function speakerIdentity(speakerId, language = globalThis.document?.documentElement?.lang) {
  const identity = typeof speakerId === "string" && Object.hasOwn(IDENTITIES, speakerId) ? IDENTITIES[speakerId] : null;
  const selected = identity ?? IDENTITIES.odyssey;
  const locale = String(language ?? "en").toLowerCase().split("-")[0];
  return {
    ...selected,
    name: selected.names[locale] ?? selected.names.en,
    avatar: identity ? selected.id : "odyssey",
  };
}

/** Append the registered local SVG portrait for a visible message author. */
export function createSpeakerAvatarFor(speakerId, documentImpl = globalThis.document) {
  return createSpeakerAvatar(speakerIdentity(speakerId).avatar, documentImpl);
}
