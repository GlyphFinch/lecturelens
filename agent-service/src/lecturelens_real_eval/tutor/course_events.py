"""Locate a demonstration from *when* its subject and action coincide.

A locator is not an observation. Only the decoded, authorized images at the
chosen times can establish a visible fact. Never pass the index to the model.
"""

import math
import re
import unicodedata
from collections import Counter

from .contracts import MAX_FRAMES
from .course_navigation import terms
from .light_retrieval import WINDOW_SIZE

OPENING = re.compile(r"开头|开场|最初|一开始|刚开始|\b(?:opening|beginning|early on|at first)\b", re.I)
CLOSING = re.compile(
    r"收尾|快结束|临近结束|(?:^|[，。？,? ]|和|与|对照|对比|课程|课上|课的|老师|视频)(?:结尾|结束时|最后)"
    r"|最后(?:部分|几分钟|讲到|演示|讨论|的?例子)|\b(?:closing|end of (?:this|the) (?:lecture|class|lesson|video)"
    r"|at the end\b(?! of)|final example)\b",
    re.I,
)

# Separate interface language ("show the result") from topic words. Otherwise
# rare translations of "on screen" can outrank the name of an actual object.
_RESULT = re.compile(
    r"运行|执行|输入|输出|回车|结果|终端|打印|回显|演示|操作|更新|修改后|变化|切换|点[击开]|拖动|按下"
    r"|\b(?:run(?:s|ning)?|ran|execut\w*|output|input|enter|result\w*|command|terminal|print(?:ed|ing)?|demo\w*|click\w*|chang\w*|appear\w*)\b",
    re.I,
)
_SHOW = re.compile(
    r"之[前后]|前后|加[上入]|改[为成]|添加|最[初后]|切换|修改|演示|更改|\b(?:before|after|chang\w*|add\w*|switche?\w*)\b",
    re.I,
)
_EFFECT = re.compile(
    r"回车|现在.{0,8}(?:看到|得到|出现)|(?:[再在]运行|按下|点击|拖动|重新加载|[就能]看到)"
    r"|\b(?:enter|hit return|(?:let me|go ahead and|I|we) (?:re)?run|on (?:the |my )?screen|"
    r"now (?:I|we|you) (?:have|get|see|can)|(?:I|we)'ve (?:now )?got|click|press)\b",
    re.I,
)
_STOP = re.compile(
    r"第一次|最开始|最后|定位|根据|更改前|之前|之后|请|帮我|找[出到]|老师|学生们|他[们说]?|这个|那个|一[次个]|实际|哪[里个一张]|看到|显示|看[得见]|这里|怎么|什么|是否|为什么|"
    r"有没有|怎样|能否|具体|如何|屏幕|画面|编辑器|演示|运行|执行|结果|输出|输入|终端|[的了是在着吗呢和与从把将及给时让]|"
    r"\b(?:a|an|and|after|at|as|by|be|before|do|does|did|can|could|how|of|or|for|from|if|in|is|it|his|we|results?|demos?|"
    r"he|she|i'm|my|me|he's|there|this|that|the|these|then|here|now|to|through|on|when|was|were|where|"
    r"what|which|why|with|will|you|your|show|see|like|lecturer|teacher|screen|terminal|run|runs|output|"
    r"code|doesn't|again|look|looks|switching|change|changing|actually|last)\b",
    re.I,
)
_PAIR = re.compile(
    r"(?:对照|比较|对比)(.+?)(?:和|与|跟|、)([^。！？?]+)|\bfrom\s+(.+?)\s+to\s+(.+)|\b(?:compare|contrast)\s+(.+?)\s+(?:and|with)\s+(.+)",
    re.I,
)
_EXT = re.compile(r"(?<![a-z0-9_-])[a-z0-9_-]+\.[a-z]+(?![a-z0-9_-])")
_NUMBERS = "zero one two three four five six seven eight nine ten".split()
_NUMBER = re.compile(r"\b(?:" + "|".join(_NUMBERS) + r")\b")

_BEFORE = re.compile(r"前后|之前|之初|以前|前的|改[动写]前|\bbefore\b", re.I)
_AFTER = re.compile(r"之后|以后|改完|(?:添加|去掉|替换|输入|更新|执行|按下).+后|\bafter\b", re.I)


def _words(text):
    # Distinguish a specific filename (or identifier) from a shared extension.
    # A spoken identifier may be split, e.g. "draw line" for draw_line.
    text = unicodedata.normalize("NFKC", text).casefold()
    text = _NUMBER.sub(lambda m: str(_NUMBERS.index(m[0])), text)
    text = re.sub(r"(\d+)\s*(?:[×x]|-?by-?)\s*(\d+)", r" \1x\2 ", text)
    text = re.sub(r"\b([a-z]+)'s\b", r"\1", text)
    names = terms(_STOP.sub(" ", _EXT.sub(" ", text)))
    parts = {part for word in names if "_" in word for part in word.split("_") if part}
    return names | parts | set(_EXT.findall(text))


def _neighborhood(rows, index):
    # Look one playback window in either direction. Don't connect a topic
    # to a cue beyond a silence longer than either surrounding caption.
    yield index
    for step in (-1, 1):
        j = index
        for _ in range(WINDOW_SIZE):
            j += step
            if not 0 <= j < len(rows):
                break
            left, right = rows[min(j, j - step)], rows[max(j, j - step)]
            gap = right["start_ms"] - left["end_ms"]
            if gap > max(left["end_ms"] - left["start_ms"], right["end_ms"] - right["start_ms"]):
                break
            yield j


def _best(rows, words, effects, df, query):
    weights = {
        word: math.log((1 + len(rows)) / (1 + df[word])) for word in _words(query) if 0 < df[word] < len(rows)
    }
    if not weights:
        return None
    literals = {word for word in weights if _EXT.fullmatch(word) or "_" in word}
    opening = OPENING.search(query) or "第一次" in query
    closing = CLOSING.search(query)
    matches = [doc & weights.keys() for doc in words]
    best, winner = 0, None
    for i in range(len(rows)):
        # Each term votes once, with a half-weight contribution at the edge
        # of the window. Consecutive repetitions cannot drown out a rare term.
        votes = {}
        for j in _neighborhood(rows, i):
            for word in matches[j]:
                vote = weights[word] / (1 + abs(j - i) / WINDOW_SIZE)
                votes[word] = max(votes.get(word, 0), vote)
        if not votes or (literals and not literals.intersection(votes)):
            continue
        score = math.fsum(votes.values())
        if i in effects:
            # An explicit action is a stronger time cue than discussion
            # alone, but can never win with no matching subject.
            score += score / 2
        if opening:
            score *= (len(rows) - i) / len(rows)
        if closing:
            score *= (i + 1) / len(rows)
        if score > best:
            best, winner = score, i
    return winner


def event_search(rows, aliases, question):
    """Return addresses only. No inferred action or timestamp is shown as proof."""
    result = bool(_RESULT.search(question))
    if not result and not _SHOW.search(question):
        return []
    words, effects = [], set()
    for i, row in enumerate(rows):
        text = row["text"] + " " + " ".join(sorted(aliases.get(row["evidence_id"], ())))
        words.append(_words(text))
        if result and _EFFECT.search(text):
            effects.add(i)
    df = Counter(word for group in words for word in group)

    def best(q):
        return _best(rows, words, effects, df, q)

    anchors = []
    if pair := _PAIR.search(question):
        left, right = (best(re.split(r"[,，]", p)[0]) for p in pair.groups() if p)
        if left is not None and right is not None and abs(left - right) > WINDOW_SIZE:
            anchors = [left, right]
    if not anchors:
        center = best(question)
        if center is None:
            return []
        anchors = [center]
    # Use image slots on both sides of a requested change. Inputs may have
    # been typed well before they are executed. Seek past the execution cue
    # as well when the learner asks about the result of the operation.
    targets = list(anchors)
    for center in anchors:
        nearby = sorted(_neighborhood(rows, center))
        if _BEFORE.search(question) and center - 1 in nearby:
            targets.append(center - 1)
        following = [j for j in nearby if j > center and j in effects]
        if following:
            last = following[-1]
            targets.append(last)
            if last > center + 1 and last + 1 in nearby:
                targets.append(last + 1)
        if _AFTER.search(question):
            targets.extend(j for j in nearby if j > center)
        targets.extend(j for j in (center - 1, center + 1) if j in nearby)
    indices = list(dict.fromkeys(targets))[:MAX_FRAMES]
    times = []
    for i in indices:
        start, end = rows[i]["start_ms"], rows[i]["end_ms"]
        # Midpoint of the second half for results, midpoint of the whole
        # cue for setup. This is a seek heuristic, not word alignment.
        times.append((start + 3 * end) // 4 if i in effects else (start + end) // 2)
    return [
        {"tool": "event_search", "times": times, "evidence_ids": [rows[i]["evidence_id"] for i in indices]}
    ]
