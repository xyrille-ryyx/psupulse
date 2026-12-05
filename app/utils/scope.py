"""Role-based data scope: which units a staff member may see."""
from app.models import Curriculum, FacultySubject, Unit


OVERALL = "all"


def can_see_overall(user):
    return user.role in ("admin", "student_affairs")


def visible_unit_ids(user, year_level=None, semester=None):
    """None means unrestricted. Faculty see their courses for the given term;
    heads see their department tree. Term-scoped: only units assigned to the
    user for that term (or NULL = all-terms assignments) are returned."""
    if can_see_overall(user):
        return None
    if user.role in ("faculty", "dept_head"):
        ids = set()
        # Legacy unit-tree assignments (UserUnit → units table).
        for uu in user.user_unit_assignments:
            yl_match = year_level is None or uu.year_level is None or uu.year_level == year_level
            sem_match = semester is None or uu.semester is None or uu.semester == semester
            if yl_match and sem_match:
                ids.update(uu.unit.descendant_ids())
        # Curriculum-based subject assignments (FacultySubject → curriculum table).
        # Map course_code to Unit.id by matching Unit.code == Curriculum.course_code.
        if user.role == "faculty":
            for fs in user.faculty_subject_assignments:
                yl_match = year_level is None or fs.year_level is None or fs.year_level == year_level
                sem_match = semester is None or fs.semester is None or fs.semester == semester
                if yl_match and sem_match:
                    unit = Unit.query.filter_by(code=fs.subject_code).first()
                    if unit:
                        ids.add(unit.id)
        return ids
    return set()


def visible_units(user, year_level=None, semester=None):
    """Visible units in tree order (college, its departments, their courses, ...)."""
    ids = visible_unit_ids(user, year_level=year_level, semester=semester)
    ordered = []

    def walk(unit):
        if ids is None or unit.id in ids:
            ordered.append(unit)
        for child in unit.children:
            walk(child)

    for root in Unit.query.filter(Unit.parent_id.is_(None)).order_by(Unit.code).all():
        walk(root)
    return ordered


def visible_units_by_type(user, unit_type, year_level=None, semester=None):
    """Visible units of a specific type (college/department/course/office) for the given term."""
    ids = visible_unit_ids(user, year_level=year_level, semester=semester)
    query = Unit.query.filter(Unit.unit_type == unit_type)
    if ids is not None:
        query = query.filter(Unit.id.in_(ids or [-1]))
    return query.order_by(Unit.code).all()


def unit_breadcrumb(unit):
    """Return the ancestor chain from root college down to the given unit."""
    chain = []
    node = unit
    while node is not None:
        chain.append(node)
        node = node.parent
    return list(reversed(chain))


def can_see_unit(user, unit_id, year_level=None, semester=None):
    """unit_id None = university-wide view."""
    if unit_id is None:
        return can_see_overall(user)
    ids = visible_unit_ids(user, year_level=year_level, semester=semester)
    return ids is None or unit_id in ids
