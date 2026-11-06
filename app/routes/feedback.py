"""Feedback Collection Module: weekly, anonymous comments on enrolled courses and on
transactions made at university offices (cashier, registrar, ...)."""
from datetime import date

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from app.extensions import db
from app.models import Alert, Curriculum, Feedback, FeedbackWindow, SubmissionToken, Unit
from app.models.unit import COMMON_TRANSACTIONS
from app.utils.curriculum import get_courses_for_student
from app.utils.decorators import roles_required
from app.utils.privacy import scrub_pii, submission_token

bp = Blueprint("feedback", __name__, url_prefix="/feedback")


def _open_window():
    return (FeedbackWindow.query.filter_by(status="open")
            .order_by(FeedbackWindow.start_date.desc()).first())


def _offices():
    return Unit.query.filter_by(unit_type="office").order_by(Unit.name).all()


def _curriculum_for_term(year, sem):
    """Curriculum courses the current student may see for a term, ordered by course_code."""
    return get_courses_for_student(current_user.track, year, sem, eligible_only=True)


def _valid_course_codes(year, sem):
    """Set of course_code values the current student may submit feedback for in a term."""
    return {c.course_code for c in _curriculum_for_term(year, sem)}


def _already_submitted(window, unit_id):
    token = submission_token(current_user.id, window.id, unit_id)
    return SubmissionToken.query.filter_by(token_hash=token).first() is not None


@bp.route("/api/curriculum", methods=["GET"])
@roles_required("student")
def api_curriculum():
    """JSON course list for a term. Track rules enforced server-side; never trust the browser."""
    year = request.args.get("year", type=int)
    sem = request.args.get("sem", type=int)
    if year is None or sem is None or year < 1 or year > 4 or sem < 1 or sem > 2:
        return jsonify({"error": "Invalid year or semester."}), 400

    courses = _curriculum_for_term(year, sem)

    window = _open_window()
    sent_codes = set()
    if window:
        for c in courses:
            token = submission_token(current_user.id, window.id, c.course_code)
            if SubmissionToken.query.filter_by(token_hash=token).first():
                sent_codes.add(c.course_code)

    return jsonify([
        {
            "course_code": c.course_code,
            "course_title": c.course_title,
            "already_sent": c.course_code in sent_codes,
        }
        for c in courses
    ])


@bp.route("/", methods=["GET", "POST"])
@roles_required("student")
def submit():
    window = _open_window()
    offices = _offices()

    # Default term: student's profile, else Fourth Year / 1st Semester.
    default_year = current_user.year_level or 4
    default_semester = current_user.semester or 1

    default_courses = _curriculum_for_term(default_year, default_semester)

    # Already-sent set for the default term (server-rendered course list).
    sent_codes = set()
    if window:
        for c in default_courses:
            token = submission_token(current_user.id, window.id, c.course_code)
            if SubmissionToken.query.filter_by(token_hash=token).first():
                sent_codes.add(c.course_code)

    if request.method == "POST":
        if window is None:
            flash("The feedback window is closed. Please come back when the next week opens.", "error")
            return redirect(url_for("feedback.submit"))

        selection = (request.form.get("unit_id") or "").strip()
        text = (request.form.get("comment") or "").strip()
        transaction = (request.form.get("transaction_type") or "").strip()
        year_level = request.form.get("year_level", type=int)
        semester = request.form.get("semester", type=int)
        if year_level is None:
            year_level = default_year
        if semester is None:
            semester = default_semester
        min_c, max_c = current_app.config["FEEDBACK_MIN_CHARS"], current_app.config["FEEDBACK_MAX_CHARS"]
        is_office = selection.isdigit() and int(selection) in {o.id for o in offices}

        if not selection:
            flash("Please choose a course or university office.", "error")
        elif is_office:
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
            # Course feedback: validate against the student's curriculum.
            course_code = selection
            if course_code not in _valid_course_codes(year_level, semester):
                flash("Please choose a valid course for your year level and semester.", "error")
            elif not (min_c <= len(text) <= max_c):
                flash(f"Your comment should be between {min_c} and {max_c} characters.", "error")
            else:
                token = submission_token(current_user.id, window.id, course_code)
                if SubmissionToken.query.filter_by(token_hash=token).first():
                    flash("You already sent feedback for this course this week. Thank you!", "info")
                else:
                    clean, redacted = scrub_pii(text)
                    today = date.today()
                    db.session.add(SubmissionToken(window_id=window.id, token_hash=token, created_on=today))
                    db.session.add(Feedback(window_id=window.id, unit_id=None,
                                            course_code=course_code,
                                            year_level=year_level,
                                            semester=semester,
                                            text=clean, pii_redacted=redacted, submitted_on=today))
                    db.session.commit()
                    msg = "Thank you! Your feedback was submitted anonymously."
                    if redacted:
                        msg += " We removed personal details (such as names, numbers or emails) to protect your privacy."
                    flash(msg, "success")
                    return redirect(url_for("feedback.submit"))

    # Server-rendered status for the default term.
    office_status = {o.id: _already_submitted(window, o.id) for o in offices} if window else {}

    # "You said, we did": actions that staff chose to share publicly.
    my_unit_ids = set(o.id for o in offices)
    actions = (Alert.query.filter(Alert.status == "resolved", Alert.public_note.is_(True),
                                  db.or_(Alert.unit_id.in_(my_unit_ids or [-1]), Alert.unit_id.is_(None)))
               .order_by(Alert.updated_at.desc()).limit(5).all())

    return render_template("feedback/submit.html",
                           window=window, offices=offices,
                           default_courses=default_courses, sent_codes=sent_codes,
                           office_status=office_status,
                           default_year=default_year, default_semester=default_semester,
                           transactions=COMMON_TRANSACTIONS, actions=actions,
                           max_chars=current_app.config["FEEDBACK_MAX_CHARS"],
                           min_chars=current_app.config["FEEDBACK_MIN_CHARS"])
