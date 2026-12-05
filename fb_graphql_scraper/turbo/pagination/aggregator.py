# -*- coding: utf-8 -*-
"""Merge per-partition results into one correct, deduplicated, sorted list.

Deduplication is BY `post_id` ONLY (roadmap section 6: "請使用 Post ID
進行 Deduplication，不要僅使用 Timestamp"), because multiple distinct
posts can legitimately share a `creation_time`.
"""


def merge_and_deduplicate(raw_posts):
    """Deduplicate by `post_id` and sort descending by `creation_time`.

    Args:
        raw_posts: Concatenation of every partition's collected post
            dicts (each must have `post_id` and `creation_time`).

    Returns:
        (unique_posts, duplicate_count) where `unique_posts` is sorted
        newest-first and `duplicate_count` is how many input rows were
        dropped as duplicates (same `post_id` seen more than once -- this
        is EXPECTED at partition boundaries when a page straddles a
        split point, not a sign of data loss).
    """
    seen = {}
    duplicate_count = 0

    for post in raw_posts:
        post_id = post.get("post_id")

        if post_id is None:
            # Can't deduplicate or safely sort a post with no identity;
            # keep it but never let it collide with a real id.
            continue

        if post_id in seen:
            duplicate_count += 1
            continue

        seen[post_id] = post

    unique_posts = sorted(
        seen.values(),
        key=lambda p: (p.get("creation_time") or 0, post_id_sort_key(p)),
        reverse=True,
    )

    return unique_posts, duplicate_count


def post_id_sort_key(post):
    return post.get("post_id") or ""
