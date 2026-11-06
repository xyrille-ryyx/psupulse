from app.extensions import db


class Curriculum(db.Model):
    """Catalogue of courses offered per program / track / year / semester.
    Drives the course list on the weekly feedback form."""

    __tablename__ = "curriculum"

    id = db.Column(db.Integer, primary_key=True)
    program = db.Column(db.String(20), default="BSIT", nullable=False)
    track = db.Column(db.String(10), nullable=False)  # 'WMT' or 'DA'
    year_level = db.Column(db.Integer, nullable=False)
    semester = db.Column(db.Integer, nullable=False)
    course_code = db.Column(db.String(30), nullable=False)
    course_title = db.Column(db.String(150), nullable=False)
    units = db.Column(db.Integer, nullable=False)
    feedback_eligible = db.Column(db.Boolean, default=True, nullable=False)

    __table_args__ = (
        db.UniqueConstraint("program", "track", "course_code", name="uq_curriculum_course"),
        db.UniqueConstraint("course_code", name="uq_curriculum_course_code"),
    )

    def __repr__(self):
        return f"<Curriculum {self.course_code}>"
