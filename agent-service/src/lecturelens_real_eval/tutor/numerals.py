"""Check transcriptions against the learner's literal digits, never an earlier model answer."""

import re

_BINARY = re.compile(r"二[進进]制|二[進进]位|\bbinary\b|0[bB][01]", re.I)
_BASES = {
    3: re.compile(r"八[進进]制|八[進进]位|\boctal\b", re.I),
    4: re.compile(r"十六[進进]制|十六[進进]位|\bhex(?:adecimal)?\b", re.I),
}
_BITS = re.compile(r"(?<![A-Za-z0-9_.])(?:0[bB])?([01]+)(?![A-Za-z0-9_]|\.\d)")
_GROUPS = re.compile(r"(?<![A-Za-z0-9_.])(?:0[bB])?[01]+(?:[ \t]+[01]+)+(?![A-Za-z0-9_]|\.\d)")
_HINT = re.compile(r"提示|别.{0,3}答案|不要.{0,3}答案|練習|练习|\bhint\b|no answer", re.I)


def _context(text):
    bases = [width for width, pattern in _BASES.items() if pattern.search(text)]
    if _BINARY.search(text) and len(bases) == 1:
        return bases[0]
    return None


def _inputs(text, width):
    # Only group whole, unspaced bit strings. Isolated digits often describe
    # a padding operation or a positional weight, not a new operand.
    return dict.fromkeys(m[1] for m in _BITS.finditer(_GROUPS.sub(" ", text)) if len(m[1]) >= width)


def _groups(bits, width):
    padded = bits.zfill(len(bits) + (-len(bits) % width))
    return [padded[i : i + width] for i in range(0, len(padded), width)]


def wants_hint(question):
    return bool(
        _HINT.search(question)
        or re.search(r"引导|引導|别说|不要说|别揭|先别|考我|[?？]只问|withhold|do not reveal", question, re.I)
    )


def conversions(question, dialogue):
    """Arithmetic working for full explanations only. Supply no new evidence addresses."""
    if _HINT.search(question):
        return []
    width = _context(question)
    if not width and dialogue and not any(p.search(question) for p in _BASES.values()):
        width = _context(dialogue[-1]["question"] + "\n" + question)
    if not width:
        return []
    result = []
    for bits in _inputs(question, width):
        groups = _groups(bits, width)
        digits = [format(int(group, 2), "x") for group in groups]
        result.append(dict(bits=bits, groups=groups, base=2**width, digits=digits, numeral="".join(digits)))
    return result


def conflicting_result(text, working):
    """Only an unambiguous, explicitly prefixed result can contradict a conversion."""
    if not working:
        return False
    base = working[0]["base"]
    expected = {row["numeral"].lstrip("0") for row in working}
    if len(expected) != 1:
        return False
    pattern = r"0x([0-9a-f]+)" if base == 16 else r"0o([0-7]+)"
    return any(
        match[1].lower().lstrip("0") not in expected
        for match in re.finditer(r"(?<![A-Za-z0-9_])" + pattern + r"(?![A-Za-z0-9_])", text, re.I)
    )


def check_history(dialogue, working):
    # Retain the original question and its method links. A wrong worked example
    # must not become the executable example for the next turn.
    for exchange in dialogue:
        prior = conversions(exchange["question"], [])
        if len(prior) != 1 or prior[0] not in working:
            continue
        blocks = [result for point in exchange["answer"] for result in answer_blocks(point["text"])]
        if len(blocks) == 1 and conflicting_result(blocks[0], prior):
            exchange["calculation_conflict"] = True
            for point in exchange["answer"]:
                point["text"] = ""


def answer_blocks(text):
    return re.findall(r"```(?:text)?\s*(0[xXoO][0-9a-fA-F]+)\s*```", text)


def transcription(task, work):
    """Locate a discrepancy for coaching without supplying any corrected digits."""
    width = _context(task)
    if not width:
        return None
    inputs = _inputs(task, width)
    if len(inputs) != 1:
        return None
    bits = next(iter(inputs))
    groups = _groups(bits, width)
    matches = list(_GROUPS.finditer(work))
    if len(matches) == 1:
        match = matches[0]
        written = match[0].removeprefix("0b").removeprefix("0B").split()
        # Unrelated examples or sequences of a different length are ambiguous.
        if len(written) != len(groups) or not len(bits) <= len("".join(written)) <= width * len(groups):
            return None
        for index, (given, expected) in enumerate(zip(reversed(written), reversed(groups), strict=True)):
            if index == len(groups) - 1 and len(given) <= width:
                given = given.zfill(width)
            if given != expected:
                return {"written": match[0], "first_mismatch_from_right": index + 1}
    return None
