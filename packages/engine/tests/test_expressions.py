import pytest

from agentforge_engine.compiler.expressions import ExpressionError, compile_expression

VARIABLES = {
    "input": {"intent": "order_status", "count": 3, "tags": ["vip", "urgent"]},
    "output": {"score": 0.9},
}


def evaluate(source: str) -> bool:
    return compile_expression(source).evaluate(VARIABLES)


def test_string_equality() -> None:
    assert evaluate("input.intent == 'order_status'") is True
    assert evaluate("input.intent == 'refund'") is False


def test_numeric_comparison() -> None:
    assert evaluate("output.score > 0.8") is True
    assert evaluate("input.count >= 3") is True
    assert evaluate("input.count < 3") is False


def test_boolean_operators() -> None:
    assert evaluate("input.count > 1 and output.score > 0.5") is True
    assert evaluate("input.count > 10 or input.intent == 'order_status'") is True
    assert evaluate("not input.count > 10") is True


def test_membership() -> None:
    assert evaluate("'vip' in input.tags") is True
    assert evaluate("'basic' not in input.tags") is True


@pytest.mark.parametrize(
    "source",
    [
        "__import__('os').system('echo pwned')",
        "input.__class__",
        "input['intent']",
        "[x for x in input.tags]",
        "lambda: True",
        "len(input.tags) > 0",
        "open('/etc/passwd')",
    ],
)
def test_unsafe_expressions_are_rejected(source: str) -> None:
    with pytest.raises(ExpressionError) as error:
        compile_expression(source)

    assert error.value.code == "UNSAFE_EXPRESSION"


def test_syntax_errors_are_reported() -> None:
    with pytest.raises(ExpressionError) as error:
        compile_expression("input.intent ==")

    assert error.value.code == "INVALID_EXPRESSION"


def test_missing_field_is_reported_at_runtime() -> None:
    expression = compile_expression("input.missing == 'x'")

    with pytest.raises(ExpressionError) as error:
        expression.evaluate(VARIABLES)

    assert "Missing field" in str(error.value)


def test_unknown_variable_is_reported_at_runtime() -> None:
    expression = compile_expression("state.value == 1")

    with pytest.raises(ExpressionError):
        expression.evaluate(VARIABLES)


def test_non_boolean_result_is_rejected() -> None:
    expression = compile_expression("input.intent")

    with pytest.raises(ExpressionError) as error:
        expression.evaluate(VARIABLES)

    assert error.value.code == "EXPRESSION_NOT_BOOLEAN"


def test_incomparable_types_are_reported() -> None:
    expression = compile_expression("input.intent > 3")

    with pytest.raises(ExpressionError):
        expression.evaluate(VARIABLES)
