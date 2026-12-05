"""Feedback Collection Module: weekly, anonymous comments on enrolled courses and on
transactions made at university offices (cashier, registrar, ...).

Students now submit feedback only for subjects assigned to them by the Admin
(via student_subjects). The year/semester dropdown is removed; the student's
assigned subjects for the current open window's term are shown instead.
"""
from datetime import date

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_

from app.extensions import db
from app.models import Alert, Curriculum, Feedback, FeedbackWindow, SubmissionToken, Unit
from app.models.subject_assignments import StudentSubject
from app.models.unit import COMMON_TRANSACTIONS
from app.utils.decorators import roles_required
from app.utils.privacy import scrub_pii, submission_token

bp = Blueprint("feedback", __name__, url_prefix="/feedback")


def _open_window():
    return (FeedbackWindow.query.filter_by(status="open")
            .order_by(FeedbackWindow.start_date.desc()).first())


def _offices():
    return Unit.query.filter_by(unit_type="office").order_by(Unit.name).all()


def _student_assigned_subjects():
    """Curriculum subjects assigned to the current student for their term,
    joined with any existing assignment year/semester info."""
    return (
        db.session.query(Curriculum, StudentSubject.year_level, StudentSubject.semester)
        .join(StudentSubject, StudentSubject.subject_code == Curriculum.course_code)
        .filter(
            StudentSubject.student_id == current_user.id,
            Curriculum.feedback_eligible == True,  # noqa: E712
        )
        .order_by(Curriculum.year_level, Curriculum.semester, Curriculum.course_code)
        .all()
    )


def _assigned_subject_codes():
    """Set of subject_code values the current student may submit feedback for."""
    rows = _student_assigned_subjects()
    return {r[0].course_code for r in rows}


def _already_submitted(window, subject_code):
    token = submission_token(current_user.id, window.id, subject_code)
    return SubmissionToken.query.filter_by(token_hash=token).first() is not None


@bp.route("/api/curriculum", methods=["GET"])
@roles_required("student")
def api_curriculum():
    """JSON list of the current student's assigned subjects for feedback.

    Replaces the old term-based curriculum endpoint. Only subjects assigned
    to this student via StudentSubject are returned, enforced server-side.
    """
    rows = _student_assigned_subjects()
    window = _open_window()
    sent_codes = set()
    if window:
        for subj, yl, sem in rows:
            token = submission_token(current_user.id, window.id, subj.course_code)
            if SubmissionToken.query.filter_by(token_hash=token).first():
                sent_codes.add(subj.course_code)

    return jsonify([
        {
            "course_code": subj.course_code,
            "course_title": subj.course_title,
            "year_level": subj.year_level,
            "semester": subj.semester,
            "units": subj.units,
            "assigned_year_level": yl,
            "assigned_semester": sem,
            "already_sent": subj.course_code in sent_codes,
        }
        for subj, yl, sem in rows
    ])


@bp.route("/", methods=["GET", "POST"])
@roles_required("student")
def submit():
    window = _open_window()
    offices = _offices()

    # Student's assigned subjects for feedback (server-side source of truth).
    assigned_rows = _student_assigned_subjects()
    assigned_subjects = [r[0] for r in assigned_rows]
    assigned_codes = {s.course_code for s in assigned_subjects}

    # Determine the term from assignments (first assignment's year/semester).
    if assigned_rows:
        default_year = assigned_rows[0][1] or current_user.year_level or 4
        default_semester = assigned_rows[0][2] or current_user.semester or 1
    else:
        default_year = current_user.year_level or 4
        default_semester = current_user.semester or 1

    # Already-sent set for the assigned subjects.
    sent_codes = set()
    if window:
        for subj in assigned_subjects:
            token = submission_token(current_user.id, window.id, subj.course_code)
            if SubmissionToken.query.filter_by(token_hash=token).first():
                sent_codes.add(subj.course_code)

    if request.method == "POST":
        if window is None:
            flash("The feedback window is closed. Please come back when the next week opens.", "error")
            return redirect(url_for("feedback.submit"))

        selection = (request.form.get("unit_id") or "").strip()
        text = (request.form.get("comment") or "").strip()
        transaction = (request.form.get("transaction_type") or "").strip()
        min_c, max_c = current_app.config["FEEDBACK_MIN_CHARS"], current_app.config["FEEDBACK_MAX_CHARS"]
        is_office = selection.isdigit() and int(selection) in {o.id for o in offices}

        if not selection:
            flash("Please choose a subject or university office.", "error")
        elif is_office:
            # Office feedback (unchanged behavior).
            if len(transaction) > 100:
                flash("Please keep the transaction description under 100 characters.", "error")
            elif not (min_c <= len(text) <= max_c):
                flash(f"Your comment should be between {min_c} and {max_c} characters.", "error")
            else:
                token = submission_token(current_user.id, window.id, int(selection))
                if SubmissionToken.query.filter_by(token_hash=token).first():
                    flash("You already sent feedback for this office this week. Thank you!", "info")
                else:
                    clean, redacted = scrub_pii(text)
                    clean_tx, tx_redacted = scrub_pii(transaction) if transaction else (None, False)
                    redacted = redacted or tx_redacted
                    today = date.today()
                    db.session.add(SubmissionToken(window_id=window.id, token_hash=token, created_on=today))
                    db.session.add(Feedback(window_id=window.id, unit_id=int(selection),
                                            transaction_type=clean_tx,
                                            text=clean, pii_redacted=redacted, submitted_on=today))
                    db.session.commit()
                    msg = "Thank you! Your feedback was submitted anonymously."
                    if redacted:
                        msg += " We removed personal details (such as names, numbers or emails) to protect your privacy."
                    flash(msg, "success")
                    return redirect(url_for("feedback.submit"))
        else:
            # Course/subject feedback: validate against student's assigned subjects.
            subject_code = selection
            if subject_code not in assigned_codes:
                flash("Please choose a subject assigned to you by your Admin.", "error")
            elif not (min_c <= len(text) <= max_c):
                flash(f"Your comment should be between {min_c} and {max_c} characters.", "error")
            else:
                # Backend re-validation: confirm the subject is assigned to this student for its term.
                subj = Curriculum.query.filter_by(course_code=subject_code).first()
                if not subj:
                    flash("Invalid subject selected.", "error")
                elif not StudentSubject.query.filter_by(
                    student_id=current_user.id, subject_code=subject_code,
                    year_level=subj.year_level, semester=subj.semester
                ).first():
                    flash("You are not assigned to this subject for your term.", "error")
                else:
                    token = submission_token(current_user.id, window.id, subject_code)
                    if SubmissionToken.query.filter_by(token_hash=token).first():
                        flash("You already sent feedback for this subject this week. Thank you!", "info")
                    else:
                        clean, redacted = scrub_pii(text)
                        today = date.today()
                        db.session.add(SubmissionToken(window_id=window.id, token_hash=token, created_on=today))
                        course_unit = Unit.query.filter_by(code=subject_code, unit_type="course").first()
                        db.session.add(Feedback(window_id=window.id, unit_id=None,
                                                course_id=course_unit.id if course_unit else None,
                                                course_code=subject_code,
                                                subject_id=subject_code,
                                                year_level=subj.year_level,
                                                semester=subj.semester,
                                                text=clean, pii_redacted=redacted, submitted_on=today))
                        db.session.commit()
                        msg = "Thank you! Your feedback was submitted anonymously."
                        if redacted:
                            msg += " We removed personal details (such as names, numbers or emails) to protect your privacy."
                        flash(msg, "success")
                        return redirect(url_for("feedback.submit"))

    # Server-rendered status for assigned subjects.
    office_status = {o.id: _already_submitted(window, o.id) for o in offices} if window else {}

    # "You said, we did": actions that staff chose to share publicly.
    my_unit_ids = set(o.id for o in offices)
    actions = (Alert.query.filter(Alert.status == "resolved", Alert.public_note.is_(True),
                                  db.or_(Alert.unit_id.in_(my_unit_ids or [-1]), Alert.unit_id.is_(None)))
               .order_by(Alert.updated_at.desc()).limit(5).all())

    return render_template("feedback/submit.html",
                           window=window, offices=offices,
                           assigned_subjects=assigned_subjects, sent_codes=sent_codes,
                           office_status=office_status,
                           default_year=default_year, default_semester=default_semester,
                           transactions=COMMON_TRANSACTIONS, actions=actions,
                           max_chars=current_app.config["FEEDBACK_MAX_CHARS"],
                           min_chars=current_app.config["FEEDBACK_MIN_CHARS"])
