// Display settings: Enter in the town box looks it up instead of saving the page.
"use strict";
document.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.name === "q") {
    const btn = document.getElementById("lookup-btn");
    if (btn) { e.preventDefault(); btn.click(); }
  }
});
