#!/usr/bin/env python
"""Create an administrator account from the command line (the ONLY way to create one).

    python setup_admin.py            # first-time setup: creates the first (superadmin) account
    python setup_admin.py --add      # later: add another account (use --role superadmin if needed)

* The password is typed interactively (hidden) and is never written to disk or to the shell history.
* There are no default credentials anywhere in the project.
* Only the first account is created without the --add flag; the first account is a superadmin
  (it can correct GIT numbers through the audited screens).
"""
import argparse
import getpass
import re
import sys
from pathlib import Path

from werkzeug.security import generate_password_hash

from config import Config
from db import apply_schema, connect, utcnow_iso


def password_problem(password: str, username: str):
    if len(password) < 12:
        return "Password must be at least 12 characters long."
    if password.lower() == username.lower() or username.lower() in password.lower():
        return "Password must not contain the username."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain both letters and digits."
    if len(set(password)) < 6:
        return "Password is too repetitive."
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a GITM administrator account.")
    parser.add_argument("--add", action="store_true", help="add another administrator after the first one exists")
    parser.add_argument("--role", choices=["admin", "superadmin"], default=None,
                        help="role for an --add account (default: admin). The first account is always superadmin.")
    args = parser.parse_args()

    db_path = Path(Config.DATABASE_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(str(db_path))
    try:
        apply_schema(conn)
        existing = conn.execute("SELECT COUNT(*) AS c FROM administrators").fetchone()["c"]
        if existing and not args.add:
            print("An administrator already exists. Use 'python setup_admin.py --add' to add another.")
            return 1
        if not existing and args.add:
            print("No administrator exists yet; run without --add to create the first one.")
            return 1
        role = "superadmin" if not existing else (args.role or "admin")

        username = input("New administrator username (3-50 chars, letters/digits/._-): ").strip().lower()
        if not re.fullmatch(r"[a-z0-9._-]{3,50}", username):
            print("Invalid username.")
            return 1
        if conn.execute("SELECT 1 FROM administrators WHERE username = ?", (username,)).fetchone():
            print("That username already exists.")
            return 1

        password = getpass.getpass("Password (min 12 characters): ")
        problem = password_problem(password, username)
        if problem:
            print(problem)
            return 1
        if getpass.getpass("Repeat password: ") != password:
            print("Passwords do not match.")
            return 1

        conn.execute(
            "INSERT INTO administrators (username, password_hash, role, is_active, created_at) VALUES (?, ?, ?, 1, ?)",
            (username, generate_password_hash(password), role, utcnow_iso()),
        )
        print(f"Administrator '{username}' created with role '{role}'.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
