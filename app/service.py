"""Business rules for the assistant's read and action tools."""
import re
from datetime import date, datetime, timedelta

from .auth import Caller
from .errors import ToolError
from .faq import search, latest_faqs
from .store import Store, canonical_id, data_date
from . import schemas


def clean_name(name: str) -> str:
    return " ".join(name.split())


def select(row: dict, *keys: str) -> dict:
    return {key: row[key] for key in keys}


def request_date(value: str | None) -> date | None:
    if value is None:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ToolError("invalid_request", "Use ISO dates (YYYY-MM-DD).")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ToolError("invalid_request", "Provide a valid calendar date.") from exc


def request_datetime(store: Store, value: str) -> datetime:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?", value):
        raise ToolError("invalid_request", "Use an ISO datetime including date and time; add a UTC offset if applicable.")
    try:
        return store.local_datetime(value)
    except (ValueError, OverflowError) as exc:
        raise ToolError("invalid_request", "Provide a valid date, time and UTC offset.") from exc


def session_view(store: Store, row: dict) -> dict:
    result = select(row, "session_id", "student_id", "type", "mentor_name",
                    "start", "duration_min", "status")
    result["start"] = store.local_datetime(row["start"]).isoformat()
    result["summary"] = row.get("summary_for_family") or None
    return result


def list_students(store: Store, caller: Caller, args: schemas.ListStudents) -> dict:
    query = clean_name(args.name).casefold() if args.name else None
    students = []
    for sid in sorted(caller.student_ids):
        row = store.students[sid]
        name = clean_name(row["name"])
        if query and query not in name.casefold():
            continue
        result = select(row, "student_id", "name", "grade", "coach_id", "status")
        result["name"] = name
        students.append(result)
    # This is a list/search tool: multiple scoped matches are a valid result.
    return {"students": students}


def get_roadmap(store: Store, caller: Caller, args: schemas.StudentArgs) -> dict:
    sid = caller.require_student(args.student_id)
    roadmap = store.roadmaps.get(sid)
    if roadmap is None:
        raise ToolError("not_found", "No roadmap has been recorded for this student.")
    # A newer note explicitly contradicting a named, completed milestone must
    # not be silently resolved by guessing. Do not infer from generic notes.
    updated = data_date(roadmap["updated_at"])
    for goal in roadmap["goals"]:
        for milestone in goal["milestones"]:
            if milestone["status"] != "done":
                continue
            title = milestone["title"]
            pattern = re.compile(r"[\x27\x22]" + re.escape(title)
                                 + r"[\x27\x22]\s+is\s+still\s+pending\b", re.I)
            if any(canonical_id(log["student_id"]) == sid and data_date(log["date"]) > updated
                   and pattern.search(log["text"]) for log in store.progress):
                raise ToolError("needs_clarification",
                                f"The roadmap marks '{title}' done, but a newer progress entry says it is pending. Ask the coach to confirm.")
    return {
        "student_id": sid,
        "updated_at": roadmap["updated_at"],
        "goals": [
            {**select(g, "goal_id", "title"), "milestones": [
                select(m, "milestone_id", "title", "status", "due_date")
                for m in g["milestones"]
            ]} for g in roadmap["goals"]
        ],
    }


def list_sessions(store: Store, caller: Caller, args: schemas.ListSessions) -> dict:
    sid = caller.require_student(args.student_id)
    sessions = []
    for row in store.sessions.values():
        if row["student_id"] != sid:
            continue
        start = store.local_datetime(row["start"])
        if args.status == "upcoming" and not (start > store.now and row["status"] == "scheduled"):
            continue
        if args.status == "past" and start > store.now:
            continue
        sessions.append(session_view(store, row))
    sessions.sort(key=lambda s: (store.local_datetime(s["start"]), s["session_id"]))
    return {"sessions": sessions}


def get_progress(store: Store, caller: Caller, args: schemas.GetProgress) -> dict:
    sid = caller.require_student(args.student_id)
    start, end = request_date(args.from_date), request_date(args.to)
    if start and end and start > end:
        raise ToolError("invalid_request", "'from' cannot be after 'to'.")
    entries = []
    for row in store.progress:
        if canonical_id(row["student_id"]) != sid:
            continue
        day = data_date(row["date"])
        if (start and day < start) or (end and day > end):
            continue
        result = select(row, "log_id", "student_id", "date", "text")
        result.update(student_id=sid, date=day.isoformat())
        entries.append(result)
    entries.sort(key=lambda entry: (entry["date"], entry["log_id"]))
    return {"entries": entries}


def search_faqs(store: Store, caller: Caller, args: schemas.SearchFAQs) -> dict:
    return search(store.faqs, caller.role, args.query)


def overlaps(start: datetime, end: datetime, other_start: datetime, other_end: datetime) -> bool:
    return start < other_end and other_start < end


def winter_break(day: date) -> bool:
    return (day.month == 12 and day.day >= 30) or (day.month == 1 and day.day <= 3)


def rescheduling_policy(store: Store) -> tuple[int, int]:
    # The current FAQ is the policy source. Fail closed if wording changes.
    faq = next((f for f in latest_faqs(store.faqs)
                if f["question"] == "How do I reschedule a session?" and f["audience"] == "all"), None)
    notice = re.search(r"at least (\d+) hours", faq["answer"]) if faq else None
    limit = re.search(r"up to (\d+) sessions a month", faq["answer"]) if faq else None
    if notice is None or limit is None:
        raise ToolError("needs_clarification", "The rescheduling policy is unavailable; ask the coach.")
    return int(notice.group(1)), int(limit.group(1))


def reschedule_session(store: Store, caller: Caller, args: schemas.RescheduleSession) -> dict:
    session = store.sessions.get(canonical_id(args.session_id))
    if session is None or session["student_id"] not in caller.student_ids:
        raise ToolError("forbidden", "You cannot access the requested session.")
    sid = caller.require_student(session["student_id"])
    old = store.local_datetime(session["start"])
    if store.students[sid]["status"] != "active":
        raise ToolError("forbidden", "Only active students can reschedule sessions.")
    if session["status"] != "scheduled" or old <= store.now:
        raise ToolError("invalid_request", "Only future scheduled sessions can be rescheduled.")
    target = request_datetime(store, args.new_datetime)
    if target <= store.now:
        raise ToolError("invalid_request", "The new session time must be in the future.")
    if target == old:
        raise ToolError("invalid_request", "The new time is the same as the current session time.")

    notice_hours, max_moves = rescheduling_policy(store)
    notice = timedelta(hours=notice_hours)
    if old - store.now < notice or target - store.now < notice:
        raise ToolError("invalid_request", f"Rescheduling requires at least {notice_hours} hours' notice.")
    try:
        end = target + timedelta(minutes=session["duration_min"])
    except OverflowError as exc:
        raise ToolError("invalid_request", "The session end time is outside the supported datetime range.") from exc
    # The winter-break FAQ prohibits sessions on these local calendar dates.
    if winter_break(target.date()) or winter_break((end - timedelta(microseconds=1)).date()):
        raise ToolError("invalid_request", "Sessions cannot be moved into the winter break (30 December–3 January).")
    count = sum(event["tool"] == "reschedule_session"
                and event["result"]["session"]["student_id"] == sid
                and store.local_datetime(event["timestamp"]).strftime("%Y-%m") == store.now.strftime("%Y-%m")
                for event in store.actions)
    if count >= max_moves:
        raise ToolError("invalid_request", f"This student has reached the monthly limit of {max_moves} reschedules.")
    for other in store.sessions.values():
        if other["session_id"] == session["session_id"] or other["status"] != "scheduled":
            continue
        if other["student_id"] != sid and other["mentor_id"] != session["mentor_id"]:
            continue
        other_start = store.local_datetime(other["start"])
        other_end = other_start + timedelta(minutes=other["duration_min"])
        if overlaps(target, end, other_start, other_end):
            # Do not identify another family or expose the other session's time.
            raise ToolError("invalid_request", "The requested slot is unavailable for the student or mentor.")
    result = {"session": session_view(store, {**session, "start": target.isoformat()})}
    store.commit("reschedule_session", caller.id, caller.role,
                 args.model_dump(by_alias=True), result)
    return result


def escalate_to_coach(store: Store, caller: Caller, args: schemas.EscalateToCoach) -> dict:
    sid = caller.require_student(args.student_id)
    coach_id = store.students[sid]["coach_id"]
    if coach_id not in store.coaches or sid not in store.coaches[coach_id]["student_ids"]:
        raise ToolError("needs_clarification", "No confirmed assigned coach; ask programme support.")
    count = sum(event["tool"] == "escalate_to_coach" for event in store.actions)
    result = {"task": {"task_id": f"T-{count + 1:04}", "student_id": sid,
                       "coach_id": coach_id, "reason": args.reason}}
    store.commit("escalate_to_coach", caller.id, caller.role,
                 args.model_dump(by_alias=True), result)
    return result


def log_feedback(store: Store, caller: Caller, args: schemas.LogFeedback) -> dict:
    sid = caller.require_student(args.student_id)
    count = sum(event["tool"] == "log_feedback" for event in store.actions)
    result = {"feedback": {"feedback_id": f"FB-{count + 1:04}", "student_id": sid}}
    store.commit("log_feedback", caller.id, caller.role,
                 args.model_dump(by_alias=True), result)
    return result
