// سجل المبيعات: الضغط على عملية يفتح/يقفل لوحة تفاصيلها
(function () {
  var table = document.getElementById("logTable");
  if (!table) return;

  function toggle(row) {
    var panel = document.getElementById(row.getAttribute("aria-controls"));
    if (!panel) return;
    var open = panel.hasAttribute("hidden");
    if (open) panel.removeAttribute("hidden");
    else panel.setAttribute("hidden", "");
    row.classList.toggle("open", open);
    row.setAttribute("aria-expanded", open ? "true" : "false");
  }

  table.addEventListener("click", function (e) {
    var row = e.target.closest("tr.log-row");
    if (row) toggle(row);
  });

  table.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" && e.key !== " ") return;
    var row = e.target.closest("tr.log-row");
    if (!row || e.target !== row) return;
    e.preventDefault();
    toggle(row);
  });
})();
