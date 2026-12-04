/* Weather dashboard. A local file so the page can keep a strict CSP:
   text is always set with textContent, and SVG/charts are built with DOM APIs. */
(function () {
  "use strict";

  var B = document.body.dataset;
  var SVGNS = "http://www.w3.org/2000/svg";
  var state = { range: B.range || "24h", units: B.units || "imperial", charts: {}, latest: null, history: null };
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
  // Sparkline from an array (nulls are skipped).
  function spark(id, values) {
    var svg = $(id); if (!svg) return;
    clear(svg);
    var pts = [], lo = Infinity, hi = -Infinity, n = values.length;
    for (var i = 0; i < n; i++) if (values[i] != null) { lo = Math.min(lo, values[i]); hi = Math.max(hi, values[i]); }
    if (!isFinite(lo) || n < 2) return;
    var vb = svg.viewBox.baseVal, W = vb.width, H = vb.height, pad = 3, span = hi - lo || 1;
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
    if (age > 600) list.push(["stale", "clock", "No new reading for " + Math.round(age / 60) + " minutes. Check the station."]);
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

  function renderLatest(data) {
    var st = $("status"), stText = $("status-text");
    if (!data.latest) { stText.textContent = "No readings yet"; return; }
    var L = data.latest, T = data.today || {}, age = data.age_seconds;
    state.latest = data;
    stText.textContent = "Updated " + (age < 90 ? age + " s" : Math.round(age / 60) + " min") + " ago";
    st.classList.toggle("bad", age > 600);
    st.classList.toggle("live", age <= 600);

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

    // health
    var cpu = L.cpu_temp_c;
    ring("g-cpu", cpu == null ? null : (cpu - 30) / 55, cpu == null ? "" : cpu >= 75 ? "bad" : cpu >= 62 ? "warn" : "good");
    setText("c-cpu", fmt(cpu, 0));
    setText("c-throttle", throttleText(L.throttled));
    setChip("c-health-word", throttleNow(L.throttled) ? "Throttling" : cpu != null && cpu >= 75 ? "Hot" : "Healthy",
      throttleNow(L.throttled) ? "bad" : cpu != null && cpu >= 75 ? "warn" : "good");

    renderAlerts(L, age);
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
    if (B.chartFill === "1" && !(extra && extra.noFill)) { ds.fill = "origin"; ds.backgroundColor = gradientFill(color); }
    for (var k in extra || {}) if (k !== "noFill") ds[k] = extra[k];
    return ds;
  }
  function drawChart(id, datasets, unit, xs, digits) {
    var el = $(id); if (!el) return;
    var c = palette();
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
              return items.length ? new Date(items[0].parsed.x * 1000).toLocaleString([], { hour12: hour12(),
                month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "";
            },
            label: function (item) { return " " + item.dataset.label + ": " + fmt(item.parsed.y, digits == null ? 1 : digits) + " " + unit; }
          } }
      },
      scales: {
        x: { type: "linear", min: xs.length ? xs[0] : undefined, max: xs.length ? xs[xs.length - 1] : undefined,
          ticks: { color: c.text, maxTicksLimit: 7, maxRotation: 0, callback: tickLabel },
          grid: { display: false }, border: { display: false } },
        y: { ticks: { color: c.text, maxTicksLimit: 5, callback: function (v) { return fmt(v, digits == null ? 0 : Math.max(0, digits - 1)); } },
          grid: { color: c.grid }, border: { display: false }, grace: "5%" }
      }
    };
    if (state.charts[id]) state.charts[id].destroy();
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
    drawChart("ch-temp", tempSets, tUnit(), x, 1);
    var s = stats(temp); setText("cs-temp", s ? "Low " + fmt(s.lo, 0) + "° · High " + fmt(s.hi, 0) + "°" : "");

    drawChart("ch-humidity", [series(x, h.humidity, "Humidity", c.a)], "%", x, 0);
    s = stats(h.humidity); setText("cs-humidity", s ? fmt(s.lo, 0) + "–" + fmt(s.hi, 0) + "%" : "");

    var pres = h.pressure_sl_hpa.map(p);
    drawChart("ch-pressure", [series(x, pres, "Pressure", c.a, { noFill: true })], P[2], x, P[1] + 1);
    s = stats(pres); setText("cs-pressure", s ? fmt(s.lo, P[1]) + "–" + fmt(s.hi, P[1]) + " " + P[2] : "");

    var gust = h.gust_ms.map(w);
    drawChart("ch-wind", [series(x, h.wind_ms.map(w), "Average", c.a),
      series(x, gust, "Gust", c.b, { noFill: true, borderWidth: 1.6 })], wUnit(), x, 1);
    s = stats(gust); setText("cs-wind", s ? "Peak gust " + fmt(s.hi, 1) + " " + wUnit() : "");

    var gas = h.gas_ohms.map(function (v) { return v == null ? null : v / 1000; });
    drawChart("ch-gas", [series(x, gas, "Gas", c.c)], "kΩ", x, 0);
    s = stats(gas); setText("cs-gas", s ? "Average " + fmt(s.avg, 0) + " kΩ" : "");

    drawChart("ch-cpu", [series(x, h.cpu_temp_c, "CPU", c.b)], "°C", x, 1);
    s = stats(h.cpu_temp_c); setText("cs-cpu", s ? "Max " + fmt(s.hi, 0) + " °C" : "");

    spark("sp-temp", temp);
    spark("sp-gas", gas);
    renderAir();
  }

  // ---- refresh loop ------------------------------------------------------------
  function refresh() {
    getJSON("/api/latest").then(renderLatest).catch(function (e) {
      var st = $("status");
      setText("status-text", "Can't reach the station (" + e.message + ")");
      st.classList.add("bad"); st.classList.remove("live");
    });
    getJSON("/api/history?range=" + encodeURIComponent(state.range)).then(renderHistory).catch(function () {});
    $("export").setAttribute("href", "/api/export.csv?range=" + encodeURIComponent(state.range));
  }
  function redrawAll() {
    if (state.latest) renderLatest(state.latest);
    if (state.history) renderHistory(state.history);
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
  document.addEventListener("visibilitychange", function () { if (!document.hidden) refresh(); });

  updateSky();
  markButtons("units", "units", state.units);
  markButtons("ranges", "range", state.range);
  refresh();
  setInterval(function () { if (!document.hidden) refresh(); }, refreshMs);
})();
