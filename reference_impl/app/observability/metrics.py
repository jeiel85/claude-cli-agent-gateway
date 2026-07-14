from __future__ import annotations

import threading

# docs/11_OBSERVABILITY_AND_OPERATIONS.md #2. Hand-rolled Prometheus text
# exposition (https://prometheus.io/docs/instrumenting/exposition_formats/)
# instead of adding the `prometheus_client` dependency - this project keeps its
# dependency list deliberately small (see pyproject.toml).


class Counter:
    """A monotonic counter, optionally labeled by a single label value."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._values: dict[str, float] = {}

    def inc(self, label: str = "", *, amount: float = 1.0) -> None:
        with self._lock:
            self._values[label] = self._values.get(label, 0.0) + amount

    def snapshot(self) -> dict[str, float]:
        with self._lock:
            return dict(self._values)


class Gauge:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0.0

    def set(self, value: float) -> None:
        with self._lock:
            self._value = value

    def get(self) -> float:
        with self._lock:
            return self._value


class Observation:
    """A minimal Prometheus summary: count + sum, no quantiles."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._count = 0
        self._sum = 0.0

    def observe(self, value: float) -> None:
        with self._lock:
            self._count += 1
            self._sum += value

    def snapshot(self) -> tuple[int, float]:
        with self._lock:
            return self._count, self._sum


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class Metrics:
    def __init__(self) -> None:
        self.jobs_created_total = Counter()
        self.jobs_completed_total = Counter()
        self.jobs_failed_total = Counter()  # label: error_code
        self.jobs_cancelled_total = Counter()
        self.job_wait_seconds = Observation()
        self.job_run_seconds = Observation()
        self.stream_parse_errors_total = Counter()
        self.output_bytes_total = Counter()
        self.tool_calls_total = Counter()  # label: tool

    def _counter_lines(
        self, name: str, help_text: str, counter: Counter, label_name: str | None
    ) -> list[str]:
        lines = [f"# HELP {name} {help_text}", f"# TYPE {name} counter"]
        snapshot = counter.snapshot()
        if not snapshot:
            lines.append(f"{name} 0")
            return lines
        for label, value in sorted(snapshot.items()):
            if label_name and label:
                lines.append(f'{name}{{{label_name}="{_escape_label(label)}"}} {value}')
            else:
                lines.append(f"{name} {value}")
        return lines

    def _gauge_lines(self, name: str, help_text: str, value: float) -> list[str]:
        return [f"# HELP {name} {help_text}", f"# TYPE {name} gauge", f"{name} {value}"]

    def _summary_lines(self, name: str, help_text: str, obs: Observation) -> list[str]:
        count, total = obs.snapshot()
        return [
            f"# HELP {name} {help_text}",
            f"# TYPE {name} summary",
            f"{name}_count {count}",
            f"{name}_sum {total}",
        ]

    def render_prometheus_text(self, *, queue_depth: int, processes_running: int) -> str:
        lines: list[str] = []
        lines += self._counter_lines(
            "jobs_created_total", "Total jobs created.", self.jobs_created_total, None
        )
        lines += self._counter_lines(
            "jobs_completed_total", "Total jobs completed.", self.jobs_completed_total, None
        )
        lines += self._counter_lines(
            "jobs_failed_total", "Total jobs failed, by error code.",
            self.jobs_failed_total, "error_code",
        )
        lines += self._counter_lines(
            "jobs_cancelled_total", "Total jobs cancelled.", self.jobs_cancelled_total, None
        )
        lines += self._gauge_lines("job_queue_depth", "Current queue depth.", queue_depth)
        lines += self._summary_lines(
            "job_wait_seconds", "Time jobs spent queued before running.", self.job_wait_seconds
        )
        lines += self._summary_lines(
            "job_run_seconds", "Time jobs spent running.", self.job_run_seconds
        )
        lines += self._gauge_lines(
            "claude_processes_running", "Claude CLI subprocesses currently running.",
            processes_running,
        )
        lines += self._counter_lines(
            "stream_parse_errors_total", "Total stream-json parse errors.",
            self.stream_parse_errors_total, None,
        )
        lines += self._counter_lines(
            "output_bytes_total", "Total stdout bytes read from the Claude CLI.",
            self.output_bytes_total, None,
        )
        lines += self._counter_lines(
            "tool_calls_total", "Total tool calls, by tool.", self.tool_calls_total, "tool"
        )
        return "\n".join(lines) + "\n"


# Process-wide singleton: metrics are recorded from job_manager/claude_cli as
# events happen and read back by the /metrics route in app.main.
metrics = Metrics()
