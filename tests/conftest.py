import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture
def original():
    return {path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in DATA.glob("*.json")}


@pytest.fixture
def log_path(tmp_path):
    return tmp_path / "actions_log.jsonl"


@pytest.fixture
def client(log_path):
    with TestClient(create_app(DATA, log_path)) as client:
        yield client


def call(client, tool, caller_id, role, /, **args):
    response = client.post("/tools/" + tool,
                           json={"caller_id": caller_id, "role": role, "args": args})
    assert response.status_code == 200, response.text
    return response.json()


def success(response):
    assert set(response) == {"ok", "data"}
    assert response["ok"] is True, response
    return response["data"]


def failure(response, code):
    assert set(response) == {"ok", "error"}
    assert response["ok"] is False, response
    assert set(response["error"]) == {"code", "message"}
    assert response["error"]["code"] == code, response
    assert isinstance(response["error"]["message"], str) and response["error"]["message"]
    return response["error"]["message"]


def events(log_path):
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
