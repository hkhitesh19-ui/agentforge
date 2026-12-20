"""A deliberately small, safe expression evaluator for condition nodes.

Python's `eval` would be an arbitrary-code-execution hole in a workflow file
that a user can upload. Instead the expression is parsed with `ast` and only a
whitelist of node types is evaluated:

  - literals (strings, numbers, booleans, None)
  - variable paths such as `input.intent` or `output.score`
  - comparisons: ==, !=, <, <=, >, >=, in, not in
  - boolean operators: and, or, not

Anything else - function calls, imports, comprehensions, lambdas, private
attributes, subscripts - is rejected at compile time.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_ALLOWED_NODE_TYPES: tuple[type[ast.AST], ...] = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.Not,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Name,
    ast.Attribute,
    ast.Constant,
    ast.Load,
)

_COMPARATORS: dict[type[ast.cmpop], Any] = {
    ast.Eq: lambda left, right: left == right,
    ast.NotEq: lambda left, right: left != right,
    ast.Lt: lambda left, right: left < right,
    ast.LtE: lambda left, right: left <= right,
    ast.Gt: lambda left, right: left > right,
    ast.GtE: lambda left, right: left >= right,
    ast.In: lambda left, right: left in right,
    ast.NotIn: lambda left, right: left not in right,
}


class ExpressionError(Exception):
    def __init__(self, message: str, *, code: str = "INVALID_EXPRESSION") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class CompiledExpression:
    source: str
    tree: ast.Expression

    def evaluate(self, variables: Mapping[str, Any]) -> bool:
        value = _evaluate(self.tree.body, variables)
        if not isinstance(value, bool):
            raise ExpressionError(
                "Condition expression must evaluate to a boolean", code="EXPRESSION_NOT_BOOLEAN"
            )
        return value


def compile_expression(source: str) -> CompiledExpression:
    if not source.strip():
        raise ExpressionError("Condition expression is empty")
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError(f"Could not parse expression: {exc.msg}") from exc
    _validate(tree)
    return CompiledExpression(source=source, tree=tree)


def _validate(node: ast.AST) -> None:
    if not isinstance(node, _ALLOWED_NODE_TYPES):
        raise ExpressionError(
            f"Unsupported expression element: {type(node).__name__}", code="UNSAFE_EXPRESSION"
        )
    if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
        raise ExpressionError("Private attributes are not allowed", code="UNSAFE_EXPRESSION")
    for child in ast.iter_child_nodes(node):
        _validate(child)


def _evaluate(node: ast.AST, variables: Mapping[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value

    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise ExpressionError(f"Unknown variable: {node.id}")
        return variables[node.id]

    if isinstance(node, ast.Attribute):
        base = _evaluate(node.value, variables)
        if not isinstance(base, Mapping):
            raise ExpressionError(f"Cannot read '{node.attr}' from a non-object value")
        if node.attr not in base:
            raise ExpressionError(f"Missing field: {node.attr}")
        return base[node.attr]

    if isinstance(node, ast.BoolOp):
        values = [_evaluate(value, variables) for value in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)

    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not _evaluate(node.operand, variables)

    if isinstance(node, ast.Compare):
        left = _evaluate(node.left, variables)
        for operator, comparator in zip(node.ops, node.comparators, strict=True):
            right = _evaluate(comparator, variables)
            try:
                matched = _COMPARATORS[type(operator)](left, right)
            except TypeError as exc:
                raise ExpressionError(
                    f"Cannot compare {type(left).__name__} with {type(right).__name__}"
                ) from exc
            if not matched:
                return False
            left = right
        return True

    raise ExpressionError(
        f"Unsupported expression element: {type(node).__name__}", code="UNSAFE_EXPRESSION"
    )
