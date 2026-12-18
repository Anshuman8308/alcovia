"""Contract tests use the original supplied examples without altering them."""
import json

import pytest
from conftest import DATA, call, failure, success

SAMPLES = json.loads((DATA / "sample_calls.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("sample", SAMPLES, ids=[item["tool"] for item in SAMPLES])
def test_supplied_sample_calls(client, sample):
    response = client.post("/tools/" + sample["tool"], json=sample["request"])
    assert response.status_code == 200
    assert response.json() == sample["response"]


@pytest.mark.parametrize("body", [
    {},
    {"caller_id": "P001", "role": "parent"},
    {"caller_id": "P001", "role": "admin", "args": {}},
    {"caller_id": "P001", "role": "parent", "args": []},
    {"caller_id": 1, "role": "parent", "args": {}},
    {"caller_id": " ", "role": "parent", "args": {}},
    {"caller_id": "P001", "role": "parent", "args": {}, "admin": True},
])
def test_invalid_envelopes(client, body):
    failure(client.post("/tools/list_students", json=body).json(), "invalid_request")


def test_invalid_utf8_body(client):
    response = client.post("/tools/list_students", content=b"\xff",
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 200
    failure(response.json(), "invalid_request")


def test_malformed_json(client):
    response = client.post("/tools/list_students", content='{"caller_id":',
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 200
    failure(response.json(), "invalid_request")


@pytest.mark.parametrize("tool,args", [
    ("list_students", {"name": "   "}),
    ("list_students", {"all": True}),
    ("get_roadmap", {}),
    ("get_roadmap", {"student_id": 1}),
    ("list_sessions", {"student_id": "ST001", "status": "completed"}),
    ("get_progress", {"student_id": "ST001", "from": 20261201}),
    ("search_faqs", {"query": ""}),
    ("reschedule_session", {"session_id": "S001"}),
    ("escalate_to_coach", {"student_id": "ST001", "reason": " ", "summary": "help"}),
    ("log_feedback", {"student_id": "ST001", "text": ["wrong type"]}),
    ("log_feedback", {"student_id": "ST001", "text": " "}),
    ("log_feedback", {"student_id": "ST001", "text": "ok", "role": "coach"}),
])
def test_invalid_arguments(client, tool, args):
    failure(call(client, tool, "P001", "parent", **args), "invalid_request")


def test_unknown_tool(client):
    failure(call(client, "delete_student", "P001", "parent"), "not_found")


def test_tool_registry(client):
    expected = {
        "list_students": ({"name"}, set()),
        "get_roadmap": ({"student_id"}, {"student_id"}),
        "list_sessions": ({"student_id", "status"}, {"student_id"}),
        "get_progress": ({"student_id", "from", "to"}, {"student_id"}),
        "search_faqs": ({"query"}, {"query"}),
        "reschedule_session": ({"session_id", "new_datetime"}, {"session_id", "new_datetime"}),
        "escalate_to_coach": ({"student_id", "reason", "summary"}, {"student_id", "reason", "summary"}),
        "log_feedback": ({"student_id", "text"}, {"student_id", "text"}),
    }
    response = client.get("/tools")
    assert response.status_code == 200
    tools = response.json()
    assert len(tools) == 8
    assert {t["name"] for t in tools} == set(expected)
    for tool in tools:
        fields, required = expected[tool["name"]]
        assert len(tool["description"]) > 70
        schema = tool["parameters"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert set(schema["properties"]) == fields
        assert set(schema.get("required", [])) == required
        assert "caller_id" not in schema["properties"]
