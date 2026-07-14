from __future__ import annotations

from app.observability.metrics import Counter, Gauge, Metrics, Observation


def test_counter_accumulates_by_label() -> None:
    counter = Counter()
    counter.inc("a")
    counter.inc("a")
    counter.inc("b", amount=3)
    assert counter.snapshot() == {"a": 2.0, "b": 3.0}


def test_counter_without_label_uses_empty_string_key() -> None:
    counter = Counter()
    counter.inc()
    counter.inc()
    assert counter.snapshot() == {"": 2.0}


def test_gauge_holds_last_set_value() -> None:
    gauge = Gauge()
    gauge.set(5)
    gauge.set(3)
    assert gauge.get() == 3


def test_observation_tracks_count_and_sum() -> None:
    obs = Observation()
    obs.observe(1.5)
    obs.observe(2.5)
    count, total = obs.snapshot()
    assert count == 2
    assert total == 4.0


def test_render_prometheus_text_is_well_formed() -> None:
    m = Metrics()
    m.jobs_created_total.inc()
    m.jobs_failed_total.inc("AGENT_TIMEOUT")
    m.tool_calls_total.inc("Grep")
    m.job_wait_seconds.observe(1.0)
    text = m.render_prometheus_text(queue_depth=2, processes_running=1)

    lines = text.splitlines()
    # Every metric name must appear with both a HELP and a TYPE comment before
    # any sample line - the minimum Prometheus text-exposition contract.
    for name in (
        "jobs_created_total", "jobs_completed_total", "jobs_failed_total",
        "jobs_cancelled_total", "job_queue_depth", "job_wait_seconds",
        "job_run_seconds", "claude_processes_running", "stream_parse_errors_total",
        "output_bytes_total", "tool_calls_total",
    ):
        assert f"# HELP {name} " in text
        assert f"# TYPE {name} " in text

    assert "jobs_created_total 1.0" in lines
    assert 'jobs_failed_total{error_code="AGENT_TIMEOUT"} 1.0' in lines
    assert 'tool_calls_total{tool="Grep"} 1.0' in lines
    assert "job_queue_depth 2" in lines
    assert "claude_processes_running 1" in lines
    assert "job_wait_seconds_count 1" in lines
    assert "job_wait_seconds_sum 1.0" in lines
    # A metric with zero observations still emits a valid zero sample, not a
    # missing line - Prometheus treats an absent series differently from 0.
    assert "job_run_seconds_count 0" in lines
    assert "job_run_seconds_sum 0.0" in lines


def test_render_prometheus_text_escapes_label_values() -> None:
    m = Metrics()
    m.jobs_failed_total.inc('weird"code\nvalue')
    text = m.render_prometheus_text(queue_depth=0, processes_running=0)
    assert 'jobs_failed_total{error_code="weird\\"code\\nvalue"} 1.0' in text
