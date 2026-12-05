# -*- coding: utf-8 -*-
"""Sequential and parallel range retrieval used by the turbo API."""

from time import perf_counter

from .aggregator import merge_and_deduplicate
from .engine import run_partition
from .events import scheduler_event
from .metrics import MetricsRecorder
from .models import Partition, WorkerPoolResult
from .partitioner import DEFAULT_MIN_SPLITTABLE_SECONDS, make_static_partitions
from .protocols import Fetcher
from .worker_pool import run_workers


def sequential_fetch_posts(fetcher: Fetcher, head: int, tail: int) -> WorkerPoolResult:
    """Baseline: one single pagination chain, V0 (today's behavior).

    Calls the supplied Fetcher one page at a time for one partition.
    """
    start = perf_counter()
    metrics = MetricsRecorder()

    partition = Partition(partition_id="P1", lower_bound=tail, upper_bound=head + 1)
    scheduler_event("Created 1 partition (sequential baseline)")

    posts = run_partition(fetcher, partition, "Worker-1", metrics)

    unique_posts, duplicate_count = merge_and_deduplicate(posts)
    wall_seconds = perf_counter() - start

    return WorkerPoolResult(
        posts=unique_posts,
        unique_post_count=len(unique_posts),
        duplicate_post_count=duplicate_count,
        total_requests=metrics.total_requests,
        partitions_created=1,
        request_log=metrics.as_dicts(),
        wall_seconds=round(wall_seconds, 4),
        worker_busy_seconds=metrics.worker_busy_seconds,
    )


def parallel_fetch_posts(
    fetcher: Fetcher,
    head: int,
    tail: int,
    *,
    workers: int,
    initial_partitions: int = None,
    enable_dynamic_rebalancing: bool = False,
    min_splittable_seconds: int = DEFAULT_MIN_SPLITTABLE_SECONDS,
) -> WorkerPoolResult:
    """Fetch `[tail, head]` using `workers` concurrent pagination chains.

    Maps directly onto roadmap V0.2/V0.3/V0.4:
        - `initial_partitions == workers` (default): V0.2 Static Time
          Partitioning -- each worker owns exactly one fixed range for
          its whole lifetime.
        - `initial_partitions > workers`: V0.3 Over-partitioning +
          Shared Task Queue -- a worker that finishes its partition
          pulls the next one from the queue instead of exiting.
        - `enable_dynamic_rebalancing=True`: V0.4 -- once the shared
          queue is empty, an idle worker may steal half of the largest
          remaining in-progress partition instead of exiting early.

    Args:
        fetcher: Single-page fetch callable.
        head: Most recent known post timestamp (inclusive).
        tail: Oldest known post timestamp (inclusive).
        workers: Number of concurrent worker threads (user-configurable).
        initial_partitions: Number of time partitions to create
            up-front. Defaults to `workers` (no over-partitioning).
        enable_dynamic_rebalancing: See above.

    Returns:
        WorkerPoolResult with deduplicated, time-sorted posts and
        aggregate metrics.
    """
    if initial_partitions is None:
        initial_partitions = workers

    if initial_partitions < workers:
        raise ValueError(
            "initial_partitions must be >= workers, otherwise some "
            "workers would have no partition to start with"
        )

    start = perf_counter()

    partitions = make_static_partitions(head, tail, initial_partitions)

    raw_posts, metrics, scheduler = run_workers(
        fetcher,
        partitions,
        workers=workers,
        enable_dynamic_rebalancing=enable_dynamic_rebalancing,
        min_splittable_seconds=min_splittable_seconds,
    )

    unique_posts, duplicate_count = merge_and_deduplicate(raw_posts)
    wall_seconds = perf_counter() - start

    total_partitions = initial_partitions + scheduler.split_count

    return WorkerPoolResult(
        posts=unique_posts,
        unique_post_count=len(unique_posts),
        duplicate_post_count=duplicate_count,
        total_requests=metrics.total_requests,
        partitions_created=total_partitions,
        request_log=metrics.as_dicts(),
        wall_seconds=round(wall_seconds, 4),
        worker_busy_seconds=metrics.worker_busy_seconds,
    )
