# -*- coding: utf-8 -*-
"""Follow one cursor chain at a fixed upper bound. The oldest timestamp on
the raw page determines whether the chain has crossed its lower boundary.
A short page can still have a successor. Distinct posts can share a timestamp.
"""

from .events import request_event, worker_event
from .models import Partition, RequestLog
from .protocols import Fetcher


def run_partition(
    fetcher: Fetcher,
    partition: Partition,
    worker_id: str,
    metrics,
    *,
    cancelled=None,
):
    """Run one partition's pagination chain to completion (or error).

    Args:
        fetcher: Single-page fetch callable.
        partition: Partition to fetch; mutated in place (cursor,
            frontier, request_count, fetched_posts, status).
        worker_id: Owning worker's id, for logging/metrics only.
        metrics: `metrics.MetricsRecorder` to append per-request rows to.
        cancelled: An optional event set when another worker fails.

    Returns:
        List of raw post dicts collected by THIS partition (may include
        posts the caller still needs to range-check if `lower_bound` was
        updated concurrently by a rebalance -- see note below).
    """
    collected = []
    seen_cursors = {partition.cursor} if partition.cursor is not None else set()
    partition.status = "running"
    partition.owner_worker_id = worker_id

    worker_event(worker_id, f"Started partition {partition.partition_id}")

    while True:
        if cancelled is not None and cancelled.is_set():
            partition.status = "cancelled"
            break
        result = fetcher(before_time=partition.upper_bound, cursor=partition.cursor)

        partition.request_count += 1

        valid_posts = []
        anomalies = 0

        # `page_timestamps` tracks how deep (old) this chain's cursor has
        # paged, REGARDLESS of whether a post ends up accepted. This must
        # be computed from the raw page, not from `valid_posts`: filtering
        # by `lower_bound` before computing frontier would make frontier
        # mathematically unable to ever fall below lower_bound, which
        # would make the boundary-crossing check below dead code.
        page_timestamps = []

        for post in result.posts:
            creation_time = post.get("creation_time")

            if creation_time is None:
                anomalies += 1
                continue

            if creation_time >= partition.upper_bound:
                # Should be impossible given an exclusive before_time;
                # treat as a boundary-semantics anomaly rather than data.
                anomalies += 1
                continue

            page_timestamps.append(creation_time)

            if creation_time < partition.lower_bound:
                # Belongs to a sibling partition (or to the range handed
                # off during a dynamic split). Drop it here; whichever
                # partition actually owns that range will fetch it via
                # its own chain.
                continue

            valid_posts.append(post)

        collected.extend(valid_posts)
        partition.fetched_posts += len(valid_posts)

        if page_timestamps:
            page_min = min(page_timestamps)
            partition.frontier = (
                page_min
                if partition.frontier is None
                else min(partition.frontier, page_min)
            )

        request_event(
            worker_id,
            partition.partition_id,
            latency_seconds=result.request_seconds,
            posts_received=len(result.posts),
            valid_posts=len(valid_posts),
            frontier=partition.frontier,
            status="running",
        )

        metrics.record(
            RequestLog(
                worker_id=worker_id,
                partition_id=partition.partition_id,
                lower_bound=partition.lower_bound,
                upper_bound=partition.upper_bound,
                latency_seconds=result.request_seconds,
                posts_received=len(result.posts),
                valid_posts=len(valid_posts),
                frontier=partition.frontier,
                status="running",
            )
        )

        if result.errors:
            partition.status = "error"
            worker_event(
                worker_id,
                f"Partition {partition.partition_id} ERROR: {result.errors}",
            )
            break

        if partition.frontier is not None and partition.frontier < partition.lower_bound:
            # We've paged past our lower bound -- our slice is fully
            # covered, regardless of what has_next_page says.
            partition.status = "completed"
            break

        if not result.has_next_page or not result.next_cursor:
            partition.status = "completed"
            break

        if result.next_cursor in seen_cursors:
            raise ValueError(f"Pagination cursor repeated in {partition.partition_id}")
        seen_cursors.add(result.next_cursor)
        partition.cursor = result.next_cursor

    worker_event(
        worker_id,
        f"Partition {partition.partition_id} finished "
        f"({partition.fetched_posts} posts, {partition.request_count} requests, "
        f"status={partition.status})",
    )

    return collected
