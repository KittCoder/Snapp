const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

test("Key Food is lazy-loaded and displays products from the selected store", async () => {
  const calls = [];
  const nodes = new Map();
  function node() {
    return {
      value: "", children: [], handlers: {},
      addEventListener(name, handler) { this.handlers[name] = handler; },
      replaceChildren(...children) { this.children = children; this.value = ""; },
      append(...children) { this.children.push(...children); },
      add(option) { this.children.push(option); },
      querySelectorAll() { return []; },
      get options() { return this.children; },
    };
  }
  const document = {
    createElement: node,
    getElementById(id) {
      if (!nodes.has(id)) nodes.set(id, node());
      return nodes.get(id);
    },
  };
  const panel = document.getElementById("key-food-catalog");
  const files = {
    "stores.json": [
      ["1766", "First address", "Bronx", "1766.json?v=0123456789ab"],
      ["1424", "Second address", "Bronx", "1424.json?v=0123456789ab"],
    ],
    "1766.json?v=0123456789ab": {id: "1766", products: [["0123", "Rice", 3.99]]},
    "1424.json?v=0123456789ab": {id: "1424", products: [["0123", "Rice", 5.99]]},
  };
  vm.runInNewContext(fs.readFileSync("Web/key_food_catalog.js", "utf8"), {
    document, Intl, AbortController,
    Option: function (text, value) { this.text = text; this.value = value; },
    fetch: async path => {
      calls.push(path);
      return {ok: true, json: async () => files[path.replace("key_food/", "")]};
    },
  });
  assert.deepEqual(calls, []);
  panel.open = true;
  await panel.handlers.toggle();
  assert.deepEqual(calls, ["key_food/stores.json"]);
  const select = nodes.get("key-food-store");
  const results = nodes.get("key-food-results");
  for (const [id, price] of [["1766", "$3.99"], ["1424", "$5.99"]]) {
    select.value = id;
    await select.handlers.change();
    assert.equal(results.children[1].children[0].children[1].textContent, price);
  }
});
