import sqlite3
from pathlib import Path

DB_PATH = Path("instance/gitm_students.db")

if not DB_PATH.exists():
    raise FileNotFoundError(f"Database not found: {DB_PATH}")

db = sqlite3.connect(DB_PATH)

try:
    db.execute("PRAGMA foreign_keys = OFF")
    db.execute("BEGIN IMMEDIATE")

    db.execute("""
        CREATE TABLE students_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            surname_key TEXT NOT NULL,
            mother_name TEXT NOT NULL,
            en_no TEXT NOT NULL UNIQUE,
            class_name TEXT NOT NULL
                CHECK (class_name IN ('FE', 'SE', 'MCA', 'MMS')),
            branch TEXT CHECK (
                branch IS NULL OR branch IN (
                    'Civil', 'Mechanical', 'Chemical',
                    'ENTC', 'Cyber', 'Computer', 'CSE AIML'
                )
            ),
            student_mobile TEXT NOT NULL
                CHECK (length(student_mobile) = 10),
            parent_mobile TEXT NOT NULL
                CHECK (length(parent_mobile) = 10),
            date_of_birth TEXT NOT NULL,
            blood_group TEXT NOT NULL
                CHECK (blood_group IN (
                    'A+', 'A-', 'B+', 'B-', 'AB+', 'AB-',
                    'O+', 'O-', 'Unknown'
                )),
            address TEXT NOT NULL,
            photo_no TEXT,
            admission_year INTEGER NOT NULL
                CHECK (admission_year BETWEEN 2000 AND 2099),
            git_serial INTEGER NOT NULL CHECK (git_serial >= 1),
            git_no TEXT NOT NULL UNIQUE,
            created_by INTEGER REFERENCES administrators(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (admission_year, git_serial)
        )
    """)

    db.execute("""
        INSERT INTO students_new
        SELECT * FROM students
    """)

    db.execute("DROP TABLE students")
    db.execute("ALTER TABLE students_new RENAME TO students")

    db.execute("""
        CREATE INDEX idx_students_sort
        ON students (surname_key, full_name)
    """)
    db.execute("""
        CREATE INDEX idx_students_class
        ON students (class_name)
    """)
    db.execute("""
        CREATE INDEX idx_students_branch
        ON students (branch)
    """)
    db.execute("""
        CREATE INDEX idx_students_year
        ON students (admission_year)
    """)

    db.commit()
    print("SUCCESS: Branch column is now optional.")

except Exception:
    db.rollback()
    raise

finally:
    db.close()