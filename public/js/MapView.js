/* MapView: Leaflet map, colour-coded AQI markers, pollutant filter, region views, selection. */
class MapView {
  static REGIONS = {
    bc: [[48.3, -132.0], [59.0, -114.5]],
    canada: [[42.0, -138.0], [63.0, -53.0]],
  };

  // Esri basemaps: free, no API key (CARTO now watermarks non-localhost domains).
  // Each style = [base layer, optional label layer]; "grey" follows the light/dark theme.
  static TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/{layer}/MapServer/tile/{z}/{y}/{x}";
  static ESRI_ATTR = 'Tiles &copy; <a href="https://www.esri.com">Esri</a> &mdash; Esri, HERE, Garmin, USGS, &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
  static BASEMAPS = {
    grey: {
      label: "Grey",
      layers: (theme) => theme === "dark"
        ? ["Canvas/World_Dark_Gray_Base", "Canvas/World_Dark_Gray_Reference"]
        : ["Canvas/World_Light_Gray_Base", "Canvas/World_Light_Gray_Reference"],
      nativeZoom: 16,
    },
    streets: { label: "Streets", layers: () => ["World_Street_Map"], nativeZoom: 18 },
    terrain: { label: "Terrain", layers: () => ["World_Topo_Map"], nativeZoom: 18 },
    satellite: {
      label: "Satellite",
      layers: () => ["World_Imagery", "Reference/World_Boundaries_and_Places"],
      nativeZoom: 18,
      attribution: 'Imagery &copy; <a href="https://www.esri.com">Esri</a>, Maxar, Earthstar Geographics &mdash; labels &copy; Esri',
    },
  };

  /** URL of one sample tile (Vancouver area) used for the style-picker thumbnails. */
  static thumbnail(style, theme) {
    const layer = MapView.BASEMAPS[style].layers(theme)[0];
    return MapView.TILE_URL.replace("{layer}", layer).replace("{z}", 7).replace("{y}", 43).replace("{x}", 20);
  }

  constructor(elementId, { onSelect } = {}) {
    this.onSelect = onSelect || (() => {});
    this.map = L.map(elementId, { zoomControl: false, worldCopyJump: true, minZoom: 3, attributionControl: true });
    L.control.zoom({ position: "bottomright" }).addTo(this.map);
    this.map.attributionControl.setPrefix(false);

    this.tiles = null;
    this.theme = "light";
    this.basemap = "grey";
    this.cities = [];
    this.markers = new Map();
    this.filter = "aqi";
    this.selectedId = null;
    this.layer = L.layerGroup().addTo(this.map);

    this.map.on("zoomend", () => this._updateZoomClass());
    this._padding = () => (window.innerWidth > 760 ? { paddingTopLeft: [380, 20], paddingBottomRight: [20, 20] } : { padding: [20, 20] });
    this.showRegion("bc", false);
  }

  setTheme(theme) {
    this.theme = theme;
    this._applyTiles();
  }

  setBasemap(style) {
    this.basemap = MapView.BASEMAPS[style] ? style : "grey";
    this._applyTiles();
  }

  _applyTiles() {
    if (this.tiles) this.tiles.forEach((t) => this.map.removeLayer(t));
    const style = MapView.BASEMAPS[this.basemap] || MapView.BASEMAPS.grey;
    const opts = { maxZoom: 19, maxNativeZoom: style.nativeZoom };
    this.tiles = style.layers(this.theme).map((layer, i) =>
      L.tileLayer(MapView.TILE_URL.replace("{layer}", layer),
        i === 0 ? { ...opts, attribution: style.attribution || MapView.ESRI_ATTR } : opts));
    this.tiles.forEach((t) => t.addTo(this.map));
    this.map.getContainer().dataset.basemap = this.basemap;
  }

  setData(cities) {
    this.cities = cities;
    this._draw();
  }

  setFilter(pollutant) {
    this.filter = pollutant;
    this._draw();
  }

  valueFor(city) {
    if (this.filter === "aqi") return city.aqi;
    const p = city.pollutants?.[this.filter];
    return p ? p.aqi : null;
  }

  showRegion(region, animate = true) {
    this.map.flyToBounds(MapView.REGIONS[region] || MapView.REGIONS.canada, { ...this._padding(), animate, duration: 0.9 });
  }

  focusCity(id) {
    const marker = this.markers.get(id);
    if (!marker) return;
    const target = marker.getLatLng();
    const zoom = Math.max(this.map.getZoom(), 9);
    // Offset so the city isn't hidden behind the detail drawer on desktop.
    if (window.innerWidth > 760) {
      const point = this.map.project(target, zoom).add([180, 0]);
      this.map.flyTo(this.map.unproject(point, zoom), zoom, { duration: 0.8 });
    } else {
      const point = this.map.project(target, zoom).add([0, window.innerHeight * 0.22]);
      this.map.flyTo(this.map.unproject(point, zoom), zoom, { duration: 0.8 });
    }
    this.setSelected(id);
  }

  setSelected(id) {
    this.selectedId = id;
    this.markers.forEach((m, mid) => m.getElement()?.classList.toggle("selected", mid === id));
  }

  _draw() {
    this.layer.clearLayers();
    this.markers.clear();
    // Draw cleanest first so the most polluted cities sit on top.
    const sorted = [...this.cities].sort((a, b) => (this.valueFor(a) ?? -1) - (this.valueFor(b) ?? -1));
    for (const city of sorted) {
      const value = this.valueFor(city);
      const { bg, fg } = Aqi.colours(value);
      const alert = value != null && value > 150 ? " alert" : "";
      const icon = L.divIcon({
        className: "aqi-marker",
        html: `<div class="m${alert}${value == null ? " nodata" : ""}" style="--c:${bg};--t:${fg}"><span>${value ?? "–"}</span></div>`,
        iconSize: [34, 34],
        iconAnchor: [17, 17],
      });
      const marker = L.marker([city.lat, city.lon], { icon, keyboard: true, title: city.name, zIndexOffset: value ?? 0 });
      marker.bindTooltip(
        `<strong>${Aqi.escape(city.name)}</strong><span>${value ?? "No data"}${value != null ? ` · ${Aqi.escape(Aqi.category(value)?.label || "")}` : ""}</span>`,
        { direction: "top", offset: [0, -16], className: "aqi-tip" });
      marker.on("click", () => this.onSelect(city.id));
      marker.addTo(this.layer);
      this.markers.set(city.id, marker);
    }
    this._updateZoomClass();
    if (this.selectedId) this.setSelected(this.selectedId);
  }

  _updateZoomClass() {
    const el = this.map.getContainer();
    const z = this.map.getZoom();
    el.classList.toggle("zoom-far", z < 5);
    el.classList.toggle("zoom-mid", z >= 5 && z < 7);
  }
}
