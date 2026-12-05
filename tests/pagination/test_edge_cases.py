# -*- coding: utf-8 -*-
"""Edge cases explicitly called out in roadmap section 6:
    - duplicate timestamps must not cause duplicate OR dropped posts
    - a short page (fewer than page_size) must not end pagination early
    - a cursor must not be usable with a before_time other than the one
      it was issued for
    - an API error must stop a partition with status="error", distinct
      from a normal end-of-pagination
"""

import pytest

from fb_graphql_scraper.turbo.pagination.metrics import MetricsRecorder
from fb_graphql_scraper.turbo.pagination.models import Partition
from fb_graphql_scraper.turbo.pagination.engine import run_partition
from .datasets import generate_dataset
from .mock_api import CursorMismatchError, MockFacebookAPI, MockFetchResult

HEAD = 1_700_000_000
TAIL = HEAD - 10 * 86400


def test_duplicate_timestamps_do_not_cause_missing_or_duplicated_posts():
    # Force heavy timestamp collisions.
    dataset = generate_dataset(head=HEAD, tail=TAIL, count=60, duplicate_timestamp_ratio=0.5, seed=3)
    api = MockFacebookAPI(dataset, seed=3, short_page_probability=0.0)

    partition = Partition(partition_id="P1", lower_bound=TAIL, upper_bound=HEAD + 1)
    metrics = MetricsRecorder()

    posts = run_partition(api.make_fetcher(), partition, "Worker-1", metrics)
    post_ids = [p["post_id"] for p in posts]

    assert len(post_ids) == len(set(post_ids)), "a single chain must not return the same post twice"
    assert len(posts) == len(dataset), "every post in range must be returned exactly once"


def test_short_page_does_not_end_pagination_early():
    # Force every page to be short (fewer than page_size) while data remains.
    dataset = generate_dataset(head=HEAD, tail=TAIL, count=30, seed=11)
    api = MockFacebookAPI(dataset, seed=11, short_page_probability=1.0, page_size=3)

    partition = Partition(partition_id="P1", lower_bound=TAIL, upper_bound=HEAD + 1)
    metrics = MetricsRecorder()

    posts = run_partition(api.make_fetcher(), partition, "Worker-1", metrics)

    assert len(posts) == len(dataset)
    assert partition.status == "completed"
    assert partition.request_count > len(dataset) // 3, "short pages must mean MORE requests, not fewer"


def test_cursor_bound_to_original_before_time_raises_on_mismatch():
    dataset = generate_dataset(head=HEAD, tail=TAIL, count=20, seed=4)
    api = MockFacebookAPI(dataset, seed=4)

    result = api.fetch(before_time=HEAD, cursor=None)
    assert result.next_cursor is not None

    with pytest.raises(CursorMismatchError):
        api.fetch(before_time=HEAD - 1, cursor=result.next_cursor)


def test_api_error_sets_partition_status_to_error_not_completed():
    calls = {"count": 0}

    def flaky_fetcher(before_time, cursor=None):
        calls["count"] += 1
        return MockFetchResult(
            posts=[{"post_id": "x", "creation_time": HEAD - 10}],
            next_cursor=None,
            has_next_page=True,  # claims more data exists...
            errors=["simulated upstream error"],  # ...but errored
            request_seconds=0.01,
        )

    partition = Partition(partition_id="P1", lower_bound=TAIL, upper_bound=HEAD + 1)
    metrics = MetricsRecorder()

    run_partition(flaky_fetcher, partition, "Worker-1", metrics)

    assert partition.status == "error"
    assert calls["count"] == 1, "must not retry past an error in this simple engine"
