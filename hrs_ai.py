"""
hrs_ai.py - the AI features of HRS Lubricants (version 5).

1. Ask HRS      : the owner types a question in plain English / Hinglish
                  ("How much did I sell today?", "Who owes me money?") and
                  gets an answer from the shop's own numbers.
                  - Free built-in understanding for the common questions.
                  - Optional Claude API key: understands almost any question.
                  The AI only ever READS a summary of the shop's numbers
                  (the "snapshot"); it can never change any data.

2. Smart restock: predicts how many days each product will last at its
                  current selling speed and how much to reorder.

3. Reminders    : writes the WhatsApp message that reminds a customer about
                  a promised payment.

Only Python's standard library is used, so nothing extra is installed.
"""
import json
import math
import re
import urllib.error
import urllib.request
from decimal import Decimal

COVER_DAYS = 30           # smart restock aims to keep this many days of stock


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def rupees(value):
    return "₹{:,.2f}".format(float(value or 0))


def label(p):
    """'Castrol GTX 20W-50' without repeating the brand ('Servo Pride', not 'Servo Servo Pride')."""
    name, brand = p["product_name"], p["brand"]
    return name if name.lower().startswith(brand.lower()) else f"{brand} {name}"


def normalize_phone(phone, country_code="+91"):
    """'98765 43210' -> '+919876543210'. None if it doesn't look like a phone number."""
    if not phone:
        return None
    digits = re.sub(r"[^\d+]", "", phone)
    if digits.startswith("+"):
        return digits if 9 <= len(digits) <= 16 else None
    digits = digits.lstrip("0")
    if len(digits) == 10:
        return country_code + digits
    if len(digits) == 12 and digits.startswith(country_code.lstrip("+")):
        return "+" + digits
    return None


class AIError(Exception):
    """An AI service could not answer; the message is shown to the owner."""


PROVIDERS = {
    "gemini": "Google Gemini (free tier)",
    "groq": "Groq (free tier)",
    "claude": "Anthropic Claude (paid)",
}
DEFAULT_MODELS = {"gemini": "gemini-flash-latest", "groq": "llama-3.3-70b-versatile", "claude": "claude-haiku-5-5"}


def _post_json(url, payload, headers, timeout=40):
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                     headers={"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode())
            detail = (detail.get("error") or {}).get("message") if isinstance(detail.get("error"), dict) \
                else detail.get("error") or detail.get("message")
        except (ValueError, AttributeError):
            detail = None
        if error.code == 429:
            raise AIError("The free AI limit is used up for now (too many questions). Try again in a minute.") from error
        if error.code in (401, 403):
            raise AIError("The AI key was refused. Check the key in AI settings.") from error
        if error.code == 404:
            raise AIError("MODEL_NOT_FOUND") from error
        raise AIError(f"The AI service returned an error ({error.code}): {detail or 'unknown'}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise AIError("Could not reach the AI service. Check the internet connection.") from error


def _get_json(url, headers=None, timeout=20):
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def pick_model(provider, key):
    """Ask the provider which models this key can use and pick a good fast one (names change over time)."""
    try:
        if provider == "gemini":
            data = _get_json("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                             {"x-goog-api-key": key})
            names = [m["name"].split("/", 1)[1] for m in data.get("models", [])
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
            preferred = [n for n in names if "flash" in n and "lite" not in n and "image" not in n
                         and "tts" not in n and "audio" not in n and "live" not in n]
            stable = [n for n in preferred if "preview" not in n and "exp" not in n]
            choice = (stable or preferred or names or [None])
            return sorted(choice, reverse=True)[0] if choice[0] else None
        if provider == "groq":
            data = _get_json("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {key}"})
            names = [m["id"] for m in data.get("data", []) if m.get("active", True)]
            for wanted in ("llama-3.3-70b", "gpt-oss-120b", "llama", "qwen", "gpt-oss"):
                hits = [n for n in names if wanted in n and "guard" not in n and "whisper" not in n and "tts" not in n]
                if hits:
                    return sorted(hits)[0]
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError):
        return None
    return None


def chat(provider, key, model, system, messages, max_tokens=700):
    """
    One call to the chosen AI service.
    messages: [{"role": "user"|"assistant", "content": "..."}], the last one is the new question.
    Returns the answer text. Raises AIError.
    """
    if provider == "gemini":
        contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                    for m in messages]
        data = _post_json(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                          {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
                           "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.3}},
                          {"x-goog-api-key": key})
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        except (KeyError, IndexError):
            raise AIError("The AI did not return an answer (it may have been blocked). Try rephrasing.")
    elif provider == "groq":
        data = _post_json("https://api.groq.com/openai/v1/chat/completions",
                          {"model": model, "temperature": 0.3, "max_tokens": max_tokens,
                           "messages": [{"role": "system", "content": system}] + messages},
                          {"Authorization": f"Bearer {key}"})
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError):
            raise AIError("The AI did not return an answer. Try again.")
    elif provider == "claude":
        data = _post_json("https://api.anthropic.com/v1/messages",
                          {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages},
                          {"x-api-key": key, "anthropic-version": "2023-06-01"})
        text = "".join(p.get("text", "") for p in data.get("content", []) if p.get("type") == "text")
    else:
        raise AIError("No AI service chosen.")
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    if not text:
        raise AIError("The AI returned an empty answer. Try again.")
    return text


def ask_claude(prompt, api_key, model, max_tokens=500):
    """Kept for the reminder writer: one-shot prompt to Claude."""
    return chat("claude", api_key, model, "You write short, polite business messages.",
                [{"role": "user", "content": prompt}], max_tokens)


# ---------------------------------------------------------------------------
# 2. Smart restock
# ---------------------------------------------------------------------------
def restock_plan(products, sold_last_30):
    """
    products     : rows with product_id, product_name, brand, quantity, low_stock_threshold
    sold_last_30 : {product_id: units sold in the last 30 days (sales + services)}
    Returns the products with daily_rate, days_left, reorder_qty and a status word, most urgent first.
    """
    plan = []
    for p in products:
        sold = sold_last_30.get(p["product_id"], 0)
        rate = sold / 30.0
        qty = p["quantity"]
        days_left = (qty / rate) if rate > 0 else None
        target = math.ceil(rate * COVER_DAYS) + p["low_stock_threshold"]
        reorder = max(0, target - qty) if rate > 0 else max(0, p["low_stock_threshold"] - qty)
        if qty == 0:
            status = "Out of stock"
        elif (days_left is not None and days_left <= 7) or qty <= p["low_stock_threshold"]:
            status = "Reorder now"
        elif days_left is not None and days_left <= 14:
            status = "Reorder soon"
        elif rate == 0:
            status = "No recent sales"
        else:
            status = "Enough stock"
        plan.append({**p, "sold_30": sold, "daily_rate": round(rate, 2),
                     "days_left": None if days_left is None else int(days_left),
                     "reorder_qty": reorder, "status": status})
    order = {"Out of stock": 0, "Reorder now": 1, "Reorder soon": 2, "Enough stock": 3, "No recent sales": 4}
    plan.sort(key=lambda r: (order[r["status"]], r["days_left"] if r["days_left"] is not None else 9999))
    return plan


# ---------------------------------------------------------------------------
# 3. Payment reminder message
# ---------------------------------------------------------------------------
def reminder_message(bill, shop_name, settings=None):
    """
    bill: customer_name, number, balance, promised_date, days_left.
    Returns (text, source) where source is 'AI' or 'Template'.
    """
    when = bill["promised_date"].strftime("%d %b %Y") if bill.get("promised_date") else None
    provider, key, model = active_ai(settings or {})
    if key:
        tone = "polite but a little firmer, because the promised date has passed" \
            if (bill.get("days_left") or 0) < 0 else "warm and friendly"
        prompt = (f"Write a short WhatsApp message (max 55 words, no emojis, no subject line) from {shop_name}, "
                  f"a lubricant shop in India, to the customer {bill['customer_name']}, reminding them that "
                  f"{rupees(bill['balance'])} is pending on bill {bill['number']}"
                  f"{', which they promised to pay by ' + when if when else ''}. Tone: {tone}. "
                  "Mention they can pay by cash, UPI or bank transfer. Never threaten. Output only the message.")
        try:
            return chat(provider, key, model, "You write short, polite WhatsApp messages for a shop.",
                        [{"role": "user", "content": prompt}], 250).strip('"'), "AI"
        except AIError:
            pass
    days = bill.get("days_left")
    if days is None:
        line = "."
    elif days < 0:
        line = f", which was due on {when}. We would be grateful if you could clear it soon."
    elif days == 0:
        line = ", which is due today."
    else:
        line = f", due on {when}."
    return (f"Hello {bill['customer_name']}, this is a friendly reminder from {shop_name}: "
            f"{rupees(bill['balance'])} is pending on your bill {bill['number']}{line} "
            f"You can pay by cash, UPI or bank transfer. Thank you!"), "Template"


# ---------------------------------------------------------------------------
# 1. Ask HRS
# ---------------------------------------------------------------------------
EXAMPLES = ["How much did I sell today?", "Who owes me money?", "Which oil is running out?",
            "Which oil gives the most profit?", "Profit this month", "Vehicles due for service"]

PERIOD_WORDS = [
    ("last_month", r"last month|previous month|pichhle mahine|pichle mahine"),
    ("yesterday", r"yesterday|kal ki|kal ka|kal kitna|beete kal"),
    ("week", r"this week|week|hafte|hafta|7 days|seven days"),
    ("month", r"this month|month|mahine|mahina|30 days"),
    ("total", r"total|overall|all time|ever|till now|ab tak"),
    ("today", r"today|aaj|todays|today's"),
]
PERIOD_LABEL = {"today": "Today", "yesterday": "Yesterday", "week": "This week",
                "month": "This month", "last_month": "Last month", "total": "All time"}


def _period(q, default="today"):
    for key, pattern in PERIOD_WORDS:
        if re.search(pattern, q):
            return key
    return default


def _has(q, *words):
    return any(re.search(r"(?<![a-z])" + w + r"(?![a-z])", q) for w in words)


def _match_products(q, products):
    """Products whose brand or name words appear in the question."""
    words = set(re.findall(r"[a-z0-9]+", q))
    stop = {"oil", "engine", "the", "how", "many", "much", "is", "of", "in", "stock", "left", "price",
            "rate", "kitna", "kitne", "hai", "what", "1l", "5l", "a", "do", "we", "have", "for", "me"}
    words -= stop
    hits = []
    for p in products:
        tokens = set(re.findall(r"[a-z0-9]+", (p["brand"] + " " + p["product_name"]).lower())) - stop
        score = len(words & tokens)
        if score:
            hits.append((score, p))
    if not hits:
        return []
    best = max(s for s, _ in hits)
    return [p for s, p in hits if s == best][:6]


def answer_rules(question, snap):
    """Built-in understanding. Returns the answer text (lines joined by \\n)."""
    q = " " + question.lower().strip() + " "
    shop = snap["shop"]

    if _has(q, "hi", "hello", "hey", "namaste", "help", "what can you do") or q.strip() in ("?", ""):
        return ("Hello! I am the HRS assistant. Ask me about your shop in plain words, for example:\n"
                + "\n".join("• " + e for e in EXAMPLES))

    # "vehicles due for service" is about reminders, not money (unless money words are used)
    service_q = _has(q, "service", "services", "vehicle", "vehicles", "servicing", "gaadi", "gadi")
    money_q = _has(q, "owe", "owes", "money", "pay", "paid", "payment", "payments", "udhaar", "udhar", "balance")
    if service_q and not money_q and not _has(q, "profit", "sales", "revenue", "income", "earn", "kamai"):
        due = snap["services_due"]
        if not due:
            return (f"No vehicle is due for service in the next 7 days. "
                    f"Service jobs this month: {snap['services_month']['jobs']}, "
                    f"billed {rupees(snap['services_month']['total'])}.")
        lines = ["Vehicles due for service soon (call these customers):"]
        for v in due[:8]:
            when = (f"{-v['days_left']} day(s) late" if v["days_left"] < 0 else
                    "today" if v["days_left"] == 0 else f"in {v['days_left']} day(s)")
            lines.append(f"• {v['vehicle']} ({v['customer']}, {v['phone']}): {when}")
        return "\n".join(lines)

    # money owed
    if _has(q, "owe", "owes", "owed", "due", "dues", "pending", "udhaar", "udhar", "baki", "baaki",
            "collect", "credit", "outstanding", "balance", "unpaid"):
        dues = snap["dues"]
        if not dues:
            return "Good news: nobody owes you money right now. Every bill is fully paid."
        lines = [f"Customers owe you {rupees(snap['dues_total'])} in total, on {len(dues)} bill(s):"]
        for d in dues[:8]:
            if d["days_left"] is None:
                when = "no promised date"
            elif d["days_left"] < 0:
                when = f"OVERDUE by {-d['days_left']} day(s)"
            elif d["days_left"] == 0:
                when = "due today"
            else:
                when = f"due in {d['days_left']} day(s)"
            lines.append(f"• {d['customer']}: {rupees(d['balance'])} ({d['number']}, {when})")
        overdue = [d for d in dues if d["days_left"] is not None and d["days_left"] < 0]
        if overdue:
            lines.append(f"Tip: {len(overdue)} bill(s) are overdue. Send a WhatsApp reminder from the Payments page.")
        return "\n".join(lines)

    products_all = snap["products"]
    asks_product = _has(q, "which", "what", "oil", "oils", "product", "products", "item", "items", "brand",
                        "sell", "selling", "konsa", "kaunsa", "kaun sa", "kon sa")

    # which product earns the most profit
    if asks_product and _has(q, "profit", "profitable", "margin", "munafa", "fayda", "faayda", "earn", "earning", "money"):
        if _has(q, "least", "lowest", "less", "kam", "worst", "minimum"):
            ranked = sorted(products_all, key=lambda p: p["margin_pct"])[:5]
            return ("Lowest profit margin (consider raising the price or pushing these less):\n" + "\n".join(
                f"• {label(p)}: {rupees(p['margin'])} per unit ({p['margin_pct']}%)"
                for p in ranked))
        by_unit = sorted(products_all, key=lambda p: p["margin"], reverse=True)[:5]
        by_pct = sorted(products_all, key=lambda p: p["margin_pct"], reverse=True)[:3]
        earned = sorted([p for p in products_all if p["sold_30"]], key=lambda p: p["profit_30"], reverse=True)[:3]
        lines = []
        if earned:
            top = earned[0]
            lines.append(f"Best pick: {label(top)}. It makes {rupees(top['margin'])} profit per unit "
                         f"({top['margin_pct']}%) and sells well ({top['sold_30']} sold in the last 30 days), "
                         f"so it earned you {rupees(top['profit_30'])} in the last 30 days.")
        lines.append("Most profit per unit sold (selling price minus purchase price):")
        lines += [f"• {label(p)}: {rupees(p['margin'])} per unit ({p['margin_pct']}% margin)"
                  for p in by_unit]
        lines.append("Best margin %: " + ", ".join(f"{label(p)} ({p['margin_pct']}%)" for p in by_pct))
        if earned:
            lines.append("Earned you the most in the last 30 days: " + ", ".join(
                f"{label(p)} ({rupees(p['profit_30'])} from {p['sold_30']} units)" for p in earned))
        lines.append("Tip: push high-margin products that also sell well, and keep them in stock.")
        return "\n".join(lines)

    # slow-moving / dead stock
    if _has(q, "slow", "not selling", "not sold", "least selling", "least sold", "dead stock", "nobody buys",
            "no sales", "nahi bik", "nahi bikta", "stuck"):
        slow = sorted(products_all, key=lambda p: (p["sold_30"], -p["quantity"]))[:5]
        lines = ["Slowest-selling products in the last 30 days:"]
        lines += [f"• {label(p)}: {p['sold_30']} sold, {p['quantity']} in stock "
                  f"(worth {rupees(p['quantity'] * p['purchase_price'])} at cost)" for p in slow]
        lines.append("Tip: avoid reordering these until they move; consider a small discount or a combo offer.")
        return "\n".join(lines)

    # value of stock
    if _has(q, "stock value", "stock worth", "inventory value", "inventory worth", "value of stock", "worth of stock",
            "maal kitne ka", "stock kitne ka"):
        cost = sum((p["quantity"] * p["purchase_price"] for p in products_all), Decimal("0"))
        sale = sum((p["quantity"] * p["selling_price"] for p in products_all), Decimal("0"))
        return (f"Your stock is worth {rupees(cost)} at purchase price, and would sell for {rupees(sale)} "
                f"(about {rupees(sale - cost)} profit if all of it is sold, before GST).")

    # GST
    if _has(q, "gst", "tax"):
        return f"GST collected this month: {rupees(snap['gst_month'])} (sales and services together)."

    # profit
    if _has(q, "profit", "profits", "margin", "munafa", "faayda", "fayda", "earned profit"):
        per = _period(q, "month")
        per = per if per in snap["profit"] else "month"
        p = snap["profit"][per]
        return (f"{PERIOD_LABEL[per]} profit on products sold: {rupees(p['profit'])} "
                f"(sold for {rupees(p['revenue'])}, bought for {rupees(p['cost'])}, before GST). "
                f"Labour charges from services add {rupees(p['labour'])} more.")

    # specific product stock / price
    products = _match_products(q, snap["products"])
    if products and _has(q, "stock", "left", "how many", "kitna", "kitne", "available", "price", "rate", "cost", "units", "have"):
        lines = []
        for p in products:
            lines.append(f"• {label(p)}: {p['quantity']} in stock, "
                         f"selling price {rupees(p['selling_price'])}")
        return "\n".join(lines)

    # restock / low stock
    if _has(q, "running out", "run out", "low", "restock", "reorder", "order", "khatam", "finish", "finishing",
            "stock", "buy", "purchase", "kharidna"):
        urgent = [r for r in snap["restock"] if r["status"] in ("Out of stock", "Reorder now", "Reorder soon")]
        if not urgent:
            return "All products have enough stock for at least two weeks at the current selling speed."
        lines = ["These products need reordering (based on the last 30 days of sales):"]
        for r in urgent[:8]:
            left = "out of stock" if r["quantity"] == 0 else (
                f"{r['quantity']} left, about {r['days_left']} day(s) at current speed" if r["days_left"] is not None
                else f"{r['quantity']} left")
            lines.append(f"• {label(r)}: {left}. Order about {r['reorder_qty']}.")
        return "\n".join(lines)

    # best sellers
    if _has(q, "best", "top", "popular", "most sold", "selling", "fast moving", "zyada"):
        if _has(q, "customer", "customers", "buyer", "client"):
            tops = snap["top_customers"]
            if not tops:
                return "No customer purchases recorded yet."
            return "Your top customers by total purchases:\n" + "\n".join(
                f"• {c['name']}: {rupees(c['spent'])} over {c['bills']} bill(s)" for c in tops[:5])
        tops = snap["top_products"]
        if not tops:
            return "No products sold in the last 30 days."
        return "Best-selling products in the last 30 days:\n" + "\n".join(
            f"• {t['name']}: {t['units']} units, {rupees(t['value'])}" for t in tops[:5])

    # service reminders
    if _has(q, "service", "services", "vehicle", "vehicles", "servicing", "due for", "gaadi", "gadi", "bike", "car"):
        due = snap["services_due"]
        if not due:
            return (f"No vehicle is due for service in the next 7 days. "
                    f"Service jobs this month: {snap['services_month']['jobs']}, "
                    f"billed {rupees(snap['services_month']['total'])}.")
        lines = ["Vehicles due for service soon (call these customers):"]
        for v in due[:8]:
            when = (f"{-v['days_left']} day(s) late" if v["days_left"] < 0 else
                    "today" if v["days_left"] == 0 else f"in {v['days_left']} day(s)")
            lines.append(f"• {v['vehicle']} ({v['customer']}, {v['phone']}): {when}")
        return "\n".join(lines)

    # customers / suppliers counts
    if _has(q, "how many customers", "customers count", "number of customers", "customers"):
        return f"You have {snap['counts']['customers']} registered customers and {snap['counts']['suppliers']} suppliers."

    # sales / revenue (default money question)
    if _has(q, "sell", "sold", "sale", "sales", "revenue", "income", "earn", "earned", "earning", "kamai",
            "bikri", "kitna", "business", "collection", "takings", "made"):
        per = _period(q, "today")
        s = snap["sales"][per]
        return (f"{PERIOD_LABEL[per]}: {rupees(s['total'])} in total. "
                f"Product sales {rupees(s['sales'])} from {s['bills']} bill(s), "
                f"services {rupees(s['services'])} from {s['jobs']} job(s).")

    return ("Sorry, I did not understand that yet. I can answer questions about sales, profit, money owed, "
            "stock and reordering, best sellers, customers and service reminders. Try:\n"
            + "\n".join("• " + e for e in EXAMPLES))


def active_ai(settings):
    """(provider, key, model) of the AI service chosen in AI settings; key is '' if none."""
    provider = settings.get("provider") or ""
    if provider not in PROVIDERS:
        # older settings files only had a Claude key
        provider = "claude" if settings.get("anthropic_key") else ""
    key = (settings.get(f"{provider}_key") or (settings.get("anthropic_key") if provider == "claude" else "") or "").strip() \
        if provider else ""
    model = (settings.get(f"{provider}_model") or "").strip() or DEFAULT_MODELS.get(provider, "")
    return provider, key, model


SYSTEM_PROMPT = """You are "HRS Assistant", the AI chatbot inside the shop management system of {shop}, a lubricant
oil shop and vehicle service workshop in India. You talk to the shop owner.

Rules:
- For questions about THIS shop (sales, profit, stock, customers, dues, suppliers, services, bills), answer ONLY from
  the SHOP DATA below. Do the arithmetic carefully. If the data does not contain the answer, say so plainly and say
  which page of the system would show it (Dashboard, Inventory, Sales & Billing, Payments, Customers, Suppliers,
  Service & Repair, Reports).
- For general questions (which oil suits a vehicle, how to grow sales, GST basics, business advice), you may use your
  general knowledge; keep it practical for a small Indian shop, and say when something is general advice.
- You can only read data. If asked to change, add or delete something, explain which page and button to use.
- Answer in the same language the owner uses (English, Hindi or Hinglish).
- Be short and clear: usually 2-8 lines, plain text, "•" for lists, ₹ for money (Indian style), no markdown tables
  or headings. Lead with the direct answer.

Today is {today}.

SHOP DATA (JSON):
{data}"""


def answer(question, snap, settings=None, history=None):
    """
    The chatbot. Uses the AI service chosen in AI settings with the shop data and the
    recent conversation; falls back to the built-in rules if there is no AI or it fails.
    Returns {"answer", "source": "AI" | "Built-in", "note"}.
    """
    question = (question or "").strip()[:600]
    provider, key, model = active_ai(settings or {})
    if key and question:
        system = SYSTEM_PROMPT.format(shop=snap["shop"], today=snap["today"],
                                      data=json.dumps(compact_snapshot(snap), default=str, separators=(",", ":")))
        messages = []
        for turn in (history or [])[-6:]:
            if turn.get("role") in ("user", "assistant") and turn.get("content"):
                messages.append({"role": turn["role"], "content": str(turn["content"])[:1500]})
        messages.append({"role": "user", "content": question})
        try:
            try:
                text = chat(provider, key, model, system, messages)
            except AIError as error:
                if str(error) != "MODEL_NOT_FOUND":
                    raise
                better = pick_model(provider, key)
                if not better or better == model:
                    raise AIError(f"The model '{model}' is not available for this key. Choose another in AI settings.")
                text = chat(provider, key, better, system, messages)
                if settings is not None and callable(settings.get("_save_model")):
                    settings["_save_model"](provider, better)
            return {"answer": text, "source": "AI", "note": PROVIDERS[provider]}
        except AIError as error:
            return {"answer": answer_rules(question, snap), "source": "Built-in",
                    "note": f"AI not available ({error}). Answered with the built-in rules."}
    return {"answer": answer_rules(question, snap), "source": "Built-in", "note": ""}


def compact_snapshot(snap):
    """The shop data sent to the AI: everything useful, kept small."""
    data = {k: v for k, v in snap.items() if k not in ("products",)}
    data["products"] = [{"name": label(p), "category": p.get("category"), "stock": p["quantity"],
                         "selling_price": p["selling_price"], "purchase_price": p.get("purchase_price"),
                         "profit_per_unit": p.get("margin"), "margin_percent": p.get("margin_pct"),
                         "sold_last_30_days": p.get("sold_30"), "profit_last_30_days": p.get("profit_30")}
                        for p in snap["products"]]
    return data
