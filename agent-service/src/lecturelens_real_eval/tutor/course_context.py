"""Select whole original cues and keep gaps visible to the teacher."""

import hashlib
import json
import re
from collections.abc import Iterable
from itertools import pairwise, zip_longest

from lecturelens_agent.study.errors import StudyError

from .contracts import MAX_FRAMES
from .course_events import CLOSING, OPENING, event_search
from .course_navigation import align, aligned_search, course_queries
from .light_retrieval import MAX_CONTEXT, WINDOW_SIZE, retrieve_context

# Long English lectures used ~10k input tokens per 32 KiB. Give a comparison
# two such windows. Keep the smaller prefill for a localized question, and
# preserve whole cues and the full dialogue regardless of the route.
TRANSCRIPT_BYTES = 32 * 1024
COMPARISON_BYTES = 2 * TRANSCRIPT_BYTES
# Give an explicit course map room for the transitions between examples. In
# the 80-minute lecture this admits the whole original at ~30k tokens. A
# pinned screen typically needs only a few minutes around each observation.
OVERVIEW_BYTES = 2 * COMPARISON_BYTES
FRAME_WINDOW_BYTES = TRANSCRIPT_BYTES // 4
TIME = re.compile(r"(?<![\d:])(?:(\d+):)?(\d{1,2}):([0-5]\d)(?:\.(\d{1,3}))?(?![\d:]|\.\d)")
OVERVIEW = re.compile(
    r"(?:整节课|整堂课|整门课|全部课程|从头到尾|这节课|这门课|本节课|本课|全课).*(?:思路|重点|主线|核心概念|内容概览|知识点|主要讲|讲了什么|学习路线)"
    r"|(?:梳理|总结|串起|概[括述]|回顾|复盘).*(?:整节课|整堂课|整门课|课程内容|本节课|这节课|本课|全课)"
    r"|按(?:授课|讲解|上课|教学)顺序|课程(?:主线|脉络|大纲)"
    r"|\b(?:summari[sz]e|recap|outline|overview of|main (?:ideas|topics|concepts) (?:of|in))\b"
    r".*\b(?:lecture|lesson|course|class|video|talk)\b|\b(?:lecture|lesson|course) (?:overview|outline)\b",
    re.I | re.S,
)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def stated_times(question):
    """Round-trip the same millisecond clock used in the frame picker and citations."""
    return [
        ((int(h or 0) * 60 + int(m)) * 60 + int(s)) * 1000 + int(fraction.ljust(3, "0"))
        for h, m, s, fraction in TIME.findall(question)
    ]


def timeline(authority, scope, *, navigation=None, screens=None):
    result = authority.read(scope, "TUTOR_TIMELINE")
    rows = result["evidence"]
    if result["complete"] is False and not rows:
        return None
    if (
        result["complete"] is not True
        or len({e["evidence_id"] for e in rows}) != len(rows)
        or any(
            e["source_type"] != "SUBTITLE"
            or not re.fullmatch(r"[a-f0-9]{64}", e["evidence_id"])
            or not e["text"].strip()
            or not 0 <= e["start_ms"] <= e["end_ms"]
            for e in rows
        )
        or rows != sorted(rows, key=lambda e: (e["start_ms"], e["end_ms"], e["evidence_id"]))
    ):
        raise StudyError("TUTOR_CITATION_MISMATCH")
    if navigation is not None or screens is not None:
        hints = result.get("navigation", [])
        aliases = align(rows, hints)
        if navigation is not None:
            navigation.update(aliases)
        if screens is not None:
            for hint in hints:
                if hint["source_type"] == "OCR":
                    ms = hint["start_ms"]
                    screens[ms] = (screens.get(ms, "") + " " + hint["text"]).strip()
    return [dict(row) for row in rows]


def digest_rows(rows):
    # Hash the canonical values, not map serialization order (PG jsonb reorders keys).
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def position(rows, at):
    if at is None:
        return None
    return next((i for i, e in enumerate(rows) if e["start_ms"] <= at < e["end_ms"]), None)


def _near_screen(rows, at):
    # A demonstration can be silent while its explanation is on either
    # side. This is a search seed only. The overlap list still uses the
    # literal subtitle interval and strict passage requests never use it.
    return min(
        range(len(rows)),
        key=lambda i: max(rows[i]["start_ms"] - at, at - rows[i]["end_ms"] + 1, 0),
        default=None,
    )


def _screen_budget(costs, positions):
    # Length of the union of equal windows in transcript bytes. Repeated
    # pauses in one example should not also buy unrelated parts of the
    # course. Distinct examples retain an independent allowance each.
    ordered = sorted({p for p in positions if p is not None})
    total = FRAME_WINDOW_BYTES
    for left, right in pairwise(ordered):
        total += min(FRAME_WINDOW_BYTES, sum(costs[left:right]))
    return min(TRANSCRIPT_BYTES, total)


def ordered_hits(searches) -> Iterable[str]:
    # Give each part of a comparison a place before spending on a second hit
    # for the first part. Reciprocal rank alone overweights duplicate passages.
    for group in zip_longest(*(s["evidence_ids"] for s in searches)):
        yield from (eid for eid in group if eid is not None)


def label(ordinal, index):
    # No rank from a previous turn can address a different source in this one.
    return f"e{ordinal}0{index + 1}"


def line(row, ref):
    return [ref, row["start_ms"], row["end_ms"], row["text"]]


def _neighborhoods(centers, costs, selected, budget):
    # Grow each window one cue at a time. A cue that cannot fit is a boundary,
    # never splice its neighbors together across the omitted sentence.
    frontier = list(centers)
    visited = set()
    while frontier:
        current, frontier = frontier, []
        for pos in current:
            if pos in visited or pos is None or not 0 <= pos < len(costs):
                continue
            visited.add(pos)
            if pos not in selected:
                if costs[pos] > budget:
                    continue
                selected.add(pos)
                budget -= costs[pos]
            frontier.extend((pos - 1, pos + 1))
    return budget


def _distributed(costs, budget):
    # Allocate one ordinary playback window per band of speech, at its
    # midpoint in transcript bytes. Silence cannot consume an entire band.
    total = sum(costs)
    bands = max(1, len(costs) * budget // (total * WINDOW_SIZE))
    used = band = 0
    for i, size in enumerate(costs):
        used += size
        if used * 2 * bands >= (2 * band + 1) * total:
            yield i
            band += 1


def choose(rows, turn, history, authority, scope, *, budget=None, navigation=None, screen_hits=()):
    """Use all speech when affordable. Otherwise pack complete, disjoint windows."""
    at = turn.get("anchor_ms")
    visual = turn.get("checkpoint", {}).get("visual") or {}
    pins = visual.get("frame_ms", [])
    question = turn["learner_text"]
    clocks = stated_times(question)
    overview = OVERVIEW.search(question)
    if at is None and history and not (pins or clocks or overview):
        # Older explicit positions remain in the dialogue. Do not turn a
        # position from another example into a standing filter on this one.
        at = history[-1].get("anchor_ms")
    focus = position(rows, at)
    if at is not None and focus is None:
        raise StudyError("TUTOR_FOCUS_UNAVAILABLE")
    costs = [len(encode(line(row, label(turn["ordinal"], i))).encode()) + 1 for i, row in enumerate(rows)]
    locations = [0] if OPENING.search(question) else []
    if CLOSING.search(question):
        locations.append(len(rows) - 1)
    find = visual.get("find_frames") and len(pins) < MAX_FRAMES and not clocks
    events = []
    if find and not any(hit.get("single_page") for hit in screen_hits):
        events = event_search(rows, navigation or {}, question)
    moments = list(dict.fromkeys([*pins, *clocks, *(ms for hit in events for ms in hit["times"])]))
    explicit = [(_near_screen if visual else position)(rows, ms) for ms in moments]
    focused_image = bool(visual and moments and not (overview or locations))
    current_queries = course_queries(question)
    mapping = find and not pins and turn["checkpoint"].get("investigate")
    if mapping and budget is None:
        # The first request buys a course map. Amortize the address over
        # a playback neighborhood. Subsequent reads have a separate window.
        budget = OVERVIEW_BYTES
        costs = [
            len(encode(row["text"]).encode()) + (cost - len(encode(row["text"]).encode())) // WINDOW_SIZE
            for row, cost in zip(rows, costs, strict=True)
        ]
    if budget is None:
        localized = at is not None or moments
        multipart = locations or len(current_queries) > 1
        if overview:
            budget = OVERVIEW_BYTES
        elif focused_image:
            budget = _screen_budget(costs, explicit)
        else:
            budget = COMPARISON_BYTES if multipart and not localized else TRANSCRIPT_BYTES
    whole = sum(costs) <= budget
    if whole and not find:
        return rows, at, []
    _, searches = retrieve_context(
        authority, scope, question, history, simple="HYBRID_16", planner=course_queries
    )
    queries = [s["query"] for s in searches]
    # History can contribute a separate search. Keep it in the recall pool,
    # but don't give yesterday's topic the first claim on today's reading time.
    primary = searches[: len(current_queries)]
    aligned = list(aligned_search(rows, navigation or {}, queries))
    searches[:0] = aligned
    searches[:0] = events
    if whole:
        return rows, at, searches
    index = {e["evidence_id"]: i for i, e in enumerate(rows)}
    clues = [index.get(eid) for hit in screen_hits for eid in hit.get("spoken_clues", [])[:MAX_FRAMES]]
    located = [_near_screen(rows, ms) for hit in screen_hits for ms in hit["times"][:MAX_FRAMES]]
    recent = [index.get(eid) for prev in reversed(history) for eid in prev["cited"]]
    ranked = [index.get(eid) for eid in ordered_hits(searches)]
    # Alternate parts of the new question with cited evidence for the follow-up.
    # Include both ends even when a closing qualification shares no terms with the setup.
    hits = (hit for pair in zip_longest(ranked, recent) for hit in pair)
    centers = dict.fromkeys([focus, *explicit, *clues, *located, 0, len(rows) - 1, *hits])
    centers.pop(None, None)
    selected = set()

    if overview or mapping or focused_image:
        # Reserve half for coherent passages at each requested moment or
        # across the whole class. Ranked hits and prior claims share the rest.
        share = budget // 2
        anchors = _distributed(costs, share) if overview or mapping else explicit
        budget -= share - _neighborhoods(anchors, costs, selected, share)
    elif locations and budget > TRANSCRIPT_BYTES:
        # A late worked example often shares no searchable words with the
        # question. Spend just the extra window on the requested part of the
        # timeline, leaving the usual allowance for every other search.
        unused = _neighborhoods(locations, costs, selected, budget - TRANSCRIPT_BYTES)
        budget = TRANSCRIPT_BYTES + unused
    elif not visual and not locations:
        # Read the best match for each current question in depth. Spreading
        # evenly over every hit can keep a definition but lose the worked
        # example or its exception. Save half for breadth and prior evidence.
        leads = dict.fromkeys(
            index[eid]
            for hit in [*primary, *aligned]
            if hit.get("query_index", 0) < len(current_queries)
            for eid in hit["evidence_ids"][:1]
            if eid in index
        )
        anchors = dict.fromkeys(pos for pos in [focus, *explicit, *leads] if pos is not None)
        share = budget // 2
        if anchors:
            budget -= share - _neighborhoods(anchors, costs, selected, share)
        elif not any(pos is not None for pos in [*ranked, *recent]):
            # With no locator, sampling the middle is more informative than
            # filling the entire budget from the two ends of a long lecture.
            budget -= share - _neighborhoods(_distributed(costs, share), costs, selected, share)
    _neighborhoods(centers, costs, selected, budget)
    if (focus is not None and focus not in selected) or not selected:
        raise StudyError("TUTOR_BUDGET_EXHAUSTED")
    return [rows[i] for i in sorted(selected)], at, searches


def related_speech(rows, navigation, original, note, question, ordinal):
    # The note can describe a different method from the saved question.
    # Rank both locally. Never send a private note to the retrieval service
    # or store a copy in the search journal.
    positions = {row["evidence_id"]: i for i, row in enumerate(rows)}
    if not original or not set(original) <= positions.keys():
        raise StudyError("TUTOR_CITATION_MISMATCH")
    selected = {positions[eid] for eid in original}
    costs = [len(encode(line(r, label(ordinal, i))).encode()) + 1 for i, r in enumerate(rows)]
    remaining = TRANSCRIPT_BYTES - sum(costs[i] for i in selected)
    # Keep the original cues even if they use the full allowance. Bound
    # supplements to a normal search result, with context across cuts.
    extra = MAX_CONTEXT
    radius = WINDOW_SIZE // 2
    hits = aligned_search(rows, navigation, [note, question])
    for eid in ordered_hits(hits):
        center = positions[eid]
        window = range(max(0, center - radius), min(len(rows), center + radius + 1))
        add = set(window) - selected
        cost = sum(costs[i] for i in add)
        if cost <= remaining and len(add) <= extra:
            selected.update(add)
            remaining -= cost
            extra -= len(add)
    return [rows[i] for i in sorted(selected)]


def course_data(rows, turn, at, coverage):
    labels = {e["evidence_id"]: label(turn["ordinal"], i) for i, e in enumerate(rows)}
    data = {
        "coverage": coverage,
        "speech": [line(e, labels[e["evidence_id"]]) for e in rows if e["source_type"] == "SUBTITLE"],
        "derived": [
            [e["source_type"], *line(e, labels[e["evidence_id"]])]
            for e in rows
            if e["source_type"] != "SUBTITLE"
        ],
        "dialogue": [],
        "socratic": turn["socratic"],
        "learner_question": turn["learner_text"],
    }
    if at is not None:
        focus = position(rows, at)
        if focus is None:
            raise StudyError("TUTOR_FOCUS_UNAVAILABLE")
        key = "playback_focus" if turn.get("anchor_ms") is not None else "previous_focus"
        data[key] = {"ms": at, "ref": labels[rows[focus]["evidence_id"]]}
    return data


def fallback_ids(authority, scope, turn, history, focus):
    selected, searches = retrieve_context(
        authority, scope, turn["learner_text"], history, planner=course_queries
    )
    return list(dict.fromkeys([*focus, *selected]))[:MAX_CONTEXT], searches
