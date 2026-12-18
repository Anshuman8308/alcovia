"""Small, deterministic FAQ retrieval for the supplied closed knowledge base.

Match specific question intents, not arbitrary similarities to answer text.
Synonyms are retrieval vocabulary only; answers always come from the fixtures.
"""
import re
from functools import lru_cache

from .errors import ToolError
from .store import data_date


def words(text: str) -> tuple[str, ...]:
    text = text.casefold().replace("’", "'")
    text = re.sub(r"\bnet[ -]?banking\b", "net banking", text)
    text = re.sub(r"\bon hold\b", "pause", text)
    text = re.sub(r"\bin touch with\b", "contact", text)
    text = re.sub(r"\b(?:doesn.t|didn.t|don.t|not) (?:turn|show) up\b", "miss", text)
    text = re.sub(r"[-']", " ", text)
    synonyms = {
        "ages": "age", "admissions": "admission", "cards": "card",
        "appointment": "session", "appointments": "session", "lesson": "session",
        "meetings": "session", "meeting": "session", "lessons": "session",
        "mentoring": "mentor", "installation": "install", "exams": "exam",
        "dec": "december", "jan": "january", "30th": "30", "3rd": "3",
        "1st": "1", "milestones": "milestone", "goals": "goal",
        "rescheduled": "reschedule", "rescheduling": "reschedule",
        "refunds": "refund", "discounts": "discount", "sessions": "session",
        "mentors": "mentor", "coaches": "coach", "program": "programme",
        "programs": "programme", "programmes": "programme",
        "reports": "report", "workshops": "workshop", "students": "student",
        "parents": "parent", "missed": "miss", "missing": "miss",
        "paused": "pause", "pausing": "pause", "certificates": "certificate",
        "applications": "application", "payments": "payment", "methods": "method",
        "hours": "hour", "minutes": "minute", "timings": "timing",
        "tracked": "track", "tracking": "track", "changes": "change",
        "changing": "change", "universities": "university",
        "escalations": "escalation", "siblings": "sibling",
        "downloaded": "download", "installing": "install",
        "holidays": "holiday", "protected": "protect",
        "installments": "installment", "instalments": "instalment",
        "accepted": "accept", "accepts": "accept", "modes": "mode",
        "paid": "pay", "paying": "pay", "renewals": "renewal",
        "rebooked": "rebook", "reschedules": "reschedule", "moved": "move",
        "misses": "miss", "skipped": "skip", "updates": "update",
        "held": "hold", "charges": "charge", "saturdays": "saturday",
        "working": "work", "children": "child", "fees": "fee",
    }
    return tuple(synonyms.get(word, word) for word in re.findall(r"[a-z0-9]+", text))


# Each phrase is a required set of words (order does not matter).
# Keys are questions, not IDs or generated responses.
INTENTS = {
    "What is the Alcovia programme?": (
        "programme overview", "programme description", "alcovia overview",
        "age programme", "programme age", "who is programme for", "what does alcovia do",
        "programme duration", "how long programme", "year programme",
        "age group", "age student", "eligible age", "age teen", "age join", "old join",
    ),
    "How do I reschedule a session?": (
        "reschedule", "rebook session", "move session", "move appointment", "switch session", "move meeting",
        "change session time", "change session timing", "change session date", "change session", "session reschedule",
        "postpone session", "shift session", "session notice",
        "reschedule limit", "reschedule mentor", "reschedule appointment",
    ),
    "What is the refund policy?": (
        "refund", "refund policy", "money back", "reimbursement", "refund eligibility",
    ),
    "How long is a mentor session?": (
        "long session", "session duration", "session length", "session minute", "session last",
        "mentor duration", "coach check in duration", "long check in",
        "how much time session", "length mentorship", "long mentorship",
    ),
    "What happens if a student misses a session?": (
        "miss session", "skip session", "absent session", "no show",
        "miss appointment", "miss mentor", "unable attend session",
    ),
    "How do I contact my coach?": (
        "contact coach", "reach coach", "message coach", "talk coach", "connect coach",
        "coach reply", "coach respond", "coach response time", "coach tab", "coach contact",
    ),
    "How often do parents get a progress report?": (
        "progress report", "parent report", "monthly report", "report frequency",
        "often report", "when report", "report schedule",
    ),
    "Where can I download the app?": (
        "download app", "install app", "app link", "get app", "install link", "download link",
    ),
    "When are workshops held?": (
        "when workshop", "workshop schedule", "workshop timing", "workshop date",
        "workshop time", "workshop saturday", "often workshop", "workshop held",
        "workshop frequency", "workshop calendar", "workshop duration", "long workshop", "workshop length",
    ),
    "Can I change my mentor?": (
        "change mentor", "switch mentor", "swap mentor", "different mentor", "replace mentor",
        "new mentor", "mentor reassignment",
    ),
    "Can the programme be paused?": (
        "pause programme", "pause membership", "pause exam", "pause travel", "programme break",
        "suspend programme", "take break programme", "exam break",
    ),
    "What is a roadmap?": (
        "roadmap", "personal plan", "goal milestone", "road map",
    ),
    "How is progress tracked?": (
        "track progress", "monitor progress", "measure progress", "progress recorded",
        "log progress", "update milestone", "assess progress",
    ),
    "What payment methods are accepted?": (
        "payment method", "pay fee", "how pay", "payment option", "upi", "net banking",
        "pay card", "instalment", "installment", "quarterly payment", "accepted payment",
        "payment modes", "pay online", "payment card", "payment instalment",
        "payment installment", "payment plan", "pay quarterly", "card accept", "credit card", "debit card",
    ),
    "Is there a sibling discount?": (
        "sibling discount", "sibling fee", "second child", "two child discount",
        "family discount", "sibling",
    ),
    "Is there a winter break?": (
        "winter break", "winter holiday", "christmas break", "holiday session",
        "new year break", "december break", "winter vacation", "winter closure",
        "holiday break", "new year day session", "30 december 3 january", "1 january session",
    ),
    "How is student data protected?": (
        "privacy", "student data", "data protect", "data security", "student information",
        "who access data", "who see data", "data visible", "child data", "child information",
    ),
    "What retention discount can a coach offer?": (
        "retention discount", "renewal discount", "coach offer discount",
        "coach discount", "discount approval", "retain discount",
    ),
    "What is the escalation SLA?": (
        "escalation sla", "escalation", "sla", "escalation response", "escalation respond",
        "resolve escalation", "acknowledge escalation",
    ),
    "What are the support hours on WhatsApp?": (
        "support hour", "whatsapp support", "support timing", "support time",
        "support availability", "whatsapp hour", "support open",
    ),
    "Do students get a certificate?": (
        "certificate", "completion certificate", "portfolio",
    ),
    "Does Alcovia help with university applications?": (
        "university application", "college application", "admission help",
        "apply university", "application assistance", "college admission",
        "university admission", "application support",
    ),
}


def latest_faqs(faqs: list[dict]) -> list[dict]:
    """Newer records supersede older versions of the same question."""
    newest = {}
    for faq in faqs:
        key = words(faq["question"]), faq["audience"]
        previous = newest.get(key)
        if previous is None or data_date(faq["updated_at"]) > data_date(previous["updated_at"]):
            newest[key] = faq
        elif (data_date(faq["updated_at"]) == data_date(previous["updated_at"])
              and faq["answer"] != previous["answer"]):
            raise ToolError("needs_clarification", "FAQ versions conflict; please check with the programme team.")
    return list(newest.values())


def public_faq(faq: dict) -> dict:
    return {k: faq[k] for k in ("faq_id", "question", "answer", "updated_at")}


@lru_cache(maxsize=256)
def intent_terms(alias: str) -> frozenset[str]:
    # Cache only static vocabulary, never user queries.
    return frozenset(words(alias))


def relevant(question: str, terms: set[str]) -> bool:
    """Disambiguate shared vocabulary before ranking, even if a topic is hidden."""
    if "contact my coach" in question:
        return not terms.intersection({"escalation", "sla"})
    if "change my mentor" in question:
        return not ("session" in terms and terms.intersection({"date", "time", "timing", "reschedule"}))
    if "long is a mentor session" in question:
        return not terms.intersection({"winter", "break", "holiday", "pause", "reschedule"})
    if "programme be paused" in question:
        return "session" not in terms
    if "payment methods" in question:
        return not terms.intersection({"tuition", "scholarship", "sponsor", "funding"})
    if "a roadmap" in question:
        return not terms.intersection({"my", "left", "remaining", "pending", "overdue", "completed", "next"})
    if "Alcovia programme" in question:
        return not terms.intersection({"pause", "break", "fee", "cost", "price", "address", "location"})
    return True


def search(faqs: list[dict], role: str, query: str) -> dict:
    # Filter privacy before retrieval, ranking or exposing result information.
    visible = [f for f in faqs if f["audience"] == "all"
               or (f["audience"] == "internal" and role == "coach")]
    query_words = words(query)
    query_set = set(query_words)
    if not query_set:
        raise ToolError("invalid_request", "Provide a meaningful FAQ query.")
    matches = []
    for faq in latest_faqs(visible):
        question_words = words(faq["question"])
        if query_words == question_words:
            return {"results": [public_faq(faq)]}
        if not relevant(faq["question"], query_set):
            continue
        aliases = INTENTS.get(faq["question"], ())
        score = max((len(intent_terms(alias)) for alias in aliases
                     if intent_terms(alias) <= query_set), default=0)
        # Generic names are useful as standalone topics, never as a fallback
        # for questions about unspecified attributes such as prices or addresses.
        if "Alcovia programme" in faq["question"]:
            overview = " ".join(query_words) in {
                "what is alcovia", "about alcovia", "tell me about alcovia",
                "what is alcovia programme", "alcovia", "alcovia programme",
            }
            score = 0.5 if score or overview else 0
        if "programme be paused" in faq["question"] and query_set == {"pause"}:
            score = 1
        if score:
            matches.append((score, faq))
    if not matches:
        raise ToolError("not_found", "No relevant FAQ answers this query. Try a more specific question.")
    if any(score >= 1 for score, _ in matches):
        matches = [(score, faq) for score, faq in matches if score >= 1]
    matches.sort(key=lambda pair: (-pair[0], -data_date(pair[1]["updated_at"]).toordinal(),
                                   pair[1]["faq_id"]))
    return {"results": [public_faq(faq) for _, faq in matches]}
