# -*- coding: utf-8 -*-
"""Structured, per-request metrics collection for benchmarking.

Thread safety: `MetricsRecorder.record` is called concurrently from
every worker thread, so all mutation goes through a lock. The recorded
list is only read after all workers have joined.
"""

import threading
from dataclasses import asdict

from .models import RequestLog


class MetricsRecorder:
    """Thread-safe collector of per-request `RequestLog` rows."""

    def __init__(self):
        self._lock = threading.Lock()
        self._rows = []
        self._worker_busy_seconds = {}

    def record(self, row: RequestLog):
        with self._lock:
            self._rows.append(row)
            self._worker_busy_seconds[row.worker_id] = (
                self._worker_busy_seconds.get(row.worker_id, 0.0)
                + row.latency_seconds
            )

    @property
    def rows(self):
        with self._lock:
            return list(self._rows)

    @property
    def total_requests(self) -> int:
        with self._lock:
            return len(self._rows)

    @property
    def worker_busy_seconds(self) -> dict:
        with self._lock:
            return dict(self._worker_busy_seconds)

    def as_dicts(self):
        return [asdict(row) for row in self.rows]
