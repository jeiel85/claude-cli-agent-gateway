import json

from app.services.event_parser import StreamEventParser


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
