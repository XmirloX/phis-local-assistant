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
