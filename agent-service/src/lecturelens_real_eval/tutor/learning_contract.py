"""Explicit consent and versioned actions for the learner's personal course plan."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from lecturelens_agent.contracts import Contract, Identifier

Version = Annotated[int, Field(ge=1)]
# A reflection is a learner-authored note, with the same storage limit as Study notes.
Reflection = Annotated[str, Field(max_length=2000)]
Rating = Literal["Again", "Hard", "Good", "Easy"]
LISTS = {"LIST", "LIST_HELP"}
READS = LISTS | {"GET", "FIND"}
ENROLL = {"REMEMBER", "REMEMBER_SECTION"}


class PlanInput(Contract):
    action: Literal[
        "LIST", "LIST_HELP", "GET", "FIND", "REMEMBER", "REMEMBER_SECTION", "REVIEW", "CORRECT", "FORGET"
    ]
    topic_id: Identifier | None = None
    expected_version: Version | None = None
    request_key: Identifier | None = None
    attempt_id: Identifier | None = None
    turn_id: Identifier | None = None
    rating: Rating | None = None
    reflection: Reflection | None = None
    after: Annotated[int, Field(ge=0, le=2**31 - 1)] = 0
    section_id: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None

    @model_validator(mode="after")
    def inputs(self):
        write = self.action not in READS
        enrollment = self.action in ENROLL
        existing = self.action in {"GET", "REVIEW", "CORRECT", "FORGET"}
        review = enrollment or self.action in {"REVIEW", "CORRECT"}
        if (
            (self.request_key is not None) != write
            or (self.topic_id is not None) != existing
            or (self.expected_version is not None) != (existing and write)
            or (self.rating is not None) != review
            or (self.reflection is not None and not review)
            or (self.after and (write or self.action == "FIND"))
            or sum(bool(v) for v in (self.turn_id, self.attempt_id))
            != int(enrollment or self.action == "FIND")
            or (self.section_id and not self.turn_id)
            or (self.action != "FIND" and bool(self.section_id) != (self.action == "REMEMBER_SECTION"))
        ):
            raise ValueError("Invalid learning plan action")
        return self


class GuidedInput(Contract):
    topic_id: Identifier
    expected_version: Version
    focus: Literal["reflection", "comparison", "related", "adaptive"] | None = None
    previous_turn_id: Identifier | None = None

    @model_validator(mode="after")
    def pinned_memory(self):
        if self.previous_turn_id and self.focus != "adaptive":
            raise ValueError("Previous coaching requires explicit consent")
        return self

    def identity(self):
        # Pre-existing coaching turns have no focus field in their journal.
        return self.model_dump(exclude_none=True)


class AgendaRequest(Contract):
    """One signed library page. Only the gateway can choose the versions."""

    owner_id: Annotated[int, Field(ge=1)]
    courses: dict[Identifier, Annotated[int, Field(ge=0)]] = Field(min_length=1)
