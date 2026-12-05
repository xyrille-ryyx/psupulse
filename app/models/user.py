from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models.base import now
from app.models.unit import UserUnit


class User(UserMixin, db.Model):
    __tablename__ = "users"

    ROLES = {
        "student": "Student",
        "faculty": "Faculty",
        "dept_head": "Department Head",
        "student_affairs": "Student Affairs / Guidance",
        "admin": "System Administrator",
    }
    STAFF_ROLES = ("faculty", "dept_head", "student_affairs", "admin")

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120))
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True)
    active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=now, nullable=False)
    last_login = db.Column(db.DateTime)
    track = db.Column(db.String(10), nullable=True)  # 'WMT' or 'DA'
    year_level = db.Column(db.Integer, nullable=True)
    semester = db.Column(db.Integer, nullable=True)

    user_unit_assignments = db.relationship(
        "UserUnit", back_populates="user", cascade="all, delete-orphan",
        order_by="UserUnit.year_level, UserUnit.semester, UserUnit.unit_id"
    )

    @property
    def units(self):
        """All units assigned to this user across all terms (distinct, read-only)."""
        return sorted({a.unit for a in self.user_unit_assignments}, key=lambda u: u.code)

    def units_for_term(self, year_level=None, semester=None):
        """Units assigned to this user for a specific term.
        None year_level/semester matches NULL (all-terms) assignments.
        """
        result = []
        for a in self.user_unit_assignments:
            yl_match = year_level is None or a.year_level is None or a.year_level == year_level
            sem_match = semester is None or a.semester is None or a.semester == semester
            if yl_match and sem_match:
                result.append(a.unit)
        return sorted(result, key=lambda u: u.code)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_active(self):
        return self.active

    @property
    def role_label(self):
        return self.ROLES.get(self.role, self.role)

    @property
    def is_staff(self):
        return self.role in self.STAFF_ROLES

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"
