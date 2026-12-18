"""Strict request validation and the model-facing argument schemas."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Role = Literal["teen", "parent", "coach"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ToolRequest(StrictModel):
    caller_id: NonBlank
    role: Role
    args: dict


class ListStudents(StrictModel):
    name: NonBlank | None = Field(default=None, description="Optional case-insensitive partial student name.")


class StudentArgs(StrictModel):
    student_id: NonBlank = Field(description="Student ID from list_students, never a guessed name.")


class ListSessions(StudentArgs):
    status: Literal["upcoming", "past"] | None = Field(default=None, description="Omit to include all recorded statuses.")


class GetProgress(StudentArgs):
    to: NonBlank | None = Field(default=None, description="Inclusive end date, YYYY-MM-DD.")

    # The wire name is "from", which is a Python keyword.
    from_date: NonBlank | None = Field(default=None, alias="from", description="Inclusive start date, YYYY-MM-DD.")


class SearchFAQs(StrictModel):
    query: NonBlank = Field(description="A specific programme FAQ question or topic.")


class RescheduleSession(StrictModel):
    session_id: NonBlank = Field(description="Session ID from list_sessions.")
    new_datetime: NonBlank = Field(description="ISO date and time, optionally with UTC offset; without offset, use programme timezone.")


class EscalateToCoach(StudentArgs):
    reason: NonBlank = Field(description="Concise reason, for example mentor_change.")
    summary: NonBlank = Field(description="Factual summary of the user’s request.")


class LogFeedback(StudentArgs):
    text: NonBlank = Field(description="The user’s feedback or complaint.")
