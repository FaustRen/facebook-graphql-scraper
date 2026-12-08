# Changelog

User-visible changes are listed by release. Versions use the Python packaging
version scheme. The 2.0 series introduces one breaking output-key change.

## Unreleased

### Changed

- `driver_path` is optional: omit it and Selenium Manager provides a matching
  ChromeDriver. The README and guides no longer ask for a manual download.
- Require `selenium>=4.6`, the first release that includes Selenium Manager.
- The README now explains how to choose `workers`, `partitions` and `dynamic`,
  includes `dynamic` in the Turbo example, and lists both options in the
  parameter table. The Turbo guide adds the measurements behind it.

### Fixed

- README links to the Turbo guide pointed at `docs/turbo.md`, which does not
  exist; they now point at `fb_graphql_scraper/docs/turbo.md`.

## 2.0.1 — 2026-12-06

### Fixed

- **The built-in Turbo reader works without `page_factory`.** Facebook rejected
  every replayed timeline request with error `1357054` because the browser's
  `Sec-Fetch-Dest`, `Sec-Fetch-Mode` and `Sec-Fetch-Site` headers were not
  replayed. They are now copied from the captured request, or defaulted to the
  same-origin XHR values. Cookies and authorization headers are still never
  copied.
- When Facebook serves a "This page isn't available" shell that never issues the
  timeline query, the built-in reader reloads the profile (at most twice) before
  raising `TimelineError`.

## 2.0.0 — 2026-12-05

### Breaking change

- **Read posts from `result["posts"]`** for Turbo, anonymous legacy and logged-in
  legacy runs. In 1.x the legacy list was named `data`. Applications that only
  call `get_user_posts(profile, days_limit=...)` keep the same invocation.
  Update consumers that index the old key, including saved-JSON readers.
- Keep the existing post field names, including `owing_profile`,
  `reaction_count.count` and `comment_rendering_instance.comments.total_count`.
  Turbo dates are JSON-ready UTC strings. The legacy Python representation of
  `published_date` remains compatible with 1.x.

### Turbo collection

- Add opt-in `mode="turbo"` to `get_user_posts()`. Request a single page with
  an optional `before`, or a historical range with `after` and an optional
  `before`. Dates use Asia/Taipei midnight and the interval is half-open.
  The older `"tubo"` spelling is accepted for compatibility.
- Add sequential and parallel range strategies. Each worker keeps a fixed
  upper bound and its own cursor. Workers apply the lower bound locally and
  continue through short pages when the source provides a successor.
- Default to two workers for a range. `partitions` supports more initial
  intervals than workers, and `dynamic=True` lets an idle worker split a
  remaining interval. All strategies merge by post ID and sort newest first.
- Add `strategy="compare"` to run both strategies and report their request
  counts, elapsed times and ID-set differences. Empty results have a distinct
  status. The returned posts come from the parallel run.
- Add atomic UTF-8 JSON export with `output_file` and per-run `stats`. Page
  progress goes to stderr. A failed Turbo run preserves any prior output file.

### Profile and page readers

- Resolve public usernames to numeric IDs using the loaded profile document
  or a separate public lookup. Export `get_user_id` for standalone lookups.
  A single browser session supplies the profile text and picture.
- Include a browser-derived anonymous timeline reader. It matches the target
  profile and operation, uses the current document ID and variables, and
  handles grouped edges and streamed timeline entries.
- Accept an explicit `page_factory(profile)` for applications and the
  standalone Turbo reader. The factory is bound once per run. Every worker
  uses the selected reader, and caller-owned request settings stay outside
  the distribution.
- Normalize posts from both readers through one output formatter. Validate
  post identity, timestamps and continuation metadata. Reject repeated
  cursors. Surface upstream errors instead of returning an apparently
  successful partial export.
- Add exception notes for setup and page failures. For a page failure the
  note records the reader, the exclusive upper bound, and whether it was
  the first page or a continuation. The note omits the cursor value.

### Packaging and examples

- Add a public `ReaderPage` return type for custom readers and export
  `TimelineError` from `fb_graphql_scraper.turbo`.
- Add `scraper.close()` and context-manager support to release Chrome in
  scripts and notebooks, including when a read raises.
- Replace the machine-specific example with
  `python -m fb_graphql_scraper.example turbo|legacy`. The Turbo example
  accepts dates, worker options, a JSON destination and an importable page
  factory. It prints per-run statistics.
- Define the distribution, Python 3.11+ requirement and runtime dependencies
  in `pyproject.toml`. Bound Selenium Wire's compatibility dependencies.
  Ship the runtime and executable example in the wheel and include the test
  suite, fixtures, offline benchmark and changelog in the source distribution.

### Notes for early adopters

- Notebooks that worked with the private `1.2.1+turbo.2` development build can
  continue passing the same `page_factory=make_fetch_page`. The package has
  its own built-in reader. The `examples.single_request_example` module belongs
  to the separate standalone project.
- During candidate development, the existing legacy invocation and the
  explicitly selected standalone reader were confirmed on a live profile.
  The built-in reader also encountered upstream rejection `1357054` on a
  single-page request. A separate check of the installed wheel loaded the
  public profile and received `1675004` during reader setup, before starting
  workers. Reader acceptance and timeline contents can vary.
  The README's performance measurement uses a fixed offline dataset.

---

## [1.2.1] - 2026-11-12

### Fixed

* Fixed anonymous Facebook timeline scraping failures where every replayed GraphQL request returned `missing_required_variable_value` and no posts were collected
* Fixed `KeyError: 'post_id'` raised by `format_data()` when no posts were collected

### Changed

* Anonymous timeline requests now reuse the `variables` captured from the browser's own `ProfileCometTimelineFeedRefetchQuery` request, overriding only `beforeTime`, `cursor` and `id`, instead of relying on a hand-maintained variable list
* Newly required or changed Relay variables are now picked up automatically without code changes
* Stop scraping and print the GraphQL error message when a response contains `errors`, instead of retrying several empty rounds
* Posts older than `days_limit` are now filtered out of the anonymous scraping result
* Updated the usage example and README result example to match the current output
* Removed the login-based example from the README, as login-based scraping is not currently planned

### Notes

* `get_payload()` and `get_next_payload()` are still available in `utils` but are no longer used by the anonymous scraping flow
* Each pagination round currently returns the number of posts requested by the browser (typically 2), so collecting a long time range requires more requests
* Facebook's GraphQL request structure is not a public stable API and may change again in future releases

---

## [1.2.0] - 2026-08-18

### Added

* Added profile picture URL extraction to Facebook profile scraping results
* Added a new top-level `profile_picture` field to the result returned by `get_user_posts()`
* Added support for extracting profile pictures from the existing Facebook profile page source without additional navigation or requests

### Changed

* Extended profile metadata extraction while preserving the existing post scraping and GraphQL workflow

### Notes

* The new `profile_picture` field is additive and does not modify the existing `profile` or `data` output structure
* Profile picture extraction is best-effort and may return an empty value if Facebook's page structure changes or no suitable profile image can be identified
* Facebook page structure is not a public stable API and may change in future releases

---

## [1.1.7] - 2026-08-18

### Fixed

* Fixed anonymous Facebook timeline scraping failures caused by a newly required GraphQL Relay variable in `ProfileCometTimelineFeedRefetchQuery`
* Added `__relay_internal__pv__StoriesShouldEnablePhotosensitiveContentWarningrelayprovider` to `get_payload()` and `get_next_payload()` to match Facebook's currently required timeline GraphQL request structure
* Restored post parsing and pagination after GraphQL requests began returning:

  `missing_required_variable_value`

* Prevented the upstream GraphQL request failure from resulting in empty parser output and eventually surfacing as:

  `KeyError: 'post_id'`

### Notes

* This release is a compatibility hotfix for a change in Facebook's internal timeline GraphQL query
* Only the newly required Relay variable was added; other observed GraphQL runtime value differences were intentionally left unchanged because they are not currently required for successful scraping
* Facebook's GraphQL request structure is not a public stable API and may change again in future releases

---

## [1.1.6] - 2026-08-07

### Changed

* Updated the anonymous Facebook scraping bootstrap flow to improve compatibility with recent Facebook page behavior
* Removed redundant profile navigation that could reset captured network traffic and interfere with initial GraphQL request detection
* Simplified login popup dismissal to reduce timing issues before triggering timeline GraphQL requests
* Updated `get_payload()` and `get_next_payload()` to better match the currently observed Facebook timeline GraphQL request structure
* Added support for reusing the initial GraphQL cursor when sending the first replay request
* Improved pagination handling when `creation_time` cannot be parsed from a GraphQL response
* Improved output normalization when parser-generated fields contain incomplete or mismatched data

### Fixed

* Fixed anonymous scraping failures where the initial GraphQL payload could not be captured and the scraper eventually raised:

  `RuntimeError: Failed to extract initial graphql payload`

* Fixed failures caused by GraphQL responses no longer containing the expected post structure, which could eventually surface as:

  `KeyError: 'post_id'`

* Fixed progress checks that could fail when no post timestamps were parsed

* Reduced the likelihood of repeated Facebook login popup states preventing the scraper from reaching the GraphQL bootstrap stage

### Notes

* This release primarily restores compatibility with Facebook's currently observed anonymous timeline GraphQL flow
* The GraphQL request structure used by Facebook is not a public stable API and may change again in future releases

---

## [1.1.5] - 2026-05-11

### Fixed

* Rewrote `get_init_payload()` to safely skip captured requests that have no body or are missing `variables` / `doc_id`, returning `None` on failure instead of raising `UnboundLocalError`
* Raised a clear, actionable `RuntimeError` when the initial GraphQL payload can never be found, making bootstrap failures easier to diagnose

### Changed

* Improved headless mode stability in `base_page.py`:

  * Only maximize the window in `open_browser` mode; set a fixed `1920x1080` window size for headless runs via `--window-size`
  * Disabled automation-detection flags (`excludeSwitches`, `useAutomationExtension`) to reduce detection in headless mode
* Retried login popup dismissal up to 3 times to handle popups that can appear multiple times in headless mode, and extended page scrolling to more reliably trigger the timeline GraphQL request
* Trimmed the noisy Selenium stacktrace from the reject-button failure log message in `page_optional.py`

---

## [1.1.4] - 2025-11-26

### Fixed

* Repaired `click_reject_login_button()`, which had stopped working and caused the scraper to halt post collection
* Updated the `PageLocators.CLOSELOGIN` close-button XPath in `locator.py` (full-path replacement) to match Facebook's current login popup

---

## [1.1.3] - 2025-11-22

### Fixed

* Corrected an element locator issue in `facebook_graphql_scraper.py` that prevented proper retrieval of Facebook profile information (temporary patched release)

---

## [1.1.2] - 2025-05-11

### Added

* Introduced `open_browser` parameter in the `FacebookGraphqlScraper` initializer:

  * Allows opening the browser for manual Facebook login and easier debugging
* Added `get_posts_image(post_id)` utility function:

  * Retrieves embedded post images by parsing the post preview page

### Changed

* Refactored `get_user_posts()`:

  * Restored `display_progress` parameter to improve visibility of scraping progress
  * Mitigated issues with `days_limit` causing restarts from the beginning, improving efficiency
* Redesigned `requests_flow()`:

  * Switched from using only `before_time` to an alternative fallback method to improve compatibility with Facebook's anti-scraping behavior
* Modified `base_page.py`:

  * Enabled browser mode toggling based on the `open_browser` flag

### Fixed

* Fixed premature termination logic in `get_user_posts()` that caused incomplete post collection
* Improved debugging experience by providing clearer runtime outputs

---

## [1.1.1] - Previous Version

### Added

* Initial working version of `get_user_posts()`
* Basic GraphQL request flow for Facebook post scraping
