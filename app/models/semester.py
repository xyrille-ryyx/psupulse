from app.extensions import db
from app.models.base import dump_json, load_json, now, LongText


class SemesterAggregate(db.Model):
    """Sentiment summary for one unit/course across an entire (year_level, semester) term.

    Computed by re-aggregating raw Feedback + SentimentResult rows for all windows
    in that term — not by averaging weekly averages — so comment volume is weighted
    correctly.
    """

    __tablename__ = "semester_aggregates"
    __table_args__ = (
        db.UniqueConstraint(
            "year_level", "semester", "unit_id", "course_code",
            name="uq_semester_agg_term_unit_course",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    year_level = db.Column(db.Integer, nullable=False, index=True)
    semester = db.Column(db.Integer, nullable=False, index=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id", ondelete="CASCADE"), index=True)
    course_code = db.Column(
        db.String(30),
        db.ForeignKey("curriculum.course_code", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    total = db.Column(db.Integer, default=0, nullable=False)
    positive = db.Column(db.Integer, default=0, nullable=False)
    negative = db.Column(db.Integer, default=0, nullable=False)
    neutral = db.Column(db.Integer, default=0, nullable=False)
    avg_score = db.Column(db.Float, default=0.0, nullable=False)
    positive_share = db.Column(db.Float, default=0.0, nullable=False)
    negative_share = db.Column(db.Float, default=0.0, nullable=False)
    neutral_share = db.Column(db.Float, default=0.0, nullable=False)
    topics_json = db.Column(db.Text)
    keywords_json = db.Column(db.Text)
    computed_at = db.Column(db.DateTime, default=now, nullable=False)

    unit = db.relationship("Unit")
    course = db.relationship("Curriculum")

    @property
    def topics(self):
        return load_json(self.topics_json, [])

    @property
    def keywords(self):
        return load_json(self.keywords_json, [])


class SemesterReport(db.Model):
    """Frozen snapshot of an entire term's sentiment report."""

    __tablename__ = "semester_reports"

    id = db.Column(db.Integer, primary_key=True)
    year_level = db.Column(db.Integer, nullable=False, index=True)
    semester = db.Column(db.Integer, nullable=False, index=True)
    generated_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    generated_at = db.Column(db.DateTime, default=now, nullable=False)
    summary_json = db.Column(LongText, nullable=False)

    generated_by = db.relationship("User")

    __table_args__ = (
        db.UniqueConstraint("year_level", "semester", name="uq_semester_report_term"),
    )

    @property
    def summary(self):
        return load_json(self.summary_json, {})
