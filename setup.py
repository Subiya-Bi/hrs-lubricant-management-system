"""
setup.py - one-time setup for the HRS Lubricant Management System.

Run:   python setup.py      (START_HRS.bat runs it for you the first time)

It will:
  1. ask for your MySQL username and password and test them,
  2. save them in db_settings.json (so you never edit config.py),
  3. create the database hrs_lubricant_db_v5 with all tables and sample data.
"""
import json
import os
import sys
from getpass import getpass

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
SETTINGS = os.path.join(BASE_DIR, "db_settings.json")
SQL_FILE = os.path.join(BASE_DIR, "database.sql")

try:
    import mysql.connector
except ImportError:
    print("The Python packages are not installed yet. Run this first:\n")
    print("    python -m pip install -r requirements.txt\n")
    sys.exit(1)


def sql_statements(path):
    """Split database.sql into single statements (comment lines removed)."""
    with open(path, encoding="utf-8") as fh:
        lines = [ln for ln in fh.read().splitlines() if not ln.strip().startswith("--")]
    statement = []
    for line in lines:
        statement.append(line)
        if line.rstrip().endswith(";"):
            text = "\n".join(statement).strip()
            if text and text != ";":
                yield text
            statement = []


def ask_login():
    print("\nEnter the MySQL login you chose when installing MySQL (press Enter for the value in [brackets]).")
    host = input("  MySQL host [localhost]: ").strip() or "localhost"
    port = input("  MySQL port [3306]: ").strip() or "3306"
    user = input("  MySQL username [root]: ").strip() or "root"
    password = getpass("  MySQL password (hidden while typing): ")
    return {"host": host, "port": int(port), "user": user, "password": password}


def main():
    print("=" * 62)
    print("  HRS LUBRICANTS - first-time setup")
    print("=" * 62)

    while True:
        login = ask_login()
        try:
            conn = mysql.connector.connect(host=login["host"], port=login["port"],
                                           user=login["user"], password=login["password"])
            break
        except mysql.connector.Error as error:
            print(f"\n  Could not connect: {error.msg}")
            if error.errno == 1045:
                print("  The username or password is wrong. Try again.")
            else:
                print("  Is MySQL running? (Windows: open Services, start MySQL80 / MySQL96.)")
            if input("  Try again? [Y/n]: ").strip().lower() == "n":
                sys.exit(1)

    saved = {"app_port": 8003}
    if os.path.exists(SETTINGS):
        with open(SETTINGS, encoding="utf-8") as fh:
            saved.update(json.load(fh))
    saved.update(login)
    with open(SETTINGS, "w", encoding="utf-8") as fh:
        json.dump(saved, fh, indent=2)
    print("\n  Connected. Login saved in db_settings.json.")

    cur = conn.cursor()
    cur.execute("SHOW DATABASES LIKE 'hrs_lubricant_db_v5'")
    exists = cur.fetchone() is not None
    if exists:
        print("\n  The database hrs_lubricant_db_v5 already exists.")
        print("  Re-creating it ERASES all its data and loads fresh sample data.")
        if input("  Type YES to re-create it, or press Enter to keep your data: ").strip() != "YES":
            print("\n  Kept your existing data. Setup finished.")
            return

    print("\n  Creating the database and tables...")
    count = 0
    for statement in sql_statements(SQL_FILE):
        cur.execute(statement)
        count += 1
    conn.commit()
    cur.close()
    conn.close()
    print(f"  Done ({count} SQL statements).")
    print("\n  Setup finished. Start the system with START_HRS.bat or:  python app.py")
    print("  Login:  admin / admin123\n")


if __name__ == "__main__":
    main()
