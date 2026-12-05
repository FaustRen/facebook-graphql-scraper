# -*- coding: utf-8 -*-
"""Time-partitioned pagination with independent cursors and optional work sharing."""

from .models import Partition, WorkerPoolResult
from .strategies import parallel_fetch_posts, sequential_fetch_posts

__all__ = [
    "Partition",
    "WorkerPoolResult",
    "parallel_fetch_posts",
    "sequential_fetch_posts",
]
