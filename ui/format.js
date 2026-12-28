/* Rendering testuale limitato: nessun HTML ricevuto dal modello viene interpretato. */
(function (root) {
  "use strict";
  function blocks(text) {
    const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
    const out = [];
    for (let i = 0; i < lines.length;) {
      const line = lines[i];
      const fence = line.match(/^\s*```([\w+-]*)\s*$/);
      const heading = line.match(/^(#{1,4})\s+(.+)$/);
      if (fence) {
        const code = []; i++;
        while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) code.push(lines[i++]);
        if (i < lines.length) i++;
        out.push({ type: "code", lang: fence[1], text: code.join("\n") });
      } else if (/^\s*([-*]|\d+\.)\s+\S/.test(line)) {
        const ordered = /^\s*\d+\./.test(line), items = [];
        const re = ordered ? /^\s*\d+\.\s+(.+)$/ : /^\s*[-*]\s+(.+)$/;
        while (i < lines.length && re.test(lines[i])) items.push(lines[i++].match(re)[1]);
        out.push({ type: ordered ? "ol" : "ul", items });
      } else if (heading) {
        out.push({ type: "heading", level: heading[1].length, text: heading[2] }); i++;
      } else if (line.trim()) {
        const paragraph = [line]; i++;
        while (i < lines.length && lines[i].trim() &&
          !/^\s*(?:```|[-*]\s|\d+\.\s)/.test(lines[i]) && !/^#{1,4}\s/.test(lines[i])) {
          paragraph.push(lines[i++]);
        }
        out.push({ type: "text", text: paragraph.join("\n") });
      } else {
        i++;
      }
    }
    return out;
  }
  function inline(el, text, doc) {
    const parts = String(text).split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
    parts.forEach(part => {
      let tag, value;
      if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
        tag = "strong"; value = part.slice(2, -2);
      } else if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
        tag = "code"; value = part.slice(1, -1);
      }
      if (tag) { const node = doc.createElement(tag); node.textContent = value; el.appendChild(node); }
      else el.appendChild(doc.createTextNode(part));
    });
  }
  function render(el, text, copy) {
    const doc = el.ownerDocument;
    el.replaceChildren();
    blocks(text).forEach(b => {
      if (b.type === "code") {
        const box = doc.createElement("div"), head = doc.createElement("div");
        box.className = "code-block"; head.className = "code-head";
        const label = doc.createElement("span"); label.textContent = b.lang || "Codice";
        const btn = doc.createElement("button"); btn.type = "button"; btn.textContent = "Copia";
        btn.addEventListener("click", () => copy(b.text));
        head.append(label, btn); const pre = doc.createElement("pre"); pre.textContent = b.text;
        box.append(head, pre); el.appendChild(box);
      } else if (b.items) {
        const list = doc.createElement(b.type);
        b.items.forEach(item => { const li = doc.createElement("li"); inline(li, item, doc); list.appendChild(li); });
        el.appendChild(list);
      } else {
        const p = doc.createElement(b.type === "heading" ? "h" + b.level : "p");
        inline(p, b.text, doc); el.appendChild(p);
      }
    });
  }
  const api = { blocks, render };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.PhisFormat = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
