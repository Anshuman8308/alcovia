"""Read-only fixtures, normalized runtime state and an append-only action journal."""
import json
import os
from datetime import date, datetime
from pathlib import Path
from threading import RLock
from zoneinfo import ZoneInfo

from .errors import ToolError

ROOT = Path(__file__).resolve().parents[1]


def canonical_id(value: str) -> str:
    return value.strip().upper()


def data_date(value: str) -> date:
    """Source dates can be ISO or Indian day/month/year."""
    if "/" in value:
        return datetime.strptime(value, "%d/%m/%Y").date()
    return date.fromisoformat(value)


def index_unique(rows: list[dict], key: str) -> dict:
    """Collapse identical duplicate rows, reject conflicting IDs."""
    result = {}
    for row in rows:
        ident = canonical_id(row[key])
        if ident in result and result[ident] != row:
            raise ValueError(f"Conflicting fixture records for {key}: {ident}")
        result[ident] = row
    return result


class Store:
    def __init__(self, data_dir: Path, log_path: Path):
        self.data_dir = data_dir
        self.log_path = log_path
        self.lock = RLock()
        self._load_data()
        self.actions = []
        # The journal is the source for successfully committed actions on restart.
        if self.log_path.exists():
            # Only LF ends a JSONL record. Unicode separators inside user
            # text are valid data, including in journals written before this fix.
            with self.log_path.open(encoding="utf-8", newline="\n") as journal:
                for line in journal:
                    if line.strip():
                        event = json.loads(line)
                        self._apply(event)
                        self.actions.append(event)
        else:
            self.log_path.touch()

    def _read(self, name: str):
        return json.loads((self.data_dir / (name + ".json")).read_text(encoding="utf-8"))

    def _load_data(self):
        meta = self._read("meta")
        self.timezone = ZoneInfo(meta["timezone"])
        self.now = datetime.fromisoformat(meta["now"]).astimezone(self.timezone)
        self.students = index_unique(self._read("students"), "student_id")
        self.parents = index_unique(self._read("parents"), "parent_id")
        self.coaches = index_unique(self._read("coaches"), "coach_id")
        self.roadmaps = index_unique(self._read("roadmaps"), "student_id")
        self.sessions = index_unique(self._read("sessions"), "session_id")
        self.progress = list(index_unique(self._read("progress_logs"), "log_id").values())
        self.faqs = list(index_unique(self._read("faqs"), "faq_id").values())

    def local_datetime(self, value: str) -> datetime:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=self.timezone)
        return parsed.astimezone(self.timezone)

    def _apply(self, event: dict):
        if event["tool"] == "reschedule_session":
            session = event["result"]["session"]
            self.sessions[session["session_id"]]["start"] = session["start"]

    def commit(self, tool: str, caller_id: str, role: str, args: dict, result: dict):
        event = {
            "tool": tool,
            "timestamp": self.now.isoformat(),
            "caller_id": caller_id,
            "role": role,
            "args": args,
            "result": result,
        }
        # Serialize first, then append before changing in-memory state.
        # One server process serializes writes/reset with self.lock.
        line = json.dumps(event, ensure_ascii=True) + "\n"
        try:
            with self.log_path.open("ab") as handle:
                original_size = handle.tell()
                try:
                    handle.write(line.encode("utf-8"))
                    handle.flush()
                    os.fsync(handle.fileno())
                except OSError:
                    # Best-effort rollback of a partial append. Disk failures
                    # still require operator attention if rollback itself fails.
                    handle.seek(original_size)
                    handle.truncate()
                    raise
        except OSError as exc:
            raise ToolError("invalid_request", "Action could not be recorded; retry later.") from exc
        self._apply(event)
        self.actions.append(event)

    def reset(self):
        self.log_path.write_text("", encoding="utf-8")
        self._load_data()
        self.actions = []
