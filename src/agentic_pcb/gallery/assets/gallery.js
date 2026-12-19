/* agentic-pcb boards: sorting of the comparison table, and a board render enlarged on a click.
   Without JavaScript the table stays as built and a render opens as a picture. */
(function () {
  "use strict";
  var table = document.querySelector("table[data-sortable]");
  if (!table || !table.tHead || !table.tBodies.length) { return; }
  var body = table.tBodies[0];
  var heads = Array.prototype.slice.call(table.tHead.rows[0].cells);

  function value(row, col, numeric) {
    var cell = row.cells[col];
    var v = cell.getAttribute("data-v");
    if (v === null) { v = cell.textContent.trim(); }
    if (!numeric) { return v.toLowerCase(); }
    var n = parseFloat(v);
    return isNaN(n) ? null : n;
  }

  heads.forEach(function (th, col) {
    var type = th.getAttribute("data-type");
    if (!type) { return; }
    var button = document.createElement("button");
    button.type = "button";
    button.textContent = th.textContent;
    button.title = "Sort by this column";
    th.textContent = "";
    th.appendChild(button);
    button.addEventListener("click", function () {
      var up = th.getAttribute("aria-sort") !== "ascending";
      var numeric = type === "num";
      var rows = Array.prototype.slice.call(body.rows);
      rows.sort(function (a, b) {
        var x = value(a, col, numeric), y = value(b, col, numeric);
        if (x === null || x === "") { return (y === null || y === "") ? 0 : 1; }   /* no value: always last */
        if (y === null || y === "") { return -1; }
        var c = numeric ? x - y : x.localeCompare(y);
        return up ? c : -c;
      });
      heads.forEach(function (h) { h.removeAttribute("aria-sort"); });
      th.setAttribute("aria-sort", up ? "ascending" : "descending");
      rows.forEach(function (r) { body.appendChild(r); });
    });
  });
})();

(function () {
  "use strict";
  var links = document.querySelectorAll("a[data-zoom]");
  if (!links.length || typeof HTMLDialogElement === "undefined") { return; }
  var dialog = document.createElement("dialog");
  var img = document.createElement("img");
  dialog.className = "zoomed";
  dialog.appendChild(img);
  document.body.appendChild(dialog);
  dialog.addEventListener("click", function () { dialog.close(); });
  Array.prototype.forEach.call(links, function (a) {
    a.addEventListener("click", function (ev) {
      if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button) { return; }   /* a new tab stays a new tab */
      ev.preventDefault();
      img.src = a.href;
      img.alt = (a.querySelector("img") || {}).alt || "";
      dialog.showModal();
    });
  });
})();
