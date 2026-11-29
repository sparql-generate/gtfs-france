/* Sortable tables of the GTFS France site, without a framework. Every table with the class
   "sortable" gets a button in each column header; a click or Enter sorts by that column,
   a second click reverses the order, and aria-sort tells the order to assistive technology.
   A cell may carry its sort key in data-v; a header with the class "num" sorts numbers. */
window.GTFSTable = (function () {
  "use strict";
  document.documentElement.classList.add("js");
  function key(td, num) {
    if (!td) return null;
    var v = td.getAttribute("data-v");
    if (v === null) v = td.textContent.trim();
    if (num) {
      if (v === "" || v === "–" || v === "n/a") return null;
      var f = parseFloat(String(v).replace(/[, \s×]/g, ""));
      return isNaN(f) ? null : f;
    }
    return String(v).toLowerCase();
  }
  function sortBy(table, th, dir) {
    var idx = Array.prototype.indexOf.call(th.parentNode.cells, th);
    var num = th.classList.contains("num");
    var tb = table.tBodies[0];
    var rows = Array.prototype.slice.call(tb.rows);
    rows.forEach(function (r, i) { r._i = i; });
    rows.sort(function (a, b) {
      var x = key(a.cells[idx], num), y = key(b.cells[idx], num);
      if (x === null && y === null) return a._i - b._i;
      if (x === null) return 1;
      if (y === null) return -1;
      return (x < y ? -1 : x > y ? 1 : a._i - b._i) * dir;
    });
    rows.forEach(function (r) { tb.appendChild(r); });
    Array.prototype.forEach.call(th.parentNode.cells, function (o) { o.removeAttribute("aria-sort"); });
    th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending");
  }
  function init(table) {
    if (table._sortable || !table.tHead) return;
    table._sortable = true;
    Array.prototype.forEach.call(table.tHead.rows[0].cells, function (th) {
      var b = th.querySelector("button");
      if (!b) {
        b = document.createElement("button");
        b.type = "button";
        while (th.firstChild) b.appendChild(th.firstChild);
        th.appendChild(b);
      }
      b.addEventListener("click", function () {
        sortBy(table, th, th.getAttribute("aria-sort") === "ascending" ? -1 : 1);
      });
    });
  }
  function resort(table) {
    var th = table.tHead && table.tHead.querySelector("th[aria-sort]");
    if (th) sortBy(table, th, th.getAttribute("aria-sort") === "ascending" ? 1 : -1);
  }
  function all() { document.querySelectorAll("table.sortable").forEach(init); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", all); else all();
  return { init: init, resort: resort };
})();
