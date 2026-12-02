/* A store-scoped public snapshot. This module is independent of basket pricing. */
(() => {
  const panel = document.getElementById("key-food-catalog");
  if (!panel) return;

  const borough = document.getElementById("key-food-borough");
  const store = document.getElementById("key-food-store");
  const status = document.getElementById("key-food-status");
  const content = document.getElementById("key-food-content");
  const results = document.getElementById("key-food-results");
  const search = document.getElementById("key-food-search");
  const searchLabel = document.getElementById("key-food-search-label");
  const source = document.getElementById("key-food-source");
  const views = [...panel.querySelectorAll("[data-key-food-view]")];
  const currency = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
  const pageSize = 30;
  let directory = null;
  let loadingDirectory = false;
  let activeRequest;
  let catalog = null;
  let view = "products";
  let limit = pageSize;

  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  async function loadJSON(filename, signal) {
    const response = await fetch(`key_food/${filename}`, {signal});
    if (!response.ok) throw new Error("Catalog unavailable");
    return response.json();
  }

  function updateLocations() {
    const selected = store.value;
    store.replaceChildren(new Option("Choose a location", ""));
    for (const [id, address, name] of directory || []) {
      if (!borough.value || borough.value === name) {
        store.add(new Option(address, id));
      }
    }
    if ([...store.options].some(option => option.value === selected)) {
      store.value = selected;
    } else if (activeRequest || catalog) {
      selectStore();
    }
  }

  panel.addEventListener("toggle", async () => {
    if (!panel.open || directory || loadingDirectory) return;
    loadingDirectory = true;
    status.textContent = "Loading Key Food locations…";
    try {
      directory = await loadJSON("stores.json");
      for (const name of new Set(directory.map(row => row[2]))) {
        borough.add(new Option(name, name));
      }
      updateLocations();
      status.textContent = `${directory.length} NYC locations`;
    } catch {
      status.textContent = "Key Food locations could not be loaded. Reopen this section to retry.";
    } finally {
      loadingDirectory = false;
    }
  });

  async function selectStore() {
    activeRequest?.abort();
    activeRequest = null;
    catalog = null;
    results.replaceChildren();
    content.hidden = true;
    const entry = (directory || []).find(row => row[0] === store.value);
    if (!entry) {
      status.textContent = "Choose a Key Food location.";
      return;
    }
    const [id, address, , filename] = entry;
    if (!/^[0-9]{1,12}$/.test(id) || !new RegExp(`^${id}\\.json\\?v=[a-f0-9]{12}$`).test(filename)) return;

    const controller = new AbortController();
    activeRequest = controller;
    status.textContent = "Loading the selected catalog…";
    try {
      const loaded = await loadJSON(filename, controller.signal);
      if (activeRequest !== controller) return;
      if (loaded.id !== id) throw new Error("Wrong store");
      catalog = loaded;
      source.href = `https://www.keyfood.com/stores/${id}`;
      status.textContent = loaded.observed
        ? `${address} · Prices observed through ${loaded.observed}`
        : address;
      search.value = "";
      limit = pageSize;
      content.hidden = false;
      render();
    } catch {
      if (activeRequest === controller) {
        status.textContent = "This store’s catalog could not be loaded.";
        const retry = element("button", "Retry");
        retry.type = "button";
        retry.addEventListener("click", selectStore);
        status.append(" ", retry);
      }
    } finally {
      if (activeRequest === controller) activeRequest = null;
    }
  }

  function render() {
    if (!catalog) return;
    const term = search.value.trim().toLowerCase();
    searchLabel.hidden = view === "flyers";
    results.replaceChildren();
    if (view === "flyers") {
      if (!catalog.flyers.length) results.append(element("p", "No public flyer was found for this store."));
      for (const [page, url, start, end] of catalog.flyers) {
        if (!/^https:\/\/assets\.swiftlycontent\.net\/assets\/flyer\//.test(url)) continue;
        const link = element("a", `Open page ${page} · ${start || ""} to ${end || ""}`);
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        const image = document.createElement("img");
        image.loading = "lazy";
        image.alt = `Key Food weekly ad page ${page}`;
        image.src = url;
        const figure = document.createElement("figure");
        figure.append(link, image);
        results.append(figure);
      }
      return;
    }

    const entries = view === "products" ? catalog.products.map(([id, name, price]) => ({
      id, name, description: price === null ? "Price unavailable" : currency.format(price),
    })) : catalog.offers.flatMap(([section, deals]) => deals.map(([brand, title, price, expires]) => ({
      name: [brand, title].filter(Boolean).join(" · "),
      description: [section, price === title ? null : price, expires].filter(Boolean).join(" · "),
    })));
    const matches = entries.filter(entry => `${entry.name} ${entry.description}`.toLowerCase().includes(term));
    if (view === "offers") {
      results.append(element("p", "Recorded offers. Check Key Food for current terms and eligibility."));
    }
    results.append(element("p", matches.length ? `${matches.length} results` : "No matching entries in this snapshot."));
    const list = document.createElement("ul");
    for (const {id, name, description} of matches.slice(0, limit)) {
      const item = document.createElement("li");
      const title = element(id ? "a" : "strong", name);
      if (id) {
        title.href = `https://www.keyfood.com/product/${encodeURIComponent(id)}`;
        title.target = "_blank";
        title.rel = "noopener noreferrer";
      }
      item.append(title, element("span", description));
      list.append(item);
    }
    results.append(list);
    if (matches.length > limit) {
      const more = element("button", "Show more");
      more.type = "button";
      more.addEventListener("click", () => {
        const previous = limit;
        limit += pageSize;
        render();
        results.querySelectorAll("li")[previous]?.querySelector("a")?.focus();
      });
      results.append(more);
    }
  }

  borough.addEventListener("change", updateLocations);
  store.addEventListener("change", selectStore);
  search.addEventListener("input", () => { limit = pageSize; render(); });
  for (const button of views) {
    button.addEventListener("click", () => {
      view = button.dataset.keyFoodView;
      views.forEach(item => item.setAttribute("aria-pressed", String(item === button)));
      search.value = "";
      limit = pageSize;
      render();
    });
  }
})();
