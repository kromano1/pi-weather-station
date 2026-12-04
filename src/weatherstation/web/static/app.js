/* Weather dashboard. Loaded as a local file so the page can use a strict CSP. */
(function () {
  "use strict";

  var state = { range: "24h", units: document.body.dataset.units || "imperial", charts: {} };
  try {
    var saved = window.localStorage.getItem("weather-units");
    if (saved === "imperial" || saved === "metric") state.units = saved;
  } catch (e) { /* storage unavailable */ }

  // ---- conversions ---------------------------------------------------------
  function imp() { return state.units === "imperial"; }
  function t(c) { return c == null ? null : imp() ? c * 9 / 5 + 32 : c; }
  function w(ms) { return ms == null ? null : imp() ? ms * 2.23694 : ms; }
  function tUnit() { return imp() ? "°F" : "°C"; }
  function wUnit() { return imp() ? "mph" : "m/s"; }
  function fmt(v, d) {
    if (v == null || !isFinite(v)) return "–";
    var out = Number(v).toFixed(d);
    return /^-0(\.0+)?$/.test(out) ? out.slice(1) : out;  // no "-0"
  }

  function dewPointC(tc, rh) {
    if (tc == null || rh == null || rh <= 0) return null;
    var a = 17.62, b = 243.12, g = Math.log(rh / 100) + (a * tc) / (b + tc);
    return (b * g) / (a - g);
  }

  function beaufort(ms) {
    var limits = [0.5, 1.6, 3.4, 5.5, 8, 10.8, 13.9, 17.2, 20.8, 24.5, 28.5, 32.7];
    var names = ["Calm", "Light air", "Light breeze", "Gentle breeze", "Moderate breeze",
      "Fresh breeze", "Strong breeze", "Near gale", "Gale", "Strong gale", "Storm",
      "Violent storm", "Hurricane force"];
    for (var i = 0; i < limits.length; i++) if (ms < limits[i]) return names[i];
    return names[names.length - 1];
  }

  function throttleText(flags) {
    if (flags == null) return "throttle status unknown";
    if (flags === 0) return "no throttling";
    var now = [];
    if (flags & 0x1) now.push("under-voltage");
    if (flags & 0x2) now.push("freq capped");
    if (flags & 0x4) now.push("throttled");
    if (flags & 0x8) now.push("temp limit");
    if (now.length) return "NOW: " + now.join(", ");
    return "throttled earlier since boot";
  }

  function setText(id, text) {
    var el = document.getElementById(id);
    if (el) el.textContent = text;  // textContent: never interpreted as HTML
  }

  // ---- data ----------------------------------------------------------------
  function getJSON(url) {
    return fetch(url, { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) {
        if (r.status === 401) { window.location.assign("/login"); throw new Error("signed out"); }
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      });
  }

  function renderLatest(data) {
    var s = document.getElementById("status");
    if (!data.latest) { s.textContent = "No readings yet"; return; }
    var L = data.latest, T = data.today || {};
    var age = data.age_seconds;
    s.textContent = "Updated " + (age < 90 ? age + " s" : Math.round(age / 60) + " min") + " ago";
    s.classList.toggle("bad", age > 300);

    setText("c-temp", fmt(t(L.temp_c), 1) + tUnit());
    setText("c-temp-sub", "Today " + fmt(t(T.temp_min), 0) + " / " + fmt(t(T.temp_max), 0) + tUnit() +
      " · dew point " + fmt(t(dewPointC(L.temp_c, L.humidity)), 0) + tUnit());
    setText("c-hum", fmt(L.humidity, 0) + "%");
    setText("c-hum-sub", "Today " + fmt(T.hum_min, 0) + "–" + fmt(T.hum_max, 0) + "%");
    setText("c-pres", fmt(L.pressure_sl_hpa, 1) + " hPa");
    var tr = data.pressure_trend_3h;
    setText("c-pres-sub", tr == null ? "trend unavailable" :
      (tr > 1 ? "Rising " : tr < -1 ? "Falling " : "Steady ") + (tr > 0 ? "+" : "") + fmt(tr, 1) + " hPa / 3 h");
    setText("c-wind", fmt(w(L.wind_ms), 1) + " " + wUnit());
    setText("c-wind-sub", beaufort(L.wind_ms || 0) + " · gust " + fmt(w(L.gust_ms), 1) +
      " · today max " + fmt(w(T.gust_max), 1));
    setText("c-gas", L.gas_ohms == null ? "–" : fmt(L.gas_ohms / 1000, 0) + " kΩ");
    setText("c-gas-sub", "Relative indicator; compare over time");
    setText("c-cpu", fmt(L.cpu_temp_c, 0) + "°C CPU");
    setText("c-cpu-sub", throttleText(L.throttled));
  }

  // ---- charts --------------------------------------------------------------
  var css = getComputedStyle(document.documentElement);
  var colors = { a: "#1f6fb2", b: "#d9822b", c: "#2e9e5b", grid: css.getPropertyValue("--line").trim() || "#ddd",
                 text: css.getPropertyValue("--muted").trim() || "#666" };

  function tickLabel(v) {
    var d = new Date(v * 1000);
    if (state.range === "6h" || state.range === "24h")
      return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    return d.toLocaleDateString([], { month: "short", day: "numeric" });
  }

  function series(x, y, label, color, extra) {
    var pts = [];
    for (var i = 0; i < x.length; i++) pts.push({ x: x[i], y: y[i] == null ? null : y[i] });
    var ds = { label: label, data: pts, borderColor: color, backgroundColor: color,
               pointRadius: 0, borderWidth: 2, tension: 0.25, spanGaps: false };
    for (var k in extra || {}) ds[k] = extra[k];
    return ds;
  }

  function drawChart(id, datasets, unit, xs) {
    var opts = {
      responsive: true, maintainAspectRatio: false, animation: false, parsing: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: datasets.length > 1, labels: { color: colors.text, boxWidth: 18, boxHeight: 3 } },
        tooltip: { callbacks: {
          title: function (items) { return items.length ? new Date(items[0].parsed.x * 1000).toLocaleString() : ""; },
          label: function (item) { return item.dataset.label + ": " + fmt(item.parsed.y, 1) + " " + unit; }
        } }
      },
      scales: {
        x: { type: "linear", min: xs.length ? xs[0] : undefined, max: xs.length ? xs[xs.length - 1] : undefined,
             ticks: { color: colors.text, maxTicksLimit: 8, callback: tickLabel },
             grid: { color: colors.grid } },
        y: { ticks: { color: colors.text }, grid: { color: colors.grid } }
      }
    };
    if (state.charts[id]) state.charts[id].destroy();
    state.charts[id] = new Chart(document.getElementById(id), { type: "line", data: { datasets: datasets }, options: opts });
  }

  function renderHistory(h) {
    var x = h.t;
    var map = function (arr, f) { return arr.map(f); };
    var dew = x.map(function (_, i) { return t(dewPointC(h.temp_c[i], h.humidity[i])); });
    drawChart("ch-temp", [
      series(x, map(h.temp_c, t), "Temperature", colors.a),
      series(x, dew, "Dew point", colors.c, { borderDash: [5, 4] })
    ], tUnit(), x);
    drawChart("ch-hum", [series(x, h.humidity, "Humidity", colors.a)], "%", x);
    drawChart("ch-pres", [series(x, h.pressure_sl_hpa, "Pressure", colors.a)], "hPa", x);
    drawChart("ch-wind", [
      series(x, map(h.wind_ms, w), "Average", colors.a),
      series(x, map(h.gust_ms, w), "Gust", colors.b)
    ], wUnit(), x);
    drawChart("ch-gas", [series(x, map(h.gas_ohms, function (v) { return v == null ? null : v / 1000; }), "Gas", colors.c)], "kΩ", x);
    drawChart("ch-cpu", [series(x, h.cpu_temp_c, "CPU", colors.b)], "°C", x);
  }

  function refresh() {
    getJSON("/api/latest").then(renderLatest).catch(function (e) {
      var s = document.getElementById("status");
      s.textContent = "Can't reach the station (" + e.message + ")";
      s.classList.add("bad");
    });
    getJSON("/api/history?range=" + encodeURIComponent(state.range)).then(renderHistory).catch(function () {});
    document.getElementById("export").setAttribute("href", "/api/export.csv?range=" + encodeURIComponent(state.range));
  }

  function markButtons(groupId, attr, value) {
    var btns = document.querySelectorAll("#" + groupId + " button");
    for (var i = 0; i < btns.length; i++) btns[i].classList.toggle("on", btns[i].dataset[attr] === value);
  }

  document.getElementById("ranges").addEventListener("click", function (e) {
    var r = e.target.dataset && e.target.dataset.range;
    if (!r) return;
    state.range = r;
    markButtons("ranges", "range", r);
    refresh();
  });
  document.getElementById("units").addEventListener("click", function (e) {
    var u = e.target.dataset && e.target.dataset.units;
    if (!u) return;
    state.units = u;
    try { window.localStorage.setItem("weather-units", u); } catch (err) { /* ignore */ }
    markButtons("units", "units", u);
    refresh();
  });

  markButtons("units", "units", state.units);
  refresh();
  setInterval(refresh, 60000);
})();
