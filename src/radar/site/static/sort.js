(function () {
  "use strict";
  function val(td) {
    var v = td.getAttribute("data-value");
    if (v === null || v === "") return null;
    var n = parseFloat(v);
    return isNaN(n) ? null : n;
  }
  function sortBy(table, col, dir) {
    var body = table.tBodies[0];
    var rows = Array.prototype.slice.call(body.rows);
    rows.forEach(function (r, i) { r._i = i; });
    rows.sort(function (a, b) {
      var ia = a.classList.contains("inactive"), ib = b.classList.contains("inactive");
      if (ia !== ib) return ia ? 1 : -1;
      var x = val(a.cells[col]), y = val(b.cells[col]);
      if (x === null || y === null) {
        if (x === y) return a._i - b._i;
        return x === null ? 1 : -1;
      }
      return x === y ? a._i - b._i : (x - y) * dir;
    });
    rows.forEach(function (r) { body.appendChild(r); });
  }
  document.querySelectorAll("table.sortable").forEach(function (table) {
    var buttons = table.querySelectorAll("th button");
    buttons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var th = btn.parentNode;
        var dir = th.getAttribute("aria-sort") === "descending" ? 1 : -1;
        table.querySelectorAll("th").forEach(function (h) { h.removeAttribute("aria-sort"); });
        th.setAttribute("aria-sort", dir === 1 ? "ascending" : "descending");
        sortBy(table, th.cellIndex, dir);
      });
    });
  });
})();
