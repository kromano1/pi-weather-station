/* Customize page: live preview of colours and the up/down ordering lists. */
(function () {
  "use strict";
  var form = document.getElementById("customize");
  if (!form) return;

  // Live preview: apply the choice to the page right away (saved on submit).
  var preview = {
    theme: function (v) { document.documentElement.dataset.theme = v; },
    accent: function (v) { document.body.dataset.accent = v; },
    background: function (v) { document.body.dataset.bg = v; },
    density: function (v) { document.body.dataset.density = v; }
  };
  form.addEventListener("change", function (e) {
    var el = e.target;
    if (el.type === "radio" && preview[el.name]) preview[el.name](el.value);
  });
  var h = new Date().getHours();
  document.body.dataset.sky = h >= 5 && h < 8 ? "dawn" : h >= 8 && h < 17 ? "day" : h >= 17 && h < 20 ? "dusk" : "night";

  // Ordering: move items with the arrow buttons and keep the hidden input in step.
  function sync(list) {
    var items = list.querySelectorAll("li");
    var ids = [];
    for (var i = 0; i < items.length; i++) {
      ids.push(items[i].dataset.id);
      items[i].querySelector('[data-move="up"]').disabled = i === 0;
      items[i].querySelector('[data-move="down"]').disabled = i === items.length - 1;
    }
    form.querySelector('input[name="' + list.dataset.kind + '_order"]').value = ids.join(",");
  }
  var lists = form.querySelectorAll(".sortable");
  for (var i = 0; i < lists.length; i++) {
    sync(lists[i]);
    lists[i].addEventListener("click", function (e) {
      var btn = e.target.closest("button[data-move]");
      if (!btn) return;
      var li = btn.closest("li"), list = li.parentNode;
      if (btn.dataset.move === "up" && li.previousElementSibling) list.insertBefore(li, li.previousElementSibling);
      else if (btn.dataset.move === "down" && li.nextElementSibling) list.insertBefore(li.nextElementSibling, li);
      li.classList.add("moved");
      setTimeout(function () { li.classList.remove("moved"); }, 400);
      sync(list);
      btn.focus();
    });
  }
})();
