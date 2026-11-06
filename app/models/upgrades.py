"""Changes for databases created before a model changed.

`db.create_all()` and CREATE TABLE IF NOT EXISTS never alter a table that already exists,
so every column added to a model after the first release is listed here. The statements are
written into database/psupulse.sql (scripts/export_schema.py) and run by scripts/init_db.py.
They are MariaDB syntax (XAMPP) and safe to run more than once.
"""

from sqlalchemy import text


def _constraint_exists(conn, table, constraint_name):
    row = conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.table_constraints "
        "WHERE table_schema = DATABASE() AND table_name = :t AND constraint_name = :c"
    ), {"t": table, "c": constraint_name}).scalar()
    return row > 0


def _index_exists(conn, table, index_name):
    row = conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.statistics "
        "WHERE table_schema = DATABASE() AND table_name = :t AND index_name = :i"
    ), {"t": table, "i": index_name}).scalar()
    return row > 0


SCHEMA_UPGRADES = [
    "ALTER TABLE feedback ADD COLUMN IF NOT EXISTS transaction_type VARCHAR(100) NULL AFTER unit_id;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS track VARCHAR(10) NULL AFTER last_login;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS year_level INT NULL AFTER track;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS semester INT NULL AFTER year_level;",
    "ALTER TABLE feedback ADD COLUMN IF NOT EXISTS course_code VARCHAR(30) NULL AFTER submitted_on;",
    "ALTER TABLE feedback ADD COLUMN IF NOT EXISTS year_level INT NULL AFTER course_code;",
    "ALTER TABLE feedback ADD COLUMN IF NOT EXISTS semester INT NULL AFTER year_level;",
    "ALTER TABLE feedback MODIFY COLUMN unit_id INT NULL;",
]


def apply_schema_upgrades(conn):
    """Apply column upgrades (idempotent ALTERs) plus conditional constraint/index adds."""
    for statement in SCHEMA_UPGRADES:
        conn.execute(text(statement))

    # Unique key on curriculum.course_code (needed for FK reference).
    if not _index_exists(conn, "curriculum", "uq_curriculum_course_code"):
        conn.execute(text(
            "ALTER TABLE curriculum ADD UNIQUE KEY uq_curriculum_course_code (course_code)"
        ))

    # FK: feedback.course_code -> curriculum.course_code
    if not _constraint_exists(conn, "feedback", "fk_feedback_curriculum"):
        conn.execute(text(
            "ALTER TABLE feedback "
            "ADD CONSTRAINT fk_feedback_curriculum "
            "FOREIGN KEY (course_code) REFERENCES curriculum(course_code) ON DELETE SET NULL"
        ))