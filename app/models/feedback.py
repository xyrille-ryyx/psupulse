from app.extensions import db


class Feedback(db.Model):
    """An anonymous comment. Deliberately stores no user id, name, or exact timestamp."""

    __tablename__ = "feedback"

    id = db.Column(db.Integer, primary_key=True)
    window_id = db.Column(
        db.Integer, db.ForeignKey("feedback_windows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    unit_id = db.Column(
        db.Integer, db.ForeignKey("units.id", ondelete="CASCADE"), nullable=True, index=True
    )
    course_id = db.Column(
        db.Integer, db.ForeignKey("units.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Course feedback: curriculum course_code + term (unit_id is NULL for courses).
    course_code = db.Column(db.String(30), db.ForeignKey("curriculum.course_code", ondelete="SET NULL"), nullable=True)
    subject_id = db.Column(db.String(30), db.ForeignKey("curriculum.course_code", ondelete="SET NULL"), nullable=True, index=True)
    year_level = db.Column(db.Integer, nullable=True)
    semester = db.Column(db.Integer, nullable=True)
    # Office feedback only: what the student did there (e.g. "Paying tuition"), PII-filtered.
    transaction_type = db.Column(db.String(100))
    text = db.Column(db.Text, nullable=False)  # already passed through the PII filter
    pii_redacted = db.Column(db.Boolean, default=False, nullable=False)
    submitted_on = db.Column(db.Date, nullable=False)  # date only, to limit re-identification
    # Demo-data marker: True for synthetic/comment generated for testing, False for real submissions.
    is_synthetic = db.Column(db.Boolean, default=False, nullable=False)

    unit = db.relationship("Unit", foreign_keys=[unit_id])
    sentiment = db.relationship(
        "SentimentResult", backref="feedback", uselist=False, cascade="all, delete-orphan"
    )


class SubmissionToken(db.Model):
    """One-way HMAC of (user, window, unit). Blocks duplicate submissions without
    linking any comment back to its author."""

    __tablename__ = "submission_tokens"

    id = db.Column(db.Integer, primary_key=True)
    window_id = db.Column(
        db.Integer, db.ForeignKey("feedback_windows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    created_on = db.Column(db.Date, nullable=False)
