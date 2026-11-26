import puppeteer from "puppeteer-core";

const chrome = process.env.ODYSSEY_E2E_CHROME;
if (!chrome) throw new Error("Set ODYSSEY_E2E_CHROME to the user-local ARM64 Chrome binary");
const uiOrigin = process.env.ODYSSEY_E2E_UI || "http://127.0.0.1:18790/";
const ui = new URL(uiOrigin);
if (ui.protocol !== "http:" || ui.hostname !== "127.0.0.1" || ui.port !== "18790" || ui.pathname !== "/") {
  throw new Error("E2E UI must use the original local synthetic Odyssey host");
}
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
  const notesResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/notes" &&
      response.request().method() === "POST" && (() => {
        try {
          const payload = JSON.parse(response.request().postData() || "{}");
          return payload.operation === "query" && payload.mode === "feed";
        } catch { return false; }
      })(),
    {timeout: 10000},
  );
  const calendarResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/calendar" &&
      response.request().method() === "POST" && (() => {
        try {
          return JSON.parse(response.request().postData() || "{}").operation === "month";
        } catch { return false; }
      })(),
    {timeout: 10000},
  );
  await page.goto(uiOrigin, {waitUntil: "domcontentloaded", timeout: 10000});
  await page.waitForSelector("#odyssey-form", {timeout: 10000});
  const originalUi = await page.evaluate(() => ({
    title: document.title,
    composer: Boolean(document.querySelector("#odyssey-form")),
    notes: Boolean(document.querySelector("#notes-surface")),
    calendar: Boolean(document.querySelector("#calendar-surface")),
    appModule: [...document.scripts].some((script) => script.src.endsWith("/app.js")),
  }));
  if (originalUi.title !== "Odyssey" || !originalUi.composer || !originalUi.notes || !originalUi.calendar || !originalUi.appModule) {
    throw new Error(`Not the original Odyssey UI: ${JSON.stringify(originalUi)}`);
  }
  await page.locator("#notes-tab").click();
  const notesFeed = await notesResponse;
  const notesBody = await notesFeed.json();
  if (notesFeed.status() !== 200 || notesBody?.kind !== "page" || notesBody?.mode !== "feed" ||
      !Array.isArray(notesBody.items) || !Number.isInteger(notesBody.total)) {
    throw new Error("Notes feed response did not include its page and total");
  }
  const notesSurfaceShown = await page.$eval("#notes-surface", (el) => !el.hidden);
  const notesApiCalled = apiRequests.includes("/api/notes");
  await page.locator("#notes-calendar-tab").click();
  await page.waitForFunction(() => document.querySelector("#calendar-grid .calendar-day-cell"), {timeout: 10000});
  const calendarFeed = await calendarResponse;
  const calendarRequest = JSON.parse(calendarFeed.request().postData() || "{}");
  const calendarBody = await calendarFeed.json();
  const calendarFeedValid = calendarFeed.status() === 200 &&
    calendarBody?.kind === "calendar_month" && calendarBody.month === calendarRequest.month &&
    Array.isArray(calendarBody.days) && calendarBody.days.every((day) =>
      typeof day?.date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(day.date) &&
      day.date.slice(0, 7) === calendarBody.month && typeof day.materialized === "boolean" &&
      typeof day.has_content === "boolean");
  const calendarSurfaceShown = await page.$eval("#calendar-surface", (el) => !el.hidden);
  const calendarApiCalled = apiRequests.includes("/api/calendar");
  const materializedDays = await page.$$eval("#calendar-grid .calendar-day-materialized", (days) => days.length);
  if (materializedDays > 0) {
    await page.click("#calendar-grid .calendar-day-materialized");
    await page.waitForFunction(() => !document.querySelector("#calendar-day-view")?.hidden, {timeout: 10000});
  }
  console.log(JSON.stringify({url: page.url(), originalUi,
    notes: {surfaceShown: notesSurfaceShown, apiCalled: notesApiCalled},
    calendar: {surfaceShown: calendarSurfaceShown, apiCalled: calendarApiCalled,
      responseStatus: calendarFeed.status(), responseValid: calendarFeedValid,
      month: calendarBody.month, dayCount: calendarBody.days?.length, materializedDays},
    apiPaths: apiRequests, apiResponses}, null, 2));
  if (!notesSurfaceShown || !notesApiCalled || !calendarSurfaceShown || !calendarApiCalled || !calendarFeedValid) process.exitCode = 1;
} finally {
  await browser.close();
}
