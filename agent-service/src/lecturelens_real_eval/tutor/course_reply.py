"""Lesson text and structured screen observations. Only verified addresses become citations."""

import json
import re

from pydantic import Field, field_validator

from lecturelens_agent.contracts import Contract
from lecturelens_agent.study.errors import StudyError

from .citations import assembled_citation_ids
from .contracts import ANSWER_MAX_CHARS
from .course_layout import contradicts_fill
from .course_passages import addresses
from .flash_provider import unique_object
from .light import LIGHT_ABSTENTION, Reply
from .numerals import answer_blocks, conflicting_result, conversions

PROTOCOL = "passages-v13"
_GROUPED_TEXT = ("passages-v11", "passages-v12", PROTOCOL)
SCREEN_ANSWER = "screen-json-v3"
SCREEN_CHECK = "screen-check-json-v3"
_SCREEN_CHECKS = ("screen-check-json-v1", "screen-check-json-v2", SCREEN_CHECK)
_SCREEN_ANSWERS = ("screen-json-v1", "screen-json-v2", SCREEN_ANSWER)
SCREEN_FORMATS = (*_SCREEN_ANSWERS, *_SCREEN_CHECKS)
INQUIRY_ANSWER = "inquiry-json-v3"
INQUIRY_CHECK = "inquiry-check-json-v3"
_INQUIRY_ANSWERS = ("inquiry-json-v1", "inquiry-json-v2", INQUIRY_ANSWER)
_INQUIRY_CHECKS = ("inquiry-check-json-v1", "inquiry-check-json-v2", INQUIRY_CHECK)
INQUIRY_FORMATS = (*_INQUIRY_ANSWERS, *_INQUIRY_CHECKS)
_CURRENT_JSON = (SCREEN_ANSWER, SCREEN_CHECK, *_INQUIRY_ANSWERS[1:], *_INQUIRY_CHECKS[1:])
_JSON_FORMATS = (*SCREEN_FORMATS, *INQUIRY_FORMATS)
SCREEN_PROTOCOL = "screen-speech-v1"
PREVIOUS = "passages-v1"
CHECK_PROTOCOL = "self-check-v3"
_CHECKS = ("self-check-v1", "self-check-v2", CHECK_PROTOCOL, *_SCREEN_CHECKS, *_INQUIRY_CHECKS)
_ANNOTATED = (
    "passages-v9",
    "passages-v10",
    *_GROUPED_TEXT,
    SCREEN_PROTOCOL,
    *_SCREEN_ANSWERS,
    *_INQUIRY_ANSWERS,
)
_CROSS_REFERENCES = ("passages-v8", *_ANNOTATED)
_CURRENT_CUES = ("passages-v7", *_CROSS_REFERENCES)
DIALOGUE_PROTOCOLS = ("passages-v5", "passages-v6", *_CURRENT_CUES, *_CHECKS)
POINT_PROTOCOLS = ("passages-v4", *DIALOGUE_PROTOCOLS)
TEXT_PROTOCOLS = (PREVIOUS, "passages-v2", "passages-v3", *POINT_PROTOCOLS)


class LessonReply(Reply):
    text: str = Field(min_length=1)

    @field_validator("text")
    @classmethod
    def teaching_text_fits(cls, text):
        # checked_text constructs these addresses only from validated source
        # headers. A linked cue costs 66 storage characters but no prose. Keep
        # all references intact, including repeated use in another point.
        if len(re.sub(r"\[[a-f0-9]{64}\]", "", text)) > ANSWER_MAX_CHARS:
            raise ValueError("Answer exceeds the display limit")
        return text


# A screen observation may have a spoken explanation attached to a clause.
# Only consume a complete speech group before punctuation on that same line.
# Never infer a frame address, or interpret markup in code as a citation.
_SPOKEN = re.compile(
    r"(?<=[^\s（])[ \t]*(?P<paren>（)?\[\[(?P<refs>e[0-9]+(?:[ \t]+e[0-9]+)*)\]\](?(paren)）)(?=[。！？；，,.!?;])"
)


# In ordinary text a trailing address can precede the sentence stop. Only
# accept a separate complete speech group at the end of a line with prose.
_BEFORE_STOP = re.compile(r"(?<=\S)[ \t]+\[\[(e[0-9]+(?:[ \t]+e[0-9]+)*)\]\]([。！？.!?])\s*$")


def _points(
    content,
    *,
    trailing_sources=True,
    inline_points=False,
    grouped=False,
    screen=False,
    punctuated=False,
    stacked=False,
):
    delimiter = re.compile(r"\s*[,，]\s*|\s+")
    header = re.compile(r"^\[\[([^\[\]\n]+)\]\]")
    extra = re.compile(r"\[\[((?:[ef][0-9]+\s+)*[ef][0-9]+)\]\]\s*$")
    # An inline sequence has a header at the beginning of the physical
    # line and at every new point. A header at the end still credits the
    # preceding text. Never read commands from fenced code or bare prose.
    separate = re.compile(r"(?<=[.?!。！？])\s*(?=\[\[(?:[ef]\d+\s+)*[ef]\d+\]\]\s*\S)")
    refs, lines, code = [], [], False
    for raw in content.splitlines():
        allow_sequence = inline_points and not code and header.match(raw.lstrip()) and "```" not in raw
        for line in separate.split(raw) if allow_sequence else (raw,):
            match = None if code else header.match(line.lstrip())
            if match:
                # A contiguous block of speech headers can precede one
                # explanation. Never move a source past prose or a gap.
                prefix = []
                if (
                    stacked
                    and refs
                    and lines == [""]
                    and match[1] != "missing"
                    and all(re.fullmatch(r"e[0-9]+", ref) for ref in refs)
                ):
                    prefix = refs
                elif refs:
                    yield refs, "\n".join(lines).strip()
                elif any(part.strip() for part in lines):
                    raise StudyError("TUTOR_PROTOCOL_FAILURE")
                refs = match[1].split()
                if not refs:
                    raise StudyError("TUTOR_PROTOCOL_FAILURE")
                line = line.lstrip()[match.end() :].lstrip()
                if grouped and refs != ["missing"]:
                    # Multiple groups on the same header line cite the same point.
                    # Parse only the prefix. Each address still has to resolve below.
                    refs = delimiter.split(match[1].strip())
                    while extra_group := header.match(line):
                        refs.extend(delimiter.split(extra_group[1].strip()))
                        line = line[extra_group.end() :].lstrip()
                refs = prefix + refs
                lines = []
            # A visual point can add the instructor's spoken reason at the
            # end. It still needs a header. Do not interpret code as addresses.
            if trailing_sources and refs and refs != ["missing"] and not code and "```" not in line:
                if screen and any(ref.startswith("f") for ref in refs) and "`" not in line:
                    for group in _SPOKEN.finditer(line):
                        refs.extend(group["refs"].split())
                    line = _SPOKEN.sub("", line)
                if punctuated and line.count("`") % 2 == 0 and (ending := _BEFORE_STOP.search(line)):
                    refs.extend(ending[1].split())
                    line = line[: ending.start()] + ending[2]
                if suffix := extra.search(line):
                    refs.extend(suffix[1].split())
                    line = line[: suffix.start()].rstrip()
            if line.strip().startswith("```"):
                code = not code
            lines.append(line)
    if not refs or code:
        raise StudyError("TUTOR_PROTOCOL_FAILURE")
    yield refs, "\n".join(lines).strip()


_HUES = {"红": "red", "黄": "yellow", "蓝": "blue", "绿": "green", "橙": "orange", "紫": "violet"}
_COUNTS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _check_fill_claims(prose, refs, state):
    # Check only direct prefix/suffix claims under one frame header.
    # A color on a glyph or a prediction is not a fill observation.
    palettes = state.get("fill_hues")
    frames = [ref for ref in refs if ref.startswith("f")]
    if not palettes or len(frames) != 1 or state.get("region"):
        return
    addresses = [f"f{ms}" for ms in state["observed_ms"]]
    if frames[0] not in addresses:
        raise StudyError("TUTOR_CITATION_MISMATCH")
    row = palettes[addresses.index(frames[0])]
    for match in re.finditer(
        r"(?:^|[，。,；：\n])\s*(?:其中|数组的?)?(前|后|最后)\s*([一二两三四五六七八九]|[1-9]\d?)\s*"
        r"(?:个)?(?:格子?|色块|方块)(?:的)?(?:背景|底色|颜色)?(?:都|均)?(?:是|为)(?:深|浅)?([红黄蓝绿橙紫])色"
        r"(?=[，。；、,;！\n]|$)",
        prose,
    ):
        number = match[2]
        count = _COUNTS[number] if number in _COUNTS else int(number)
        if count > len(row):
            continue
        cells = row[:count] if match[1] == "前" else row[-count:]
        if contradicts_fill(cells, _HUES[match[3]]):
            raise StudyError("TUTOR_CITATION_MISMATCH")


def _check_image_labels(text, refs, state, *, established=()):
    # Only explicit current labels in prose have a verifiable local binding.
    # Code, quoted slide titles and references to previous labels can refer
    # to other numbering schemes. Never rewrite a mismatch as another source.
    times = state.get("observed_ms", [])
    if state.get("screen_layout") not in ("diagram", "fills", "palette", "single") or not times:
        return
    if len(times) < 2 and state["screen_layout"] != "single":
        return
    prose = re.sub(r'```.*?```|`[^`\n]*`|“[^”]*”|"[^"\n]*"', "", text, flags=re.S)
    if state["screen_layout"] in ("palette", "single"):
        # In “图2到图1” the second label has no sentence boundary. Both
        # must resolve in this turn, including in a speech-only explanation.
        prose = re.sub(
            r"(^|[。！？,，;；:：\n]\s*)从?(图\s*[1-9][0-9]*)\s*(?:到|至|与|和|→)\s*(?=图\s*\d)",
            r"\1\2，",
            prose,
        )
        _check_fill_claims(prose, refs, state)
    labels = []
    for match in re.finditer(
        r"(?:^|[。！？,，;；:：\n]\s*|(?=\bcurrent\b))"
        r"(?:当前|本轮|这次的?|current\s+)?(?:图|image)\s*([1-9][0-9]*)(?![0-9]|\.\d)",
        prose,
        flags=re.I,
    ):
        number = match[1]
        if len(number) > len(str(len(times))) or int(number) > len(times):
            raise StudyError("TUTOR_CITATION_MISMATCH")
        labels.append(f"f{times[int(number) - 1]}")
    missing = set(labels).difference(refs)
    if not missing:
        return
    # A comparison may refer back to separately cited observations in this
    # answer. Its first label must still agree with any local image header.
    # Neither dialogue nor an image appearing later can establish a binding.
    local = any(ref.startswith("f") for ref in refs)
    if len(set(labels)) < 2 or not missing.issubset(established) or (local and labels[0] not in refs):
        raise StudyError("TUTOR_CITATION_MISMATCH")


def _image_annotation(text, refs, state):
    # Some completions repeat the exact header next to its figure number.
    # Only consume redundant metadata; a new address or a different ordinal
    # must still fail. Never touch examples inside quoted code.
    times = state.get("observed_ms", [])
    if not times or "```" in text or text.count("`") % 2:
        return text
    parts = text.split("`")
    for number, ms in enumerate(times, 1):
        if f"f{ms}" in refs:
            pattern = rf"((?:图|[Ii]mage )\s*{number})\s*(?:（\[\[f{ms}\]\]）|\(\[\[f{ms}\]\]\))"
            parts[::2] = [re.sub(pattern, r"\1", part) for part in parts[::2]]
    return "`".join(parts)


def _check_spelling(question, text, sources):
    # Speech may describe a name phonetically. Claims about the exact
    # filename or identifier require its spelling at this point's sources.
    if not re.search(
        r"文件名|檔名|函数名|函式名|路径名|file\s*name|function name|exact spelling", question, re.I
    ):
        return
    if not re.search(
        r"讲师|老师|講師|老師|课上|视频|影片|演示|instructor|lecture|video|demo", question, re.I
    ):
        return
    for token in re.findall(r"`([a-zA-Z][\w-]*(?:\.[a-zA-Z]\w*)*)`", text):
        if ("_" in token or "." in token) and not any(
            re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", s) for s in sources
        ):
            raise StudyError("TUTOR_CITATION_MISMATCH")


def _check_conversion(turn, paragraphs):
    # Only check a standalone answer block. Explanations can legitimately
    # mention other values, including a previous result that is being corrected.
    messages = turn.get("checkpoint", {}).get("messages")
    results = answer_blocks("\n".join(paragraphs))
    if not messages or len(results) != 1:
        return
    data = json.loads(messages[-1]["content"])
    if not data.get("arithmetic"):
        return
    working = conversions(turn["learner_text"], data["dialogue"])
    if working != data["arithmetic"]:
        raise StudyError("TUTOR_CITATION_MISMATCH")
    if conflicting_result(results[0], working):
        raise StudyError("TUTOR_CITATION_MISMATCH")


class ScreenPoint(Contract):
    refs: list[str] = Field(min_length=1)
    text: str = Field(min_length=1)


class ScreenAnswer(Contract):
    points: list[ScreenPoint] = Field(min_length=1)
    missing: list[str] = Field(default_factory=list)


class ScreenPointWithSpeech(ScreenPoint):
    refs: list[str] = Field(default_factory=list)
    speech_refs: list[str] = Field(default_factory=list)


class ScreenAnswerWithSpeech(Contract):
    points: list[ScreenPointWithSpeech] = Field(min_length=1)
    missing: list[str] = Field(default_factory=list)


class InquiryPoint(ScreenPointWithSpeech):
    # Flash sometimes emits an explicit empty list on every point. Only
    # the answer-level field can declare an unsupported subquestion.
    missing: list[str] = Field(default_factory=list, max_length=0)


class InquiryAnswer(ScreenAnswerWithSpeech):
    points: list[InquiryPoint] = Field(min_length=1)


def _screen_points(content, *, separate_speech, local_union, inquiry=False):
    # Keep the source channel separate. Never parse model prose as extra
    # permissions to cite a frame, even when it resembles an old header.
    try:
        value = json.loads(content, object_pairs_hook=unique_object)
        if value in ({"status": "UNSUPPORTED"}, {"status": "NEED_DIALOGUE"}):
            return value["status"]
        schema = ScreenAnswerWithSpeech if separate_speech is not None else ScreenAnswer
        answer = (InquiryAnswer if inquiry else schema).model_validate(value)
    except (ValueError, RecursionError) as exc:
        raise StudyError("TUTOR_PROTOCOL_FAILURE") from exc
    items = []
    for point in answer.points:
        if not all(re.fullmatch(r"[ef][0-9]+", ref) for ref in point.refs):
            raise StudyError("TUTOR_CITATION_MISMATCH")
        if "[[missing]]" in point.text:
            raise StudyError("TUTOR_PROTOCOL_FAILURE")
        # Both arrays are explicit, local to this point, and checked again
        # against current evidence below. Never infer an address from prose.
        spoken = point.speech_refs if isinstance(point, ScreenPointWithSpeech) else []
        # A speech-only rule may accompany a separate visual observation.
        # Old journals required at least one address in the primary array.
        if not point.refs and not (local_union and spoken):
            raise StudyError("TUTOR_PROTOCOL_FAILURE")
        if any(ref not in separate_speech for ref in spoken):
            raise StudyError("TUTOR_CITATION_MISMATCH")
        items.append(([*point.refs, *spoken], point.text.strip()))
    items.extend((["missing"], text) for text in answer.missing)
    if any(re.search(r"[\x00\ud800-\udfff]", text) for _, text in items):
        raise StudyError("TUTOR_PROTOCOL_FAILURE")
    return items


def checked_text(content, rows, turn, *, protocol=PROTOCOL):
    if not isinstance(content, str) or not content.strip():
        raise StudyError("TUTOR_PROTOCOL_FAILURE")
    allowed = addresses(
        rows,
        turn["ordinal"],
        clock_suffix=protocol == PREVIOUS,
        legacy=protocol
        not in (*_CURRENT_CUES, "self-check-v2", CHECK_PROTOCOL, *_SCREEN_CHECKS, *_INQUIRY_CHECKS),
    )
    points = None
    if protocol in _JSON_FORMATS:
        spoken = None
        if protocol not in ("screen-json-v1", "screen-check-json-v1"):
            spoken = {ref for ref, unit in allowed.items() if unit.source == "SUBTITLE"}
        result = _screen_points(
            content,
            separate_speech=spoken,
            local_union=protocol in _CURRENT_JSON,
            inquiry=protocol in (INQUIRY_ANSWER, INQUIRY_CHECK),
        )
        if isinstance(result, str):
            content = result
        else:
            points = result
    if content.strip() == "UNSUPPORTED":
        return {"outcome": "insufficient_evidence", "text": LIGHT_ABSTENTION}, {}, []
    if protocol in DIALOGUE_PROTOCOLS and content.strip() == "NEED_DIALOGUE":
        return (
            {
                "outcome": "insufficient_evidence",
                "text": LIGHT_ABSTENTION,
                "needs_dialogue": True,
            },
            {},
            [],
        )
    frames = {f"f{e['start_ms']}": e["evidence_id"] for e in rows if e["source_type"] == "FRAME"}
    used, quotes, paragraphs, missing = set(), {}, [], []
    mentions = {}
    if points is None:
        points = _points(
            content,
            trailing_sources=protocol in ("passages-v3", *POINT_PROTOCOLS),
            inline_points=protocol in POINT_PROTOCOLS,
            grouped=protocol in (*_GROUPED_TEXT, CHECK_PROTOCOL, SCREEN_PROTOCOL),
            punctuated=protocol in ("passages-v12", PROTOCOL) and not frames,
            stacked=protocol == PROTOCOL and not frames,
            screen=protocol == SCREEN_PROTOCOL and bool(frames),
        )
    for refs, text in points:
        if not text:
            raise StudyError("TUTOR_PROTOCOL_FAILURE")
        if protocol in _CHECKS:
            # A single reply box is bound to a single self-check. Refuse a
            # multi-step answer in its entirety. Punctuation alone cannot
            # establish that a question is useful or leaves the answer open.
            prose = re.sub(r"`[^`\n]+`", "", text)
            if (
                not turn["socratic"]
                or paragraphs
                or refs == ["missing"]
                or "\n" in text
                or not re.fullmatch(r"[^?？]+[?？]", prose)
                or not any(c.isalnum() for c in prose)
            ):
                raise StudyError("TUTOR_PROTOCOL_FAILURE")
        if refs == ["missing"]:
            if text not in turn["learner_text"]:
                raise StudyError("TUTOR_PROTOCOL_FAILURE")
            missing.append(text)
            continue
        if protocol == SCREEN_PROTOCOL and "[[missing]]" in text:
            raise StudyError("TUTOR_PROTOCOL_FAILURE")
        if protocol in _ANNOTATED and protocol not in _JSON_FORMATS and "[[f" in text:
            text = _image_annotation(text, refs, turn.get("checkpoint", {}))
        if assembled_citation_ids(text) or re.search(r"\[\[?(?:e\d+[-\d]*|f\d+)\b", text):
            raise StudyError("TUTOR_CITATION_MISMATCH")
        prior = (
            {ref for ref, eid in frames.items() if eid in used} if protocol in _CROSS_REFERENCES else set()
        )
        _check_image_labels(text, refs, turn.get("checkpoint", {}), established=prior)
        ids = {}
        for ref in refs:
            if ref in frames:
                eid = frames[ref]
                used.add(eid)
                ids[eid] = []
                quotes[eid] = []
            elif ref in allowed:
                for eid, phrase in allowed[ref].pieces:
                    indices = ids.setdefault(eid, [])
                    saved = quotes.setdefault(eid, [])
                    if phrase not in saved:
                        saved.append(phrase)
                    index = saved.index(phrase)
                    if index not in indices:
                        indices.append(index)
            else:
                raise StudyError("TUTOR_CITATION_MISMATCH")
        if protocol in _ANNOTATED and not frames:
            _check_spelling(
                turn["learner_text"],
                text,
                [turn["learner_text"], *(quotes[eid][i] for eid, indices in ids.items() for i in indices)],
            )
        for eid, indices in ids.items():
            if indices:
                mentions.setdefault(eid, []).append(indices)
        paragraphs.append(text + " " + "".join(f"[{eid}]" for eid in ids))
    if not paragraphs:
        return {"outcome": "insufficient_evidence", "text": LIGHT_ABSTENTION}, {}, missing
    if (frames or protocol in SCREEN_FORMATS) and not used:
        raise StudyError("TUTOR_FRAME_NOT_CITED")
    if protocol in ("passages-v10", *_GROUPED_TEXT, *_INQUIRY_ANSWERS) and not frames and not missing:
        _check_conversion(turn, paragraphs)
    outcome = "socratic_prompt" if turn["socratic"] else "answered"
    reply = {"outcome": outcome, "text": "\n\n".join(paragraphs)}
    # Citations are deduplicated by cue. Two points may refer to different
    # sentences inside it. Index its verified fragments in occurrence order,
    # never by a character offset that differs between Python and the browser.
    groups = {eid: uses for eid, uses in mentions.items() if any(len(use) < len(quotes[eid]) for use in uses)}
    if protocol in ("passages-v6", *_CURRENT_CUES) and groups:
        reply["quote_groups"] = groups
    return reply, quotes, missing
