"""Identify parts of a published lesson map without accepting client-authored course text."""

import hashlib
import re
from collections import Counter
from dataclasses import dataclass

# A model cannot insert the resolved evidence addresses. Only a heading at
# this publisher boundary may introduce a new, independently reviewable topic.
_HEADING = re.compile(r"(?:^|(?<=\[[0-9a-f]{64}\]\n\n))##[ \t]+([^\n]+)\n")
_LINK = re.compile(r"\[([0-9a-f]{64})\]")


@dataclass(frozen=True)
class Section:
    key: str
    heading: str
    text: str
    sources: list[dict]


def _within(source, offset, count):
    """A saved section starts counting references from its own first paragraph."""
    if not source.get("quote_groups"):
        return source
    groups = source["quote_groups"][offset : offset + count]
    used = dict.fromkeys(i for group in groups for i in group)
    remap = {index: n for n, index in enumerate(used)}
    item = {**source, "quotes": [source["quotes"][i] for i in used]}
    if any(len(group) < len(used) for group in groups):
        item["quote_groups"] = [[remap[i] for i in group] for group in groups]
    else:
        item.pop("quote_groups")
    return item


def sections(turn_id, answer, citations):
    matches = list(_HEADING.finditer(answer or ""))
    if len(matches) < 2 or matches[0].start():
        return []
    by_id = {row["evidence_id"]: row for row in citations}
    seen = Counter()
    parts = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(answer)
        text = answer[match.end() : end].rstrip()
        ids = Counter(_LINK.findall(text))
        heading = match[1].strip()
        if not heading or not ids or not ids.keys() <= by_id.keys():
            return []
        # Pin the exact published title, prose and ordered references. Two
        # equally named topics or identical steps in different turns stay distinct.
        key = hashlib.sha256(f"lesson-section-v1\n{turn_id}\n{i}\n{heading}\n{text}".encode()).hexdigest()
        sources = [_within(by_id[eid], seen[eid], count) for eid, count in ids.items()]
        seen.update(ids)
        parts.append(Section(key, heading, text, sources))
    return parts
