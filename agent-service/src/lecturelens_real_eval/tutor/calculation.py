"""Private arithmetic observation for one unambiguous learner-supplied expression."""

import re

from lecturelens_agent.study.examples import check_example

# Match one whole inline expression. Do not extract bare numbers from
# a natural-language quantity or a transcript. Exclude division and powers.
_LITERAL = re.compile(r"(?<!`)`([0-9()+*% \t-]+)`(?!`)")


def calculation(question):
    if "```" in question:
        return None
    matches = _LITERAL.findall(question)
    if len(matches) != 1:
        return None
    literal = matches[0].strip()
    if not re.search(r"[+*%]| - ", literal) or "**" in literal:
        return None
    # The Study subset interpreter bounds the AST, operations and intermediate
    # values. Avoid implicit calls and ambiguous signed remainders. No eval.
    if re.search(r"[)0-9]\s*\(", literal) or ("%" in literal and "-" in literal):
        return None
    result = check_example("value = " + literal)
    if result["status"] == "computed" and (value := result["variables"].get("value")):
        if value["type"] == "int":
            return {"expression": literal, "value": int(value["repr"])}
    return None
