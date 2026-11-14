import puppeteer from "puppeteer-core";

const phrase = process.env.ODYSSEY_E2E_PHRASE;
const expectedChat = process.env.ODYSSEY_E2E_EXPECT_CHAT;
const expectedStatus = process.env.ODYSSEY_E2E_EXPECT_STATUS;
const expectedKind = process.env.ODYSSEY_E2E_EXPECT_KIND;
if (typeof phrase !== "string" || !phrase.trim()) {
  throw new Error("Set ODYSSEY_E2E_PHRASE to the literal synthetic case text");
}
if (typeof expectedChat !== "string" || !expectedChat.trim()) {
  throw new Error("Set ODYSSEY_E2E_EXPECT_CHAT to an expected product response fragment");
}
if (!expectedStatus || !expectedKind) {
  throw new Error("Set ODYSSEY_E2E_EXPECT_STATUS and ODYSSEY_E2E_EXPECT_KIND per case");
}
const uiOrigin = process.env.ODYSSEY_E2E_UI || "http://127.0.0.1:18790";
if (new URL(uiOrigin).hostname !== "127.0.0.1" || new URL(uiOrigin).port !== "18790") {
  throw new Error("E2E UI must use the isolated synthetic test host");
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
  page.on("request", (event) => {
    if (new URL(event.url()).pathname !== "/api/request") return;
    try { request = JSON.parse(event.postData() || "{}"); } catch { request = null; }
  });
  page.on("response", async (event) => {
    if (new URL(event.url()).pathname !== "/api/request") return;
    const text = await event.text();
    try { response = {http: event.status(), body: JSON.parse(text)}; }
    catch { response = {http: event.status(), body: text}; }
  });
  const fixedRequestId = process.env.ODYSSEY_E2E_REQUEST_ID;
  if (fixedRequestId) {
    const uuid = fixedRequestId.startsWith("web-") ? fixedRequestId.slice(4) : fixedRequestId;
    await page.evaluateOnNewDocument((value) => {
      Object.defineProperty(window.crypto, "randomUUID", {configurable: true, value: () => value});
    }, uuid);
  }

  await page.goto(`${uiOrigin}/`, {waitUntil: "domcontentloaded", timeout: 15000});
  await page.waitForSelector("#odyssey-form", {timeout: 10000});
  const originalUi = await page.evaluate(() => ({
    title: document.title,
    lang: document.documentElement.lang,
    composer: Boolean(document.querySelector("#odyssey-form")),
    appModule: [...document.scripts].some((script) => script.src.endsWith("/app.js")),
  }));
  if (originalUi.title !== "Odyssey" || originalUi.lang !== "es" || !originalUi.composer || !originalUi.appModule) {
    throw new Error(`Not the original Odyssey UI: ${JSON.stringify(originalUi)}`);
  }

  await page.locator("#notes-tab").click();
  await page.waitForFunction(() => {
    const list = document.querySelector("#notes-list");
    const status = document.querySelector("#notes-status")?.innerText.trim();
    return list && (list.querySelectorAll(".note-row:not(.note-unavailable)").length > 0 || status);
  }, {timeout: 15000});
  const notesBefore = await page.$eval("#notes-list", (element) => element.innerText.trim());
  const noteCountBefore = await page.$$eval(
    "#notes-list .note-row:not(.note-unavailable)", (items) => items.length,
  );
  await page.locator("#chat-tab").click();
  const before = await page.$$eval("#interaction > article", (items) => items.length);
  await page.locator("#request-input").fill(phrase);
  await page.locator("#send-button").click();
  await page.waitForFunction((count) => {
    const messages = [...document.querySelectorAll("#interaction > article")];
    return messages.length > count && !document.querySelector("#interaction .message-loading");
  }, {timeout: 150000}, before);
  await page.waitForFunction(() => Boolean(document.querySelector("#interaction .message-odyssey .message-text")), {timeout: 5000});
  await new Promise((resolve) => setTimeout(resolve, 500));

  const chat = await page.$$eval("#interaction > article", (items) => items.slice(-2).map((item) => ({
    class: item.className,
    text: item.querySelector(".message-text")?.innerText || "",
  })));
  const chatBeforeReload = chat.at(-1)?.text || "";
  await page.reload({waitUntil: "domcontentloaded", timeout: 15000});
  await page.waitForSelector("#odyssey-form", {timeout: 10000});
  await new Promise((resolve) => setTimeout(resolve, 1200));
  const chatAfterReload = await page.$$eval("#interaction > article", (items) => items.slice(-2).map((item) => ({
    class: item.className,
    text: item.querySelector(".message-text")?.innerText || "",
  })));
  await page.locator("#notes-tab").click();
  await page.waitForFunction(() => document.querySelector("#notes-list")?.children.length > 0, {timeout: 15000});
  const notesAfterReload = await page.$eval("#notes-list", (element) => element.innerText.trim());
  const noteCountAfterReload = await page.$$eval(
    "#notes-list .note-row:not(.note-unavailable)", (items) => items.length,
  );
  await page.locator("#notes-calendar-tab").click();
  await page.waitForSelector("#calendar-grid .calendar-day-cell", {timeout: 15000});
  const materializedDays = await page.$$eval("#calendar-grid .calendar-day-materialized", (days) => days.length);
  let calendarAfterReload = "";
  if (materializedDays > 0) {
    await page.click("#calendar-grid .calendar-day-materialized");
    await page.waitForFunction(() => !document.querySelector("#calendar-day-view")?.hidden, {timeout: 10000});
    calendarAfterReload = await page.$eval("#calendar-day-view", (element) => element.innerText.trim());
  }

  console.log(JSON.stringify({phrase, originalUi, request, response, chat, chatAfterReload,
    notesBefore, notesAfterReload, noteCountBefore, noteCountAfterReload,
    calendarAfterReload, materializedDays}, null, 2));
  if (!request?.request || request.request !== phrase || !request.request_id ||
      response?.http !== 200 || response?.body?.request_id !== request.request_id ||
      response.body.status !== expectedStatus || response.body.kind !== expectedKind ||
      !response.body.message || chatBeforeReload !== response.body.message ||
      !chatAfterReload.some((item) => item.text === response.body.message) ||
      !response.body.message.includes(expectedChat)) {
    process.exitCode = 1;
  }
  const expectedNotes = process.env.ODYSSEY_E2E_EXPECT_NOTES;
  const expectedCalendar = process.env.ODYSSEY_E2E_EXPECT_CALENDAR;
  const expectedNotesDelta = process.env.ODYSSEY_E2E_EXPECT_NOTES_DELTA;
  const expectNoNoteChange = process.env.ODYSSEY_E2E_EXPECT_NO_NOTE_CHANGE === "1";
  const noteDelta = Number(expectedNotesDelta);
  if ((expectedNotes && !notesAfterReload.includes(expectedNotes)) ||
      (expectedCalendar && !calendarAfterReload.includes(expectedCalendar)) ||
      (expectNoNoteChange && notesBefore !== notesAfterReload) ||
      (expectedNotesDelta !== undefined &&
        (!Number.isInteger(noteDelta) || noteCountAfterReload - noteCountBefore !== noteDelta))) {
    process.exitCode = 1;
  }
} finally {
  await browser.close();
}
