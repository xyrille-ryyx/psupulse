"""Dashboard and comment explorer for faculty, department heads, student affairs and admins."""
from collections import Counter, defaultdict
from types import SimpleNamespace

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.extensions import db
from app.models import (Alert, Curriculum, Feedback, FeedbackWindow, SentimentResult, SemesterAggregate,
                        SemesterReport, Unit, User, WeeklyAggregate, FacultySubject)
from app.ml.topics import TOPIC_LABELS
from app.utils.audit import log_access
from app.utils.curriculum import get_courses, course_label
from app.utils.decorators import STAFF, roles_required
from app.utils.reports import build_monthly_summary, build_semestral_summary, generate_semester_report
from app.utils.scope import (OVERALL, can_see_overall, can_see_unit, visible_unit_ids, visible_units,
                             visible_units_by_type, unit_breadcrumb)
from app.utils.settings import get_setting
from app.utils.subjects import get_faculty_subjects

bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")


def _processed_windows():
    return FeedbackWindow.query.filter_by(status="processed").order_by(FeedbackWindow.start_date.desc()).all()


UNIT_RANK = {"college": 0, "department": 1, "office": 2, "course": 3}

OFFICE_TOPICS = ("safety", "facilities", "general")


def _resolve_term():
    """Read ?year_level=?semester= and return (year_level or None, semester or None)."""
    year_level = request.args.get("year_level", type=int)
    semester = request.args.get("semester", type=int)
    if year_level == 0:
        year_level = None
    if semester == 0:
        semester = None
    return year_level, semester


def _default_unit(year_level=None, semester=None):
    """University-wide for admins/student affairs; faculty land on their first course, heads on their
    department (or office). Term-scoped to the user's assignments for that term."""
    if can_see_overall(current_user):
        return None, None
    units = visible_units(current_user, year_level=year_level, semester=semester)
    if not units:
        abort(403)
    first = min(units, key=lambda u: UNIT_RANK.get(u.unit_type, 9)) \
        if current_user.role == "dept_head" else units[0]
    return first.id, first


def _resolve_unit(year_level=None, semester=None):
    """Read ?unit= and return (unit_id or None for university-wide, Unit or None)."""
    raw = request.args.get("unit") or None
    if raw is None:
        return _default_unit(year_level, semester)
    if raw == OVERALL:
        unit_id, unit = None, None
    else:
        try:
            unit_id = int(raw)
        except ValueError:
            abort(404)
        unit = db.get_or_404(Unit, unit_id)
    if not can_see_unit(current_user, unit_id, year_level=year_level, semester=semester):
        abort(403)
    return unit_id, unit


def _resolve_course():
    """Read ?course= and return (course_code or None, Curriculum or None)."""
    raw = request.args.get("course") or None
    if raw is None:
        return None, None
    course = Curriculum.query.filter_by(course_code=raw).first() or abort(404)
    return raw, course


ALL_TIME = "all"


def _resolve_window(windows):
    """Read ?window= : a window id, or 'all' for every processed week. Returns (window or None, param)."""
    raw = request.args.get("window")
    if raw == ALL_TIME:
        return None, ALL_TIME
    try:
        window_id = int(raw) if raw else windows[0].id
    except ValueError:
        abort(404)
    window = next((w for w in windows if w.id == window_id), None) or abort(404)
    return window, str(window.id)


def _combine(aggs, unit_id=None, unit=None, course_code=None, course=None, exclude_topics=None):
    """Merge weekly aggregates into one all-time summary with the same attributes."""
    aggs = [a for a in aggs if a.total]
    if not aggs:
        return None
    total = sum(a.total for a in aggs)
    counts = {k: sum(getattr(a, k) for a in aggs) for k in ("positive", "negative", "neutral")}
    topics = defaultdict(Counter)
    keywords = Counter()
    for a in aggs:
        for t in a.topics:
            if exclude_topics and t["topic"] in exclude_topics:
                continue
            topics[t["topic"]].update({k: t[k] for k in ("total", "positive", "negative", "neutral")})
        keywords.update({term: n for term, n in a.keywords})
    return SimpleNamespace(
        unit_id=unit_id, unit=unit, course_code=course_code, course=course,
        total=total, **counts,
        positive_share=counts["positive"] / total, negative_share=counts["negative"] / total,
        neutral_share=counts["neutral"] / total,
        avg_score=sum(a.avg_score * a.total for a in aggs) / total,
        delta_negative_share=None, delta_avg_score=None,
        topics=sorted(({"topic": t, **c} for t, c in topics.items()), key=lambda x: (-x["total"], x["topic"])),
        keywords=keywords.most_common(15),
    )


def _agg_filter(query, unit_id=None, course_code=None):
    if unit_id is not None:
        return query.filter(WeeklyAggregate.unit_id == unit_id)
    if course_code is not None:
        return query.filter(WeeklyAggregate.course_code == course_code)
    return query.filter(WeeklyAggregate.unit_id.is_(None), WeeklyAggregate.course_code.is_(None))


@bp.route("/")
@roles_required(*STAFF)
def index():
    windows = _processed_windows()
    year_level, semester = _resolve_term()
    unit_id, unit = _resolve_unit(year_level, semester)
    course_code, course = _resolve_course()
    min_n = get_setting("min_group_size")
    unit_choices = visible_units(current_user, year_level=year_level, semester=semester)
    course_choices = get_courses(eligible_only=True)

    if not windows:
        return render_template("dashboard/index.html", windows=[], unit=unit, unit_id=unit_id,
                               course=course, course_code=course_code,
                               unit_choices=unit_choices, course_choices=course_choices,
                               can_overall=can_see_overall(current_user),
                               year_level=year_level, semester=semester)

    window, window_param = _resolve_window(windows)
    processed_ids = [w.id for w in windows]

    # All aggregates for the current scope across all processed windows.
    scope_aggs = list(_agg_filter(WeeklyAggregate.query, unit_id, course_code).all())
    trend_rows = {(a.window_id, a.unit_id, a.course_code): a for a in scope_aggs}

    is_university_wide = unit_id is None and course_code is None
    exclude = None if is_university_wide else OFFICE_TOPICS
    if window is None:
        agg = _combine(scope_aggs, unit_id, unit, course_code, course, exclude_topics=exclude)
    else:
        agg = trend_rows.get((window.id, unit_id, course_code))
    suppressed = agg is None or agg.total < min_n

    trend = {"labels": [], "total": [], "positive": [], "negative": [], "neutral": [],
             "positive_n": [], "negative_n": [], "neutral_n": []}
    for w in reversed(windows):
        a = trend_rows.get((w.id, unit_id, course_code))
        ok = a is not None and a.total >= min_n
        trend["labels"].append(f"Wk {w.week_number}")
        trend["total"].append(a.total if a else 0)
        for key in ("positive", "negative", "neutral"):
            trend[key].append(round(getattr(a, f"{key}_share") * 100, 1) if ok else None)
            trend[f"{key}_n"].append(getattr(a, key) if ok else None)

    # Breakdown of child units (or courses, when viewing a course).
    child_ids = [c.id for c in unit.children] if unit else \
        [u.id for u in Unit.query.filter(Unit.unit_type.in_(("college", "office"))).all()]
    allowed = visible_unit_ids(current_user, year_level=year_level, semester=semester)
    if allowed is not None:
        child_ids = [c for c in child_ids if c in allowed]
    child_rows = (WeeklyAggregate.query.filter(WeeklyAggregate.window_id.in_([window.id] if window else processed_ids),
                                               WeeklyAggregate.unit_id.in_(child_ids or [-1]))
                  .join(Unit, WeeklyAggregate.unit_id == Unit.id).order_by(Unit.code).all())
    if window is None:
        by_unit = defaultdict(list)
        for row in child_rows:
            by_unit[row.unit_id].append(row)
        children = [_combine(rows, uid, rows[0].unit, exclude_topics=exclude) for uid, rows in by_unit.items()]
        children = sorted((c for c in children if c), key=lambda c: c.unit.code)
    else:
        children = child_rows

    # Open alerts within scope, newest first.
    alert_q = Alert.query.filter(Alert.status != "resolved")
    if allowed is not None:
        alert_q = alert_q.filter(Alert.unit_id.in_(allowed or [-1]))
    alerts = alert_q.order_by(Alert.created_at.desc(), Alert.id.desc()).limit(3).all()

    return render_template(
        "dashboard/index.html", windows=windows, window=window, window_param=window_param, unit=unit, unit_id=unit_id,
        course=course, course_code=course_code,
        default_window=str(windows[0].id), default_unit_id=_default_unit(year_level, semester)[0],
        unit_choices=unit_choices, course_choices=course_choices, can_overall=can_see_overall(current_user), agg=agg,
        suppressed=suppressed, min_n=min_n, trend=trend, children=children, alerts=alerts,
        topic_labels=TOPIC_LABELS, year_level=year_level, semester=semester,
    )


@bp.route("/comments")
@roles_required(*STAFF)
def comments():
    windows = _processed_windows()
    if not windows:
        return render_template("dashboard/comments.html", windows=[], items=None)
    year_level, semester = _resolve_term()
    unit_id, unit = _resolve_unit(year_level, semester)
    course_code, course = _resolve_course()
    window, window_param = _resolve_window(windows)
    sentiment = request.args.get("sentiment") or ""
    topic = request.args.get("topic") or ""
    subject_id = request.args.get("subject", "").strip() or None
    sort = request.args.get("sort") or "newest"
    page = request.args.get("page", 1, type=int)
    min_n = get_setting("min_group_size")
    course_choices = get_courses(eligible_only=True)

    if subject_id or unit_id:
        # When filtering by subject or unit, show feedback across all weeks
        query = (Feedback.query.join(SentimentResult, SentimentResult.feedback_id == Feedback.id)
                 .filter(Feedback.window_id.in_([w.id for w in windows])))
    else:
        query = (Feedback.query.join(SentimentResult, SentimentResult.feedback_id == Feedback.id)
                 .filter(Feedback.window_id.in_([window.id] if window else [w.id for w in windows])))
    if unit is not None:
        # Match feedback linked to this unit either via unit_id (office/legacy)
        # or via course_id/subject_id/course_code (new academic feedback).
        unit_code = unit.code
        query = query.filter(
            db.or_(
                Feedback.unit_id.in_(unit.descendant_ids()),
                Feedback.course_id == unit.id,
                Feedback.course_code == unit_code,
                Feedback.subject_id == unit_code,
            )
        )
    if course_code is not None:
        query = query.filter(Feedback.course_code == course_code)
    if subject_id:
        query = query.filter(Feedback.subject_id == subject_id)
    if year_level is not None:
        query = query.filter(Feedback.year_level == year_level)
    if semester is not None:
        query = query.filter(Feedback.semester == semester)

    is_university_wide = unit_id is None and course_code is None and subject_id is None

    if not is_university_wide:
        # Office-topic comments are only shown in university-wide view
        query = query.filter(~SentimentResult.topic.in_(OFFICE_TOPICS))
    total_in_group = query.count()

    items = None
    if total_in_group >= min_n:
        if sentiment in SentimentResult.LABELS:
            query = query.filter(SentimentResult.label == sentiment)
        if topic in TOPIC_LABELS:
            query = query.filter(SentimentResult.topic == topic)
        if sort == "newest":
            query = query.order_by(Feedback.submitted_on.desc(), Feedback.id.desc())
        elif sort == "oldest":
            query = query.order_by(Feedback.submitted_on.asc(), Feedback.id.asc())
        else:
            query = query.order_by(Feedback.submitted_on.desc(), Feedback.id.desc())
        items = query.paginate(
            page=page, per_page=current_app.config["COMMENTS_PER_PAGE"], error_out=False)
        log_access("view_comments", f"window={window_param} unit={unit.code if unit else course_code if course_code else 'all'}")

    return render_template(
        "dashboard/comments.html", windows=windows, window=window, window_param=window_param, unit=unit, unit_id=unit_id,
        course=course, course_code=course_code,
        default_window=str(windows[0].id), default_unit_id=_default_unit(year_level, semester)[0],
        unit_choices=visible_units(current_user, year_level=year_level, semester=semester), course_choices=course_choices, can_overall=can_see_overall(current_user),
        items=items, total_in_group=total_in_group, min_n=min_n, sentiment=sentiment, topic=topic, sort=sort,
        subject_id=subject_id,
        topic_labels=TOPIC_LABELS, year_level=year_level, semester=semester,
    )


@bp.route("/month")
@roles_required(*STAFF)
def month():
    """Monthly summary: aggregate all processed windows in a calendar month."""
    year = request.args.get("year", type=int)
    month = request.args.get("month", type=int)
    if not year or not month:
        # default to current month
        from datetime import datetime
        now = datetime.now()
        year, month = now.year, now.month
    summary = build_monthly_summary(year, month)
    if not summary:
        return render_template("dashboard/month.html", summary=None, year=year, month=month,
                               unit_choices=[], can_overall=can_see_overall(current_user))
    unit_choices = visible_units_by_type(current_user, "course")
    return render_template("dashboard/month.html", summary=summary, year=year, month=month,
                           unit_choices=unit_choices, can_overall=can_see_overall(current_user))


@bp.route("/semester")
@roles_required(*STAFF)
def semester():
    """Semestral summary: aggregate all processed windows in (year_level, semester)."""
    year_level = request.args.get("year_level", type=int)
    semester = request.args.get("semester", type=int)
    summary = None
    report = None
    if year_level and semester:
        summary = build_semestral_summary(year_level, semester)
        report = (SemesterReport.query.filter_by(year_level=year_level, semester=semester)
                  .order_by(SemesterReport.generated_at.desc()).first())
    unit_choices = visible_units_by_type(current_user, "course")
    return render_template("dashboard/semester.html", summary=summary, report=report,
                           year_level=year_level, semester=semester,
                           unit_choices=unit_choices, can_overall=can_see_overall(current_user))


@bp.route("/ranking")
@roles_required(*STAFF)
def ranking():
    """Faculty ranking by weighted average score for a term or overall."""
    year_level = request.args.get("year_level", type=int)
    semester = request.args.get("semester", type=int)
    rankings = []
    is_overall = not year_level or not semester
    if year_level and semester:
        # Faculty assigned to subjects for this term via faculty_subjects
        faculty_subjects = (db.session.query(FacultySubject.faculty_id, FacultySubject.subject_code)
                            .join(User, User.id == FacultySubject.faculty_id)
                            .filter(FacultySubject.year_level == year_level,
                                    FacultySubject.semester == semester,
                                    User.role == "faculty",
                                    User.active == True).all())
        if faculty_subjects:
            faculty_subject_map = {}
            for fid, subject_code in faculty_subjects:
                faculty_subject_map.setdefault(fid, set()).add(subject_code)
            # Comments for those subjects in this term, with sentiment scores
            min_n = get_setting("min_group_size")
            all_subject_codes = [sc for codes in faculty_subject_map.values() for sc in codes]
            rows = (db.session.query(Feedback.subject_id, SentimentResult.score)
                    .join(SentimentResult, SentimentResult.feedback_id == Feedback.id)
                    .filter(Feedback.year_level == year_level,
                            Feedback.semester == semester,
                            Feedback.subject_id.in_(all_subject_codes or [""])))
            faculty = {}
            for subject_code, score in rows.all():
                for fid, codes in faculty_subject_map.items():
                    if subject_code in codes:
                        if fid not in faculty:
                            faculty[fid] = {"weighted_sum": 0.0, "total_comments": 0, "subjects": set()}
                        faculty[fid]["weighted_sum"] += score
                        faculty[fid]["total_comments"] += 1
                        faculty[fid]["subjects"].add(subject_code)
            # Get faculty names
            faculty_users = {u.id: u for u in User.query.filter(
                User.id.in_(list(faculty.keys()))).all()}
            for fid, f in faculty.items():
                if f["total_comments"] >= min_n:
                    u = faculty_users.get(fid)
                    rankings.append({
                        "rank": 0, "username": u.username if u else str(fid),
                        "full_name": u.full_name if u else str(fid),
                        "avg_score": f["weighted_sum"] / f["total_comments"],
                        "total_comments": f["total_comments"],
                        "units": sorted(f["subjects"]),
                    })
            rankings.sort(key=lambda f: f["avg_score"], reverse=True)
            for i, f in enumerate(rankings, 1):
                f["rank"] = i
    else:
        # Overall ranking across all terms and subjects
        faculty_subjects = (db.session.query(FacultySubject.faculty_id, FacultySubject.subject_code)
                            .join(User, User.id == FacultySubject.faculty_id)
                            .filter(User.role == "faculty",
                                    User.active == True).all())
        if faculty_subjects:
            faculty_subject_map = {}
            for fid, subject_code in faculty_subjects:
                faculty_subject_map.setdefault(fid, set()).add(subject_code)
            # Comments for those subjects across all terms
            min_n = get_setting("min_group_size")
            all_subject_codes = [sc for codes in faculty_subject_map.values() for sc in codes]
            rows = (db.session.query(Feedback.subject_id, SentimentResult.score)
                    .join(SentimentResult, SentimentResult.feedback_id == Feedback.id)
                    .filter(Feedback.subject_id.in_(all_subject_codes or [""])))
            faculty = {}
            for subject_code, score in rows.all():
                for fid, codes in faculty_subject_map.items():
                    if subject_code in codes:
                        if fid not in faculty:
                            faculty[fid] = {"weighted_sum": 0.0, "total_comments": 0, "subjects": set()}
                        faculty[fid]["weighted_sum"] += score
                        faculty[fid]["total_comments"] += 1
                        faculty[fid]["subjects"].add(subject_code)
            # Get faculty names
            faculty_users = {u.id: u for u in User.query.filter(
                User.id.in_(list(faculty.keys()))).all()}
            for fid, f in faculty.items():
                if f["total_comments"] >= min_n:
                    u = faculty_users.get(fid)
                    rankings.append({
                        "rank": 0, "username": u.username if u else str(fid),
                        "full_name": u.full_name if u else str(fid),
                        "avg_score": f["weighted_sum"] / f["total_comments"],
                        "total_comments": f["total_comments"],
                        "units": sorted(f["subjects"]),
                    })
            rankings.sort(key=lambda f: f["avg_score"], reverse=True)
            for i, f in enumerate(rankings, 1):
                f["rank"] = i
    return render_template("dashboard/ranking.html", rankings=rankings,
                           year_level=year_level, semester=semester,
                           min_group_size=get_setting("min_group_size"),
                           can_overall=can_see_overall(current_user))


@bp.route("/faculty/subjects")
@roles_required("faculty", "admin", "student_affairs", "dept_head")
def faculty_subjects():
    """Show the current faculty member's assigned subjects with feedback counts."""
    if current_user.role != "faculty":
        # Admin/dept_head/student_affairs can pick a faculty via ?faculty_id=
        faculty_id = request.args.get("faculty_id", type=int)
        if not faculty_id:
            flash("Please select a faculty member.", "error")
            return redirect(url_for("admin.users"))
    else:
        faculty_id = current_user.id

    user = db.get_or_404(User, faculty_id)
    if user.role != "faculty":
        flash("The selected user is not a faculty member.", "error")
        return redirect(url_for("admin.users"))

    year_level = request.args.get("year_level", type=int)
    semester = request.args.get("semester", type=int)

    subjects = get_faculty_subjects(faculty_id, year_level=year_level, semester=semester)

    # Build feedback stats per subject.
    subject_stats = []
    for subj in subjects:
        term_yl = year_level if year_level is not None else subj.year_level
        term_sem = semester if semester is not None else subj.semester
        rows = (db.session.query(Feedback, SentimentResult)
                .join(SentimentResult, SentimentResult.feedback_id == Feedback.id)
                .filter(Feedback.subject_id == subj.course_code,
                        Feedback.year_level == term_yl,
                        Feedback.semester == term_sem)
                .all())
        total = len(rows)
        pos = sum(1 for _, s in rows if s.label == "positive")
        neg = sum(1 for _, s in rows if s.label == "negative")
        neu = sum(1 for _, s in rows if s.label == "neutral")
        subject_stats.append({
            "subject": subj,
            "year_level": term_yl,
            "semester": term_sem,
            "total": total,
            "positive": pos,
            "negative": neg,
            "neutral": neu,
            "avg_score": round(sum(s.score for _, s in rows) / total, 3) if total else 0.0,
        })

    terms = db.session.query(FacultySubject.year_level, FacultySubject.semester)\
        .filter_by(faculty_id=faculty_id).distinct().order_by(
        FacultySubject.year_level, FacultySubject.semester).all()

    return render_template("dashboard/faculty_subjects.html",
                           faculty=user, subject_stats=subject_stats,
                           terms=terms, year_level=year_level, semester=semester,
                           can_overall=can_see_overall(current_user))
