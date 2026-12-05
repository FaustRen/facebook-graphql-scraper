# -*- coding: utf-8 -*-
"""Structured pagination diagnostics for applications that enable debug logging."""

import logging

logger = logging.getLogger(__name__)


def scheduler_event(message: str):
    logger.debug(f"[Scheduler] {message}")


def worker_event(worker_id: str, message: str):
    logger.debug(f"[{worker_id}] {message}")


def request_event(
    worker_id: str,
    partition_id: str,
    *,
    latency_seconds: float,
    posts_received: int,
    valid_posts: int,
    frontier,
    status: str,
):
    logger.debug(
        f"[{worker_id}] partition={partition_id} "
        f"latency={latency_seconds:.3f}s "
        f"received={posts_received} valid={valid_posts} "
        f"frontier={frontier} status={status}"
    )
