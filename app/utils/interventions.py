"""Topic-to-intervention suggestion mapping.

Each topic maps severity (low/medium/high) to a suggested intervention action.
Staff can adopt or edit the suggestion when resolving an alert.
"""

from app.ml.topics import TOPIC_LABELS


TOPIC_INTERVENTIONS = {
    "safety": {
        "high": "Escalate to Campus Security Office and OSAS for immediate safety inspection and corrective action.",
        "medium": "Refer to Campus Security Office for safety review and monitoring.",
        "low": "Remind students to report safety concerns through official OSAS channels.",
    },
    "workload": {
        "high": "Department head to meet instructor and review course load, deadline distribution, and assessment load.",
        "medium": "Coordinate with instructor to spread deadlines and requirements more evenly across the term.",
        "low": "Instructor to communicate assignment schedule clearly at the start of each week.",
    },
    "facilities": {
        "high": "Endorse to Campus Maintenance Office for urgent repair of reported facilities issues.",
        "medium": "Submit work order to Campus Maintenance Office for facility maintenance.",
        "low": "Facility custodian to conduct routine inspection of reported areas.",
    },
    "instruction": {
        "high": "Department head to conduct classroom observation and provide coaching support to the instructor.",
        "medium": "Department head to discuss teaching approach and pacing with the instructor.",
        "low": "Instructor to review lesson pacing and clarify module expectations with students.",
    },
    "technology": {
        "high": "Endorse to IT Office for urgent connectivity, LMS, or system support.",
        "medium": "Submit ticket to IT Office for technology or connectivity assistance.",
        "low": "IT Office to monitor system performance and share alternate access options with students.",
    },
    "enrollment_registrar": {
        "high": "Refer to Registrar's Office and Cashier's Office for urgent enrollment or document concerns.",
        "medium": "Coordinate with Registrar's Office to resolve enrollment or document processing issues.",
        "low": "Guide students to the Registrar's Office help desk for document inquiries.",
    },
    "student_services": {
        "high": "Endorse to OSAS / Guidance Office for student welfare and assistance intervention.",
        "medium": "Coordinate with OSAS / Guidance Office for student support services.",
        "low": "Inform students of available OSAS services and how to request assistance.",
    },
    "general": {
        "high": "Department head to review aggregate feedback and initiate corrective action plan.",
        "medium": "Program chair to discuss recurring concerns with faculty team.",
        "low": "Instructor to acknowledge feedback and communicate next steps to students.",
    },
}


def get_suggestion(topic, severity):
    """Return the suggested intervention for a topic/severity pair, or None."""
    topic_map = TOPIC_INTERVENTIONS.get(topic)
    if not topic_map:
        return None
    return topic_map.get(severity) or topic_map.get("medium")


# Keyword-specific intervention rules.
# Each entry maps a topic to a list of (keyword_keywords_list, suggestion_text) pairs.
# A suggestion matches if ANY of its keywords appear (case-insensitive substring)
# in the aggregated negative-comment keyword terms.
_KEYWORD_RULES = [
    ("facilities", ("aircon", "fan", "heat", "room"),
     "Request Campus Maintenance to inspect classroom cooling/ventilation."),
    ("facilities", ("cr", "comfort room", "restroom", "water"),
     "Endorse to Campus Maintenance for restroom repair and sanitation."),
    ("technology", ("wifi", "internet", "lms", "portal"),
     "Submit ticket to IT Office for network/LMS connectivity issues."),
    ("technology", ("computer", "lab", "projector"),
     "Request IT Office to inspect laboratory equipment and presentation tools."),
    ("instruction", ("quiz", "exam", "topics discussed"),
     "Department head to review assessment alignment with course content with the instructor."),
    ("instruction", ("late", "professor", "teacher"),
     "Coordinate with instructor on punctuality and class schedule adherence."),
    ("workload", ("deadline", "requirements", "project"),
     "Department head to review deadline distribution and assessment load with the instructor."),
    ("safety", ("gate", "light", "night", "dark"),
     "Refer to Campus Security Office for lighting and night safety inspection."),
    ("safety", ("back gate", "cr", "unsafe"),
     "Escalate to Campus Security Office and OSAS for immediate safety inspection."),
    ("enrollment_registrar", ("grades", "document", "registrar", "portal"),
     "Refer to Registrar's Office for grade/document release concerns."),
    ("student_services", ("guidance", "office", "counseling"),
     "Coordinate with OSAS/Guidance Office for student support."),
]


def _keywords_match(keyword_pairs, keywords):
    """Return True if any keyword in ``keywords`` is a substring of any term in ``keyword_pairs``."""
    terms = [t.lower() for t, _ in keyword_pairs]
    for kw in keywords:
        kw_l = kw.lower()
        for term in terms:
            if kw_l in term:
                return True
    return False


def get_keyword_suggestion(topic, keyword_pairs, severity):
    """Return a keyword-specific intervention based on topic and negative-comment keywords.

    ``keyword_pairs`` is a list of (term, count) tuples aggregated from negative comments.
    Returns None if no keyword rule matches; caller should fall back to get_suggestion().
    """
    if not topic or not keyword_pairs:
        return None
    for rule_topic, keywords, suggestion in _KEYWORD_RULES:
        if rule_topic != topic:
            continue
        if _keywords_match(keyword_pairs, keywords):
            return suggestion
    return None
