"""Alerting Module views: flagged concerns and their follow-up ("action taken and tracked")."""
from collections import Counter

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.extensions import db
from app.models import Alert, Feedback, SentimentResult
from app.utils.decorators import MANAGERS, STAFF, roles_required
from app.utils.interventions import get_keyword_suggestion
from app.utils.scope import can_see_unit, visible_unit_ids

bp = Blueprint("alerts", __name__, url_prefix="/alerts")


@bp.route("/")
@roles_required(*STAFF)
def index():
    status = request.args.get("status", "active")
    query = Alert.query
    allowed = visible_unit_ids(current_user)
    if allowed is not None:
        query = query.filter(Alert.unit_id.in_(allowed or [-1]))
    if status == "active":
        query = query.filter(Alert.status != "resolved")
    elif status in Alert.STATUSES:
        query = query.filter(Alert.status == status)
    alerts = query.order_by(Alert.created_at.desc(), Alert.id.desc()).all()

    # Enrich each alert with keyword-driven intervention and negative comment preview.
    for alert in alerts:
        alert.keyword_suggestion = None
        alert.negative_comments_preview = []
        if not alert.topic:
            continue
        rows = (db.session.query(Feedback.text, SentimentResult)
                .join(SentimentResult, SentimentResult.feedback_id == Feedback.id)
                .filter(Feedback.window_id == alert.window_id,
                        SentimentResult.label == 'negative',
                        SentimentResult.topic == alert.topic))
        if alert.unit_id:
            rows = rows.filter(Feedback.unit_id == alert.unit_id)
        else:
            rows = rows.filter(Feedback.subject_id.isnot(None))
        keyword_counter = Counter()
        preview_comments = []
        for fb_text, sr in rows.all():
            for term in (sr.keywords or []):
                keyword_counter[term] += 1
            if len(preview_comments) < 3:
                preview_comments.append(fb_text)
        keyword_pairs = sorted(keyword_counter.items(), key=lambda x: (-x[1], x[0]))
        if keyword_pairs:
            alert.keyword_suggestion = get_keyword_suggestion(alert.topic, keyword_pairs, alert.severity)
        alert.negative_comments_preview = preview_comments
        alert.negative_comment_themes = keyword_pairs

    return render_template("alerts/index.html", alerts=alerts, status=status,
                           can_manage=current_user.role in MANAGERS)


@bp.route("/<int:alert_id>", methods=["POST"])
@roles_required(*MANAGERS)
def update(alert_id):
    alert = db.get_or_404(Alert, alert_id)
    if not can_see_unit(current_user, alert.unit_id):
        abort(403)
    status = request.form.get("status")
    if status not in Alert.STATUSES:
        abort(400)
    notes = (request.form.get("action_notes") or "").strip()
    if status == "resolved" and not notes:
        flash("Please describe the action taken before resolving the alert.", "error")
        return redirect(url_for("alerts.index"))
    alert.status = status
    alert.action_notes = notes or alert.action_notes
    alert.public_note = bool(request.form.get("public_note")) and status == "resolved"
    alert.handled_by_id = current_user.id
    db.session.commit()
    flash("Alert updated.", "success")
    return redirect(url_for("alerts.index", status=request.form.get("return_status", "active")))
