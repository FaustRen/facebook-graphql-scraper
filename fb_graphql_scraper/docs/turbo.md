# Turbo mode: advanced guide

The [README](../README.md) covers the basics. This page covers how Turbo paginates, the extra range options, custom readers, and development notes.

## How Turbo paginates

In a single cursor chain, page two depends on the cursor returned by page one, so one chain cannot be parallelized. Turbo gets parallelism by starting independent chains at different time boundaries.

With `after="20261121"`, `before="20261205"` and `workers=2`, it starts with two intervals:

| Interval (Asia/Taipei) | Fixed upper bound | First cursor |
| --- | --- | --- |
| Nov 21 inclusive to Nov 28 exclusive | Nov 28, 00:00 | `None` |
| Nov 28 inclusive to Dec 5 exclusive | Dec 5, 00:00 | `None` |

- Each chain keeps its upper bound while following its own cursor.
- Each worker filters posts against its lower bound locally.
- The merge deduplicates by `post_id`, so two posts published in the same second both survive.
- This assumes a feed that pages back through time. Visibility changes or a reordered live timeline can affect what a run sees.

## Range options

| Option | Behaviour |
| --- | --- |
| `strategy="sequential"` | One cursor chain for the full interval. Useful as a baseline. |
| `strategy="parallel"` | Default when `after` is given. Uses two workers unless `workers` is set. |
| `strategy="compare"` | Runs sequential and parallel over the same dates. Returns the parallel posts plus a comparison. |
| `partitions` | Initial number of intervals. Defaults to `workers`. Requires `partitions >= workers >= 1`. More intervals let a free worker pick up another slice. |
| `dynamic=True` | An idle worker may take part of the remaining interval from a busy worker. Off by default. |
| `display_progress=False` | Suppress page progress (written to standard error). |

### Compare strategy

Add `strategy="compare"` to a range call and inspect `result["comparison"]`. It contains both timings, both request counts, and the IDs found by only one strategy.

| Status | Meaning |
| --- | --- |
| `match` | Both runs observed the same set of IDs. |
| `empty` | Both runs found nothing. |
| `mismatch` | The sets differ. The IDs that differ are listed. |

A match cannot detect posts that the reader omitted from both runs. Check the status before using exported data, because a completed comparison can write a mismatch report.

In a comparison, the top-level time and request count cover both runs. Per-strategy numbers are in `comparison["sequential"]` and `comparison["parallel"]`.

## Offline benchmark

In a controlled fixture with 240 posts, 3 posts per page, and 20 ms of simulated I/O per request, four workers finished sooner while making three extra page calls. Every run reproduced the fixture's complete ordered list of 240 IDs.

| Strategy | Page calls | Median elapsed time (5 runs) |
| --- | ---: | ---: |
| Sequential | 80 | 1.616 s |
| Four workers, four static intervals | 83 | 0.445 s |

Reproduce it from the source tree:

```sh
python -m tests.pagination.benchmark
```

These numbers measure the pagination engine only. Live latency, rate limits, browser startup, and JSON output have separate costs. Use `strategy="compare"` to measure your own source.

## Custom readers (`page_factory`)

By default Turbo uses a built-in reader that obtains the current public timeline query from Chrome. If you already have a working single-page reader, pass it with `page_factory`. Chrome still provides the profile and its picture, and every page in that run goes through your reader.

```python
result = scraper.get_user_posts(
    "love.yuweishao",
    mode="turbo",
    after="20261121",
    before="20261205",
    workers=2,
    page_factory=make_fetch_page,   # your factory
)
```

A reader supplies `page_factory(profile)`, which returns a callable that accepts `before_time` and `cursor` as keyword arguments.

- The factory runs once per collection.
- The callable may be invoked concurrently.
- Each call returns one newest-first page, respects its exclusive Unix-time upper bound, and raises an error if it cannot read a valid page.

Return a `ReaderPage`:

```python
from fb_graphql_scraper.turbo import ReaderPage

page = ReaderPage(
    posts=[{"post_id": "101", "creation_time": 1795406400, "reaction_count": 2}],
    has_next_page=False,
    next_cursor=None,
    request_seconds=0.12,
)
```

Each input post needs `post_id` and an integer `creation_time` (Unix seconds). Optional fields: `owning_profile`, `reaction_count`, `comment_count`, `share_count`, `sub_reactions`, `context`, `video_view_count`.

An object exposing `posts`, `has_next_page`, `next_cursor`, `request_seconds`, and `errors` also works. A page with more results must supply a nonempty string cursor.

Different readers obtain their queries differently, so Facebook may reject one reader and accept another for the same profile and dates. Keep application-specific reader configuration (payloads, headers) local to your project.

## Single-page check in a notebook

Select the kernel where the project is installed. In Jupyter, `%pip install -e /path/to/checkout` installs into the current kernel. Restart the kernel if it already imported an older version.

```python
from importlib.metadata import version
from fb_graphql_scraper.facebook_graphql_scraper import FacebookGraphqlScraper

print(version("facebook-graphql-scraper"))
scraper = FacebookGraphqlScraper(driver_path="/path/to/chromedriver")
page = scraper.get_user_posts("Kurasushi.tw", mode="turbo", before="20261128")
print(page["stats"])
scraper.close()
```

Without `after`, one page is read and `stats["has_next_page"]` tells you whether more exist. An omitted `before` means now.

## Included example script

```sh
python -m fb_graphql_scraper.example turbo Kurasushi.tw --driver-path /path/to/chromedriver \
  --after 20261121 --before 20261205 --workers 2 --output-file posts.json

python -m fb_graphql_scraper.example legacy Kurasushi.tw --driver-path /path/to/chromedriver \
  --days-limit 20
```

Run `python -m fb_graphql_scraper.example turbo --help` for all options. With `--strategy compare`, the exit code is `0` for a match, `1` for a mismatch, and `3` for two empty sets.

## Troubleshooting

- **Facebook rejects a timeline request.** Turbo propagates the error, including the upstream code when available. The exception note says whether setup failed or which upper bound and page type failed. Compare the same profile and `before` with a single page to isolate reader differences.
- **`Timeline request rejected, code=1357054`.** Facebook refused the replayed request. Releases up to 2.0.0 omitted the browser's `Sec-Fetch-*` headers, which Facebook requires; upgrade to a release that replays them.
- **`No matching public timeline request`.** The browser never issued the timeline query, for example because Facebook served a temporary "page isn't available" shell. The built-in reader reloads twice before failing; retry later or check the profile in a normal browser.
- **The output file still has an earlier run.** A failed Turbo run preserves the previous JSON. Use the returned object or the exception to see what happened.
- **Old version in a notebook, or SeleniumBase conflicts.** Check `sys.executable` and `importlib.metadata.version("facebook-graphql-scraper")` in the kernel. Selenium Wire 5.1 uses older setuptools, Blinker, and pyOpenSSL interfaces, so install this project in its own environment and run `python -m pip check`.

## Development and release

```sh
python -m pip install -e ".[test]"
python -m pytest -q
```

Tests use local fixtures. Set `FB_TEST_CHROMEDRIVER` to a compatible executable to include the real Chrome/Selenium Wire loopback test. `FB_TEST_CHROME_BINARY` selects a custom Chrome install. That test covers profile lookup, page capture, HTTP workers, and JSON output against a local server.

Build and validate the wheel and source distribution from a clean checkout:

```sh
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
```