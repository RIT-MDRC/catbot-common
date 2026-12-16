"""clear_timeout_reason only; the ScriptRunner integration test
stays with the Pi entry package, which owns scripts.py.
"""

from types import SimpleNamespace

from catbot_supervisor.script_errors import ERROR_FIELDS, clear_timeout_reason


def state(**updates):
    return SimpleNamespace(
        **{**dict.fromkeys(ERROR_FIELDS, 0), "heartbeat_available": True, **updates}
    )


def test_missing_stale_and_already_cleared_feedback_have_distinct_messages():
    assert "No fresh /body/state/error" in clear_timeout_reason({}, ("a",), 3, False)
    assert "a: missing motor status" in clear_timeout_reason({}, ("a",), 3, True)
    assert "latest report has no blocking axis faults" in clear_timeout_reason(
        {"a": state()}, ("a",), 3, True
    )


def test_undecoded_flags_keep_numeric_value_and_selection_is_respected():
    body = {"a": state(axis_error_flags=256), "b": state(axis_error_flags=8192)}
    message = clear_timeout_reason(body, ("a",), 3, True)
    assert "axis=256 [UNDECODED]" in message
    assert "b:" not in message
