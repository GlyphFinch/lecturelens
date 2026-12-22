"""Use multilingual retrieval hints without making them lesson evidence."""

import math
import re
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict

from lecturelens_agent.study.errors import StudyError

from .light_retrieval import MAX_CONTEXT, MAX_QUERIES, targeted_queries

# Overlapping Han bigrams distinguish a compound from a match on just one
# common character. Keep identifiers and non-Han words intact.
_HAN = r"\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af"
_WORDS = re.compile(rf"([{_HAN}]+)|([^\W{_HAN}]+)")
_OPTICAL_SPACE = re.compile(rf"(?<=[{_HAN}])[ \t\u3000]+(?=[{_HAN}])")
_REQUEST = re.compile(
    r"哪|什么|什麼|怎么|怎麼|为何|為何|为什么|為什麼|如何|是否|不同|相比|区别|區別|能否|几次|幾次"
    r"|多少|吗|嗎|怎样|怎樣|对照|對照|各自|分别|分別"
    r"|\b(?:wh\w+|how|is|does|did|are|can|could|explain|contrast|compare)\b",
    re.IGNORECASE,
)
_ONE_PAGE = re.compile(
    r"(?:哪|这|這|那|同)(?:一|张|張|个|個)?(?:页|頁|张幻灯片|張投影片|幻灯片|投影片|屏幕|螢幕|画面|畫面)"
    r"|\b(?:this|that|which|same|the) (?:slide|page|screen)\b",
    re.I,
)
_CHANGE = re.compile(
    r"前后|前後|对照|對照|比较|比較|对比|對比|变化|變化|两(?:页|张|个画面)|兩(?:頁|張|個畫面)"
    r"|另[一外]|接下来|接下來|之[前后後]|[上下]一[页頁]"
    r"|\b(?:before|after|compare|contrast|both|two slides|next|previous|chang\w*)\b",
    re.I,
)


def course_queries(question):
    """Keep the subject with its question, especially across a Chinese comma."""
    standard = targeted_queries(question)
    full = standard[0]
    parts = [part.strip(" \n\r\t，,。.") for part in re.split(r"[?？;；]", full) if _REQUEST.search(part)]
    if len(parts) < 2:
        return standard
    return list(dict.fromkeys([full, *parts]))[:MAX_QUERIES]


def terms(text):
    result = set()
    for han, word in _WORDS.findall(unicodedata.normalize("NFKC", text).casefold()):
        if len(han) > 1:
            result.update(han[i : i + 2] for i in range(len(han) - 1))
        else:
            result.add(word or han)
    return result


def align(rows, hints):
    """Translations need an unambiguous interval. OCR points only locate a nearby cue."""
    intervals = defaultdict(list)
    starts = []
    for row in rows:
        intervals[row["start_ms"], row["end_ms"]].append(row["evidence_id"])
        starts.append(row["start_ms"])
    aliases = defaultdict(set)
    for hint in hints:
        start, end = hint["start_ms"], hint["end_ms"]
        source = hint["source_type"]
        if source not in {"SUBTITLE_TRANSLATION", "OCR"} or not 0 <= start <= end:
            raise StudyError("TUTOR_CITATION_MISMATCH")
        if source == "OCR":
            i = bisect_right(starts, start) - 1
            if i < 0 or start >= rows[i]["end_ms"]:
                continue
            end, start = rows[i]["end_ms"], starts[i]
        matches = intervals.get((start, end), [])
        if len(matches) == 1:
            value = hint["text"]
            aliases[matches[0]].add(_OPTICAL_SPACE.sub("", value) if source == "OCR" else value)
    return aliases


def _rank(documents, queries):
    frequencies = Counter()
    for words in documents.values():
        frequencies.update(words)
    for i, query in enumerate(queries):
        wanted = terms(query)
        weight = {word: math.log((len(documents) + 1) / (1 + frequencies[word])) for word in wanted}
        evidence = {}
        for key, words in documents.items():
            matches = wanted.intersection(words)
            score = math.fsum(weight[word] for word in matches)
            if len(documents) == 1 and matches:
                score = len(matches)
            if score > 0:
                evidence[key] = score
        if evidence:
            yield i, sorted(evidence, key=evidence.get, reverse=True)[:MAX_CONTEXT]


def aligned_search(rows, aliases, queries):
    """Each cue votes at most once for a word, regardless of translation or OCR repetition."""
    documents = {}
    for row in rows:
        eid = row["evidence_id"]
        words = terms(row["text"])
        for hint in aliases.get(eid, ()):
            words.update(terms(hint))
        documents[eid] = words
    for i, rank in _rank(documents, queries):
        yield {"tool": "aligned_search", "query_index": i, "evidence_ids": rank}


def _spoken_clues(rows, documents, wanted, best):
    """Recover distinctive descriptions when several slides share a generic title."""
    speech = {
        row["evidence_id"]: terms(row["text"]) & wanted for row in rows if row["source_type"] == "SUBTITLE"
    }
    if not speech:
        return []
    # Score both modalities on the same scale. A common title must not
    # suppress all speech, nor a mere mention displace a matching capture.
    frequencies = Counter(term for doc in documents.values() for term in doc & wanted)
    frequencies.update(term for doc in speech.values() for term in doc)
    count = len(speech) + len(documents)
    weights = {term: math.log((count + 1) / (freq + 1)) for term, freq in frequencies.items()}

    def score(words):
        return math.fsum(weights[word] for word in words)

    alternatives = []
    baseline = score(best)
    covered = best.copy()
    for eid in sorted(speech, key=lambda key: score(speech[key]), reverse=True):
        words = speech[eid]
        if score(words) <= baseline:
            break
        if words - covered:
            alternatives.append(eid)
            covered.update(words)
    return alternatives


def screen_search(screens, queries, *, speech=()):
    """A fleeting menu can disappear before the midpoint of its matching caption."""
    documents = {ms: terms(_OPTICAL_SPACE.sub("", text)) for ms, text in sorted(screens.items())}
    question = queries[0] if queries else ""
    if _ONE_PAGE.search(question) and not _CHANGE.search(question):
        # One page can share a subject (e.g. a variable) with the next exercise.
        # Do not append that exercise if every one of its hits is already on
        # the better match. Keep ties and alternatives with different clues.
        wanted = terms(question)
        for _, rank in _rank(documents, [question]):
            best = documents[rank[0]] & wanted
            times = [ms for ms in rank if not (documents[ms] & wanted) < best]
            hit = {"tool": "screen_search", "times": times, "single_page": True}
            if clues := _spoken_clues(speech, documents, wanted, best):
                hit["spoken_clues"] = clues
            yield hit
        return
    for _, rank in _rank(documents, queries):
        yield {"tool": "screen_search", "times": rank}
