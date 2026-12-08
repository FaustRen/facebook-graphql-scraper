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
| `dynamic=True` | An idle worker may take part of the remaining interval from a busy worker. Off by default. See [Choosing workers, partitions and dynamic](#choosing-workers-partitions-and-dynamic). |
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

## Choosing workers, partitions and dynamic

How `dynamic` works: once the shared queue is empty, an idle worker picks the running interval with the largest unfetched time span. If at least one hour remains, the busy interval keeps the newer half and the idle worker starts a fresh cursor chain on the older half. Each split costs at least one extra request, and the splitter looks at time span only, not at how many posts remain.

Measurements, all with every run returning the same set of post IDs:

| Setup | Workers | Static | Dynamic |
| --- | ---: | --- | --- |
| Live, 230 posts (2026-01-01 to 2026-12-05) | 4 | 18.6–19.2 s, 118 requests | 18.8–20.3 s, 130–137 requests, 17–25 partitions |
| Live, 230 posts | 8 | 12.1–12.3 s, 121 requests | 11.7–12.5 s, 150–156 requests |
| Live, 230 posts | 16 | 7.9–9.7 s, 127 requests | 8.9–12.0 s, 189–194 requests |
| Live, 908 posts (2024-01-01 to 2026-12-05) | 8 | 40.0–46.3 s, 459 requests | 36.2–41.8 s, 491 requests |
| Live, 908 posts | 16 | 31.0–34.9 s, 465 requests | 26.3–36.9 s, 532–541 requests |

- The live account posts at a steady rate (roughly 20–40 posts a month), and repeated runs of the same setting varied by about 10–20%. Dynamic showed no consistent time saving there.
- The first run in a fresh session was far slower than later runs with the same setting (33.7 s against about 19 s, and 103.6 s against about 46 s). Discard it before comparing.
- In a local simulation with fixed latency (2 posts per page, 30 ms per request, 230 posts over 338 days), results depended on how posts were spread:

  | Post distribution | Dynamic against static intervals |
  | --- | --- |
  | Steady | Between 8% faster and 26% slower, with up to about twice as many requests at 32 workers |
  | Dense recent or older period, or a few bursts | 40–76% faster, with up to about twice as many requests at 32 workers |

  Extra initial `partitions` (the shared queue) saved 20–40% on uneven feeds and added requests on steady ones.
- Ranges with only a few dozen posts did not repay the extra requests in simulation.
- The simulation does not model rate limits, and one steady-feed run at 32 workers took 5 times longer than its other repeats for a reason not investigated.

So `dynamic` is worth trying when an account has bursts and long quiet stretches, and not worth enabling by default. Reproduce the simulation shape with `python -m tests.pagination.benchmark`, and measure your own account with the same range and `workers` while changing only `dynamic`.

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
scraper = FacebookGraphqlScraper()
page = scraper.get_user_posts("Kurasushi.tw", mode="turbo", before="20261128")
print(page["stats"])
scraper.close()
```

Without `after`, one page is read and `stats["has_next_page"]` tells you whether more exist. An omitted `before` means now.

## Included example script

```sh
python -m fb_graphql_scraper.example turbo Kurasushi.tw \
  --after 20261121 --before 20261205 --workers 2 --output-file posts.json

python -m fb_graphql_scraper.example legacy Kurasushi.tw \
  --days-limit 20
```

Run `python -m fb_graphql_scraper.example turbo --help` for all options. With `--strategy compare`, the exit code is `0` for a match, `1` for a mismatch, and `3` for two empty sets.

## Troubleshooting

- **Facebook rejects a timeline request.** Turbo propagates the error, including the upstream code when available. The exception note says whether setup failed or which upper bound and page type failed. Compare the same profile and `before` with a single page to isolate reader differences.
- **`Timeline request rejected, code=1357054`.** Facebook refused the replayed request. Version 2.0.0 and earlier omitted the browser's `Sec-Fetch-*` headers, which Facebook requires; upgrade to 2.0.1 or later.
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