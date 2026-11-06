"""Load database/curriculum.csv into the curriculum table.

Usage:  python scripts/seed_curriculum.py

Uses INSERT ... ON DUPLICATE KEY UPDATE so running it more than once
never creates duplicates and always refreshes the row values.
"""
import csv
import os

import _bootstrap  # noqa: F401
from sqlalchemy.dialects.mysql import insert

from app import create_app
from app.extensions import db
from app.models import Curriculum


def main():
    app = create_app()
    csv_path = os.path.join(os.path.dirname(__file__), "..", "database", "curriculum.csv")
    inserted = 0
    updated = 0

    with app.app_context():
        with open(csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        for row in rows:
            values = {
                "program": "BSIT",
                "track": row["track"],
                "year_level": int(row["year_level"]),
                "semester": int(row["semester"]),
                "course_code": row["course_code"],
                "course_title": row["course_title"],
                "units": int(row["units"]),
                "feedback_eligible": bool(int(row["feedback_eligible"])),
            }
            # Unique constraint is (program, track, course_code).
            stmt = insert(Curriculum.__table__).values(**values)
            stmt = stmt.on_duplicate_key_update(
                program=stmt.inserted.program,
                year_level=stmt.inserted.year_level,
                semester=stmt.inserted.semester,
                course_title=stmt.inserted.course_title,
                units=stmt.inserted.units,
                feedback_eligible=stmt.inserted.feedback_eligible,
            )
            result = db.session.execute(stmt)
            # result.rowcount: 1 = insert, 2 = update (MySQL convention)
            if result.rowcount == 1:
                inserted += 1
            else:
                updated += 1

        db.session.commit()
        print(f"Curriculum seed complete: {inserted} inserted, {updated} updated ({len(rows)} rows total).")


if __name__ == "__main__":
    main()
