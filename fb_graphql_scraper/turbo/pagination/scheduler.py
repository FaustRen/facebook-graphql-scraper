# -*- coding: utf-8 -*-
"""Thread-safe scheduling of initial partitions and optional dynamic splits.

Each worker owns its cursor and upper bound. The scheduler can raise an active
partition's lower bound and transfer the older interval to an idle worker.
An in-flight page may overlap that interval; the final merge deduplicates by ID.
"""

import threading
from collections import deque

from .estimators import pick_split_candidate
from .events import scheduler_event
from .partitioner import DEFAULT_MIN_SPLITTABLE_SECONDS, split_partition


class Scheduler:
    """Thread-safe partition queue with optional dynamic rebalancing.

    Args:
        partitions: Initial list of `Partition` tasks (the "over
            partitioned" pool from V0.3).
        enable_dynamic_rebalancing: If True, when the queue is empty but
            some partitions are still actively being fetched, attempt to
            split the largest remaining one instead of letting idle
            workers exit (V0.4).
        min_splittable_seconds: Floor below which a partition's
            remaining range is considered not worth splitting further.
    """

    def __init__(
        self,
        partitions,
        *,
        enable_dynamic_rebalancing: bool = False,
        min_splittable_seconds: int = DEFAULT_MIN_SPLITTABLE_SECONDS,
    ):
        self._lock = threading.Lock()
        self._queue = deque(partitions)
        self._active = {}  # worker_id -> Partition currently running
        self._next_split_index = len(partitions) + 1
        self._enable_dynamic_rebalancing = enable_dynamic_rebalancing
        self._min_splittable_seconds = min_splittable_seconds
        self._split_count = 0

        scheduler_event(f"Created {len(partitions)} partitions")

    def get_next_task(self, worker_id: str):
        """Return the next `Partition` for `worker_id`, or None if done.

        May trigger a dynamic split as a last resort before giving up,
        when `enable_dynamic_rebalancing` is set.
        """
        with self._lock:
            self._active.pop(worker_id, None)

            if self._queue:
                partition = self._queue.popleft()
                self._active[worker_id] = partition
                return partition

            if self._enable_dynamic_rebalancing:
                scheduler_event(f"{worker_id} is idle")

                candidate = pick_split_candidate(self._active.values())

                if candidate is not None:
                    new_id = f"P{self._next_split_index}"
                    self._next_split_index += 1

                    scheduler_event(f"Splitting remaining partition {candidate.partition_id}")

                    new_partition = split_partition(
                        candidate,
                        new_id,
                        min_splittable_seconds=self._min_splittable_seconds,
                    )

                    if new_partition is not None:
                        self._split_count += 1
                        self._active[worker_id] = new_partition
                        scheduler_event(
                            f"{worker_id} assigned residual partition {new_partition.partition_id}"
                        )
                        return new_partition

            return None

    def mark_done(self, worker_id: str):
        with self._lock:
            self._active.pop(worker_id, None)

    @property
    def split_count(self) -> int:
        with self._lock:
            return self._split_count
