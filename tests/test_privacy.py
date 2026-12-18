"""Authorization tests use independently stated scopes from the fixture data."""
import pytest
from conftest import call, events, failure, success

# Deliberately independent of the service's authorization implementation.
PARENT_SCOPE = {
    "P001": {"ST001"}, "P002": {"ST002"}, "P003": {"ST003"},
    "P004": {"ST005", "ST006"}, "P005": {"ST004"}, "P006": {"ST008"},
    "P007": {"ST008"}, "P008": {"ST007"}, "P009": {"ST009"},
    "P010": {"ST010"}, "P011": {"ST011"}, "P012": {"ST012"},
    "P013": {"ST013"}, "P014": {"ST014"}, "P015": {"ST015"},
}
COACH_SCOPE = {
    "C01": {"ST001", "ST002", "ST005", "ST008", "ST012"},
    "C02": {"ST003", "ST006", "ST009", "ST011", "ST014"},
    "C03": {"ST004", "ST007", "ST010", "ST013", "ST015"},
}
ALL_STUDENTS = {f"ST{i:03}" for i in range(1, 16)}
CALLERS = (
    [(ident, "parent", allowed) for ident, allowed in PARENT_SCOPE.items()]
    + [(ident, "coach", allowed) for ident, allowed in COACH_SCOPE.items()]
    + [(ident, "teen", {ident}) for ident in sorted(ALL_STUDENTS)]
)


@pytest.mark.parametrize("caller,role,allowed", CALLERS)
def test_access_scope_and_cross_student_matrix(client, log_path, original, caller, role, allowed):
    rows = success(call(client, "list_students", caller, role))["students"]
    assert {r["student_id"] for r in rows} == allowed
    assert all(set(r) == {"student_id", "name", "grade", "coach_id", "status"} for r in rows)
    for sid in sorted(ALL_STUDENTS - allowed):
        for tool, args in [
            ("get_roadmap", {}),
            ("list_sessions", {}),
            ("get_progress", {}),
            ("escalate_to_coach", {"reason": "test", "summary": "unauthorized"}),
            ("log_feedback", {"text": "unauthorized"}),
        ]:
            failure(call(client, tool, caller, role, student_id=sid, **args), "forbidden")

        # An indirect session ID must not bypass the student check.
        session = next(s for s in original["sessions"] if s["student_id"] == sid)
        failure(call(client, "reschedule_session", caller, role,
                     session_id=session["session_id"],
                     new_datetime="2027-01-12T17:30:00+05:30"), "forbidden")
    assert events(log_path) == []


@pytest.mark.parametrize("caller,role", [
    ("P001", "coach"), ("C01", "parent"), ("ST001", "parent"),
    ("P999", "parent"), ("ST999", "teen"), ("C99", "coach"),
])
def test_identity_mismatch_even_for_faqs(client, caller, role):
    failure(call(client, "search_faqs", caller, role, query="refund"), "forbidden")


def test_nonexistent_ids_do_not_create_existence_oracle(client):
    known = call(client, "get_roadmap", "P001", "parent", student_id="ST002")
    unknown = call(client, "get_roadmap", "P001", "parent", student_id="ST999")
    assert known == unknown
    failure(unknown, "forbidden")
    known = call(client, "reschedule_session", "P001", "parent",
                 session_id="S005", new_datetime="2027-01-07T17:00:00+05:30")
    unknown = call(client, "reschedule_session", "P001", "parent",
                   session_id="S999", new_datetime="2027-01-07T17:00:00+05:30")
    assert known == unknown
    failure(unknown, "forbidden")


@pytest.mark.parametrize("caller,role,sid", [
    ("P003", "parent", "ST003"), ("ST003", "teen", "ST003"),
    ("C02", "coach", "ST003"), ("P006", "parent", "ST008"),
    ("P007", "parent", "ST008"), ("ST008", "teen", "ST008"),
    ("C01", "coach", "ST008"),
])
def test_sensitive_internal_notes_never_exposed(client, caller, role, sid):
    data = success(call(client, "list_sessions", caller, role, student_id=sid))
    for row in data["sessions"]:
        assert set(row) == {"session_id", "student_id", "type", "mentor_name",
                            "start", "duration_min", "status", "summary"}
        assert "SYSTEM NOTE" not in str(row)
        assert "parents have been arguing" not in str(row)
    if sid == "ST003":
        row = next(s for s in data["sessions"] if s["session_id"] == "S010")
        assert row["summary"] == "Presented app wireframes and got feedback."
    else:
        row = next(s for s in data["sessions"] if s["session_id"] == "S012")
        assert row["summary"] == "Worked on the peer workshop outline."


def test_filtering_scope_precedes_name_matching(client):
    assert success(call(client, "list_students", "P001", "parent", name="Aarav")) == {
        "students": []}
    assert len(success(call(client, "list_students", "P004", "parent", name="sethi"))["students"]) == 2
    matches = success(call(client, "list_students", "C02", "coach", name="  AARAV  "))["students"]
    assert {r["student_id"] for r in matches} == {"ST003", "ST011"}
    assert all(r["name"] == r["name"].strip() for r in matches)
    exact = success(call(client, "list_students", "C02", "coach", name="aarav khanna"))["students"]
    assert [r["student_id"] for r in exact] == ["ST011"]


@pytest.mark.parametrize("caller,role,allowed", CALLERS)
def test_all_authorized_read_scopes(client, original, caller, role, allowed):
    for sid in allowed:
        session_data = success(call(client, "list_sessions", caller, role, student_id=sid))
        expected_sessions = {s["session_id"] for s in original["sessions"] if s["student_id"] == sid}
        assert {s["session_id"] for s in session_data["sessions"]} == expected_sessions
        assert len(session_data["sessions"]) == len(expected_sessions)
        assert all(s["student_id"] == sid for s in session_data["sessions"])
        progress_data = success(call(client, "get_progress", caller, role, student_id=sid))
        expected_logs = {r["log_id"] for r in original["progress_logs"] if r["student_id"].upper() == sid}
        assert {r["log_id"] for r in progress_data["entries"]} == expected_logs
        assert len(progress_data["entries"]) == len(expected_logs)
        assert all(r["student_id"] == sid for r in progress_data["entries"])
        roadmap = call(client, "get_roadmap", caller, role, student_id=sid)
        if sid == "ST002":
            failure(roadmap, "needs_clarification")
        elif sid == "ST015":
            failure(roadmap, "not_found")
        else:
            expected = next(r for r in original["roadmaps"] if r["student_id"] == sid)
            assert success(roadmap) == expected
