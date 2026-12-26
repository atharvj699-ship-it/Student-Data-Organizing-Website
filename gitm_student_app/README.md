# GITM Student Information Management

A secure Flask web app for collecting, searching and exporting college student information.
It does **not** print ID cards, generate ID-card PDFs, or accept student photographs. The administrator
assigns each student's **Photo No.** manually.

## 1. Architecture (short)

| Layer | Files | Role |
|---|---|---|
| App factory | `app.py`, `config.py`, `extensions.py` | Configuration from environment, CSRF, rate limiting, security headers, error pages |
| Data | `db.py`, `database/schema.sql` | SQLite, idempotent schema (never erased on restart), `BEGIN IMMEDIATE` write transactions |
| Business logic | `services/` | `git_number_service` (numbering), `student_service`, `validation`, `excel_service`, `audit_service` |
| Web | `routes/auth.py`, `routes/students.py`, `templates/`, `static/` | Login, dashboard, forms, export |
| Admin tooling | `setup_admin.py`, `scripts/backup_db.py`, `scripts/make_icons.py` | First admin, backups, icons from the official logo |
| Tests | `tests/` | Isolated temporary databases only |

## 2. Folder structure

```
gitm_student_app/
  app.py  config.py  extensions.py  db.py  setup_admin.py
  requirements.txt  README.md  .env.example  .gitignore  conftest.py
  database/schema.sql
  routes/        __init__.py  auth.py  students.py
  services/      __init__.py  audit_service.py  git_number_service.py
                 student_service.py  validation.py  excel_service.py
  templates/     base.html  login.html  dashboard.html  student_form.html
                 student_details.html  git_admin.html  error.html
  static/        css/style.css  js/app.js  manifest.webmanifest
                 img/gitm_logo.png  favicon.png  apple-touch-icon.png  icon-192.png  icon-512.png
  scripts/       backup_db.py  make_icons.py
  tests/         __init__.py  base.py  test_auth.py  test_students.py
                 test_git_number.py  test_excel_export.py
```

## 3. Installation

Requires Python 3.11+.

**Windows (PowerShell)**
```powershell
cd gitm_student_app
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

**Linux / macOS**
```bash
cd gitm_student_app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

## 4. Environment variables (`.env`)

Open `.env` and set at least:

* `SECRET_KEY` - generate with `python -c "import secrets; print(secrets.token_hex(32))"`. The app refuses to start without it.
* `APP_ENV` - `development` for local testing, `production` for real use.
* `SESSION_COOKIE_SECURE` - `true` in production (HTTPS). `false` only for local http testing.
* `COLLEGE_NAME` - shown in the header next to the logo (put the official full name).
* `DATABASE_PATH`, `SESSION_MINUTES`, `LOGIN_RATE_LIMIT_*`, `TRUSTED_PROXY_COUNT`, `GIT_*` - see `.env.example`.

Never commit `.env`.

## 5. Create the first administrator

```
python setup_admin.py
```
You are asked for a username and a password (min. 12 characters, letters and digits; typed hidden).
There are no default credentials. The first account is a **superadmin** (it can correct GIT numbers
through the audited screens). Add more accounts later with `python setup_admin.py --add` (add `--role superadmin` if needed).

## 6. Start the server

Development: `python app.py` then open <http://127.0.0.1:5000>.

Production (Windows or Linux), behind an HTTPS reverse proxy (nginx, Caddy, IIS):
```
waitress-serve --host=127.0.0.1 --port=8000 --call app:create_app
```
Set `TRUSTED_PROXY_COUNT=1` when exactly one proxy sits in front.
If you run several worker processes, set `RATELIMIT_STORAGE_URI` to a shared store (for example Redis).

## 7. Using the app

* **Register a student**: *Register Student* -> fill the form -> *Save student*. The GIT No. is generated automatically
  and shown in the confirmation. Admission year defaults to the current year and is suggested from the EN No. ("EN26..." -> 2026).
* **Update Photo No.**: type it in the *Photo No.* box on the dashboard row (or on the student's details page) and press *Save*.
  Leave it blank and save to clear it.
* **Search / filter**: use the search box (name, EN No. or GIT No.) and the class, branch and admission-year filters, then *Apply*.
  Filters are kept in the session, so student names never appear in URLs or server logs.
* **Export**: *Export to Excel* downloads every student (not just the visible page), sorted by surname A-Z, with a real
  Code 128 barcode image of the GIT number in the last column. Each export is recorded in the audit log.

## 8. Run the automated tests

```
python -m unittest discover -s tests -t . -v
```
(`pytest` also works if you install it.) Tests create a temporary database in a temp folder and delete it afterwards;
they never touch your real database.

## 9. Backup and restore

**Backup** (safe while the app runs; uses SQLite's backup API and verifies the copy):
```
python scripts/backup_db.py
python scripts/backup_db.py --dest D:\secure-backups
```
Do not simply copy the `.db` file while the app is running (recent changes may still be in the `-wal` file).

**Restore**
1. Stop the app.
2. Keep the current database: rename `instance/gitm_students.db` to `gitm_students.db.before-restore`
   and delete any `gitm_students.db-wal` / `-shm` files next to it.
3. Copy the chosen backup to `instance/gitm_students.db`.
4. Start the app and check the student count on the dashboard.

Practise a restore on a copy before you need it.

## 10. GIT number rule - MUST be confirmed by the college

The shared examples are `EN26148429 -> GIT26259` and `EN26192228 -> GIT26225`. They show a prefix, a two-digit year and a serial,
but the serials cannot be derived from the EN numbers, so the exact official rule is **not known**. The app therefore uses a
clearly flagged, configurable **assumption**:

`GIT` + 2-digit admission year + serial padded to 3 digits, one series per admission year starting at 1,
continuing across all classes and branches (for example `GIT26001`, `GIT26002`, ...).

The college must confirm:
1. Is the layout prefix + YY + serial correct (and what happens after serial 999 - the app currently grows to 4 digits)?
2. Where does each year's series start, and are numbers already issued for the current year? If yes, import them (below) or use
   *GIT Numbers -> Set next serial* **before** registering real students, otherwise new numbers could differ from the college register.
3. Is the serial issued in registration order (as here), or by some other order (EN number, merit list, branch)?
4. Is the admission year the year in the EN number, or something else?

The rule lives in one place: `format_git_number()` / `parse_git_number()` in `services/git_number_service.py`
(plus the `GIT_*` settings). Existing numbers are never changed automatically. Existing official numbers can be preserved with
`import_existing_student(db, cleaned, "GIT26259", admin_id)` (in `services/student_service.py`), which keeps the number exactly and
raises that year's counter so new students continue after it. Superadmins can correct a number or set the next serial only through
the audited screens (reason required, old/new values logged).

## 11. Security and privacy (read before entering real data)

* Student data (names, phones, dates of birth, addresses, parents, blood groups) is confidential personal data.
  In India this falls under the Digital Personal Data Protection Act, 2023 and your institution's policies - get written approval
  from the college management / data-protection owner, record the purpose, and limit access to authorised staff.
  If any student is under 18, parental-consent rules apply. I am not a lawyer; have the college's legal adviser confirm the requirements.
* **HTTPS is mandatory** for real use: terminate TLS at a reverse proxy, set `APP_ENV=production`, `SESSION_COOKIE_SECURE=true`.
  Never expose the Flask development server to the internet.
* Built in: scrypt password hashing (Werkzeug), CSRF protection on every POST, login rate limiting, session cookie flags
  (HttpOnly, SameSite=Lax, Secure), inactivity timeout, parameterised SQL only, strict Content-Security-Policy, no-store caching,
  generic error pages, audit log (append-only triggers), no student data in URLs, Excel formula-injection protection.
* Operations: use full-disk encryption on the server, restrict file permissions on `instance/` and `backups/`, keep encrypted
  off-site backups, install OS and Python updates, and use one account per administrator (never share logins).
* Retention: decide how long records are kept and delete or anonymise old ones (including old backups and exported Excel files,
  which are unprotected copies of the data).
* Audit-log entries never contain names, phone numbers or addresses.

## 12. PostgreSQL later

Use only standard SQL (done). To migrate: replace `AUTOINCREMENT` with identity columns, make timestamps `TIMESTAMPTZ`,
rewrite the two audit-log triggers in PL/pgSQL, replace `BEGIN IMMEDIATE` with `SELECT ... FOR UPDATE` on the `git_sequences` row,
and swap the `sqlite3` connection code in `db.py`.

## 13. Final verification checklist

- [ ] `python -m unittest discover -s tests -t . -v` passes.
- [ ] App refuses to start without `SECRET_KEY`.
- [ ] `python setup_admin.py` creates the first admin; running it again refuses.
- [ ] Opening `/dashboard` while signed out redirects to the login page.
- [ ] Wrong password shows a generic error; repeated attempts are blocked (HTTP 429).
- [ ] Registering a student shows a confirmation with its GIT No.; the form has no photo upload.
- [ ] Duplicate EN No., bad mobile numbers, future DOB and empty fields show errors beside the fields.
- [ ] A second student in another class/branch gets the next serial; a new admission year restarts at the series start.
- [ ] Search by name, EN No. and GIT No. works; class, branch and year filters work; filters are not in the URL.
- [ ] Photo No. can be set, changed and cleared.
- [ ] Excel export contains all students, 14 columns, surname A-Z order, one barcode per row, frozen header and filters.
- [ ] Scan a barcode from the opened workbook with a phone: it must read exactly the GIT No.
- [ ] Restarting the server keeps all data.
- [ ] `python scripts/backup_db.py` creates a verified backup.
- [ ] The college has confirmed the GIT number rule (section 10).
