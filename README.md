# Facebook GraphQL Scraper

Collect posts and engagement counts from a public Facebook profile or Page.

**Turbo mode** splits a date range into intervals and fetches them in parallel. The original day-limit workflow is available in legacy mode.

## Install

```sh
python -m pip install facebook-graphql-scraper
```

If you already have 1.x installed, run `python -m pip install --upgrade facebook-graphql-scraper` to get Turbo.

You will need Python 3.11 or newer, Chrome, and a matching ChromeDriver. A dedicated virtual environment is recommended because Selenium Wire requires older versions of some dependencies.

## Usage

### Turbo mode (date range)

Replace `/path/to/chromedriver` with the path to your ChromeDriver executable.

```python
from fb_graphql_scraper.facebook_graphql_scraper import FacebookGraphqlScraper
from selenium.webdriver.common.selenium_manager import SeleniumManager


paths = SeleniumManager().binary_paths([
    "--browser", "chrome"
])

driver_path = paths["driver_path"]


with FacebookGraphqlScraper(driver_path=driver_path) as scraper:
    result = scraper.get_user_posts(
        "StephenCurryOfficial",         # Username, @username, or numeric ID
        mode="turbo",
        after="20261101",       # Inclusive
        before="20261205",      # Exclusive
        workers=2,
        dynamic=False,          # Default. See "Choosing workers and dynamic" below
        output_file="posts.json",
    )

print(len(result["posts"]), result["stats"])
```

- Dates use `YYYYMMDD` in **Asia/Taipei**. This example includes November 21 through December 4. To include all of December 5, use `before="20261206"`.
- Posts are sorted newest first and deduplicated by `post_id`.
- `output_file` is optional. It saves the returned result as UTF-8 JSON. The parent directory must exist.

### Turbo mode (single page)

To check whether Turbo can read a timeline, omit `after`. Turbo reads one page, and `stats["has_next_page"]` tells you whether the reader reported more results.

```python
from fb_graphql_scraper.facebook_graphql_scraper import FacebookGraphqlScraper

with FacebookGraphqlScraper(driver_path="/path/to/chromedriver") as scraper:
    page = scraper.get_user_posts("Kurasushi.tw", mode="turbo")

print(len(page["posts"]), page["stats"]["has_next_page"])
```

### Legacy mode (days limit)

Leaving out `mode` selects legacy mode. This example collects posts from the past 20 days.

```python
from fb_graphql_scraper.facebook_graphql_scraper import FacebookGraphqlScraper

with FacebookGraphqlScraper(driver_path="/path/to/chromedriver") as scraper:
    result = scraper.get_user_posts(
        "StephenCurryOfficial",
        days_limit=20,
        display_progress=True,
    )

print(len(result["posts"]))
```

## Parameters

### `get_user_posts()`

| Parameter | Mode | Description |
| --- | --- | --- |
| `fb_username_or_userid` | Both | First positional argument. For Turbo, supply a public profile or Page username, `@username`, or numeric ID. |
| `mode` | Both | Use `"turbo"` to enable Turbo. The default is `"legacy"`. The `"tubo"` alias also works. |
| `after` | Turbo | Inclusive start date in `YYYYMMDD` format. Omit it to read a single page. |
| `before` | Turbo | Exclusive end date in `YYYYMMDD` format. Defaults to the current time. |
| `workers` | Turbo | Number of workers for `"parallel"` and `"compare"`. Defaults to `2`. |
| `partitions` | Turbo | Initial number of time intervals. Defaults to `workers` and must be at least `workers`. Extra intervals are handed out from a shared queue. |
| `dynamic` | Turbo | When `True`, an idle worker splits and takes part of a busy worker's remaining interval. Defaults to off. It adds requests and does not always save time; see below. |
| `strategy` | Turbo | With `after`, choose `"parallel"` (default), `"sequential"`, or `"compare"`. Without `after`, the strategy is `"page"`. |
| `output_file` | Turbo | Save the result as UTF-8 JSON. |
| `days_limit` | Legacy | Number of days to look back. Defaults to `61`. |
| `display_progress` | Both | Show collection progress. |

Passing mode-specific options to the other mode raises `ValueError`.

### `FacebookGraphqlScraper()`

| Parameter | Description |
| --- | --- |
| `driver_path` | Path to your ChromeDriver executable. |
| `open_browser` | Show the Chrome window in either mode. Defaults to `False` (Chrome runs in the background). |

See the [Turbo guide](https://github.com/FaustRen/facebook-graphql-scraper/blob/main/fb_graphql_scraper/docs/turbo.md) for `partitions`, `dynamic`, benchmarks, and custom readers.

## Choosing workers and dynamic

- **Start with the defaults.** Leave `dynamic` off and set only `workers`. More workers shorten a run until each one has only a few pages left. In one live run of 230 posts, 4, 8 and 16 workers took about 19, 12 and 9 seconds.
- **`dynamic=True` helps only when posts are unevenly spread.** With a steady posting rate (about 25 posts a month in the live test), it made about 10–50% more requests without a consistent time saving. In a local simulation of feeds with a dense recent or older period, it cut elapsed time by 40–76% at the cost of more requests, so use it for accounts with bursts and long quiet stretches.
- **A larger `partitions` is a milder alternative.** Extra intervals let a free worker pick up another slice without splitting running ones. In the same simulation they saved 20–40% on uneven feeds, and added requests on steady ones.
- **Very short ranges gain little.** A range with a few dozen posts is better served by the defaults, because `dynamic` and extra intervals cost extra requests that a short run cannot win back.
- **Measure on your own account.** Run the same range with `dynamic` off and on, and add `strategy="compare"` to confirm the parallel run finds the same IDs as a sequential baseline. The `stats["seconds"]` value excludes profile setup, and the first run in a new session can be much slower than later ones, so repeat a run before drawing conclusions.

Every strategy returned the same set of post IDs in our live runs, but these timings come from one public account and few repetitions. Treat them as guidance, not guarantees.

## Example run

In one run with a **custom reader and 8 workers**, Turbo collected **71 posts in 12.0 seconds** across **29 page requests** for `StephenCurryOfficial`, covering January 21 through December 4, 2026 in Asia/Taipei. The elapsed time comes from `stats["seconds"]` and excludes profile setup.

To plug in your own single-page reader, pass a factory with `page_factory`. See [Custom readers](https://github.com/FaustRen/facebook-graphql-scraper/blob/main/fb_graphql_scraper/docs/turbo.md#custom-readers-page_factory).

## Result example

This excerpt shows 2 of the 71 posts from that run.

```json
{
  "fb_username_or_userid": "100044406100363",
  "profile": [" · 運動員", "linktr.ee/stephencurry30"],
  "profile_picture": "https://scontent.xx.fbcdn.net/...",
  "posts": [
    {
      "post_id": "1724512705705583",
      "post_url": "https://www.facebook.com/1724512705705583",
      "username_or_userid": "100044406100363",
      "owing_profile": {
        "__typename": "User",
        "name": "Stephen Curry",
        "short_name": "Stephen Curry",
        "id": "100044406100363"
      },
      "published_date": "2026-12-03 17:32:13",
      "published_date2": "2026-12-03",
      "time": 1796319133,
      "reaction_count.count": 320,
      "comment_rendering_instance.comments.total_count": 7,
      "share_count.count": 7,
      "sub_reactions": {"讚": 215, "大心": 99, "加油": 5, "哈": 1},
      "context": "The U.S. Open. Pebble Beach. 2027. An honor to be part of this announcement!",
      "video_view_count": null
    },
    {
      "post_id": "1701067961383391",
      "post_url": "https://www.facebook.com/1701067961383391",
      "username_or_userid": "100044406100363",
      "owing_profile": {
        "__typename": "User",
        "name": "Stephen Curry",
        "short_name": "Stephen Curry",
        "id": "100044406100363"
      },
      "published_date": "2026-11-11 16:02:05",
      "published_date2": "2026-11-11",
      "time": 1794412925,
      "reaction_count.count": 4456,
      "comment_rendering_instance.comments.total_count": 78,
      "share_count.count": 109,
      "sub_reactions": {"讚": 3032, "大心": 1315, "加油": 103, "哇": 3, "哈": 2, "嗚": 1},
      "context": "Nothing like being on Warriors Ground! Appreciate the energy all homestand, Dub Nation! 🙌🏾",
      "video_view_count": 45459
    }
  ],
  "stats": {
    "unique_posts": 71,
    "requests": 29,
    "seconds": 12.0153,
    "partitions": 8
  }
}
```

- `time` is a Unix timestamp in seconds. Turbo renders `published_date` and `published_date2` in UTC.
- Unavailable counts can be `null`. Reaction labels follow the language returned by Facebook.
- `stats.requests` counts page reads after profile setup. `stats.partitions` counts the intervals created for the run.
- `stats.has_next_page` appears in single-page results.

## Migrating from 1.x

In 2.0, both modes return the post list in **`result["posts"]`**. Update any code that reads `result["data"]`, including consumers of saved results. Post fields retain the historical `owing_profile` spelling and dotted count keys such as `reaction_count.count`.

## Notes

- Facebook can reject a timeline request even when the profile opens in Chrome. The built-in reader can surface errors such as `1675004`. See [Troubleshooting](https://github.com/FaustRen/facebook-graphql-scraper/blob/main/fb_graphql_scraper/docs/turbo.md#troubleshooting).
- A failed Turbo run preserves the previous `output_file`.

## Support Me

If you enjoy this project, please consider supporting it 🙌

- [PayPal](https://www.paypal.me/faustren1z)
- [Buy Me a Coffee](https://buymeacoffee.com/faustren1z)

[Source](https://github.com/FaustRen/facebook-graphql-scraper) · [Changelog](https://github.com/FaustRen/facebook-graphql-scraper/blob/main/CHANGELOG.md) · [Issues](https://github.com/FaustRen/facebook-graphql-scraper/issues) · [MIT license](https://github.com/FaustRen/facebook-graphql-scraper/blob/main/LICENSE)
