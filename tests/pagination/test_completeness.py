# -*- coding: utf-8 -*-
"""End-to-end completeness tests: every strategy must produce the exact
same set of post ids as the sequential baseline, with zero duplicates
after aggregation, across repeated runs with different seeds/sizes.
"""

import pytest

from fb_graphql_scraper.turbo.pagination import parallel_fetch_posts, sequential_fetch_posts
from .datasets import generate_dataset
from .mock_api import MockFacebookAPI

HEAD = 1_700_000_000
TAIL = HEAD - 30 * 86400  # 30 days


def _ids(result):
    return {p["post_id"] for p in result.posts}


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize(
    "workers,initial_partitions,enable_dynamic_rebalancing",
    [
        (4, 4, False),   # V0.2 static time partitioning
        (4, 16, False),  # V0.3 over-partitioning + shared queue
        (4, 4, True),    # V0.4 dynamic work rebalancing
    ],
)
def test_parallel_matches_sequential_post_set(
    seed, workers, initial_partitions, enable_dynamic_rebalancing
):
    dataset = generate_dataset(head=HEAD, tail=TAIL, count=150, seed=seed)

    baseline = sequential_fetch_posts(
        MockFacebookAPI(dataset, seed=seed).make_fetcher(), head=HEAD, tail=TAIL
    )
    parallel = parallel_fetch_posts(
        MockFacebookAPI(dataset, seed=seed).make_fetcher(),
        head=HEAD,
        tail=TAIL,
        workers=workers,
        initial_partitions=initial_partitions,
        enable_dynamic_rebalancing=enable_dynamic_rebalancing,
    )

    assert _ids(parallel) == _ids(baseline)
    assert parallel.duplicate_post_count >= 0  # sanity: never negative/crashing
    assert len(parallel.posts) == len(_ids(parallel))  # no duplicate post_id survives merge


def test_results_are_sorted_descending_by_creation_time():
    dataset = generate_dataset(head=HEAD, tail=TAIL, count=100, seed=5)
    result = parallel_fetch_posts(
        MockFacebookAPI(dataset, seed=5).make_fetcher(),
        head=HEAD,
        tail=TAIL,
        workers=3,
        initial_partitions=9,
    )

    timestamps = [p["creation_time"] for p in result.posts]
    assert timestamps == sorted(timestamps, reverse=True)


def test_all_known_posts_are_recovered_within_the_queried_range():
    dataset = generate_dataset(head=HEAD, tail=TAIL, count=80, seed=9)
    expected_ids = {p.post_id for p in dataset if TAIL <= p.creation_time <= HEAD}

    result = parallel_fetch_posts(
        MockFacebookAPI(dataset, seed=9).make_fetcher(),
        head=HEAD,
        tail=TAIL,
        workers=4,
        initial_partitions=4,
    )

    assert _ids(result) == expected_ids
