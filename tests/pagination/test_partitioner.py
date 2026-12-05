# -*- coding: utf-8 -*-
"""Tests for static partitioning boundaries and dynamic split correctness."""

from fb_graphql_scraper.turbo.pagination.models import Partition
from fb_graphql_scraper.turbo.pagination.partitioner import make_static_partitions, split_partition


def test_static_partitions_cover_full_range_without_gap_or_overlap():
    head, tail = 1_000_000, 900_000
    partitions = make_static_partitions(head, tail, n=4)

    assert len(partitions) == 4

    # Newest partition's upper bound must be head + 1 (inclusive of head
    # despite before_time being an exclusive upper bound).
    assert partitions[0].upper_bound == head + 1

    # Oldest partition's lower bound must be exactly tail (inclusive).
    assert partitions[-1].lower_bound == tail

    # No gap, no overlap: each partition's lower_bound must equal the
    # next (older) partition's upper_bound.
    for i in range(len(partitions) - 1):
        assert partitions[i].lower_bound == partitions[i + 1].upper_bound


def test_static_partitions_single_partition_spans_full_range():
    head, tail = 1_000_000, 900_000
    partitions = make_static_partitions(head, tail, n=1)

    assert len(partitions) == 1
    assert partitions[0].lower_bound == tail
    assert partitions[0].upper_bound == head + 1


def test_static_partitions_rejects_invalid_n():
    import pytest

    with pytest.raises(ValueError):
        make_static_partitions(1000, 900, n=0)


def test_static_partitions_rejects_head_not_greater_than_tail():
    import pytest

    with pytest.raises(ValueError):
        make_static_partitions(900, 900, n=2)


def test_split_partition_produces_non_overlapping_halves():
    partition = Partition(partition_id="P1", lower_bound=0, upper_bound=10_000)
    partition.frontier = 8_000  # pretend we've paged down to 8000 so far

    new_partition = split_partition(partition, "P2", min_splittable_seconds=1)

    assert new_partition is not None
    # New partition covers the far (older) half.
    assert new_partition.lower_bound == 0
    assert new_partition.upper_bound == partition.lower_bound
    # Original partition's lower bound was raised to the split point.
    assert partition.lower_bound == new_partition.upper_bound
    # No gap: boundary is shared exactly once.
    assert new_partition.upper_bound <= 8_000


def test_split_partition_refuses_to_split_below_minimum_width():
    partition = Partition(partition_id="P1", lower_bound=0, upper_bound=10_000)
    partition.frontier = 1  # remaining range is tiny

    result = split_partition(partition, "P2", min_splittable_seconds=3600)

    assert result is None
    # Original partition must be left untouched when split is refused.
    assert partition.lower_bound == 0


def test_one_second_partition_includes_its_only_timestamp():
    part, = make_static_partitions(900, 900, n=1)
    assert (part.lower_bound, part.upper_bound) == (900, 901)


def test_one_second_cannot_be_split_into_two_nonempty_partitions():
    part = Partition(partition_id="P1", lower_bound=100, upper_bound=101)
    assert split_partition(part, "P2", min_splittable_seconds=1) is None
    assert part.lower_bound == 100
