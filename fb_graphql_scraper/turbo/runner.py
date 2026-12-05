"""Validate the turbo API, run one browser bootstrap, then fetch posts over HTTP."""
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from time import perf_counter, time
from zoneinfo import ZoneInfo

from .browser import open_profile, open_timeline
from .standalone import StandaloneTimeline
from .pagination import parallel_fetch_posts, sequential_fetch_posts
from .pagination.aggregator import merge_and_deduplicate


def _midnight(value):
    if not isinstance(value, str) or len(value) != 8 or not value.isascii() or not value.isdecimal():
        raise ValueError("Expected a YYYYMMDD date in Asia/Taipei")
    day = datetime.strptime(value, "%Y%m%d").replace(tzinfo=ZoneInfo("Asia/Taipei"))
    return int(day.timestamp())


def _save(result, path):
    # Publish the complete document or keep the caller's previous file.
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         delete=False) as stream:
            temp_name = stream.name
            json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temp_name, path)
    finally:
        if temp_name:
            Path(temp_name).unlink(missing_ok=True)


def _summary(run):
    return {"unique_posts": run.unique_post_count, "requests": run.total_requests,
            "seconds": run.wall_seconds, "partitions": run.partitions_created}


def run_turbo(scraper, target, *, after, before, workers, partitions, dynamic, strategy,
              output_file, display_progress, page_factory=None):
    if scraper.fb_account or scraper.fb_pwd:
        raise ValueError("Turbo supports public profiles without login; use legacy mode for login")
    if strategy is None:
        strategy = "page" if after is None else "parallel"
    if strategy not in ("page", "sequential", "parallel", "compare"):
        raise ValueError("strategy must be page, sequential, parallel or compare")
    if (after is None) != (strategy == "page"):
        raise ValueError("Supply after for a range strategy; omit after for a single page")
    if strategy not in ("parallel", "compare") and any(x is not None for x in (workers, partitions, dynamic)):
        raise ValueError("workers, partitions and dynamic require a parallel or compare strategy")
    end = _midnight(before) if before is not None else int(time())
    start = _midnight(after) if after is not None else None
    if start is not None and start >= end:
        raise ValueError("after must be earlier than before")
    workers = 2 if workers is None else workers
    partitions = workers if partitions is None else partitions
    if type(workers) is not int or type(partitions) is not int or not 1 <= workers <= partitions:
        raise ValueError("Expected integers with 1 <= workers <= partitions")
    if start is not None and strategy in ("parallel", "compare") and partitions > end - start:
        raise ValueError("More partitions than seconds in the requested interval")
    if dynamic is not None and type(dynamic) is not bool:
        raise ValueError("dynamic must be a boolean")
    path = Path(output_file) if output_file is not None else None
    if path is not None and (not path.parent.is_dir() or path.is_dir()):
        raise ValueError("output_file must name a file in an existing directory")

    if page_factory is not None and not callable(page_factory):
        raise ValueError("page_factory must accept a profile and return a single-page fetcher")
    try:
        if page_factory is None:
            capture, profile = open_timeline(scraper, target, display_progress)
        else:
            handle, user_id, profile = open_profile(scraper, target, display_progress)
            reader = page_factory(handle)
            if not callable(reader):
                raise ValueError("page_factory(profile) must return a callable page reader")
            capture = StandaloneTimeline(user_id, reader, display_progress)
    except Exception as exc:
        exc.add_note("Turbo failed while opening the profile or preparing its page reader.")
        raise

    def fetch(before_time, cursor=None):
        try:
            return capture.fetch_page(before_time=before_time, cursor=cursor)
        except Exception as exc:
            reader_name = "built-in" if page_factory is None else "custom"
            page_kind = "first page" if cursor is None else "continuation"
            exc.add_note(f"Turbo {reader_name} reader, {page_kind}, before_time={before_time}.")
            raise

    started = perf_counter()
    comparison = None
    if strategy == "page":
        page = fetch(end)
        rows, _ = merge_and_deduplicate(p for p in page.posts if p["creation_time"] < end)
        stats = {"unique_posts": len(rows), "requests": 1, "seconds": page.request_seconds,
                 "partitions": 1, "has_next_page": page.has_next_page}
    else:
        if strategy in ("sequential", "compare"):
            sequential = sequential_fetch_posts(fetch, head=end - 1, tail=start)
        if strategy in ("parallel", "compare"):
            parallel = parallel_fetch_posts(fetch, head=end - 1, tail=start, workers=workers,
                                            initial_partitions=partitions,
                                            enable_dynamic_rebalancing=bool(dynamic))
        run = sequential if strategy == "sequential" else parallel
        rows = run.posts
        stats = _summary(run)
        if strategy == "compare":
            baseline = {p["post_id"] for p in sequential.posts}
            candidate = {p["post_id"] for p in parallel.posts}
            status = "match" if baseline == candidate else "mismatch"
            comparison = {"status": status if baseline or candidate else "empty",
                          "sequential": _summary(sequential), "parallel": _summary(parallel),
                          "only_in_sequential": sorted(baseline - candidate),
                          "only_in_parallel": sorted(candidate - baseline)}
            stats["requests"] += sequential.total_requests
            stats["seconds"] = round(perf_counter() - started, 4)
    posts = [{k: v for k, v in row.items() if k != "creation_time"} for row in rows]
    result = {"fb_username_or_userid": capture.user_id, "profile": profile,
              "profile_picture": scraper.profile_picture, "posts": posts, "stats": stats}
    if comparison is not None:
        result["comparison"] = comparison
    if path is not None:
        _save(result, path)
    return result
