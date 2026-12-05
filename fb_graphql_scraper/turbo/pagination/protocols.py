# -*- coding: utf-8 -*-
"""Single-page callable shared by the simulator and the HTTP adapter."""

from typing import Optional, Protocol


class Fetcher(Protocol):
    """A single-page fetch function for one pagination chain.

    Implementations must satisfy:
        - Calling with `cursor=None` starts a new chain anchored at
          `before_time` (an exclusive upper bound on creation_time).
        - Calling with a `cursor` from a previous call continues that
          SAME chain; `before_time` must be the same value used to
          obtain that cursor.
        - Must be safe to call concurrently from multiple threads, as
          long as each thread only ever touches cursors it obtained
          itself (no shared mutable cursor state).
    """

    def __call__(self, before_time: int, cursor: Optional[str] = None):
        ...
