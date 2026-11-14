import puppeteer from "puppeteer-core";
const pause = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

const chrome = process.env.ODYSSEY_E2E_CHROME;
if (!chrome) throw new Error("Set ODYSSEY_E2E_CHROME to the user-local ARM64 Chrome binary");
const browser = await puppeteer.launch({executablePath: chrome, headless: true, args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]});
try {
  const page = await browser.newPage();
  const apiRequests = [];
  const apiResponses = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/")) apiRequests.push(new URL(request.url()).pathname);
  });
  page.on("response", async (response) => {
    const path = new URL(response.url()).pathname;
    if (!path.startsWith("/api/")) return;
    let shape = null;
    try {
      const value = await response.json();
      if (value && typeof value === "object" && !Array.isArray(value)) {
        shape = {keys: Object.keys(value).sort(), kind: value.kind, status: value.status,
          error: value.error, total: value.total, month: value.month, date: value.date};
        if (Array.isArray(value.notes)) shape.noteCount = value.notes.length;
        if (Array.isArray(value.days)) shape.dayCount = value.days.length;
      }
    } catch {}
    apiResponses.push({path, status: response.status(), shape});
  });
  await page.goto("http://127.0.0.1:18790/", {waitUntil: "domcontentloaded", timeout: 10000});
  await page.waitForSelector("#odyssey-form", {timeout: 10000});
  const originalUi = await page.evaluate(() => ({
    title: document.title, lang: document.documentElement.lang,
    composer: Boolean(document.querySelector("#odyssey-form")),
    notes: Boolean(document.querySelector("#notes-surface")),
    calendar: Boolean(document.querySelector("#calendar-surface")),
    appModule: [...document.scripts].some((script) => script.src.endsWith("/app.js")),
  }));
  if (originalUi.title !== "Odyssey" || originalUi.lang !== "es" || !originalUi.composer || !originalUi.notes || !originalUi.calendar || !originalUi.appModule) {
    throw new Error(`Not the original Odyssey UI: ${JSON.stringify(originalUi)}`);
  }
  const requestsBeforeBlank = apiRequests.filter((path) => path === "/api/request").length;
  await page.locator("#send-button").click();
  await pause(100);
  const blankRejectedInUi = apiRequests.filter((path) => path === "/api/request").length === requestsBeforeBlank;
  const invalidResponse = await page.evaluate(async () => {
    const response = await fetch("/api/request", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"});
    const body = await response.text();
    let safeError = null;
    try { safeError = JSON.parse(body)?.error ?? null; } catch {}
    return {status: response.status, bodyBytes: body.length, safeError};
  });
  const invalidPayloadRejected = invalidResponse.safeError === "invalid request";
  await page.locator("#notes-tab").click();
  await page.waitForFunction(() => document.querySelector("#notes-list")?.children.length > 0, {timeout: 10000});
  const notesSurfaceShown = await page.$eval("#notes-surface", (el) => !el.hidden);
  const notesApiCalled = apiRequests.includes("/api/notes");
  const notesText = await page.$eval("#notes-list", (el) => el.innerText.trim());
  await page.locator("#notes-calendar-tab").click();
  await page.waitForFunction(() => document.querySelector("#calendar-grid .calendar-day-cell"), {timeout: 10000});
  const calendarSurfaceShown = await page.$eval("#calendar-surface", (el) => !el.hidden);
  const calendarApiCalled = apiRequests.includes("/api/calendar");
  const materializedDays = await page.$$eval("#calendar-grid .calendar-day-materialized", (days) => days.length);
  let calendarDayText = "";
  if (materializedDays > 0) {
    await page.click("#calendar-grid .calendar-day-materialized");
    await page.waitForFunction(() => !document.querySelector("#calendar-day-view")?.hidden, {timeout: 10000});
    calendarDayText = await page.$eval("#calendar-day-view", (el) => el.innerText.trim());
  }
  console.log(JSON.stringify({url: page.url(), originalUi, blankRejectedInUi,
    invalidPayloadPreflight: {status: invalidResponse.status, responseBytes: invalidResponse.bodyBytes,
      safeError: invalidResponse.safeError, rejected: invalidPayloadRejected},
    notes: {surfaceShown: notesSurfaceShown, apiCalled: notesApiCalled, renderedBytes: notesText.length, renderedText: notesText.slice(0, 240)},
    calendar: {surfaceShown: calendarSurfaceShown, apiCalled: calendarApiCalled, materializedDays, renderedDayBytes: calendarDayText.length, renderedDayText: calendarDayText.slice(0, 240)},
    apiPaths: apiRequests, apiResponses}, null, 2));
  if (!blankRejectedInUi || !invalidPayloadRejected || !notesSurfaceShown || !calendarSurfaceShown || !notesText || !materializedDays || !calendarDayText) process.exitCode = 1;
} finally {
  await browser.close();
}
