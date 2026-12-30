// Photos in Hermes messages (#188): pick, preview and remove before sending; shown in the thread
// and inside facts. Synthetic names and blobs only.
import assert from "node:assert/strict";
import test from "node:test";
import {appendTextWithPhotos, configurePhotoSources, messagePhotos, photoComposer} from "../odyssey_web/rich-content.js";
import {requestNotes} from "../odyssey_web/notes-client.js";
import {uiText} from "../odyssey_web/ui-text.js";

class NodeStub {
  constructor(tag = "div") {
    this.tagName = tag; this.children = []; this.listeners = new Map(); this.attributes = {};
    this.className = ""; this.textContent = ""; this.dataset = {}; this.hidden = false;
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = [...items]; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
  click() { this.listeners.get("click")?.(); }
}
const documentImpl = {createElement: (tag) => new NodeStub(tag), createTextNode: (text) => ({tagName: "#text", textContent: text})};
const visit = (node) => [node, ...(node.children || []).flatMap(visit)];
const name = (digit) => `${String(digit).repeat(24)}.webp`;
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
globalThis.URL.createObjectURL = () => "blob:preview";
globalThis.URL.revokeObjectURL = () => {};

test("photos are previewed, removed and sent by stable name, at most four", async () => {
  let uploads = 0;
  const picker = photoComposer({documentImpl, translate: (key) => uiText(key), upload: async () => name(++uploads)});
  // One attach icon; its menu offers the camera and the gallery (#188 feedback).
  const [toggle, menu] = picker.controls.children;
  assert.equal(toggle.className, "attach-toggle");
  assert.equal(toggle.attributes["aria-label"], "Adjuntar");
  assert.equal(toggle.attributes["aria-haspopup"], "true");
  assert.equal(menu.hidden, true);
  toggle.click();
  assert.equal(menu.hidden, false);
  assert.equal(toggle.attributes["aria-expanded"], "true");
  assert.deepEqual(menu.children.map((node) => node.textContent), ["Hacer una foto", "Elegir fotos de la galería"]);
  const camera = picker.controls.children.find((node) => node.tagName === "input" && node.attributes.capture === "environment");
  assert.equal(camera.accept, "image/*");
  let opened = 0;
  camera.click = () => { opened += 1; };
  menu.children[0].click();
  assert.equal(opened, 1);
  assert.equal(menu.hidden, true);
  assert.equal(toggle.attributes["aria-expanded"], "false");
  await picker.add([{type: "image/jpeg"}, {type: "image/png"}]);
  assert.deepEqual(picker.names(), [name(1), name(2)]);
  assert.equal(picker.tray.hidden, false);
  visit(picker.tray).find((node) => node.className === "photo-remove").click();
  assert.deepEqual(picker.names(), [name(2)]);
  await picker.add([{type: "image/jpeg"}, {type: "image/jpeg"}, {type: "image/jpeg"}, {type: "image/jpeg"}]);
  assert.equal(picker.count(), 4);
  assert.equal(picker.status.textContent, uiText("photo.limit"));
  await picker.add([{type: "application/pdf"}]);
  assert.equal(picker.count(), 4);
  picker.clear();
  assert.deepEqual(picker.names(), []);
  assert.equal(picker.tray.hidden, true);
});

test("a photo that cannot be stored is dropped with a message, and a repeated one is kept once", async () => {
  const picker = photoComposer({documentImpl, translate: (key) => uiText(key), upload: async (file) => {
    if (file.fail) throw new Error("ASSET_TOO_LARGE");
    return name(7);
  }});
  await picker.add([{type: "image/jpeg", fail: true}]);
  assert.equal(picker.count(), 0);
  assert.equal(picker.status.textContent, uiText("photo.failed"));
  await picker.add([{type: "image/jpeg"}, {type: "image/jpeg"}]);
  assert.deepEqual(picker.names(), [name(7)]);
});

test("facts show their photos inline and sent photos under the message, read in one batch", async () => {
  const asked = [];
  configurePhotoSources(async (names) => {
    asked.push(names);
    return Object.fromEntries(names.map((item) => [item, `data:image/webp;base64,${item.slice(0, 4)}`]));
  });
  const parent = new NodeStub("p");
  appendTextWithPhotos(parent, `Plantamos el huerto. ![foto](assets/${name(3)}) y ![foto](assets/../x.webp)`, documentImpl);
  const strip = messagePhotos([name(3), name(4), "../x.webp"], {documentImpl});
  await flush();
  const images = [...visit(parent), ...visit(strip)].filter((node) => node.tagName === "img");
  assert.deepEqual(images.map((node) => node.dataset.asset), [name(3), name(3), name(4)]);
  assert.ok(images.every((node) => node.src?.startsWith("data:image/webp;base64,")));
  assert.deepEqual(asked, [[name(3), name(4)]]);
  // Text, including a malformed reference, stays text.
  assert.equal(parent.children[0].textContent, "Plantamos el huerto. ");
  assert.match(parent.children.at(-1).textContent, /assets\/\.\.\/x\.webp/);
  assert.equal(messagePhotos([], {documentImpl}), null);
});

// Regression (30/12/2026, found while building #188): the notes client refused the runtime's
// `note_asset` and `link_preview` answers, so adding an image or a link card to a note failed
// in the browser after the runtime had stored it.
test("the notes client accepts stored images, link previews and photo sources", async () => {
  const answer = (value) => async () => ({ok: true, json: async () => value});
  const stored = await requestNotes({operation: "upload_note_asset", payload: {}, fetchImpl: answer({kind: "note_asset", asset: name(5), media_type: "image/webp", size: 10})});
  assert.equal(stored.asset, name(5));
  const preview = await requestNotes({operation: "link_preview", payload: {}, fetchImpl: answer({kind: "link_preview", available: false, reason: "disabled"})});
  assert.equal(preview.available, false);
  const sources = await requestNotes({operation: "asset_sources", payload: {}, fetchImpl: answer({kind: "asset_sources", sources: {[name(5)]: "data:image/webp;base64,AA"}})});
  assert.equal(sources.sources[name(5)], "data:image/webp;base64,AA");
  await assert.rejects(requestNotes({operation: "asset_sources", payload: {}, fetchImpl: answer({kind: "asset_sources", sources: {[name(5)]: "https://evil.example/x"}})}));
  await assert.rejects(requestNotes({operation: "upload_note_asset", payload: {}, fetchImpl: answer({kind: "note_asset", asset: "../x", media_type: "image/webp", size: 1})}));
});
