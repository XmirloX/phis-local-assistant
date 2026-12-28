const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

function fixture() {
  const elements = new Map(), calls = [];
  function element(id) {
    if (elements.has(id)) return elements.get(id);
    const listeners = {}, attrs = {};
    const el = { id, hidden: false, value: "", textContent: "", className: "", scrollHeight: 100,
      addEventListener(type, fn) { listeners[type] = fn; },
      setAttribute(k, v) { attrs[k] = v; },
      focus() {}, select() {},
      fire(type, event = {}) { return listeners[type] && listeners[type](event); },
      attrs,
    };
    el.classList = {
      toggle(name, on) { const set = new Set(el.className.split(/\s+/).filter(Boolean));
        if (on) set.add(name); else set.delete(name); el.className = [...set].join(" "); },
      add(name) { this.toggle(name, true); },
      remove(name) { this.toggle(name, false); },
      contains(name) { return el.className.split(/\s+/).includes(name); },
    };
    elements.set(id, el); return el;
  }
  const dot = element("dot"), body = element("body");
  const document = { body, getElementById: element, querySelector: () => dot,
    addEventListener() {} };
  const api = new Proxy({}, { get: (_, name) => (...args) => { calls.push([name, ...args]); return true; } });
  const window = { pywebview: { api }, __miniEvents: [], addEventListener() {}, __miniFocus() {} };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../ui/mini.js"), "utf8"), {
    window, document, navigator: {}, setTimeout: () => 1, clearTimeout() {},
  });
  return { el: element, dispatch: window.__miniDispatch, calls };
}

test("stream opens card and removing screen closes only its preview", () => {
  const f = fixture();
  f.dispatch({ type: "screen_context", ok: true, text: "schermo" });
  f.el("screenPreview").fire("click");
  assert.equal(f.el("cardBody").textContent, "schermo");
  f.dispatch({ type: "screen_clear" });
  assert.equal(f.el("card").hidden, true);
  f.dispatch({ type: "chat_delta", text: "Ciao" });
  assert.equal(f.el("card").hidden, false);
  assert.equal(f.el("cardBody").textContent, "Ciao");
});

test("critical confirmation stays visible until closed and ignores stale close", () => {
  const f = fixture();
  f.dispatch({ type: "confirmation", state: "open", id: "new", level: 3, step: 2, preview: "Azione" });
  f.dispatch({ type: "status", key: "processing", color: "amber" });
  f.dispatch({ type: "confirmation", state: "closed", id: "old" });
  assert.equal(f.el("cardBody").textContent, "Azione");
  assert.equal(f.el("cardLevel").textContent, "Critica 2/2");
  f.dispatch({ type: "confirmation", state: "closed", id: "new" });
  assert.equal(f.el("cardTitle").textContent, "Conferma chiusa");
});

test("Enter cannot queue a turn while stop targets the active turn", async () => {
  const f = fixture();
  f.dispatch({ type: "turn", state: "start", id: "turn1" });
  f.el("miniInput").value = "secondo";
  f.el("miniInput").fire("keydown", { key: "Enter", preventDefault() {} });
  assert.equal(f.calls.length, 0);
  await f.el("btnSend").fire("click");
  assert.deepEqual(f.calls, [["cancel_turn", "turn1"]]);
});
