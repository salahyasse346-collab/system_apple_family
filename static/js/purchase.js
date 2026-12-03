// قسم طلب شراء: بحث يعرض المنتجات، اختيار تلقائي، تعبئة السعر، وحساب الصافي
(function () {
  var sel = document.getElementById("pu_product");
  if (!sel) return;
  var filter = document.getElementById("pu_filter");
  var results = document.getElementById("pu_results");
  var qty = document.getElementById("pu_qty");
  var price = document.getElementById("pu_price");
  var discount = document.getElementById("pu_discount");
  var total = document.getElementById("pu_total");
  var info = document.getElementById("pu_info");

  var items = [].slice.call(sel.options).slice(1).map(function (o) {
    return {
      id: o.value,
      name: o.dataset.name,
      cat: o.dataset.cat,
      price: Number(o.dataset.price),
      stock: Number(o.dataset.stock),
      search: o.dataset.search
    };
  });

  function fmt(n) {
    return Number(n).toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function updateTotal() {
    var o = sel.options[sel.selectedIndex];
    var unit = price.value !== "" ? Number(price.value) : (o && o.value ? Number(o.dataset.price) : 0);
    var q = Number(qty.value) || 0;
    var disc = Number(discount.value) || 0;
    total.textContent = fmt(Math.max(unit * q - disc, 0)) + " ج.م";
  }

  function onProductChange() {
    var o = sel.options[sel.selectedIndex];
    if (o && o.value) {
      price.value = Number(o.dataset.price);
      qty.max = o.dataset.stock;
      if (Number(qty.value) > Number(o.dataset.stock)) qty.value = o.dataset.stock;
      info.textContent = "(المتاح: " + o.dataset.stock + ")";
    } else {
      price.value = "";
      qty.removeAttribute("max");
      info.textContent = "";
    }
    updateTotal();
  }

  function choose(item) {
    sel.value = item.id;
    filter.value = item.name;
    results.style.display = "none";
    onProductChange();
    qty.focus();
    qty.select();
  }

  function render() {
    var q = filter.value.trim().toLowerCase();
    var list = items.filter(function (i) { return !q || i.search.indexOf(q) !== -1; });
    results.innerHTML = "";
    if (!list.length) {
      var none = document.createElement("div");
      none.textContent = "لا توجد منتجات مطابقة.";
      none.style.cssText = "padding:12px 14px;opacity:.7";
      results.appendChild(none);
    }
    list.forEach(function (i) {
      var row = document.createElement("div");
      var out = i.stock <= 0;
      row.style.cssText = "display:flex;justify-content:space-between;gap:12px;padding:10px 14px;border-bottom:1px solid rgba(255,255,255,.08);" +
        (out ? "opacity:.45;cursor:not-allowed" : "cursor:pointer");
      var left = document.createElement("span");
      left.textContent = i.name + " — " + i.cat;
      var right = document.createElement("span");
      right.style.whiteSpace = "nowrap";
      right.textContent = fmt(i.price) + " ج.م — " + (out ? "نفد" : "المتاح: " + i.stock);
      row.appendChild(left);
      row.appendChild(right);
      if (!out) {
        row.addEventListener("mouseenter", function () { row.style.background = "rgba(120,140,255,.18)"; });
        row.addEventListener("mouseleave", function () { row.style.background = ""; });
        row.addEventListener("click", function () { choose(i); });
      }
      results.appendChild(row);
    });
    results.style.display = "block";
  }

  filter.addEventListener("focus", render);
  filter.addEventListener("click", render);
  filter.addEventListener("input", function () {
    // لو غيّر النص بعد اختيار منتج، نلغي الاختيار حتى لا يُسجَّل منتج غير مقصود
    sel.value = "";
    onProductChange();
    render();
  });
  filter.addEventListener("keydown", function (e) {
    if (e.key === "Escape") results.style.display = "none";
    if (e.key === "Enter" && results.style.display === "block") {
      e.preventDefault();
      var q = filter.value.trim().toLowerCase();
      var list = items.filter(function (i) { return i.stock > 0 && (!q || i.search.indexOf(q) !== -1); });
      if (list.length) choose(list[0]);
    }
  });
  document.addEventListener("click", function (e) {
    if (!results.contains(e.target) && e.target !== filter) results.style.display = "none";
  });

  sel.addEventListener("change", function () {
    var o = sel.options[sel.selectedIndex];
    filter.value = o && o.value ? o.dataset.name : "";
    onProductChange();
  });
  qty.addEventListener("input", updateTotal);
  price.addEventListener("input", updateTotal);
  discount.addEventListener("input", updateTotal);
})();
