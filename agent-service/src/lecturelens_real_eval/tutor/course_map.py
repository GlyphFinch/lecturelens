"""Course-wide navigation for automatic investigation. Only originals can be cited."""

from collections import Counter
from itertools import batched, pairwise

from .course_context import (
    FRAME_WINDOW_BYTES,
    OVERVIEW_BYTES,
    TRANSCRIPT_BYTES,
    _near_screen,
    _neighborhoods,
    encode,
    label,
    line,
    position,
)
from .course_navigation import terms
from .light_retrieval import MAX_CONTEXT, WINDOW_SIZE


def captures(screens, query, speech=()):
    """Project the visual index onto authorized words, never return OCR prose.

    The learner and the screen can use different languages. A course term
    printed during a silent demo can still be useful far from its definition.
    """
    wanted = terms(query)
    spoken = Counter(word for row in speech for word in terms(row["text"]))
    allowed = wanted.union(spoken)
    documents = {ms: terms(text) & allowed for ms, text in sorted(screens.items())}
    frequency = Counter(word for words in documents.values() for word in words)
    seen = Counter()
    chosen = {}
    matches = {ms: words & wanted for ms, words in documents.items() if words & wanted}

    def score(ms):
        # Discount frequent terms and repeated examples. Break ties toward
        # distant occurrences so an early setup cannot crowd out a later result.
        weight = sum(1 / (frequency[w] * (1 + seen[w])) for w in sorted(matches[ms]))
        return weight, min((abs(ms - t) for t in chosen), default=0)

    while matches and len(chosen) < MAX_CONTEXT:
        ms = max(matches, key=score)
        words = matches.pop(ms)
        seen.update(words)
        chosen[ms] = sorted(words)

    # Reserve no more than one reading window for the concordance. Keep
    # distinctive co-occurrences rather than a persistent application title.
    def rarity(word):
        return frequency[word] * spoken[word], word

    markers = {}
    for ms, words in documents.items():
        topic = sorted(words - wanted, key=rarity)[:WINDOW_SIZE]
        if topic:
            markers.setdefault(tuple(topic), ms)
    remaining = FRAME_WINDOW_BYTES
    for topic, ms in sorted(markers.items(), key=lambda item: rarity(item[0][0])):
        cost = len(encode([f"v{ms}", ms, topic]).encode()) + 1
        if cost <= remaining:
            chosen.setdefault(ms, []).extend(topic)
            remaining -= cost
    return {f"v{ms}": [ms, chosen[ms]] for ms in sorted(chosen)}


def compact(data):
    """One address per playback neighborhood in the locator only.

    Keep the original midpoint of the advertised ref. Never merge over
    an omitted interval. Teaching rebuilds individual addresses from cues.
    """
    speech = data["speech"]
    # Prefer an address for every cue while the whole locator fits its
    # existing allowance. Older checkpoints used a single reading window.
    budget = OVERVIEW_BYTES if data.get("exact_look") else TRANSCRIPT_BYTES
    if len(encode(speech).encode()) <= budget:
        return
    gaps = set(data.get("after_gap", ()))
    cuts = [0, *(i for i, row in enumerate(speech) if row[0] in gaps), len(speech)]
    result = []
    for start, end in pairwise(cuts):
        for group in batched(speech[start:end], WINDOW_SIZE):
            ref, a, b, _ = group[len(group) // 2]
            result.append([ref, a, b, " ".join(row[-1] for row in group)])
            if group[0][0] in gaps:
                gaps.remove(group[0][0])
                gaps.add(ref)
    data.update(speech=result, after_gap=sorted(gaps), grouped=True)
    data.pop("term_refs", None)


def reading(rows, times, focus, history, ordinal):
    """Reopen original speech around each observation, even outside the map."""
    costs = [len(encode(line(row, label(ordinal, i))).encode()) + 1 for i, row in enumerate(rows)]
    if sum(costs) <= TRANSCRIPT_BYTES:
        return rows
    indices = {row["evidence_id"]: i for i, row in enumerate(rows)}
    anchors = [position(rows, focus), *(_near_screen(rows, ms) for ms in times)]
    prior = [indices[eid] for prev in history[-1:] for eid in prev["cited"] if eid in indices]
    # Keep most of the reading budget at the selected screens. Earlier
    # citations share at most the remainder with these same centers.
    selected = set()
    share = TRANSCRIPT_BYTES // 2
    left = _neighborhoods(anchors, costs, selected, share)
    _neighborhoods([*anchors, *prior], costs, selected, TRANSCRIPT_BYTES - share + left)
    return [rows[i] for i in sorted(selected)]


def refine(data, anchors):
    """Expose the original address space around each proposed screen.

    Keep the ordinal labels of the full selection. Re-numbering a narrowed
    window here would change the pending choice after a crash or replay.
    """
    rows = data["speech"]
    costs = [len(encode(row).encode()) + 1 for row in rows]
    centers = [
        min(range(len(rows)), key=lambda i: abs((rows[i][1] + rows[i][2]) // 2 - ms)) for ms in anchors
    ]
    selected = set(centers)
    # Spend one local reading window on verification, not another map.
    _neighborhoods(centers, costs, selected, FRAME_WINDOW_BYTES - sum(costs[i] for i in selected))
    original = set(data.get("after_gap", ()))
    data["speech"] = [row for i, row in enumerate(rows) if i in selected]
    data["after_gap"] = [
        row[0]
        for i, row in enumerate(rows)
        if i in selected and (row[0] in original or (i and i - 1 not in selected))
    ]
    if len(selected) < len(rows):
        data["coverage"] = "windows"
    data.pop("term_refs", None)
