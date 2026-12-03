// قسم المنتجات: بحث + عرض تفاصيل المنتج المختار
(function () {
  var dataEl = document.getElementById("invData");
  if (!dataEl) return;
  var products = JSON.parse(dataEl.textContent);
  var byId = {};
  products.forEach(function (p) { byId[p.id] = p; });

  var input = document.getElementById("invSearch");
  var rows = [].slice.call(document.querySelectorAll("#invTable tr[data-id]"));
  var empty = document.getElementById("invEmpty");
  var box = document.getElementById("invDetail");

  function money(n) {
    return Number(n || 0).toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " ج.م";
  }
  function set(id, v) { document.getElementById(id).textContent = v; }

  function show(p) {
    set("d_name", p.name);
    set("d_cat", p.category);
    set("d_price", money(p.price));
    set("d_status", p.active ? "ظاهر في المتجر" : "مخفي عن المتجر");
    set("d_stock", p.stock);
    set("d_sold", p.sold);
    set("d_reserved", p.reserved);
    set("d_received", p.received);
    set("d_online", p.online_sold);
    set("d_store", p.store_sold);
    set("d_revenue", money(p.revenue));
    box.style.display = "block";
    rows.forEach(function (r) {
      r.style.background = Number(r.dataset.id) === p.id ? "rgba(120,120,255,.14)" : "";
    });
  }

  function filter() {
    var q = input.value.trim().toLowerCase();
    var visible = [];
    rows.forEach(function (r) {
      var match = !q || r.dataset.text.indexOf(q) !== -1;
      r.style.display = match ? "" : "none";
      if (match) visible.push(r);
    });
    empty.style.display = visible.length ? "none" : "block";
    var exact = products.filter(function (p) { return p.name.toLowerCase() === q; });
    if (exact.length === 1) show(exact[0]);
    else if (q.length >= 2 && visible.length === 1) show(byId[visible[0].dataset.id]);
  }

  input.addEventListener("input", filter);
  rows.forEach(function (r) {
    r.addEventListener("click", function () {
      show(byId[r.dataset.id]);
      box.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  });
})();
