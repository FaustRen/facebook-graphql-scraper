# -*- coding: utf-8 -*-
"""Select the active partition with the largest unfetched time interval."""

from .models import Partition


def remaining_range_seconds(partition: Partition) -> int:
    """Greedy split-candidate score: how much time range is still unfetched."""
    return partition.remaining_range


def pick_split_candidate(active_partitions) -> "Partition | None":
    """Pick the active partition with the largest remaining range.

    Args:
        active_partitions: Iterable of currently in-progress `Partition`
            objects (status == "running").

    Returns:
        The partition most worth splitting, or None if the list is empty
        or every candidate's remaining range is effectively zero.
    """
    candidates = [p for p in active_partitions if p.status == "running"]

    if not candidates:
        return None

    best = max(candidates, key=remaining_range_seconds)

    if remaining_range_seconds(best) <= 0:
        return None

    return best
