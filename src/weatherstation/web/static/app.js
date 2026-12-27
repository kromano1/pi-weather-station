/* Weather dashboard. A local file so the page can keep a strict CSP:
   text is always set with textContent, and SVG/charts are built with DOM APIs. */
(function () {
  "use strict";

  var B = document.body.dataset;
  var SVGNS = "http://www.w3.org/2000/svg";
  var state = { range: B.range || "24h", units: B.units || "imperial", charts: {}, latest: null, history: null, forecast: null };
  try {
    var savedUnits = window.localStorage.getItem("weather-units");
    if (savedUnits === "imperial" || savedUnits === "metric") state.units = savedUnits;
  } catch (e) { /* storage unavailable */ }
  var refreshMs = Math.max(30, parseInt(B.refresh, 10) || 60) * 1000;
  function numAttr(v) { return v === "" || v == null ? null : parseFloat(v); }
  var alertCfg = { frost: numAttr(B.frost), heat: numAttr(B.heat), gust: numAttr(B.gust) };

  // ---- units and formatting -----------------------------------------------
  function imp() { return state.units === "imperial"; }
  function t(c) { return c == null ? null : imp() ? c * 9 / 5 + 32 : c; }
  function w(ms) { return ms == null ? null : imp() ? ms * 2.23694 : ms; }
  function tUnit() { return imp() ? "°F" : "°C"; }
  function wUnit() { return imp() ? "mph" : "m/s"; }
  var P = { hPa: [1, 1, "hPa"], inHg: [0.0295299830714, 2, "inHg"], mmHg: [0.750061683, 0, "mmHg"] }[B.pressureUnit] || [1, 1, "hPa"];
  function p(hpa) { return hpa == null ? null : hpa * P[0]; }
  function fmt(v, d) {
    if (v == null || !isFinite(v)) return "–";
    var out = Number(v).toFixed(d);
    return /^-0(\.0+)?$/.test(out) ? out.slice(1) : out;
  }
  function hour12() { return B.time === "12h" ? true : B.time === "24h" ? false : undefined; }

  function dewPointC(tc, rh) {
    if (tc == null || rh == null || rh <= 0) return null;
    var a = 17.62, b = 243.12, g = Math.log(rh / 100) + (a * tc) / (b + tc);
    return (b * g) / (a - g);
  }
  function feelsLikeC(tc, rh, ms) {
    if (tc == null) return null;
    var f = tc * 9 / 5 + 32, mph = (ms || 0) * 2.23694, out = f;
    if (f <= 50 && mph > 3) {
      out = 35.74 + 0.6215 * f - 35.75 * Math.pow(mph, 0.16) + 0.4275 * f * Math.pow(mph, 0.16);
    } else if (f >= 80 && rh != null && rh >= 40) {
      out = -42.379 + 2.04901523 * f + 10.14333127 * rh - 0.22475541 * f * rh - 0.00683783 * f * f -
        0.05481717 * rh * rh + 0.00122874 * f * f * rh + 0.00085282 * f * rh * rh - 0.00000199 * f * f * rh * rh;
    }
    return (out - 32) * 5 / 9;
  }
  var BEAUFORT = [[0.5, "Calm"], [1.6, "Light air"], [3.4, "Light breeze"], [5.5, "Gentle breeze"],
    [8, "Moderate breeze"], [10.8, "Fresh breeze"], [13.9, "Strong breeze"], [17.2, "Near gale"],
    [20.8, "Gale"], [24.5, "Strong gale"], [28.5, "Storm"], [32.7, "Violent storm"], [Infinity, "Hurricane force"]];
  function beaufort(ms) { for (var i = 0; i < BEAUFORT.length; i++) if (ms < BEAUFORT[i][0]) return BEAUFORT[i][1]; return ""; }
  function tempWord(c) {
    if (c == null) return "";
    return c < -10 ? "Bitterly cold" : c < 0 ? "Freezing" : c < 8 ? "Cold" : c < 15 ? "Cool" :
      c < 22 ? "Mild" : c < 28 ? "Warm" : c < 33 ? "Hot" : "Very hot";
  }
  function description(L) {
    var parts = [tempWord(L.temp_c)];
    var ms = L.wind_ms || 0;
    if (ms >= 10.8) parts.push("windy"); else if (ms >= 5.5) parts.push("breezy");
    if (L.humidity != null && L.humidity >= 80 && L.temp_c != null && L.temp_c >= 20) parts.push("muggy");
    else if (L.humidity != null && L.humidity < 25) parts.push("dry");
    return parts.length > 1 ? parts.slice(0, -1).join(", ") + " and " + parts[parts.length - 1] : parts[0];
  }
  function baroWord(hpa) {
    if (hpa == null) return "–";
    return hpa < 975 ? "Stormy" : hpa < 991 ? "Rain" : hpa < 1008 ? "Change" : hpa < 1025 ? "Fair" : "Very dry";
  }
  function ago(s) {
    return s < 5400 ? Math.max(1, Math.round(s / 60)) + " min" : s < 172800 ? Math.round(s / 3600) + " hours" : Math.round(s / 86400) + " days";
  }
  function throttleNow(f) { return f != null && (f & 0xF) !== 0; }
  function throttleText(f) {
    if (f == null) return "Throttle status unknown";
    if (f === 0) return "No throttling since boot";
    var now = [];
    if (f & 0x1) now.push("under-voltage");
    if (f & 0x2) now.push("frequency capped");
    if (f & 0x4) now.push("throttled");
    if (f & 0x8) now.push("temperature limit");
    return now.length ? "Now: " + now.join(", ") : "Throttled earlier since boot";
  }

  // ---- DOM helpers ----------------------------------------------------------
  function $(id) { return document.getElementById(id); }
  function setText(id, text) { var el = $(id); if (el) el.textContent = text; }
  function setChip(id, text, kind) {
    var el = $(id); if (!el) return;
    el.textContent = text;
    el.className = "chip" + (kind ? " " + kind : "");
  }
  function svgEl(name, attrs, parent) {
    var el = document.createElementNS(SVGNS, name);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(el);
    return el;
  }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); }
  function clamp01(x) { return Math.max(0, Math.min(1, x)); }

  // Semicircle gauge: track, value arc, optional marker (e.g. gust) and end labels.
  function arcPoint(f) { var a = Math.PI * (1 - f); return [100 + 80 * Math.cos(a), 104 - 80 * Math.sin(a)]; }
  function arcPath(f0, f1) {
    var s = arcPoint(f0), e = arcPoint(f1);
    return "M " + s[0].toFixed(2) + " " + s[1].toFixed(2) + " A 80 80 0 0 1 " + e[0].toFixed(2) + " " + e[1].toFixed(2);
  }
  function semiGauge(id, frac, opts) {
    var svg = $(id); if (!svg) return;
    clear(svg);
    opts = opts || {};
    svgEl("path", { d: arcPath(0, 1), "class": "g-track", fill: "none", "stroke-width": 14, "stroke-linecap": "round" }, svg);
    for (var i = 1; i < 4; i++) {
      var a = arcPoint(i / 4), b = [100 + (a[0] - 100) * 0.78, 104 + (a[1] - 104) * 0.78];
      svgEl("line", { x1: a[0] - (a[0] - 100) * 0.12, y1: a[1] - (a[1] - 104) * 0.12, x2: b[0], y2: b[1], "class": "g-tick", "stroke-width": 1.5 }, svg);
    }
    if (frac != null && isFinite(frac)) {
      var f = clamp01(frac);
      svgEl("path", { d: arcPath(0, Math.max(f, 0.001)), "class": "g-value " + (opts.cls || ""), fill: "none",
        "stroke-width": 14, "stroke-linecap": "round" }, svg);
    }
    if (opts.marker != null && isFinite(opts.marker)) {
      var m = arcPoint(clamp01(opts.marker));
      var inner = [100 + (m[0] - 100) * 0.74, 104 + (m[1] - 104) * 0.74];
      var outer = [100 + (m[0] - 100) * 1.14, 104 + (m[1] - 104) * 1.14];
      svgEl("line", { x1: inner[0], y1: inner[1], x2: outer[0], y2: outer[1], "class": "g-marker",
        "stroke-width": 3.5, "stroke-linecap": "round" }, svg);
    }
    if (opts.labels) {
      var l = svgEl("text", { x: 20, y: 116, "text-anchor": "middle", "class": "g-label" }, svg); l.textContent = opts.labels[0];
      var r = svgEl("text", { x: 180, y: 116, "text-anchor": "middle", "class": "g-label" }, svg); r.textContent = opts.labels[1];
    }
  }
  // Full ring gauge.
  function ring(id, frac, cls) {
    var svg = $(id); if (!svg) return;
    clear(svg);
    var r = 50, c = 2 * Math.PI * r;
    svgEl("circle", { cx: 60, cy: 60, r: r, fill: "none", "class": "g-track", "stroke-width": 11 }, svg);
    if (frac != null && isFinite(frac)) {
      svgEl("circle", { cx: 60, cy: 60, r: r, fill: "none", "class": "g-value " + (cls || ""), "stroke-width": 11,
        "stroke-linecap": "round", "stroke-dasharray": c.toFixed(2),
        "stroke-dashoffset": (c * (1 - clamp01(frac))).toFixed(2), transform: "rotate(-90 60 60)" }, svg);
    }
  }
  // Sparkline from an array (nulls are skipped). The scale never spans less than
  // opts.minSpan, so a flat day looks flat, and labels give the top and bottom of the
  // scale and the start and end of the range.
  function spark(id, values, xs, opts) {
    var svg = $(id); if (!svg) return;
    clear(svg);
    opts = opts || {};
    var pts = [], lo = Infinity, hi = -Infinity, n = values.length;
    for (var i = 0; i < n; i++) if (values[i] != null) { lo = Math.min(lo, values[i]); hi = Math.max(hi, values[i]); }
    var labels = ["hi", "lo", "start", "end"].map(function (k) { return $(id + "-" + k); });
    labels.forEach(function (l) { if (l) l.textContent = ""; });
    if (!isFinite(lo) || n < 2) return;
    var minSpan = opts.minSpan || 0;
    if (hi - lo < minSpan) {
      var mid = (hi + lo) / 2;
      lo = mid - minSpan / 2; hi = mid + minSpan / 2;
      if (opts.floor != null && lo < opts.floor) { hi += opts.floor - lo; lo = opts.floor; }
    }
    var vb = svg.viewBox.baseVal, W = vb.width, H = vb.height, pad = 3, span = hi - lo || 1;
    var f = opts.format || function (v) { return fmt(v, 0); };
    if (labels[0]) labels[0].textContent = f(hi);
    if (labels[1]) labels[1].textContent = f(lo);
    if (xs && xs.length) {
      if (labels[2]) labels[2].textContent = tickLabel(xs[0]);
      if (labels[3]) labels[3].textContent = Date.now() / 1000 - xs[xs.length - 1] < 3600 ? "now" : tickLabel(xs[xs.length - 1]);
    }
    for (var j = 0; j < n; j++) {
      if (values[j] == null) continue;
      pts.push([(j / (n - 1)) * W, H - pad - ((values[j] - lo) / span) * (H - 2 * pad)]);
    }
    if (pts.length < 2) return;
    var line = pts.map(function (q) { return q[0].toFixed(1) + "," + q[1].toFixed(1); }).join(" ");
    svgEl("polygon", { points: pts[0][0].toFixed(1) + "," + H + " " + line + " " + pts[pts.length - 1][0].toFixed(1) + "," + H, "class": "s-area" }, svg);
    svgEl("polyline", { points: line, "class": "s-line" }, svg);
  }

  // ---- sky background --------------------------------------------------------
  function updateSky() {
    var h = new Date().getHours();
    document.body.dataset.sky = h >= 5 && h < 8 ? "dawn" : h >= 8 && h < 17 ? "day" : h >= 17 && h < 20 ? "dusk" : "night";
    return document.body.dataset.sky;
  }

  // ---- data ------------------------------------------------------------------
  function getJSON(url) {
    return fetch(url, { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) {
        if (r.status === 401) { window.location.assign("/login"); throw new Error("signed out"); }
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      });
  }

  function renderAlerts(L, age) {
    var box = $("alerts"); if (!box) return;
    clear(box);
    var list = [];
    if (alertCfg.frost != null && L.temp_c != null && L.temp_c <= alertCfg.frost)
      list.push(["cold", "snow", "Frost alert: " + fmt(t(L.temp_c), 1) + tUnit()]);
    if (alertCfg.heat != null && L.temp_c != null && L.temp_c >= alertCfg.heat)
      list.push(["hot", "flame", "Heat alert: " + fmt(t(L.temp_c), 1) + tUnit()]);
    if (alertCfg.gust != null && L.gust_ms != null && L.gust_ms >= alertCfg.gust)
      list.push(["wind", "wind", "High gusts: " + fmt(w(L.gust_ms), 1) + " " + wUnit()]);
    var N = state.latest && state.latest.node, quiet = "No new reading for " + ago(age) + ". ";
    if (isLite(L) && N && N.sensor_silent)
      list.push(["stale", "clock", quiet + "The Lite node is running, but its sensor isn't answering: check the sensor's wiring."]);
    else if (age > staleAfter(L)) list.push(["stale", "clock", quiet + (isLite(L) ? "Check the Lite node's battery and Wi-Fi." : "Check the station.")]);
    if (throttleNow(L.throttled)) list.push(["throttle", "chip", "The station is throttling (" + throttleText(L.throttled).replace("Now: ", "") + ")"]);
    list.forEach(function (a) {
      var div = document.createElement("div");
      div.className = "alert " + a[0];
      var tpl = document.querySelector("#hero-icon .cond-" + (a[1] === "flame" ? "hot" : a[1] === "snow" ? "snow" : "wind"));
      if (tpl && (a[1] === "snow" || a[1] === "flame" || a[1] === "wind")) {
        var ic = tpl.cloneNode(true); ic.setAttribute("class", "icon"); div.appendChild(ic);
      }
      var span = document.createElement("span");
      span.textContent = a[2];
      div.appendChild(span);
      box.appendChild(div);
    });
    box.hidden = list.length === 0;
  }

  // A Lite node has no anemometer and no Pi to report on. (Not the battery: on USB
  // power the node leaves its battery reading out.)
  var POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
  function compass(deg) { return POINTS[Math.round((((deg % 360) + 360) % 360) / 22.5) % 16]; }
  function isLite(L) { return !!L && L.cpu_temp_c == null && L.wind_ms == null && L.gust_ms == null; }
  // A Lite node sends every ~5 minutes, so allow two missed readings before "stale".
  function staleAfter(L) { return isLite(L) ? 900 : 600; }

  function renderLatest(data) {
    var st = $("status"), stText = $("status-text");
    if (!data.latest) { stText.textContent = "No readings yet"; return; }
    var L = data.latest, T = data.today || {}, age = data.age_seconds;
    state.latest = data;
    stText.textContent = "Updated " + (age < 90 ? age + " s" : ago(age)) + " ago";
    st.classList.toggle("bad", age > staleAfter(L));
    st.classList.toggle("live", age <= staleAfter(L));

    // hero
    var sky = updateSky(), night = sky === "night";
    var cond = L.temp_c != null && L.temp_c <= 0 ? "snow" :
      ((L.gust_ms || 0) >= 10.8 || (L.wind_ms || 0) >= 8) ? "wind" :
      L.temp_c != null && L.temp_c >= 30 ? "hot" : night ? "moon" : "sun";
    var hi = $("hero-icon"); if (hi) hi.dataset.cond = cond;
    setText("c-temp", fmt(t(L.temp_c), imp() ? 0 : 1));
    setText("c-temp-unit", tUnit());
    setText("c-desc", L.temp_c == null ? "Temperature sensor not reporting" : description(L));
    setText("c-feels", fmt(t(feelsLikeC(L.temp_c, L.humidity, L.wind_ms)), 0) + "°");
    setText("c-dew", fmt(t(dewPointC(L.temp_c, L.humidity)), 0) + "°");
    setText("c-hi", fmt(t(T.temp_max), 0) + "°");
    setText("c-lo", fmt(t(T.temp_min), 0) + "°");

    // wind
    var maxMs = Math.max(18, Math.ceil(((L.gust_ms || 0) * 1.2) / 5) * 5);
    semiGauge("g-wind", L.wind_ms == null ? null : L.wind_ms / maxMs,
      { marker: L.gust_ms == null ? null : L.gust_ms / maxMs, labels: ["0", fmt(w(maxMs), 0)] });
    setText("c-wind", fmt(w(L.wind_ms), 1));
    setText("c-wind-unit", " " + wUnit());
    setText("c-gust", fmt(w(L.gust_ms), 1) + " " + wUnit());
    setText("c-gustmax", fmt(w(T.gust_max), 1) + " " + wUnit());
    var dirRow = document.getElementById("c-dir-row");   // only with a wind vane
    if (dirRow) {
      dirRow.hidden = L.wind_dir_deg == null;
      if (L.wind_dir_deg != null) setText("c-dir", compass(L.wind_dir_deg) + " (" + Math.round(L.wind_dir_deg) + "°)");
    }
    setChip("c-beaufort", L.wind_ms == null ? "–" : beaufort(L.wind_ms));

    // humidity
    ring("g-hum", L.humidity == null ? null : L.humidity / 100);
    setText("c-hum", fmt(L.humidity, 0));
    setText("c-hum-range", fmt(T.hum_min, 0) + "–" + fmt(T.hum_max, 0) + "%");
    var h = L.humidity;
    setChip("c-hum-word", h == null ? "–" : h < 30 ? "Dry" : h < 60 ? "Comfortable" : h < 80 ? "Humid" : "Very humid",
      h == null ? "" : h < 30 || h >= 80 ? "warn" : "good");

    // barometer
    var hp = L.pressure_sl_hpa;
    semiGauge("g-pres", hp == null ? null : (hp - 960) / 100,
      { labels: [fmt(p(960), P[1] ? 1 : 0), fmt(p(1060), P[1] ? 1 : 0)] });
    setText("c-pres", fmt(p(hp), P[1]));
    setText("c-pres-unit", " " + P[2]);
    setChip("c-baro-word", baroWord(hp));
    var tr = data.pressure_trend_3h, trendEl = $("c-trend");
    if (trendEl) trendEl.dataset.dir = tr == null ? "" : tr > 1 ? "up" : tr < -1 ? "down" : "steady";
    setText("c-trend-text", tr == null ? "Trend not available yet" :
      (tr > 1 ? "Rising " : tr < -1 ? "Falling " : "Steady ") + (tr > 0 ? "+" : "") + fmt(p(tr), P[1] + 1) + " " + P[2] + " in 3 h");

    // air
    setText("c-gas", L.gas_ohms == null ? "–" : fmt(L.gas_ohms / 1000, 0));
    renderAir();

    // A Lite node has no anemometer and no Pi to report on: hide those cards and charts.
    var lite = isLite(L);
    document.querySelectorAll('[data-card="wind"], [data-chart="wind"], [data-chart="cpu"]').forEach(function (el) {
      el.classList.toggle("lite-hidden", lite);
    });

    // indoors: the indoor display's Rainbow HAT (BMP280), when it sends
    if ($("c-in-temp")) {
      var I = data.indoor;
      setText("c-in-temp", I && I.temp_c != null ? fmt(t(I.temp_c), 1) : "–");
      setText("c-in-unit", I && I.temp_c != null ? tUnit() : "");
      setText("c-in-pres", I && I.pressure_hpa != null ? fmt(p(I.pressure_hpa), P[1]) + " " + P[2] : "–");
      // indoors minus outdoors, so a big gap (a window open, the heating off) stands out
      var diff = I && I.temp_c != null && L.temp_c != null ? t(I.temp_c) - t(L.temp_c) : null;
      var r = diff == null ? null : Math.round(diff);
      setText("c-in-diff", r == null ? "–" : r === 0 ? "same as outside" :
        Math.abs(r) + "° " + (r > 0 ? "warmer" : "colder") + " than outside");
      setChip("c-in-age", I ? (I.age_seconds < 90 ? "Live" : Math.round(I.age_seconds / 60) + " min ago") : "No readings",
        I ? (I.age_seconds < 180 ? "good" : "") : "warn");
      setText("c-in-note", I ? "From the indoor display's Rainbow HAT (pressure at the display, not sea level)." :
        "Nothing in the last 15 minutes. A Rainbow HAT display sends these once a minute.");
    }

    // health: a Lite node reports its battery instead of a CPU temperature
    renderNode(lite ? data.node : null);
    if (lite) {
      // The node sends a percentage worked out for its battery type (Li-ion or AA lithium);
      // older firmware sent only volts, read as a single Li-ion cell.
      var bv = L.battery_v;
      if (bv == null) {   // on USB power: the node doesn't report its battery
        ring("g-cpu", null);
        setText("c-health-title", "Lite node battery");
        setText("c-cpu", "–"); setText("c-cpu-unit", "");
        setText("c-throttle", "On USB power: no battery reading");
        setChip("c-health-word", "USB", "");
        renderAlerts(L, age);
        return;
      }
      var pct = L.battery_pct != null ? L.battery_pct : Math.max(0, Math.min(100, (bv - 3.3) / 0.9 * 100)),
          lvl = pct < 15 ? "bad" : pct < 35 ? "warn" : "good";
      ring("g-cpu", pct / 100, lvl);
      setText("c-health-title", "Lite node battery");
      setText("c-cpu", fmt(pct, 0));
      setText("c-cpu-unit", "%");
      setText("c-throttle", fmt(bv, 2) + " V · " + (pct < 15 ? "Low: replace or charge soon" : pct >= 95 ? "Full" : "On battery"));
      setChip("c-health-word", pct < 15 ? "Low" : pct < 35 ? "Getting low" : "Good", lvl);
      renderAlerts(L, age);
      return;
    }
    var cpu = L.cpu_temp_c;
    ring("g-cpu", cpu == null ? null : (cpu - 30) / 55, cpu == null ? "" : cpu >= 75 ? "bad" : cpu >= 62 ? "warn" : "good");
    setText("c-cpu", fmt(cpu, 0));
    setText("c-throttle", throttleText(L.throttled));
    setChip("c-health-word", throttleNow(L.throttled) ? "Throttling" : cpu != null && cpu >= 75 ? "Hot" : "Healthy",
      throttleNow(L.throttled) ? "bad" : cpu != null && cpu >= 75 ? "warn" : "good");

    renderAlerts(L, age);
  }

  // The Lite node's signal, firmware and when it was last heard, under its battery.
  function renderNode(N) {
    var el = document.getElementById("c-node");
    if (!el) return;
    if (!N) { el.hidden = true; return; }
    var parts = [];
    if (N.rssi != null) parts.push("Wi-Fi " + N.rssi + " dBm" + (N.rssi < -80 ? " (weak)" : ""));
    if (N.firmware) parts.push("Firmware " + N.firmware + (N.update_pending ? " (update waiting)" : ""));
    if (N.seen_seconds != null) parts.push("heard " + (N.seen_seconds < 90 ? "just now" : ago(N.seen_seconds) + " ago"));
    el.textContent = parts.join(" · ");
    el.hidden = !parts.length;
  }

  function renderAir() {
    var L = state.latest && state.latest.latest, H = state.history;
    if (!L || !H || L.gas_ohms == null) { setChip("c-air-word", "–"); return; }
    var vals = H.gas_ohms.filter(function (v) { return v != null; });
    if (vals.length < 3) { setChip("c-air-word", "Learning"); return; }
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    var f = hi > lo ? clamp01((L.gas_ohms - lo) / (hi - lo)) : 0.5;
    var bar = $("c-air-bar");
    if (bar) { bar.style.left = (4 + f * 92).toFixed(1) + "%"; bar.parentNode.classList.add("ready"); }
    setChip("c-air-word", f > 0.66 ? "Better than usual" : f > 0.33 ? "Typical" : "Worse than usual",
      f > 0.66 ? "good" : f > 0.33 ? "" : "warn");
  }

  // ---- charts ----------------------------------------------------------------
  function cssVar(name, fallback) {
    return getComputedStyle(document.body).getPropertyValue(name).trim() || fallback;
  }
  function rgba(color, alpha) {
    var m = /^#([0-9a-f]{6})$/i.exec(color);
    if (!m) return color;
    var n = parseInt(m[1], 16);
    return "rgba(" + (n >> 16) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + alpha + ")";
  }
  function palette() {
    return { a: cssVar("--accent", "#2f6fde"), b: cssVar("--accent-2", "#f08a24"), c: cssVar("--accent-3", "#14a37f"),
      grid: cssVar("--line", "#ddd"), text: cssVar("--muted", "#666"), surface: cssVar("--surface-solid", "#fff"),
      textStrong: cssVar("--text", "#111") };
  }
  function tickLabel(v) {
    var d = new Date(v * 1000);
    if (state.range === "6h" || state.range === "24h")
      return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", hour12: hour12() });
    if (state.range === "1y") return d.toLocaleDateString([], { month: "short" });
    return d.toLocaleDateString([], { month: "short", day: "numeric" });
  }
  // Ticks on round local times (whole hours, midnights, month starts) for the range.
  function timeTicks(min, max) {
    var out = [], d = new Date(min * 1000), H = 3600;
    var step = { "6h": 1, "24h": 4, "7d": 24, "30d": 24 * 5 }[state.range];
    if (state.range === "1y") {
      d = new Date(d.getFullYear(), d.getMonth() + 1, 1);
      for (; d.getTime() / 1000 <= max; d = new Date(d.getFullYear(), d.getMonth() + 1, 1)) out.push(d.getTime() / 1000);
      return out;
    }
    if (!step) return out;
    if (step >= 24) {
      d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);
      var dayStep = step / 24;
      if (dayStep > 1) while ((d.getDate() - 1) % dayStep) d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1);
      for (; d.getTime() / 1000 <= max; d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + dayStep)) out.push(d.getTime() / 1000);
      return out;
    }
    d = new Date(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours() + 1);
    while (d.getHours() % step) d = new Date(d.getTime() + H * 1000);
    for (var ts = d.getTime() / 1000; ts <= max; ts += step * H) out.push(ts);
    return out;
  }
  function gradientFill(color) {
    return function (ctx) {
      var chart = ctx.chart, area = chart.chartArea;
      if (!area) return rgba(color, 0.15);
      var g = chart.ctx.createLinearGradient(0, area.top, 0, area.bottom);
      g.addColorStop(0, rgba(color, 0.32));
      g.addColorStop(1, rgba(color, 0.0));
      return g;
    };
  }
  function series(x, y, label, color, extra) {
    var pts = [];
    for (var i = 0; i < x.length; i++) pts.push({ x: x[i], y: y[i] == null ? null : y[i] });
    var style = B.chartStyle;
    var ds = { label: label, data: pts, borderColor: color, backgroundColor: color, pointRadius: 0,
      pointHoverRadius: 4, pointHoverBackgroundColor: color, borderWidth: 2.2, spanGaps: false,
      tension: style === "smooth" ? 0.35 : 0, cubicInterpolationMode: style === "smooth" ? "monotone" : "default",
      stepped: style === "stepped" ? "middle" : false, fill: false };
    if (B.chartFill === "1" && !(extra && extra.noFill)) { ds.fill = "start"; ds.backgroundColor = gradientFill(color); }
    for (var k in extra || {}) if (k !== "noFill") ds[k] = extra[k];
    return ds;
  }
  // scale: { minSpan, floor, ceil, zero }. minSpan keeps small changes from filling the
  // chart; floor/ceil stop that widening from going past a physical limit (0 %, 100 %).
  function drawChart(id, datasets, unit, xs, digits, scale) {
    var el = $(id); if (!el) return;
    var c = palette();
    scale = scale || {};
    var lo = Infinity, hi = -Infinity;
    datasets.forEach(function (d) {
      if (d.hideLegend) return;
      d.data.forEach(function (pt) { if (pt.y != null) { lo = Math.min(lo, pt.y); hi = Math.max(hi, pt.y); } });
    });
    var yScale = { ticks: { color: c.text, maxTicksLimit: 5,
        callback: function (v) { return fmt(v, digits == null ? 0 : Math.max(0, digits - 1)); } },
      title: { display: true, text: unit, color: c.text, font: { size: 11 } },
      grid: { color: c.grid }, border: { display: false }, grace: "5%" };
    if (scale.zero) yScale.beginAtZero = true;
    if (isFinite(lo) && scale.minSpan && hi - lo < scale.minSpan) {
      var mid = (hi + lo) / 2;
      yScale.suggestedMin = mid - scale.minSpan / 2;
      yScale.suggestedMax = mid + scale.minSpan / 2;
    }
    if (scale.floor != null && yScale.suggestedMin < scale.floor) {
      yScale.suggestedMax += scale.floor - yScale.suggestedMin; yScale.suggestedMin = scale.floor;
    }
    if (scale.ceil != null && yScale.suggestedMax > scale.ceil) {
      yScale.suggestedMin -= yScale.suggestedMax - scale.ceil; yScale.suggestedMax = scale.ceil;
    }

    var opts = {
      responsive: true, maintainAspectRatio: false, animation: { duration: 400 }, parsing: false, normalized: true,
      interaction: { mode: "index", intersect: false },
      layout: { padding: { top: 4 } },
      plugins: {
        legend: { display: datasets.filter(function (d) { return !d.hideLegend; }).length > 1, align: "end",
          labels: { color: c.text, boxWidth: 10, boxHeight: 10, usePointStyle: true, pointStyle: "circle",
            filter: function (item, data) { return !data.datasets[item.datasetIndex].hideLegend; } } },
        tooltip: { backgroundColor: c.surface, titleColor: c.textStrong, bodyColor: c.textStrong, borderColor: c.grid,
          borderWidth: 1, padding: 10, cornerRadius: 10, usePointStyle: true, boxPadding: 4,
          filter: function (item) { return !item.dataset.hideLegend; },
          callbacks: {
            title: function (items) {
              if (items.length && state.range === "1y")      // one point a day
                return new Date(items[0].parsed.x * 1000).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
              return items.length ? new Date(items[0].parsed.x * 1000).toLocaleString([], { hour12: hour12(),
                month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "";
            },
            label: function (item) { return " " + item.dataset.label + ": " + fmt(item.parsed.y, digits == null ? 1 : digits) + " " + unit; }
          } }
      },
      scales: {
        x: { type: "linear", min: xs.length ? xs[0] : undefined, max: xs.length ? xs[xs.length - 1] : undefined,
          afterBuildTicks: function (axis) {
            var nice = timeTicks(axis.min, axis.max);
            if (nice.length >= 2) axis.ticks = nice.map(function (v) { return { value: v }; });
          },
          ticks: { color: c.text, maxTicksLimit: 8, maxRotation: 0, autoSkip: true, callback: tickLabel },
          grid: { display: false }, border: { display: false } },
        y: yScale
      }
    };
    // A refresh updates the chart in place: no flicker, and an open tooltip survives.
    var old = state.charts[id];
    if (old && old.canvas === el) {
      old.data.datasets = datasets;
      old.options = opts;
      old.update("none");
      return;
    }
    if (old) old.destroy();
    state.charts[id] = new Chart(el, { type: "line", data: { datasets: datasets }, options: opts });
  }
  function stats(arr) {
    var lo = Infinity, hi = -Infinity, sum = 0, n = 0;
    arr.forEach(function (v) { if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); sum += v; n++; } });
    return n ? { lo: lo, hi: hi, avg: sum / n } : null;
  }

  function renderHistory(h) {
    state.history = h;
    var x = h.t, c = palette(), longRange = state.range === "7d" || state.range === "30d" || state.range === "1y";
    var temp = h.temp_c.map(t), dew = x.map(function (_, i) { return t(dewPointC(h.temp_c[i], h.humidity[i])); });
    var tempSets = [series(x, temp, "Temperature", c.a), series(x, dew, "Dew point", c.c, { borderDash: [5, 4], noFill: true, borderWidth: 1.6 })];
    if (longRange) {  // shade each bucket's low-high band
      tempSets.push(series(x, h.temp_min.map(t), "Low", rgba(c.a, 0), { noFill: true, hideLegend: true, borderWidth: 0 }));
      tempSets.push(series(x, h.temp_max.map(t), "High", rgba(c.a, 0), { noFill: true, hideLegend: true, borderWidth: 0,
        fill: "-1", backgroundColor: rgba(c.a, 0.12) }));
    }
    if ((h.indoor_temp_c || []).some(function (v) { return v != null; })) {   // the Rainbow HAT's
      tempSets.push(series(x, h.indoor_temp_c.map(t), "Indoors", c.b, { noFill: true, borderWidth: 1.6 }));
    }
    drawChart("ch-temp", tempSets, tUnit(), x, 1, { minSpan: imp() ? 10 : 5 });
    var s = stats(temp); setText("cs-temp", s ? "Low " + fmt(s.lo, 0) + "° · High " + fmt(s.hi, 0) + "°" : "");

    drawChart("ch-humidity", [series(x, h.humidity, "Humidity", c.a)], "%", x, 0, { minSpan: 20, floor: 0, ceil: 100 });
    s = stats(h.humidity); setText("cs-humidity", s ? fmt(s.lo, 0) + "–" + fmt(s.hi, 0) + "%" : "");

    var pres = h.pressure_sl_hpa.map(p);
    drawChart("ch-pressure", [series(x, pres, "Pressure", c.a, { noFill: true })], P[2], x, P[1] + 1, { minSpan: p(10) });
    s = stats(pres); setText("cs-pressure", s ? fmt(s.lo, P[1]) + "–" + fmt(s.hi, P[1]) + " " + P[2] : "");

    var gust = h.gust_ms.map(w);
    drawChart("ch-wind", [series(x, h.wind_ms.map(w), "Average", c.a),
      series(x, gust, "Gust", c.b, { noFill: true, borderWidth: 1.6 })], wUnit(), x, 1, { zero: true, minSpan: w(5) });
    s = stats(gust); setText("cs-wind", s ? "Peak gust " + fmt(s.hi, 1) + " " + wUnit() : "");

    var gas = h.gas_ohms.map(function (v) { return v == null ? null : v / 1000; });
    drawChart("ch-gas", [series(x, gas, "Gas", c.c)], "kΩ", x, 0, { minSpan: 10, floor: 0 });
    s = stats(gas); setText("cs-gas", s ? "Average " + fmt(s.avg, 0) + " kΩ" : "");

    drawChart("ch-cpu", [series(x, h.cpu_temp_c, "CPU", c.b)], "°C", x, 1, { minSpan: 10 });
    s = stats(h.cpu_temp_c); setText("cs-cpu", s ? "Max " + fmt(s.hi, 0) + " °C" : "");

    spark("sp-temp", temp, x, { minSpan: imp() ? 10 : 5, format: function (v) { return fmt(v, 0) + "°"; } });
    spark("sp-gas", gas, x, { minSpan: 10, floor: 0 });
    renderAir();
  }

  // ---- forecast ----------------------------------------------------------------
  var TYPE_TEXT = { snow: "snow", mix: "rain and snow", rain: "rain", ice: "freezing rain or sleet", storm: "thunderstorms" };
  function textType(s) {
    var x = (s || "").toLowerCase();
    var snow = /snow|flurr|blizzard/.test(x), rain = /rain|shower|drizzle/.test(x);
    if (/sleet|freezing|ice pellets|wintry mix/.test(x)) return "ice";
    if (/thunder|t-storm/.test(x)) return "storm";
    if (snow && rain) return "mix";
    if (snow) return "snow";
    if (rain) return "rain";
    return null;
  }
  function textIcon(s, day) {
    var k = textType(s); if (k) return k;
    var x = (s || "").toLowerCase();
    if (/fog|haze|smoke|mist/.test(x)) return "fog";
    if (/wind|breezy|blustery/.test(x) && x.indexOf("cloud") < 0) return "wind";
    if (/partly|mostly sunny|mostly clear/.test(x)) return "partly";
    if (/cloud|overcast/.test(x)) return "cloud";
    return day === false ? "moon" : "sun";
  }
  function wxIcon(name) {
    var src = document.querySelector("#wx-icons .wx-" + name) || document.querySelector("#wx-icons .wx-cloud");
    var el = src.cloneNode(true);
    el.setAttribute("class", "icon wx wx-" + name);
    return el;
  }
  function setIcon(el, name) { if (!el) return; clear(el); el.appendChild(wxIcon(name)); el.dataset.wx = name; }
  function nwsTemp(v, unit) { return v == null ? null : t(unit === "C" ? v : (v - 32) * 5 / 9); }
  function when(ts) {
    return ts ? new Date(ts * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit", hour12: hour12() }) : "";
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  function renderNwsAlerts(nws) {
    var box = $("nws-alerts"); if (!box) return;
    clear(box);
    var now = Date.now() / 1000;
    var list = (nws && nws.enabled && nws.alerts) || [];
    list = list.filter(function (a) { return !a.expires || a.expires > now; });
    list.forEach(function (a) {
      var d = el("details", "nws-alert sev-" + String(a.severity || "unknown").toLowerCase());
      var sum = el("summary");
      sum.appendChild(wxIcon("alert"));
      sum.appendChild(el("b", null, a.event));
      if (a.expires) sum.appendChild(el("span", "until", "until " + when(a.expires)));
      d.appendChild(sum);
      if (a.headline) d.appendChild(el("p", "hl", a.headline));
      if (a.description) d.appendChild(el("p", "body", a.description));
      if (a.instruction) { var p = el("p", "body"); p.appendChild(el("b", null, "What to do: ")); p.appendChild(document.createTextNode(a.instruction)); d.appendChild(p); }
      d.appendChild(el("p", "muted small", [a.area, a.sender].filter(Boolean).join(" · ")));
      box.appendChild(d);
    });
    box.hidden = list.length === 0;
  }

  function renderForecast(f) {
    state.forecast = f;
    var local = f.local, nws = f.nws || {}, now = f.now || Date.now() / 1000;
    var nwsOk = nws.enabled && nws.periods && nws.periods.length && nws.updated && now - nws.updated < 6 * 3600;
    renderNwsAlerts(nws);

    var baro = "Barometer forecast needs about 3 hours of readings.";
    if (local) {
      baro = "Barometer: " + local.text + (local.trend_known ? " · pressure " + local.trend : " · trend not known yet");
      if (local.precip > 0 && local.type) baro += " · would fall as " + TYPE_TEXT[local.type];
    }
    setText("f-baro-text", baro);

    var periods = $("f-periods"), popBox = $("f-pop-box");
    if (periods) clear(periods);
    if (nwsOk) {
      var p0 = nws.periods[0];
      setIcon($("f-icon"), textIcon(p0.short, p0.day));
      setText("f-head", p0.name + ": " + p0.short);
      setText("f-sub", p0.detail || "");
      var hours = (nws.hourly || []).filter(function (h) { return h.t >= now - 3600 && h.t <= now + 12 * 3600; });
      var pop = null, wet = [];
      hours.forEach(function (h) {
        if (h.pop != null) pop = pop == null ? h.pop : Math.max(pop, h.pop);
        if ((h.pop || 0) >= 30) wet.push(h.short);
      });
      var kind = textType(wet.join(" ")) || textType(p0.short);
      if (popBox) {
        popBox.hidden = pop == null;
        setText("f-pop", pop == null ? "–" : Math.round(pop) + "%");
        setText("f-pop-what", kind ? TYPE_TEXT[kind] : "precip.");
      }
      var stale = nws.error ? " · offline" : "";
      setChip("f-source", "NWS" + (nws.location ? " · " + nws.location : "") + stale, nws.error ? "warn" : "");
      nws.periods.slice(1, 9).forEach(function (p) {
        var tile = el("div", "fc-tile" + (p.day ? "" : " night"));
        // "Saturday Night" -> "Sat night" so the name fits a narrow tile.
        tile.appendChild(el("span", "fc-name", p.name.replace("This ", "").replace(" Night", " night")
          .replace(/\b(Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day\b/, function (m, d) { return d.slice(0, 3); })));
        tile.appendChild(wxIcon(textIcon(p.short, p.day)));
        tile.appendChild(el("span", "fc-temp", fmt(nwsTemp(p.temp, p.unit), 0) + "°"));
        tile.appendChild(el("span", "fc-tpop", p.pop ? Math.round(p.pop) + "%" : ""));
        tile.title = p.name + ": " + p.short;
        periods.appendChild(tile);
      });
    } else {
      if (popBox) popBox.hidden = true;
      if (local) {
        setIcon($("f-icon"), local.icon);
        setText("f-head", local.text);
        setText("f-sub", local.chance + " in the next 12 hours, judging by the barometer alone.");
      } else {
        setIcon($("f-icon"), "cloud");
        setText("f-head", "Not enough data yet");
        setText("f-sub", "");
      }
      setChip("f-source", nws.enabled ? (nws.error ? "NWS unavailable" : "NWS loading…") : "Barometer only", nws.error ? "warn" : "");
      if (periods && !nws.enabled) {
        periods.appendChild(el("p", "muted small", "For the National Weather Service forecast and warnings, set the station's location under Settings > Location."));
      } else if (periods && nws.error) {
        periods.appendChild(el("p", "muted small", nws.error));
      }
    }
    drawOutlook(nwsOk ? nws.hourly || [] : null);
  }

  function drawOutlook(hours) {
    var id = "ch-outlook", canvas = $(id);
    if (!canvas) return;
    if (state.charts[id]) { state.charts[id].destroy(); delete state.charts[id]; }
    var card = canvas.closest('[data-chart="outlook"]');      // nothing to draw: no empty card
    if (card) card.classList.toggle("lite-hidden", !hours || !hours.length);
    if (!hours || !hours.length) return;
    var c = palette();
    var labels = hours.map(function (h) {
      return new Date(h.t * 1000).toLocaleString([], { weekday: "short", hour: "numeric", hour12: hour12() });
    });
    var temps = hours.map(function (h) { return nwsTemp(h.temp, h.unit); });
    var pops = hours.map(function (h) { return h.pop == null ? 0 : h.pop; });
    var peak = 0; pops.forEach(function (v, i) { if (v > pops[peak]) peak = i; });
    setText("cs-outlook", pops[peak] > 0 ? "Peak " + pops[peak] + "% " + labels[peak] : "No precipitation expected");
    state.charts[id] = new Chart(canvas, {
      data: { labels: labels, datasets: [
        { type: "line", label: "Temperature", data: temps, borderColor: c.a, backgroundColor: c.a, yAxisID: "y",
          pointRadius: 0, borderWidth: 2.2, tension: 0.35, cubicInterpolationMode: "monotone", order: 1 },
        { type: "bar", label: "Chance of precipitation", data: pops, yAxisID: "y1", order: 2,
          backgroundColor: rgba(c.c, 0.45), borderRadius: 3, barPercentage: 1, categoryPercentage: 0.85 }
      ] },
      options: {
        responsive: true, maintainAspectRatio: false, animation: { duration: 400 },
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: true, align: "end", labels: { color: c.text, boxWidth: 10, boxHeight: 10, usePointStyle: true, pointStyle: "circle" } },
          tooltip: { backgroundColor: c.surface, titleColor: c.textStrong, bodyColor: c.textStrong, borderColor: c.grid, borderWidth: 1, padding: 10, cornerRadius: 10,
            callbacks: {
              label: function (item) {
                return item.dataset.yAxisID === "y1" ? " " + item.parsed.y + "% chance · " + hours[item.dataIndex].short
                  : " " + fmt(item.parsed.y, 0) + " " + tUnit();
              } } }
        },
        scales: {
          x: { ticks: { color: c.text, maxTicksLimit: 8, maxRotation: 0, autoSkip: true }, grid: { display: false }, border: { display: false } },
          y: { position: "left", ticks: { color: c.text, maxTicksLimit: 5, callback: function (v) { return fmt(v, 0) + "°"; } }, grid: { color: c.grid }, border: { display: false }, grace: "10%" },
          y1: { position: "right", min: 0, max: 100, ticks: { color: c.text, maxTicksLimit: 5, callback: function (v) { return v + "%"; } }, grid: { display: false }, border: { display: false } }
        }
      }
    });
  }
  function refreshForecast() {
    if (!$("f-head") && !$("ch-outlook") && !$("nws-alerts")) return;
    getJSON("/api/forecast").then(renderForecast).catch(function () { setChip("f-source", "Forecast unavailable", "warn"); });
  }

  // ---- refresh loop ------------------------------------------------------------
  function refresh() {
    getJSON("/api/latest").then(renderLatest).catch(function (e) {
      var st = $("status");
      setText("status-text", "Can't reach the station (" + e.message + ")");
      st.classList.add("bad"); st.classList.remove("live");
    });
    var asked = state.range;
    getJSON("/api/history?range=" + encodeURIComponent(asked)).then(function (h) {
      if (asked === state.range) renderHistory(h);   // a slow reply for a range you've left
    }).catch(function () {});
    $("export").setAttribute("href", "/api/export.csv?range=" + encodeURIComponent(state.range));
  }
  function redrawAll() {
    if (state.latest) renderLatest(state.latest);
    if (state.history) renderHistory(state.history);
    if (state.forecast) renderForecast(state.forecast);
  }
  function markButtons(groupId, attr, value) {
    var btns = document.querySelectorAll("#" + groupId + " button");
    for (var i = 0; i < btns.length; i++) {
      var on = btns[i].dataset[attr] === value;
      btns[i].classList.toggle("on", on);
      btns[i].setAttribute("aria-pressed", on ? "true" : "false");
    }
  }

  $("ranges").addEventListener("click", function (e) {
    var btn = e.target.closest("button"); if (!btn) return;
    state.range = btn.dataset.range;
    markButtons("ranges", "range", state.range);
    refresh();
  });
  $("units").addEventListener("click", function (e) {
    var btn = e.target.closest("button"); if (!btn) return;
    state.units = btn.dataset.units;
    try { window.localStorage.setItem("weather-units", state.units); } catch (err) { /* ignore */ }
    markButtons("units", "units", state.units);
    redrawAll();
  });
  if (window.matchMedia) {
    var mq = window.matchMedia("(prefers-color-scheme: dark)");
    var onScheme = function () { redrawAll(); };
    if (mq.addEventListener) mq.addEventListener("change", onScheme); else if (mq.addListener) mq.addListener(onScheme);
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { refresh(); refreshForecast(); } });

  updateSky();
  markButtons("units", "units", state.units);
  markButtons("ranges", "range", state.range);
  refresh();
  refreshForecast();
  setInterval(function () { if (!document.hidden) refresh(); }, refreshMs);
  setInterval(function () { if (!document.hidden) refreshForecast(); }, 5 * 60 * 1000);
})();
