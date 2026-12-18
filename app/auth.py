"""Resolve authenticated identities and restrict every tool to their student scope."""
from dataclasses import dataclass

from .errors import ToolError
from .store import Store, canonical_id


@dataclass(frozen=True)
class Caller:
    id: str
    role: str
    student_ids: frozenset[str]

    def require_student(self, student_id: str) -> str:
        student_id = canonical_id(student_id)
        # Whether an out-of-scope ID exists is deliberately not disclosed.
        if student_id not in self.student_ids:
            raise ToolError("forbidden", "You cannot access the requested student.")
        return student_id


def authenticate(store: Store, caller_id: str, role: str) -> Caller:
    # Identity is supplied by the authenticated app, never by tool arguments.
    # Both sides of each relationship must agree before giving access.
    if role == "teen" and caller_id in store.students:
        allowed = {caller_id}
    elif role == "parent" and caller_id in store.parents:
        allowed = {
            sid for sid in store.parents[caller_id]["student_ids"]
            if sid in store.students and caller_id in store.students[sid]["parent_ids"]
        }
    elif role == "coach" and caller_id in store.coaches:
        allowed = {
            sid for sid in store.coaches[caller_id]["student_ids"]
            if sid in store.students and store.students[sid]["coach_id"] == caller_id
        }
    else:
        raise ToolError("forbidden", "Caller identity is not valid for this role.")
    return Caller(caller_id, role, frozenset(allowed))
