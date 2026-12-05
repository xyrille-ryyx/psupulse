"""Backfill Feedback.course_id from existing subject_id values.

For each Feedback row where course_id is NULL but subject_id is set,
find the matching Unit (unit_type='course', code == subject_id) and
populate course_id with that unit's integer id.

Usage:  python scripts/backfill_course_id.py
"""
import _bootstrap  # noqa: F401
from app import create_app
from app.extensions import db
from app.models import Feedback, Unit


def main():
    app = create_app()
    with app.app_context():
        rows = Feedback.query.filter(Feedback.course_id.is_(None), Feedback.subject_id.isnot(None)).all()
        updated = 0
        skipped = 0
        for fb in rows:
            unit = Unit.query.filter_by(code=fb.subject_id, unit_type="course").first()
            if unit:
                fb.course_id = unit.id
                updated += 1
            else:
                skipped += 1
        db.session.commit()
        print(f"Backfill complete: {updated} rows updated, {skipped} rows skipped (no matching course unit).")


if __name__ == "__main__":
    main()
