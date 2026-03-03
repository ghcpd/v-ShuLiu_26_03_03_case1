"""
Tests for transaction span data being included in contexts.trace.data.

Functional tests verify the runtime serialization behavior of the Transaction class.
Meta-tests verify code quality requirements (docstring, type annotation, CHANGELOG).

Run with:
    pytest tests/tracing/test_transaction_trace_data.py -v
"""
import ast
import re
from pathlib import Path

import pytest

import sentry_sdk
from sentry_sdk import start_span, start_transaction
from sentry_sdk.tracing import Transaction


# ---------------------------------------------------------------------------
# Functional tests
# ---------------------------------------------------------------------------


def test_transaction_data_in_trace_context_basic(sentry_init, capture_events):
    """Data set on a transaction via set_data() must appear in contexts.trace.data."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="my-transaction") as tx:
        tx.set_data("key1", "value1")

    assert len(events) == 1
    transaction = events[0]
    assert "trace" in transaction["contexts"]
    trace_ctx = transaction["contexts"]["trace"]
    assert "data" in trace_ctx, (
        "contexts.trace.data must exist when set_data() is called on the transaction"
    )
    assert trace_ctx["data"]["key1"] == "value1"


def test_transaction_data_not_at_top_level(sentry_init, capture_events):
    """Transaction data must live in contexts.trace.data, NOT at the top-level data key."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="my-transaction") as tx:
        tx.set_data("mykey", "myvalue")

    transaction = events[0]
    assert "mykey" not in transaction.get("data", {}), (
        "Transaction data must not appear in the top-level transaction.data field"
    )
    assert transaction["contexts"]["trace"]["data"]["mykey"] == "myvalue"


def test_transaction_data_multiple_keys(sentry_init, capture_events):
    """All keys set on a transaction must appear in contexts.trace.data."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="multi-key-tx") as tx:
        tx.set_data("a", 1)
        tx.set_data("b", "hello")
        tx.set_data("c", [1, 2, 3])
        tx.set_data("d", {"nested": True})

    trace_data = events[0]["contexts"]["trace"]["data"]
    assert trace_data["a"] == 1
    assert trace_data["b"] == "hello"
    assert trace_data["c"] == [1, 2, 3]
    assert trace_data["d"] == {"nested": True}


def test_transaction_no_data_does_not_raise(sentry_init, capture_events):
    """A transaction with no set_data() calls must not crash and trace context remains valid."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="empty-data-tx"):
        pass

    transaction = events[0]
    assert "trace" in transaction["contexts"]
    trace_ctx = transaction["contexts"]["trace"]
    # Core fields must still be present
    assert "trace_id" in trace_ctx
    assert "span_id" in trace_ctx


def test_transaction_data_isolated_from_child_span(sentry_init, capture_events):
    """Transaction's contexts.trace.data must only contain transaction-level data."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="parent") as tx:
        tx.set_data("tx_key", "tx_value")
        with start_span(op="child") as span:
            span.set_data("span_key", "span_value")

    transaction = events[0]
    trace_data = transaction["contexts"]["trace"]["data"]
    assert "tx_key" in trace_data
    assert trace_data["tx_key"] == "tx_value"
    assert "span_key" not in trace_data, (
        "Child span data must not appear in the transaction's contexts.trace.data"
    )


def test_child_span_data_in_span_data_field(sentry_init, capture_events):
    """Child span data must appear in spans[].data, not in contexts.trace.data."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="parent"):
        with start_span(op="child") as span:
            span.set_data("span_only", "value")

    transaction = events[0]
    assert len(transaction["spans"]) == 1
    span = transaction["spans"][0]
    assert span["data"]["span_only"] == "value"
    assert "contexts" not in span, "Spans must not have a contexts field"


def test_transaction_trace_context_core_fields_preserved(sentry_init, capture_events):
    """Adding data must not displace core fields (trace_id, span_id, op) in trace context."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="core-fields-tx", op="test.op") as tx:
        tx.set_data("extra", "value")

    trace_ctx = events[0]["contexts"]["trace"]
    assert "trace_id" in trace_ctx
    assert "span_id" in trace_ctx
    assert trace_ctx.get("op") == "test.op"
    assert trace_ctx["data"]["extra"] == "value"


def test_transaction_data_overwrite(sentry_init, capture_events):
    """A later set_data() call for the same key must overwrite the earlier value."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="overwrite-tx") as tx:
        tx.set_data("mykey", "first")
        tx.set_data("mykey", "second")

    trace_data = events[0]["contexts"]["trace"]["data"]
    assert trace_data["mykey"] == "second"


def test_transaction_data_set_before_and_after_span(sentry_init, capture_events):
    """Transaction data set both before and after a child span must all appear in trace context."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="around-span") as tx:
        tx.set_data("before", "yes")
        with start_span(op="inner"):
            pass
        tx.set_data("after", "also-yes")

    trace_data = events[0]["contexts"]["trace"]["data"]
    assert trace_data["before"] == "yes"
    assert trace_data["after"] == "also-yes"


def test_transaction_data_integer_and_bool_values(sentry_init, capture_events):
    """Transaction data supports integer, float, and boolean values."""
    sentry_init(traces_sample_rate=1.0)
    events = capture_events()

    with start_transaction(name="typed-values") as tx:
        tx.set_data("count", 42)
        tx.set_data("ratio", 0.75)
        tx.set_data("flag", True)

    trace_data = events[0]["contexts"]["trace"]["data"]
    assert trace_data["count"] == 42
    assert trace_data["ratio"] == pytest.approx(0.75)
    assert trace_data["flag"] is True


# ---------------------------------------------------------------------------
# Meta checks: CHANGELOG, docstring, type annotation
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_changelog_mentions_transaction_trace_data():
    """CHANGELOG.md must include a line describing transaction data in trace context.

    The entry must appear on a single line that simultaneously
    mentions the transaction/span data concept AND the trace context destination.
    """
    changelog_path = REPO_ROOT / "CHANGELOG.md"
    assert changelog_path.exists(), "CHANGELOG.md not found"
    lines = changelog_path.read_text(encoding="utf-8").splitlines()
    # Each pattern must match a SINGLE changelog line so it can't accidentally
    # match across unrelated entries.
    line_patterns = [
        # "transaction" + "trace" + "data" on one line
        r"(?=.*\btransaction\b)(?=.*\btrace\b)(?=.*\bdata\b)",
        # "contexts.trace.data" or "context.trace.data" on one line
        r"contexts?\.trace\.data",
        # "span data" next to "trace context" on one line
        r"(?=.*span\s+data)(?=.*trace\s+context)",
    ]
    matched = any(
        re.search(p, line, re.IGNORECASE)
        for line in lines
        for p in line_patterns
    )
    assert matched, (
        "CHANGELOG.md must contain a line that describes the new behavior: "
        "transaction/span data being emitted inside contexts.trace.data. "
        "Add an entry under the current (latest) version section."
    )


def _get_transaction_method(method_name: str):
    """Parse tracing.py and return the AST node for Transaction.<method_name>, or None."""
    tracing_src = REPO_ROOT / "sentry_sdk" / "tracing.py"
    assert tracing_src.exists(), "sentry_sdk/tracing.py not found"
    source = tracing_src.read_text(encoding="utf-8")
    tree = ast.parse(source)

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Transaction":
            for child in ast.walk(node):
                if isinstance(child, ast.FunctionDef) and child.name == method_name:
                    return child
    return None


def test_get_trace_context_exists_on_transaction():
    """Transaction must have a get_trace_context() method to emit data in the trace context."""
    method = _get_transaction_method("get_trace_context")
    assert method is not None, (
        "Transaction.get_trace_context() not found in sentry_sdk/tracing.py. "
        "Implement this method so that transaction data is included in contexts.trace.data."
    )


def test_get_trace_context_has_docstring():
    """Transaction.get_trace_context() must have a descriptive docstring."""
    method = _get_transaction_method("get_trace_context")
    assert method is not None, (
        "Transaction.get_trace_context() not found. Implement it first."
    )
    docstring = ast.get_docstring(method)
    assert docstring, (
        "Transaction.get_trace_context() must have a docstring explaining that it "
        "includes transaction data in the returned trace context dict."
    )


def test_get_trace_context_has_return_type_annotation():
    """Transaction.get_trace_context() must declare a return type annotation."""
    method = _get_transaction_method("get_trace_context")
    assert method is not None, (
        "Transaction.get_trace_context() not found. Implement it first."
    )
    assert method.returns is not None, (
        "Transaction.get_trace_context() must have a return type annotation "
        "(e.g. -> Dict[str, Any])."
    )
