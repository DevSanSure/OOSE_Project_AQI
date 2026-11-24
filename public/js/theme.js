/* Shared display helpers: AQI category lookup, display palette, labels, escaping.
   Category ranges/labels/advice come from the API (AQICategory); the display palette is a
   softened version of the EPA colours for a modern look while keeping the same meaning. */
const Aqi = {
  palette: {
    good:           { bg: "#34c759", fg: "#05260f" },
    moderate:       { bg: "#f5c518", fg: "#352800" },
    usg:            { bg: "#ff8a3d", fg: "#3a1500" },
    unhealthy:      { bg: "#ef4444", fg: "#ffffff" },
    very_unhealthy: { bg: "#9b51e0", fg: "#ffffff" },
    hazardous:      { bg: "#8b1538", fg: "#ffffff" },
  },
  noData: { bg: "#94a3b8", fg: "#ffffff" },
  short: { aqi: "AQI", pm25: "PM2.5", pm10: "PM10", o3: "O₃", no2: "NO₂", so2: "SO₂", co: "CO" },
  long: {
    aqi: "Overall air quality", pm25: "Fine particles", pm10: "Coarse particles", o3: "Ozone",
    no2: "Nitrogen dioxide", so2: "Sulphur dioxide", co: "Carbon monoxide",
  },
  categories: [],

  init(categories) { this.categories = categories || []; },

  category(aqi) {
    if (aqi == null || !this.categories.length) return null;
    return this.categories.find((c) => aqi <= c.high) || this.categories[this.categories.length - 1];
  },

  colours(aqi) {
    const c = this.category(aqi);
    return c ? this.palette[c.key] || this.noData : this.noData;
  },

  escape(text) {
    return String(text ?? "").replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  },

  timeAgo(iso) {
    if (!iso) return "unknown";
    const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
    if (mins < 1) return "just now";
    if (mins < 60) return `${mins} min ago`;
    const hrs = Math.round(mins / 60);
    return hrs < 24 ? `${hrs} h ago` : new Date(iso).toLocaleDateString();
  },
};
