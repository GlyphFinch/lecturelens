"""Private arithmetic observation for one unambiguous learner-supplied expression."""

import ast
import re

from lecturelens_agent.study.examples import ExampleLimit, Interpreter, UnsupportedExample, check_example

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


class _ExactArithmetic(Interpreter):
    """Use the Study operation and magnitude limits even for intermediate quotients."""

    def expression(self, node, local):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            self.tick()
            left = self.expression(node.left, local)
            right = self.expression(node.right, local)
            quotient, remainder = divmod(left, right)
            if remainder:
                raise UnsupportedExample()
            return self.bounded(quotient)
        return super().expression(node, local)


def compute(expression):
    literal = expression.strip()
    if not re.fullmatch(r"[0-9()+*/% -]+", literal) or "**" in literal or "//" in literal:
        return None
    if "%" in literal and "-" in literal:
        return None
    try:
        node = ast.parse(literal, mode="eval").body
        if any(isinstance(child, (ast.Call, ast.Tuple)) for child in ast.walk(node)):
            return None
        value = _ExactArithmetic().expression(node, {})
    except (ExampleLimit, UnsupportedExample, ArithmeticError, SyntaxError, ValueError, RecursionError):
        return None
    if type(value) is int and isinstance(node, ast.BinOp):
        return {"expression": literal, "value": value}
    return None
