"""
config.py - all settings for the HRS Lubricant Management System.

The MySQL login is filled in automatically by setup.py (stored in db_settings.json).
Edit the "Business details" below to print your shop's real address and GSTIN on bills.
"""
import json
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# setup.py saves your MySQL login in db_settings.json, so you never have to edit this file.
_saved = {}
_settings_file = os.path.join(BASE_DIR, "db_settings.json")
if os.path.exists(_settings_file):
    with open(_settings_file, encoding="utf-8") as fh:
        _saved = json.load(fh)


class Config:
    # ---- Flask ----------------------------------------------------------
    # Used to sign the login session cookie. Change it to any long random
    # text before using the system for a real business.
    SECRET_KEY = os.environ.get("SECRET_KEY", "hrs-lubricants-change-this-secret-key")

    # ---- MySQL connection ------------------------------------------------
    MYSQL_HOST = os.environ.get("MYSQL_HOST", _saved.get("host", "localhost"))
    MYSQL_PORT = int(os.environ.get("MYSQL_PORT", _saved.get("port", 3306)))
    MYSQL_USER = os.environ.get("MYSQL_USER", _saved.get("user", "root"))
    MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", _saved.get("password", ""))
    MYSQL_DATABASE = os.environ.get("MYSQL_DATABASE", "hrs_lubricant_db_v5")
    APP_PORT = int(os.environ.get("APP_PORT", _saved.get("app_port", 8003)))

    # ---- Business details (printed on the PDF invoice) --------------------
    BUSINESS_NAME = "HRS LUBRICANTS"
    BUSINESS_TAGLINE = "Engine Oils | Gear Oils | Greases | Coolants"
    BUSINESS_ADDRESS = "No. 24, Main Road, Coimbatore, Tamil Nadu - 641001"
    BUSINESS_PHONE = "+91 98765 00000"
    BUSINESS_EMAIL = "hrslubricants@example.com"
    BUSINESS_GSTIN = "33ABCDE1234F1Z5"   # sample format only - replace with the real GSTIN

    # ---- Billing ----------------------------------------------------------
    DEFAULT_GST_PERCENT = 18          # GST rate applied to lubricants
    CURRENCY_SYMBOL = "₹"        # the Rupee sign, used on web pages

    # Folder where generated PDF invoices are stored
    INVOICE_FOLDER = os.path.join(BASE_DIR, "invoices")
