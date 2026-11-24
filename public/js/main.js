/* Wires the UI: data loading, theme, sidebar (filters, summary, ranking), search, drawer. */
(function () {
  const $ = (id) => document.getElementById(id);
  const state = { cities: [], filter: "aqi", region: "bc", rank: "worst", pollutants: [] };

  const popup = new CityPopup($("drawer"), $("drawer-content"), {
    onClose: () => {
      view.setSelected(null);
      try { history.replaceState(null, "", location.pathname); } catch (_) { /* ignore */ }
    },
  });
  const view = new MapView("map", { onSelect: selectCity });

  /* ---------- theme & map style ---------- */
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (_) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (_) { /* ignore */ } },
  };

  function renderBasemapMenu() {
    const theme = document.documentElement.getAttribute("data-theme") || "light";
    $("bm-menu").innerHTML = Object.entries(MapView.BASEMAPS).map(([key, s]) => `
      <button type="button" role="radio" class="bm-option${key === view.basemap ? " active" : ""}" data-style="${key}"
              aria-checked="${key === view.basemap}">
        <img src="${MapView.thumbnail(key, theme)}" alt="" loading="lazy" width="64" height="64">
        <span>${Aqi.escape(s.label)}</span>
      </button>`).join("");
    $("bm-current").textContent = MapView.BASEMAPS[view.basemap].label;
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    view.setTheme(theme);
    renderBasemapMenu();
  }

  view.basemap = MapView.BASEMAPS[store.get("aqi-basemap")] ? store.get("aqi-basemap") : "grey";
  applyTheme(document.documentElement.getAttribute("data-theme") || "light");

  $("theme-toggle").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    store.set("aqi-theme", next);
    applyTheme(next);
  });

  function setBasemapMenu(open) {
    $("bm-menu").hidden = !open;
    $("bm-toggle").setAttribute("aria-expanded", String(open));
  }
  $("bm-toggle").addEventListener("click", () => setBasemapMenu($("bm-menu").hidden));
  $("bm-menu").addEventListener("click", (e) => {
    const btn = e.target.closest(".bm-option");
    if (!btn) return;
    view.setBasemap(btn.dataset.style);
    store.set("aqi-basemap", view.basemap);
    renderBasemapMenu();
    setBasemapMenu(false);
  });
  document.addEventListener("click", (e) => {
    if (!$("bm-menu").hidden && !$("basemap-switch").contains(e.target)) setBasemapMenu(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("bm-menu").hidden) setBasemapMenu(false);
  });

  /* ---------- helpers ---------- */
  function notice(text) {
    $("notice").textContent = text || "";
    $("notice").hidden = !text;
  }
  const valueFor = (c) => view.valueFor(c);
  const regionCities = () => state.cities.filter((c) => state.region === "canada" || c.province === "BC");
  const chip = (v) => {
    const { bg, fg } = Aqi.colours(v);
    return `<span class="pill" style="background:${bg};color:${fg}">${v ?? "–"}</span>`;
  };

  /* ---------- sidebar ---------- */
  function renderChips() {
    const keys = ["aqi", ...state.pollutants.map((p) => p.key)];
    $("pollutant-chips").innerHTML = keys.map((k) =>
      `<button type="button" role="radio" class="chip${k === state.filter ? " active" : ""}" data-key="${k}"
         aria-checked="${k === state.filter}" title="${Aqi.escape(Aqi.long[k] || k)}">${Aqi.escape(Aqi.short[k] || k)}</button>`).join("");
  }

  function renderLegend() {
    $("legend").innerHTML = `
      <div class="lg-bar">${Aqi.categories.map((c) =>
        `<span style="background:${Aqi.palette[c.key].bg}" title="${Aqi.escape(c.label)} (${c.low}–${c.high})"></span>`).join("")}</div>
      <div class="lg-ticks"><span>0</span><span>50</span><span>100</span><span>150</span><span>200</span><span>300</span><span>500</span></div>
      <div class="lg-labels"><span>Good</span><span>Unhealthy</span><span>Hazardous</span></div>`;
  }

  function renderSummary() {
    const cities = regionCities();
    const values = cities.map(valueFor).filter((v) => v != null);
    const avg = values.length ? Math.round(values.reduce((a, b) => a + b, 0) / values.length) : null;
    const cat = Aqi.category(avg);
    const regionName = state.region === "bc" ? "BC" : "Canada";
    $("summary-label").textContent = `${state.filter === "aqi" ? "Average AQI" : `Average ${Aqi.short[state.filter]} AQI`} · ${regionName}`;
    $("summary-aqi").textContent = avg ?? "–";
    $("summary-aqi").style.color = avg == null ? "" : Aqi.colours(avg).bg;
    $("summary-cat").textContent = cat ? cat.label : "";

    const counts = Aqi.categories.map((c) => ({ c, n: values.filter((v) => Aqi.category(v).key === c.key).length }));
    const missing = cities.length - values.length;
    $("dist-bar").innerHTML = counts.filter((x) => x.n).map((x) =>
      `<span style="flex:${x.n};background:${Aqi.palette[x.c.key].bg}" title="${Aqi.escape(x.c.label)}: ${x.n}"></span>`).join("")
      + (missing ? `<span style="flex:${missing};background:${Aqi.noData.bg}" title="No data: ${missing}"></span>` : "");
    $("dist-legend").innerHTML = counts.filter((x) => x.n).map((x) =>
      `<span><i style="background:${Aqi.palette[x.c.key].bg}"></i>${Aqi.escape(x.c.label)} <b>${x.n}</b></span>`).join("")
      + (missing ? `<span><i style="background:${Aqi.noData.bg}"></i>No data <b>${missing}</b></span>` : "");
  }

  function renderRanking() {
    const sorted = regionCities().filter((c) => valueFor(c) != null)
      .sort((a, b) => (state.rank === "worst" ? valueFor(b) - valueFor(a) : valueFor(a) - valueFor(b)))
      .slice(0, 8);
    $("rank-list").innerHTML = sorted.length ? sorted.map((c, i) => `
      <li><button type="button" data-id="${Aqi.escape(c.id)}">
        <span class="rank-n">${i + 1}</span>
        <span class="rank-name">${Aqi.escape(c.name)}<small>${Aqi.escape(c.province)}</small></span>
        ${chip(valueFor(c))}
      </button></li>`).join("") : `<li class="muted">No data for this pollutant.</li>`;
  }

  function renderAll() {
    renderChips();
    renderSummary();
    renderRanking();
  }

  /* ---------- data ---------- */
  async function loadMap() {
    try {
      const data = await AqiApi.getMap();
      Aqi.init(data.categories);
      state.cities = data.cities;
      state.pollutants = data.pollutants;
      view.setData(data.cities);
      renderLegend();
      renderAll();
      const withData = data.cities.filter((c) => c.aqi != null).length;
      $("status").textContent = data.updated_at ? `${withData} cities · updated ${Aqi.timeAgo(data.updated_at)}` : "No readings yet";
      notice(withData ? "" : "No air quality data yet — the hourly collector hasn't run.");
      return true;
    } catch (err) {
      $("status").textContent = "Unable to load data";
      notice(`Couldn't load map data (${err.message}). Retrying shortly…`);
      return false;
    }
  }

  /* ---------- selection ---------- */
  async function selectCity(id) {
    const summary = state.cities.find((c) => c.id === id);
    if (!summary) return;
    view.focusCity(id);
    popup.showLoading(summary);
    try { history.replaceState(null, "", `#${id}`); } catch (_) { /* ignore */ }
    if (window.innerWidth <= 760) setSidebarCollapsed(true);
    try {
      const city = await AqiApi.getCity(id);
      if (view.selectedId === id) popup.render(city);
    } catch (err) {
      popup.showError(err.message);
    }
  }

  $("drawer-close").addEventListener("click", () => popup.close());
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && popup.isOpen && document.activeElement !== $("search-input")) popup.close();
    if (e.key === "/" && document.activeElement.tagName !== "INPUT") { e.preventDefault(); $("search-input").focus(); }
  });

  /* ---------- sidebar interactions ---------- */
  $("pollutant-chips").addEventListener("click", (e) => {
    const btn = e.target.closest(".chip");
    if (!btn) return;
    state.filter = btn.dataset.key;
    view.setFilter(state.filter);
    renderAll();
  });

  document.querySelectorAll(".segmented button").forEach((btn) => btn.addEventListener("click", () => {
    document.querySelectorAll(".segmented button").forEach((b) => b.classList.toggle("active", b === btn));
    state.region = btn.dataset.region;
    view.showRegion(state.region);
    renderSummary();
    renderRanking();
  }));

  document.querySelectorAll(".tabs button").forEach((btn) => btn.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach((b) => {
      b.classList.toggle("active", b === btn);
      b.setAttribute("aria-selected", String(b === btn));
    });
    state.rank = btn.dataset.rank;
    renderRanking();
  }));

  $("rank-list").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-id]");
    if (btn) selectCity(btn.dataset.id);
  });

  function setSidebarCollapsed(collapsed) {
    $("sidebar").classList.toggle("collapsed", collapsed);
    $("sidebar-toggle").setAttribute("aria-expanded", String(!collapsed));
  }
  $("sidebar-toggle").addEventListener("click", () => setSidebarCollapsed(!$("sidebar").classList.contains("collapsed")));
  if (window.innerWidth <= 760) setSidebarCollapsed(true);

  /* ---------- search ---------- */
  const input = $("search-input");
  const list = $("search-results");
  let results = [];
  let active = -1;
  let timer = null;

  function closeResults() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    active = -1;
  }

  function renderResults() {
    list.innerHTML = results.length ? results.map((c, i) => `
      <li role="option" data-id="${Aqi.escape(c.id)}" aria-selected="${i === active}">
        <span class="sr-name">${Aqi.escape(c.name)}<small>${Aqi.escape(c.province)}</small></span>${chip(c.aqi)}
      </li>`).join("") : `<li class="empty">No matching city</li>`;
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  function choose(id) {
    closeResults();
    input.value = "";
    input.blur();
    selectCity(id);
  }

  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q) { closeResults(); return; }
    timer = setTimeout(async () => {
      try {
        results = await AqiApi.search(q);
        active = results.length ? 0 : -1;
        renderResults();
      } catch (_) { closeResults(); }
    }, 150);
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeResults(); input.blur(); return; }
    if (list.hidden || !results.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + results.length) % results.length;
      renderResults();
    } else if (e.key === "Enter" && active >= 0) {
      e.preventDefault();
      choose(results[active].id);
    }
  });
  list.addEventListener("mousedown", (e) => {
    const li = e.target.closest("li[data-id]");
    if (li) { e.preventDefault(); choose(li.dataset.id); }
  });
  input.addEventListener("blur", () => setTimeout(closeResults, 120));

  /* ---------- boot ---------- */
  loadMap().then((ok) => {
    const id = decodeURIComponent(location.hash.slice(1));
    if (ok && id) selectCity(id);
  });
  setInterval(loadMap, 10 * 60 * 1000);
})();
