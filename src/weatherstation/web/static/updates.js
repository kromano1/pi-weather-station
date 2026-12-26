// Updates page: keeps the results and logs current. The web page itself restarts during a
// software update, so a failed request only means "try again".
"use strict";
document.querySelectorAll(".live").forEach((box) => {
  let last = null;
  const log = () => box.querySelector(".update-log");
  const busy = () => !!box.querySelector('[data-busy="1"]');
  const toEnd = () => { const l = log(); if (l) l.scrollTop = l.scrollHeight; };
  toEnd();
  async function refresh() {
    let next = busy() ? 3000 : 10000;
    const picked = getSelection();                 // don't replace a log that's being copied
    const copying = picked && !picked.isCollapsed && box.contains(picked.anchorNode);
    if (!document.hidden && !copying) {
      try {
        const r = await fetch(box.dataset.url, { credentials: "same-origin", cache: "no-store" });
        if (r.redirected) { location.reload(); return; }        // signed out
        if (r.ok) {
          const html = await r.text();          // server-rendered and escaped
          if (html !== last) {
            const was = busy(), old = log();
            const top = old ? old.scrollTop : 0;
            const atEnd = !old || old.scrollHeight - old.scrollTop - old.clientHeight < 30;
            box.innerHTML = html;
            if (was !== busy()) { location.reload(); return; }  // started or finished: new version, buttons
            if (atEnd) toEnd(); else if (log()) log().scrollTop = top;
          }
          last = html;
        }
      } catch (e) { next = 3000; }              // restarting, or offline for a moment
    }
    setTimeout(refresh, next);
  }
  setTimeout(refresh, 1500);
});
