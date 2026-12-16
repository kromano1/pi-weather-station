// Full-screen readings for the touchscreen / HDMI kiosk. Polls /kiosk.json; all text is
// set with textContent (never innerHTML), so nothing in the data can become markup.
"use strict";
(function () {
  const k = document.getElementById("k");
  const $ = (id) => document.getElementById(id);
  const show = (id, on) => { $(id).hidden = !on; };
  const tempColour = (f) => {            // the Rainbow HAT LED scale: blue, cyan, green, yellow, red
    const stops = [[20, [80, 130, 255]], [37.5, [60, 220, 230]], [55, [70, 220, 110]], [72.5, [255, 215, 60]], [90, [255, 80, 60]]];
    if (f <= stops[0][0]) return stops[0][1];
    for (let i = 1; i < stops.length; i++) {
      if (f <= stops[i][0]) {
        const [a, ca] = stops[i - 1], [b, cb] = stops[i], t = (f - a) / (b - a);
        return ca.map((c, j) => Math.round(c + (cb[j] - c) * t));
      }
    }
    return stops[stops.length - 1][1];
  };
  function clock() {
    $("clock").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  let lastOk = Date.now();
  function render(data) {
    const running = !!(data && data.running);
    const v = running ? data.view : null;       // a stopped display program's view is old
    const ready = !!(v && v.ready);
    k.classList.toggle("wait", !ready);
    show("waiting", !ready);
    $("waiting").textContent = running ? "Waiting for readings…" : "Display program not running";
    if (!v) return;
    $("place").textContent = v.place || "Weather";
    const tag = v.not_usual ? (v.source === "backup" ? "Online" + (v.provider ? ": " + v.provider : "") : "Station") : "";
    $("tag").textContent = tag; show("tag", !!tag);
    show("old", v.stale);
    if (!ready) return;
    $("temp").textContent = v.temp + "°";
    $("unit").textContent = v.unit;
    const c = tempColour(v.temp_f);
    $("temp").style.color = "rgb(" + c.join(",") + ")";
    $("hum").textContent = v.humidity; show("r-hum", v.humidity !== null);
    $("wind").textContent = v.wind + (v.gust !== null ? " / " + v.gust : "") + " " + v.wind_unit + (v.dir ? " " + v.dir : "");
    show("r-wind", v.wind !== null);
    $("pres").textContent = v.pressure + " " + v.pressure_unit; show("r-pres", v.pressure !== null);
    $("batt").textContent = v.battery; show("r-batt", v.battery !== null);
    const foot = $("foot");
    foot.className = v.warning ? "warn" : "";
    if (v.warning) {
      foot.textContent = v.warning;
    } else {
      const parts = [];
      if (v.forecast) parts.push(v.forecast);
      if (v.pop !== null) parts.push(v.pop + "% chance");
      foot.textContent = parts.length ? "Next 12 hours: " + parts.join(", ") : "";
    }
  }
  async function poll() {
    try {
      const r = await fetch(k.dataset.url, { cache: "no-store", credentials: "same-origin" });
      if (r.ok) { render(await r.json()); lastOk = Date.now(); return; }
    } catch (e) { /* the web service restarting: try again next time */ }
    if (Date.now() - lastOk > 120000) show("old", true);   // no answer for 2 minutes
  }
  clock(); poll();
  setInterval(clock, 10000);
  setInterval(poll, 10000);
})();
