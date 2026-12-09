# PSU Pulse

Weekly student feedback → text mining and sentiment analysis → trend dashboards, alerts and weekly reports.

Built with Flask + MySQL (XAMPP). Sentiment analysis uses a **lightweight lexicon- and rule-based
model** for English, Filipino and Taglish, written in plain Python. There are no heavy ML libraries
or model downloads, and it runs instantly on any laptop.

## Setup (Windows + XAMPP)

1. Start **MySQL** in the XAMPP Control Panel.
2. In this folder:
   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. Check `.env` (DB_USER / DB_PASSWORD / DB_NAME). XAMPP's default is `root` with no password.
4. Create the database, either way:
   - **phpMyAdmin:** open http://localhost/phpmyadmin → **New** → create a database named `psupulse`
     (collation `utf8mb4_unicode_ci`) → select it → **Import** → choose `database\psupulse.sql` → **Go**.
     The file holds the tables and the full demo semester, but does not create the database itself. Or
   - **Script:** `python scripts\init_db.py` (empty system with only the admin account)
5. Run: `python run.py` and open http://127.0.0.1:5000

Demo logins: `admin / admin12345`. Everyone else uses the password `password123`:

| Role | Accounts |
|---|---|
| Student Affairs | `osa.reyes` |
| Department head (IT) | `head.it` |
| Faculty (IT) | `faculty.cruz`, `faculty.garcia`, `faculty.lim`, `faculty.mendoza`, `faculty.navarro`, `faculty.bautista`, `faculty.aquino` |
| Faculty (GE) | `faculty.ramos`, `faculty.delosreyes`, `faculty.villareal`, `faculty.salazar` |
| Students | `student01`–`student40` 1st year, `student41`–`student80` 2nd year, `student81`–`student120` 3rd year, `student121`–`student160` 4th year (the last 18 of the 3rd and 4th year are on the DA track) |

## Weekly flow (Section 4.2)

Admin opens the week's window → students submit anonymous comments on their courses, or on a
transaction at a university office (Cashier, Registrar, ...; offices are managed under Admin → Units) → admin clicks **Close & process**
on the Admin overview → comments are classified and grouped by topic →
results are aggregated by week and unit → alerts are raised → the weekly report is generated →
staff review trends and record the action taken on each alert.

## Folder map

| Path | Architecture component |
|---|---|
| `app/routes/feedback.py` | Feedback Collection Module |
| `app/ml/` | Sentiment Analysis Engine + Topic Grouping (preprocess, lexicon, sentiment, topics, keywords, evaluation) |
| `app/utils/processing.py` | Aggregation and Trend Service + Alerting Module |
| `app/routes/dashboard.py`, `app/routes/reports.py`, `app/utils/reports.py` | Dashboard and Report Module |
| `app/routes/alerts.py` | Alert follow-up (action taken and tracked) |
| `app/routes/auth.py`, `app/utils/decorators.py`, `app/utils/scope.py` | Access Control Module |
| `app/utils/privacy.py` | Anonymization (PII filter, one-way submission token) |
| `app/routes/admin.py` | Users, units, windows, settings, change log (Phase G/H), analyzer lab |
| `app/models/` | Data architecture (Section 4.3.2) |
| `database/psupulse.sql` | **Import this in phpMyAdmin** (into a database named `psupulse`): all tables and the demo semester |

## Scripts

| Script | Purpose |
|---|---|
| `init_db.py [--reset]` | Create the MySQL database, tables and the first admin |
| `_bootstrap.py` | Helper that lets the scripts import the `app` package |

The demo semester (1st semester, A.Y. 2026-2027: students, faculty loads, subject-aligned comments, alerts
and weekly reports) lives only in `database/psupulse.sql`. The generated comments are marked
`is_synthetic = 1`. To save the current database back to that file:
`C:\xampp\mysql\bin\mysqldump.exe -u root --skip-dump-date psupulse > database\psupulse.sql`
(new columns on existing tables also go in `app/models/upgrades.py`).

## Evaluation (Chapter 5.2)

Label at least 300 real comments in a CSV with columns `text,label,annotator_2`, then upload the file
in **Admin → Analyzer lab** to get accuracy, precision, recall, F1 and the confusion matrix.
`database/sample_labeled_feedback.csv` is a small sample for testing only. Don't report results from it.

## Curriculum (course list for the feedback form)

Courses are no longer hardcoded. They come from the `curriculum` table in MySQL.

### 1. Database tables

The `curriculum` table, the `track`/`year_level`/`semester` columns on `users` and the
`course_code`/`year_level`/`semester` columns on `feedback` are already in `database/psupulse.sql`;
`scripts/init_db.py` adds them to an older database. The course list itself comes from
`database/curriculum.csv`.

### 2. Set a student's track and term

A student sees courses for their own track (`WMT` or `DA`), year level and semester.
Set these on the `users` table (`track`, `year_level`, `semester`) — for example in phpMyAdmin
or via an admin form. If a student has no values stored, the form defaults to Fourth Year, 1st
Semester.

### 3. How the filter works

On the Weekly feedback form, students pick **Year level** and **Semester** from two dropdowns
(defaulting to their profile values). Changing either dropdown calls `GET
/feedback/api/curriculum?year=&sem=` and replaces only the course list (no page reload).

Track rule (enforced server-side):
- **WMT** students see WMT courses only.
- **DA** students see WMT courses plus DA courses, except WMT electives
  `URD_ELEC1_IT` to `URD_ELEC4_IT` (the DA electives replace them).

Only courses with `feedback_eligible = 1` are shown, sorted by course code. A course already
submitted this week is rendered disabled with a "Sent this week" badge, and a forged request for
it is rejected on the server.

## Curriculum as single source of truth (whole system)

The `curriculum` table is the single source of truth for course data across the entire system.
Every component that lists, selects, filters, groups or displays a course reads from it through
the shared helper `app.utils.curriculum.get_courses(year, sem, track, eligible_only)`:

- **Student form** (`app/routes/feedback.py`): course dropdown comes from `curriculum`, filtered
  by the student's track, year level and semester.
- **Department head dashboard & reports** (`app/routes/dashboard.py`, `app/utils/reports.py`):
  course filter dropdown, sentiment results and trend charts group by `course_code`,
  `year_level` and `semester`, displaying titles from `curriculum`.
- **Processing** (`app/utils/processing.py`): weekly aggregates are built both by unit and by
  `course_code`, so course feedback appears in course-level reports.
- **Feedback integrity**: `feedback.course_code` is a foreign key to `curriculum.course_code`
  (ON DELETE SET NULL). Old feedback rows with NULL or unknown course codes remain readable and
  are shown as "Uncategorized" in reports.

The old placeholder courses (ENG 101, IT 311, IT 313, MATH 101) in the `units` table remain only
for backward compatibility with historical feedback rows; no new code references them.


