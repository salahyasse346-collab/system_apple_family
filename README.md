# 🍎 Apple Family

**A full-stack store, point-of-sale and repair-service management system for a phone & accessories shop — built with Flask and SQLite. Arabic (RTL) storefront with WhatsApp checkout, plus a protected admin dashboard for inventory, in-store sales, repairs, daily sales history and printable receipts.**

> نظام متكامل لإدارة متجر هواتف وإكسسوارات وخدمات صيانة، مبني بـ Flask و SQLite: متجر بواجهة عربية وطلب عبر واتساب، ولوحة تحكم للإدارة فيها المخزون والبيع من المحل والصيانة وسجل المبيعات اليومي والفواتير.

---

## Table of contents

1. [Overview](#overview)
2. [Features](#features)
3. [Tech stack](#tech-stack)
4. [Project structure](#project-structure)
5. [Getting started](#getting-started)
6. [Configuration](#configuration)
7. [Routes](#routes)
8. [Business rules](#business-rules)
9. [Database schema](#database-schema)
10. [Receipts / thermal printing](#receipts--thermal-printing)
11. [Resetting the data](#resetting-the-data)
12. [Front-end notes](#front-end-notes)
13. [Security notes](#security-notes)
14. [Before you push to GitHub](#before-you-push-to-github)
15. [Production notes](#production-notes)
16. [Roadmap](#roadmap)
17. [Author](#author)
18. [License](#license)
19. [نبذة بالعربي](#-نبذة-بالعربي)

---

## Overview

Apple Family has two sides:

- **Customer storefront** — browse products by category, add items to a cart, and send the order straight to the store owner on WhatsApp. Customers can also submit device repair requests.
- **Admin dashboard** — one login-protected panel to manage products and stock, record walk-in (in-store) purchases, track online orders and repair tickets, see total sales, browse a permanent day-by-day sales log, and print receipts.

Every online order and repair request is saved in the database *and* delivered to the store's WhatsApp as a pre-filled message, so nothing gets lost. The admin can also create repair tickets and in-store sales directly, so **every sale — online or at the counter — ends up in one system with one total**.

## Features

### Storefront (public)
- Responsive Arabic (RTL) landing page with an optional looping hero video background
- "About" intro card and a repair section on the same page
- Product catalog with live category filters (chips scroll sideways on phones)
- Simple product cards: fixed 4:3 image frame (image fills the frame), category, name, 2-line description, price, stock, add-to-cart button
- Client-side shopping cart (saved in the browser's `localStorage`), quantity limited to the available stock
- **Add-to-cart feedback animation:** the button turns green with "✓ تمت الإضافة", a cart icon flies to the cart button which bounces and its counter pops (reduced-motion users get only the bounce)
- One-click checkout via WhatsApp (`wa.me` link with the full order summary)
- Repair-request form (device + issue description) that also opens WhatsApp
- Real-time stock validation — out-of-stock or hidden items can't be ordered (validated again on the server)
- Layout tuned for desktop, tablet (≤ 900 px) and phone (≤ 600 px): full-screen hero, fluid typography, adaptive product grid, bottom-sheet cart on phones
- Developer credit badge at the bottom of the footer linking to the author's portfolio

### Admin dashboard (`/admin`)

| Section (sidebar) | What it does |
|---|---|
| **نظرة عامة** (Overview) | Totals: products, orders, repair requests, low-stock count (stock ≤ 3); latest orders and repairs |
| **المنتجات** (Products) | Read-only overview of every product with a **search box** (name or category). Selecting a product shows: remaining stock, pieces sold (online + in-store), pieces reserved by new online orders, total pieces received, and revenue from the product |
| **طلب شراء** (Purchase) | Record a **walk-in customer's purchase** from the admin side: searchable product picker (list opens on click, selecting fills price automatically), quantity, editable unit price, **discount**, optional customer name / phone / note, live net total. Deducts stock immediately. Last 50 in-store sales listed with *Invoice* and *Delete* (delete restores the stock) |
| **إجمالي المبيعات** (Total sales) | Grand total, today's sales, this month's sales, and a breakdown by source (completed online orders, in-store sales, delivered repairs) + a ledger of every money-in entry |
| **سجل المبيعات** (Sales log) | **Permanent** day-by-day history of everything that happened — see [Sales log](#sales-log-permanent-activity-history) |
| **إدارة المنتجات والمخزون** (Manage products & stock) | Add / edit / delete products: name, category, price, stock, description, active toggle, image upload |
| **الطلبات** (Orders) | Online order workflow with sections, counts and totals |
| **طلبات الصيانة** (Repairs) | Add repair tickets from the admin side, set cost and discount, follow the workflow, protected completed history |

### Sales log (permanent activity history)
- Every action is appended to an `activity_log` table **with its details and time**: online orders (new, status changes, completion, deletion), in-store sales (sale, deletion), repair tickets (new, added by admin, price set, status changes, delivery, deletion) and product changes (add, edit, delete).
- Browse by **day** (date picker, previous / next day, "today" button), **search** inside the day's details (customer, product, ticket number…), and **filter by type** (in-store sale, online order, repair, product).
- Day summary: number of events, income of the day, number of deletions and the value of what was deleted; a table of **what was sold that day** (item, quantity, amount); a timeline where deletions are highlighted in red.
- The log is **permanent**: SQLite triggers block `UPDATE` and `DELETE` on it. Resetting "today's sales", deleting an order or deleting a product never removes its history.
- Days are calculated in **Cairo time** (`Africa/Cairo`); timestamps are stored in UTC.
- On the first run with this feature, sales that already existed are copied into the log (back-fill).

### Money rules at a glance
- **Online orders** count as sales when they reach **Completed**.
- **In-store sales** count as soon as they are recorded.
- **Repairs** count when they reach **Delivered**, using `cost − discount`.
- Discounts are **fixed amounts in EGP** (not percentages) and are subtracted from the line total (store sale) or the repair cost.
- Confirmed-but-not-completed online orders are shown as a note and are **not** counted in the total until completed.
- "Today" resets automatically at **12:00 AM Cairo time**; the month resets on the 1st.

### Data integrity
- Stock is deducted automatically when an online order is placed or an in-store sale is recorded (the in-store deduction is a single atomic `UPDATE … WHERE stock >= qty`, so stock can never go negative)
- Cancelling an order **restores stock once** (guarded against double restoration); re-activating a cancelled order re-checks stock first
- Deleting an unfinished order releases its reserved stock; deleting an in-store sale returns the pieces to stock
- **Completed history is immutable:** completed orders and delivered repair requests can't be edited or deleted — enforced in the app *and* by SQLite triggers. A delivered repair's price and discount are locked as well
- In-store sales keep a *snapshot* of the product name, so records stay readable after a product is deleted
- All queries use parameterized statements; uploaded filenames are sanitized and randomized

## Tech stack

| Layer       | Technology                                            |
|-------------|-------------------------------------------------------|
| Backend     | Python 3.12, Flask 3.1                                |
| Database    | SQLite (auto-created, auto-migrated, trigger-protected) |
| Frontend    | Jinja2 templates, HTML5, CSS3, vanilla JavaScript (no framework, no build step) |
| Fonts       | Cairo (Google Fonts)                                  |
| Security    | Werkzeug password hashing (scrypt), session auth      |
| Integration | WhatsApp Click-to-Chat                                |

The only Python dependency is Flask (`requirements.txt`).

## Project structure

```
apple_family/
├── app.py                  # Flask app: routes, DB setup, migrations, triggers, activity log
├── reset_data.py           # One-off script: back up the DB and wipe all store data
├── requirements.txt
├── README.md
├── .gitignore
├── templates/
│   ├── base.html           # Public layout
│   ├── index.html          # Storefront (hero, products, repair form, footer, cart modal)
│   ├── login.html          # Admin login
│   ├── admin_base.html     # Admin layout + sidebar
│   ├── admin.html          # Overview
│   ├── inventory.html      # Products overview + search + per-product details
│   ├── purchase.html       # In-store purchase form + recent in-store sales
│   ├── sales.html          # Total sales + ledger
│   ├── log.html            # Sales log (day-by-day history)
│   ├── products.html       # Add / edit / delete products
│   ├── orders.html         # Online orders
│   ├── services.html       # Repair tickets (add form, cost / discount)
│   └── invoice.html        # Printable receipt (thermal width)
├── static/
│   ├── css/style.css       # All styling (dark blue theme, responsive rules)
│   ├── js/
│   │   ├── store.js            # Cart, filters, checkout, repair form, add-to-cart animation
│   │   ├── admin.js            # Product form helpers
│   │   ├── admin-actions.js    # AJAX delete with confirmation
│   │   ├── inventory.js        # Product search + details panel
│   │   └── purchase.js         # Product picker, auto price, live total
│   ├── video/              # optional hero.mp4 (not tracked in git)
│   └── uploads/            # product images (created automatically, not tracked)
└── instance/               # created automatically, not tracked
    ├── apple_family.db     # SQLite database
    └── backups/            # backups made by reset_data.py
```

## Getting started

### 1. Clone and set up

```bash
git clone https://github.com/<your-username>/apple-family.git
cd apple-family

python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

pip install -r requirements.txt
```

### 2. Set the admin password and secret key

Secrets are **never stored in the source code**. Provide them as environment variables.

Linux / macOS:

```bash
export ADMIN_PASSWORD_HASH="$(python -c "from werkzeug.security import generate_password_hash as g; print(g('your-strong-password'))")"
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

Windows (PowerShell):

```powershell
$env:ADMIN_PASSWORD_HASH = python -c "from werkzeug.security import generate_password_hash as g; print(g('your-strong-password'))"
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
```

> If you paste a hash manually on Linux/macOS, wrap it in **single quotes** (`export ADMIN_PASSWORD_HASH='scrypt:...'`) because it contains `$` characters.

If `ADMIN_PASSWORD_HASH` is not set and no admin exists yet, the app starts but prints a warning and nobody can log in to the admin panel. When the variable *is* set, the admin row is created / updated on every start and any other admin accounts are removed.

If `SECRET_KEY` is not set a random key is generated on every start, which logs everyone out each time the server restarts.

### 3. Run

```bash
python app.py
```

Then open:
- Storefront: <http://127.0.0.1:5000/>
- Admin panel: <http://127.0.0.1:5000/admin/login>

On first run the database and the `instance/` and `static/uploads/` folders are created automatically. The store starts **empty** — add your products from **إدارة المنتجات والمخزون**. To get six sample products for a demo, start once with:

```bash
APPLE_FAMILY_SEED_SAMPLES=1 python app.py        # PowerShell: $env:APPLE_FAMILY_SEED_SAMPLES=1; python app.py
```

(samples are only inserted when the products table is empty).

> **Optional:** drop a video at `static/video/hero.mp4` to enable the animated background.

## Configuration

### Environment variables

| Variable                    | Purpose                                                              |
|-----------------------------|----------------------------------------------------------------------|
| `ADMIN_PASSWORD_HASH`       | Hash of the admin password (required for the first login)            |
| `SECRET_KEY`                | Session signing key — set it, especially in production               |
| `APPLE_FAMILY_SEED_SAMPLES` | Set to `1` to insert sample products when the products table is empty |

### Values that live in the code

| Where                              | Setting           | Purpose                                                        |
|------------------------------------|-------------------|----------------------------------------------------------------|
| `app.py`                           | `WHATSAPP_NUMBER` | Store WhatsApp number, country code + digits (e.g. `20xxxxxxxxxx`). The shipped value is a placeholder — change it |
| `app.py`                           | `ADMIN_USERNAME`  | Admin login name (default `salah`)                             |
| `app.py`                           | `SHOP_NAME`       | Name printed on receipts (default `Apple Family`)              |
| `app.py`                           | `ALLOWED_EXTENSIONS` | Allowed image types: png, jpg, jpeg, webp, gif              |
| `app.py`                           | `MAX_CONTENT_LENGTH` | Max upload size, 8 MB                                       |
| `templates/index.html`             | footer            | Store contact phone and the developer credit link              |
| `templates/invoice.html`           | `--w`             | Receipt paper width (`80mm` by default, `58mm` for narrow rolls) |

## Routes

### Public

| Method | Path           | Description                                                   |
|--------|----------------|---------------------------------------------------------------|
| GET    | `/`            | Storefront (only products marked active are shown)            |
| POST   | `/api/order`   | Create an online order (JSON: name, phone, items). Validates stock, deducts it, logs the event, returns the WhatsApp URL |
| POST   | `/api/service` | Create a repair request (JSON: name, phone, device, issue), returns the WhatsApp URL |

### Admin (all require login except `/admin/login`)

| Method   | Path                              | Description                                         |
|----------|-----------------------------------|-----------------------------------------------------|
| GET/POST | `/admin/login`                    | Login                                               |
| POST     | `/admin/logout`                   | Logout                                              |
| GET      | `/admin`                          | Overview                                            |
| GET      | `/admin/inventory`                | Products overview with search and details           |
| GET/POST | `/admin/purchase`                 | In-store purchase form / record a sale              |
| POST     | `/admin/purchase/<id>/delete`     | Delete an in-store sale and restore its stock       |
| GET      | `/admin/sales`                    | Total sales                                         |
| GET      | `/admin/log`                      | Sales log. Query: `date=YYYY-MM-DD`, `kind` (`store`, `order`, `service`, `product` or `all`), `q=text` |
| GET      | `/admin/products`                 | Manage products & stock                             |
| POST     | `/admin/products/save`            | Create or update a product (multipart, image upload) |
| POST     | `/admin/products/<id>/delete`     | Delete a product                                    |
| GET      | `/admin/orders`                   | Orders. Query: `section` (`review`, `confirmed`, `cancelled`, `completed` or `all`) |
| POST     | `/admin/orders/<id>/status`       | Change an order's status                            |
| POST     | `/admin/orders/<id>/delete`       | Delete an order (not allowed once completed)        |
| GET      | `/admin/services`                 | Repair tickets. Query: `section` (`review`, `progress`, `cancelled`, `completed` or `all`) |
| POST     | `/admin/services/add`             | Add a repair ticket from the admin side             |
| POST     | `/admin/services/<id>/status`     | Change a repair's status                            |
| POST     | `/admin/services/<id>/price`      | Set cost and discount                               |
| POST     | `/admin/services/<id>/delete`     | Delete a repair (not allowed once delivered)        |
| GET      | `/admin/invoice/<kind>/<id>`      | Receipt. `kind` = `store`, `order` or `service`. Add `?print=1` to open the print dialog automatically |

## Business rules

### Online orders

```
New (جديد) → Confirmed (مؤكد) → In preparation (قيد التجهيز) → Completed (مكتمل)
                  └────────────────────→ Cancelled (ملغي)
```

- Stock is deducted when the customer places the order (so a new order *reserves* its quantities).
- A confirmed order can't go back to *New*.
- Cancelling returns the quantities to stock exactly once. Re-activating a cancelled order checks that stock is sufficient and deducts it again.
- **Completed** orders go to the protected completed history: no status change, no deletion.

### Repair tickets

```
New (جديد) → Under inspection (قيد الفحص) → Waiting for part (بانتظار قطعة غيار) → Repaired (تم الإصلاح) → Delivered (تم التسليم)
                                                     └──────────────→ Cancelled (ملغي)
```

- The admin can add a ticket directly (customer, phone, device, issue, optional cost / discount, status).
- A ticket can't be marked **Delivered** unless a cost greater than zero is set, because the price becomes final once delivered.
- Discount must be ≤ cost. Net price = `cost − discount`.
- A delivered ticket is locked (status, price and discount) and can't be deleted.

### In-store purchases

- Choose a product (search by name or category), quantity (1–999), optional custom unit price (defaults to the product price) and a fixed discount (≤ unit price × quantity).
- `net total = unit price × quantity − discount`.
- Rejected if the requested quantity exceeds the available stock; otherwise stock is deducted atomically.
- Deleting a sale returns the quantity to stock and is written to the sales log.

### How the totals are calculated

```
Grand total = Σ orders.total            (status = Completed)
            + Σ store_sales.total       (net of discount)
            + Σ (service_requests.price − discount)   (status = Delivered)
```

Nothing is stored as a running total; the page recomputes it from the source tables every time, so it can never drift out of sync. *Today* and *this month* use the Cairo-time day / month start.

### Product statistics (Products page)

| Field    | Meaning |
|----------|---------|
| Remaining | `products.stock` |
| Sold      | pieces in confirmed / in-preparation / completed online orders + pieces sold in-store |
| Reserved  | pieces in *new* online orders (already taken out of stock, not yet reviewed) |
| Received  | remaining + sold + reserved |
| Revenue   | completed online orders + in-store sales of that product |

## Database schema

SQLite file: `instance/apple_family.db`. Created and migrated automatically by `init_db()` on startup (missing columns are added with `ALTER TABLE`).

| Table              | Main columns |
|--------------------|--------------|
| `admins`           | `username`, `password_hash` |
| `products`         | `name`, `category`, `description`, `price`, `stock`, `image`, `active`, `created_at` |
| `orders`           | `customer_name`, `phone`, `items_json` (snapshot of the items), `total`, `status`, `created_at`, `confirmed_at`, `completed_at`, `stock_restored` |
| `service_requests` | `customer_name`, `phone`, `device`, `issue`, `status`, `created_at`, `completed_at`, `price`, `discount` |
| `store_sales`      | `product_id`, `product_name` (snapshot), `qty`, `unit_price`, `discount`, `total` (net), `customer_name`, `phone`, `note`, `created_at` |
| `activity_log`     | `created_at`, `kind` (store / order / service / product), `action`, `ref_id`, `details`, `amount`, `income` (0/1), `items_json` |

All timestamps are stored in **UTC** and converted to Cairo time for display and for the daily / monthly cut-offs.

### Triggers (integrity enforced by the database itself)

| Trigger | Effect |
|---------|--------|
| `protect_completed_orders_delete` / `_update` | Completed orders can't be deleted; their status and completion time can't change |
| `protect_completed_services_delete` / `_update` | Delivered repairs can't be deleted; their status and completion time can't change |
| `protect_completed_services_money` | A delivered repair's price and discount can't change |
| `protect_activity_log_delete` / `_update` | The sales log can't be edited or deleted |

## Receipts / thermal printing

Each in-store sale, online order and repair has a **فاتورة** (Invoice) button that opens `/admin/invoice/<kind>/<id>?print=1` in a new tab. The receipt shows the shop name, receipt title and number, **date and time (Cairo)**, customer name and phone when available, item / quantity / amount, subtotal and **discount** (when there is one) and the final total.

It is a normal web page styled for a thermal roll (`@page { size: 80mm auto; margin: 0 }`), so it prints through the operating system's printer driver:

1. Install the thermal printer's driver and make sure it prints a test page (on Linux: CUPS at `http://localhost:631`).
2. Set the paper size to 80 mm (or 58 mm and change `--w` in `templates/invoice.html`).
3. In the browser's print dialog choose the printer and turn off *Headers and footers*.
4. Optional one-click printing: start Chrome / Chromium with `--kiosk-printing` and make the thermal printer the default printer.

Direct ESC/POS printing (e.g. with `python-escpos`) is not implemented — Arabic text needs to be rendered as an image there.

## Resetting the data

To start using the system for real after testing, wipe the test data with the included script (**stop the server first**):

```bash
python reset_data.py          # asks for confirmation
python reset_data.py --yes    # no prompt
```

What it does:
- Makes a timestamped **backup** first: `instance/backups/apple_family_YYYYMMDD_HHMMSS.db`
- Deletes all orders, in-store sales, repair tickets, products **and the sales log**
- Keeps the admin account
- Resets the ID counters so numbering starts again from #1
- Temporarily drops the protection triggers so the delete can happen — the app recreates them on the next start
- Does not touch uploaded images in `static/uploads/` (delete them manually if you want)

Customers' carts live in their browser's `localStorage` (`appleFamilyCart`); after a reset, clear site data in your own browser if you see products that no longer exist in the cart.

## Front-end notes

- **Theme:** dark blue palette defined as CSS variables in `static/css/style.css`; later sections of the file intentionally override earlier ones (the file is layered, newest rules last).
- **Responsive breakpoints:** 900 px (tablet, single-column sections) and 600 px (phone: two-row header, full-width hero buttons, horizontally scrolling category chips, 16 px inputs to avoid iOS zoom, bottom-sheet cart). Very wide screens (≥ 1500 px) use a slightly wider container.
- **Cart:** stored in `localStorage` under `appleFamilyCart`; the server re-validates prices and stock when the order is created, so a tampered cart can't change prices.
- **Admin product picker:** the in-store purchase page replaces a plain `<select>` with a searchable list; the real `<select>` stays in the form as the value that is submitted.
- **Accessibility:** `prefers-reduced-motion` is respected, focus outlines are kept, buttons have labels.
- The page loads the **Cairo** font from Google Fonts; offline it falls back to the system sans-serif.

## Security notes

- Passwords are stored only as scrypt hashes; the hash is read from an environment variable, not from the source code.
- Session cookies are `HttpOnly` and `SameSite=Lax`.
- SQL is parameterized everywhere (the few f-strings in SQL only interpolate internal constants, never user input).
- Uploads: extension whitelist, `secure_filename`, random prefix, 8 MB limit.
- Prices and stock are always taken from the database on the server, never from the client.
- **Not implemented yet:** CSRF tokens on admin forms, login rate-limiting, multi-user roles. Keep the admin panel on a private network or behind HTTPS and a strong password until they are added.

## Before you push to GitHub

- [ ] `.gitignore` already excludes the database (`instance/*.db`), backups (`instance/backups/`), uploaded images (`static/uploads/*`), the hero video, virtual environments and `.env` — double-check with `git status` that none of them appears.
- [ ] Never commit a real `ADMIN_PASSWORD_HASH` or `SECRET_KEY`.
- [ ] Replace the placeholder `WHATSAPP_NUMBER` in `app.py` with the real number (or keep the placeholder in the public repo and set the real one locally).
- [ ] The footer in `templates/index.html` shows the shop's contact phone number — remove or change it if you don't want it public in the repo.
- [ ] Add a `LICENSE` file (the README's License section assumes MIT, and links to `LICENSE`).

## Production notes

- `app.run(debug=True)` is for development only — run behind a WSGI server such as Gunicorn (`gunicorn app:app`) and turn debug off.
- Serve over HTTPS and set `SESSION_COOKIE_SECURE=True`.
- Always set `SECRET_KEY` so sessions survive restarts.
- Back up `instance/apple_family.db` regularly (it contains orders, customers' phone numbers and the sales log).
- SQLite is fine for a single shop; run a single worker process or move to PostgreSQL if you ever need several.

## Roadmap

- [x] Online orders, repair tickets and in-store sales in one system
- [x] Inventory view with per-product sold / remaining
- [x] Discounts on in-store sales and repairs
- [x] Printable receipts
- [x] Permanent day-by-day sales log
- [ ] CSRF protection on admin forms
- [ ] Percentage discounts
- [ ] CSV / Excel export of sales and the log
- [ ] Direct ESC/POS thermal printing
- [ ] Stock-in (purchase from suppliers) records and cost / profit reports
- [ ] Customer accounts and order tracking
- [ ] Online payment integration
- [ ] Multiple admin roles

## Author

**Salah Yasser** — Computer Science student at Tanta University, Egypt.
Portfolio: <https://salahyasse346-collab.github.io/My_Portfolio/>

## License

Released under the [MIT License](LICENSE).

---

## 🇪🇬 نبذة بالعربي

**Apple Family** نظام متجر وصيانة لمحل هواتف وإكسسوارات.

**للعميل:** يتصفح المنتجات ويضيفها للسلة ويبعت الطلب على واتساب مباشرة، أو يبعت طلب صيانة لجهازه.

**للإدارة** (لوحة محمية بكلمة مرور):
- **المنتجات:** بحث عن أي منتج وعرض المتبقي والمباع والمحجوز وإيراده.
- **طلب شراء:** تسجيل بيع لزبون اشترى من المحل مباشرة، مع خانة خصم، ويتخصم من المخزن.
- **إجمالي المبيعات:** إجمالي المبيعات ومبيعات اليوم (بتصفّر 12 بالليل بتوقيت القاهرة) ومبيعات الشهر، وتفصيل بالمصدر: طلبات الموقع المكتملة + مبيعات المحل + الصيانة المسلّمة.
- **سجل المبيعات:** سجل دائم بكل ما حدث يوميًا (بيع، طلب، صيانة، تعديل، حذف) تقدر تبحث فيه بالتاريخ وبالنص، ويفضل محفوظًا حتى لو اتحذف الطلب أو اتصفّرت مبيعات اليوم.
- **إدارة المنتجات والمخزون:** إضافة وتعديل وحذف المنتجات ورفع الصور.
- **الطلبات والصيانة:** متابعة حالات الطلبات وتذاكر الصيانة، وإضافة تذكرة صيانة من الإدارة مع التكلفة والخصم. السجل المكتمل محمي من الحذف والتعديل.
- **الفواتير:** زر "فاتورة" لكل عملية بمقاس طابعة حرارية 80mm (أو 58mm بتعديل بسيط).

**التشغيل السريع:**
```bash
pip install -r requirements.txt
# عيّن ADMIN_PASSWORD_HASH و SECRET_KEY (الخطوات فوق)
python app.py
```
ثم افتح `http://127.0.0.1:5000/` للمتجر، و`/admin/login` للوحة الإدارة. المتجر بيبدأ فاضي — ضيف منتجاتك من "إدارة المنتجات والمخزون".

**تصفير البيانات قبل الاستخدام الفعلي:** أوقف السيرفر ثم `python reset_data.py` (بيعمل نسخة احتياطية أولًا في `instance/backups/`).
