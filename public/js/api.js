/* Thin client for our Flask REST API (backed by AirQualityFacade). */
const AqiApi = {
  async _get(path) {
    const res = await fetch(path, { headers: { Accept: "application/json" } });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try { msg = (await res.json()).error || msg; } catch (_) { /* ignore */ }
      throw new Error(msg);
    }
    return res.json();
  },
  getMap() { return this._get("/api/map"); },
  getCity(id) { return this._get(`/api/city/${encodeURIComponent(id)}`); },
  search(q) { return this._get(`/api/search?q=${encodeURIComponent(q)}`).then((d) => d.results); },
};
