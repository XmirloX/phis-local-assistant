const test = require("node:test");
const assert = require("node:assert/strict");
const format = require("../ui/format.js");

test("separates lists and fenced code without interpreting HTML", () => {
  const blocks = format.blocks("Ciao <script>alert(1)</script>\n\n- uno\n- due\n\n```py\nprint('è')\n```");
  assert.deepEqual(blocks, [
    { type: "text", text: "Ciao <script>alert(1)</script>" },
    { type: "ul", items: ["uno", "due"] },
    { type: "code", lang: "py", text: "print('è')" },
  ]);
});

test("handles ordered lists, CRLF and unfinished code", () => {
  assert.deepEqual(format.blocks("1. primo\r\n2. secondo\r\n```\r\nx"), [
    { type: "ol", items: ["primo", "secondo"] },
    { type: "code", lang: "", text: "x" },
  ]);
});

test("groups adjacent lines and preserves heading levels", () => {
  assert.deepEqual(format.blocks("# Titolo\nprima riga\nseconda riga\n\n## Sezione"), [
    { type: "heading", level: 1, text: "Titolo" },
    { type: "text", text: "prima riga\nseconda riga" },
    { type: "heading", level: 2, text: "Sezione" },
  ]);
});

test("a bare list marker remains plain text", () => {
  assert.deepEqual(format.blocks("-  \n\n1. "), [
    { type: "text", text: "-  " }, { type: "text", text: "1. " },
  ]);
});
