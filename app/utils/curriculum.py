"""Shared curriculum helpers — single source of truth for course data.

Every component that lists, selects, filters, groups or displays a course must
read from the `curriculum` table through these helpers. No hardcoded course
lists anywhere else.
"""
from app.models import Curriculum

# WMT electives that DA students do NOT see (DA electives replace them).
_WMT_ELECTIVES = frozenset(f"URD_ELEC{i}_IT" for i in range(1, 5))


def get_courses(year=None, sem=None, track=None, eligible_only=True):
    """Return curriculum courses, optionally filtered by year/semester/track.

    Args:
        year: year_level (1-4) or None for any
        sem: semester (1-2) or None for any
        track: 'WMT', 'DA', or None for any
        eligible_only: only return feedback_eligible courses

    Returns list of Curriculum objects ordered by course_code.
    """
    query = Curriculum.query
    if track:
        query = query.filter_by(track=track)
    if year is not None:
        query = query.filter_by(year_level=year)
    if sem is not None:
        query = query.filter_by(semester=sem)
    if eligible_only:
        query = query.filter_by(feedback_eligible=True)
    return query.order_by(Curriculum.course_code).all()


def get_visible_tracks(user_track):
    """Return (tracks, exclude_wmt_electives) for a student's track.

    - WMT student: sees WMT courses only
    - DA student: sees WMT + DA courses, minus WMT electives URD_ELEC1_IT..4
    - unknown/None: sees nothing
    """
    if user_track == "WMT":
        return ["WMT"], False
    if user_track == "DA":
        return ["WMT", "DA"], True
    return [], False


def get_courses_for_student(user_track, year, sem, eligible_only=True):
    """Courses a student may see/feedback for, applying track rules.

    Track rules enforced server-side; never trust the browser for track.
    """
    tracks, exclude = get_visible_tracks(user_track)
    if not tracks:
        return []
    query = Curriculum.query.filter(
        Curriculum.track.in_(tracks),
        Curriculum.year_level == year,
        Curriculum.semester == sem,
    )
    if eligible_only:
        query = query.filter_by(feedback_eligible=True)
    if exclude:
        query = query.filter(~Curriculum.course_code.in_(_WMT_ELECTIVES))
    return query.order_by(Curriculum.course_code).all()


def course_title(course_code):
    """Return the curriculum title for a course_code, or None if unknown."""
    row = Curriculum.query.filter_by(course_code=course_code).first()
    return row.course_title if row else None


def course_label(course_code):
    """Return 'CODE — Title' for display, or 'CODE — Uncategorized' if unknown."""
    title = course_title(course_code)
    if title:
        return f"{course_code} — {title}"
    return f"{course_code} — Uncategorized"
