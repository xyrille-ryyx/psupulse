"""Weekly report snapshots and CSV export."""
import csv
import io
from collections import Counter, defaultdict

from app.extensions import db
from app.ml.pipeline import get_primary_analyzer
from app.ml.topics import TOPIC_LABELS
from app.models import (Curriculum, FeedbackWindow, Report, SemesterAggregate, SemesterReport,
                        Unit, WeeklyAggregate)
from app.models.base import dump_json, load_json, now
from app.utils.settings import get_setting

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _agg_dict(agg, min_n):
    suppressed = agg.total < min_n
    base = {"unit_id": agg.unit_id, "total": agg.total, "suppressed": suppressed}
    if suppressed:
        return base  # counts withheld to avoid identifying students in small groups
    base.update({
        "positive": agg.positive, "negative": agg.negative, "neutral": agg.neutral,
        "positive_share": agg.positive_share, "negative_share": agg.negative_share,
        "neutral_share": agg.neutral_share, "avg_score": agg.avg_score,
        "delta_negative_share": agg.delta_negative_share, "delta_avg_score": agg.delta_avg_score,
        "topics": agg.topics, "keywords": agg.keywords[:10],
    })
    return base


def _highlights(overall, unit_rows):
    notes = []
    if overall and not overall["suppressed"]:
        notes.append(
            f"{overall['total']} comments this week: {overall['positive_share'] * 100:.0f}% positive, "
            f"{overall['negative_share'] * 100:.0f}% negative, {overall['neutral_share'] * 100:.0f}% neutral."
        )
        if overall.get("delta_negative_share") is not None:
            direction = "up" if overall.get("delta_negative_share", 0) > 0 else "down"
            notes.append(f"Negative share is {direction} {abs(overall.get('delta_negative_share', 0)) * 100:.0f} "
                         "points from last week.")
        concerns = [t for t in overall["topics"] if t["topic"] != "general" and t["negative"]]
        if concerns:
            top = max(concerns, key=lambda t: t["negative"])
            notes.append(f"Most negative comments were about {TOPIC_LABELS.get(top['topic'], top['topic'])} "
                         f"({top['negative']} of {top['total']}).")
        strengths = [t for t in overall["topics"] if t["topic"] != "general" and t["positive"]]
        if strengths:
            top = max(strengths, key=lambda t: t["positive"])
            notes.append(f"Most positive comments were about {TOPIC_LABELS.get(top['topic'], top['topic'])} "
                         f"({top['positive']} of {top['total']}).")
    courses = [r for r in unit_rows if r["unit_type"] == "course" and not r["suppressed"]
               and r.get("delta_negative_share") is not None]
    if courses:
        worst = max(courses, key=lambda r: r["delta_negative_share"])
        if worst["delta_negative_share"] > 0:
            notes.append(f"Largest rise in negative sentiment: {worst['code']} "
                         f"(+{worst['delta_negative_share'] * 100:.0f} points).")
        best = max(courses, key=lambda r: r["positive_share"])
        notes.append(f"Most positive course: {best['code']} ({best['positive_share'] * 100:.0f}% positive).")
    return notes


def build_summary(window):
    min_n = get_setting("min_group_size")
    aggs = WeeklyAggregate.query.filter_by(window_id=window.id).all()
    units = {u.id: u for u in Unit.query.all()}
    courses = {c.course_code: c for c in Curriculum.query.all()}
    overall = next((_agg_dict(a, min_n) for a in aggs if a.unit_id is None and a.course_code is None), None)

    type_order = {"college": 0, "department": 1, "course": 2, "office": 3}
    unit_rows = []
    for a in aggs:
        if a.unit_id is None and a.course_code is None:
            continue
        if a.course_code:
            c = courses.get(a.course_code)
            row = _agg_dict(a, min_n)
            row.update({"code": a.course_code, "name": c.course_title if c else a.course_code,
                        "unit_type": "course", "parent_code": None})
        else:
            u = units[a.unit_id]
            row = _agg_dict(a, min_n)
            row.update({"code": u.code, "name": u.name, "unit_type": u.unit_type,
                        "parent_code": u.parent.code if u.parent else None})
        unit_rows.append(row)
    unit_rows.sort(key=lambda r: (type_order.get(r["unit_type"], 9), r["code"]))

    alerts = [{
        "id": al.id, "unit_id": al.unit_id, "unit_code": al.unit.code if al.unit else "University-wide",
        "type": al.type_label, "severity": al.severity, "message": al.message, "status": al.status,
    } for al in sorted(window.alerts, key=lambda a: SEVERITY_ORDER.get(a.severity, 9))]

    return {
        "window": {"id": window.id, "label": window.label, "week_number": window.week_number,
                   "start_date": window.start_date.isoformat(), "end_date": window.end_date.isoformat()},
        "min_group_size": min_n,
        "analyzer": get_primary_analyzer().name,
        "overall": overall,
        "units": unit_rows,
        "alerts": alerts,
        "highlights": _highlights(overall, unit_rows),
    }


def generate_report(window, user=None):
    report = window.report or Report(window_id=window.id)
    report.summary_json = dump_json(build_summary(window))
    report.generated_at = now()
    report.generated_by_id = user.id if user else None
    db.session.add(report)
    db.session.flush()
    return report


def report_csv(summary, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["PSU Pulse weekly report", summary["window"]["label"],
                     summary["window"]["start_date"], summary["window"]["end_date"]])
    writer.writerow([])
    writer.writerow(["Unit code", "Unit name", "Type", "Parent", "Comments", "Positive", "Negative",
                     "Neutral", "Positive %", "Negative %", "Neutral %", "Avg score",
                     "Change in negative % (pts)", "Top topics", "Top keywords"])
    for r in rows:
        if r["suppressed"]:
            writer.writerow([r["code"], r["name"], r["unit_type"], r["parent_code"] or "", r["total"],
                             f"hidden (fewer than {summary['min_group_size']} comments)"])
            continue
        delta = r["delta_negative_share"]
        writer.writerow([
            r["code"], r["name"], r["unit_type"], r["parent_code"] or "", r["total"],
            r["positive"], r["negative"], r["neutral"],
            f"{r['positive_share'] * 100:.1f}", f"{r['negative_share'] * 100:.1f}",
            f"{r['neutral_share'] * 100:.1f}", f"{r['avg_score']:.3f}",
            "" if delta is None else f"{delta * 100:+.1f}",
            "; ".join(TOPIC_LABELS.get(t["topic"], t["topic"]) for t in r["topics"][:3]),
            "; ".join(k for k, _ in r["keywords"][:5]),
        ])
    return out.getvalue()


def _combine_aggregates(aggs, min_n):
    """Combine multiple WeeklyAggregate rows into one summary dict (overall + unit_rows)."""
    aggs = [a for a in aggs if a.total]
    if not aggs:
        return None
    total = sum(a.total for a in aggs)
    counts = {k: sum(getattr(a, k) for a in aggs) for k in ("positive", "negative", "neutral")}
    topics = defaultdict(Counter)
    keywords = Counter()
    for a in aggs:
        for t in a.topics:
            topics[t["topic"]].update({k: t[k] for k in ("total", "positive", "negative", "neutral")})
        keywords.update({term: n for term, n in a.keywords})
    overall = {
        "unit_id": None, "total": total, "suppressed": total < min_n,
        "positive": counts["positive"], "negative": counts["negative"], "neutral": counts["neutral"],
        "positive_share": counts["positive"] / total, "negative_share": counts["negative"] / total,
        "neutral_share": counts["neutral"] / total,
        "avg_score": sum(a.avg_score * a.total for a in aggs) / total,
        "topics": sorted(({"topic": t, **c} for t, c in topics.items()), key=lambda x: (-x["total"], x["topic"])),
        "keywords": keywords.most_common(15),
    }
    if total < min_n:
        overall["suppressed"] = True
        for k in ("positive", "negative", "neutral", "positive_share", "negative_share",
                  "neutral_share", "avg_score", "topics", "keywords"):
            overall[k] = None if k != "total" else (0 if k == "topics" else [])
    return overall


def build_monthly_summary(year, month):
    """Aggregate all processed windows whose start_date falls in (year, month)."""
    min_n = get_setting("min_group_size")
    windows = (FeedbackWindow.query.filter(
        FeedbackWindow.status == "processed",
        db.extract("year", FeedbackWindow.start_date) == year,
        db.extract("month", FeedbackWindow.start_date) == month,
    ).order_by(FeedbackWindow.start_date).all())
    if not windows:
        return None
    window_ids = [w.id for w in windows]
    aggs = WeeklyAggregate.query.filter(WeeklyAggregate.window_id.in_(window_ids)).all()
    overall = _combine_aggregates(aggs, min_n)
    units = {u.id: u for u in Unit.query.all()}
    courses = {c.course_code: c for c in Curriculum.query.all()}

    type_order = {"college": 0, "department": 1, "course": 2, "office": 3}
    unit_rows = []
    seen = {}
    for a in aggs:
        if a.unit_id is None and a.course_code is None:
            continue
        key = (a.unit_id, a.course_code)
        if key in seen:
            # merge duplicate rows across windows
            prev = seen[key]
            prev["total"] += a.total
            prev["positive"] += a.positive
            prev["negative"] += a.negative
            prev["neutral"] += a.neutral
            prev["avg_score"] = (prev["avg_score"] * (prev["total"] - a.total) + a.avg_score * a.total) / prev["total"]
            prev["positive_share"] = prev["positive"] / prev["total"]
            prev["negative_share"] = prev["negative"] / prev["total"]
            prev["neutral_share"] = prev["neutral"] / prev["total"]
            continue
        if a.course_code:
            c = courses.get(a.course_code)
            row = {"unit_id": a.unit_id, "total": a.total, "suppressed": a.total < min_n,
                   "positive": a.positive, "negative": a.negative, "neutral": a.neutral,
                   "positive_share": a.positive_share, "negative_share": a.negative_share,
                   "neutral_share": a.neutral_share, "avg_score": a.avg_score,
                   "code": a.course_code, "name": c.course_title if c else a.course_code,
                   "unit_type": "course", "parent_code": None,
                   "topics": a.topics, "keywords": a.keywords[:10]}
        else:
            u = units[a.unit_id]
            row = {"unit_id": a.unit_id, "total": a.total, "suppressed": a.total < min_n,
                   "positive": a.positive, "negative": a.negative, "neutral": a.neutral,
                   "positive_share": a.positive_share, "negative_share": a.negative_share,
                   "neutral_share": a.neutral_share, "avg_score": a.avg_score,
                   "code": u.code, "name": u.name, "unit_type": u.unit_type,
                   "parent_code": u.parent.code if u.parent else None,
                   "topics": a.topics, "keywords": a.keywords[:10]}
        seen[key] = row
        unit_rows.append(row)
    unit_rows.sort(key=lambda r: (type_order.get(r["unit_type"], 9), r["code"]))

    return {
        "grain": "month", "year": year, "month": month,
        "window_count": len(windows),
        "min_group_size": min_n,
        "analyzer": get_primary_analyzer().name,
        "overall": overall,
        "units": unit_rows,
        "highlights": _highlights(overall, unit_rows),
        "interventions": _interventions(overall),
    }


def _interventions(overall):
    """Return intervention suggestions based on overall sentiment."""
    if not overall or overall["suppressed"]:
        return None
    neg = overall["negative_share"]
    pos = overall["positive_share"]
    score = overall["avg_score"]
    items = []
    if neg >= 0.40:
        items.append({
            "tone": "alert",
            "label": "High negative sentiment",
            "message": f"{neg * 100:.0f}% of comments this month are negative. "
                       "Consider reviewing the top negative topics and scheduling "
                       "a follow-up with the affected units."
        })
    if score < -0.2:
        items.append({
            "tone": "alert",
            "label": "Low average score",
            "message": f"Average sentiment score is {score:+.2f} (below -0.2 threshold). "
                       "Prioritize units with the most negative trends for intervention."
        })
    if pos >= 0.60:
        items.append({
            "tone": "success",
            "label": "Strong positive sentiment",
            "message": f"{pos * 100:.0f}% of comments this month are positive. "
                       "Acknowledge and reinforce practices in the top-performing units."
        })
    if score > 0.2:
        items.append({
            "tone": "success",
            "label": "Healthy average score",
            "message": f"Average sentiment score is {score:+.2f}. Maintain current practices "
                       "and monitor for any downward trends."
        })
    if not items:
        items.append({
            "tone": "info",
            "label": "Mixed sentiment",
            "message": "Sentiment is balanced this month. Continue monitoring weekly trends "
                       "for any emerging concerns."
        })
    return items


def build_semestral_summary(year_level, semester):
    """Aggregate all processed windows in (year_level, semester)."""
    min_n = get_setting("min_group_size")
    windows = (FeedbackWindow.query.filter(
        FeedbackWindow.status == "processed",
    ).all())
    # Filter windows by term using Feedback rows: a window belongs to a term if any
    # of its feedback rows have matching year_level/semester.
    term_window_ids = set()
    from app.models import Feedback
    term_rows = (db.session.query(Feedback.window_id)
                 .filter(Feedback.year_level == year_level, Feedback.semester == semester)
                 .distinct().all())
    for (wid,) in term_rows:
        term_window_ids.add(wid)
    if not term_window_ids:
        return None
    term_windows = [w for w in windows if w.id in term_window_ids]
    term_windows.sort(key=lambda w: w.start_date)
    if not term_windows:
        return None

    aggs = WeeklyAggregate.query.filter(WeeklyAggregate.window_id.in_(list(term_window_ids))).all()
    overall = _combine_aggregates(aggs, min_n)
    units = {u.id: u for u in Unit.query.all()}
    courses = {c.course_code: c for c in Curriculum.query.all()}

    type_order = {"college": 0, "department": 1, "course": 2, "office": 3}
    unit_rows = []
    seen = {}
    for a in aggs:
        if a.unit_id is None and a.course_code is None:
            continue
        key = (a.unit_id, a.course_code)
        if key in seen:
            prev = seen[key]
            prev["total"] += a.total
            prev["positive"] += a.positive
            prev["negative"] += a.negative
            prev["neutral"] += a.neutral
            prev["avg_score"] = (prev["avg_score"] * (prev["total"] - a.total) + a.avg_score * a.total) / prev["total"]
            prev["positive_share"] = prev["positive"] / prev["total"]
            prev["negative_share"] = prev["negative"] / prev["total"]
            prev["neutral_share"] = prev["neutral"] / prev["total"]
            continue
        if a.course_code:
            c = courses.get(a.course_code)
            row = {"unit_id": a.unit_id, "total": a.total, "suppressed": a.total < min_n,
                   "positive": a.positive, "negative": a.negative, "neutral": a.neutral,
                   "positive_share": a.positive_share, "negative_share": a.negative_share,
                   "neutral_share": a.neutral_share, "avg_score": a.avg_score,
                   "code": a.course_code, "name": c.course_title if c else a.course_code,
                   "unit_type": "course", "parent_code": None,
                   "topics": a.topics, "keywords": a.keywords[:10]}
        else:
            u = units[a.unit_id]
            row = {"unit_id": a.unit_id, "total": a.total, "suppressed": a.total < min_n,
                   "positive": a.positive, "negative": a.negative, "neutral": a.neutral,
                   "positive_share": a.positive_share, "negative_share": a.negative_share,
                   "neutral_share": a.neutral_share, "avg_score": a.avg_score,
                   "code": u.code, "name": u.name, "unit_type": u.unit_type,
                   "parent_code": u.parent.code if u.parent else None,
                   "topics": a.topics, "keywords": a.keywords[:10]}
        seen[key] = row
        unit_rows.append(row)
    unit_rows.sort(key=lambda r: (type_order.get(r["unit_type"], 9), r["code"]))

    return {
        "grain": "semester", "year_level": year_level, "semester": semester,
        "window_count": len(term_windows),
        "min_group_size": min_n,
        "analyzer": get_primary_analyzer().name,
        "overall": overall,
        "units": unit_rows,
        "highlights": _highlights(overall, unit_rows),
    }


def generate_semester_report(year_level, semester, user=None):
    """Create or refresh a SemesterReport snapshot for (year_level, semester)."""
    summary = build_semestral_summary(year_level, semester)
    if summary is None:
        return None
    report = (SemesterReport.query.filter_by(year_level=year_level, semester=semester).first()
              or SemesterReport(year_level=year_level, semester=semester))
    report.summary_json = dump_json(summary)
    report.generated_at = now()
    report.generated_by_id = user.id if user else None
    db.session.add(report)
    db.session.flush()
    return report


def semester_report_csv(summary, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["PSU Pulse semestral report",
                     f"Year {summary['year_level']} Semester {summary['semester']}"])
    writer.writerow([])
    writer.writerow(["Unit code", "Unit name", "Type", "Parent", "Comments", "Positive", "Negative",
                     "Neutral", "Positive %", "Negative %", "Neutral %", "Avg score",
                     "Top topics", "Top keywords"])
    for r in rows:
        if r["suppressed"]:
            writer.writerow([r["code"], r["name"], r["unit_type"], r["parent_code"] or "", r["total"],
                             f"hidden (fewer than {summary['min_group_size']} comments)"])
            continue
        writer.writerow([
            r["code"], r["name"], r["unit_type"], r["parent_code"] or "", r["total"],
            r["positive"], r["negative"], r["neutral"],
            f"{r['positive_share'] * 100:.1f}", f"{r['negative_share'] * 100:.1f}",
            f"{r['neutral_share'] * 100:.1f}", f"{r['avg_score']:.3f}",
            "; ".join(TOPIC_LABELS.get(t["topic"], t["topic"]) for t in r["topics"][:3]),
            "; ".join(k for k, _ in r["keywords"][:5]),
        ])
    return out.getvalue()

