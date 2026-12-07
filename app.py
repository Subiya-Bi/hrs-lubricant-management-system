"""
app.py - HRS LUBRICANT MANAGEMENT SYSTEM (Flask backend)

Run with:   python app.py      then open  http://127.0.0.1:5000
Login:      admin / admin123

How this file is organised
    1. Setup and database helpers
    2. Security helpers (login_required, CSRF protection)
    3. Validation helpers
    4. Module 1  - Login / Logout
    5. Module 2  - Dashboard
    6. Module 3  - Inventory
    7. Module 5  - Customers
    8. Module 7  - Suppliers
    9. Module 4  - Sales and Billing   (+ Module 10 PDF invoice)
   10. Module 6  - Payments
   11. Module 8  - Service and Repair
   12. Module 9  - Reports and Analytics

Every SQL statement uses %s placeholders (parameterized queries), so user
input is never glued into the SQL text. That is what prevents SQL injection.
"""
import os
import re
import json
import secrets
import urllib.parse
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps

import mysql.connector
from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.security import check_password_hash

from config import Config
from invoice_pdf import build_invoice_pdf, build_service_pdf
import hrs_ai

# ---------------------------------------------------------------------------
# 1. SETUP AND DATABASE HELPERS
# ---------------------------------------------------------------------------
app = Flask(__name__)
app.config.from_object(Config)
app.permanent_session_lifetime = timedelta(hours=8)   # auto-logout after 8 hours
os.makedirs(app.config["INVOICE_FOLDER"], exist_ok=True)

PAYMENT_METHODS = ("Cash", "UPI", "Bank Transfer")
TWO_PLACES = Decimal("0.01")


def get_db():
    """Open ONE MySQL connection per web request and reuse it."""
    if "db" not in g:
        g.db = mysql.connector.connect(
            host=app.config["MYSQL_HOST"],
            port=app.config["MYSQL_PORT"],
            user=app.config["MYSQL_USER"],
            password=app.config["MYSQL_PASSWORD"],
            database=app.config["MYSQL_DATABASE"],
            autocommit=False,          # we decide when to commit (needed for transactions)
        )
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    """Close the connection when the request finishes."""
    db = g.pop("db", None)
    if db is not None and db.is_connected():
        db.close()


def query_all(sql, params=()):
    """Run a SELECT and return a list of rows (each row is a dictionary)."""
    cur = get_db().cursor(dictionary=True)
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close()
    return rows


def query_one(sql, params=()):
    """Run a SELECT and return the first row, or None."""
    rows = query_all(sql, params)
    return rows[0] if rows else None


def execute(sql, params=()):
    """Run a single INSERT / UPDATE / DELETE and commit. Returns the new row id."""
    db = get_db()
    cur = db.cursor()
    try:
        cur.execute(sql, params)
        db.commit()
        return cur.lastrowid
    except mysql.connector.Error:
        db.rollback()
        raise
    finally:
        cur.close()


def money(value):
    """Round to 2 decimal places (paise) the way a shop bill does."""
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@app.template_filter("inr")
def inr_filter(value):
    """Used in templates:  {{ amount|inr }}  ->  ₹1,234.50"""
    return "{}{:,.2f}".format(app.config["CURRENCY_SYMBOL"], float(value or 0))


def product_label(product):
    """'Castrol GTX 20W-50' - brand + name, without repeating the brand twice."""
    name, brand = product["product_name"], product["brand"]
    return name if name.lower().startswith(brand.lower()) else f"{brand} {name}"


app.jinja_env.globals["product_label"] = product_label


@app.template_filter("dmy")
def dmy_filter(value, with_time=False):
    """Used in templates:  {{ some_date|dmy }}  ->  15-11-2026"""
    if not value:
        return "-"
    if with_time and isinstance(value, datetime):
        return value.strftime("%d-%m-%Y %I:%M %p")
    return value.strftime("%d-%m-%Y")


@app.context_processor
def inject_globals():
    """Values available in every template."""
    low_stock_count = 0
    if session.get("user_id"):
        try:
            row = query_one("SELECT COUNT(*) AS c FROM products WHERE quantity <= low_stock_threshold")
            low_stock_count = row["c"]
        except mysql.connector.Error:
            pass          # the error page must still be able to render if MySQL is down
    return {
        "business_name": app.config["BUSINESS_NAME"],
        "csrf_token": get_csrf_token,
        "low_stock_count": low_stock_count,
        "payment_methods": PAYMENT_METHODS,
        "today": date.today(),
    }


@app.errorhandler(mysql.connector.Error)
def handle_db_error(error):
    """Show a friendly page instead of a crash if MySQL has a problem."""
    db = g.get("db")
    if db is not None and db.is_connected():
        db.rollback()
    app.logger.error("Database error: %s", error)
    return render_template("error.html", code=500, title="Database error",
                           message="The system could not talk to the MySQL database. "
                                   "Check that MySQL is running and that the password in "
                                   "config.py is correct.", detail=str(error)), 500


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404, title="Page not found",
                           message="The page or record you asked for does not exist.",
                           detail=None), 404


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", code=400, title="Request rejected",
                           message=getattr(error, "description", "Invalid request."),
                           detail=None), 400


# ---------------------------------------------------------------------------
# 2. SECURITY HELPERS
# ---------------------------------------------------------------------------
def login_required(view):
    """Put @login_required above a route to block visitors who are not logged in."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def get_csrf_token():
    """A secret token stored in the session and placed in every form."""
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


_SCHEMA_READY = False

FOLLOWUP_TABLE_SQL = """CREATE TABLE IF NOT EXISTS bill_followups (
    followup_id       INT AUTO_INCREMENT PRIMARY KEY,
    sale_id           INT          NULL,          -- filled for an invoice
    service_id        INT          NULL,          -- filled for a service job
    kind              ENUM('Reminder','Reply') NOT NULL,
    message           TEXT         NOT NULL,      -- the WhatsApp text sent, or the customer's reply
    new_promised_date DATE         NULL,          -- set when a reply changed the promised date
    created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_followups_sale FOREIGN KEY (sale_id)
        REFERENCES sales (sale_id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_followups_service FOREIGN KEY (service_id)
        REFERENCES service_records (service_id) ON DELETE CASCADE ON UPDATE CASCADE,
    INDEX idx_followups_sale (sale_id),
    INDEX idx_followups_service (service_id)
) ENGINE=InnoDB"""


@app.before_request
def upgrade_database():
    """Adds tables from newer versions to an existing database (keeps all data). Runs once."""
    global _SCHEMA_READY
    if _SCHEMA_READY or request.endpoint == "static":
        return
    try:
        execute(FOLLOWUP_TABLE_SQL)
        _SCHEMA_READY = True
    except mysql.connector.Error:
        pass   # the normal database error page will explain the problem


@app.before_request
def csrf_protect():
    """Reject any POST that does not carry our form token (stops forged requests)."""
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
            abort(400, "Your form session expired. Please go back, refresh the page and try again.")


@app.after_request
def no_cache(response):
    """Stop the browser showing protected pages from its cache after logout."""
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# 3. VALIDATION HELPERS
#    Each helper adds a message to the 'errors' list if the value is bad.
# ---------------------------------------------------------------------------
PHONE_RE = re.compile(r"^\+?[0-9][0-9 \-]{6,13}[0-9]$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean(name):
    """Read a form field and trim spaces."""
    return (request.form.get(name) or "").strip()


def need_text(errors, value, label, max_len=255):
    if not value:
        errors.append(f"{label} is required.")
    elif len(value) > max_len:
        errors.append(f"{label} must be at most {max_len} characters.")
    return value


def need_phone(errors, value, label="Phone number"):
    if not PHONE_RE.match(value or ""):
        errors.append(f"{label} must be a valid number (8 to 15 digits).")
    return value


def optional_email(errors, value):
    if value and not EMAIL_RE.match(value):
        errors.append("Email address is not valid.")
    return value or None


def need_decimal(errors, value, label, minimum=Decimal("0"), maximum=Decimal("99999999")):
    try:
        number = money(Decimal(value))
    except (InvalidOperation, TypeError, ValueError):
        errors.append(f"{label} must be a number.")
        return Decimal("0")
    if not number.is_finite() or number < minimum or number > maximum:
        errors.append(f"{label} must be between {minimum} and {maximum}.")
        return Decimal("0")
    return number


def need_int(errors, value, label, minimum=0, maximum=10_000_000):
    try:
        number = int(value)
    except (TypeError, ValueError):
        errors.append(f"{label} must be a whole number.")
        return 0
    if number < minimum or number > maximum:
        errors.append(f"{label} must be between {minimum} and {maximum}.")
        return 0
    return number


def need_date(errors, value, label):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        errors.append(f"{label} must be a valid date.")
        return date.today()


def read_promise(errors, balance_due):
    """
    Promised payment date for a bill that is not fully paid.
    Required when money is still due; must be today or later.
    Returns (promised_date or None, note or None).
    """
    raw = clean("promised_date")
    note = clean("promise_note")[:255] or None
    if balance_due <= 0:
        return None, None
    if not raw:
        errors.append("The customer has not paid in full. Enter the date they promise to pay the balance.")
        return None, note
    day = need_date(errors, raw, "Promised payment date")
    if day < date.today():
        errors.append("Promised payment date cannot be in the past.")
    return day, note


def flash_errors(errors):
    for message in errors:
        flash(message, "danger")


def is_duplicate(error):
    return getattr(error, "errno", None) == 1062      # MySQL "Duplicate entry"


def is_in_use(error):
    return getattr(error, "errno", None) == 1451      # MySQL "row is referenced"


# ---------------------------------------------------------------------------
# 4. MODULE 1 - LOGIN / LOGOUT
# ---------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = clean("username")
        password = request.form.get("password") or ""
        user = query_one("SELECT * FROM users WHERE username = %s", (username,))

        # check_password_hash compares the typed password with the stored hash
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session.permanent = True
            session["user_id"] = user["user_id"]
            session["username"] = user["username"]
            session["full_name"] = user["full_name"]
            flash(f"Welcome back, {user['full_name']}!", "success")
            next_page = request.args.get("next", "")
            # only allow redirects to our own pages
            if next_page.startswith("/") and not next_page.startswith("//"):
                return redirect(next_page)
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.", "danger")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# 5. MODULE 2 - DASHBOARD
# ---------------------------------------------------------------------------
@app.route("/")
@login_required
def dashboard():
    stats = query_one("""
        SELECT (SELECT COUNT(*) FROM products)  AS total_products,
               (SELECT COUNT(*) FROM customers) AS total_customers,
               (SELECT COUNT(*) FROM suppliers) AS total_suppliers,
               (SELECT COUNT(*) FROM sales)     AS total_sales,
               (SELECT COALESCE(SUM(total_amount), 0) FROM sales) AS sales_revenue,
               (SELECT COALESCE(SUM(total_cost), 0) FROM service_records) AS service_revenue,
               (SELECT COALESCE(SUM(total_amount - amount_paid), 0) FROM sales)
                 + (SELECT COALESCE(SUM(total_cost - amount_paid), 0) FROM service_records) AS total_pending,
               (SELECT COUNT(*) FROM service_records) AS total_services,
               (SELECT COALESCE(SUM(total_amount), 0) FROM sales WHERE DATE(sale_date) = CURDATE())
                 + (SELECT COALESCE(SUM(total_cost), 0) FROM service_records WHERE service_date = CURDATE())
                 AS today_revenue,
               (SELECT COUNT(*) FROM sales WHERE DATE(sale_date) = CURDATE())
                 + (SELECT COUNT(*) FROM service_records WHERE service_date = CURDATE()) AS today_bills
    """)
    stats["total_revenue"] = stats["sales_revenue"] + stats["service_revenue"]
    low_stock = query_all("""
        SELECT product_id, product_name, brand, quantity, low_stock_threshold
        FROM products WHERE quantity <= low_stock_threshold
        ORDER BY quantity ASC LIMIT 6
    """)
    # latest sales AND services together, newest first
    recent = query_all("""
        SELECT 'Sale' AS kind, s.sale_id AS id, s.invoice_number AS number, s.sale_date AS when_at,
               s.total_amount AS amount, s.payment_status,
               COALESCE(c.customer_name, 'Walk-in Customer') AS customer_name
        FROM sales s LEFT JOIN customers c ON c.customer_id = s.customer_id
        UNION ALL
        SELECT 'Service', service_id, service_number, TIMESTAMP(service_date, TIME(created_at)), total_cost,
               payment_status, customer_name
        FROM service_records
        ORDER BY when_at DESC LIMIT 7
    """)

    # Chart: sales and service income for each of the last 7 days (no bill = 0)
    days = [date.today() - timedelta(days=n) for n in range(6, -1, -1)]
    sales_by_day = {r["d"]: float(r["t"]) for r in query_all("""
        SELECT DATE(sale_date) AS d, SUM(total_amount) AS t FROM sales
        WHERE sale_date >= DATE_SUB(CURDATE(), INTERVAL 6 DAY) GROUP BY DATE(sale_date)""")}
    service_by_day = {r["d"]: float(r["t"]) for r in query_all("""
        SELECT service_date AS d, SUM(total_cost) AS t FROM service_records
        WHERE service_date >= DATE_SUB(CURDATE(), INTERVAL 6 DAY) GROUP BY service_date""")}
    chart = {"labels": [d.strftime("%d %b") for d in days],
             "sales": [sales_by_day.get(d, 0) for d in days],
             "services": [service_by_day.get(d, 0) for d in days]}

    restock = [p for p in restock_predictions() if p["status"] in ("Out of stock", "Reorder now", "Reorder soon")][:6]
    dues_soon = [b for b in unpaid_bills() if b["days_left"] is not None and b["days_left"] <= 2][:6]
    return render_template("dashboard.html", stats=stats, low_stock=low_stock, recent=recent,
                           chart=chart, due=services_due_list(6), restock=restock, dues_soon=dues_soon,
                           examples=hrs_ai.EXAMPLES, ai_name=active_ai_name())


# ---------------------------------------------------------------------------
# 6. MODULE 3 - INVENTORY
# ---------------------------------------------------------------------------
@app.route("/inventory")
@login_required
def inventory():
    products = query_all("""
        SELECT p.*, s.supplier_name
        FROM products p LEFT JOIN suppliers s ON s.supplier_id = p.supplier_id
        ORDER BY p.product_name
    """)
    categories = sorted({p["category"] for p in products})
    plan = {p["product_id"]: p for p in restock_predictions()}
    for p in products:
        p["plan"] = plan.get(p["product_id"])
    return render_template("inventory.html", products=products, categories=categories)


def read_product_form():
    """Read + validate the add/edit product form. Returns (data, errors)."""
    errors = []
    data = {
        "product_name": need_text(errors, clean("product_name"), "Product name", 120),
        "brand": need_text(errors, clean("brand"), "Brand", 80),
        "category": need_text(errors, clean("category"), "Category", 80),
        "quantity": need_int(errors, clean("quantity"), "Quantity"),
        "purchase_price": need_decimal(errors, clean("purchase_price"), "Purchase price"),
        "selling_price": need_decimal(errors, clean("selling_price"), "Selling price", Decimal("0.01")),
        "low_stock_threshold": need_int(errors, clean("low_stock_threshold"), "Low-stock alert level"),
        "supplier_id": None,
    }
    supplier_id = clean("supplier_id")
    if supplier_id:
        supplier = query_one("SELECT supplier_id FROM suppliers WHERE supplier_id = %s", (supplier_id,))
        if supplier:
            data["supplier_id"] = supplier["supplier_id"]
        else:
            errors.append("Selected supplier does not exist.")
    return data, errors


@app.route("/inventory/add", methods=["GET", "POST"])
@login_required
def add_product():
    suppliers_list = query_all("SELECT supplier_id, supplier_name FROM suppliers ORDER BY supplier_name")
    product = None
    if request.method == "POST":
        product, errors = read_product_form()
        if not errors:
            try:
                execute("""
                    INSERT INTO products (product_name, brand, category, quantity, purchase_price,
                                          selling_price, low_stock_threshold, supplier_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """, (product["product_name"], product["brand"], product["category"],
                      product["quantity"], product["purchase_price"], product["selling_price"],
                      product["low_stock_threshold"], product["supplier_id"]))
                flash(f"Product '{product['product_name']}' added.", "success")
                return redirect(url_for("inventory"))
            except mysql.connector.IntegrityError as error:
                if not is_duplicate(error):
                    raise
                errors.append("A product with this name and brand already exists.")
        flash_errors(errors)
    return render_template("add_product.html", product=product, suppliers=suppliers_list, editing=False)


@app.route("/inventory/edit/<int:product_id>", methods=["GET", "POST"])
@login_required
def edit_product(product_id):
    product = query_one("SELECT * FROM products WHERE product_id = %s", (product_id,))
    if not product:
        abort(404)
    suppliers_list = query_all("SELECT supplier_id, supplier_name FROM suppliers ORDER BY supplier_name")
    if request.method == "POST":
        data, errors = read_product_form()
        if not errors:
            try:
                execute("""
                    UPDATE products
                    SET product_name=%s, brand=%s, category=%s, quantity=%s, purchase_price=%s,
                        selling_price=%s, low_stock_threshold=%s, supplier_id=%s
                    WHERE product_id=%s
                """, (data["product_name"], data["brand"], data["category"], data["quantity"],
                      data["purchase_price"], data["selling_price"], data["low_stock_threshold"],
                      data["supplier_id"], product_id))
                flash(f"Product '{data['product_name']}' updated.", "success")
                return redirect(url_for("inventory"))
            except mysql.connector.IntegrityError as error:
                if not is_duplicate(error):
                    raise
                errors.append("A product with this name and brand already exists.")
        flash_errors(errors)
        data["product_id"] = product_id
        product = data
    return render_template("add_product.html", product=product, suppliers=suppliers_list, editing=True)


@app.route("/inventory/delete/<int:product_id>", methods=["POST"])
@login_required
def delete_product(product_id):
    try:
        execute("DELETE FROM products WHERE product_id = %s", (product_id,))
        flash("Product deleted.", "success")
    except mysql.connector.IntegrityError as error:
        if not is_in_use(error):
            raise
        flash("This product appears on existing invoices or service jobs, so it cannot be deleted. "
              "Set its quantity to 0 instead.", "warning")
    return redirect(url_for("inventory"))


# ---------------------------------------------------------------------------
# 7. MODULE 5 - CUSTOMERS
# ---------------------------------------------------------------------------
@app.route("/customers")
@login_required
def customers():
    rows = query_all("""
        SELECT c.*, COUNT(s.sale_id) AS purchases,
               COALESCE(SUM(s.total_amount), 0) AS total_spent,
               COALESCE(SUM(s.total_amount - s.amount_paid), 0) AS balance
        FROM customers c LEFT JOIN sales s ON s.customer_id = c.customer_id
        GROUP BY c.customer_id, c.customer_name, c.phone, c.email, c.address, c.created_at
        ORDER BY c.customer_name
    """)
    return render_template("customers.html", customers=rows)


def read_customer_form():
    errors = []
    data = {
        "customer_name": need_text(errors, clean("customer_name"), "Customer name", 120),
        "phone": need_phone(errors, clean("phone")),
        "email": optional_email(errors, clean("email")),
        "address": need_text(errors, clean("address"), "Address", 255),
    }
    return data, errors


@app.route("/customers/add", methods=["POST"])
@login_required
def add_customer():
    data, errors = read_customer_form()
    if not errors:
        try:
            execute("INSERT INTO customers (customer_name, phone, email, address) VALUES (%s, %s, %s, %s)",
                    (data["customer_name"], data["phone"], data["email"], data["address"]))
            flash(f"Customer '{data['customer_name']}' added.", "success")
        except mysql.connector.IntegrityError as error:
            if not is_duplicate(error):
                raise
            errors.append("A customer with this phone number already exists.")
    flash_errors(errors)
    return redirect(url_for("customers"))


@app.route("/customers/edit/<int:customer_id>", methods=["POST"])
@login_required
def edit_customer(customer_id):
    if not query_one("SELECT customer_id FROM customers WHERE customer_id = %s", (customer_id,)):
        abort(404)
    data, errors = read_customer_form()
    if not errors:
        try:
            execute("UPDATE customers SET customer_name=%s, phone=%s, email=%s, address=%s WHERE customer_id=%s",
                    (data["customer_name"], data["phone"], data["email"], data["address"], customer_id))
            flash(f"Customer '{data['customer_name']}' updated.", "success")
        except mysql.connector.IntegrityError as error:
            if not is_duplicate(error):
                raise
            errors.append("Another customer already uses this phone number.")
    flash_errors(errors)
    return redirect(url_for("customers"))


@app.route("/customers/delete/<int:customer_id>", methods=["POST"])
@login_required
def delete_customer(customer_id):
    try:
        execute("DELETE FROM customers WHERE customer_id = %s", (customer_id,))
        flash("Customer deleted.", "success")
    except mysql.connector.IntegrityError as error:
        if not is_in_use(error):
            raise
        flash("This customer has invoices, so the record cannot be deleted "
              "(the billing history must be kept).", "warning")
    return redirect(url_for("customers"))


@app.route("/customers/<int:customer_id>")
@login_required
def customer_history(customer_id):
    customer = query_one("SELECT * FROM customers WHERE customer_id = %s", (customer_id,))
    if not customer:
        abort(404)
    sales_rows = query_all("""
        SELECT s.*, (SELECT COALESCE(SUM(quantity), 0) FROM sale_items i WHERE i.sale_id = s.sale_id) AS items
        FROM sales s WHERE s.customer_id = %s ORDER BY s.sale_date DESC
    """, (customer_id,))
    services_rows = query_all(
        "SELECT * FROM service_records WHERE customer_id = %s ORDER BY service_date DESC", (customer_id,))
    summary = {
        "purchases": len(sales_rows),
        "total_spent": sum((s["total_amount"] for s in sales_rows), Decimal("0")),
        "balance": sum((s["total_amount"] - s["amount_paid"] for s in sales_rows), Decimal("0")),
    }
    return render_template("customer_history.html", customer=customer, sales=sales_rows,
                           services=services_rows, summary=summary)


# ---------------------------------------------------------------------------
# 8. MODULE 7 - SUPPLIERS
# ---------------------------------------------------------------------------
@app.route("/suppliers")
@login_required
def suppliers():
    rows = query_all("""
        SELECT s.*, COUNT(p.product_id) AS product_count
        FROM suppliers s LEFT JOIN products p ON p.supplier_id = s.supplier_id
        GROUP BY s.supplier_id, s.supplier_name, s.contact_number, s.email, s.address,
                 s.products_supplied, s.created_at
        ORDER BY s.supplier_name
    """)
    return render_template("suppliers.html", suppliers=rows)


def read_supplier_form():
    errors = []
    data = {
        "supplier_name": need_text(errors, clean("supplier_name"), "Supplier name", 120),
        "contact_number": need_phone(errors, clean("contact_number"), "Contact number"),
        "email": optional_email(errors, clean("email")),
        "address": need_text(errors, clean("address"), "Address", 255),
        "products_supplied": need_text(errors, clean("products_supplied"), "Products supplied", 255),
    }
    return data, errors


@app.route("/suppliers/add", methods=["POST"])
@login_required
def add_supplier():
    data, errors = read_supplier_form()
    if not errors:
        try:
            execute("""INSERT INTO suppliers (supplier_name, contact_number, email, address, products_supplied)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (data["supplier_name"], data["contact_number"], data["email"],
                     data["address"], data["products_supplied"]))
            flash(f"Supplier '{data['supplier_name']}' added.", "success")
        except mysql.connector.IntegrityError as error:
            if not is_duplicate(error):
                raise
            errors.append("A supplier with this contact number already exists.")
    flash_errors(errors)
    return redirect(url_for("suppliers"))


@app.route("/suppliers/edit/<int:supplier_id>", methods=["POST"])
@login_required
def edit_supplier(supplier_id):
    if not query_one("SELECT supplier_id FROM suppliers WHERE supplier_id = %s", (supplier_id,)):
        abort(404)
    data, errors = read_supplier_form()
    if not errors:
        try:
            execute("""UPDATE suppliers SET supplier_name=%s, contact_number=%s, email=%s, address=%s,
                       products_supplied=%s WHERE supplier_id=%s""",
                    (data["supplier_name"], data["contact_number"], data["email"], data["address"],
                     data["products_supplied"], supplier_id))
            flash(f"Supplier '{data['supplier_name']}' updated.", "success")
        except mysql.connector.IntegrityError as error:
            if not is_duplicate(error):
                raise
            errors.append("Another supplier already uses this contact number.")
    flash_errors(errors)
    return redirect(url_for("suppliers"))


@app.route("/suppliers/delete/<int:supplier_id>", methods=["POST"])
@login_required
def delete_supplier(supplier_id):
    # Products of this supplier are kept; their supplier simply becomes empty
    # (ON DELETE SET NULL in database.sql).
    execute("DELETE FROM suppliers WHERE supplier_id = %s", (supplier_id,))
    flash("Supplier deleted.", "success")
    return redirect(url_for("suppliers"))


# ---------------------------------------------------------------------------
# 9. MODULE 4 - SALES AND BILLING
# ---------------------------------------------------------------------------
def payment_status_for(total, paid):
    if paid >= total:
        return "Paid"
    return "Partial" if paid > 0 else "Pending"


def read_item_rows(errors, what="the bill"):
    """
    Reads the product rows of a bill form (product_id[] and quantity[]).
    Returns {product_id: total quantity}. The same product on two rows is added together.
    """
    wanted = {}
    for pid, qty in zip(request.form.getlist("product_id[]"), request.form.getlist("quantity[]")):
        if not pid:
            continue
        try:
            pid, qty = int(pid), int(qty)
        except ValueError:
            errors.append("Every product row needs a product and a whole-number quantity.")
            continue
        if qty < 1:
            errors.append("Quantity must be at least 1.")
            continue
        wanted[pid] = wanted.get(pid, 0) + qty
    return wanted


def take_stock(cur, wanted):
    """
    Inside an open transaction: locks each product row, checks there is enough
    stock, prices every line from the database and reduces the stock.
    Returns (lines, subtotal). Raises ValueError if anything is wrong, so the
    caller can roll the whole transaction back.
    """
    subtotal = Decimal("0")
    lines = []
    for pid in sorted(wanted):                    # sorted = always lock rows in the same order
        qty = wanted[pid]
        # FOR UPDATE locks the product row until we commit, so two bills made at
        # the same moment cannot both use the last bottle.
        cur.execute("""SELECT product_id, product_name, quantity, selling_price
                       FROM products WHERE product_id = %s FOR UPDATE""", (pid,))
        product = cur.fetchone()
        if not product:
            raise ValueError("One of the selected products no longer exists.")
        if product["quantity"] < qty:
            raise ValueError(f"Only {product['quantity']} unit(s) of "
                             f"'{product['product_name']}' in stock (you asked for {qty}).")
        line_total = money(product["selling_price"] * qty)   # price always comes from the database
        subtotal += line_total
        lines.append((pid, qty, product["selling_price"], line_total))
        cur.execute("UPDATE products SET quantity = quantity - %s WHERE product_id = %s", (qty, pid))
    return lines, subtotal


def stock_products_for_js():
    """Products with stock, ready to hand to script.js (Decimal -> float)."""
    products = query_all("""
        SELECT product_id, product_name, brand, quantity, selling_price
        FROM products WHERE quantity > 0 ORDER BY product_name
    """)
    for product in products:
        product["selling_price"] = float(product["selling_price"])
        product["label"] = product_label(product)
    return products


@app.route("/sales")
@login_required
def sales():
    rows = query_all("""
        SELECT s.*, COALESCE(c.customer_name, 'Walk-in Customer') AS customer_name
        FROM sales s LEFT JOIN customers c ON c.customer_id = s.customer_id
        ORDER BY s.sale_date DESC, s.sale_id DESC
    """)
    return render_template("sales.html", sales=rows)


@app.route("/sales/new", methods=["GET", "POST"])
@login_required
def new_sale():
    if request.method == "POST":
        return create_sale()
    products = stock_products_for_js()
    customers_list = query_all("SELECT customer_id, customer_name, phone FROM customers ORDER BY customer_name")
    return render_template("new_sale.html", products=products, customers=customers_list,
                           default_gst=app.config["DEFAULT_GST_PERCENT"])


def create_sale():
    """
    Saves a complete sale inside ONE database transaction:
        sales row + sale_items rows + stock reduction + first payment.
    If anything fails, rollback() undoes every step, so the data can never
    be left half-saved (for example stock reduced but no invoice).
    """
    errors = []

    # ---- 1. read the form ----------------------------------------------------
    customer_id = clean("customer_id") or None
    discount_percent = need_decimal(errors, clean("discount_percent") or "0", "Discount %", Decimal("0"), Decimal("100"))
    gst_percent = need_decimal(errors, clean("gst_percent") or "0", "GST %", Decimal("0"), Decimal("100"))
    amount_paid = need_decimal(errors, clean("amount_paid") or "0", "Amount paid")
    payment_method = clean("payment_method")
    reference_no = clean("reference_no")[:60] or None

    wanted = read_item_rows(errors)
    if not wanted:
        errors.append("Add at least one product to the sale.")
    if amount_paid > 0 and payment_method not in PAYMENT_METHODS:
        errors.append("Choose a payment method (Cash, UPI or Bank Transfer).")
    if customer_id and not query_one("SELECT customer_id FROM customers WHERE customer_id = %s", (customer_id,)):
        errors.append("Selected customer does not exist.")

    if errors:
        get_db().rollback()
        flash_errors(errors)
        return redirect(url_for("new_sale"))

    # ---- 2. the transaction --------------------------------------------------
    db = get_db()
    db.rollback()                                 # make sure we start a fresh transaction
    cur = db.cursor(dictionary=True)
    try:
        lines, subtotal = take_stock(cur, wanted)       # locks, checks and reduces stock

        discount_amount = money(subtotal * discount_percent / 100)
        taxable = subtotal - discount_amount
        gst_amount = money(taxable * gst_percent / 100)
        total = money(taxable + gst_amount)
        if amount_paid > total:
            raise ValueError(f"Amount paid cannot be more than the bill total "
                             f"({inr_filter(total)}).")
        status = payment_status_for(total, amount_paid)
        promise_errors = []
        promised_date, promise_note = read_promise(promise_errors, total - amount_paid)
        if promise_errors:
            raise ValueError(" ".join(promise_errors))

        # sales row (a temporary invoice number first, the real one needs the new sale_id)
        cur.execute("""
            INSERT INTO sales (invoice_number, customer_id, sale_date, subtotal, discount_percent,
                               discount_amount, gst_percent, gst_amount, total_amount, amount_paid,
                               payment_status, promised_date, promise_note, created_by)
            VALUES (%s, %s, NOW(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, ("TMP-" + uuid.uuid4().hex, customer_id, subtotal, discount_percent, discount_amount,
              gst_percent, gst_amount, total, amount_paid, status, promised_date, promise_note,
              session["user_id"]))
        sale_id = cur.lastrowid
        invoice_number = f"HRS-INV-{sale_id:05d}"            # unique because sale_id is unique
        cur.execute("UPDATE sales SET invoice_number = %s WHERE sale_id = %s", (invoice_number, sale_id))

        for pid, qty, unit_price, line_total in lines:
            cur.execute("""INSERT INTO sale_items (sale_id, product_id, quantity, unit_price, line_total)
                           VALUES (%s, %s, %s, %s, %s)""", (sale_id, pid, qty, unit_price, line_total))

        if amount_paid > 0:
            cur.execute("""INSERT INTO payments (sale_id, amount, payment_method, payment_date, reference_no, notes)
                           VALUES (%s, %s, %s, NOW(), %s, %s)""",
                        (sale_id, amount_paid, payment_method, reference_no, "Paid at billing"))

        db.commit()                               # everything succeeded -> save permanently
    except ValueError as problem:
        db.rollback()                             # undo every step above
        flash(str(problem), "danger")
        return redirect(url_for("new_sale"))
    except mysql.connector.Error:
        db.rollback()
        raise
    finally:
        cur.close()

    flash(f"Sale saved. Invoice {invoice_number} created and stock updated.", "success")
    return redirect(url_for("sale_detail", sale_id=sale_id))


def load_sale(sale_id):
    """Fetch one sale with its customer, items and payments (used by 2 routes)."""
    sale = query_one("""
        SELECT s.*, c.customer_name, c.phone, c.email, c.address
        FROM sales s LEFT JOIN customers c ON c.customer_id = s.customer_id
        WHERE s.sale_id = %s
    """, (sale_id,))
    if not sale:
        abort(404)
    items = query_all("""
        SELECT i.*, p.product_name, p.brand
        FROM sale_items i JOIN products p ON p.product_id = i.product_id
        WHERE i.sale_id = %s ORDER BY i.sale_item_id
    """, (sale_id,))
    payments_rows = query_all(
        "SELECT * FROM payments WHERE sale_id = %s ORDER BY payment_date, payment_id", (sale_id,))
    return sale, items, payments_rows


@app.route("/sales/<int:sale_id>")
@login_required
def sale_detail(sale_id):
    sale, items, payments_rows = load_sale(sale_id)
    return render_template("sale_detail.html", sale=sale, items=items, payments=payments_rows,
                           balance=sale["total_amount"] - sale["amount_paid"])


@app.route("/sales/<int:sale_id>/delete", methods=["POST"])
@login_required
def delete_sale(sale_id):
    """Cancel a sale: put the stock back and remove the invoice (one transaction)."""
    db = get_db()
    db.rollback()
    cur = db.cursor(dictionary=True)
    try:
        cur.execute("SELECT invoice_number FROM sales WHERE sale_id = %s FOR UPDATE", (sale_id,))
        sale = cur.fetchone()
        if not sale:
            abort(404)
        cur.execute("SELECT product_id, quantity FROM sale_items WHERE sale_id = %s", (sale_id,))
        for item in cur.fetchall():
            cur.execute("UPDATE products SET quantity = quantity + %s WHERE product_id = %s",
                        (item["quantity"], item["product_id"]))
        # sale_items and payments are removed automatically (ON DELETE CASCADE)
        cur.execute("DELETE FROM sales WHERE sale_id = %s", (sale_id,))
        db.commit()
    except mysql.connector.Error:
        db.rollback()
        raise
    finally:
        cur.close()
    flash(f"Invoice {sale['invoice_number']} cancelled and stock restored.", "success")
    return redirect(url_for("sales"))


# ---- MODULE 10 - PDF INVOICE ------------------------------------------------
def business_details():
    """Shop details printed on every PDF (edit them in config.py)."""
    return {
        "name": app.config["BUSINESS_NAME"], "tagline": app.config["BUSINESS_TAGLINE"],
        "address": app.config["BUSINESS_ADDRESS"], "phone": app.config["BUSINESS_PHONE"],
        "email": app.config["BUSINESS_EMAIL"], "gstin": app.config["BUSINESS_GSTIN"],
    }


@app.route("/sales/<int:sale_id>/invoice")
@login_required
def download_invoice(sale_id):
    sale, items, payments_rows = load_sale(sale_id)
    business = business_details()
    filename = sale["invoice_number"] + ".pdf"
    path = os.path.join(app.config["INVOICE_FOLDER"], filename)
    build_invoice_pdf(path, business, sale, items, payments_rows)   # always rebuilt = always up to date
    return send_file(path, as_attachment=True, download_name=filename, mimetype="application/pdf")


# ---------------------------------------------------------------------------
# 10. MODULE 6 - PAYMENTS
#     A payment belongs EITHER to a sales invoice (payments.sale_id)
#     OR to a service job (payments.service_id).
# ---------------------------------------------------------------------------
# For each kind of bill: which table it lives in and what its columns are called.
BILL_KINDS = {
    "sale": {"table": "sales", "id": "sale_id", "total": "total_amount"},
    "service": {"table": "service_records", "id": "service_id", "total": "total_cost"},
}


def bill_label(kind, row):
    """Text used in messages: 'HRS-INV-00012' or 'service of TN 37 CK 4521'."""
    return row["invoice_number"] if kind == "sale" else f"{row['service_number']} ({row['vehicle_number']})"


@app.route("/payments")
@login_required
def payments():
    history = query_all("""
        SELECT p.*, s.invoice_number, sr.vehicle_number, sr.service_number,
               COALESCE(c.customer_name, sr.customer_name, 'Walk-in Customer') AS customer_name
        FROM payments p
        LEFT JOIN sales s ON s.sale_id = p.sale_id
        LEFT JOIN customers c ON c.customer_id = s.customer_id
        LEFT JOIN service_records sr ON sr.service_id = p.service_id
        ORDER BY p.payment_date DESC, p.payment_id DESC
    """)

    # Everything that still has money due: unpaid invoices + unpaid service jobs
    pending = []
    for s in query_all("""
        SELECT s.sale_id, s.invoice_number, s.sale_date, s.total_amount, s.amount_paid, s.payment_status,
               s.promised_date, s.promise_note, c.phone,
               COALESCE(c.customer_name, 'Walk-in Customer') AS customer_name
        FROM sales s LEFT JOIN customers c ON c.customer_id = s.customer_id
        WHERE s.amount_paid < s.total_amount
    """):
        pending.append({
            "key": f"sale:{s['sale_id']}", "kind": "Invoice", "label": s["invoice_number"],
            "link": url_for("sale_detail", sale_id=s["sale_id"]), "customer_name": s["customer_name"],
            "date": s["sale_date"].date(), "total": s["total_amount"], "paid": s["amount_paid"],
            "balance": s["total_amount"] - s["amount_paid"], "status": s["payment_status"],
            "promised_date": s["promised_date"], "promise_note": s["promise_note"], "phone": s["phone"],
            "number": s["invoice_number"]})
    for r in query_all("""
        SELECT service_id, service_number, vehicle_number, customer_name, service_date, total_cost,
               amount_paid, payment_status, promised_date, promise_note, contact_number
        FROM service_records WHERE amount_paid < total_cost
    """):
        pending.append({
            "key": f"service:{r['service_id']}", "kind": "Service",
            "label": f"{r['service_number']} · {r['vehicle_number']}",
            "link": url_for("service_detail", service_id=r["service_id"]), "customer_name": r["customer_name"],
            "date": r["service_date"], "total": r["total_cost"], "paid": r["amount_paid"],
            "balance": r["total_cost"] - r["amount_paid"], "status": r["payment_status"],
            "promised_date": r["promised_date"], "promise_note": r["promise_note"], "phone": r["contact_number"],
            "number": r["service_number"]})
    today_ = date.today()
    counts = followup_counts()
    for row in pending:
        row["days_left"] = (row["promised_date"] - today_).days if row["promised_date"] else None
        row["follow"] = counts.get(row["key"], {"reminders": 0, "replies": 0, "last": None})
        kind, _, raw = row["key"].partition(":")
        row["history_link"] = url_for("reminder_history", kind=kind, bill_id=int(raw))
    # most urgent first: overdue, then due soonest, then bills without a promised date
    pending.sort(key=lambda row: (row["days_left"] is None, row["days_left"] if row["days_left"] is not None else 0,
                                  row["date"]))

    totals = query_one("""
        SELECT (SELECT COALESCE(SUM(amount), 0) FROM payments) AS received,
               (SELECT COALESCE(SUM(total_amount - amount_paid), 0) FROM sales)
                 + (SELECT COALESCE(SUM(total_cost - amount_paid), 0) FROM service_records) AS pending
    """)
    by_method = {m: Decimal("0") for m in PAYMENT_METHODS}
    for row in query_all("SELECT payment_method, SUM(amount) AS total FROM payments GROUP BY payment_method"):
        by_method[row["payment_method"]] = row["total"]

    # /payments?sale_id=6 or /payments?service_id=3 pre-selects that bill in the form
    selected = ""
    if request.args.get("sale_id", type=int):
        selected = f"sale:{request.args.get('sale_id', type=int)}"
    elif request.args.get("service_id", type=int):
        selected = f"service:{request.args.get('service_id', type=int)}"
    return render_template("payments.html", history=history, pending=pending, totals=totals,
                           by_method=by_method, selected=selected)


@app.route("/payments/add", methods=["POST"])
@login_required
def add_payment():
    errors = []
    # the form sends bill = "sale:12" or "service:5"
    kind, _, raw_id = clean("bill").partition(":")
    if kind not in BILL_KINDS or not raw_id.isdigit():
        errors.append("Select an invoice or service job.")
    amount = need_decimal(errors, clean("amount"), "Amount", Decimal("0.01"))
    method = clean("payment_method")
    if method not in PAYMENT_METHODS:
        errors.append("Choose a payment method (Cash, UPI or Bank Transfer).")
    reference_no = clean("reference_no")[:60] or None
    notes = clean("notes")[:255] or None
    if errors:
        flash_errors(errors)
        return redirect(url_for("payments"))

    bill = BILL_KINDS[kind]       # table and column names come from our own dictionary, never from the form
    bill_id = int(raw_id)
    db = get_db()
    db.rollback()
    cur = db.cursor(dictionary=True)
    try:
        # lock the bill so two payments cannot be recorded against the same balance
        cur.execute(f"SELECT * FROM {bill['table']} WHERE {bill['id']} = %s FOR UPDATE", (bill_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError("That invoice or service job does not exist.")
        label = bill_label(kind, row)
        balance = row[bill["total"]] - row["amount_paid"]
        if balance <= 0:
            raise ValueError(f"{label} is already fully paid.")
        if amount > balance:
            raise ValueError(f"Amount is more than the pending balance ({inr_filter(balance)}).")

        new_paid = row["amount_paid"] + amount
        promised = row["promised_date"]
        if new_paid < row[bill["total"]] and clean("promised_date"):
            promise_errors = []
            promised, note = read_promise(promise_errors, row[bill["total"]] - new_paid)
            if promise_errors:
                raise ValueError(" ".join(promise_errors))
            if note:
                cur.execute(f"UPDATE {bill['table']} SET promise_note = %s WHERE {bill['id']} = %s", (note, bill_id))
        cur.execute(f"""INSERT INTO payments ({bill['id']}, amount, payment_method, payment_date, reference_no, notes)
                        VALUES (%s, %s, %s, NOW(), %s, %s)""", (bill_id, amount, method, reference_no, notes))
        cur.execute(f"""UPDATE {bill['table']} SET amount_paid = %s, payment_status = %s, promised_date = %s
                        WHERE {bill['id']} = %s""",
                    (new_paid, payment_status_for(row[bill["total"]], new_paid), promised, bill_id))
        db.commit()
        flash(f"Payment of {inr_filter(amount)} recorded for {label}.", "success")
    except ValueError as problem:
        db.rollback()
        flash(str(problem), "danger")
    except mysql.connector.Error:
        db.rollback()
        raise
    finally:
        cur.close()
    return redirect(url_for("payments"))


@app.route("/payments/delete/<int:payment_id>", methods=["POST"])
@login_required
def delete_payment(payment_id):
    """Remove a wrongly entered payment and put the amount back on its bill."""
    db = get_db()
    db.rollback()
    cur = db.cursor(dictionary=True)
    try:
        cur.execute("SELECT * FROM payments WHERE payment_id = %s", (payment_id,))
        payment = cur.fetchone()
        if not payment:
            abort(404)
        kind = "sale" if payment["sale_id"] else "service"
        bill = BILL_KINDS[kind]
        bill_id = payment[bill["id"]]
        cur.execute(f"SELECT * FROM {bill['table']} WHERE {bill['id']} = %s FOR UPDATE", (bill_id,))
        row = cur.fetchone()
        new_paid = max(row["amount_paid"] - payment["amount"], Decimal("0"))
        cur.execute("DELETE FROM payments WHERE payment_id = %s", (payment_id,))
        cur.execute(f"UPDATE {bill['table']} SET amount_paid = %s, payment_status = %s WHERE {bill['id']} = %s",
                    (new_paid, payment_status_for(row[bill["total"]], new_paid), bill_id))
        db.commit()
    except mysql.connector.Error:
        db.rollback()
        raise
    finally:
        cur.close()
    flash("Payment removed and the balance updated.", "success")
    return redirect(url_for("payments"))


# ---------------------------------------------------------------------------
# 11. MODULE 8 - SERVICE AND REPAIR
#     A service job = vehicle details + lubricants taken from stock
#     (service_items) + labour charge + GST, with payment tracking,
#     a PDF bill and a next-service reminder date.
# ---------------------------------------------------------------------------
SERVICE_TYPES = ("Oil Change", "General Service", "Greasing", "Brake Service", "Coolant Service",
                 "Gear Oil Change", "Hydraulic Service", "Repair Work", "Other")
REMINDER_DAYS = 7          # "due soon" = next service date within this many days


def services_due_list(limit=None):
    """
    Vehicles whose next service date is today, overdue, or within REMINDER_DAYS.
    Only the LATEST service of each vehicle counts (an older reminder is
    finished once the vehicle has come back).
    """
    sql = """
        SELECT sr.service_id, sr.service_number, sr.vehicle_number, sr.vehicle_model, sr.customer_name,
               sr.contact_number, sr.service_type, sr.next_service_date,
               DATEDIFF(sr.next_service_date, CURDATE()) AS days_left
        FROM service_records sr
        WHERE sr.next_service_date IS NOT NULL
          AND sr.next_service_date <= DATE_ADD(CURDATE(), INTERVAL %s DAY)
          AND NOT EXISTS (SELECT 1 FROM service_records later
                          WHERE later.vehicle_number = sr.vehicle_number
                            AND (later.service_date > sr.service_date
                                 OR (later.service_date = sr.service_date AND later.service_id > sr.service_id)))
        ORDER BY sr.next_service_date
    """
    rows = query_all(sql + (" LIMIT %s" if limit else ""),
                     (REMINDER_DAYS, limit) if limit else (REMINDER_DAYS,))
    return rows


@app.route("/services")
@login_required
def services():
    rows = query_all("""
        SELECT sr.*, (SELECT COUNT(*) FROM service_records v WHERE v.vehicle_number = sr.vehicle_number) AS visits
        FROM service_records sr ORDER BY sr.service_date DESC, sr.service_id DESC
    """)
    totals = {
        "billed": sum((r["total_cost"] for r in rows), Decimal("0")),
        "due": sum((r["total_cost"] - r["amount_paid"] for r in rows), Decimal("0")),
        "jobs_month": sum(1 for r in rows if r["service_date"] >= date.today().replace(day=1)),
    }
    return render_template("services.html", services=rows, totals=totals,
                           due=services_due_list(), service_types=SERVICE_TYPES)


def read_service_form(errors):
    """Read + validate the service form (everything except the product rows)."""
    data = {
        "customer_id": None,
        "customer_name": need_text(errors, clean("customer_name"), "Customer name", 120),
        "contact_number": need_phone(errors, clean("contact_number"), "Contact number"),
        "vehicle_number": need_text(errors, " ".join(clean("vehicle_number").upper().split()), "Vehicle number", 20),
        "vehicle_model": need_text(errors, clean("vehicle_model"), "Vehicle model", 80),
        "service_type": clean("service_type"),
        "odometer_km": None,
        "service_date": need_date(errors, clean("service_date"), "Service date"),
        "next_service_date": None,
        "service_description": need_text(errors, clean("service_description"), "Service description", 2000),
        "other_parts": clean("other_parts")[:255] or None,
        "labour_charge": need_decimal(errors, clean("labour_charge") or "0", "Labour charge"),
        "gst_percent": need_decimal(errors, clean("gst_percent") or "0", "GST %", Decimal("0"), Decimal("100")),
    }
    if data["service_type"] not in SERVICE_TYPES:
        errors.append("Choose a service type.")
    if clean("odometer_km"):
        data["odometer_km"] = need_int(errors, clean("odometer_km"), "Odometer reading", 0, 9_999_999)
    if clean("next_service_date"):
        data["next_service_date"] = need_date(errors, clean("next_service_date"), "Next service date")
        if data["next_service_date"] <= data["service_date"]:
            errors.append("Next service date must be after the service date.")
    if data["service_date"] > date.today():
        errors.append("Service date cannot be in the future.")
    customer_id = clean("customer_id")
    if customer_id:
        row = query_one("SELECT customer_id FROM customers WHERE customer_id = %s", (customer_id,))
        if row:
            data["customer_id"] = row["customer_id"]
        else:
            errors.append("Selected customer does not exist.")
    return data


def service_form_page(service=None, items=None):
    """Shows the add / edit service page."""
    products = stock_products_for_js()
    if items:      # editing: products already on this job must be choosable even if stock is now 0
        known = {p["product_id"] for p in products}
        for it in items:
            if it["product_id"] not in known:
                products.append({"product_id": it["product_id"], "product_name": it["product_name"],
                                 "brand": it["brand"], "quantity": 0,
                                 "selling_price": float(it["selling_price"]),
                                 "label": product_label(it)})
        # on the edit page, the units already used by this job count as available
        used = {}
        for it in items:
            used[it["product_id"]] = used.get(it["product_id"], 0) + it["quantity"]
        for p in products:
            p["quantity"] += used.get(p["product_id"], 0)
    customers_list = query_all("SELECT customer_id, customer_name, phone FROM customers ORDER BY customer_name")
    existing_rows = [{"product_id": it["product_id"], "quantity": it["quantity"]} for it in (items or [])]
    return render_template("service_form.html", service=service, products=products,
                           existing_rows=existing_rows, customers=customers_list,
                           service_types=SERVICE_TYPES, default_gst=app.config["DEFAULT_GST_PERCENT"])


def save_service_rows(cur, service_id, d, wanted):
    """Takes stock for the job, stores its items and returns the money totals."""
    lines, parts_total = take_stock(cur, wanted) if wanted else ([], Decimal("0"))
    for pid, qty, unit_price, line_total in lines:
        cur.execute("""INSERT INTO service_items (service_id, product_id, quantity, unit_price, line_total)
                       VALUES (%s, %s, %s, %s, %s)""", (service_id, pid, qty, unit_price, line_total))
    taxable = parts_total + d["labour_charge"]
    gst_amount = money(taxable * d["gst_percent"] / 100)
    return {"parts_total": parts_total, "gst_amount": gst_amount, "total_cost": money(taxable + gst_amount)}


@app.route("/services/new", methods=["GET", "POST"])
@login_required
def new_service():
    if request.method == "GET":
        return service_form_page()
    errors = []
    d = read_service_form(errors)
    wanted = read_item_rows(errors)
    amount_paid = need_decimal(errors, clean("amount_paid") or "0", "Amount paid now")
    method = clean("payment_method")
    if amount_paid > 0 and method not in PAYMENT_METHODS:
        errors.append("Choose a payment method (Cash, UPI or Bank Transfer).")
    if not wanted and d["labour_charge"] <= 0:
        errors.append("Add at least one product or a labour charge.")
    if errors:
        get_db().rollback()
        flash_errors(errors)
        return redirect(url_for("new_service"))

    # service record + items + stock reduction + first payment: ONE transaction
    db = get_db()
    db.rollback()
    cur = db.cursor(dictionary=True)
    try:
        cur.execute("""
            INSERT INTO service_records (service_number, customer_id, customer_name, contact_number,
                vehicle_number, vehicle_model, service_type, odometer_km, service_date, next_service_date,
                service_description, other_parts, labour_charge, gst_percent, total_cost)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0)
        """, ("TMP-" + uuid.uuid4().hex, d["customer_id"], d["customer_name"], d["contact_number"],
              d["vehicle_number"], d["vehicle_model"], d["service_type"], d["odometer_km"], d["service_date"],
              d["next_service_date"], d["service_description"], d["other_parts"], d["labour_charge"],
              d["gst_percent"]))
        service_id = cur.lastrowid
        service_number = f"HRS-SRV-{service_id:05d}"
        totals = save_service_rows(cur, service_id, d, wanted)
        if amount_paid > totals["total_cost"]:
            raise ValueError(f"Amount paid cannot be more than the total ({inr_filter(totals['total_cost'])}).")
        promise_errors = []
        promised_date, promise_note = read_promise(promise_errors, totals["total_cost"] - amount_paid)
        if promise_errors:
            raise ValueError(" ".join(promise_errors))
        cur.execute("""UPDATE service_records SET service_number=%s, parts_total=%s, gst_amount=%s, total_cost=%s,
                              amount_paid=%s, payment_status=%s, promised_date=%s, promise_note=%s
                       WHERE service_id=%s""",
                    (service_number, totals["parts_total"], totals["gst_amount"], totals["total_cost"],
                     amount_paid, payment_status_for(totals["total_cost"], amount_paid),
                     promised_date, promise_note, service_id))
        if amount_paid > 0:
            cur.execute("""INSERT INTO payments (service_id, amount, payment_method, payment_date, reference_no, notes)
                           VALUES (%s, %s, %s, NOW(), %s, %s)""",
                        (service_id, amount_paid, method, clean("reference_no")[:60] or None, "Paid at service"))
        db.commit()
    except ValueError as problem:
        db.rollback()
        flash(str(problem), "danger")
        return redirect(url_for("new_service"))
    except mysql.connector.Error:
        db.rollback()
        raise
    finally:
        cur.close()
    flash(f"Service {service_number} saved for {d['vehicle_number']}. Stock updated.", "success")
    return redirect(url_for("service_detail", service_id=service_id))


def load_service(service_id):
    service = query_one("""
        SELECT sr.*, c.email, c.address
        FROM service_records sr LEFT JOIN customers c ON c.customer_id = sr.customer_id
        WHERE sr.service_id = %s
    """, (service_id,))
    if not service:
        abort(404)
    items = query_all("""
        SELECT i.*, p.product_name, p.brand, p.selling_price
        FROM service_items i JOIN products p ON p.product_id = i.product_id
        WHERE i.service_id = %s ORDER BY i.service_item_id
    """, (service_id,))
    payments_rows = query_all("SELECT * FROM payments WHERE service_id = %s ORDER BY payment_date, payment_id",
                              (service_id,))
    return service, items, payments_rows


@app.route("/services/<int:service_id>")
@login_required
def service_detail(service_id):
    service, items, payments_rows = load_service(service_id)
    return render_template("service_detail.html", service=service, items=items, payments=payments_rows,
                           balance=service["total_cost"] - service["amount_paid"])


@app.route("/services/<int:service_id>/edit", methods=["GET", "POST"])
@login_required
def edit_service(service_id):
    service, items, _ = load_service(service_id)
    if request.method == "GET":
        return service_form_page(service, items)
    errors = []
    d = read_service_form(errors)
    wanted = read_item_rows(errors)
    if not wanted and d["labour_charge"] <= 0:
        errors.append("Add at least one product or a labour charge.")
    if errors:
        get_db().rollback()
        flash_errors(errors)
        return redirect(url_for("edit_service", service_id=service_id))

    db = get_db()
    db.rollback()
    cur = db.cursor(dictionary=True)
    try:
        cur.execute("SELECT amount_paid FROM service_records WHERE service_id = %s FOR UPDATE", (service_id,))
        paid = cur.fetchone()["amount_paid"]
        # 1. put the old products back on the shelf, 2. take the new ones (same transaction)
        cur.execute("SELECT product_id, quantity FROM service_items WHERE service_id = %s", (service_id,))
        for old in cur.fetchall():
            cur.execute("UPDATE products SET quantity = quantity + %s WHERE product_id = %s",
                        (old["quantity"], old["product_id"]))
        cur.execute("DELETE FROM service_items WHERE service_id = %s", (service_id,))
        totals = save_service_rows(cur, service_id, d, wanted)
        if totals["total_cost"] < paid:
            raise ValueError(f"The new total ({inr_filter(totals['total_cost'])}) is less than the amount already "
                             f"paid ({inr_filter(paid)}). Remove a payment on the Payments page first.")
        promise_errors = []
        promised_date, promise_note = read_promise(promise_errors, totals["total_cost"] - paid)
        if promise_errors:
            raise ValueError(" ".join(promise_errors))
        cur.execute("""
            UPDATE service_records SET customer_id=%s, customer_name=%s, contact_number=%s, vehicle_number=%s,
                vehicle_model=%s, service_type=%s, odometer_km=%s, service_date=%s, next_service_date=%s,
                service_description=%s, other_parts=%s, labour_charge=%s, gst_percent=%s, parts_total=%s,
                gst_amount=%s, total_cost=%s, payment_status=%s, promised_date=%s, promise_note=%s
            WHERE service_id=%s
        """, (d["customer_id"], d["customer_name"], d["contact_number"], d["vehicle_number"], d["vehicle_model"],
              d["service_type"], d["odometer_km"], d["service_date"], d["next_service_date"],
              d["service_description"], d["other_parts"], d["labour_charge"], d["gst_percent"],
              totals["parts_total"], totals["gst_amount"], totals["total_cost"],
              payment_status_for(totals["total_cost"], paid), promised_date, promise_note, service_id))
        db.commit()
    except ValueError as problem:
        db.rollback()
        flash(str(problem), "danger")
        return redirect(url_for("edit_service", service_id=service_id))
    except mysql.connector.Error:
        db.rollback()
        raise
    finally:
        cur.close()
    flash(f"Service {service['service_number']} updated. Stock adjusted.", "success")
    return redirect(url_for("service_detail", service_id=service_id))


@app.route("/services/<int:service_id>/delete", methods=["POST"])
@login_required
def delete_service(service_id):
    """Delete a job: its products go back into stock; items and payments are removed (cascade)."""
    db = get_db()
    db.rollback()
    cur = db.cursor(dictionary=True)
    try:
        cur.execute("SELECT service_number FROM service_records WHERE service_id = %s FOR UPDATE", (service_id,))
        service = cur.fetchone()
        if not service:
            abort(404)
        cur.execute("SELECT product_id, quantity FROM service_items WHERE service_id = %s", (service_id,))
        for item in cur.fetchall():
            cur.execute("UPDATE products SET quantity = quantity + %s WHERE product_id = %s",
                        (item["quantity"], item["product_id"]))
        cur.execute("DELETE FROM service_records WHERE service_id = %s", (service_id,))
        db.commit()
    except mysql.connector.Error:
        db.rollback()
        raise
    finally:
        cur.close()
    flash(f"Service {service['service_number']} deleted and stock restored.", "success")
    return redirect(url_for("services"))


@app.route("/services/<int:service_id>/bill")
@login_required
def download_service_bill(service_id):
    service, items, payments_rows = load_service(service_id)
    filename = service["service_number"] + ".pdf"
    path = os.path.join(app.config["INVOICE_FOLDER"], filename)
    build_service_pdf(path, business_details(), service, items, payments_rows)
    return send_file(path, as_attachment=True, download_name=filename, mimetype="application/pdf")


@app.route("/services/history")
@login_required
def service_history():
    """All previous services of one vehicle."""
    vehicle = " ".join((request.args.get("vehicle") or "").upper().split())
    if not vehicle:
        return redirect(url_for("services"))
    rows = query_all("SELECT * FROM service_records WHERE vehicle_number = %s ORDER BY service_date DESC, service_id DESC",
                     (vehicle,))
    for row in rows:
        row["items"] = query_all("""
            SELECT i.quantity, p.product_name, p.brand FROM service_items i
            JOIN products p ON p.product_id = i.product_id WHERE i.service_id = %s
        """, (row["service_id"],))
    total = sum((r["total_cost"] for r in rows), Decimal("0"))
    return render_template("service_history.html", vehicle=vehicle, services=rows, total=total)


# ---------------------------------------------------------------------------
# 11b. AI FEATURES (version 5): Ask HRS, Smart restock, payment reminders
# ---------------------------------------------------------------------------
SETTINGS_FILE = os.path.join(os.path.abspath(os.path.dirname(__file__)), "db_settings.json")
AI_DEFAULTS = {"provider": "", "gemini_key": "", "gemini_model": "", "groq_key": "", "groq_model": "",
               "claude_key": "", "claude_model": "", "anthropic_key": "", "ai_model": ""}


def active_ai_name():
    provider, key, _ = hrs_ai.active_ai(ai_settings())
    return hrs_ai.PROVIDERS[provider] if key else ""


def ai_settings():
    saved = {}
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as fh:
                saved = json.load(fh).get("ai", {})
        except (OSError, ValueError):
            saved = {}
    return {**AI_DEFAULTS, **saved}


def save_ai_settings(values):
    data = {}
    if os.path.exists(SETTINGS_FILE):
        with open(SETTINGS_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
    data["ai"] = {**AI_DEFAULTS, **data.get("ai", {}), **values}
    with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


def restock_predictions():
    """Smart restock: days of stock left and how much to reorder, for every product."""
    products = query_all("""SELECT product_id, product_name, brand, category, quantity, low_stock_threshold,
                                   selling_price, purchase_price FROM products""")
    sold = {}
    for row in query_all("""
        SELECT i.product_id, SUM(i.quantity) AS units FROM sale_items i JOIN sales s ON s.sale_id = i.sale_id
        WHERE s.sale_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY) GROUP BY i.product_id
        UNION ALL
        SELECT i.product_id, SUM(i.quantity) FROM service_items i JOIN service_records r ON r.service_id = i.service_id
        WHERE r.service_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY) GROUP BY i.product_id
    """):
        sold[row["product_id"]] = sold.get(row["product_id"], 0) + int(row["units"])
    return hrs_ai.restock_plan(products, sold)


def unpaid_bills():
    """Every bill with money due, most urgent promised date first (used by Ask HRS and reminders)."""
    rows = query_all("""
        SELECT 'sale' AS kind, s.sale_id AS id, s.invoice_number AS number, s.total_amount - s.amount_paid AS balance,
               s.promised_date, COALESCE(c.customer_name, 'Walk-in Customer') AS customer, c.phone
        FROM sales s LEFT JOIN customers c ON c.customer_id = s.customer_id WHERE s.amount_paid < s.total_amount
        UNION ALL
        SELECT 'service', service_id, service_number, total_cost - amount_paid, promised_date, customer_name,
               contact_number
        FROM service_records WHERE amount_paid < total_cost
    """)
    today = date.today()
    for r in rows:
        r["days_left"] = (r["promised_date"] - today).days if r["promised_date"] else None
    rows.sort(key=lambda r: (r["days_left"] is None, r["days_left"] if r["days_left"] is not None else 0))
    return rows


def shop_snapshot():
    """A summary of the shop's numbers. This is ALL the AI ever sees (read-only)."""
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    last_month_end = month_start - timedelta(days=1)
    last_month_start = last_month_end.replace(day=1)
    periods = {"today": (today, today), "yesterday": (today - timedelta(days=1), today - timedelta(days=1)),
               "week": (week_start, today), "month": (month_start, today),
               "last_month": (last_month_start, last_month_end), "total": (date(2000, 1, 1), today)}
    sales, profit = {}, {}
    for key, (start, end) in periods.items():
        s = query_one("""SELECT COUNT(*) AS bills, COALESCE(SUM(total_amount), 0) AS total FROM sales
                         WHERE DATE(sale_date) BETWEEN %s AND %s""", (start, end))
        v = query_one("""SELECT COUNT(*) AS jobs, COALESCE(SUM(total_cost), 0) AS total,
                                COALESCE(SUM(labour_charge), 0) AS labour FROM service_records
                         WHERE service_date BETWEEN %s AND %s""", (start, end))
        sales[key] = {"bills": s["bills"], "sales": s["total"], "jobs": v["jobs"], "services": v["total"],
                      "total": s["total"] + v["total"]}
        m = query_one("""
            SELECT COALESCE(SUM(x.line_total), 0) AS revenue, COALESCE(SUM(x.quantity * p.purchase_price), 0) AS cost
            FROM (SELECT i.product_id, i.quantity, i.line_total FROM sale_items i JOIN sales s ON s.sale_id = i.sale_id
                  WHERE DATE(s.sale_date) BETWEEN %s AND %s
                  UNION ALL
                  SELECT i.product_id, i.quantity, i.line_total FROM service_items i
                  JOIN service_records r ON r.service_id = i.service_id WHERE r.service_date BETWEEN %s AND %s) x
            JOIN products p ON p.product_id = x.product_id""", (start, end, start, end))
        profit[key] = {"revenue": m["revenue"], "cost": m["cost"], "profit": m["revenue"] - m["cost"],
                       "labour": v["labour"]}
    counts = followup_counts()
    dues = [{"customer": b["customer"], "number": b["number"], "balance": b["balance"],
             "promised_date": b["promised_date"], "days_left": b["days_left"],
             "reminders_sent": counts.get(f"{b['kind']}:{b['id']}", {}).get("reminders", 0),
             "last_reminder": (counts.get(f"{b['kind']}:{b['id']}", {}).get("last") or "never")}
            for b in unpaid_bills()]
    followups = [{"when": f["created_at"], "type": f["kind"], "bill": f["number"], "customer": f["customer"],
                  "text": f["message"][:160]} for f in query_all("""
        SELECT f.created_at, f.kind, f.message, COALESCE(s.invoice_number, r.service_number) AS number,
               COALESCE(c.customer_name, r.customer_name, 'Walk-in Customer') AS customer
        FROM bill_followups f
        LEFT JOIN sales s ON s.sale_id = f.sale_id LEFT JOIN customers c ON c.customer_id = s.customer_id
        LEFT JOIN service_records r ON r.service_id = f.service_id
        WHERE f.created_at >= DATE_SUB(NOW(), INTERVAL 30 DAY) ORDER BY f.created_at DESC LIMIT 25""")]
    restock = [{k: r[k] for k in ("product_name", "brand", "quantity", "days_left", "reorder_qty", "status", "sold_30")}
               for r in restock_predictions()]
    top_products = [{"name": product_label(r), "units": int(r["units"]), "value": r["value"]} for r in query_all("""
        SELECT p.product_name, p.brand, SUM(x.quantity) AS units, SUM(x.line_total) AS value
        FROM (SELECT i.product_id, i.quantity, i.line_total FROM sale_items i JOIN sales s ON s.sale_id = i.sale_id
              WHERE s.sale_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
              UNION ALL
              SELECT i.product_id, i.quantity, i.line_total FROM service_items i
              JOIN service_records r ON r.service_id = i.service_id
              WHERE r.service_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)) x
        JOIN products p ON p.product_id = x.product_id
        GROUP BY p.product_id, p.product_name, p.brand ORDER BY value DESC LIMIT 8""")]
    top_customers = [{"name": r["customer_name"], "spent": r["spent"], "bills": r["bills"]} for r in query_all("""
        SELECT c.customer_name, COUNT(s.sale_id) AS bills, SUM(s.total_amount) AS spent
        FROM customers c JOIN sales s ON s.customer_id = c.customer_id
        GROUP BY c.customer_id, c.customer_name ORDER BY spent DESC LIMIT 5""")]
    services_due = [{"vehicle": d["vehicle_number"], "customer": d["customer_name"], "phone": d["contact_number"],
                     "days_left": int(d["days_left"]), "due_date": d["next_service_date"]} for d in services_due_list()]
    counts = query_one("""SELECT (SELECT COUNT(*) FROM customers) AS customers, (SELECT COUNT(*) FROM suppliers) AS suppliers,
                                 (SELECT COUNT(*) FROM products) AS products""")
    products = query_all("""SELECT product_id, product_name, brand, category, quantity, selling_price, purchase_price
                            FROM products ORDER BY product_name""")
    sold30 = {r["product_id"]: r for r in restock_predictions()}
    for p in products:
        p["margin"] = p["selling_price"] - p["purchase_price"]
        p["margin_pct"] = round(float(p["margin"]) / float(p["selling_price"]) * 100, 1) if p["selling_price"] else 0
        p["sold_30"] = sold30[p["product_id"]]["sold_30"] if p["product_id"] in sold30 else 0
        p["profit_30"] = p["margin"] * p["sold_30"]
    gst = query_one("""SELECT COALESCE(SUM(gst_amount), 0) AS sales_gst FROM sales WHERE sale_date >= %s""", (month_start,))
    gst_s = query_one("""SELECT COALESCE(SUM(gst_amount), 0) AS g FROM service_records WHERE service_date >= %s""", (month_start,))
    customers = [{"name": c["customer_name"], "phone": c["phone"], "bills": c["bills"], "spent": c["spent"],
                  "owes": c["owes"], "last_purchase": c["last_purchase"]} for c in query_all("""
        SELECT c.customer_name, c.phone, COUNT(s.sale_id) AS bills, COALESCE(SUM(s.total_amount), 0) AS spent,
               COALESCE(SUM(s.total_amount - s.amount_paid), 0) AS owes, DATE(MAX(s.sale_date)) AS last_purchase
        FROM customers c LEFT JOIN sales s ON s.customer_id = c.customer_id
        GROUP BY c.customer_id, c.customer_name, c.phone ORDER BY COALESCE(SUM(s.total_amount - s.amount_paid), 0) > 0 DESC, spent DESC LIMIT 80""")]
    suppliers = query_all("SELECT supplier_name AS name, contact_number AS phone, products_supplied FROM suppliers")
    recent_bills = [{"number": b["invoice_number"], "date": b["sale_date"].date(), "customer": b["customer"],
                     "total": b["total_amount"], "paid": b["amount_paid"], "status": b["payment_status"],
                     "items": b["items"]} for b in query_all("""
        SELECT s.invoice_number, s.sale_date, s.total_amount, s.amount_paid, s.payment_status,
               COALESCE(c.customer_name, 'Walk-in') AS customer,
               (SELECT GROUP_CONCAT(CONCAT(p.product_name, ' x', i.quantity) SEPARATOR ', ')
                FROM sale_items i JOIN products p ON p.product_id = i.product_id WHERE i.sale_id = s.sale_id) AS items
        FROM sales s LEFT JOIN customers c ON c.customer_id = s.customer_id
        ORDER BY s.sale_date DESC LIMIT 20""")]
    recent_services = query_all("""
        SELECT service_number AS number, service_date AS date, customer_name AS customer, vehicle_number AS vehicle,
               vehicle_model AS model, service_type AS type, total_cost AS total, amount_paid AS paid,
               payment_status AS status, next_service_date AS next_service
        FROM service_records ORDER BY service_date DESC, service_id DESC LIMIT 15""")
    monthly = query_all("""
        SELECT m.ym AS month, COALESCE(SUM(m.sales), 0) AS sales, COALESCE(SUM(m.services), 0) AS services FROM (
            SELECT DATE_FORMAT(sale_date, '%Y-%m') AS ym, total_amount AS sales, 0 AS services FROM sales
            WHERE sale_date >= DATE_SUB(CURDATE(), INTERVAL 6 MONTH)
            UNION ALL
            SELECT DATE_FORMAT(service_date, '%Y-%m'), 0, total_cost FROM service_records
            WHERE service_date >= DATE_SUB(CURDATE(), INTERVAL 6 MONTH)) m
        GROUP BY m.ym ORDER BY m.ym""")
    daily = query_all("""
        SELECT DATE(sale_date) AS day, COUNT(*) AS bills, SUM(total_amount) AS sales FROM sales
        WHERE sale_date >= DATE_SUB(CURDATE(), INTERVAL 14 DAY) GROUP BY DATE(sale_date) ORDER BY day""")
    return {"shop": app.config["BUSINESS_NAME"], "today": today, "sales": sales, "profit": profit,
            "customers": customers, "suppliers": suppliers, "reminders_and_replies_last_30_days": followups, "recent_bills": recent_bills,
            "recent_services": recent_services, "monthly_totals_last_6_months": monthly,
            "daily_sales_last_14_days": daily,
            "dues": dues, "dues_total": sum((d["balance"] for d in dues), Decimal("0")),
            "restock": restock, "top_products": top_products, "top_customers": top_customers,
            "services_due": services_due, "services_month": {"jobs": sales["month"]["jobs"],
                                                             "total": sales["month"]["services"]},
            "counts": counts, "products": products,
            "gst_month": gst["sales_gst"] + gst_s["g"]}


@app.route("/ask", methods=["POST"])
@login_required
def ask_hrs():
    """Ask HRS: returns the answer as JSON for the chat box on the dashboard."""
    question = (request.form.get("question") or "").strip()
    if not question:
        return {"answer": "Type a question first, for example: " + hrs_ai.EXAMPLES[0], "source": "Built-in", "note": ""}
    try:
        history = json.loads(request.form.get("history") or "[]")
        history = history if isinstance(history, list) else []
    except ValueError:
        history = []
    settings = ai_settings()
    # if the saved model name has been retired, the chatbot picks a new one and remembers it here
    settings["_save_model"] = lambda provider, model: save_ai_settings({f"{provider}_model": model})
    return hrs_ai.answer(question, shop_snapshot(), settings, history)


@app.route("/payments/remind", methods=["POST"])
@login_required
def whatsapp_payment_reminder():
    """Opens WhatsApp with a polite reminder (AI-written if an AI key is set) for one unpaid bill."""
    key = clean("bill")
    kind, _, raw = key.partition(":")
    bill = next((b for b in unpaid_bills() if b["kind"] == kind and str(b["id"]) == raw), None)
    if not bill:
        flash("That bill is already fully paid.", "info")
        return redirect(url_for("payments"))
    phone = hrs_ai.normalize_phone(bill["phone"])
    if not phone:
        flash("This customer has no valid phone number. Add one on the Customers page.", "warning")
        return redirect(url_for("payments"))
    settings = ai_settings()
    text, _ = hrs_ai.reminder_message({"customer_name": bill["customer"], "number": bill["number"],
                                       "balance": bill["balance"], "promised_date": bill["promised_date"],
                                       "days_left": bill["days_left"]},
                                      app.config["BUSINESS_NAME"].title().replace("Hrs", "HRS"), settings)
    add_followup(kind, bill["id"], "Reminder", text)
    return redirect("https://wa.me/" + phone.lstrip("+") + "?text=" + urllib.parse.quote(text, safe=""))


def add_followup(kind, bill_id, what, message, new_date=None):
    """Save one line of reminder history (a reminder sent, or a customer reply)."""
    col = "sale_id" if kind == "sale" else "service_id"
    execute(f"INSERT INTO bill_followups ({col}, kind, message, new_promised_date) VALUES (%s, %s, %s, %s)",
            (bill_id, what, message, new_date))


def followup_counts():
    """{'sale:6': {'reminders': 2, 'last': datetime, 'replies': 1}, ...} for every bill with history."""
    counts = {}
    for r in query_all("""
        SELECT IF(sale_id IS NULL, CONCAT('service:', service_id), CONCAT('sale:', sale_id)) AS bill,
               SUM(kind = 'Reminder') AS reminders, SUM(kind = 'Reply') AS replies,
               MAX(IF(kind = 'Reminder', created_at, NULL)) AS last_reminder
        FROM bill_followups GROUP BY bill"""):
        counts[r["bill"]] = {"reminders": int(r["reminders"] or 0), "replies": int(r["replies"] or 0),
                             "last": r["last_reminder"]}
    return counts


def find_bill(kind, bill_id):
    """One invoice or service job (paid or not) with its balance, for the reminder history page."""
    if kind == "sale":
        b = query_one("""
            SELECT s.sale_id AS id, s.invoice_number AS number, s.sale_date AS date, s.total_amount AS total,
                   s.amount_paid AS paid, s.promised_date, s.promise_note, c.phone,
                   COALESCE(c.customer_name, 'Walk-in Customer') AS customer
            FROM sales s LEFT JOIN customers c ON c.customer_id = s.customer_id WHERE s.sale_id = %s""", (bill_id,))
        if b:
            b.update(kind="sale", label=b["number"], type="Invoice", link=url_for("sale_detail", sale_id=bill_id))
    elif kind == "service":
        b = query_one("""
            SELECT service_id AS id, service_number AS number, service_date AS date, total_cost AS total,
                   amount_paid AS paid, promised_date, promise_note, contact_number AS phone,
                   customer_name AS customer, vehicle_number
            FROM service_records WHERE service_id = %s""", (bill_id,))
        if b:
            b.update(kind="service", label=f"{b['number']} · {b['vehicle_number']}", type="Service",
                     link=url_for("service_detail", service_id=bill_id))
    else:
        b = None
    if b:
        b["balance"] = b["total"] - b["paid"]
        b["key"] = f"{kind}:{bill_id}"
    return b


@app.route("/payments/history/<kind>/<int:bill_id>")
@login_required
def reminder_history(kind, bill_id):
    """Reminder history of one bill: every WhatsApp reminder sent and every reply noted."""
    bill = find_bill(kind, bill_id)
    if not bill:
        abort(404)
    col = "sale_id" if kind == "sale" else "service_id"
    entries = query_all(f"SELECT * FROM bill_followups WHERE {col} = %s ORDER BY created_at DESC, followup_id DESC",
                        (bill_id,))
    return render_template("reminder_history.html", bill=bill, entries=entries)


@app.route("/payments/history/<kind>/<int:bill_id>/reply", methods=["POST"])
@login_required
def save_reply(kind, bill_id):
    """Note what the customer replied, and optionally change the promised date."""
    bill = find_bill(kind, bill_id)
    if not bill:
        abort(404)
    reply = clean("reply")[:1000]
    raw_date = clean("promised_date")
    errors, new_date = [], None
    if not reply:
        errors.append("Type what the customer replied.")
    if raw_date:
        new_date = need_date(errors, raw_date, "New promised date")
        if new_date < date.today():
            errors.append("The new promised date cannot be in the past.")
        if bill["balance"] <= 0:
            new_date = None   # already fully paid: nothing to promise
    if errors:
        flash_errors(errors)
        return redirect(url_for("reminder_history", kind=kind, bill_id=bill_id))
    add_followup(kind, bill_id, "Reply", reply, new_date)
    if new_date:
        table, col = ("sales", "sale_id") if kind == "sale" else ("service_records", "service_id")
        execute(f"UPDATE {table} SET promised_date = %s, promise_note = %s WHERE {col} = %s",
                (new_date, reply[:255], bill_id))
        flash(f"Reply saved. The promised date is now {new_date.strftime('%d-%m-%Y')}.", "success")
    else:
        flash("Reply saved.", "success")
    return redirect(url_for("reminder_history", kind=kind, bill_id=bill_id))


@app.route("/payments/history/entry/<int:followup_id>/delete", methods=["POST"])
@login_required
def delete_followup(followup_id):
    row = query_one("SELECT sale_id, service_id FROM bill_followups WHERE followup_id = %s", (followup_id,))
    if not row:
        abort(404)
    execute("DELETE FROM bill_followups WHERE followup_id = %s", (followup_id,))
    flash("Entry removed from the history.", "info")
    if row["sale_id"]:
        return redirect(url_for("reminder_history", kind="sale", bill_id=row["sale_id"]))
    return redirect(url_for("reminder_history", kind="service", bill_id=row["service_id"]))


@app.route("/payments/promise", methods=["POST"])
@login_required
def set_promise():
    """Set or change the promised payment date of an unpaid bill."""
    key = clean("bill")
    kind, _, raw = key.partition(":")
    bill = next((b for b in unpaid_bills() if b["kind"] == kind and str(b["id"]) == raw), None)
    if not bill:
        flash("That bill is already fully paid.", "info")
        return redirect(url_for("payments"))
    errors = []
    promised, note = read_promise(errors, bill["balance"])
    if errors:
        flash_errors(errors)
    else:
        table, col = ("sales", "sale_id") if kind == "sale" else ("service_records", "service_id")
        execute(f"UPDATE {table} SET promised_date = %s, promise_note = %s WHERE {col} = %s", (promised, note, bill["id"]))
        flash(f"Promised date for {bill['number']} set to {promised.strftime('%d-%m-%Y')}.", "success")
    return redirect(url_for("payments"))


@app.route("/settings/ai", methods=["GET", "POST"])
@login_required
def ai_settings_page():
    settings = ai_settings()
    if request.method == "POST":
        provider = clean("provider")
        values = {"provider": provider if provider in hrs_ai.PROVIDERS else ""}
        for p in hrs_ai.PROVIDERS:
            typed = clean(f"{p}_key")
            # an empty box keeps the saved key; "-" removes it
            values[f"{p}_key"] = settings.get(f"{p}_key", "") if not typed else ("" if typed == "-" else typed)
            values[f"{p}_model"] = clean(f"{p}_model")
        if values["provider"] and not values[f"{values['provider']}_key"]:
            flash(f"Paste the API key for {hrs_ai.PROVIDERS[values['provider']]} first.", "danger")
        else:
            save_ai_settings(values)
            flash("AI settings saved. Try a question in Ask HRS on the dashboard, or press Test.", "success")
            return redirect(url_for("ai_settings_page"))
        settings = {**settings, **values}
    states = {p: (("saved, ends in " + settings[f"{p}_key"][-4:]) if settings.get(f"{p}_key") else "not set")
              for p in hrs_ai.PROVIDERS}
    provider, key, model = hrs_ai.active_ai(settings)
    return render_template("ai_settings.html", settings=settings, providers=hrs_ai.PROVIDERS,
                           default_models=hrs_ai.DEFAULT_MODELS, states=states, active=provider if key else "")


@app.route("/settings/ai/test", methods=["POST"])
@login_required
def ai_settings_test():
    settings = ai_settings()
    provider, key, model = hrs_ai.active_ai(settings)
    if not key:
        flash("Choose an AI service and save its key first.", "warning")
        return redirect(url_for("ai_settings_page"))
    try:
        try:
            text = hrs_ai.chat(provider, key, model, "You are a helpful assistant.",
                               [{"role": "user", "content": "Reply with one short friendly sentence confirming you are working."}], 80)
        except hrs_ai.AIError as error:
            if str(error) != "MODEL_NOT_FOUND":
                raise
            better = hrs_ai.pick_model(provider, key)
            if not better:
                raise hrs_ai.AIError(f"The model '{model}' is not available for this key.")
            save_ai_settings({f"{provider}_model": better})
            model = better
            text = hrs_ai.chat(provider, key, model, "You are a helpful assistant.",
                               [{"role": "user", "content": "Reply with one short friendly sentence confirming you are working."}], 80)
        flash(f"Connected to {hrs_ai.PROVIDERS[provider]} (model {model}). The AI says: {text}", "success")
    except hrs_ai.AIError as error:
        flash(f"Test failed: {error}", "danger")
    return redirect(url_for("ai_settings_page"))


# ---------------------------------------------------------------------------
# 12. MODULE 9 - REPORTS AND ANALYTICS
# ---------------------------------------------------------------------------
@app.route("/reports")
@login_required
def reports():
    # ---- which day / month the user asked for (defaults: today / this month) ----
    try:
        day = datetime.strptime(request.args.get("day", ""), "%Y-%m-%d").date()
    except ValueError:
        day = date.today()
    try:
        month_start = datetime.strptime(request.args.get("month", ""), "%Y-%m").date()
    except ValueError:
        month_start = date.today().replace(day=1)
    next_month = (month_start + timedelta(days=32)).replace(day=1)

    # ---- daily sales report ----
    daily_sales = query_all("""
        SELECT s.sale_id, s.invoice_number, s.sale_date, s.subtotal, s.discount_amount, s.gst_amount,
               s.total_amount, s.payment_status,
               COALESCE(c.customer_name, 'Walk-in Customer') AS customer_name
        FROM sales s LEFT JOIN customers c ON c.customer_id = s.customer_id
        WHERE s.sale_date >= %s AND s.sale_date < %s
        ORDER BY s.sale_date
    """, (day, day + timedelta(days=1)))
    daily_total = sum((s["total_amount"] for s in daily_sales), Decimal("0"))

    # ---- monthly sales report (one row per day of the chosen month) ----
    monthly_rows = query_all("""
        SELECT DATE(sale_date) AS d, COUNT(*) AS invoices, SUM(gst_amount) AS gst,
               SUM(total_amount) AS total
        FROM sales WHERE sale_date >= %s AND sale_date < %s
        GROUP BY DATE(sale_date) ORDER BY d
    """, (month_start, next_month))
    monthly_total = sum((r["total"] for r in monthly_rows), Decimal("0"))
    monthly_invoices = sum(r["invoices"] for r in monthly_rows)

    # ---- overall figures ----
    overall = query_one("""
        SELECT COUNT(*) AS invoices, COALESCE(SUM(total_amount), 0) AS revenue,
               COALESCE(SUM(gst_amount), 0) AS gst, COALESCE(SUM(amount_paid), 0) AS received,
               COALESCE(SUM(total_amount - amount_paid), 0) AS pending
        FROM sales
    """)

    # ---- service report (by type of work) ----
    service_report = query_all("""
        SELECT service_type, COUNT(*) AS jobs, SUM(parts_total) AS parts, SUM(labour_charge) AS labour,
               SUM(total_cost) AS total, SUM(total_cost - amount_paid) AS pending
        FROM service_records GROUP BY service_type ORDER BY total DESC
    """)
    service_total = sum((r["total"] for r in service_report), Decimal("0"))

    # ---- product-wise sales ----
    product_sales = query_all("""
        SELECT p.product_name, p.brand, p.category,
               SUM(i.quantity) AS units_sold, SUM(i.line_total) AS sales_value
        FROM (SELECT product_id, quantity, line_total FROM sale_items
              UNION ALL
              SELECT product_id, quantity, line_total FROM service_items) i
        JOIN products p ON p.product_id = i.product_id
        GROUP BY p.product_id, p.product_name, p.brand, p.category
        ORDER BY sales_value DESC
    """)

    # ---- stock availability + low stock ----
    stock = query_all("""
        SELECT product_id, product_name, brand, category, quantity, low_stock_threshold,
               purchase_price, selling_price, (quantity * purchase_price) AS stock_value
        FROM products ORDER BY product_name
    """)
    low_stock = [p for p in stock if p["quantity"] <= p["low_stock_threshold"]]
    stock_value = sum((p["stock_value"] for p in stock), Decimal("0"))

    # ---- customer purchase report ----
    customer_report = query_all("""
        SELECT c.customer_id, c.customer_name, c.phone, COUNT(s.sale_id) AS invoices,
               COALESCE(SUM(s.total_amount), 0) AS total_spent,
               COALESCE(SUM(s.amount_paid), 0) AS paid,
               COALESCE(SUM(s.total_amount - s.amount_paid), 0) AS balance,
               MAX(s.sale_date) AS last_purchase
        FROM customers c LEFT JOIN sales s ON s.customer_id = c.customer_id
        GROUP BY c.customer_id, c.customer_name, c.phone
        ORDER BY total_spent DESC
    """)

    # ---- chart data (sent to Chart.js as JSON) ----
    six_months = query_all("""
        SELECT DATE_FORMAT(sale_date, '%Y-%m') AS ym, SUM(total_amount) AS total
        FROM sales WHERE sale_date >= DATE_SUB(DATE_FORMAT(CURDATE(), '%Y-%m-01'), INTERVAL 5 MONTH)
        GROUP BY DATE_FORMAT(sale_date, '%Y-%m')
    """)
    by_month = {r["ym"]: float(r["total"]) for r in six_months}
    months = []
    cursor_month = date.today().replace(day=1)
    for _ in range(6):
        months.append(cursor_month)
        cursor_month = (cursor_month - timedelta(days=1)).replace(day=1)
    months.reverse()

    charts = {
        "monthly": {"labels": [m.strftime("%b %Y") for m in months],
                    "values": [by_month.get(m.strftime("%Y-%m"), 0) for m in months]},
        "daily": {"labels": [r["d"].strftime("%d %b") for r in monthly_rows],
                  "values": [float(r["total"]) for r in monthly_rows]},
        "products": {"labels": [product_label(r) for r in product_sales[:8]],
                     "values": [float(r["sales_value"]) for r in product_sales[:8]]},
        "stock": {"labels": [product_label(p) for p in stock],
                  "values": [p["quantity"] for p in stock],
                  "low": [p["quantity"] <= p["low_stock_threshold"] for p in stock]},
    }

    return render_template(
        "reports.html", day=day, month_start=month_start,
        daily_sales=daily_sales, daily_total=daily_total,
        monthly_rows=monthly_rows, monthly_total=monthly_total, monthly_invoices=monthly_invoices,
        overall=overall, product_sales=product_sales, service_report=service_report,
        service_total=service_total, stock=stock, low_stock=low_stock,
        stock_value=stock_value, customer_report=customer_report, charts=charts)


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    # debug=True reloads the app when you edit a file and shows detailed errors.
    # Turn it off (debug=False) before using the system for real.
    # Port 8003 is used so this version can run next to the earlier versions (ports 8000-8002).
    # To change it, edit "app_port" in db_settings.json (created by setup.py).
    print(f"\n  HRS Lubricants is running. Open  http://127.0.0.1:{app.config['APP_PORT']}  in your browser.")
    print("  Keep this window open while you use the system. Press Ctrl+C to stop.\n")
    app.run(debug=True, port=app.config["APP_PORT"])
