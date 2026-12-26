-- GITM Student Information Management -- database schema (SQLite).
-- Every statement is idempotent (IF NOT EXISTS) so it is safe to run at every start-up:
-- existing data is NEVER dropped or recreated.
--
-- PostgreSQL migration notes (see README): INTEGER PRIMARY KEY AUTOINCREMENT ->
-- GENERATED ALWAYS AS IDENTITY; TEXT timestamps -> TIMESTAMPTZ; lower()/length() CHECKs
-- work unchanged; rewrite the two audit-log triggers in PL/pgSQL.

CREATE TABLE IF NOT EXISTS administrators (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE
                  CHECK (username = lower(username) AND length(username) BETWEEN 3 AND 50),
    password_hash TEXT    NOT NULL,
    role          TEXT    NOT NULL DEFAULT 'admin' CHECK (role IN ('admin', 'superadmin')),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT    NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS students (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name      TEXT    NOT NULL,              -- "Surname First Middle"
    surname_key    TEXT    NOT NULL,              -- first word of full_name, case-folded (for A-Z sorting)
    mother_name    TEXT    NOT NULL,
    en_no          TEXT    NOT NULL UNIQUE,       -- college enrollment number
    class_name     TEXT    NOT NULL CHECK (class_name IN ('FE', 'SE', 'MCA', 'MMS')),
    branch         TEXT    CHECK (branch IS NULL OR branch IN ('Civil', 'Mechanical', 'Chemical', 'ENTC', 'Cyber', 'Computer', 'CSE AIML')),
    student_mobile TEXT    NOT NULL CHECK (length(student_mobile) = 10),
    parent_mobile  TEXT    NOT NULL CHECK (length(parent_mobile) = 10),
    date_of_birth  TEXT    NOT NULL,              -- ISO date YYYY-MM-DD
    blood_group    TEXT    NOT NULL CHECK (blood_group IN ('A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-', 'Unknown')),
    address        TEXT    NOT NULL,
    photo_no       TEXT,                          -- assigned manually by an administrator
    admission_year INTEGER NOT NULL CHECK (admission_year BETWEEN 2000 AND 2099),
    git_serial     INTEGER NOT NULL CHECK (git_serial >= 1),
    git_no         TEXT    NOT NULL UNIQUE,
    created_by     INTEGER REFERENCES administrators (id),
    created_at     TEXT    NOT NULL,
    updated_at     TEXT    NOT NULL,
    UNIQUE (admission_year, git_serial)           -- one serial per admission year, across ALL classes/branches
);

CREATE INDEX IF NOT EXISTS idx_students_sort      ON students (surname_key, full_name);
CREATE INDEX IF NOT EXISTS idx_students_class     ON students (class_name);
CREATE INDEX IF NOT EXISTS idx_students_branch    ON students (branch);
CREATE INDEX IF NOT EXISTS idx_students_year      ON students (admission_year);

-- One row per admission year; last_serial is the most recently issued serial.
-- Class and branch deliberately have NO counters of their own.
CREATE TABLE IF NOT EXISTS git_sequences (
    admission_year INTEGER PRIMARY KEY CHECK (admission_year BETWEEN 2000 AND 2099),
    last_serial    INTEGER NOT NULL DEFAULT 0 CHECK (last_serial >= 0),
    updated_at     TEXT    NOT NULL
);

-- Append-only record of sensitive actions (no student names or phone numbers are stored here).
CREATE TABLE IF NOT EXISTS audit_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id    INTEGER REFERENCES administrators (id),
    action      TEXT    NOT NULL,
    entity_type TEXT,
    entity_id   INTEGER,
    details     TEXT,                             -- JSON
    ip_address  TEXT,
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs (created_at);
CREATE INDEX IF NOT EXISTS idx_audit_action  ON audit_logs (action);

CREATE TRIGGER IF NOT EXISTS audit_logs_no_update
BEFORE UPDATE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'audit_logs is append-only');
END;

CREATE TRIGGER IF NOT EXISTS audit_logs_no_delete
BEFORE DELETE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'audit_logs is append-only');
END;
-- One-time student verification codes
CREATE TABLE IF NOT EXISTS student_verification_codes (
    en_no TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER REFERENCES administrators(id),
    created_at TEXT NOT NULL
);