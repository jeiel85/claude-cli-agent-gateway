import json

from app.services.event_parser import StreamEventParser, redact


def test_result_event() -> None:
    parser = StreamEventParser()
    line = json.dumps({"type": "result", "is_error": False, "result": "ok"}).encode()
    raw, events = parser.parse_line(line)
    assert raw is not None
    assert events[0].type == "job.completed"
    assert events[0].payload["result"] == "ok"


def test_non_json_does_not_crash() -> None:
    parser = StreamEventParser()
    raw, events = parser.parse_line(b"not-json\n")
    assert raw is None
    assert events[0].payload["code"] == "NON_JSON_STDOUT"


def test_unknown_event_type_is_ignored_without_crashing() -> None:
    parser = StreamEventParser()
    line = json.dumps({"type": "system", "subtype": "init", "session_id": "abc"}).encode()
    raw, events = parser.parse_line(line)
    assert raw is not None
    assert events == []


def test_error_result_emits_job_failed_not_warning() -> None:
    parser = StreamEventParser()
    line = json.dumps({
        "type": "result", "is_error": True, "subtype": "error_max_turns",
        "result": "stopped: max turns reached",
    }).encode()
    _, events = parser.parse_line(line)
    assert events[0].type == "job.failed"
    assert events[0].payload["code"] == "error_max_turns"


def test_tool_use_then_tool_result_emits_started_and_finished() -> None:
    parser = StreamEventParser()
    started_line = json.dumps({
        "type": "assistant",
        "message": {"content": [
            {"type": "tool_use", "id": "toolu_1", "name": "Grep", "input": {"pattern": "PrintReceipt"}},
        ]},
    }).encode()
    _, started_events = parser.parse_line(started_line)
    assert started_events[0].type == "tool.started"
    assert started_events[0].payload["tool"] == "Grep"

    finished_line = json.dumps({
        "type": "user",
        "message": {"content": [
            {"type": "tool_result", "tool_use_id": "toolu_1", "is_error": False, "content": "3 matches"},
        ]},
    }).encode()
    _, finished_events = parser.parse_line(finished_line)
    assert finished_events[0].type == "tool.finished"
    assert finished_events[0].payload == {"tool": "Grep", "is_error": False}


def test_tool_result_with_unknown_tool_use_id_defaults_gracefully() -> None:
    parser = StreamEventParser()
    line = json.dumps({
        "type": "user",
        "message": {"content": [
            {"type": "tool_result", "tool_use_id": "never-seen", "is_error": True},
        ]},
    }).encode()
    _, events = parser.parse_line(line)
    assert events[0].payload == {"tool": "unknown", "is_error": True}


def test_redact_masks_common_secret_shapes() -> None:
    text = "found key AKIAABCDEFGHIJKLMNOP and token sk-abcdefghijklmnopqrstuvwx in file"
    redacted = redact(text)
    assert "AKIAABCDEFGHIJKLMNOP" not in redacted
    assert "sk-abcdefghijklmnopqrstuvwx" not in redacted
    assert "[REDACTED]" in redacted


def test_assistant_message_text_is_redacted() -> None:
    parser = StreamEventParser()
    line = json.dumps({
        "type": "assistant",
        "message": {"content": [
            {"type": "text", "text": "the api_key: 'abcdef1234567890zzzz' was found"},
        ]},
    }).encode()
    _, events = parser.parse_line(line)
    assert "abcdef1234567890zzzz" not in events[0].payload["markdown"]
