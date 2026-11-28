"""Deterministic arithmetic for the agent.

The model can find 155,916.86 and 162,211.95, write the growth formula with
both of them, and still state 8.32% where the arithmetic gives 4.04%. That is
not a retrieval failure and no prompt wording fixes it reliably, so derived
numbers go through this tool instead of through prose.
"""

from __future__ import annotations

import ast
import operator
from typing import Any

_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

MAX_EXPRESSION = 500
MAX_EXPONENT = 100


def _evaluate(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        left = _evaluate(node.left)
        right = _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"exponent above {MAX_EXPONENT} is not accepted")
        return _OPERATORS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_evaluate(node.operand))
    raise ValueError("only numbers and + - * / % ** are allowed")


def calculate(expression: str) -> dict[str, Any]:
    """Evaluate an arithmetic expression exactly, without names or calls.

    Use this for every growth rate, margin or ratio computed from figures the
    other tools returned. Pass a plain expression such as
    ``(162211.95 - 155916.86) / 155916.86 * 100``; the result is a number, not
    a rounded sentence.
    """
    text = (expression or "").strip()
    if not text:
        return {"error": "empty expression"}
    if len(text) > MAX_EXPRESSION:
        return {"error": f"expression longer than {MAX_EXPRESSION} characters"}

    try:
        value = _evaluate(ast.parse(text, mode="eval"))
    except Exception as exc:  # noqa: BLE001 - the model needs the reason
        return {"error": f"{type(exc).__name__}: {exc}"}

    if value != value or value in {float("inf"), float("-inf")}:
        return {"error": "result is not a finite number"}
    return {"expression": text, "value": round(value, 6)}
