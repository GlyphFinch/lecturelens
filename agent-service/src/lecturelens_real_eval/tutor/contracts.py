from typing import Annotated, Literal

from pydantic import Field, model_validator

from lecturelens_agent.contracts import Contract, Identifier
from lecturelens_agent.study.contracts import StudyScope

from .learning_contract import GuidedInput, PlanInput

# Storage/UI sanity bounds, not teaching budgets. flash_provider.output_limit is the
# real generation bound; a provider-truncated reply fails rather than publishes.
ANSWER_MAX_CHARS = 12000
EVALUATION_MAX_CHARS = 4000
# Non-streaming generation needs more than the old 20-second E3 trial
# window. Shutdown still joins briefly; an in-flight call becomes UNKNOWN_MODEL_OUTCOME.
TURN_DEADLINE_SECONDS = 90
# Setup, action, result. Also enforced at the Java decoder boundary (TutorFrames).
MAX_FRAMES = 3
Timestamp = Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
# The history filter can hold an entire learner question.
QUESTION_MAX_CHARS = 2000


class HistoryQuery(Contract):
    query: Annotated[str, Field(max_length=QUESTION_MAX_CHARS, pattern=r"^[^\x00]*$")] = ""
    before: Identifier | None = None


class FrameRegion(Contract):
    """Integer pixel edges on the authorized still, right and bottom exclusive."""

    width: Annotated[int, Field(strict=True, gt=0)]
    height: Annotated[int, Field(strict=True, gt=0)]
    left: Annotated[int, Field(strict=True, ge=0)]
    top: Annotated[int, Field(strict=True, ge=0)]
    right: Annotated[int, Field(strict=True, gt=0)]
    bottom: Annotated[int, Field(strict=True, gt=0)]

    @model_validator(mode="after")
    def within_image(self):
        if not (self.left < self.right <= self.width and self.top < self.bottom <= self.height):
            raise ValueError("Region must be inside the image")
        return self


class FrameCrop(Contract):
    region: FrameRegion
    frame_ids: Annotated[
        list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]], Field(min_length=1, max_length=MAX_FRAMES)
    ]


class Command(StudyScope):
    operation: Literal["CREATE", "LIST", "GET", "TURN", "CANCEL", "PLAN", "HISTORY", "LOCATE"]
    history: HistoryQuery | None = None
    plan: PlanInput | None = None
    guided: GuidedInput | None = None
    session_id: Identifier | None = None
    prior_turn_id: Identifier | None = None
    client_turn_id: Identifier | None = None
    request_key: Identifier | None = None
    text: Annotated[str, Field(min_length=1, max_length=QUESTION_MAX_CHARS)] | None = None
    socratic: Annotated[bool, Field(strict=True)] = False

    anchor_ms: Timestamp | None = None
    frame_ms: Annotated[list[Timestamp], Field(max_length=MAX_FRAMES)] = []
    find_frames: Annotated[bool, Field(strict=True)] = False
    frames_only: Annotated[bool, Field(strict=True)] = False
    frame_crop: FrameCrop | None = None
    investigate: Annotated[bool, Field(strict=True)] = False
    passage_only: Annotated[bool, Field(strict=True)] = False

    @property
    def visual(self):
        if self.frame_ms or self.find_frames:
            # Absence and false have the same identity as existing visual turns.
            visual = {"frame_ms": self.frame_ms, "find_frames": self.find_frames}
            if self.frames_only:
                visual["frames_only"] = True
            if self.frame_crop:
                visual["frame_crop"] = self.frame_crop.model_dump()
            return visual
        return None

    @model_validator(mode="after")
    def required(self):
        if self.investigate and (
            self.operation != "TURN"
            or self.guided
            or self.frames_only
            or self.passage_only
            or self.anchor_ms is not None
        ):
            raise ValueError("Investigation requires an ordinary question and its own explicit image scope")
        if self.prior_turn_id is not None and self.operation != "CREATE":
            raise ValueError("Only a new session can continue a prior question")
        if (self.history is not None) != (self.operation == "HISTORY"):
            raise ValueError("History operation and payload must match")
        if (self.plan is not None) != (self.operation == "PLAN"):
            raise ValueError("Plan operation and payload must match")
        if self.guided and (
            self.operation != "TURN"
            or self.anchor_ms is not None
            or self.visual
            or self.passage_only
            or self.socratic
        ):
            raise ValueError("Guidance uses only its own authorized scope")
        if self.frames_only and (self.operation != "TURN" or not self.visual):
            raise ValueError("Images required for an image-only question")
        if self.frame_crop and (
            not self.frames_only
            or self.find_frames
            or len(set(self.frame_crop.frame_ids)) != len(self.frame_ms)
            or len(self.frame_crop.frame_ids) != len(self.frame_ms)
        ):
            raise ValueError("A region requires the exact previewed images without other context")
        if self.operation == "LOCATE" and (
            not self.find_frames
            or not (self.text or "").strip()
            or self.socratic
            or any(x is not None for x in (self.request_key, self.session_id, self.client_turn_id))
        ):
            raise ValueError("Screen search is independent of conversations and model calls")
        if self.visual and (
            self.operation not in {"TURN", "LOCATE"} or self.passage_only or self.anchor_ms is not None
        ):
            raise ValueError("Visual turns require their own explicit scope")
        if len(set(self.frame_ms)) != len(self.frame_ms):
            raise ValueError("Duplicate frame position")
        if self.passage_only and self.anchor_ms is None:
            raise ValueError("A passage needs an explicit playback position")
        if self.anchor_ms is not None and self.operation != "TURN":
            raise ValueError("Only learner turns can carry a playback position")
        if self.operation == "CREATE" and not self.request_key:
            raise ValueError("Request key required")
        if self.operation in {"GET", "TURN", "CANCEL"} and not self.session_id:
            raise ValueError("Session required")
        if self.operation in {"TURN", "CANCEL"} and not self.client_turn_id:
            raise ValueError("Client turn id required")
        if self.operation == "TURN" and not (self.text or "").strip():
            raise ValueError("Learner text required")
        return self


class Search(Contract):
    query: Annotated[str, Field(min_length=1, max_length=500)]


class Finish(Contract):
    outcome: Literal["answered", "socratic_prompt", "insufficient_evidence"]
    text: Annotated[str, Field(min_length=1, max_length=ANSWER_MAX_CHARS)]
    # Citable ids are already bounded by this turn's selected search observations.
    evidence_ids: list[Identifier]
    evaluation: Annotated[str, Field(max_length=EVALUATION_MAX_CHARS)] = ""


class FinishInput(Contract):
    """Model-facing schema; citation metadata belongs to the controller."""

    outcome: Literal["answered", "socratic_prompt", "insufficient_evidence"]
    text: Annotated[str, Field(min_length=1, max_length=ANSWER_MAX_CHARS)]
    evaluation: Annotated[str, Field(max_length=EVALUATION_MAX_CHARS)] = ""


class FinishProposal(FinishInput):
    """Defer size validation so an oversized proposal fails as a format error, not a protocol error."""

    text: Annotated[str, Field(min_length=1)]
    evaluation: str = ""


def validate_proposal(name, arguments):
    if name == "finish_tutor_turn":
        # Legacy providers may send any declaration. It has no validation or authority role.
        if isinstance(arguments, dict):
            arguments = {k: v for k, v in arguments.items() if k != "evidence_ids"}
        return FinishProposal.model_validate(arguments)
    return TOOLS[name].model_validate(arguments)


TOOLS = {"search_tutor_evidence": Search, "finish_tutor_turn": FinishInput}

ABSTENTION = "I don't know from this course. Try asking about a topic covered in this lecture."
