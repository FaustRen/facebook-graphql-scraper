# -*- coding: utf-8 -*-
"""In-process mock of a cursor-paginated, beforeTime-filtered feed API.

This simulates the *behavioral contract* we observed from the real
Facebook GraphQL endpoint (see `sample.py` / `main.py`), without making
any network call and without reproducing Facebook's actual API, schema,
or data:

    - `before_time` filters the feed to posts strictly older than the
      given timestamp (EXCLUSIVE upper bound). This is the assumption
      documented in the roadmap discussion; see docs/algorithm.md for the
      reasoning and the test that validates it.
    - `cursor=None` starts a brand new pagination chain anchored at the
      given `before_time`.
    - A returned `cursor` is only valid for the `before_time` it was
      issued under. Reusing a cursor with a different `before_time`
      raises, so engine bugs that accidentally mix partition state are
      caught immediately instead of silently corrupting results.
    - Each page returns at most `page_size` posts (default 3, matching
      the real endpoint's observed `count=3`).
    - `has_next_page=False` is the ONLY authoritative end-of-pagination
      signal. A page with fewer than `page_size` posts can still have
      `has_next_page=True` (we deliberately simulate this to make sure
      the engine does not stop early on a short page).

Thread safety:
    The underlying dataset is built once and never mutated, so concurrent
    `fetch()` calls from multiple worker threads only ever *read* shared
    state. The only mutable shared state is the request counter, which is
    protected by a lock.
"""

import threading
import time
from dataclasses import dataclass, field
from random import Random
from typing import Optional


class CursorMismatchError(Exception):
    """Raised when a cursor is replayed against a before_time it was not issued for.

    This mirrors the real-world constraint noted in the roadmap
    discussion: a cursor may be bound to its original query conditions.
    Workers must therefore never share or mix cursors across partitions.
    """


@dataclass
class MockFetchResult:
    """Mirrors the shape of `sample.parse_body`'s return value."""

    posts: list
    next_cursor: Optional[str]
    has_next_page: Optional[bool]
    errors: list = field(default_factory=list)
    request_seconds: float = 0.0


class MockFacebookAPI:
    """A deterministic, in-memory stand-in for the real GraphQL endpoint.

    Args:
        posts: Pre-generated posts, sorted descending by
            (creation_time, post_id). See `simulator.datasets.generate_dataset`.
        page_size: Max posts returned per page (the real endpoint uses 3).
        base_latency: Simulated network+server latency per request, in
            seconds, to make benchmark timings meaningful.
        latency_jitter: Random +/- jitter added to base_latency.
        short_page_probability: Probability that a page which still has
            more data returns fewer than `page_size` posts anyway (models
            privacy-filtered / deleted posts on the real feed), to force
            engines to rely on `has_next_page` rather than post count.
        seed: RNG seed for latency jitter and short-page simulation.
    """

    def __init__(
        self,
        posts,
        *,
        page_size: int = 3,
        base_latency: float = 0.05,
        latency_jitter: float = 0.02,
        short_page_probability: float = 0.1,
        seed: int = 7,
    ):
        self._posts = list(posts)  # read-only after construction
        self._page_size = page_size
        self._base_latency = base_latency
        self._latency_jitter = latency_jitter
        self._short_page_probability = short_page_probability

        self._lock = threading.Lock()
        self._request_count = 0
        # Each thread gets its own Random instance so jitter sampling
        # itself never becomes a source of contention/races.
        self._thread_local = threading.local()
        self._seed = seed

    def _rng(self) -> Random:
        rng = getattr(self._thread_local, "rng", None)

        if rng is None:
            # Mix in the thread id so different workers don't reproduce
            # identical jitter/short-page sequences.
            rng = Random(self._seed ^ threading.get_ident())
            self._thread_local.rng = rng

        return rng

    @property
    def request_count(self) -> int:
        with self._lock:
            return self._request_count

    def _encode_cursor(self, before_time: int, offset: int) -> str:
        return f"{before_time}:{offset}"

    def _decode_cursor(self, cursor: str):
        before_time_str, offset_str = cursor.split(":")
        return int(before_time_str), int(offset_str)

    def fetch(self, before_time: int, cursor: Optional[str] = None) -> MockFetchResult:
        """Fetch one page, simulating request latency and pagination rules.

        Args:
            before_time: Exclusive upper bound on `creation_time`. Only
                used to start a new chain (when cursor is None); see
                module docstring for the binding rule.
            cursor: Opaque cursor from a previous `fetch()` call on the
                SAME `before_time`, or None to start a new chain.

        Raises:
            CursorMismatchError: if `cursor` was issued for a different
                `before_time`.
        """
        rng = self._rng()
        latency = max(
            0.0,
            self._base_latency + rng.uniform(-self._latency_jitter, self._latency_jitter),
        )
        time.sleep(latency)

        start = time.perf_counter()

        if cursor is None:
            offset = 0
            chain_before_time = before_time
        else:
            chain_before_time, offset = self._decode_cursor(cursor)

            if chain_before_time != before_time:
                raise CursorMismatchError(
                    f"cursor was issued for before_time={chain_before_time}, "
                    f"but was replayed with before_time={before_time}"
                )

        # All posts strictly older than chain_before_time, in descending order.
        # (Linear scan is fine here -- this is a test fixture, not production code.)
        eligible = [p for p in self._posts if p.creation_time < chain_before_time]

        page_size = self._page_size

        if eligible[offset:] and rng.random() < self._short_page_probability:
            # Simulate a page that is short despite more data existing.
            page_size = max(1, page_size - 1)

        page = eligible[offset : offset + page_size]
        new_offset = offset + len(page)
        has_next_page = new_offset < len(eligible)
        next_cursor = (
            self._encode_cursor(chain_before_time, new_offset)
            if has_next_page
            else None
        )

        with self._lock:
            self._request_count += 1

        return MockFetchResult(
            posts=[p.to_dict() for p in page],
            next_cursor=next_cursor,
            has_next_page=has_next_page,
            errors=[],
            request_seconds=round(time.perf_counter() - start + latency, 4),
        )

    def make_fetcher(self):
        """Return a callable matching `adaptive_pagination.protocols.Fetcher`."""

        def _fetcher(before_time: int, cursor: Optional[str] = None) -> MockFetchResult:
            return self.fetch(before_time=before_time, cursor=cursor)

        return _fetcher
