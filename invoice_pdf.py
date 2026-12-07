"""
invoice_pdf.py - builds the PDF sales invoice and service bill with ReportLab.

app.py calls build_invoice_pdf(...) and then sends the saved file to the
browser as a download.
"""
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor("#0b1f3a")
BLUE = colors.HexColor("#1565c0")
LIGHT = colors.HexColor("#eef4fb")
GREY = colors.HexColor("#5f6b7a")


def _money(value):
    """Format a number as 'Rs. 1,234.50' (built-in PDF fonts have no Rupee sign)."""
    return "Rs. {:,.2f}".format(float(value or 0))


def _p(text, style):
    """Paragraph with user text safely escaped."""
    return Paragraph(escape(str(text if text is not None else "")), style)


def _build_pdf(path, business, doc_title, number, meta, bill_to, item_head, item_rows, item_widths,
               totals, payments, extra_blocks=None):
    """
    Shared layout used by BOTH the sales invoice and the service bill.
      meta        : lines under the title on the right  ["Invoice No: ...", "Date: ..."]
      bill_to     : (name, [detail lines])
      item_head   : column titles of the item table
      item_rows   : list of rows (each a list of cell values)
      totals      : list of (label, value, style) where style is "", "bold" or "grand"
      extra_blocks: list of (heading, text) printed above the item table (service details)
    """
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=styles["Normal"], fontSize=9.5, leading=13)
    small = ParagraphStyle("s", parent=normal, fontSize=8.5, textColor=GREY)
    right = ParagraphStyle("r", parent=normal, alignment=TA_RIGHT)
    bold = ParagraphStyle("b", parent=normal, fontName="Helvetica-Bold")
    bold_r = ParagraphStyle("br", parent=bold, alignment=TA_RIGHT)
    head_white = ParagraphStyle("hw", parent=bold, textColor=colors.white)
    head_white_r = ParagraphStyle("hwr", parent=head_white, alignment=TA_RIGHT)
    title = ParagraphStyle("t", parent=styles["Title"], fontSize=22, leading=26,
                           textColor=NAVY, alignment=0, spaceAfter=0)
    doc_title_style = ParagraphStyle("it", parent=styles["Title"], fontSize=18, leading=22,
                                     textColor=BLUE, alignment=TA_RIGHT, spaceAfter=0)
    centre_small = ParagraphStyle("cs", parent=small, alignment=TA_CENTER)

    doc = SimpleDocTemplate(
        path, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
        topMargin=14 * mm, bottomMargin=14 * mm,
        title=f"{doc_title} {number}", author=business["name"],
    )
    width = A4[0] - 32 * mm
    story = []

    # ---- Header: business details (left) + document details (right) --------
    left = [
        _p(business["name"], title),
        _p(business["tagline"], small),
        Spacer(1, 3),
        _p(business["address"], normal),
        _p("Phone: {}   Email: {}".format(business["phone"], business["email"]), normal),
        _p("GSTIN: " + business["gstin"], normal),
    ]
    right_col = [_p(doc_title, doc_title_style), Spacer(1, 4)] + [_p(line, right) for line in meta]
    header = Table([[left, right_col]], colWidths=[width * 0.6, width * 0.4])
    header.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, 0), 1.5, NAVY),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story += [header, Spacer(1, 10)]

    # ---- Customer block ----------------------------------------------------
    name, lines = bill_to
    cust = [_p("BILL TO", small), _p(name, bold)] + [_p(line, normal) for line in lines if line]
    cust_table = Table([[cust]], colWidths=[width])
    cust_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story += [cust_table, Spacer(1, 10)]

    for heading, text in (extra_blocks or []):
        story += [_p(heading, small), _p(text, normal), Spacer(1, 6)]
    if extra_blocks:
        story.append(Spacer(1, 4))

    # ---- Item table -----------------------------------------------------------
    numeric_from = len(item_head) - 3            # last 3 columns are Qty / Price / Amount
    rows = [[_p(h, head_white_r if n >= numeric_from else head_white) for n, h in enumerate(item_head)]]
    for row in item_rows:
        rows.append([_p(v, right if n >= numeric_from else normal) for n, v in enumerate(row)])
    product_table = Table(rows, repeatRows=1, colWidths=[width * w for w in item_widths])
    product_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d6e6")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story += [product_table, Spacer(1, 10)]

    # ---- Totals --------------------------------------------------------------
    trows, grand_rows, bold_rows = [], [], []
    for n, (label, value, style) in enumerate(totals):
        if style == "grand":
            trows.append([_p(label, head_white), _p(value, head_white_r)])
            grand_rows.append(n)
        elif style == "bold":
            trows.append([_p(label, bold), _p(value, bold_r)])
            bold_rows.append(n)
        else:
            trows.append([_p(label, normal), _p(value, right)])
    totals_table = Table(trows, colWidths=[width * 0.24, width * 0.22], hAlign="RIGHT")
    tstyle = [
        ("LINEABOVE", (0, 0), (-1, 0), 0.4, colors.HexColor("#c9d6e6")),
        ("LINEBELOW", (0, -1), (-1, -1), 0.8, NAVY),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for n in grand_rows:
        tstyle.append(("BACKGROUND", (0, n), (-1, n), BLUE))
    totals_table.setStyle(TableStyle(tstyle))
    story += [totals_table, Spacer(1, 14)]

    # ---- Payments received ---------------------------------------------------
    if payments:
        story.append(_p("PAYMENTS RECEIVED", small))
        story.append(Spacer(1, 3))
        pay_rows = [[_p("Date", bold), _p("Method", bold), _p("Reference", bold), _p("Amount", bold_r)]]
        for pay in payments:
            pay_rows.append([
                _p(pay["payment_date"].strftime("%d-%m-%Y"), normal),
                _p(pay["payment_method"], normal),
                _p(pay["reference_no"] or "-", normal),
                _p(_money(pay["amount"]), right),
            ])
        pay_table = Table(pay_rows, colWidths=[width * 0.2, width * 0.2, width * 0.4, width * 0.2])
        pay_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d6e6")),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story += [pay_table, Spacer(1, 14)]

    # ---- Footer ----------------------------------------------------------------
    story += [
        Spacer(1, 16),
        _p("For " + business["name"], right),
        Spacer(1, 26),
        _p("Authorised Signatory", right),
        Spacer(1, 18),
        _p("Thank you for your business! This is a computer-generated document.", centre_small),
    ]
    doc.build(story)
    return path


def build_invoice_pdf(path, business, sale, items, payments):
    """Sales invoice (Module 10)."""
    lines = [
        "Phone: " + sale["phone"] if sale.get("phone") else "",
        "Email: " + sale["email"] if sale.get("email") else "",
        sale.get("address") or "",
    ]
    item_rows = [[n, it["product_name"], it["brand"], it["quantity"], _money(it["unit_price"]),
                  _money(it["line_total"])] for n, it in enumerate(items, start=1)]
    totals = [
        ("Subtotal", _money(sale["subtotal"]), ""),
        ("Discount ({:g}%)".format(float(sale["discount_percent"])), "- " + _money(sale["discount_amount"]), ""),
        ("Taxable Amount", _money(sale["subtotal"] - sale["discount_amount"]), ""),
        ("GST ({:g}%)".format(float(sale["gst_percent"])), _money(sale["gst_amount"]), ""),
        ("GRAND TOTAL", _money(sale["total_amount"]), "grand"),
        ("Amount Paid", _money(sale["amount_paid"]), ""),
        ("Balance Due", _money(sale["total_amount"] - sale["amount_paid"]), "bold"),
    ]
    meta = ["Invoice No: " + sale["invoice_number"],
            "Date: " + sale["sale_date"].strftime("%d-%m-%Y %I:%M %p"),
            "Status: " + sale["payment_status"]]
    return _build_pdf(path, business, "TAX INVOICE", sale["invoice_number"], meta,
                      (sale.get("customer_name") or "Walk-in Customer", lines),
                      ["#", "Product", "Brand", "Qty", "Unit Price", "Amount"], item_rows,
                      [0.06, 0.40, 0.15, 0.08, 0.15, 0.16], totals, payments)


def build_service_pdf(path, business, service, items, payments):
    """Service / repair bill (Module 8)."""
    vehicle = "{}  ({})".format(service["vehicle_number"], service["vehicle_model"])
    if service.get("odometer_km") is not None:
        vehicle += "   Odometer: {:,} km".format(service["odometer_km"])
    extra = [("VEHICLE", vehicle),
             ("WORK DONE  -  " + service["service_type"].upper(), service["service_description"])]
    if service.get("other_parts"):
        extra.append(("OTHER PARTS (NOT FROM STOCK)", service["other_parts"]))
    if service.get("next_service_date"):
        extra.append(("NEXT SERVICE DUE", service["next_service_date"].strftime("%d-%m-%Y")))

    item_rows = [[n, it["product_name"], it["brand"], it["quantity"], _money(it["unit_price"]),
                  _money(it["line_total"])] for n, it in enumerate(items, start=1)]
    n = len(item_rows) + 1
    if service["labour_charge"] > 0:
        item_rows.append([n, "Labour / service charge", "-", 1, _money(service["labour_charge"]),
                          _money(service["labour_charge"])])
    taxable = service["parts_total"] + service["labour_charge"]
    totals = [
        ("Lubricants / Parts", _money(service["parts_total"]), ""),
        ("Labour", _money(service["labour_charge"]), ""),
        ("Taxable Amount", _money(taxable), ""),
        ("GST ({:g}%)".format(float(service["gst_percent"])), _money(service["gst_amount"]), ""),
        ("GRAND TOTAL", _money(service["total_cost"]), "grand"),
        ("Amount Paid", _money(service["amount_paid"]), ""),
        ("Balance Due", _money(service["total_cost"] - service["amount_paid"]), "bold"),
    ]
    meta = ["Bill No: " + service["service_number"],
            "Service date: " + service["service_date"].strftime("%d-%m-%Y"),
            "Status: " + service["payment_status"]]
    lines = ["Phone: " + service["contact_number"], service.get("email") or "", service.get("address") or ""]
    return _build_pdf(path, business, "SERVICE BILL", service["service_number"], meta,
                      (service["customer_name"], lines),
                      ["#", "Item", "Brand", "Qty", "Unit Price", "Amount"], item_rows,
                      [0.06, 0.40, 0.15, 0.08, 0.15, 0.16], totals, payments, extra)
