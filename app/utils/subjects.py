"""Helpers for curriculum-based student and faculty subject assignments.

All three roles reference the same centralized `curriculum` table subject records.
StudentSubject and FacultySubject link users to subjects for a specific term.
"""

from app.models import (
    Curriculum, StudentSubject, FacultySubject, User,
)
from app.extensions import db


def get_student_subjects(student_id, year_level=None, semester=None):
    """Return Curriculum rows assigned to a student for a term.

    year_level/semester of None means match all-terms assignments (NULL in DB).
    """
    query = (
        db.session.query(Curriculum)
        .join(StudentSubject, StudentSubject.subject_code == Curriculum.course_code)
        .filter(StudentSubject.student_id == student_id)
    )
    if year_level is not None:
        query = query.filter(
            (StudentSubject.year_level.is_(None)) | (StudentSubject.year_level == year_level)
        )
    if semester is not None:
        query = query.filter(
            (StudentSubject.semester.is_(None)) | (StudentSubject.semester == semester)
        )
    return query.order_by(Curriculum.year_level, Curriculum.semester, Curriculum.course_code).all()


def get_student_subjects_by_term(student_id, year_level, semester):
    """Return Curriculum rows assigned to a student for a specific year/semester."""
    return (
        db.session.query(Curriculum)
        .join(StudentSubject, StudentSubject.subject_code == Curriculum.course_code)
        .filter(
            StudentSubject.student_id == student_id,
            StudentSubject.year_level == year_level,
            StudentSubject.semester == semester,
        )
        .order_by(Curriculum.course_code)
        .all()
    )


def get_student_total_units(student_id, year_level=None, semester=None):
    """Sum of units for the student's assigned subjects in a term."""
    subjects = get_student_subjects(student_id, year_level=year_level, semester=semester)
    return sum(s.units for s in subjects if s.feedback_eligible)


def validate_student_subject(student_id, subject_code, year_level, semester):
    """Return True if the student is assigned to this subject for the term."""
    row = (
        db.session.query(StudentSubject)
        .filter_by(student_id=student_id, subject_code=subject_code,
                   year_level=year_level, semester=semester)
        .first()
    )
    return row is not None


def get_faculty_subjects(faculty_id, year_level=None, semester=None):
    """Return Curriculum rows a faculty member teaches for a term."""
    query = (
        db.session.query(Curriculum)
        .join(FacultySubject, FacultySubject.subject_code == Curriculum.course_code)
        .filter(FacultySubject.faculty_id == faculty_id)
    )
    if year_level is not None:
        query = query.filter(
            (FacultySubject.year_level.is_(None)) | (FacultySubject.year_level == year_level)
        )
    if semester is not None:
        query = query.filter(
            (FacultySubject.semester.is_(None)) | (FacultySubject.semester == semester)
        )
    return query.order_by(Curriculum.year_level, Curriculum.semester, Curriculum.course_code).all()


def get_faculty_subjects_by_term(faculty_id, year_level, semester):
    """Return Curriculum rows a faculty member teaches for a specific year/semester."""
    return (
        db.session.query(Curriculum)
        .join(FacultySubject, FacultySubject.subject_code == Curriculum.course_code)
        .filter(
            FacultySubject.faculty_id == faculty_id,
            FacultySubject.year_level == year_level,
            FacultySubject.semester == semester,
        )
        .order_by(Curriculum.course_code)
        .all()
    )


def validate_faculty_subject(faculty_id, subject_code, year_level, semester):
    """Return True if the faculty member teaches this subject for the term."""
    row = (
        db.session.query(FacultySubject)
        .filter_by(faculty_id=faculty_id, subject_code=subject_code,
                   year_level=year_level, semester=semester)
        .first()
    )
    return row is not None


def assign_student_subject(student_id, subject_code, year_level, semester):
    """Create a student-subject assignment if it does not exist."""
    if validate_student_subject(student_id, subject_code, year_level, semester):
        return None
    assignment = StudentSubject(
        student_id=student_id, subject_code=subject_code,
        year_level=year_level, semester=semester,
    )
    db.session.add(assignment)
    db.session.flush()
    return assignment


def remove_student_subject(student_id, subject_code, year_level, semester):
    """Remove a student-subject assignment."""
    rows = (
        db.session.query(StudentSubject)
        .filter_by(student_id=student_id, subject_code=subject_code,
                   year_level=year_level, semester=semester)
        .all()
    )
    for row in rows:
        db.session.delete(row)
    return len(rows)


def assign_faculty_subject(faculty_id, subject_code, year_level, semester):
    """Create a faculty-subject assignment if it does not exist."""
    if validate_faculty_subject(faculty_id, subject_code, year_level, semester):
        return None
    assignment = FacultySubject(
        faculty_id=faculty_id, subject_code=subject_code,
        year_level=year_level, semester=semester,
    )
    db.session.add(assignment)
    db.session.flush()
    return assignment


def remove_faculty_subject(faculty_id, subject_code, year_level, semester):
    """Remove a faculty-subject assignment."""
    rows = (
        db.session.query(FacultySubject)
        .filter_by(faculty_id=faculty_id, subject_code=subject_code,
                   year_level=year_level, semester=semester)
        .all()
    )
    for row in rows:
        db.session.delete(row)
    return len(rows)


def get_all_students():
    return User.query.filter_by(role="student", active=True).order_by(User.username).all()


def get_all_faculty():
    return User.query.filter_by(role="faculty", active=True).order_by(User.username).all()


def get_curriculum_by_term(year_level, semester):
    return (
        Curriculum.query.filter_by(year_level=year_level, semester=semester)
        .order_by(Curriculum.course_code)
        .all()
    )
