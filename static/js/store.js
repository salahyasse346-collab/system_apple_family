const MAX_QTY = 3; // keep in sync with MAX_QTY_PER_PRODUCT in app.py
let cart = JSON.parse(localStorage.getItem("appleFamilyCart") || "[]");
cart.forEach((x) => (x.qty = Math.min(x.qty, MAX_QTY)));
function persist() {
  localStorage.setItem("appleFamilyCart", JSON.stringify(cart));
  renderCart();
}
// Visual confirmation: button turns green with a check, a cart icon flies to the cart button, which bounces
function animateAdd(btn) {
  if (!btn) return;
  if (btn.dataset.label === undefined) btn.dataset.label = btn.textContent;
  clearTimeout(btn._resetTimer);
  btn.classList.add("added");
  btn.textContent = "✓ تمت الإضافة";
  btn._resetTimer = setTimeout(() => {
    btn.classList.remove("added");
    btn.textContent = btn.dataset.label;
  }, 1300);

  const cartBtn = document.querySelector(".cart-btn");
  if (!cartBtn) return;
  const bump = () => {
    cartBtn.classList.remove("bump");
    void cartBtn.offsetWidth; // restart the animation
    cartBtn.classList.add("bump");
  };
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    bump();
    return;
  }
  const from = btn.getBoundingClientRect();
  const to = cartBtn.getBoundingClientRect();
  const dot = document.createElement("div");
  dot.className = "fly-dot";
  dot.textContent = "🛒";
  dot.style.left = from.left + from.width / 2 - 20 + "px";
  dot.style.top = from.top + from.height / 2 - 20 + "px";
  document.body.appendChild(dot);
  const dx = to.left + to.width / 2 - (from.left + from.width / 2);
  const dy = to.top + to.height / 2 - (from.top + from.height / 2);
  requestAnimationFrame(() => {
    dot.style.transform = `translate(${dx}px, ${dy}px) scale(.45)`;
    dot.style.opacity = ".35";
  });
  setTimeout(() => {
    dot.remove();
    bump();
  }, 650);
}
function addToCart(id, name, price, stock, btn) {
  let item = cart.find((x) => x.id === id);
  if (item) {
    if (item.qty >= MAX_QTY) {
      alert("الحد الأقصى " + MAX_QTY + " قطع من كل منتج في الطلب الواحد.");
      return;
    }
    if (item.qty >= stock) {
      alert("وصلت للكمية المتاحة في المخزون.");
      return;
    }
    item.qty++;
  } else cart.push({ id, name, price, stock, qty: 1 });
  persist();
  animateAdd(btn);
}
function renderCart() {
  document.getElementById("cartCount").textContent = cart.reduce(
    (a, x) => a + x.qty,
    0,
  );
  let wrap = document.getElementById("cartItems");
  if (!wrap) return;
  wrap.innerHTML = cart.length
    ? cart
        .map(
          (x) =>
            `<div class="cart-row"><div><b>${escapeHtml(x.name)}</b><div class="small">${x.price.toFixed(2)} ج.م</div></div><div class="actions"><button class="chip" onclick="changeQty(${x.id},-1)">−</button><b>${x.qty}</b><button class="chip" onclick="changeQty(${x.id},1)">+</button><button class="chip" onclick="removeItem(${x.id})">حذف</button></div></div>`,
        )
        .join("")
    : "<p class='muted'>السلة فارغة.</p>";
  document.getElementById("cartTotal").textContent =
    "الإجمالي: " +
    cart.reduce((a, x) => a + x.price * x.qty, 0).toFixed(2) +
    " ج.م";
}
function escapeHtml(s) {
  return String(s).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
}
function changeQty(id, d) {
  let x = cart.find((x) => x.id === id);
  if (!x) return;
  x.qty = Math.min(x.stock, MAX_QTY, x.qty + d);
  if (x.qty < 1) cart = cart.filter((y) => y.id !== id);
  persist();
}
function removeItem(id) {
  cart = cart.filter((x) => x.id !== id);
  persist();
}
function openCart() {
  document.getElementById("cartModal").classList.add("open");
  renderCart();
}
function closeCart() {
  document.getElementById("cartModal").classList.remove("open");
}
document.getElementById("cartModal").addEventListener("click", (e) => {
  if (e.target.id === "cartModal") closeCart();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeCart();
});
document.getElementById("filters").addEventListener("click", (e) => {
  if (!e.target.dataset.category) return;
  document
    .querySelectorAll(".chip")
    .forEach((x) => x.classList.toggle("active", x === e.target));
  document
    .querySelectorAll(".product")
    .forEach(
      (x) =>
        (x.style.display =
          e.target.dataset.category === "الكل" ||
          x.dataset.category === e.target.dataset.category
            ? ""
            : "none"),
    );
});
document
  .getElementById("checkoutForm")
  .addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!cart.length) {
      document.getElementById("checkoutMessage").textContent = "السلة فارغة.";
      return;
    }
    let f = new FormData(e.target);
    let msg = document.getElementById("checkoutMessage");
    msg.textContent = "جارٍ تجهيز الطلب...";
    try {
      let r = await fetch("/api/order", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: f.get("name"),
          phone: f.get("phone"),
          items: cart.map((x) => ({ id: x.id, qty: x.qty })),
        }),
      });
      let data = await r.json();
      if (!r.ok) throw new Error(data.error || "تعذر إتمام الطلب");
      cart = [];
      persist();
      msg.textContent = "تم تسجيل الطلب. سيتم فتح واتساب لإرسال الرسالة.";
      window.open(data.whatsapp_url, "_blank");
    } catch (err) {
      msg.textContent = err.message;
    }
  });
document.getElementById("serviceForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  let f = new FormData(e.target),
    msg = document.getElementById("serviceMessage");
  msg.textContent = "جارٍ إرسال الطلب...";
  try {
    let r = await fetch("/api/service", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(f.entries())),
    });
    let d = await r.json();
    if (!r.ok) throw new Error(d.error);
    msg.textContent = "تم تسجيل طلب الصيانة. سيتم فتح واتساب.";
    window.open(d.whatsapp_url, "_blank");
    e.target.reset();
  } catch (err) {
    msg.textContent = err.message;
  }
});
renderCart();
