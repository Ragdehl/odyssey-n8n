import puppeteer from "puppeteer-core";
import { readFile } from "node:fs/promises";

const manifestPath = process.env.ODYSSEY_E2E_MANIFEST;
const manifestCaseId = process.env.ODYSSEY_E2E_CASE_ID;
let phrase = process.env.ODYSSEY_E2E_PHRASE;
if (manifestPath || manifestCaseId) {
  if (!manifestPath || !manifestCaseId || phrase !== undefined) {
    throw new Error("Set both manifest variables and omit ODYSSEY_E2E_PHRASE");
  }
  const manifestValue = JSON.parse(await readFile(manifestPath, "utf8"));
  const manifest = Array.isArray(manifestValue) ? manifestValue : manifestValue?.cases;
  const matches = Array.isArray(manifest) ? manifest.filter((row) => row?.case_id === manifestCaseId) : [];
  if (matches.length !== 1 || typeof matches[0].text !== "string") {
    throw new Error("Manifest must contain exactly one matching case with literal text");
  }
  phrase = matches[0].text;
}
const expectedStatus = process.env.ODYSSEY_E2E_EXPECT_STATUS;
const expectedKind = process.env.ODYSSEY_E2E_EXPECT_KIND;
if (typeof phrase !== "string" || !phrase.trim()) {
  throw new Error("Set the literal synthetic case through the manifest or phrase variable");
}
const acceptAnyOutcome = expectedStatus === "any" && expectedKind === "any";
if ((!expectedStatus || !expectedKind) && !acceptAnyOutcome) {
  throw new Error("Set expected status and kind, or set both to any for diagnostics");
}
const uiOrigin = process.env.ODYSSEY_E2E_UI || "http://127.0.0.1:18790/";
const origin = new URL(uiOrigin);
const originalSyntheticUi = origin.hostname === "127.0.0.1" && origin.port === "18790" && origin.pathname === "/";
if (origin.protocol !== "http:" || !originalSyntheticUi) {
  throw new Error("E2E UI must use the original local synthetic Odyssey host");
}

const browser = await puppeteer.launch({
  executablePath: process.env.ODYSSEY_E2E_CHROME,
  headless: true,
  args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
});

try {
  const page = await browser.newPage();
  let request = null;
  let response = null;
  let resolveRequestResponse;
  const requestResponse = new Promise((resolve) => { resolveRequestResponse = resolve; });
  const waitForNotesPage = async () => {
    const event = await page.waitForResponse((candidate) => {
      if (new URL(candidate.url()).pathname !== "/api/notes") return false;
      try {
        const payload = JSON.parse(candidate.request().postData() || "{}");
        return payload.operation === "query" && payload.mode === "feed";
      } catch { return false; }
    }, {timeout: 60000});
    const body = await event.json();
    if (event.status() !== 200 || body?.kind !== "page" || body?.mode !== "feed" ||
        !Array.isArray(body.items) || !Number.isInteger(body.total)) {
      throw new Error(`Notes feed preflight failed: HTTP ${event.status()}, error=${body?.error ?? "none"}, keys=${Object.keys(body ?? {}).sort().join(",")}`);
    }
    return {total: body.total, loaded: body.items.length};
  };
  const waitForConversationMain = async () => {
    const event = await page.waitForResponse((candidate) => {
      if (new URL(candidate.url()).pathname !== "/api/conversation") return false;
      try {
        return JSON.parse(candidate.request().postData() || "{}").operation === "main";
      } catch { return false; }
    }, {timeout: 60000});
    return event.json();
  };
  const notesBeforeResponse = waitForNotesPage();
  const initialConversationResponse = waitForConversationMain();
  page.on("request", (event) => {
    if (new URL(event.url()).pathname !== "/api/request" || event.method() !== "POST") return;
    try { request = JSON.parse(event.postData() || "{}"); } catch { request = null; }
  });
  page.on("response", async (event) => {
    if (new URL(event.url()).pathname !== "/api/request" || event.request().method() !== "POST") return;
    let responseRequestId = null;
    try { responseRequestId = JSON.parse(event.request().postData() || "{}").request_id; }
    catch { return; }
    // The UI may still have older conversation traffic in flight. Attribute a response only
    // to the request ID currently under test so a stale response cannot mask a guard failure.
    if (!request?.request_id || responseRequestId !== request.request_id) return;
    const text = await event.text();
    try { response = {http: event.status(), body: JSON.parse(text)}; }
    catch { response = {http: event.status(), body: text}; }
    resolveRequestResponse(response);
  });
  const fixedRequestId = process.env.ODYSSEY_E2E_REQUEST_ID;
  if (fixedRequestId) {
    const uuid = fixedRequestId.startsWith("web-") ? fixedRequestId.slice(4) : fixedRequestId;
    await page.evaluateOnNewDocument((value) => {
      Object.defineProperty(window.crypto, "randomUUID", {configurable: true, value: () => value});
    }, uuid);
  }

  await page.goto(uiOrigin, {waitUntil: "domcontentloaded", timeout: 15000});
  await page.waitForSelector("#odyssey-form", {timeout: 10000});
  // The form is in the static HTML. Wait for the app's initial conversation
  // request before clicking tabs so the app module has installed its handlers.
  await initialConversationResponse;
  await page.locator("#notes-tab").click();
  const notesBefore = await notesBeforeResponse;
  const originalUi = await page.evaluate(() => ({
    title: document.title,
    composer: Boolean(document.querySelector("#odyssey-form")),
    appModule: [...document.scripts].some((script) => script.src.endsWith("/app.js")),
  }));
  if (originalUi.title !== "Odyssey" || !originalUi.composer || !originalUi.appModule) {
    throw new Error(`Not the original Odyssey UI: ${JSON.stringify(originalUi)}`);
  }
  if (process.env.ODYSSEY_E2E_PREFLIGHT_ONLY === "1") {
    console.log(JSON.stringify({originalUi, notesBefore, preflight: "passed"}, null, 2));
    process.exitCode = 0;
    await browser.close();
    process.exit();
  }
  await page.locator("#chat-tab").click();

  const before = await page.$$eval("#interaction > article", (items) => items.length);
  await page.locator("#request-input").fill(phrase);
  await page.locator("#send-button").click();
  await page.waitForFunction((count) => {
    const messages = [...document.querySelectorAll("#interaction > article")];
    return messages.length > count && !document.querySelector("#interaction .message-loading");
  }, {timeout: 300000}, before);
  await page.waitForFunction(() => Boolean(document.querySelector("#interaction .message-odyssey .message-text")), {timeout: 5000});
  await requestResponse;

  const chat = await page.$$eval("#interaction > article", (items) => items.slice(-2).map((item) => ({
    class: item.className,
    text: item.querySelector(".message-text")?.innerText || "",
  })));
  const chatBeforeReload = chat.at(-1)?.text || "";
  const notesAfterResponse = waitForNotesPage();
  const conversationAfterReloadResponse = waitForConversationMain();
  await page.reload({waitUntil: "domcontentloaded", timeout: 15000});
  await page.waitForSelector("#odyssey-form", {timeout: 10000});
  await page.locator("#notes-tab").click();
  const notesAfterReload = await notesAfterResponse;
  await page.locator("#chat-tab").click();
  const persistedConversation = await conversationAfterReloadResponse;
  await page.waitForFunction((message) =>
    [...document.querySelectorAll("#interaction > article .message-text")]
      .some((item) => item.innerText === message),
    {timeout: 45000}, response?.body?.message);
  const chatAfterReload = await page.$$eval("#interaction > article", (items) => items.map((item) => ({
    class: item.className,
    text: item.querySelector(".message-text")?.innerText || "",
  })));
  const latestExchange = chatAfterReload.slice(-2);
  const persistedExchange = Array.isArray(persistedConversation?.turns)
    ? persistedConversation.turns.filter((turn) => turn.request_id === request?.request_id)
    : [];
  const firstResponse = response;
  const replayResponseEvent = page.waitForResponse((event) =>
    new URL(event.url()).pathname === "/api/request" && event.request().method() === "POST" &&
      (() => {
        try {
          return JSON.parse(event.request().postData() || "{}").request_id === request?.request_id;
        } catch { return false; }
      })(),
    {timeout: 60000},
  );
  await page.locator("#request-input").fill(phrase);
  await page.locator("#send-button").click();
  const replayEvent = await replayResponseEvent;
  const replay = {http: replayEvent.status(), body: await replayEvent.json()};
  const conversationAfterReplayResponse = waitForConversationMain();
  await page.reload({waitUntil: "domcontentloaded", timeout: 15000});
  await page.waitForSelector("#odyssey-form", {timeout: 10000});
  const replayConversation = await conversationAfterReplayResponse;
  const replayExchange = Array.isArray(replayConversation?.turns)
    ? replayConversation.turns.filter((turn) => turn.request_id === request?.request_id)
    : [];
  console.log(JSON.stringify({phrase, originalUi, request, response: firstResponse, chat,
    chatAfterReload, notesBefore, notesAfterReload, replay,
    replayExchange, replayExchangeCount: replayExchange.length}, null, 2));
  if (!request?.request || request.request !== phrase || !request.request_id ||
      firstResponse?.http !== 200 || firstResponse?.body?.request_id !== request.request_id ||
      (!acceptAnyOutcome && (firstResponse.body.status !== expectedStatus || firstResponse.body.kind !== expectedKind)) ||
      !firstResponse.body.message || !chatBeforeReload.trim() ||
      latestExchange.length !== 2 ||
      !latestExchange[0].class.includes("message-user") || latestExchange[0].text !== phrase ||
      !latestExchange[1].class.includes("message-odyssey") ||
      latestExchange[1].text !== firstResponse.body.message ||
      persistedExchange.length !== 2 ||
      !persistedExchange.some((turn) => turn.role === "user" && turn.text === phrase) ||
      !persistedExchange.some((turn) => turn.role === "assistant" && turn.text === firstResponse.body.message) ||
      replay.http !== 200 || replay.body?.request_id !== request.request_id ||
      replay.body?.status !== firstResponse.body.status || replay.body?.kind !== firstResponse.body.kind ||
      replay.body?.message !== firstResponse.body.message || replayExchange.length !== 2 ||
      !replayExchange.some((turn) => turn.role === "user" && turn.text === phrase) ||
      !replayExchange.some((turn) => turn.role === "assistant" && turn.text === firstResponse.body.message)) {
    process.exitCode = 1;
  }
} finally {
  await browser.close();
}
