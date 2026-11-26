import puppeteer from "puppeteer-core";

const phrase = process.env.ODYSSEY_E2E_PHRASE;
const expectedStatus = process.env.ODYSSEY_E2E_EXPECT_STATUS;
const expectedKind = process.env.ODYSSEY_E2E_EXPECT_KIND;
if (typeof phrase !== "string" || !phrase.trim()) {
  throw new Error("Set ODYSSEY_E2E_PHRASE to the literal synthetic case text");
}
if (!expectedStatus || !expectedKind) {
  throw new Error("Set ODYSSEY_E2E_EXPECT_STATUS and ODYSSEY_E2E_EXPECT_KIND per case");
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
      throw new Error("Notes feed response did not include its page and total");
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
  await page.locator("#chat-tab").click();
  const originalUi = await page.evaluate(() => ({
    title: document.title,
    composer: Boolean(document.querySelector("#odyssey-form")),
    appModule: [...document.scripts].some((script) => script.src.endsWith("/app.js")),
  }));
  if (originalUi.title !== "Odyssey" || !originalUi.composer || !originalUi.appModule) {
    throw new Error(`Not the original Odyssey UI: ${JSON.stringify(originalUi)}`);
  }

  const before = await page.$$eval("#interaction > article", (items) => items.length);
  await page.locator("#request-input").fill(phrase);
  await page.locator("#send-button").click();
  await page.waitForFunction((count) => {
    const messages = [...document.querySelectorAll("#interaction > article")];
    return messages.length > count && !document.querySelector("#interaction .message-loading");
  }, {timeout: 150000}, before);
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
    new URL(event.url()).pathname === "/api/request" && event.request().method() === "POST",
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
      firstResponse.body.status !== expectedStatus || firstResponse.body.kind !== expectedKind ||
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
