/* CityPopup: the city-detail drawer (AQI gauge, health advice, pollutant cards, 24 h chart). */
class CityPopup {
  constructor(drawerEl, contentEl, { onClose } = {}) {
    this.drawer = drawerEl;
    this.content = contentEl;
    this.onClose = onClose || (() => {});
  }

  get isOpen() { return this.drawer.classList.contains("open"); }

  open() {
    this.drawer.classList.add("open");
    this.drawer.setAttribute("aria-hidden", "false");
  }

  close() {
    if (!this.isOpen) return;
    this.drawer.classList.remove("open");
    this.drawer.setAttribute("aria-hidden", "true");
    this.onClose();
  }

  showLoading(city) {
    this.content.innerHTML = `
      <div class="d-head"><h2>${Aqi.escape(city.name)}</h2><p>${Aqi.escape(city.province)}, ${Aqi.escape(city.country)}</p></div>
      <div class="skeleton sk-gauge"></div><div class="skeleton sk-line"></div>
      <div class="skeleton sk-cards"></div><div class="skeleton sk-chart"></div>`;
    this.open();
  }

  showError(message) {
    this.content.insertAdjacentHTML("beforeend", `<p class="d-error">Could not load details: ${Aqi.escape(message)}</p>`);
  }

  render(city) {
    const e = Aqi.escape;
    const cat = Aqi.category(city.aqi);
    const { bg } = Aqi.colours(city.aqi);
    const sources = [...new Set(Object.values(city.pollutants || {}).map((p) => p.source))];
    const sourceText = sources.map((s) => (s === "openaq" ? "OpenAQ station (measured)" : s === "openmeteo" ? "Open-Meteo (modelled)" : s)).join(" + ");

    this.content.innerHTML = `
      <div class="d-head">
        <h2>${e(city.name)}</h2>
        <p>${e(city.province)}, ${e(city.country)} · updated ${Aqi.timeAgo(city.updated_at)}</p>
      </div>

      <div class="d-hero" style="--c:${bg}">
        ${CityPopup.gauge(city.aqi)}
        <div class="d-hero-text">
          <span class="d-cat">${cat ? e(cat.label) : "No current data"}</span>
          ${city.dominant_pollutant ? `<span class="d-main">Main pollutant: <strong>${e(Aqi.short[city.dominant_pollutant])}</strong></span>` : ""}
        </div>
      </div>

      ${cat ? `<div class="d-advice" style="--c:${bg}">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l9 16H3L12 3z"/><path d="M12 10v4M12 17h.01"/></svg>
        <p>${e(cat.advice)}</p></div>` : ""}

      <h3 class="d-section">Pollutants</h3>
      <div class="p-grid">${CityPopup.pollutantCards(city)}</div>

      <h3 class="d-section">Last 24 hours</h3>
      ${CityPopup.chart(city.history || [])}

      <p class="d-foot">Source: ${e(sourceText || "–")}. AQI uses US EPA breakpoints on the latest hourly values.</p>`;
    this.open();
  }

  /* Semicircle gauge: six equal-width bands, indicator at the city's AQI. */
  static gauge(aqi) {
    const cats = Aqi.categories;
    const cx = 100, cy = 100, r = 78, gap = 0.025;
    const pt = (t) => [cx + r * Math.cos(Math.PI - t * Math.PI), cy - r * Math.sin(Math.PI - t * Math.PI)];
    const arcs = cats.map((c, i) => {
      const [x1, y1] = pt(i / cats.length + (i ? gap / 2 : 0));
      const [x2, y2] = pt((i + 1) / cats.length - (i < cats.length - 1 ? gap / 2 : 0));
      const active = aqi != null && Aqi.category(aqi)?.key === c.key;
      return `<path d="M${x1.toFixed(1)} ${y1.toFixed(1)} A${r} ${r} 0 0 1 ${x2.toFixed(1)} ${y2.toFixed(1)}"
        stroke="${Aqi.palette[c.key].bg}" stroke-width="${active ? 16 : 12}" fill="none" stroke-linecap="round" opacity="${aqi == null || active ? 1 : 0.35}"/>`;
    }).join("");
    let dot = "";
    if (aqi != null) {
      const idx = cats.indexOf(Aqi.category(aqi));
      const c = cats[idx];
      const frac = Math.min(1, Math.max(0, (aqi - c.low) / (c.high - c.low + 1)));
      const [x, y] = pt((idx + frac) / cats.length);
      dot = `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="9" fill="var(--panel-solid)" stroke="${Aqi.palette[c.key].bg}" stroke-width="4"/>`;
    }
    return `<svg class="gauge" viewBox="0 0 200 116" role="img" aria-label="AQI ${aqi ?? "unavailable"}">
      ${arcs}${dot}
      <text x="100" y="94" text-anchor="middle" class="g-num">${aqi ?? "–"}</text>
      <text x="100" y="112" text-anchor="middle" class="g-lbl">US AQI</text></svg>`;
  }

  static pollutantCards(city) {
    const entries = Object.entries(city.pollutants || {});
    if (!entries.length) return `<p class="muted">No pollutant readings.</p>`;
    return entries.map(([key, p]) => {
      const { bg } = Aqi.colours(p.aqi);
      const pct = p.aqi == null ? 0 : Math.max(4, Math.min(100, (p.aqi / 200) * 100));
      const val = p.value >= 100 ? Math.round(p.value) : p.value >= 10 ? p.value.toFixed(1) : p.value.toFixed(2);
      return `<div class="p-card${key === city.dominant_pollutant ? " dominant" : ""}">
        <div class="p-top"><span class="p-name">${Aqi.escape(Aqi.short[key] || key)}</span>
          <span class="p-aqi" style="color:${bg}">${p.aqi ?? "–"}</span></div>
        <div class="p-val">${val} <span>${Aqi.escape(p.unit)}</span></div>
        <div class="p-bar"><i style="width:${pct}%;background:${bg}"></i></div>
        <div class="p-sub">${Aqi.escape(Aqi.long[key] || "")}</div>
      </div>`;
    }).join("");
  }

  static chart(history) {
    if (history.length < 2) return `<p class="muted">History builds up as hourly readings arrive.</p>`;
    const w = 340, h = 132, top = 8, bottom = 20, left = 26;
    const max = Math.max(60, ...history.map((p) => p.aqi)) * 1.15;
    const y = (v) => top + (h - top - bottom) * (1 - v / max);
    const bw = (w - left) / history.length;
    const grid = [50, 100, 150, 200].filter((v) => v < max).map((v) =>
      `<line x1="${left}" x2="${w}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="c-grid"/>
       <text x="${left - 6}" y="${(y(v) + 3).toFixed(1)}" text-anchor="end" class="c-axis">${v}</text>`).join("");
    const bars = history.map((p, i) => {
      const x = left + i * bw + 1;
      const yy = y(p.aqi);
      const t = new Date(p.time).toLocaleTimeString([], { hour: "numeric" });
      return `<rect x="${x.toFixed(1)}" y="${yy.toFixed(1)}" width="${Math.max(2, bw - 3).toFixed(1)}" height="${(h - bottom - yy).toFixed(1)}"
        rx="3" fill="${Aqi.colours(p.aqi).bg}" class="c-bar"><title>${t} · AQI ${p.aqi}</title></rect>`;
    }).join("");
    const label = (i, anchor) => {
      const t = new Date(history[i].time).toLocaleTimeString([], { hour: "numeric" });
      const x = left + i * bw + bw / 2;
      return `<text x="${x.toFixed(1)}" y="${h - 4}" text-anchor="${anchor}" class="c-axis">${i === history.length - 1 ? "Now" : t}</text>`;
    };
    const mid = Math.floor(history.length / 2);
    return `<svg class="chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="AQI over the last 24 hours">
      ${grid}${bars}${label(0, "start")}${label(mid, "middle")}${label(history.length - 1, "end")}</svg>`;
  }
}
