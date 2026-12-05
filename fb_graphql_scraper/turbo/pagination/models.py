# -*- coding: utf-8 -*-
"""Shared data structures for the adaptive pagination engine."""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Partition:
    """One contiguous, independently-fetchable time range.

    `lower_bound` and `upper_bound` define a half-open interval
    `[lower_bound, upper_bound)` over `creation_time`. `upper_bound` is
    used verbatim as the `before_time` for every request in this
    partition's pagination chain. A worker advances its cursor and frontier.
    The scheduler may raise the lower bound when it assigns part of the
    remaining interval to another worker.
    """

    partition_id: str
    lower_bound: int
    upper_bound: int
    cursor: Optional[str] = None
    frontier: Optional[int] = None  # creation_time of the oldest post seen so far
    request_count: int = 0
    fetched_posts: int = 0
    status: str = "pending"  # pending -> running -> completed | error
    owner_worker_id: Optional[str] = None

    @property
    def remaining_range(self) -> int:
        """Lower-bound estimate of unfetched time range still owned by this partition."""
        high = self.frontier if self.frontier is not None else self.upper_bound
        return max(0, high - self.lower_bound)


@dataclass
class RequestLog:
    """Metrics for one timeline page."""

    worker_id: str
    partition_id: str
    lower_bound: int
    upper_bound: int
    latency_seconds: float
    posts_received: int
    valid_posts: int
    frontier: Optional[int]
    status: str


@dataclass
class WorkerPoolResult:
    """Final output of a `parallel_fetch_posts` run."""

    posts: list
    unique_post_count: int
    duplicate_post_count: int
    total_requests: int
    partitions_created: int
    request_log: list = field(default_factory=list)
    wall_seconds: float = 0.0
    worker_busy_seconds: dict = field(default_factory=dict)
