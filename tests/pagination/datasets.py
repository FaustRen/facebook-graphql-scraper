# -*- coding: utf-8 -*-
"""Synthetic post dataset generation for the local pagination simulator.

This module has NO network dependency. It only generates in-memory data
that mimics the *shape* of what a cursor-paginated feed API returns:
monotonically non-increasing timestamps, unique post ids, and occasional
timestamp collisions (multiple posts sharing the same second) so that the
parallel engine's deduplication / boundary logic can be exercised.
"""

import random
from dataclasses import dataclass, field


@dataclass
class SyntheticPost:
    """A single synthetic post record.

    Mirrors the subset of fields `sample.parse_body` extracts from a real
    Facebook response, so the rest of the pipeline (aggregator, dedup,
    sorting) can treat simulator posts and real posts identically.
    """

    post_id: str
    creation_time: int
    context: str = ""

    def to_dict(self):
        return {
            "post_id": self.post_id,
            "creation_time": self.creation_time,
            "creation_date": None,
            "context": self.context,
        }


def generate_dataset(
    head: int,
    tail: int,
    count: int,
    *,
    duplicate_timestamp_ratio: float = 0.08,
    seed: int = 42,
):
    """Generate `count` synthetic posts spread between `tail` and `head`.

    Posts are returned sorted descending by `creation_time` (newest first),
    matching the natural order of a Facebook timeline feed. A fraction of
    posts (`duplicate_timestamp_ratio`) deliberately share a timestamp with
    another post, to validate that downstream code deduplicates by
    `post_id` rather than by timestamp.

    Args:
        head: Unix timestamp of the most recent post (inclusive upper bound).
        tail: Unix timestamp of the oldest post (inclusive lower bound).
        count: Total number of posts to generate.
        duplicate_timestamp_ratio: Fraction of posts assigned a timestamp
            that collides with another post, in [0, 1].
        seed: RNG seed for reproducibility across benchmark runs.

    Returns:
        List[SyntheticPost] sorted descending by creation_time, with ties
        broken by post_id descending (newest / highest id first), matching
        how a real feed would order same-second posts deterministically.
    """
    if head <= tail:
        raise ValueError("head must be greater than tail")

    if count <= 0:
        raise ValueError("count must be positive")

    rng = random.Random(seed)

    timestamps = [rng.randint(tail, head) for _ in range(count)]

    # Deliberately introduce timestamp collisions by cloning some
    # timestamps onto neighboring posts.
    duplicate_count = int(count * duplicate_timestamp_ratio)

    for _ in range(duplicate_count):
        source_idx = rng.randrange(count)
        target_idx = rng.randrange(count)
        timestamps[target_idx] = timestamps[source_idx]

    posts = [
        SyntheticPost(
            post_id=f"post_{idx:08d}",
            creation_time=timestamps[idx],
            context=f"Synthetic post #{idx}",
        )
        for idx in range(count)
    ]

    # Sort descending by (creation_time, post_id) so ties have a stable,
    # deterministic order -- same contract we expect from a real feed.
    posts.sort(key=lambda p: (p.creation_time, p.post_id), reverse=True)

    return posts
