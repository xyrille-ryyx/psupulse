"""System administration: users, units, feedback windows, settings, change log, analyzer lab."""
import csv
import io
from datetime import datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.extensions import db
from app.ml import analyze, engine_status
from app.ml.evaluation import cohens_kappa, evaluate
from app.ml.pipeline import get_primary_analyzer
from app.ml.sentiment import wordcount_analyzer
from app.models import (AccessLog, Alert, ChangeLog, Curriculum, Feedback, FeedbackWindow, Report, Unit, User,
                        UserUnit, StudentSubject, FacultySubject)
from app.models.base import now
from app.utils.audit import log_change
from app.utils.decorators import roles_required
from app.utils.processing import process_window
from app.utils.reports import generate_report, generate_semester_report
from app.utils.settings import DEFAULTS, all_settings, get_setting, set_setting
from app.utils.subjects import (assign_student_subject, assign_faculty_subject,
                                get_all_faculty, get_all_students, get_curriculum_by_term,
                                remove_student_subject, remove_faculty_subject,
                                validate_faculty_subject, validate_student_subject)

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
@roles_required("admin")
def guard():
    """Every admin route requires the admin role."""


# --------------------------------------------------------------------------- overview
@bp.route("/")
def index():
    stats = {
        "users": User.query.count(),
        "students": User.query.filter_by(role="student").count(),
        "units": Unit.query.count(),
        "windows": FeedbackWindow.query.count(),
        "feedback": Feedback.query.count(),
        "open_alerts": Alert.query.filter(Alert.status != "resolved").count(),
        "reports": Report.query.count(),
    }
    open_window = FeedbackWindow.query.filter_by(status="open").first()
    pending = (Feedback.query.filter_by(window_id=open_window.id).count() if open_window else 0)
    return render_template("admin/index.html", stats=stats, open_window=open_window, pending=pending)


# --------------------------------------------------------------------------- users
def _assign_units(user, unit_ids, year_level=None, semester=None):
    """Replace all unit assignments for a user, optionally scoped to a term.
    NULL year_level/semester means the assignment applies to all terms."""
    UserUnit.query.filter_by(user_id=user.id).delete()
    for uid in (unit_ids or []):
        db.session.add(UserUnit(user_id=user.id, unit_id=uid,
                                year_level=year_level, semester=semester))


def _unit_tree():
    """Top-level academic units (each with its children) and the standalone offices, for the unit picker."""
    roots = (Unit.query.filter(Unit.parent_id.is_(None), Unit.unit_type != "office")
             .order_by(Unit.unit_type != "college", Unit.code).all())
    offices = Unit.query.filter_by(unit_type="office").order_by(Unit.name).all()
    return {"unit_roots": roots, "offices": offices}


@bp.route("/users")
def users():
    role = request.args.get("role", "")
    query = User.query
    if role in User.ROLES:
        query = query.filter_by(role=role)
    return render_template("admin/users.html", users=query.order_by(User.role, User.username).all(),
                           role=role, **_unit_tree())


@bp.route("/users/new", methods=["POST"])
def user_create():
    f = request.form
    username = f.get("username", "").strip()
    if not username or not f.get("full_name") or f.get("role") not in User.ROLES:
        flash("Username, full name and role are required.", "error")
    elif User.query.filter_by(username=username).first():
        flash(f"Username '{username}' is already taken.", "error")
    elif len(f.get("password", "")) < 8:
        flash("Initial password must be at least 8 characters.", "error")
    else:
        user = User(username=username, full_name=f["full_name"].strip(),
                    email=f.get("email", "").strip() or None, role=f["role"])
        user.set_password(f["password"])
        _assign_units(user, f.getlist("unit_ids", type=int),
                      f.get("year_level", type=int), f.get("semester", type=int))
        db.session.add(user)
        db.session.commit()
        flash(f"User '{username}' created.", "success")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>", methods=["GET", "POST"])
def user_edit(user_id):
    user = db.get_or_404(User, user_id)
    # Pre-select the term from the user's existing assignments (first non-None term).
    term_yl = term_sm = None
    for uu in user.user_unit_assignments:
        if uu.year_level is not None or uu.semester is not None:
            term_yl = uu.year_level
            term_sm = uu.semester
            break
    if request.method == "POST":
        f = request.form
        user.full_name = f.get("full_name", user.full_name).strip()
        user.email = f.get("email", "").strip() or None
        if f.get("role") in User.ROLES and user.id != current_user.id:
            user.role = f["role"]
        _assign_units(user, f.getlist("unit_ids", type=int),
                      f.get("year_level", type=int), f.get("semester", type=int))
        if f.get("password"):
            if len(f["password"]) < 8:
                flash("New password must be at least 8 characters.", "error")
                return redirect(url_for("admin.user_edit", user_id=user.id))
            user.set_password(f["password"])
        db.session.commit()
        flash("User updated.", "success")
        return redirect(url_for("admin.users"))
    return render_template("admin/user_edit.html", user=user, **_unit_tree(),
                           term_yl=term_yl, term_sm=term_sm)


@bp.route("/users/<int:user_id>/toggle", methods=["POST"])
def user_toggle(user_id):
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        flash("You cannot disable your own account.", "error")
    else:
        user.active = not user.active
        db.session.commit()
        flash(f"{user.username} is now {'active' if user.active else 'disabled'}.", "success")
    return redirect(url_for("admin.users"))


# --------------------------------------------------------------------------- units
@bp.route("/units")
def units():
    colleges = Unit.query.filter_by(unit_type="college").order_by(Unit.code).all()
    offices = Unit.query.filter_by(unit_type="office").order_by(Unit.name).all()
    orphans = Unit.query.filter(Unit.unit_type.notin_(("college", "office")), Unit.parent_id.is_(None)).all()
    parents = Unit.query.filter(Unit.unit_type.in_(("college", "department"))).order_by(Unit.code).all()
    return render_template("admin/units.html", colleges=colleges, offices=offices, orphans=orphans,
                           parents=parents)


@bp.route("/units/new", methods=["POST"])
def unit_create():
    f = request.form
    code, name, unit_type = f.get("code", "").strip().upper(), f.get("name", "").strip(), f.get("unit_type")
    parent_id = f.get("parent_id", type=int)
    parent = db.session.get(Unit, parent_id) if parent_id else None
    expected_parent = {"college": None, "department": "college", "course": "department",
                       "office": None}.get(unit_type, "x")
    if not code or not name or unit_type not in Unit.TYPES:
        flash("Code, name and type are required.", "error")
    elif Unit.query.filter_by(code=code).first():
        flash(f"Unit code '{code}' already exists.", "error")
    elif (parent.unit_type if parent else None) != expected_parent:
        flash(f"A {unit_type} must be placed under a {expected_parent}." if expected_parent
              else f"{unit_type.title()}s cannot have a parent unit.", "error")
    else:
        db.session.add(Unit(code=code, name=name, unit_type=unit_type, parent=parent))
        log_change("units", f"Added {unit_type} {code} — {name}")
        db.session.commit()
        flash(f"{unit_type.title()} {code} added.", "success")
    return redirect(url_for("admin.units"))


# --------------------------------------------------------------------------- feedback windows
@bp.route("/windows")
def windows():
    rows = FeedbackWindow.query.order_by(FeedbackWindow.start_date.desc()).all()
    counts = dict(db.session.query(Feedback.window_id, db.func.count(Feedback.id))
                  .group_by(Feedback.window_id).all())
    last = rows[0] if rows else None
    return render_template("admin/windows.html", windows=rows, counts=counts,
                           next_week=(last.week_number + 1) if last else 1)


@bp.route("/windows/new", methods=["POST"])
def window_create():
    f = request.form
    try:
        start = datetime.strptime(f["start_date"], "%Y-%m-%d").date()
        end = datetime.strptime(f["end_date"], "%Y-%m-%d").date()
        week = int(f["week_number"])
    except (KeyError, ValueError):
        flash("Please provide a week number, start date and end date.", "error")
        return redirect(url_for("admin.windows"))
    if end < start:
        flash("End date must be on or after the start date.", "error")
    else:
        label = f.get("label", "").strip() or f"Week {week}"
        db.session.add(FeedbackWindow(label=label, week_number=week, start_date=start, end_date=end))
        db.session.commit()
        flash(f"{label} scheduled.", "success")
    return redirect(url_for("admin.windows"))


@bp.route("/windows/<int:window_id>/<action>", methods=["POST"])
def window_action(window_id, action):
    window = db.get_or_404(FeedbackWindow, window_id)
    if action == "open":
        if FeedbackWindow.query.filter(FeedbackWindow.status == "open", FeedbackWindow.id != window.id).first():
            flash("Another window is already open. Close it first.", "error")
        elif window.status != "scheduled":
            flash("Only scheduled windows can be opened.", "error")
        else:
            window.status, window.opened_at = "open", now()
            db.session.commit()
            flash(f"{window.label} is now open for student feedback.", "success")
    elif action == "close":
        if window.status != "open":
            flash("Only an open window can be closed.", "error")
        else:
            window.status, window.closed_at = "closed", now()
            db.session.commit()
            flash(f"{window.label} closed. Run processing to classify and report.", "success")
    elif action in ("process", "reprocess"):
        if window.status in ("scheduled",):
            flash("This window has not been opened yet.", "error")
        else:
            result = process_window(window, current_user, reclassify=(action == "reprocess"))
            flash(f"{window.label} processed: {result['classified']} comments classified, "
                  f"{result['alerts']} alert(s) raised, weekly report generated.", "success")
    elif action == "report":
        if window.status != "processed":
            flash("Process the window before generating its report.", "error")
        else:
            generate_report(window, current_user)
            db.session.commit()
            flash("Weekly report regenerated.", "success")
    elif action == "delete":
        if window.feedback.count():
            flash("Windows that already contain feedback cannot be deleted.", "error")
        else:
            db.session.delete(window)
            db.session.commit()
            flash("Window deleted.", "success")
    else:
        abort(404)
    return redirect(url_for("admin.windows"))


# --------------------------------------------------------------------------- end of semester
@bp.route("/semester/close", methods=["POST"])
@roles_required("admin")
def semester_close():
    """Lock a term and generate its semestral report when all windows are processed."""
    f = request.form
    year_level = f.get("year_level", type=int)
    semester = f.get("semester", type=int)
    if not year_level or not semester:
        flash("Please provide year level and semester.", "error")
        return redirect(url_for("admin.windows"))

    from app.models import Feedback, SemesterAggregate, SemesterReport
    from app.utils.reports import build_semestral_summary, generate_semester_report

    term_windows = (FeedbackWindow.query.join(Feedback, Feedback.window_id == FeedbackWindow.id)
                    .filter(Feedback.year_level == year_level, Feedback.semester == semester,
                            FeedbackWindow.status == "processed")
                    .distinct().all())
    all_windows = (FeedbackWindow.query.join(Feedback, Feedback.window_id == FeedbackWindow.id)
                   .filter(Feedback.year_level == year_level, Feedback.semester == semester)
                   .distinct().all())
    if not all_windows:
        flash("No feedback windows found for this term.", "error")
        return redirect(url_for("admin.windows"))
    if len(term_windows) != len(all_windows):
        flash("Not all windows for this term are processed yet.", "error")
        return redirect(url_for("admin.windows"))

    report = generate_semester_report(year_level, semester, current_user)
    if report:
        db.session.commit()
        flash(f"Semestral report generated for Year {year_level} Semester {semester}.", "success")
    else:
        flash("No data to report for this term.", "error")
    return redirect(url_for("admin.windows"))


# --------------------------------------------------------------------------- settings & governance
@bp.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        reason = request.form.get("reason", "").strip()
        changed = []
        try:
            for key in DEFAULTS:
                new = request.form.get(key, "").strip()
                if new and str(get_setting(key)) != new:
                    old = get_setting(key)
                    set_setting(key, new)
                    changed.append(f"{key}: {old} → {new}")
        except ValueError:
            db.session.rollback()
            flash("Please enter valid numbers.", "error")
            return redirect(url_for("admin.settings"))
        if changed:
            log_change("settings", "; ".join(changed), reason or None)
            db.session.commit()
            flash("Settings saved and recorded in the change log.", "success")
        else:
            flash("No changes.", "info")
        return redirect(url_for("admin.settings"))
    return render_template("admin/settings.html", settings=all_settings())


@bp.route("/changelog", methods=["GET", "POST"])
def changelog():
    if request.method == "POST":
        category = request.form.get("category")
        description = request.form.get("description", "").strip()
        if category not in ChangeLog.CATEGORIES or not description:
            flash("Category and description are required.", "error")
        else:
            log_change(category, description, request.form.get("reason", "").strip() or None)
            db.session.commit()
            flash("Change recorded.", "success")
        return redirect(url_for("admin.changelog"))
    entries = ChangeLog.query.order_by(ChangeLog.created_at.desc()).limit(200).all()
    return render_template("admin/changelog.html", entries=entries, categories=ChangeLog.CATEGORIES)


@bp.route("/access-logs")
def access_logs():
    logs = AccessLog.query.order_by(AccessLog.created_at.desc()).limit(300).all()
    return render_template("admin/access_logs.html", logs=logs)


# --------------------------------------------------------------------------- analyzer lab
def _read_labeled_csv(file_storage):
    """CSV with columns: text,label  (optional: annotator_2 for Cohen's kappa)."""
    content = file_storage.read().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(content))
    rows = [r for r in reader if (r.get("text") or "").strip() and (r.get("label") or "").strip()]
    texts = [r["text"].strip() for r in rows]
    labels = [r["label"].strip().lower() for r in rows]
    second = [(r.get("annotator_2") or "").strip().lower() for r in rows]
    return texts, labels, second


@bp.route("/analyzer", methods=["GET", "POST"])
def analyzer():
    sample, result, evaluation = request.form.get("text", ""), None, None
    if request.method == "POST":
        if request.form.get("mode") == "evaluate":
            upload = request.files.get("dataset")
            if not upload or not upload.filename:
                flash("Choose a labeled CSV file (columns: text,label).", "error")
            else:
                try:
                    texts, labels, second = _read_labeled_csv(upload)
                except (UnicodeDecodeError, csv.Error):
                    texts = []
                if not texts:
                    flash("No usable rows found. The CSV needs 'text' and 'label' columns.", "error")
                else:
                    evaluation = {
                        "n": len(texts),
                        "reports": [evaluate(texts, labels, a) for a in (get_primary_analyzer(), wordcount_analyzer)],
                        "kappa": cohens_kappa(labels, second) if any(second) else None,
                    }
        elif sample.strip():
            result = analyze(sample)
            result["baseline"] = wordcount_analyzer.score(sample).label
    return render_template("admin/analyzer.html", sample=sample, result=result, evaluation=evaluation,
                            engine=engine_status())


# --------------------------------------------------------------------------- curriculum management
@bp.route("/subjects")
def subjects():
    """Centralized curriculum subject catalog view."""
    year_level = request.args.get("year_level", type=int)
    semester = request.args.get("semester", type=int)
    search = request.args.get("q", "").strip()

    query = Curriculum.query
    if year_level:
        query = query.filter_by(year_level=year_level)
    if semester:
        query = query.filter_by(semester=semester)
    if search:
        like = f"%{search}%"
        query = query.filter(db.or_(Curriculum.course_code.ilike(like),
                                    Curriculum.course_title.ilike(like)))
    subjects = query.order_by(Curriculum.year_level, Curriculum.semester, Curriculum.course_code).all()
    return render_template("admin/subjects.html", subjects=subjects,
                           year_level=year_level, semester=semester, search=search)


# --------------------------------------------------------------------------- student subject assignments
@bp.route("/assignments/students", methods=["GET", "POST"])
def assign_students():
    """Manage student-subject assignments."""
    if request.method == "POST":
        f = request.form
        action = f.get("action")
        student_id = f.get("student_id", type=int)
        subject_code = f.get("subject_code", "").strip()
        year_level = f.get("year_level", type=int)
        semester = f.get("semester", type=int)

        if action == "assign":
            if not all([student_id, subject_code, year_level, semester]):
                flash("All fields are required for assignment.", "error")
            elif not validate_student_subject(student_id, subject_code, year_level, semester):
                subj = Curriculum.query.filter_by(course_code=subject_code).first()
                if not subj:
                    flash(f"Subject '{subject_code}' not found in curriculum.", "error")
                else:
                    assign_student_subject(student_id, subject_code, year_level, semester)
                    db.session.commit()
                    flash(f"Assigned {subject_code} to student {student_id}.", "success")
            else:
                flash("This student is already assigned to that subject for the term.", "error")
        elif action == "remove":
            if not all([student_id, subject_code, year_level, semester]):
                flash("All fields are required for removal.", "error")
            else:
                removed = remove_student_subject(student_id, subject_code, year_level, semester)
                db.session.commit()
                if removed:
                    flash(f"Removed {subject_code} from student {student_id}.", "success")
                else:
                    flash("No matching assignment found.", "error")
        return redirect(url_for("admin.assign_students"))

    students = get_all_students()
    terms = db.session.query(StudentSubject.year_level, StudentSubject.semester)\
        .distinct().order_by(StudentSubject.year_level, StudentSubject.semester).all()
    curriculum_terms = db.session.query(Curriculum.year_level, Curriculum.semester)\
        .distinct().order_by(Curriculum.year_level, Curriculum.semester).all()

    # Build curriculum_by_term for the subject select dropdown.
    curriculum_by_term = {}
    for yt, st in curriculum_terms:
        curriculum_by_term[(yt, st)] = (Curriculum.query.filter_by(year_level=yt, semester=st)
                                        .order_by(Curriculum.course_code).all())

    # Build per-student assignment data
    student_data = []
    for s in students:
        assignments = (db.session.query(StudentSubject, Curriculum)
                       .join(Curriculum, StudentSubject.subject_code == Curriculum.course_code)
                       .filter(StudentSubject.student_id == s.id)
                       .order_by(Curriculum.year_level, Curriculum.semester, Curriculum.course_code)
                       .all())
        subjects = [{"code": a.subject_code, "title": c.course_title,
                     "units": c.units, "year_level": a.year_level, "semester": a.semester}
                    for a, c in assignments]
        total_units = sum(sbj["units"] for sbj in subjects if sbj["units"])
        student_data.append({
            "user": s,
            "subjects": subjects,
            "total_units": total_units,
        })

    return render_template("admin/assign_students.html",
                           students=student_data, terms=terms,
                           curriculum_terms=curriculum_terms,
                           curriculum_by_term=curriculum_by_term)


# --------------------------------------------------------------------------- faculty subject assignments
@bp.route("/assignments/faculty", methods=["GET", "POST"])
def assign_faculty():
    """Manage faculty-subject assignments."""
    if request.method == "POST":
        f = request.form
        action = f.get("action")
        faculty_id = f.get("faculty_id", type=int)
        subject_code = f.get("subject_code", "").strip()
        year_level = f.get("year_level", type=int)
        semester = f.get("semester", type=int)

        if action == "assign":
            if not all([faculty_id, subject_code, year_level, semester]):
                flash("All fields are required for assignment.", "error")
            elif not validate_faculty_subject(faculty_id, subject_code, year_level, semester):
                subj = Curriculum.query.filter_by(course_code=subject_code).first()
                if not subj:
                    flash(f"Subject '{subject_code}' not found in curriculum.", "error")
                else:
                    assign_faculty_subject(faculty_id, subject_code, year_level, semester)
                    db.session.commit()
                    flash(f"Assigned {subject_code} to faculty {faculty_id}.", "success")
            else:
                flash("This faculty is already assigned to that subject for the term.", "error")
        elif action == "remove":
            if not all([faculty_id, subject_code, year_level, semester]):
                flash("All fields are required for removal.", "error")
            else:
                removed = remove_faculty_subject(faculty_id, subject_code, year_level, semester)
                db.session.commit()
                if removed:
                    flash(f"Removed {subject_code} from faculty {faculty_id}.", "success")
                else:
                    flash("No matching assignment found.", "error")
        return redirect(url_for("admin.assign_faculty"))

    faculty = get_all_faculty()
    terms = db.session.query(FacultySubject.year_level, FacultySubject.semester)\
        .distinct().order_by(FacultySubject.year_level, FacultySubject.semester).all()
    curriculum_terms = db.session.query(Curriculum.year_level, Curriculum.semester)\
        .distinct().order_by(Curriculum.year_level, Curriculum.semester).all()

    curriculum_by_term = {}
    for yt, st in curriculum_terms:
        curriculum_by_term[(yt, st)] = (Curriculum.query.filter_by(year_level=yt, semester=st)
                                        .order_by(Curriculum.course_code).all())

    # Build per-faculty assignment data
    faculty_data = []
    for f_user in faculty:
        assignments = (db.session.query(FacultySubject, Curriculum)
                       .join(Curriculum, FacultySubject.subject_code == Curriculum.course_code)
                       .filter(FacultySubject.faculty_id == f_user.id)
                       .order_by(Curriculum.year_level, Curriculum.semester, Curriculum.course_code)
                       .all())
        subjects = [{"code": a.subject_code, "title": c.course_title,
                     "year_level": a.year_level, "semester": a.semester}
                    for a, c in assignments]
        faculty_data.append({
            "user": f_user,
            "subjects": subjects,
        })

    return render_template("admin/assign_faculty.html",
                           faculty=faculty_data, terms=terms,
                           curriculum_by_term=curriculum_by_term)

