# HRS Lubricant Management System

A full-stack web application for a lubricant oil business: inventory, GST billing, PDF invoices, payments, customers, suppliers, vehicle service records and reports.

**Stack:** HTML5, CSS3, JavaScript, Bootstrap 5, Chart.js (frontend) · Python + Flask (backend) · MySQL (database) · ReportLab (PDF) · Werkzeug (password hashing)

**Default login:** `admin` / `admin123`

---

## 1. Quick start (extract and run)

You need **Python 3.10+** (tick "Add python.exe to PATH" when installing) and **MySQL Server** running.

1. **Extract** the zip anywhere (for example your Desktop).
2. Open the extracted folder `hrs_lubricant_system_v5` and **double-click `START_HRS.bat`**.
3. The first time, it installs the Python packages and asks for your **MySQL username and password** (the ones you set when installing MySQL). It saves them and creates the database with sample data.
4. Your browser opens **http://127.0.0.1:8003**. Log in with `admin` / `admin123`.

Next time, just double-click `START_HRS.bat` again. Keep the black window open while you use the system; closing it stops the server.

**Prefer the terminal (VS Code)?** Open the `hrs_lubricant_system_v5` folder, then run:

```bash
python -m pip install -r requirements.txt
python setup.py      # first time only: asks for the MySQL login and creates the database
python app.py        # then open http://127.0.0.1:8003
```

**Version 1 stays untouched.** This version uses its own database (`hrs_lubricant_db_v5`) and port (8003), so versions 1, 3 and 4 (ports 8000, 8001, 8002) keep working exactly as before.

> The pages load Bootstrap, icons, fonts and Chart.js from the internet, so the computer needs an internet connection for the design and charts to appear.

## Version 5: Promera design and AI features

Version 5 has everything from version 3 (inventory, GST billing, PDF invoices and service bills, payments, customers, suppliers, service and repair with stock, reminders and reports). On top of that, it adds:

- **Promera look:** deep teal, soft sage, warm ivory and charcoal, the Plus Jakarta Sans font, uppercase headings and rounded buttons.
- **Reminder history:** every WhatsApp reminder you send is saved automatically. On the Payments page, the *Reminders* column shows how many were sent and when; click the speech-bubble button (or *Reminder history* on a bill) to see every message, and to save what the customer replied. If they give a new date, enter it there and the promised date updates. Existing databases get the new table automatically on first start; no data is lost.
- **Ask HRS (dashboard), a real AI chatbot:** in **AI settings**, choose **Google Gemini** (free key from aistudio.google.com, no card) or **Groq** (free key from console.groq.com), paste the key, and press **Test**. Ask HRS then answers *any* question: about the shop (from its sales, stock, customers, dues, suppliers and services data) or general questions (which oil suits a vehicle, ideas to grow sales). It remembers the conversation, so follow-up questions work. The AI only reads a summary of the shop's data and can never change anything. Without a key, or if the free limit runs out or the internet is down, built-in answers handle the common questions ("How much did I sell today?", "Who owes me money?", "Which oil gives the most profit?", "Aaj kitna bikri hua?").
- **Smart restock (dashboard and inventory):** for each product, the units sold in the last 30 days give its selling speed. From that, the system works out roughly how many days the stock will last and how much to reorder (enough for 30 days plus the low-stock level). Products are marked **Reorder now**, **Reorder soon** or **OK**.
- **Promised payment dates:** when a sale or service is not paid in full, the form asks for the date the customer promises to pay the rest. You can change it later on the Payments page, or when recording a partial payment.
- **Payments due and WhatsApp reminders:** bills due within 2 days or overdue appear on the dashboard and at the top of the Payments page. The WhatsApp button opens WhatsApp with a polite reminder already written (by the AI, if a key is set); press Send.

New files: `hrs_ai.py` (Ask HRS, smart restock, reminder messages), `templates/ai_settings.html`. New columns: `promised_date` and `promise_note` on `sales` and `service_records`.

## 2. Architecture and workflow

The project uses a classic **three-tier architecture**:

```
 Browser (HTML + CSS + JS)        Flask server (app.py)              MySQL (hrs_lubricant_db_v5)
 ─────────────────────────        ─────────────────────              ────────────────────────
 templates/*.html           ───►  routes (@app.route)          ───►  8 tables
 static/css/style.css       ◄───  validation + business rules  ◄───  primary / foreign keys
 static/js/script.js              sessions, PDF generation           transactions
```

What happens when you click **Save Sale**:

1. The browser sends the form (products, quantities, discount, GST, payment) to Flask as a `POST /sales/new` request.
2. `app.py` checks you are logged in, checks the form token, and validates every value.
3. Flask opens **one database transaction** and, inside it: locks the product rows, checks the stock, calculates the totals using prices from the database, inserts the `sales` row, inserts the `sale_items` rows, reduces `products.quantity`, and inserts the first `payments` row.
4. If every step works, Flask **commits**. If anything fails (for example not enough stock), it **rolls back** and nothing is saved.
5. Flask redirects the browser to the invoice page, where you can download the PDF.

Every other module follows the same pattern: *form → route → validation → SQL → redirect with a notification*.

### Security features

| Feature | Where |
|---|---|
| Passwords stored as Werkzeug hashes, never plain text | `users.password_hash`, `login()` |
| Session login, 8-hour expiry, logout clears the session | `login()`, `logout()` |
| Every page except login is protected | `@login_required` decorator |
| SQL injection prevented with parameterized queries (`%s`) | every query in `app.py` |
| Forged form submissions blocked with a form token (CSRF) | `csrf_protect()` |
| User text is escaped when shown (prevents script injection) | Jinja2 auto-escaping |

---

## 3. Project structure - where every file lives

```
hrs_lubricant_system/
│
├── app.py               Flask backend: all routes and business logic (10 modules)
├── config.py            Settings: business details (address, GSTIN), GST rate
├── setup.py             First-time setup: saves the MySQL login, creates the database
├── START_HRS.bat        Double-click to install, set up (first time) and start
├── invoice_pdf.py       Builds the PDF sales invoice and service bill (ReportLab)
├── hrs_ai.py            AI features: Ask HRS, smart restock, reminder messages
├── reset_admin.py       Small tool to change the admin password
├── database.sql         Creates the database, 9 tables and sample data (run by setup.py)
├── requirements.txt     Python packages to install
├── README.md            This guide
│
├── templates/           HTML pages (Jinja2 templates)
│   ├── base.html              Shared layout: sidebar, top bar, notifications
│   ├── login.html             Module 1  - admin login
│   ├── dashboard.html         Module 2  - statistic cards, chart, alerts
│   ├── inventory.html         Module 3  - product list, search, filters
│   ├── add_product.html       Module 3  - add / edit product form
│   ├── sales.html             Module 4  - invoice list
│   ├── new_sale.html          Module 4  - billing screen
│   ├── sale_detail.html       Module 4  - one invoice + PDF download
│   ├── customers.html         Module 5  - customer list, add / edit pop-up
│   ├── customer_history.html  Module 5  - purchase history of one customer
│   ├── payments.html          Module 6  - record payments, pending, history
│   ├── suppliers.html         Module 7  - supplier list, add / edit pop-up
│   ├── services.html          Module 8  - service jobs, reminders, filters
│   ├── service_form.html      Module 8  - add / edit a service job
│   ├── service_detail.html    Module 8  - one job + PDF bill download
│   ├── service_history.html   Module 8  - previous services of one vehicle
│   ├── reports.html           Module 9  - reports and charts
│   └── error.html             Friendly error page
│
├── static/
│   ├── css/style.css          Navy / blue / white theme
│   └── js/script.js           Search, filters, validation, bill calculator, charts
│
└── invoices/            Generated PDF invoices are saved here
```

Files added beyond the original list: `base.html` (so the sidebar is written once instead of ten times), `new_sale.html`, `sale_detail.html`, `customer_history.html`, `service_history.html`, `error.html`, `invoice_pdf.py` and `reset_admin.py`.

---

## 4. Database design

Database name: `hrs_lubricant_db_v5` (9 tables, InnoDB, normalized).

| Table | Purpose | Key relationships |
|---|---|---|
| `users` | Admin accounts | `username` UNIQUE |
| `suppliers` | Supplier records | `contact_number` UNIQUE |
| `products` | Lubricant inventory | `supplier_id` → `suppliers` (SET NULL on delete); UNIQUE (`product_name`, `brand`) |
| `customers` | Customer records | `phone` UNIQUE |
| `sales` | One row per invoice | `customer_id` → `customers` (NULL = walk-in); `invoice_number` UNIQUE |
| `sale_items` | Products on each invoice | `sale_id` → `sales` (CASCADE); `product_id` → `products` (RESTRICT) |
| `payments` | Money received, for an invoice or a service job | `sale_id` → `sales` or `service_id` → `service_records` (CASCADE) |
| `service_records` | Vehicle service jobs: type, odometer, next-service date, labour, GST, payment status | `customer_id` → `customers` (optional); `service_number` UNIQUE |
| `service_items` | Lubricants taken from stock for a job | `service_id` → `service_records` (CASCADE); `product_id` → `products` (RESTRICT) |

Design decisions worth mentioning in your report or viva:

- **`sale_items.unit_price`** stores the price *at the time of sale*, so old invoices stay correct when you later change a product's price.
- **A product or customer that appears on an invoice cannot be deleted** (foreign key `RESTRICT`). The app shows a clear message instead. This protects billing history.
- **Invoice numbers** look like `HRS-INV-00013` and are built from the auto-increment `sale_id`, so two invoices can never get the same number.
- **Billing formula:** `taxable = subtotal − discount`, `GST = taxable × GST%`, `total = taxable + GST`. The default GST rate (18%) is set in `config.py`.
- **Payment status** is `Paid`, `Partial` or `Pending`, updated automatically whenever a payment is recorded or removed.

---

## 5. Module guide

| # | Module | Page | What you can do |
|---|---|---|---|
| 1 | Login and security | `/login` | Log in, log out, protected pages |
| 2 | Dashboard | `/` | Totals, revenue, pending payments, low stock, recent sales, 7-day chart |
| 3 | Inventory | `/inventory` | Add, edit, delete products; search; filter by category or low stock |
| 4 | Sales and billing | `/sales`, `/sales/new` | Create bills with live totals, discount and GST; cancel a sale (stock returns) |
| 5 | Customers | `/customers` | Add, edit, delete; view each customer's purchase history |
| 6 | Payments | `/payments` | Record Cash / UPI / Bank Transfer payments for invoices and service jobs, see pending and history |
| 7 | Suppliers | `/suppliers` | Add, edit, delete supplier records |
| 8 | Service and repair | `/services` | Service jobs with lubricants taken from stock, labour + GST, payment tracking, PDF service bill, next-service reminders, vehicle history |
| 9 | Reports | `/reports` | Daily, monthly, product-wise, stock, low-stock and customer reports with charts |
| 10 | PDF invoice | button on each invoice | Download a professional PDF invoice |

---

## 6. Running and debugging in VS Code

1. Install the **Python** extension (Extensions icon on the left, search "Python", Microsoft).
2. `File > Open Folder` → select `hrs_lubricant_system`.
3. Press `Ctrl + Shift + P` → **Python: Select Interpreter** → choose the one inside `venv`.
4. Open `app.py` and click the **Run ▶** button at the top right (or run `python app.py` in the terminal).
5. `Ctrl + Click` the `http://127.0.0.1:8003` link shown in the terminal.

Because `debug=True` is set at the bottom of `app.py`, the server restarts automatically whenever you save a file.

---

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| "Database error" page, `Access denied for user 'root'` | The saved MySQL password is wrong. Run `python setup.py` again. |
| "Database error" page, `Can't connect to MySQL server` | MySQL is not running. Windows: open **Services** and start **MySQL80**. |
| `Unknown database 'hrs_lubricant_db_v5'` or `Unknown column` | Run `python setup.py` and type `YES` to (re)create the database. |
| `ModuleNotFoundError: No module named 'flask'` | Activate the venv, then `pip install -r requirements.txt`. |
| `venv\Scripts\activate` is blocked in PowerShell | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use the Command Prompt terminal. |
| Page has no styling or charts | No internet connection (Bootstrap and Chart.js load from a CDN). |
| "Request rejected / form session expired" | Refresh the page and submit the form again. |
| Forgot the admin password | Run `python reset_admin.py`. |
| "access a socket in a way forbidden" or port in use | Change the port number in the last line of `app.py` (for example `port=8080`) and open that port in the browser. |

To reset all data to the original samples, run `python setup.py` and type `YES`.

---

## 8. Before using it for a real shop

- Change `SECRET_KEY` in `config.py` to a long random text.
- Change the admin password with `python reset_admin.py`.
- Replace the business address, phone and **GSTIN** in `config.py` (the GSTIN included is only a sample format).
- Set `debug=False` at the bottom of `app.py`.
