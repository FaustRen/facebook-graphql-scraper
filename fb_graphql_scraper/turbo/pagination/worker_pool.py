# -*- coding: utf-8 -*-
"""Run independent pagination chains in a thread pool and stop scheduling on failure."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Event

from .engine import run_partition
from .metrics import MetricsRecorder
from .partitioner import DEFAULT_MIN_SPLITTABLE_SECONDS
from .protocols import Fetcher
from .scheduler import Scheduler


def _worker_loop(worker_id, fetcher: Fetcher, scheduler: Scheduler, metrics: MetricsRecorder, cancelled):
    collected = []

    while not cancelled.is_set():
        partition = scheduler.get_next_task(worker_id)

        if partition is None:
            break

        try:
            collected.extend(
                run_partition(
                    fetcher,
                    partition,
                    worker_id,
                    metrics,
                    cancelled=cancelled,
                )
            )
        except Exception:
            cancelled.set()
            raise

        scheduler.mark_done(worker_id)

    return collected


def run_workers(
    fetcher: Fetcher,
    partitions,
    *,
    workers: int,
    enable_dynamic_rebalancing: bool = False,
    min_splittable_seconds: int = DEFAULT_MIN_SPLITTABLE_SECONDS,
):
    """Run `workers` threads against the shared `partitions` queue.

    Args:
        fetcher: Single-page fetch callable (see `protocols.Fetcher`).
        partitions: Initial partition list (over-partitioned pool for
            V0.3, or exactly `workers` partitions for V0.2).
        workers: Number of concurrent worker threads. User-configurable,
            never hard-coded by this function.
        enable_dynamic_rebalancing: Enables V0.4 idle-worker splitting.
        min_splittable_seconds: Floor on a partition's remaining time
            range below which dynamic rebalancing will not split it
            further (avoids runaway micro-partitioning).

    Returns:
        Tuple of (raw post dicts from all partitions, MetricsRecorder,
        Scheduler) -- the caller (`strategies.py`) is responsible for
        deduplication/sorting via `aggregator.py`.
    """
    if workers < 1:
        raise ValueError("workers must be >= 1")

    scheduler = Scheduler(
        partitions,
        enable_dynamic_rebalancing=enable_dynamic_rebalancing,
        min_splittable_seconds=min_splittable_seconds,
    )
    metrics = MetricsRecorder()

    cancelled = Event()
    all_posts = []

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="pagination-worker") as pool:
        futures = [
            pool.submit(_worker_loop, f"Worker-{i + 1}", fetcher, scheduler, metrics, cancelled)
            for i in range(workers)
        ]
        for future in as_completed(futures):
            all_posts.extend(future.result())

    return all_posts, metrics, scheduler
