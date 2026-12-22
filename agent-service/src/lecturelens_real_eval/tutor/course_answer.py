"""Bind each teaching step to current course sources before showing it."""

import json
import re
from bisect import bisect_right
from typing import Literal

from pydantic import ValidationError

from lecturelens_agent.contracts import Contract
from lecturelens_agent.study.errors import StudyError

from .citations import assembled_citation_ids
from .contracts import Timestamp
from .course_context import label
from .flash_provider import unique_object
from .light import LIGHT_ABSTENTION


class Support(Contract):
    quote: str
    ref: str | None = None


class FrameSupport(Contract):
    frame_ms: Timestamp


class Step(Contract):
    text: str
    support: list[Support | FrameSupport]


class CourseAnswer(Contract):
    outcome: Literal["answered", "socratic_prompt", "insufficient_evidence"]
    steps: list[Step]
    missing: list[str] = []


class TextIndex:
    """A cut in the middle of a sentence is not a break in its evidence."""

    def __init__(self, rows):
        self.sections = []
        groups = []
        for e in rows:
            if (
                not groups
                or e["source_type"] != "SUBTITLE"
                or groups[-1][-1]["source_type"] != "SUBTITLE"
                or groups[-1][-1]["end_ms"] != e["start_ms"]
            ):
                groups.append([])
            groups[-1].append(e)
        for group in groups:
            starts = [0]
            for e in group:
                starts.append(starts[-1] + len(e["text"]) + 1)
            self.sections.append((" ".join(e["text"] for e in group), starts, group))

    def locate(self, phrase, ref, by_label):
        # The words address a span. A ref constrains lookup and cannot be
        # silently replaced by a different source, even for a unique quote.
        first = by_label.get(ref)
        if not phrase or (ref is not None and first is None):
            raise StudyError("TUTOR_CITATION_MISMATCH")
        found = {}
        for text, starts, rows in self.sections:
            at = text.find(phrase)
            while at != -1:
                i = bisect_right(starts, at) - 1
                end = at + len(phrase)
                j = bisect_right(starts, end - 1)
                if first is None or rows[i] is first:
                    pieces = [
                        (rows[k]["evidence_id"], text[max(at, starts[k]) : min(end, starts[k + 1] - 1)])
                        for k in range(i, j)
                    ]
                    found[tuple(pieces)] = None
                at = text.find(phrase, at + 1)
        if not found:
            raise StudyError("TUTOR_CITATION_MISMATCH")
        return list(found)

    def resolve(self, support, by_label):
        # Multiple individually ambiguous fragments are one ordered address.
        # Only a unique common cue qualifies. Never choose by rank or proximity.
        matches = {
            i: self.locate(item.quote.strip(), item.ref, by_label)
            for i, item in enumerate(support)
            if isinstance(item, Support)
        }
        joint = [i for i, candidates in matches.items() if len(candidates) > 1]
        resolved = {i: candidates[0] for i, candidates in matches.items() if len(candidates) == 1}
        if not joint:
            return resolved
        if len(joint) == 1 or any(support[i].ref is not None for i in joint):
            raise StudyError("TUTOR_CITATION_MISMATCH")
        phrases = [support[i].quote.strip() for i in joint]
        common = set.intersection(
            *({pieces[0][0] for pieces in matches[i] if len(pieces) == 1} for i in joint)
        )
        found = [
            row["evidence_id"]
            for row in by_label.values()
            if row["evidence_id"] in common and in_order(row["text"], phrases)
        ]
        if len(found) != 1:
            raise StudyError("TUTOR_CITATION_MISMATCH")
        for i, phrase in zip(joint, phrases, strict=True):
            resolved[i] = [(found[0], phrase)]
        return resolved


def in_order(text, phrases):
    cursor = 0
    for phrase in phrases:
        start = text.find(phrase, cursor)
        if start < 0:
            return False
        cursor = start + len(phrase)
    return True


def checked_answer(content, rows, turn):
    try:
        answer = CourseAnswer.model_validate(json.loads(content, object_pairs_hook=unique_object))
    except (TypeError, ValueError, ValidationError, RecursionError):
        raise StudyError("TUTOR_PROTOCOL_FAILURE") from None
    if any(not part.strip() or part not in turn["learner_text"] for part in answer.missing):
        raise StudyError("TUTOR_PROTOCOL_FAILURE")
    if answer.outcome == "insufficient_evidence":
        if answer.steps:
            raise StudyError("TUTOR_ABSTENTION_CONTRACT")
        return {"outcome": answer.outcome, "text": LIGHT_ABSTENTION}, {}, answer.missing
    if not answer.steps:
        raise StudyError("TUTOR_CITATION_MISMATCH")
    by_label = {label(turn["ordinal"], i): row for i, row in enumerate(rows)}
    sources = TextIndex([e for e in rows if e["source_type"] != "FRAME"])
    frames = {e["start_ms"]: e["evidence_id"] for e in rows if e["source_type"] == "FRAME"}
    used_frames = set()
    passages, quotes = [], {}
    for step in answer.steps:
        # No model-generated brackets may become a verified reference merely by
        # matching a source id or coexisting with a legitimate reference.
        if (
            not step.text.strip()
            or not step.support
            or assembled_citation_ids(step.text)
            or re.search(r"\[e\d+[^\]]*\]", step.text)
        ):
            raise StudyError("TUTOR_CITATION_MISMATCH")
        ids = {}
        resolved = sources.resolve(step.support, by_label)
        for i, item in enumerate(step.support):
            if isinstance(item, FrameSupport):
                eid = frames.get(item.frame_ms)
                if eid is None:
                    raise StudyError("TUTOR_CITATION_MISMATCH")
                ids[eid] = None
                quotes[eid] = []
                used_frames.add(item.frame_ms)
                continue
            for eid, phrase in resolved[i]:
                ids[eid] = None
                saved = quotes.setdefault(eid, [])
                if phrase not in saved:
                    saved.append(phrase)
        passages.append(step.text.strip() + " " + "".join(f"[{eid}]" for eid in ids))
    if frames and not used_frames:
        raise StudyError("TUTOR_FRAME_NOT_CITED")
    reply = {"outcome": answer.outcome, "text": "\n\n".join(passages)}
    return reply, quotes, answer.missing
