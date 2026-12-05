"""Load database/curriculum.csv into the curriculum table and create matching Unit records.

Usage:  python scripts/seed_curriculum.py

Uses INSERT ... ON DUPLICATE KEY UPDATE so running it more than once
never creates duplicates and always refreshes the row values.

Also creates `units` table records for every feedback-eligible curriculum course
(Unit.code == Curriculum.course_code) so faculty subject assignments can be
resolved to unit IDs for dashboard scope resolution.
"""
import csv
import os

import _bootstrap  # noqa: F401
from sqlalchemy.dialects.mysql import insert

from app import create_app
from app.extensions import db
from app.models import Curriculum, Unit


def _get_or_create_dit_department():
    """Return the DIT department unit, creating it under CCS college if missing."""
    college = Unit.query.filter_by(code="CCS", unit_type="college").first()
    if not college:
        college = Unit(code="CCS", name="College of Computer Studies", unit_type="college")
        db.session.add(college)
        db.session.flush()
    dit = Unit.query.filter_by(code="DIT", unit_type="department").first()
    if not dit:
        dit = Unit(code="DIT", name="Department of Information Technology", unit_type="department", parent=college)
        db.session.add(dit)
        db.session.flush()
    return dit


def main():
    app = create_app()
    csv_path = os.path.join(os.path.dirname(__file__), "..", "database", "curriculum.csv")
    inserted = 0
    updated = 0
    units_created = 0

    with app.app_context():
        dit = _get_or_create_dit_department()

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
            if result.rowcount == 1:
                inserted += 1
            else:
                updated += 1

            # Create a matching Unit record for feedback-eligible courses so
            # FacultySubject.subject_code can be resolved to a Unit.id for
            # dashboard scope resolution.
            if values["feedback_eligible"]:
                existing_unit = Unit.query.filter_by(code=values["course_code"]).first()
                if not existing_unit:
                    unit = Unit(
                        code=values["course_code"],
                        name=values["course_title"],
                        unit_type="course",
                        parent=dit,
                    )
                    db.session.add(unit)
                    units_created += 1

        db.session.commit()
        print(f"Curriculum seed complete: {inserted} inserted, {updated} updated ({len(rows)} rows total).")
        print(f"Unit records created for feedback-eligible courses: {units_created}")


if __name__ == "__main__":
    main()
