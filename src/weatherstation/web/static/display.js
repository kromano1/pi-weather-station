// Display settings.
"use strict";
// Keep the Status card current: the display reconnects and switches sources on its own.
(function () {
  const card = document.getElementById("status");
  if (!card || !card.dataset.url) return;
  async function refresh() {
    if (document.hidden) return;
    try {
      const r = await fetch(card.dataset.url, { credentials: "same-origin", cache: "no-store" });
      if (r.redirected || !r.ok) { clearInterval(timer); return; }   // signed out: stop
      card.innerHTML = await r.text();   // server-rendered and escaped
    } catch (e) { /* offline for a moment: try again next time */ }
  }
  const timer = setInterval(refresh, 10000);
})();
