/* Sortable tables of the campaign pages (no framework). */
(function () {
  "use strict";
  document.documentElement.classList.add("js");
  document.querySelectorAll("table#results-table").forEach(function (t) {
    t.querySelectorAll("th[data-key] button").forEach(function (b, i) {
      b.addEventListener("click", function () {
        var th = b.parentNode, asc = th.getAttribute("aria-sort") !== "ascending";
        t.querySelectorAll("th").forEach(function (o) { o.removeAttribute("aria-sort"); });
        th.setAttribute("aria-sort", asc ? "ascending" : "descending");
        var tb = t.tBodies[0], rows = Array.prototype.slice.call(tb.rows), num = th.classList.contains("num");
        rows.sort(function (a, c) {
          var x = a.cells[i].textContent.trim(), y = c.cells[i].textContent.trim();
          if (num) { x = x === "" ? Infinity : parseFloat(x.replace(/,/g, "")); y = y === "" ? Infinity : parseFloat(y.replace(/,/g, "")); }
          return (x < y ? -1 : x > y ? 1 : 0) * (asc ? 1 : -1);
        });
        rows.forEach(function (r) { tb.appendChild(r); });
      });
    });
  });
})();
