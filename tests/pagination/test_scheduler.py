# -*- coding: utf-8 -*-
"""Tests for the shared task queue and dynamic rebalancing logic."""

from fb_graphql_scraper.turbo.pagination.models import Partition
from fb_graphql_scraper.turbo.pagination.scheduler import Scheduler


def _partition(pid, lower, upper, frontier=None, status="running"):
    p = Partition(partition_id=pid, lower_bound=lower, upper_bound=upper)
    p.frontier = frontier
    p.status = status
    return p


def test_scheduler_hands_out_queued_partitions_before_splitting():
    partitions = [_partition("P1", 0, 100), _partition("P2", 100, 200)]
    scheduler = Scheduler(partitions, enable_dynamic_rebalancing=True)

    first = scheduler.get_next_task("Worker-1")
    second = scheduler.get_next_task("Worker-2")

    assert {first.partition_id, second.partition_id} == {"P1", "P2"}


def test_scheduler_returns_none_when_empty_and_rebalancing_disabled():
    scheduler = Scheduler([_partition("P1", 0, 100)], enable_dynamic_rebalancing=False)

    scheduler.get_next_task("Worker-1")  # drains the only partition
    result = scheduler.get_next_task("Worker-2")

    assert result is None


def test_scheduler_splits_active_partition_when_idle_and_queue_empty():
    scheduler = Scheduler(
        [_partition("P1", 0, 100, status="pending")],
        enable_dynamic_rebalancing=True,
        min_splittable_seconds=1,
    )

    owned = scheduler.get_next_task("Worker-1")
    owned.status = "running"
    owned.frontier = 80  # simulate progress: already paged down to 80

    # Worker-2 is idle, queue is empty -- should get a residual split.
    residual = scheduler.get_next_task("Worker-2")

    assert residual is not None
    assert scheduler.split_count == 1
    # The original partition's lower_bound must have been raised.
    assert owned.lower_bound == residual.upper_bound


def test_scheduler_returns_none_when_no_candidate_is_splittable():
    scheduler = Scheduler(
        [_partition("P1", 0, 100, status="pending")],
        enable_dynamic_rebalancing=True,
        min_splittable_seconds=10_000,  # unreachable floor -> never splits
    )

    owned = scheduler.get_next_task("Worker-1")
    owned.status = "running"
    owned.frontier = 99

    result = scheduler.get_next_task("Worker-2")

    assert result is None


def test_mark_done_removes_partition_from_active_set():
    scheduler = Scheduler([_partition("P1", 0, 100, status="pending")])

    owned = scheduler.get_next_task("Worker-1")
    scheduler.mark_done("Worker-1")

    # After mark_done, nothing is tracked as active for Worker-1, so a
    # fresh pull should hit the (now-empty) queue and return None.
    assert scheduler.get_next_task("Worker-1") is None
