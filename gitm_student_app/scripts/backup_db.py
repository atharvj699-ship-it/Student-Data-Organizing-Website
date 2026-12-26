#!/usr/bin/env python
"""Make a consistent, verified backup of the SQLite database.

    python scripts/backup_db.py                 # writes backups/gitm_students_YYYYmmdd_HHMMSS.db
    python scripts/backup_db.py --dest D:\\safe  # choose another folder

Uses SQLite's online backup API, so it is safe to run while the app is running (do NOT just copy
the .db file while the app is open: recent changes may sit in the -wal file).
Backups contain confidential student data -- store them encrypted and with restricted access.
"""
import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import BASE_DIR, Config  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", default=str(BASE_DIR / "backups"), help="folder for the backup file")
    args = parser.parse_args()

    source = Path(Config.DATABASE_PATH)
    if not source.exists():
        print(f"Database not found: {source}")
        return 1
    dest_dir = Path(args.dest)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"gitm_students_{datetime.now():%Y%m%d_%H%M%S}.db"

    src = sqlite3.connect(str(source))
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if result != "ok":
        print(f"Backup written to {target} but the integrity check FAILED: {result}")
        return 2
    print(f"Backup created and verified: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
