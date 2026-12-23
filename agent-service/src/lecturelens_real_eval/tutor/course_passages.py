"""Turn touching cuts into readable evidence while retaining the original addresses."""

import re
from collections import defaultdict
from dataclasses import dataclass

from .calculation import calculation
from .course_context import course_data, label, position
from .light_retrieval import MAX_CONTEXT, WINDOW_SIZE
from .numerals import check_history, conversions, wants_hint

# Only join cues across an exact media cut. Avoid decimals and dotted identifiers.
_OLD_END = re.compile(r"""[.!?。！？…]+["'”’）)]*(?=\s|$)""")
_END = re.compile(
    r"""(?:[。！？…]+["'”’）)」』]*|[!?]+["'”’）)」』]*(?=[\u3400-\u9fff])|[.!?]+["'”’）)]*(?=\s|$))"""
)
_SPEAKER = re.compile(r"^(?:[A-Z][A-Z .'-]+:|>>|\[)")
_BLOCK = re.compile(r"```[^\n`]*\n[\s\S]*?```")
_NAMED = re.compile(r"`([^`\n]+)`|“([^”\n]+)”|「([^」\n]+)」")
_NAME = re.compile(r"(?<!\w)[^\W\d]\w*")


@dataclass(frozen=True)
class Passage:
    start: int
    end: int
    source: str
    pieces: tuple[tuple[str, str], ...]

    def line(self, ref):
        return [ref, self.start, self.end, " ".join(text for _, text in self.pieces)]


def _part(row, text):
    return Passage(row["start_ms"], row["end_ms"], row["source_type"], ((row["evidence_id"], text),))


def _continue(left, right):
    return Passage(left.start, right.end, left.source, left.pieces + right.pieces)


def passages(rows, *, legacy=False):
    """Keep whole cues together except where a sentence straddles a cut.

    The same neighborhood as playback focus bounds a run of unpunctuated ASR.
    Silence, another speaker and a change of source always break continuity.
    """
    # A received checkpoint can outlive the segmenter that assigned its
    # addresses. Reproduce that segmentation when validating its citations.
    boundary = _OLD_END if legacy else _END
    pending = None
    for row in rows:
        text = row["text"].strip()
        speech = row["source_type"] == "SUBTITLE"
        if pending and (
            not speech
            or pending.end != row["start_ms"]
            or len(pending.pieces) >= WINDOW_SIZE
            or _SPEAKER.match(text)
        ):
            yield pending
            pending = None
        if not speech:
            yield _part(row, text)
            continue
        if pending:
            first = boundary.search(text)
            if first is None:
                pending = _continue(pending, _part(row, text))
                continue
            yield _continue(pending, _part(row, text[: first.end()]))
            pending = None
            text = text[first.end() :].strip()
        if text:
            end = max((m.end() for m in boundary.finditer(text)), default=0)
            if end:
                yield _part(row, text[:end])
            if end < len(text):
                pending = _part(row, text[end:].strip())
    if pending:
        yield pending


def addresses(rows, ordinal, *, clock_suffix=False, legacy=False):
    # Reconstruct exactly the address alphabet issued for this turn.
    # V1 used compound clock labels. A dropped suffix must still fail on V1.
    units = passages((row for row in rows if row["source_type"] != "FRAME"), legacy=legacy)
    return {
        label(ordinal, i) + (f"-{unit.start // 1000}" if clock_suffix else ""): unit
        for i, unit in enumerate(units)
    }


def _exchange(previous, links, sources, moments):
    """Reconnect claims to today's addresses. No old image is silently supplied."""
    mentions = defaultdict(int)
    cited = set(previous["cited"])

    def mapped(eid):
        if eid not in cited:
            return ()
        quotes = previous.get("quotes", {}).get(eid)
        if groups := previous.get("quote_groups", {}).get(eid):
            indices = groups[mentions[eid]]
            mentions[eid] += 1
            quotes = [quotes[i] for i in indices]
        return [
            ref
            for ref in links.get(eid, ())
            if not quotes or any(row == eid and piece in quotes for row, piece in sources[ref].pieces)
        ]

    # If a learner reverses the pins, "image 1" in their previous question
    # may now be image 2. Never invent a current reference for a missing pin.
    frames = previous.get("frame_times", {})
    visual_ids = set(previous.get("visual_ids", frames))
    order = previous.get("images") or []
    reselected = {ms: f"f{ms}" for ms in order if ms in moments and ms in frames.values()}
    # A previous answer can be a whole lesson map. An undifferentiated set of
    # addresses loses the association between a claim and its example. Split
    # at verified citation groups, never at line breaks inside a worked example.
    answer = previous.get("answer") or ""
    # Appending a pin preserves all earlier ordinals. A reorder or removal
    # invalidates the mapping even if the same pixels appear elsewhere.
    stable = list(moments[: len(order)]) == order
    points = []
    start = 0
    for match in re.finditer(r"(?:\[[a-f0-9]{64}\])+", answer):
        ids = re.findall(r"\[([a-f0-9]{64})\]", match[0])
        refs = dict.fromkeys(ref for eid in ids for ref in mapped(eid))
        refs.update(dict.fromkeys(reselected[frames[eid]] for eid in ids if frames.get(eid) in reselected))
        prose = answer[start : match.start()].strip()
        if any(eid in visual_ids and (not stable or eid not in frames) for eid in ids):
            # The old observation pairs an ordinal with what is now a different
            # image. Keep verified links, but require a fresh visual reading.
            prose = ""
        points.append({"text": prose, "sources": list(refs)})
        start = match.end()
    if tail := answer[start:].strip():
        points.append({"text": tail, "sources": []})
    result = {"question": previous["learner_text"], "answer": points, "at_ms": previous.get("anchor_ms")}
    if order:
        result["previous_images_in_order"] = [reselected.get(ms) for ms in order]
        if moments and list(moments) != order:
            result["previous_to_current"] = [
                moments.index(ms) + 1 if ms in reselected else None for ms in order
            ]
    # A student may challenge an investigation without attaching its pictures.
    # Preserve the published claim separately from evidence and from this
    # turn's image numbering. Never copy a crop or an imported exchange.
    if (
        previous.get("investigated")
        and previous.get("outcome") == "answered"
        and not previous.get("frames_only")
        and not previous.get("selected_exchange")
        and visual_ids
        and visual_ids.issubset(frames)
        and order
        and not stable
    ):
        result["earlier_claim"] = {
            "image_times_ms": order,
            "text": re.sub(r"\[[a-f0-9]{64}\]", "", answer).strip(),
        }
    if previous.get("outcome") == "socratic_prompt":
        result["self_check"] = True
        # Preserve what the tutor asked a learner to do, not the prior
        # observation as evidence. Never revive a crop or restricted turn.
        if (
            order
            and not moments
            and not previous.get("frames_only")
            and not previous.get("selected_exchange")
            and visual_ids
            and visual_ids.issubset(frames)
            and len(points) == 1
            and not points[0]["text"]
        ):
            result["previous_prompt"] = re.sub(r"(?:\[[a-f0-9]{64}\])+$", "", answer).strip()
    if previous.get("selected_exchange"):
        result["from_other_conversation"] = True
    return result


def _examples(dialogue):
    # An applied example often changes the lecturer's data. Keep the exact
    # snippets and outputs together by exchange, including learner corrections.
    # They are problem inputs, never additional course sources or instructions.
    for number, exchange in enumerate(dialogue, start=1):
        learner = _BLOCK.findall(exchange["question"])
        teacher = [p for p in exchange["answer"] if _BLOCK.search(p["text"])]
        if learner or teacher:
            yield {
                "exchange": number,
                "learner_blocks": learner,
                "tutor_blocks": [b for p in teacher for b in _BLOCK.findall(p["text"])],
                "method_refs": list(dict.fromkeys(r for p in teacher for r in p["sources"])),
            }


def term_refs(question, speech):
    """Point from learner-marked terms back to their original occurrences.

    The concordance is a locator, never a source by itself. A name more
    common than a whole retrieval page pair would crowd out the other
    locators. Leave all its occurrences in the original speech instead.
    """
    wanted = {name for match in _NAMED.finditer(question) for name in _NAME.findall(match[0].casefold())}
    if not wanted:
        return {}
    found = defaultdict(list)
    for ref, _, _, text in speech:
        for name in sorted(wanted.intersection(_NAME.findall(text.casefold()))):
            found[name].append(ref)
    return {name: refs for name, refs in found.items() if len(refs) <= MAX_CONTEXT}


def reference_check(question, speech, dialogue):
    # Only match a reviewed rule when both the local question and supplied
    # speech discuss its operands. Never turn learner text into a reference.
    def null_free(text):
        return re.search(r"(?<![a-z_])free(?![a-z_])|释放", text, re.I) and re.search(
            r"(?<![a-z_])null(?![a-z_])|空指针", text, re.I
        )

    if not null_free(question):
        if (
            not dialogue
            or not null_free(dialogue[-1]["question"])
            or not re.search(r"free|null|释放|空指针", question, re.I)
        ):
            return None
    if not any(null_free(row[-1]) for row in speech):
        return None
    return {
        "id": "c11-free-null",
        "source": "WG14 N1570 §7.22.3.3 ¶2",
        "rule": "In the C standard library free(NULL) does nothing. This does not permit dereferencing NULL.",
    }


def lesson_data(rows, turn, history, at, coverage, *, moments=(), after_gap=()):
    data = course_data(rows, turn, at, coverage)
    sources = addresses(rows, turn["ordinal"])
    data["speech"], data["derived"] = [], []
    links = defaultdict(list)
    for ref, unit in sources.items():
        if unit.source == "SUBTITLE":
            data["speech"].append(unit.line(ref))
        else:
            data["derived"].append([unit.source, *unit.line(ref)])
        for eid, _ in unit.pieces:
            links[eid].append(ref)
    if after_gap and data["speech"]:
        data["after_gap"] = [links[eid][0] for eid in after_gap]
    data["dialogue"] = [_exchange(previous, links, sources, moments) for previous in history]
    if not turn["socratic"] and not wants_hint(turn["learner_text"]):
        if work := calculation(turn["learner_text"]):
            data["calculation"] = work
    if not moments and not turn["socratic"] and data["speech"]:
        if check := reference_check(turn["learner_text"], data["speech"], data["dialogue"]):
            data["reference_check"] = check
        if working := conversions(turn["learner_text"], data["dialogue"]):
            data["arithmetic"] = working
            check_history(data["dialogue"], working)
    if not moments and (refs := term_refs(turn["learner_text"], data["speech"])):
        data["term_refs"] = refs
    if moments:
        # Split passages may share one cue. An overlapping interval is a
        # navigation hint, never proof that a word was spoken on this frame.
        data["overlapping_speech"] = {
            str(ms): [
                ref
                for ref, unit in sources.items()
                if unit.source == "SUBTITLE" and unit.start <= ms < unit.end
            ]
            for ms in moments
        }
    if at is not None:
        focus_id = rows[position(rows, at)]["evidence_id"]
        key = "playback_focus" if turn.get("anchor_ms") is not None else "previous_focus"
        data[key] = {"ms": at, "refs": links[focus_id]}
    if not moments and (examples := list(_examples(data["dialogue"]))):
        data["dialogue_examples"] = examples
        data["learner_question"] = data.pop("learner_question")
    return data
