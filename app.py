import os, sqlite3, secrets, json
from pathlib import Path
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, abort
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "instance" / "apple_family.db"
UPLOAD_DIR = ROOT / "static" / "uploads"
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}

# Order statuses (the values stay in Arabic because they are stored in the database and shown in the UI).
# Meaning: New = under review | Confirmed / In preparation = confirmed orders | Cancelled | Completed = completed history (protected from deletion)
ORDER_STATUSES = ["جديد", "مؤكد", "قيد التجهيز", "مكتمل", "ملغي"]
CONFIRMED_STATUSES = ("مؤكد", "قيد التجهيز", "مكتمل")  # any of these statuses records the confirmation time in confirmed_at
ORDER_SECTIONS = {
    "review": ("قيد المراجعة", ("جديد",)),
    "confirmed": ("الطلبات المؤكدة", ("مؤكد", "قيد التجهيز")),
    "cancelled": ("الطلبات الملغية", ("ملغي",)),
    "completed": ("سجل المكتمل", ("مكتمل",)),
}

# Repair-request statuses ("Delivered" = completed -> moves to the completed history, which is protected from deletion)
SERVICE_STATUSES = ["جديد", "قيد الفحص", "بانتظار قطعة غيار", "تم الإصلاح", "تم التسليم", "ملغي"]
SERVICE_SECTIONS = {
    "review": ("قيد المراجعة", ("جديد",)),
    "progress": ("قيد الصيانة", ("قيد الفحص", "بانتظار قطعة غيار", "تم الإصلاح")),
    "cancelled": ("الملغية", ("ملغي",)),
    "completed": ("سجل المكتمل", ("تم التسليم",)),
}

def _section_rows(con, table, sections, section):
    """Return the rows of the requested section plus the row count of every section (table is an internal constant, never user input)."""
    counts = {}
    for key, (_, sts) in sections.items():
        marks = ",".join("?" * len(sts))
        counts[key] = con.execute(f"SELECT COUNT(*) FROM {table} WHERE status IN ({marks})", sts).fetchone()[0]
    # The "all" section excludes the completed history (to avoid confusing the user)
    done = sections["completed"][1]
    done_marks = ",".join("?" * len(done))
    counts["all"] = con.execute(f"SELECT COUNT(*) FROM {table} WHERE status NOT IN ({done_marks})", done).fetchone()[0]
    if section == "all":
        rows = con.execute(f"SELECT * FROM {table} WHERE status NOT IN ({done_marks}) ORDER BY id DESC", done).fetchall()
    else:
        sts = sections[section][1]
        marks = ",".join("?" * len(sts))
        rows = con.execute(f"SELECT * FROM {table} WHERE status IN ({marks}) ORDER BY id DESC", sts).fetchall()
    return rows, counts

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
)

WHATSAPP_NUMBER = "201100908277"
ADMIN_USERNAME = "salah"
# The admin password hash is NEVER stored in the source code.
# Provide it through the ADMIN_PASSWORD_HASH environment variable. Generate one with:
#   python -c "from werkzeug.security import generate_password_hash as g; print(g('your-password'))"
ADMIN_PASSWORD_HASH = os.environ.get("ADMIN_PASSWORD_HASH", "")

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    DB_PATH.parent.mkdir(exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, category TEXT NOT NULL,
            description TEXT DEFAULT '', price REAL NOT NULL DEFAULT 0, stock INTEGER NOT NULL DEFAULT 0,
            image TEXT DEFAULT '', active INTEGER NOT NULL DEFAULT 1, created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, customer_name TEXT NOT NULL, phone TEXT NOT NULL,
            items_json TEXT NOT NULL, total REAL NOT NULL, status TEXT DEFAULT 'جديد',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS service_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT, customer_name TEXT NOT NULL, phone TEXT NOT NULL,
            device TEXT NOT NULL, issue TEXT NOT NULL, status TEXT DEFAULT 'جديد',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)
        # Single admin account (password stored as a hash only).
        # The hash comes from the ADMIN_PASSWORD_HASH environment variable. If it is not set,
        # the existing admin row in the database is left untouched.
        existing = con.execute("SELECT id FROM admins WHERE username=?", (ADMIN_USERNAME,)).fetchone()
        if ADMIN_PASSWORD_HASH:
            if existing:
                con.execute("UPDATE admins SET password_hash=? WHERE id=?", (ADMIN_PASSWORD_HASH, existing["id"]))
            else:
                con.execute("INSERT INTO admins(username,password_hash) VALUES(?,?)", (ADMIN_USERNAME, ADMIN_PASSWORD_HASH))
            # remove only the legacy default account; extra admins added with add_admins.py are kept
            con.execute("DELETE FROM admins WHERE username='admin' AND username<>?", (ADMIN_USERNAME,))
        elif not existing:
            print("WARNING: no admin account exists. Set the ADMIN_PASSWORD_HASH environment variable and restart.")
        # --- Orders table migration: confirmed_at column (time the admin confirmed the order) ---
        order_cols = [r["name"] for r in con.execute("PRAGMA table_info(orders)")]
        if "confirmed_at" not in order_cols:
            con.execute("ALTER TABLE orders ADD COLUMN confirmed_at TEXT")
            # Old orders that were already processed are treated as confirmed
            con.execute("UPDATE orders SET confirmed_at=created_at WHERE status IN ('قيد التجهيز','مكتمل')")
        # stock_restored = 1 means the order's quantities were returned to stock (order cancelled) -- prevents restoring twice
        if "stock_restored" not in [r["name"] for r in con.execute("PRAGMA table_info(orders)")]:
            con.execute("ALTER TABLE orders ADD COLUMN stock_restored INTEGER NOT NULL DEFAULT 0")
        # --- Completed history: completed_at is recorded when an order/repair is completed; afterwards it can't be deleted and its status can't change ---
        if "completed_at" not in [r["name"] for r in con.execute("PRAGMA table_info(orders)")]:
            con.execute("ALTER TABLE orders ADD COLUMN completed_at TEXT")
            con.execute("UPDATE orders SET completed_at=COALESCE(confirmed_at, created_at) WHERE status='مكتمل'")
        if "completed_at" not in [r["name"] for r in con.execute("PRAGMA table_info(service_requests)")]:
            con.execute("ALTER TABLE service_requests ADD COLUMN completed_at TEXT")
            con.execute("UPDATE service_requests SET completed_at=created_at WHERE status='تم التسليم'")
        # --- Repair cost (money received for a repair; counted in total sales once the repair is delivered) ---
        if "price" not in [r["name"] for r in con.execute("PRAGMA table_info(service_requests)")]:
            con.execute("ALTER TABLE service_requests ADD COLUMN price REAL NOT NULL DEFAULT 0")
        # --- In-store sales recorded by the admin (walk-in customers). product_name is a snapshot, so the record survives product deletion ---
        con.execute("""CREATE TABLE IF NOT EXISTS store_sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER, product_name TEXT NOT NULL,
            qty INTEGER NOT NULL, unit_price REAL NOT NULL, total REAL NOT NULL,
            customer_name TEXT DEFAULT '', phone TEXT DEFAULT '', note TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        # --- Discounts: a fixed amount subtracted from the repair cost / from the in-store sale total ---
        if "discount" not in [r["name"] for r in con.execute("PRAGMA table_info(service_requests)")]:
            con.execute("ALTER TABLE service_requests ADD COLUMN discount REAL NOT NULL DEFAULT 0")
        if "discount" not in [r["name"] for r in con.execute("PRAGMA table_info(store_sales)")]:
            con.execute("ALTER TABLE store_sales ADD COLUMN discount REAL NOT NULL DEFAULT 0")
        # --- Permanent activity log: every sale / order / repair / deletion is recorded with its details and time ---
        had_log = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='activity_log'").fetchone()
        con.execute("""CREATE TABLE IF NOT EXISTS activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            kind TEXT NOT NULL, action TEXT NOT NULL, ref_id INTEGER, details TEXT NOT NULL DEFAULT '',
            amount REAL NOT NULL DEFAULT 0, income INTEGER NOT NULL DEFAULT 0, items_json TEXT NOT NULL DEFAULT '[]'
        )""")
        # Snapshot of the operation's details (customer, phone, note, prices...) so they survive deletion of the record itself
        if "meta_json" not in [r["name"] for r in con.execute("PRAGMA table_info(activity_log)")]:
            con.execute("ALTER TABLE activity_log ADD COLUMN meta_json TEXT NOT NULL DEFAULT '{}'")
        if not had_log:
            # First run with this feature: copy the sales that already exist into the log
            def backfill(ts, kind, action, ref, details, amount, items):
                con.execute("INSERT INTO activity_log(created_at,kind,action,ref_id,details,amount,income,items_json) VALUES(?,?,?,?,?,?,1,?)",
                            (ts, kind, action, ref, details, amount, json.dumps(items, ensure_ascii=False)))
            for s in con.execute("SELECT * FROM store_sales").fetchall():
                backfill(s["created_at"], "store", "sale", s["id"], f"بيع من المحل #{s['id']}: {s['product_name']} × {s['qty']}", s["total"],
                         [{"name": s["product_name"], "qty": s["qty"], "amount": s["total"]}])
            for o in con.execute("SELECT * FROM orders WHERE status='مكتمل'").fetchall():
                try:
                    its = [{"name": i.get("name", ""), "qty": i.get("qty", 0), "amount": i.get("subtotal", 0)} for i in json.loads(o["items_json"] or "[]")]
                except ValueError:
                    its = []
                backfill(o["completed_at"] or o["created_at"], "order", "completed", o["id"],
                         f"طلب موقع #{o['id']} — {o['customer_name']} (مكتمل)", o["total"], its)
            for v in con.execute("SELECT * FROM service_requests WHERE status='تم التسليم' AND price>0").fetchall():
                net = v["price"] - v["discount"]
                backfill(v["completed_at"] or v["created_at"], "service", "completed", v["id"],
                         f"تسليم صيانة #{v['id']} — {v['customer_name']} — {v['device']}", net,
                         [{"name": f"صيانة: {v['device']}", "qty": 1, "amount": net}])
        # The log is permanent: its entries can't be edited or deleted
        con.executescript("""
        CREATE TRIGGER IF NOT EXISTS protect_activity_log_delete
        BEFORE DELETE ON activity_log BEGIN SELECT RAISE(ABORT, 'activity log is permanent'); END;
        CREATE TRIGGER IF NOT EXISTS protect_activity_log_update
        BEFORE UPDATE ON activity_log BEGIN SELECT RAISE(ABORT, 'activity log is permanent'); END;
        """)
        # Database-level protection (the old protection for confirmed orders was removed on request)
        con.executescript("""
        DROP TRIGGER IF EXISTS protect_confirmed_orders_delete;
        DROP TRIGGER IF EXISTS protect_confirmed_orders_update;
        CREATE TRIGGER IF NOT EXISTS protect_completed_orders_delete
        BEFORE DELETE ON orders
        WHEN OLD.completed_at IS NOT NULL
        BEGIN SELECT RAISE(ABORT, 'completed orders cannot be deleted'); END;
        CREATE TRIGGER IF NOT EXISTS protect_completed_orders_update
        BEFORE UPDATE ON orders
        WHEN OLD.completed_at IS NOT NULL AND (NEW.completed_at IS NOT OLD.completed_at OR NEW.status IS NOT OLD.status)
        BEGIN SELECT RAISE(ABORT, 'completed orders are final'); END;
        CREATE TRIGGER IF NOT EXISTS protect_completed_services_money
        BEFORE UPDATE ON service_requests
        WHEN OLD.completed_at IS NOT NULL AND OLD.price > 0 AND (NEW.price IS NOT OLD.price OR NEW.discount IS NOT OLD.discount)
        BEGIN SELECT RAISE(ABORT, 'completed service price is final'); END;
        CREATE TRIGGER IF NOT EXISTS protect_completed_services_delete
        BEFORE DELETE ON service_requests
        WHEN OLD.completed_at IS NOT NULL
        BEGIN SELECT RAISE(ABORT, 'completed service requests cannot be deleted'); END;
        CREATE TRIGGER IF NOT EXISTS protect_completed_services_update
        BEFORE UPDATE ON service_requests
        WHEN OLD.completed_at IS NOT NULL AND (NEW.completed_at IS NOT OLD.completed_at OR NEW.status IS NOT OLD.status)
        BEGIN SELECT RAISE(ABORT, 'completed service requests are final'); END;
        """)
        count = con.execute("SELECT COUNT(*) AS n FROM products").fetchone()["n"]
        # Sample products are only seeded when explicitly requested (APPLE_FAMILY_SEED_SAMPLES=1), so a wiped store stays empty
        if count == 0 and os.environ.get("APPLE_FAMILY_SEED_SAMPLES") == "1":
            samples = [
                ("iPhone 15 128GB", "هواتف", "هاتف بحالة ممتازة - منتج تجريبي", 32999, 5, ""),
                ("iPhone 16 Pro", "هواتف", "منتج تجريبي قابل للتعديل", 57999, 3, ""),
                ("شاحن USB-C 20W", "شواحن وكابلات", "شاحن سريع - منتج تجريبي", 650, 20, ""),
                ("جراب حماية MagSafe", "جرابات وحماية", "جراب حماية - منتج تجريبي", 450, 15, ""),
                ("سماعة لاسلكية", "سماعات", "سماعة بلوتوث - منتج تجريبي", 1250, 8, ""),
                ("اسكرينة حماية", "جرابات وحماية", "تركيب اسكرينة - منتج تجريبي", 180, 30, ""),
            ]
            con.executemany("INSERT INTO products(name,category,description,price,stock,image) VALUES(?,?,?,?,?,?)", samples)

def log_event(con, kind, action, ref_id, details, amount=0, income=0, items=None, meta=None):
    """Append one entry to the permanent activity log (same connection/transaction as the change itself).
    income=1 marks entries that brought money in (counted in the daily summary); items = [{name, qty, amount}]."""
    # meta = snapshot shown in the log's details panel, e.g. {customer, phone, note, product, qty, unit_price, discount, total}
    con.execute("INSERT INTO activity_log(kind,action,ref_id,details,amount,income,items_json,meta_json) VALUES(?,?,?,?,?,?,?,?)",
                (kind, action, ref_id, details, float(amount or 0), 1 if income else 0,
                 json.dumps(items or [], ensure_ascii=False), json.dumps(meta or {}, ensure_ascii=False)))

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_id"):
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapper

@app.context_processor
def inject_globals():
    return {"whatsapp_number": WHATSAPP_NUMBER, "video_exists": (ROOT / "static" / "video" / "hero.mp4").exists()}

@app.route("/")
def home():
    with db() as con:
        products = con.execute("SELECT * FROM products WHERE active=1 ORDER BY id DESC").fetchall()
    return render_template("index.html", products=products)

# Anti-spam for the public order endpoint: at most ORDER_LIMIT orders per client IP per hour,
# and at most ORDER_LIMIT still-unreviewed ("جديد") orders per phone number.
ORDER_LIMIT = 3
MAX_QTY_PER_PRODUCT = 3  # max pieces of any single product in one online order (anti-bot)
ORDER_WINDOW = 3600  # seconds
_order_hits = {}

def _order_rate_limited(ip):
    import time
    now = time.time()
    hits = [t for t in _order_hits.get(ip, []) if now - t < ORDER_WINDOW]
    if len(hits) >= ORDER_LIMIT:
        _order_hits[ip] = hits
        return True
    hits.append(now)
    _order_hits[ip] = hits
    if len(_order_hits) > 5000:  # keep memory bounded
        for k in [k for k, v in _order_hits.items() if not v or now - v[-1] >= ORDER_WINDOW]:
            _order_hits.pop(k, None)
    return False

@app.route("/api/order", methods=["POST"])
def create_order():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    phone = str(data.get("phone", "")).strip()
    items = data.get("items", [])
    if not name or len(name) > 100 or not phone or len(phone) > 25 or not isinstance(items, list) or not items:
        return jsonify(error="من فضلك أدخل الاسم ورقم الهاتف وأضف منتجات للسلة."), 400
    if _order_rate_limited(request.remote_addr or "?"):
        return jsonify(error="لقد أرسلت عددًا كبيرًا من الطلبات. حاول بعد قليل أو تواصل معنا على واتساب."), 429
    # Merge repeated products first so the per-product cap and the stock check apply to the cumulative quantity.
    merged = {}
    for item in items:
        try:
            pid, qty = int(item["id"]), int(item["qty"])
        except (KeyError, TypeError, ValueError):
            return jsonify(error="بيانات أحد المنتجات غير صحيحة."), 400
        if qty < 1:
            return jsonify(error="الكمية غير صحيحة."), 400
        merged[pid] = merged.get(pid, 0) + qty
    if len(merged) > 30 or any(q > MAX_QTY_PER_PRODUCT for q in merged.values()):
        return jsonify(error=f"الحد الأقصى {MAX_QTY_PER_PRODUCT} قطع من كل منتج في الطلب الواحد. للكميات الأكبر تواصل معنا."), 400
    items = [{"id": p, "qty": q} for p, q in merged.items()]
    normalized, total = [], 0
    with db() as con:
        if con.execute("SELECT COUNT(*) FROM orders WHERE phone=? AND status='جديد'", (phone,)).fetchone()[0] >= ORDER_LIMIT:
            return jsonify(error="لديك طلبات قيد المراجعة بالفعل. برجاء انتظار تأكيدها أولًا."), 429
        for item in items:
            try:
                pid, qty = int(item["id"]), int(item["qty"])
            except (KeyError, TypeError, ValueError):
                return jsonify(error="بيانات أحد المنتجات غير صحيحة."), 400
            product = con.execute("SELECT id,name,price,stock FROM products WHERE id=? AND active=1", (pid,)).fetchone()
            if not product or product["stock"] < qty:
                return jsonify(error=f"الكمية غير متاحة حاليًا: {product['name'] if product else 'منتج غير متاح'}"), 400
            subtotal = product["price"] * qty
            total += subtotal
            normalized.append({"id": pid, "name": product["name"], "price": product["price"], "qty": qty, "subtotal": subtotal})
        import json
        cur = con.execute("INSERT INTO orders(customer_name,phone,items_json,total) VALUES(?,?,?,?)",
                          (name, phone, json.dumps(normalized, ensure_ascii=False), total))
        for item in normalized:
            con.execute("UPDATE products SET stock=stock-? WHERE id=?", (item["qty"], item["id"]))
        order_id = cur.lastrowid
        log_event(con, "order", "new", order_id,
                  f"طلب جديد من الموقع #{order_id} — {name} ({phone}): " + "، ".join(f"{x['name']} × {x['qty']}" for x in normalized),
                  total, 0, [{"name": x["name"], "qty": x["qty"], "amount": x["subtotal"]} for x in normalized],
                  meta={"customer": name, "phone": phone, "total": total})
    lines = [f"طلب جديد من Apple Family رقم #{order_id}", f"الاسم: {name}", f"الهاتف: {phone}", "", "المنتجات:"]
    lines += [f"- {x['name']} × {x['qty']} = {x['subtotal']:.2f} ج.م" for x in normalized]
    lines += ["", f"الإجمالي: {total:.2f} ج.م"]
    import urllib.parse
    return jsonify(whatsapp_url=f"https://wa.me/{WHATSAPP_NUMBER}?text={urllib.parse.quote(chr(10).join(lines))}", order_id=order_id)

@app.route("/api/service", methods=["POST"])
def create_service():
    data = request.get_json(silent=True) or {}
    name, phone = str(data.get("name","")).strip(), str(data.get("phone","")).strip()
    device, issue = str(data.get("device","")).strip(), str(data.get("issue","")).strip()
    if not all([name, phone, device, issue]):
        return jsonify(error="أكمل جميع البيانات من فضلك."), 400
    with db() as con:
        cur = con.execute("INSERT INTO service_requests(customer_name,phone,device,issue) VALUES(?,?,?,?)",
                          (name[:100], phone[:25], device[:100], issue[:1500]))
        rid = cur.lastrowid
        log_event(con, "service", "new", rid, f"طلب صيانة جديد من الموقع #{rid} — {name[:100]} — {device[:100]}: {issue[:150]}",
                  meta={"customer": name[:100], "phone": phone[:25], "device": device[:100], "issue": issue[:1500]})
    import urllib.parse
    msg = f"طلب صيانة جديد من Apple Family #{rid}\nالاسم: {name}\nالهاتف: {phone}\nالجهاز: {device}\nالعطل: {issue}"
    return jsonify(whatsapp_url=f"https://wa.me/{WHATSAPP_NUMBER}?text={urllib.parse.quote(msg)}")

@app.route("/admin/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        username, password = request.form.get("username",""), request.form.get("password","")
        with db() as con:
            admin = con.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["admin_id"] = admin["id"]
            session["admin_name"] = admin["username"]
            return redirect(url_for("dashboard"))
        flash("اسم المستخدم أو كلمة المرور غير صحيحة.", "error")
    return render_template("login.html")

@app.route("/admin/logout", methods=["POST"])
@admin_required
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/admin")
@admin_required
def dashboard():
    with db() as con:
        stats = {
            "products": con.execute("SELECT COUNT(*) FROM products").fetchone()[0],
            "orders": con.execute("SELECT COUNT(*) FROM orders").fetchone()[0],
            "services": con.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0],
            "low_stock": con.execute("SELECT COUNT(*) FROM products WHERE stock<=3").fetchone()[0],
        }
        orders = con.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 8").fetchall()
        services = con.execute("SELECT * FROM service_requests ORDER BY id DESC LIMIT 6").fetchall()
    return render_template("admin.html", stats=stats, orders=orders, services=services)

@app.route("/admin/products")
@admin_required
def products_admin():
    with db() as con:
        products = con.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
    return render_template("products.html", products=products)

def allowed_file(filename):
    return "." in filename and filename.rsplit(".",1)[1].lower() in ALLOWED_EXTENSIONS

@app.route("/admin/products/save", methods=["POST"])
@admin_required
def save_product():
    pid = request.form.get("id", "").strip()
    name = request.form.get("name","").strip()
    category = request.form.get("category","").strip()
    description = request.form.get("description","").strip()
    try:
        price, stock = float(request.form.get("price",0)), int(request.form.get("stock",0))
        if price < 0 or stock < 0: raise ValueError()
    except ValueError:
        flash("السعر أو المخزون غير صحيح.", "error")
        return redirect(url_for("products_admin"))
    if not name or not category:
        flash("اسم المنتج والقسم مطلوبان.", "error")
        return redirect(url_for("products_admin"))
    image_path = request.form.get("existing_image","")
    file = request.files.get("image")
    if file and file.filename and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        filename = f"{secrets.token_hex(8)}_{filename}"
        file.save(UPLOAD_DIR / filename)
        image_path = f"/static/uploads/{filename}"
    active = 1 if request.form.get("active") == "on" else 0
    with db() as con:
        if pid:
            con.execute("""UPDATE products SET name=?,category=?,description=?,price=?,stock=?,image=?,active=? WHERE id=?""",
                        (name,category,description,price,stock,image_path,active,int(pid)))
            log_event(con, "product", "edit", int(pid), f"تعديل منتج «{name}» — السعر {price:.2f} — المخزون {stock}")
        else:
            cur = con.execute("""INSERT INTO products(name,category,description,price,stock,image,active) VALUES(?,?,?,?,?,?,?)""",
                        (name,category,description,price,stock,image_path,active))
            log_event(con, "product", "add", cur.lastrowid, f"إضافة منتج «{name}» — القسم {category} — السعر {price:.2f} — المخزون {stock}")
    flash("تم حفظ المنتج.", "success")
    return redirect(url_for("products_admin"))

@app.route("/admin/products/<int:pid>/delete", methods=["POST"])
@admin_required
def delete_product(pid):
    with db() as con:
        snap = con.execute("SELECT name, category, price, stock FROM products WHERE id=?", (pid,)).fetchone()
        if snap:
            log_event(con, "product", "delete", pid, f"حذف منتج «{snap['name']}» — القسم {snap['category']} — السعر {snap['price']:.2f} — كان متبقي {snap['stock']}")
        con.execute("DELETE FROM products WHERE id=?", (pid,))
    flash("تم حذف المنتج.", "success")
    return redirect(url_for("products_admin"))

@app.route("/admin/orders")
@admin_required
def orders_admin():
    section = request.args.get("section", "review")
    if section not in ORDER_SECTIONS and section != "all":
        section = "review"
    with db() as con:
        orders, counts = _section_rows(con, "orders", ORDER_SECTIONS, section)
        totals = {}
        for key, (_, sts) in ORDER_SECTIONS.items():
            marks = ",".join("?" * len(sts))
            totals[key] = con.execute(f"SELECT COALESCE(SUM(total),0) FROM orders WHERE status IN ({marks})", sts).fetchone()[0]
    return render_template("orders.html", orders=orders, section=section, sections=ORDER_SECTIONS,
                           counts=counts, totals=totals, statuses=ORDER_STATUSES)

@app.route("/admin/orders/<int:oid>/status", methods=["POST"])
@admin_required
def order_status(oid):
    status = request.form.get("status","جديد")
    section = request.form.get("section", "review")
    if status not in ORDER_STATUSES:
        abort(400)
    with db() as con:
        order = con.execute("SELECT status, confirmed_at, completed_at, items_json, stock_restored FROM orders WHERE id=?", (oid,)).fetchone()
        if not order:
            abort(404)
        if order["completed_at"]:
            flash("الطلب المكتمل محفوظ في سجل المكتمل ولا يمكن تعديل حالته.", "error")
            return redirect(url_for("orders_admin", section=section))
        if order["confirmed_at"] and status == "جديد":
            flash("الطلب المؤكد لا يمكن إرجاعه إلى قيد المراجعة.", "error")
            return redirect(url_for("orders_admin", section=section))

        items = json.loads(order["items_json"] or "[]")
        restored = order["stock_restored"]
        if status == "ملغي" and not restored:
            # Cancelling an order: return the quantities to stock (only once)
            for it in items:
                con.execute("UPDATE products SET stock=stock+? WHERE id=?", (int(it["qty"]), int(it["id"])))
            restored = 1
            flash(f"تم إلغاء الطلب #{oid} وإرجاع الكميات للمخزن.", "success")
        elif status != "ملغي" and restored:
            # Re-activating a cancelled order: stock must be sufficient, then the quantities are deducted again
            for it in items:
                p = con.execute("SELECT name, stock FROM products WHERE id=?", (int(it["id"]),)).fetchone()
                if p and p["stock"] < int(it["qty"]):
                    flash(f"لا يمكن إعادة تفعيل الطلب: مخزون «{p['name']}» غير كافٍ.", "error")
                    return redirect(url_for("orders_admin", section=section))
            for it in items:
                con.execute("UPDATE products SET stock=stock-? WHERE id=?", (int(it["qty"]), int(it["id"])))
            restored = 0

        # The first confirmation records confirmed_at; completion records completed_at and moves the order to the completed history
        confirm_sql = ", confirmed_at=COALESCE(confirmed_at, CURRENT_TIMESTAMP)" if status in CONFIRMED_STATUSES else ""
        complete_sql = ", completed_at=CURRENT_TIMESTAMP" if status == "مكتمل" else ""
        con.execute(f"UPDATE orders SET status=?, stock_restored=?{confirm_sql}{complete_sql} WHERE id=?", (status, restored, oid))
        if status != order["status"]:
            o_row = con.execute("SELECT customer_name, total FROM orders WHERE id=?", (oid,)).fetchone()
            done = status == "مكتمل"
            log_event(con, "order", "completed" if done else "status", oid,
                      f"طلب موقع #{oid} — {o_row['customer_name']}: «{order['status']}» ← «{status}»",
                      o_row["total"] if done else 0, 1 if done else 0,
                      [{"name": it.get("name", ""), "qty": it.get("qty", 0), "amount": it.get("subtotal", 0)} for it in items] if done else None)
        if status == "مكتمل":
            flash(f"تم إكمال الطلب #{oid} ونقله إلى سجل المكتمل (لا يمكن حذفه أو تعديله بعد ذلك).", "success")
        elif status in CONFIRMED_STATUSES and not order["confirmed_at"]:
            flash(f"تم تأكيد الطلب #{oid} ونقله إلى الطلبات المؤكدة.", "success")
    return redirect(url_for("orders_admin", section=section))

@app.route("/admin/orders/<int:oid>/delete", methods=["POST"])
@admin_required
def delete_order(oid):
    with db() as con:
        order = con.execute("SELECT completed_at, items_json, stock_restored FROM orders WHERE id=?", (oid,)).fetchone()
        if order and order["completed_at"]:
            # The completed history is protected: never delete
            if request.headers.get("X-Requested-With") == "fetch":
                return jsonify(error="الطلب المكتمل محفوظ في السجل ولا يمكن حذفه."), 403
            flash("الطلب المكتمل محفوظ في السجل ولا يمكن حذفه.", "error")
            return redirect(url_for("orders_admin", section="completed"))
        if order and not order["stock_restored"]:
            # The order still holds reserved stock (it was not cancelled before): release it before deleting
            for it in json.loads(order["items_json"] or "[]"):
                con.execute("UPDATE products SET stock=stock+? WHERE id=?", (int(it["qty"]), int(it["id"])))
        if order:
            snap = con.execute("SELECT customer_name, phone, total, status FROM orders WHERE id=?", (oid,)).fetchone()
            its = json.loads(order["items_json"] or "[]")
            log_event(con, "order", "delete", oid,
                      f"حذف طلب موقع #{oid} — {snap['customer_name']} ({snap['phone']}) — الحالة: {snap['status']}: " + "، ".join(f"{i.get('name', '')} × {i.get('qty', 0)}" for i in its),
                      snap["total"], 0, [{"name": i.get("name", ""), "qty": i.get("qty", 0), "amount": i.get("subtotal", 0)} for i in its],
                      meta={"customer": snap["customer_name"], "phone": snap["phone"], "status": snap["status"], "total": snap["total"]})
        con.execute("DELETE FROM orders WHERE id=?", (oid,))
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify(ok=True)
    flash("تم حذف الطلب.", "success")
    return redirect(url_for("orders_admin"))

@app.route("/admin/services/<int:sid>/delete", methods=["POST"])
@admin_required
def delete_service(sid):
    with db() as con:
        svc = con.execute("SELECT completed_at FROM service_requests WHERE id=?", (sid,)).fetchone()
        if svc and svc["completed_at"]:
            # The completed history is protected: never delete
            if request.headers.get("X-Requested-With") == "fetch":
                return jsonify(error="طلب الصيانة المكتمل محفوظ في السجل ولا يمكن حذفه."), 403
            flash("طلب الصيانة المكتمل محفوظ في السجل ولا يمكن حذفه.", "error")
            return redirect(url_for("services_admin", section="completed"))
        snap = con.execute("SELECT customer_name, phone, device, issue, status, price, discount FROM service_requests WHERE id=?", (sid,)).fetchone()
        if snap:
            log_event(con, "service", "delete", sid,
                      f"حذف طلب صيانة #{sid} — {snap['customer_name']} — {snap['device']} — الحالة: {snap['status']}",
                      snap["price"] - snap["discount"],
                      meta={"customer": snap["customer_name"], "phone": snap["phone"], "device": snap["device"], "issue": snap["issue"],
                            "status": snap["status"], "price": snap["price"], "discount": snap["discount"]})
        con.execute("DELETE FROM service_requests WHERE id=?", (sid,))
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify(ok=True)
    flash("تم حذف طلب الصيانة.", "success")
    return redirect(url_for("services_admin"))

@app.route("/admin/services")
@admin_required
def services_admin():
    section = request.args.get("section", "review")
    if section not in SERVICE_SECTIONS and section != "all":
        section = "review"
    with db() as con:
        services, counts = _section_rows(con, "service_requests", SERVICE_SECTIONS, section)
        repair_total = con.execute("SELECT COALESCE(SUM(price-discount),0) FROM service_requests WHERE status='تم التسليم'").fetchone()[0]
    return render_template("services.html", services=services, section=section, sections=SERVICE_SECTIONS,
                           counts=counts, statuses=SERVICE_STATUSES, repair_total=repair_total)

@app.route("/admin/services/<int:sid>/status", methods=["POST"])
@admin_required
def service_status(sid):
    status = request.form.get("status","جديد")
    section = request.form.get("section", "review")
    if status not in SERVICE_STATUSES:
        abort(400)
    with db() as con:
        svc = con.execute("SELECT completed_at FROM service_requests WHERE id=?", (sid,)).fetchone()
        if not svc:
            abort(404)
        if svc["completed_at"]:
            flash("طلب الصيانة المكتمل محفوظ في سجل المكتمل ولا يمكن تعديل حالته.", "error")
            return redirect(url_for("services_admin", section=section))
        if status == "تم التسليم":
            if not con.execute("SELECT price FROM service_requests WHERE id=?", (sid,)).fetchone()["price"] > 0:
                flash("أدخل تكلفة الصيانة أولًا قبل التسليم، لأنها تصبح نهائية بعد نقل الطلب إلى المكتمل.", "error")
                return redirect(url_for("services_admin", section=section))
            con.execute("UPDATE service_requests SET status=?, completed_at=CURRENT_TIMESTAMP WHERE id=?", (status, sid))
            row = con.execute("SELECT customer_name, device, price, discount FROM service_requests WHERE id=?", (sid,)).fetchone()
            net = row["price"] - row["discount"]
            log_event(con, "service", "completed", sid, f"تسليم صيانة #{sid} — {row['customer_name']} — {row['device']}",
                      net, 1, [{"name": f"صيانة: {row['device']}", "qty": 1, "amount": net}],
                      meta={"customer": row["customer_name"], "device": row["device"], "price": row["price"], "discount": row["discount"]})
            flash(f"تم تسليم طلب الصيانة #{sid} ونقله إلى سجل المكتمل (لا يمكن حذفه أو تعديله بعد ذلك).", "success")
        else:
            old = con.execute("SELECT status, customer_name, device FROM service_requests WHERE id=?", (sid,)).fetchone()
            con.execute("UPDATE service_requests SET status=? WHERE id=?", (status, sid))
            if old and old["status"] != status:
                log_event(con, "service", "status", sid,
                          f"صيانة #{sid} — {old['customer_name']} — {old['device']}: «{old['status']}» ← «{status}»")
    return redirect(url_for("services_admin", section=section))

def _money(value, name=""):
    """Parse an optional non-negative amount from a form value (empty = 0). Raises ValueError when invalid."""
    v = float((value or "0").strip() or 0)
    if not (0 <= v <= 10_000_000):
        raise ValueError(name)
    return v

@app.route("/admin/services/add", methods=["POST"])
@admin_required
def add_service():
    f = request.form
    name, phone = f.get("customer_name", "").strip()[:100], f.get("phone", "").strip()[:25]
    device, issue = f.get("device", "").strip()[:100], f.get("issue", "").strip()[:1500]
    status = f.get("status", "جديد")
    try:
        price, discount = _money(f.get("price")), _money(f.get("discount"))
        if discount > price:
            raise ValueError()
    except ValueError:
        flash("التكلفة أو الخصم غير صحيح (الخصم لا يزيد عن التكلفة).", "error")
        return redirect(url_for("services_admin"))
    if not all([name, phone, device, issue]) or status not in SERVICE_STATUSES:
        flash("أكمل جميع بيانات طلب الصيانة.", "error")
        return redirect(url_for("services_admin"))
    if status == "تم التسليم" and price <= 0:
        flash("لإضافة طلب مسلَّم مباشرة لا بد من إدخال التكلفة.", "error")
        return redirect(url_for("services_admin"))
    with db() as con:
        completed = "CURRENT_TIMESTAMP" if status == "تم التسليم" else "NULL"
        cur = con.execute(f"INSERT INTO service_requests(customer_name,phone,device,issue,status,price,discount,completed_at) VALUES(?,?,?,?,?,?,?,{completed})",
                          (name, phone, device, issue, status, price, discount))
        net = price - discount
        delivered = status == "تم التسليم"
        log_event(con, "service", "completed" if delivered else "add", cur.lastrowid,
                  f"{'تسليم' if delivered else 'إضافة'} صيانة #{cur.lastrowid} من الإدارة — {name} — {device}: {issue[:150]}",
                  net if delivered else 0, 1 if delivered else 0,
                  [{"name": f"صيانة: {device}", "qty": 1, "amount": net}] if delivered else None,
                  meta={"customer": name, "phone": phone, "device": device, "issue": issue, "price": price, "discount": discount})
    flash(f"تمت إضافة طلب الصيانة #{cur.lastrowid}.", "success")
    return redirect(url_for("services_admin", section="completed" if status == "تم التسليم" else "review"))

@app.route("/admin/services/<int:sid>/price", methods=["POST"])
@admin_required
def service_price(sid):
    section = request.form.get("section", "review")
    try:
        price, discount = _money(request.form.get("price")), _money(request.form.get("discount"))
        if discount > price:
            raise ValueError()
    except ValueError:
        flash("التكلفة أو الخصم غير صحيح (الخصم لا يزيد عن التكلفة).", "error")
        return redirect(url_for("services_admin", section=section))
    with db() as con:
        svc = con.execute("SELECT completed_at, price FROM service_requests WHERE id=?", (sid,)).fetchone()
        if not svc:
            abort(404)
        if svc["completed_at"] and svc["price"] > 0:
            flash("تكلفة الصيانة المكتملة نهائية ولا يمكن تعديلها.", "error")
            return redirect(url_for("services_admin", section=section))
        con.execute("UPDATE service_requests SET price=?, discount=? WHERE id=?", (price, discount, sid))
        log_event(con, "service", "price", sid, f"تسعير صيانة #{sid}: التكلفة {price:.2f} − خصم {discount:.2f} = {price - discount:.2f}")
    flash(f"تم حفظ تكلفة الصيانة #{sid}.", "success")
    return redirect(url_for("services_admin", section=section))

# ---------------------------------------------------------------------------
# Products overview (search + stock/sold details), in-store purchases, total sales
# ---------------------------------------------------------------------------
def _product_stats(con):
    """Per-product sold / reserved counts and revenue.
    online_sold = pieces in confirmed / in-preparation / completed online orders
    reserved    = pieces in new (not yet reviewed) online orders (already taken out of stock)
    store_sold  = pieces sold from the store through the admin purchase section
    revenue     = completed online orders + in-store sales"""
    stats = {}
    def slot(pid):
        return stats.setdefault(pid, {"online_sold": 0, "reserved": 0, "store_sold": 0, "revenue": 0.0})
    for o in con.execute("SELECT status, items_json FROM orders WHERE status<>'ملغي' AND stock_restored=0"):
        try:
            items = json.loads(o["items_json"] or "[]")
        except ValueError:
            continue
        for it in items:
            try:
                pid, qty = int(it["id"]), int(it["qty"])
            except (KeyError, TypeError, ValueError):
                continue
            s = slot(pid)
            if o["status"] == "جديد":
                s["reserved"] += qty
            else:
                s["online_sold"] += qty
                if o["status"] == "مكتمل":
                    s["revenue"] += float(it.get("subtotal") or 0)
    for r in con.execute("SELECT product_id, SUM(qty) AS q, SUM(total) AS t FROM store_sales WHERE product_id IS NOT NULL GROUP BY product_id"):
        s = slot(r["product_id"])
        s["store_sold"] += r["q"]
        s["revenue"] += r["t"]
    return stats

@app.route("/admin/inventory")
@admin_required
def inventory_admin():
    with db() as con:
        products = [dict(p) for p in con.execute("SELECT * FROM products ORDER BY name")]
        stats = _product_stats(con)
    empty = {"online_sold": 0, "reserved": 0, "store_sold": 0, "revenue": 0.0}
    for p in products:
        p.update(stats.get(p["id"], empty))
        p["sold"] = p["online_sold"] + p["store_sold"]
        p["received"] = p["stock"] + p["sold"] + p["reserved"]
    return render_template("inventory.html", products=products)

@app.route("/admin/purchase", methods=["GET", "POST"])
@admin_required
def purchase_admin():
    if request.method == "POST":
        try:
            pid = int(request.form.get("product_id", ""))
            qty = int(request.form.get("qty", "1"))
            price_raw = request.form.get("unit_price", "").strip()
            unit_price = float(price_raw) if price_raw else None
            discount = _money(request.form.get("discount"))
            if qty < 1 or qty > 999 or (unit_price is not None and not (0 <= unit_price <= 10_000_000)):
                raise ValueError()
        except ValueError:
            flash("بيانات عملية الشراء غير صحيحة.", "error")
            return redirect(url_for("purchase_admin"))
        customer = request.form.get("customer_name", "").strip()[:100]
        phone = request.form.get("phone", "").strip()[:25]
        note = request.form.get("note", "").strip()[:300]
        with db() as con:
            p = con.execute("SELECT id, name, price, stock FROM products WHERE id=?", (pid,)).fetchone()
            if not p:
                flash("المنتج غير موجود.", "error")
                return redirect(url_for("purchase_admin"))
            if unit_price is None:
                unit_price = p["price"]
            if discount > unit_price * qty:
                flash("الخصم أكبر من إجمالي السعر.", "error")
                return redirect(url_for("purchase_admin"))
            net_total = unit_price * qty - discount
            # Atomic stock deduction: fails if the stock is not enough
            cur = con.execute("UPDATE products SET stock=stock-? WHERE id=? AND stock>=?", (qty, pid, qty))
            if cur.rowcount == 0:
                flash(f"الكمية غير متاحة: المتبقي من «{p['name']}» {p['stock']} فقط.", "error")
                return redirect(url_for("purchase_admin"))
            sale_cur = con.execute("INSERT INTO store_sales(product_id,product_name,qty,unit_price,discount,total,customer_name,phone,note) VALUES(?,?,?,?,?,?,?,?,?)",
                                   (pid, p["name"], qty, unit_price, discount, net_total, customer, phone, note))
            log_event(con, "store", "sale", sale_cur.lastrowid,
                      f"بيع من المحل #{sale_cur.lastrowid}: {p['name']} × {qty} بسعر {unit_price:.2f}"
                      + (f" — خصم {discount:.2f}" if discount else "") + (f" — الزبون: {customer}" if customer else ""),
                      net_total, 1, [{"name": p["name"], "qty": qty, "amount": net_total}],
                      meta={"customer": customer, "phone": phone, "note": note, "product": p["name"], "qty": qty,
                            "unit_price": unit_price, "discount": discount, "total": net_total})
        flash(f"تم تسجيل بيع {qty} × «{p['name']}» بصافي {net_total:.2f} ج.م (خصم {discount:.2f}) وخصم الكمية من المخزن.", "success")
        return redirect(url_for("purchase_admin"))
    with db() as con:
        products = con.execute("SELECT id, name, category, price, stock FROM products ORDER BY name").fetchall()
        sales = con.execute("SELECT * FROM store_sales ORDER BY id DESC LIMIT 50").fetchall()
    return render_template("purchase.html", products=products, sales=sales)

@app.route("/admin/purchase/<int:sid>/delete", methods=["POST"])
@admin_required
def delete_store_sale(sid):
    with db() as con:
        s = con.execute("SELECT * FROM store_sales WHERE id=?", (sid,)).fetchone()
        if not s:
            abort(404)
        if s["product_id"] is not None:
            con.execute("UPDATE products SET stock=stock+? WHERE id=?", (s["qty"], s["product_id"]))
        log_event(con, "store", "delete", sid,
                  f"حذف بيع من المحل #{sid}: {s['product_name']} × {s['qty']} بصافي {s['total']:.2f}"
                  + (f" — الزبون: {s['customer_name']}" if s["customer_name"] else "") + " — رجعت الكمية للمخزن",
                  s["total"], 0, [{"name": s["product_name"], "qty": s["qty"], "amount": s["total"]}],
                  meta={"customer": s["customer_name"], "phone": s["phone"], "note": s["note"], "product": s["product_name"], "qty": s["qty"],
                        "unit_price": s["unit_price"], "discount": s["discount"], "total": s["total"]})
        con.execute("DELETE FROM store_sales WHERE id=?", (sid,))
    flash("تم حذف عملية البيع وإرجاع الكمية للمخزن.", "success")
    return redirect(url_for("purchase_admin"))

# Every pound that actually came in: completed online orders + in-store sales + delivered repairs (with a recorded cost)
LEDGER_SQL = """
SELECT 'order' AS kind, id, 'طلب أونلاين #' || id || ' — ' || customer_name AS descr, total AS amount,
       COALESCE(completed_at, created_at) AS at FROM orders WHERE status='مكتمل'
UNION ALL
SELECT 'store', id, 'بيع من المحل #' || id || ' — ' || product_name || ' × ' || qty, total, created_at FROM store_sales
UNION ALL
SELECT 'repair', id, 'صيانة #' || id || ' — ' || customer_name || ' (' || device || ')', (price - discount),
       COALESCE(completed_at, created_at) FROM service_requests WHERE status='تم التسليم' AND price-discount>0
"""

def _cairo_period_starts():
    """Start of today and of this month in Cairo time, as UTC strings (the format stored in the database).
    Today's sales therefore reset at 12:00 AM Cairo time every day, whatever the server's own time zone is."""
    from datetime import datetime, timezone, timedelta
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Africa/Cairo")
    except Exception:
        tz = timezone(timedelta(hours=2))
    now = datetime.now(tz)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)
    fmt = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return fmt(day), fmt(month)

@app.route("/admin/sales")
@admin_required
def sales_admin():
    with db() as con:
        def one(sql):
            return con.execute(sql).fetchone()[0]
        online = one("SELECT COALESCE(SUM(total),0) FROM orders WHERE status='مكتمل'")
        pending = one("SELECT COALESCE(SUM(total),0) FROM orders WHERE status IN ('مؤكد','قيد التجهيز')")
        store = one("SELECT COALESCE(SUM(total),0) FROM store_sales")
        repair = one("SELECT COALESCE(SUM(price-discount),0) FROM service_requests WHERE status='تم التسليم'")
        unpriced = one("SELECT COUNT(*) FROM service_requests WHERE status='تم التسليم' AND price<=0")
        day_start, month_start = _cairo_period_starts()
        today = con.execute(f"SELECT COALESCE(SUM(amount),0) FROM ({LEDGER_SQL}) WHERE at >= ?", (day_start,)).fetchone()[0]
        month = con.execute(f"SELECT COALESCE(SUM(amount),0) FROM ({LEDGER_SQL}) WHERE at >= ?", (month_start,)).fetchone()[0]
        ledger = con.execute(f"SELECT * FROM ({LEDGER_SQL}) ORDER BY at DESC LIMIT 200").fetchall()
    totals = {"online": online, "pending": pending, "store": store, "repair": repair,
              "grand": online + store + repair, "today": today, "month": month, "unpriced": unpriced}
    return render_template("sales.html", totals=totals, ledger=ledger)

KIND_LABELS = {"store": "بيع من المحل", "order": "طلب من الموقع", "service": "صيانة", "product": "منتج"}
ACTION_LABELS = {"sale": "بيع", "new": "جديد", "status": "تغيير حالة", "completed": "اكتمل", "delete": "حذف",
                 "add": "إضافة", "edit": "تعديل", "price": "تسعير"}

# Labels of the fields shown in a log entry's details panel (in display order)
META_LABELS = [("customer", "الزبون"), ("phone", "الهاتف"), ("product", "المنتج"), ("qty", "الكمية"),
               ("unit_price", "سعر القطعة"), ("discount", "الخصم"), ("total", "الصافي"),
               ("device", "الجهاز"), ("issue", "وصف العطل"), ("price", "التكلفة"),
               ("status", "الحالة وقت التسجيل"), ("status_now", "الحالة الحالية")]
META_MONEY = {"unit_price", "discount", "total", "price"}

def _live_meta(con, kind, ref_id):
    """Current data of the record a log entry points to (empty if the record no longer exists).
    Used to complete older entries that were written before details were saved with them."""
    if ref_id is None:
        return {}
    if kind == "store":
        s = con.execute("SELECT * FROM store_sales WHERE id=?", (ref_id,)).fetchone()
        if s:
            return {"customer": s["customer_name"], "phone": s["phone"], "note": s["note"], "product": s["product_name"],
                    "qty": s["qty"], "unit_price": s["unit_price"], "discount": s["discount"], "total": s["total"]}
    elif kind == "order":
        o = con.execute("SELECT customer_name, phone, status, total FROM orders WHERE id=?", (ref_id,)).fetchone()
        if o:
            return {"customer": o["customer_name"], "phone": o["phone"], "status": o["status"], "total": o["total"]}
    elif kind == "service":
        v = con.execute("SELECT customer_name, phone, device, issue, status, price, discount FROM service_requests WHERE id=?", (ref_id,)).fetchone()
        if v:
            return {"customer": v["customer_name"], "phone": v["phone"], "device": v["device"], "issue": v["issue"],
                    "status": v["status"], "price": v["price"], "discount": v["discount"]}
    return {}

def _event_meta(con, r):
    """Details panel data for one log entry: the snapshot saved with the entry (wins) completed with the record's current data."""
    try:
        saved = json.loads(r["meta_json"] or "{}")
    except (ValueError, TypeError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    live = _live_meta(con, r["kind"], r["ref_id"])
    exists = bool(live)
    if "status" in live:
        live["status_now"] = live.pop("status")
    merged = {**live, **saved}
    fields = []
    for key, label in META_LABELS:
        if key not in merged:
            continue
        v = merged[key]
        if key in META_MONEY and v not in (None, ""):
            try:
                v = f"{float(v):.2f} ج.م"
            except (TypeError, ValueError):
                pass
        fields.append((label, v if v not in (None, "") else "—"))
    items = []
    if r["kind"] != "store":  # for in-store sales the fields above already describe the single item
        try:
            for i in json.loads(r["items_json"] or "[]"):
                items.append({"name": str(i.get("name", "")), "qty": i.get("qty", 0), "amount": float(i.get("amount", 0) or 0)})
        except (ValueError, TypeError, AttributeError):
            items = []
    invoice = ""
    if exists and r["kind"] in ("store", "order", "service") and r["action"] != "delete":
        invoice = f"/admin/invoice/{r['kind']}/{r['ref_id']}?print=1"
    return {"fields": fields, "items": items, "invoice": invoice,
            "note": str(merged.get("note") or "") if r["kind"] == "store" else None,
            "search": " ".join(str(v) for v in merged.values())}

def _cairo_tz():
    from datetime import timezone, timedelta
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Africa/Cairo")
    except Exception:
        return timezone(timedelta(hours=2))

@app.route("/admin/log")
@admin_required
def activity_log_admin():
    """Permanent day-by-day history: what was sold, which orders/repairs came in, what was deleted or changed."""
    from datetime import datetime, timedelta, timezone
    tz = _cairo_tz()
    today = datetime.now(tz).date()
    try:
        day = datetime.strptime(request.args.get("date", ""), "%Y-%m-%d").date()
    except ValueError:
        day = today
    kind = request.args.get("kind", "all")
    q = request.args.get("q", "").strip()[:100]
    to_utc = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    start_dt = datetime(day.year, day.month, day.day, tzinfo=tz)
    start, end = to_utc(start_dt), to_utc(start_dt + timedelta(days=1))
    with db() as con:
        day_rows = con.execute("SELECT * FROM activity_log WHERE created_at >= ? AND created_at < ? ORDER BY id DESC", (start, end)).fetchall()
        extras = {r["id"]: _event_meta(con, r) for r in day_rows}

    # Day summary (always for the whole day, ignoring the filters below)
    # A deleted in-store sale reverses income that was counted when it was sold, so it is subtracted
    # (same rule as the total-sales page, which no longer sees the deleted row).
    def _reversal(r):
        return r["kind"] == "store" and r["action"] == "delete"
    sold = {}
    for r in day_rows:
        if r["income"] or _reversal(r):
            sign = 1 if r["income"] else -1
            try:
                for it in json.loads(r["items_json"] or "[]"):
                    s = sold.setdefault(it.get("name", ""), {"name": it.get("name", ""), "qty": 0, "amount": 0.0})
                    s["qty"] += sign * int(it.get("qty", 0))
                    s["amount"] += sign * float(it.get("amount", 0))
            except (ValueError, TypeError):
                pass
    sold = {k: v for k, v in sold.items() if v["qty"] != 0 or abs(v["amount"]) > 0.004}
    deleted = [r for r in day_rows if r["action"] == "delete"]
    summary = {"events": len(day_rows),
               "income": sum(r["amount"] for r in day_rows if r["income"]) - sum(r["amount"] for r in day_rows if _reversal(r)),
               "reversed": sum(r["amount"] for r in day_rows if _reversal(r)),
               "deleted": len(deleted),
               "deleted_amount": sum(r["amount"] for r in deleted),
               "unpaid_deleted": sum(r["amount"] for r in deleted if not _reversal(r))}

    events = []
    for r in day_rows:
        ex = extras[r["id"]]
        if (kind != "all" and r["kind"] != kind) or (q and q.lower() not in (r["details"] + " " + ex["search"]).lower()):
            continue
        date_s, time_s = _local_dt(r["created_at"])
        events.append({"id": r["id"], "date": date_s, "time": time_s, "kind": KIND_LABELS.get(r["kind"], r["kind"]),
                       "action": ACTION_LABELS.get(r["action"], r["action"]), "details": r["details"],
                       "amount": r["amount"], "income": r["income"], "is_delete": r["action"] == "delete",
                       "fields": ex["fields"], "note": ex["note"], "lines": ex["items"], "invoice": ex["invoice"]})
    return render_template("log.html", day=day.isoformat(), prev_day=(day - timedelta(days=1)).isoformat(),
                           next_day=(day + timedelta(days=1)).isoformat(), is_today=(day == today), kind=kind, q=q,
                           kinds=KIND_LABELS, events=events, summary=summary,
                           sold=sorted(sold.values(), key=lambda s: -s["amount"]))

SHOP_NAME = "Apple Family"

def _local_dt(ts):
    """Stored timestamps are UTC; return (date, time) in Cairo time for the invoice."""
    from datetime import datetime, timezone, timedelta
    try:
        dt = datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return "", ""
    try:
        from zoneinfo import ZoneInfo
        dt = dt.astimezone(ZoneInfo("Africa/Cairo"))
    except Exception:
        dt = dt.astimezone(timezone(timedelta(hours=2)))
    return dt.strftime("%Y-%m-%d"), _time12(dt)

def _time12(dt):
    """12-hour clock with Arabic am/pm markers, e.g. 10:05 م (no platform-specific strftime flags)."""
    h = dt.hour % 12 or 12
    return f"{h}:{dt.minute:02d} {'ص' if dt.hour < 12 else 'م'}"

@app.template_filter("cairo")
def cairo_filter(ts):
    """Jinja filter: stored UTC timestamp -> 'YYYY-MM-DD 10:05 م' in Cairo time ('—' when empty)."""
    if not ts:
        return "—"
    d, t = _local_dt(ts)
    return f"{d} {t}" if d else str(ts)

@app.route("/admin/invoice/<kind>/<int:rid>")
@admin_required
def invoice(kind, rid):
    """Printable receipt (thermal-printer width) for an in-store sale, an online order or a repair."""
    with db() as con:
        if kind == "store":
            r = con.execute("SELECT * FROM store_sales WHERE id=?", (rid,)).fetchone()
            if not r:
                abort(404)
            items = [{"name": r["product_name"], "qty": r["qty"], "unit": r["unit_price"], "sub": r["unit_price"] * r["qty"]}]
            inv = {"title": f"فاتورة بيع #{rid}", "ts": r["created_at"], "customer": r["customer_name"],
                   "phone": r["phone"], "discount": r["discount"], "total": r["total"]}
        elif kind == "order":
            r = con.execute("SELECT * FROM orders WHERE id=?", (rid,)).fetchone()
            if not r:
                abort(404)
            items = [{"name": it.get("name", ""), "qty": it.get("qty", 1), "unit": it.get("price", 0),
                      "sub": it.get("subtotal", 0)} for it in json.loads(r["items_json"] or "[]")]
            inv = {"title": f"فاتورة طلب #{rid}", "ts": r["created_at"], "customer": r["customer_name"],
                   "phone": r["phone"], "discount": 0, "total": r["total"]}
        elif kind == "service":
            r = con.execute("SELECT * FROM service_requests WHERE id=?", (rid,)).fetchone()
            if not r:
                abort(404)
            items = [{"name": f"صيانة: {r['device']}", "qty": 1, "unit": r["price"], "sub": r["price"]}]
            inv = {"title": f"فاتورة صيانة #{rid}", "ts": r["completed_at"] or r["created_at"], "customer": r["customer_name"],
                   "phone": r["phone"], "discount": r["discount"], "total": r["price"] - r["discount"]}
        else:
            abort(404)
    inv["date"], inv["time"] = _local_dt(inv["ts"])
    inv["subtotal"] = sum(i["sub"] for i in items)
    return render_template("invoice.html", inv=inv, items=items, shop_name=SHOP_NAME)

@app.errorhandler(413)
def too_large(_):
    flash("حجم الصورة أكبر من 8 ميجابايت.", "error")
    return redirect(url_for("products_admin"))

init_db()

if __name__ == "__main__":
    app.run(debug=True)
