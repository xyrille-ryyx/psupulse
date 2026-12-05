"""Student-subject and faculty-subject assignment models.

Centralized curriculum-based subject assignment so Admin, Student, and Faculty
all reference the same subject records imported from curriculum.csv.
"""

from app.extensions import db
from app.models.base import now


class StudentSubject(db.Model):
    """Links a student to a curriculum subject they are enrolled in for a term."""

    __tablename__ = "student_subjects"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject_code = db.Column(
        db.String(30),
        db.ForeignKey("curriculum.course_code", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    year_level = db.Column(db.Integer, nullable=False, index=True)
    semester = db.Column(db.Integer, nullable=False, index=True)
    assigned_at = db.Column(db.DateTime, default=now, nullable=False)

    __table_args__ = (
        db.UniqueConstraint(
            "student_id", "subject_code", "year_level", "semester",
            name="uq_student_subject_term",
        ),
    )

    student = db.relationship("User", backref="student_subject_assignments")
    subject = db.relationship("Curriculum")

    def __repr__(self):
        return f"<StudentSubject {self.student_id}->{self.subject_code} Y{self.year_level} S{self.semester}>"


class FacultySubject(db.Model):
    """Links a faculty member to a curriculum subject they teach for a term."""

    __tablename__ = "faculty_subjects"

    id = db.Column(db.Integer, primary_key=True)
    faculty_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject_code = db.Column(
        db.String(30),
        db.ForeignKey("curriculum.course_code", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    year_level = db.Column(db.Integer, nullable=False, index=True)
    semester = db.Column(db.Integer, nullable=False, index=True)
    assigned_at = db.Column(db.DateTime, default=now, nullable=False)

    __table_args__ = (
        db.UniqueConstraint(
            "faculty_id", "subject_code", "year_level", "semester",
            name="uq_faculty_subject_term",
        ),
    )

    faculty = db.relationship("User", backref="faculty_subject_assignments")
    subject = db.relationship("Curriculum")

    def __repr__(self):
        return f"<FacultySubject {self.faculty_id}->{self.subject_code} Y{self.year_level} S{self.semester}>"
