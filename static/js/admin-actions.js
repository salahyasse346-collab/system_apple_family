// حذف بدون إعادة تحميل الصفحة
document.addEventListener("submit", async (e) => {
  const form = e.target.closest("form.delete-form");
  if (!form) return;
  e.preventDefault();
  if (!confirm(form.dataset.confirm || "تأكيد الحذف؟")) return;
  const btn = form.querySelector("button");
  btn.disabled = true;
  try {
    const r = await fetch(form.action, {
      method: "POST",
      headers: { "X-Requested-With": "fetch" },
    });
    if (!r.ok) throw new Error();
    const row = form.closest("tr");
    const tbody = row.parentElement;
    const cols = row.children.length;
    row.remove();
    if (!tbody.querySelector("td")) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td colspan="${cols}">${form.dataset.empty || "لا توجد بيانات."}</td>`;
      tbody.appendChild(tr);
    }
  } catch {
    btn.disabled = false;
    alert("تعذر الحذف، حاول مرة أخرى.");
  }
});
