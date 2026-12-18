"""Actions are checked through the HTTP API and the real JSONL journal."""
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from conftest import DATA, call, events, failure, success


def move(client, new, session_id="S001", caller="P001", role="parent"):
    return call(client, "reschedule_session", caller, role, session_id=session_id, new_datetime=new)


def sessions(client, caller="P001", role="parent", student="ST001"):
    return success(call(client, "list_sessions", caller, role,
                        student_id=student))["sessions"]


@pytest.mark.parametrize("target", [
    "2026-12-20T18:00:00+05:30",  # past
    "2026-12-21T10:00:00+05:30",  # frozen now
    "2026-12-21T21:59:59+05:30",  # below notice threshold
    "2026-12-22T12:30:00Z",  # same instant as original
    "2026-12-30T17:00:00+05:30",  # winter closure
    "2027-01-03T23:00:00+05:30",  # winter closure includes Jan 3
    "2026-12-29T23:30:00+05:30",  # extends into winter closure
    "2026-12-26T16:30:00+05:30",  # mentor conflict (other student)
    "2027-01-05T17:45:00+05:30",  # student conflict (different mentor)
    "2026-02-30T17:00:00+05:30",  # invalid date
    "2026-12-28",  # no time
    "next Thursday",
    "2026-12-28T17:00:00+25:00",
    "2026-12-28T17:00:00+05:60",
    "9999-12-31T23:55:00+05:30",  # duration would overflow
])
def test_rejected_reschedule_leaves_state_and_log_unchanged(client, log_path, target):
    before = sessions(client)
    failure(move(client, target), "invalid_request")
    assert events(log_path) == []
    assert sessions(client) == before


@pytest.mark.parametrize("sid,caller,role", [
    ("S006", "P002", "parent"),  # stale status but past
    ("S007", "P008", "parent"),  # UTC: starts in 90 minutes
    ("S009", "P005", "parent"),  # cancelled
    ("S013", "ST001", "teen"),  # completed
])
def test_non_reschedulable_sessions(client, log_path, sid, caller, role):
    failure(move(client, "2027-01-08T18:00:00+05:30", sid, caller, role), "invalid_request")
    assert events(log_path) == []


def test_same_student_different_mentor_conflict(client, log_path):
    failure(move(client, "2026-12-24T17:30:00+05:30", "S003", "P004"), "invalid_request")
    assert events(log_path) == []


def test_boundary_notice_and_adjacent_mentor_slots(client, log_path):
    first = success(move(client, "2026-12-21T22:00:00+05:30"))["session"]
    assert first["start"] == "2026-12-21T22:00:00+05:30"
    second = success(move(client, "2026-12-26T16:45:00+05:30"))["session"]
    assert second["start"] == "2026-12-26T16:45:00+05:30"
    assert len(events(log_path)) == 2


def test_future_utc_input_persistence_and_reset(client, log_path):
    before = sessions(client)
    new = success(move(client, "2026-12-28T12:00:00Z"))["session"]
    assert new["start"] == "2026-12-28T17:30:00+05:30"
    for caller, role in [("ST001", "teen"), ("P001", "parent"), ("C01", "coach")]:
        assert new in sessions(client, caller, role)
    log = events(log_path)
    assert len(log) == 1 and log[0]["tool"] == "reschedule_session"
    assert log[0]["caller_id"] == "P001" and log[0]["role"] == "parent"
    assert log[0]["timestamp"] == "2026-12-21T10:00:00+05:30"
    assert log[0]["result"]["session"] == new
    success(client.post("/reset").json())
    assert events(log_path) == []
    assert sessions(client) == before


def test_latest_policy_three_moves_shared_across_roles(client, log_path):
    for n, (caller, role) in enumerate([("P001", "parent"), ("ST001", "teen"), ("C01", "coach")]):
        success(move(client, f"2026-12-22T{19+n}:00:00+05:30", caller=caller, role=role))
    before = sessions(client)
    failure(move(client, "2026-12-23T20:00:00+05:30"), "invalid_request")
    assert len(events(log_path)) == 3
    assert sessions(client) == before
    # The cap belongs to the student, not their family/coach.
    success(move(client, "2026-12-26T19:00:00+05:30", "S002", "C01", "coach"))
    success(client.post("/reset").json())
    success(move(client, "2026-12-22T19:00:00+05:30"))
    assert len(events(log_path)) == 1


def test_escalation_and_feedback_unique_ids_full_journal(client, log_path):
    first = success(call(client, "escalate_to_coach", "P004", "parent",
                         student_id="ST006", reason="mentor_change",
                         summary="Football clashes with the session."))
    second = success(call(client, "escalate_to_coach", "ST006", "teen",
                          student_id="ST006", reason="support", summary="Need guidance."))
    assert first["task"]["coach_id"] == second["task"]["coach_id"] == "C02"
    assert first["task"]["task_id"] != second["task"]["task_id"]
    feedback = success(call(client, "log_feedback", "P004", "parent",
                            student_id="ST005", text="Workshop was too fast.\nPlease help."))
    other = success(call(client, "log_feedback", "ST005", "teen",
                         student_id="ST005", text="More time for exercises."))
    assert feedback["feedback"]["feedback_id"] != other["feedback"]["feedback_id"]
    log = events(log_path)
    assert len(log) == 4
    assert log[0]["args"]["summary"] == "Football clashes with the session."
    assert log[2]["args"]["text"] == "Workshop was too fast.\nPlease help."
    assert all(e["timestamp"] == "2026-12-21T10:00:00+05:30" for e in log)
    failure(call(client, "log_feedback", "P004", "parent",
                 student_id="ST001", text="not allowed"), "forbidden")
    assert events(log_path) == log
    success(client.post("/reset").json())
    assert events(log_path) == []


def test_paused_student_can_request_human_help(client, log_path):
    success(call(client, "escalate_to_coach", "P013", "parent", student_id="ST013",
                 reason="resume_programme", summary="Request guidance on resuming."))
    assert len(events(log_path)) == 1


def test_journal_replays_after_restart(client, log_path):
    first = success(move(client, "2027-01-04T18:00:00+05:30"))["session"]
    first_task = success(call(client, "escalate_to_coach", "P001", "parent",
                              student_id="ST001", reason="support", summary="Help."))["task"]
    with TestClient(create_app(DATA, log_path)) as restarted:
        assert first in sessions(restarted)
        next_task = success(call(restarted, "escalate_to_coach", "P001", "parent",
                                 student_id="ST001", reason="support", summary="Follow-up."))["task"]
        assert first_task["task_id"] != next_task["task_id"]
        success(restarted.post("/reset").json())
    with TestClient(create_app(DATA, log_path)) as restarted:
        assert next(s for s in sessions(restarted) if s["session_id"] == "S001")["start"] == "2026-12-22T18:00:00+05:30"
    assert events(log_path) == []


def test_concurrent_moves_cannot_double_book_mentor(log_path):
    app = create_app(DATA, log_path)
    def attempt(pair):
        session_id, caller = pair
        with TestClient(app) as c:
            return move(c, "2026-12-28T19:00:00+05:30", session_id, caller)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [("S001", "P001"), ("S002", "P004")]))
    assert sum(r["ok"] for r in results) == 1
    failure(next(r for r in results if not r["ok"]), "invalid_request")
    assert len(events(log_path)) == 1


def test_failed_log_append_does_not_apply_action(client, log_path):
    # Replace the empty journal with a directory to induce a real I/O failure.
    log_path.unlink()
    log_path.mkdir()
    before = sessions(client)
    failure(move(client, "2026-12-22T19:30:00+05:30"), "invalid_request")
    assert sessions(client) == before
    assert list(log_path.iterdir()) == []


@pytest.mark.parametrize("legacy", [True, False], ids=["existing-journal", "new-journal"])
def test_unicode_feedback_survives_restart(client, log_path, legacy):
    import json

    text = "First\u2028second\u0085third\u2029fourth\r\nअच्छा लगा 🙂"
    result = success(call(client, "log_feedback", "ST001", "teen", student_id="ST001", text=text))
    record = json.loads(log_path.read_text(encoding="utf-8"))
    assert record["args"]["text"] == text
    if legacy:
        # Older installations wrote these separators literally inside JSON strings.
        log_path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    with TestClient(create_app(DATA, log_path)) as restarted:
        next_result = success(call(restarted, "log_feedback", "ST001", "teen",
                                   student_id="ST001", text="Follow-up"))
        assert next_result["feedback"]["feedback_id"] != result["feedback"]["feedback_id"]
        lines = log_path.read_bytes().split(b"\n")
        assert len(lines) == 3 and json.loads(lines[0])["args"]["text"] == text
        success(restarted.post("/reset").json())
        assert log_path.read_bytes() == b""
