"""
reset_admin.py - create an admin user or change an admin password.

Run:   python reset_admin.py
It asks for a username and a new password, hashes the password with
Werkzeug and saves it in the users table.
"""
from getpass import getpass

import mysql.connector
from werkzeug.security import generate_password_hash

from config import Config


def main():
    username = input("Username [admin]: ").strip() or "admin"
    password = getpass("New password (min 6 characters): ")
    if len(password) < 6:
        print("Password too short. Nothing changed.")
        return
    if password != getpass("Type the password again: "):
        print("Passwords do not match. Nothing changed.")
        return

    db = mysql.connector.connect(
        host=Config.MYSQL_HOST, port=Config.MYSQL_PORT, user=Config.MYSQL_USER,
        password=Config.MYSQL_PASSWORD, database=Config.MYSQL_DATABASE)
    cur = db.cursor()
    # pbkdf2:sha256 works on every Python installation
    password_hash = generate_password_hash(password, method="pbkdf2:sha256")
    cur.execute("""
        INSERT INTO users (username, password_hash, full_name) VALUES (%s, %s, %s)
        ON DUPLICATE KEY UPDATE password_hash = VALUES(password_hash)
    """, (username, password_hash, "HRS Administrator"))
    db.commit()
    cur.close()
    db.close()
    print(f"Done. You can now log in as '{username}' with the new password.")


if __name__ == "__main__":
    main()
