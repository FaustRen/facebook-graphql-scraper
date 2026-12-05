# -*- coding: utf-8 -*-
"""Time-range partitioning: static up-front split (V0.2/V0.3) and
runtime split of an in-progress partition (V0.4 dynamic rebalancing).
"""

from .models import Partition


def make_static_partitions(head: int, tail: int, n: int) -> list:
    """Split `[tail, head]` into `n` contiguous, non-overlapping partitions.

    Boundaries are chosen so that:
        - The newest partition's `upper_bound` is `head + 1`, so a post
          with `creation_time == head` is still included despite
          `before_time` being an EXCLUSIVE upper bound.
        - Each partition's `lower_bound` equals the next partition's
          `upper_bound`, so there is no gap and no overlap between
          partitions: partition i covers `[lower_i, upper_i)`.
        - The oldest partition's `lower_bound` is exactly `tail`, so a
          post with `creation_time == tail` is included.

    Args:
        head: Timestamp of the most recent known post (inclusive).
        tail: Timestamp of the oldest known post (inclusive).
        n: Number of partitions to create (n >= 1).

    Returns:
        List of `Partition`, ordered from newest (index 0) to oldest.
    """
    if n < 1:
        raise ValueError("n must be >= 1")

    if head < tail:
        raise ValueError("head must be greater than or equal to tail")

    # Boundaries span [tail, head + 1) split into n equal-width buckets.
    span = (head + 1) - tail
    if n > span:
        raise ValueError("partitions cannot exceed the number of seconds in the range")
    step = span / n

    boundaries = [tail + round(step * i) for i in range(n + 1)]
    boundaries[0] = tail
    boundaries[-1] = head + 1

    partitions = []

    for i in range(n):
        # Index 0 = newest (closest to head), to match the order a real
        # feed is naturally consumed in (most recent first).
        lower_bound = boundaries[n - i - 1]
        upper_bound = boundaries[n - i]

        partitions.append(
            Partition(
                partition_id=f"P{i + 1}",
                lower_bound=lower_bound,
                upper_bound=upper_bound,
            )
        )

    return partitions


DEFAULT_MIN_SPLITTABLE_SECONDS = 3600  # 1 hour: a pragmatic floor, not derived from data density


def split_partition(
    partition: Partition,
    new_partition_id: str,
    *,
    min_splittable_seconds: int = DEFAULT_MIN_SPLITTABLE_SECONDS,
):
    """Split the UNFETCHED remainder of `partition` into two tasks.

    The scheduler holds its lock across both changes. A donor keeps its
    fixed upper bound and cursor even if it already has a request in flight.

    Splitting strategy (greedy, per roadmap V0.4): cut the partition's
    remaining range `[lower_bound, frontier)` at its midpoint. This
    mirrors the roadmap's "Primary / Residual" split (itself inspired by
    Google Dataflow's dynamic work rebalancing): the busy worker keeps
    the newer half and a fresh worker takes the older half.
        - The ORIGINAL ("Primary") partition keeps its existing cursor
          and continues downward, but its `lower_bound` is raised to the
          midpoint -- it will naturally stop there on its next response.
        - A NEW ("Residual") partition is created for `[original
          lower_bound, midpoint)`, with `cursor=None` so it starts a
          fresh, independent chain anchored at the midpoint.

    Returns:
        The new `Partition`, or None if the remaining range is too
        small to split usefully (caller should treat this partition as
        not splittable right now).
    """
    high = partition.frontier if partition.frontier is not None else partition.upper_bound
    low = partition.lower_bound

    remaining = high - low

    # Below this width, splitting produces more pagination overhead
    # (extra cold-start requests) than parallelism benefit. This is a
    # simple fixed floor (roadmap V0.4 explicitly scopes out density
    # estimation / EWMA for a later stage), not a data-density estimate.
    if remaining < max(2, min_splittable_seconds):
        return None

    midpoint = low + remaining // 2

    new_partition = Partition(
        partition_id=new_partition_id,
        lower_bound=low,
        upper_bound=midpoint,
    )

    partition.lower_bound = midpoint

    return new_partition
