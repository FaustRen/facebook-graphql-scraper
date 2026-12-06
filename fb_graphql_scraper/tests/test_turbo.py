"""Public API regressions for legacy dispatch, capture selection, pagination and output."""
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlencode

import pytest
import requests

import fb_graphql_scraper.facebook_graphql_scraper as core
from fb_graphql_scraper import profile_lookup
from fb_graphql_scraper.turbo import browser, runner, transport
from fb_graphql_scraper.turbo.transport import Page, TimelineError, TimelineRequest, parse_page
from fb_graphql_scraper.utils.parser import RequestsParser

TARGET = "12345"
HANDLE = "example.user"
PROFILE_URL = "https://www.facebook.com/" + HANDLE
PROFILE_META = '<meta property="al:ios:url" content="fb://profile/12345">'
FIXTURE = Path(__file__).parent / "fixtures" / "sample_graphql_response.json"


def bare_scraper():
    scraper = core.FacebookGraphqlScraper.__new__(core.FacebookGraphqlScraper)
    scraper.fb_account = scraper.fb_pwd = None
    scraper._set_container()
    scraper._set_stop_point()
    return scraper


def captured(user_id=TARGET, op=transport.OPERATION, **extra):
    variables = {"id": user_id, "cursor": "browser-only", "count": 2,
                 "nested": {"id": "untouched"}, "new_provider": True}
    form = {"av": "0", "__user": "0", "fb_api_req_friendly_name": op,
            "doc_id": "700", "variables": json.dumps(variables), **extra}
    return SimpleNamespace(url=transport.GRAPHQL_URL, method="POST",
                           headers={"x-fb-friendly-name": op, "Cookie": "fixture-only",
                                    "Authorization": "fixture-only"},
                           body=urlencode(form, doseq=True).encode())


def edge(post_id, when):
    return {"node": {"story": {"creation_time": when, "message": {"text": "測試"},
                               "owning_profile": {"id": TARGET},
                               "feedback": {"subscription_target_id": post_id}}}}


def grouped(edges, more=False, cursor=None):
    return {"data": {"node": {"timeline_list_feed_units": {
        "edges": edges, "page_info": {"has_next_page": more, "end_cursor": cursor}}}}}


def records(*messages):
    return "\n".join(json.dumps(m) for m in messages)


@pytest.mark.parametrize("mode", ["legacy", None])
def test_existing_positional_call_and_default_days(mode):
    scraper = bare_scraper()
    scraper._get_legacy_posts = Mock(return_value={"posts": []})
    options = {"mode": mode} if mode else {}
    assert scraper.get_user_posts(HANDLE, 20, False, **options) == {"posts": []}
    scraper._get_legacy_posts.assert_called_once_with(HANDLE, 20, False)
    scraper.get_user_posts(HANDLE, **options)
    scraper._get_legacy_posts.assert_called_with(HANDLE, 61, True)


@pytest.mark.parametrize("options", [
    {"workers": 2}, {"after": "20261201"}, {"output_file": "x.json"}, {"mode": "typo"},
    {"mode": "turbo", "days_limit": 20}, {"mode": "turbo", "before": "20260231"},
    {"mode": "turbo", "after": "20261205", "before": "20261205"},
    {"mode": "turbo", "workers": 3}, {"mode": "turbo", "strategy": "sequential"},
    {"mode": "turbo", "after": "20261201", "before": "20261205", "workers": 0},
    {"mode": "turbo", "after": "20261201", "before": "20261205", "workers": 3, "partitions": 2},
])
def test_mode_options_are_validated_before_lookup(monkeypatch, options):
    monkeypatch.setattr(runner, "open_timeline", Mock(side_effect=AssertionError("unexpected navigation")))
    with pytest.raises(ValueError):
        bare_scraper().get_user_posts(HANDLE, **options)


def test_logged_in_turbo_rejected_before_profile(monkeypatch):
    scraper = bare_scraper()
    scraper.fb_account = "fixture"
    monkeypatch.setattr(runner, "open_timeline", Mock(side_effect=AssertionError))
    with pytest.raises(ValueError, match="without login"):
        scraper.get_user_posts(TARGET, mode="turbo")


@pytest.mark.parametrize("logged_in", [False, True])
def test_legacy_public_call_uses_original_browser_or_http_path(monkeypatch, logged_in):
    scraper = bare_scraper()
    if logged_in:
        scraper.fb_account = "fixture"
    scraper.page_optional = Mock()
    scraper.requests_parser = RequestsParser(scraper.page_optional.driver)
    scraper._collect_profile = Mock(return_value=["profile"])
    scraper.get_init_payload = Mock(return_value={"variables": {"id": TARGET, "cursor": None}, "doc_id": "700"})
    scraper.check_progress = Mock(return_value=True)
    node = json.loads(FIXTURE.read_text())["data"]["node"]["timeline_feed_units"]["edges"][0]
    node["node"]["story"]["creation_time"] = int(datetime.now(timezone.utc).timestamp())
    body = records({"data": node}, {"data": {"page_info": {"has_next_page": False}}}).encode()
    post = Mock(return_value=SimpleNamespace(content=body, status_code=200))
    monkeypatch.setattr(core.requests, "post", post)
    monkeypatch.setattr(core, "pause", lambda seconds: None)
    monkeypatch.setattr(core, "time", SimpleNamespace(sleep=lambda seconds: None))
    scraper.page_optional.driver.requests = [
        SimpleNamespace(url=transport.GRAPHQL_URL, response=SimpleNamespace(body=body, headers={}))]
    result = scraper.get_user_posts(HANDLE, 20, False)
    assert result.keys() == {"fb_username_or_userid", "profile", "profile_picture", "posts"}
    assert [p["post_id"] for p in result["posts"]] == ["987654321"]
    if logged_in:
        post.assert_not_called()
        scraper.page_optional.scroll_window.assert_called()
    else:
        post.assert_called_once()
        assert json.loads(post.call_args.kwargs["data"]["variables"])["id"] == TARGET
    scraper.page_optional.load_next_page.assert_called_once()


def test_grouped_streamed_edges_and_nested_items():
    message = json.loads(FIXTURE.read_text())
    connection = message["data"]["node"]["timeline_feed_units"]
    connection["edges"].append(edge("second", 200))
    base = ["node", "timeline_feed_units"]
    body = records(message, {"path": base + ["edges", 2], "data": edge("third", 190)},
                   {"path": base + ["edges", 2, "node", "comments", "edges", 0, "node"],
                    "data": edge("nested", 180)},
                   {"path": base + ["page_info"], "data": {"has_next_page": True, "end_cursor": "A:+/="}})
    page = parse_page("for (;;);" + body, TARGET)
    assert [p["post_id"] for p in page.posts] == ["987654321", "second", "third"]
    assert page.posts[0]["sub_reactions"] == {"讚": 30, "哈": 12}
    assert page.posts[0]["reaction_count.count"] == 42
    assert page.has_next_page and page.next_cursor == "A:+/="


@pytest.mark.parametrize(("body", "reason"), [
    ("<html>Login</html>", "JSON"), (records({"data": {}}), "page_info"),
    ("for (;;);" + records({"error": 1357054, "payload": None}), "1357054"),
    (records(grouped([], True)), "end_cursor"),
    (records(grouped([{"node": {"story": {}}}])), "ID"),
    (records(grouped([]), {"errors": [{"code": 1675004}]}), "1675004"),
])
def test_incomplete_pages_raise(body, reason):
    with pytest.raises(TimelineError, match=reason):
        parse_page(body, TARGET)


def test_fresh_capture_and_only_target_variables_change(monkeypatch):
    assert TimelineRequest.from_request(captured("999"), TARGET, False) is None
    assert TimelineRequest.from_request(captured(op="OtherQuery"), TARGET, False) is None
    with pytest.raises(TimelineError, match="logged-out"):
        TimelineRequest.from_request(captured(av="321"), TARGET, False)
    req = captured(__s="fixture", __hsi="fixture", jazoest="fixture", repeat=["one", "two"])
    template = TimelineRequest.from_request(req, TARGET, False)
    posted = []
    def send(url, *, data, headers, **kwargs):
        posted.append((parse_qs(requests.Request("POST", url, data=data).prepare().body), headers))
        response = requests.Response()
        response.status_code = 200
        response._content = records(grouped([])).encode()
        return response
    monkeypatch.setattr(transport.requests, "post", send)
    template.fetch_page(300, cursor="A:+/=")
    template.fetch_page(400)
    first, hdrs = posted[0]
    # Cookies and authorization stay out; Fetch Metadata is defaulted when not captured.
    assert hdrs == {"x-fb-friendly-name": transport.OPERATION, **transport._FETCH_METADATA}
    assert all(k not in first for k in ("__s", "__hsi", "jazoest"))
    assert first["repeat"] == ["one", "two"]
    var = json.loads(first["variables"][0])
    assert var == dict(template.variables, beforeTime=300, afterTime=None, id=TARGET,
                       cursor="A:+/=", omitPinnedPost=True)
    assert json.loads(posted[1][0]["variables"][0])["cursor"] is None
    assert template.variables["cursor"] == "browser-only"


def test_replayed_headers_keep_browser_fetch_metadata_and_drop_credentials():
    req = captured()
    req.headers.update({"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "cors",
                        "User-Agent": "fixture-agent", "X-ASBD-ID": "1"})
    template = TimelineRequest.from_request(req, TARGET, False)
    assert template.headers["sec-fetch-site"] == "same-site"
    assert template.headers["sec-fetch-dest"] == "empty"
    assert template.headers["user-agent"] == "fixture-agent"
    assert not {"cookie", "authorization", "x-asbd-id"} & {k.lower() for k in template.headers}


@pytest.mark.parametrize("mode", ["turbo", "tubo"])
def test_username_single_page_json_matches_return(monkeypatch, tmp_path, mode, capsys):
    scraper = bare_scraper()
    scraper.profile_picture = "picture"
    fetch = Mock(return_value=parse_page(records(grouped([edge("p1", 11)])), TARGET))
    monkeypatch.setattr(runner, "open_timeline",
                        lambda *_: (SimpleNamespace(user_id=TARGET, fetch_page=fetch), ["profile"]))
    path = tmp_path / "posts.json"
    result = scraper.get_user_posts(HANDLE, display_progress=False, mode=mode,
                                    before="20261205", output_file=path)
    assert result == json.loads(path.read_text())
    assert result["fb_username_or_userid"] == TARGET
    assert result["profile_picture"] == "picture"
    assert result["posts"][0]["time"] == 11
    assert "creation_time" not in result["posts"][0]
    assert result["stats"]["requests"] == 1
    fetch.assert_called_once_with(before_time=1796400000, cursor=None)
    assert not capsys.readouterr().out


def test_failed_range_keeps_previous_output(monkeypatch, tmp_path):
    path = tmp_path / "posts.json"
    path.write_text("previous")
    capture = SimpleNamespace(user_id=TARGET, fetch_page=Mock(side_effect=TimelineError("1675004")))
    monkeypatch.setattr(runner, "open_timeline", lambda *_: (capture, []))
    with pytest.raises(TimelineError, match="1675004"):
        bare_scraper().get_user_posts(TARGET, mode="turbo", after="20261201", before="20261205",
                                      workers=2, output_file=path)
    assert path.read_text() == "previous"
    assert list(tmp_path.iterdir()) == [path]


def test_repeated_cursor_cannot_silently_truncate(monkeypatch):
    fetch = Mock(return_value=Page([], True, "same"))
    capture = SimpleNamespace(user_id=TARGET, fetch_page=fetch)
    monkeypatch.setattr(runner, "open_timeline", lambda *_: (capture, []))
    with pytest.raises(ValueError, match="cursor repeated"):
        bare_scraper().get_user_posts(TARGET, mode="turbo", after="20261201", before="20261205",
                                      strategy="sequential")
    assert fetch.call_count == 2


@pytest.mark.parametrize(("html", "url", "expected"), [
    (PROFILE_META, PROFILE_URL, TARGET),
    ('<script type="application/json">{"userID":"12345","userVanity":"Example.User"}</script>', PROFILE_URL, TARGET),
    (PROFILE_META + '<link rel="canonical" href="/other.user">', PROFILE_URL, None),
    (PROFILE_META, "https://www.facebook.com/login/", None),
    (PROFILE_META, "https://www.facebook.com/profile.php?id=999", None),
    ('<script type="application/json">{"userID":"999"}</script>', PROFILE_URL, None),
])
def test_username_resolver_checks_identity(monkeypatch, html, url, expected):
    response = Mock(url=url, text=html)
    monkeypatch.setattr(profile_lookup.requests, "get", Mock(return_value=response))
    if expected:
        assert profile_lookup.get_user_id("@example.user") == expected
    else:
        with pytest.raises(ValueError):
            profile_lookup.get_user_id(HANDLE)


@pytest.fixture
def timeline_service(monkeypatch):
    """A public-profile fixture served over real HTTP, with opaque per-window cursors."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Lock, Thread

    start = 1796054400  # 2026-12-01 00:00 Asia/Taipei
    mid = start + 86400
    end = mid + 86400
    posts = [("outside-new", end), ("new", end - 1), ("tie-b", mid + 1),
             ("tie-a", mid + 1), ("midnight", mid), ("early", mid - 1),
             ("start", start), ("outside-old", start - 1)]
    state = SimpleNamespace(profile_gets=[], pages=[], posts=posts, errors=[], fail=False, gate=None)
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, mime, status=200):
            body = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.split("?")[0] != "/" + HANDLE:
                self.send("", "text/plain", 404)
                return
            state.profile_gets.append(self.path)
            forms = [captured("9999"), captured(op="OtherQuery"), captured()]
            bodies = [form.body.decode() for form in forms]
            script = """for (const body of BODIES) {
                fetch('/api/graphql/', {method:'POST',
                    headers:{'content-type':'application/x-www-form-urlencoded'}, body});
            }""".replace("BODIES", json.dumps(bodies))
            html = ('<html><head>' + PROFILE_META +
                    '<meta property="og:image" content="https://scontent.fbcdn.net/profile.jpg"></head>'
                    '<body><div class="xieb3on"><span>a</span><span>b</span><b>簡介</b></div>'
                    '<script>' + script + '</script></body></html>')
            self.send(html, "text/html")

        def do_POST(self):
            try:
                form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                var = json.loads(form["variables"][0])
                if "beforeTime" not in var:  # the browser's initial fetch, not a worker
                    self.send(records(grouped([])), "application/json")
                    return
                upper, cursor = var["beforeTime"], var["cursor"]
                assert self.path == "/api/graphql/"
                assert var["id"] == TARGET and var["afterTime"] is None
                assert form["doc_id"] == ["700"] and var["new_provider"] is True
                if cursor is None:
                    offset = 0
                else:
                    anchor, offset = cursor.split(":+/=")
                    assert int(anchor) == upper
                    offset = int(offset)
                with lock:
                    state.pages.append((upper, offset))
                if state.gate is not None and offset == 0:
                    state.gate.wait(timeout=5)
                if state.fail:
                    self.send(records({"errors": [{"code": 1675004}]}), "application/json")
                    return
                eligible = [(p, t) for p, t in state.posts if t < upper]
                edges = [edge(p, t) for p, t in eligible[offset:offset + 2]]
                more = offset + 2 < len(eligible)
                next_cursor = f"{upper}:+/={offset + 2}" if more else None
                self.send(records(grouped(edges, more, next_cursor)), "application/json")
            except Exception as exc:
                state.errors.append(repr(exc))
                self.send("unexpected request", "text/plain", 500)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    root = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(transport, "GRAPHQL_URL", root + "/api/graphql/")
    monkeypatch.setattr(browser, "profile_url", lambda handle: root + "/" + handle)
    monkeypatch.setattr(profile_lookup, "_FB_HOSTS", {"127.0.0.1"})
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        assert not state.errors


EXPECTED = ["new", "tie-b", "tie-a", "midnight", "early", "start"]


@pytest.mark.parametrize(("strategy", "options"), [
    ("sequential", {}), ("parallel", {"workers": 2}),
    ("parallel", {"workers": 2, "partitions": 4, "dynamic": True}),
    ("compare", {"workers": 2, "partitions": 3, "dynamic": True}),
])
def test_full_range_over_http(timeline_service, monkeypatch, strategy, options):
    capture = TimelineRequest.from_request(captured(), TARGET, False)
    monkeypatch.setattr(runner, "open_timeline", lambda *_: (capture, ["profile"]))
    result = bare_scraper().get_user_posts(HANDLE, mode="turbo", strategy=strategy,
                                           after="20261201", before="20261203", **options)
    assert [p["post_id"] for p in result["posts"]] == EXPECTED
    assert result["stats"]["requests"] == len(timeline_service.pages)
    assert any(offset > 0 for _, offset in timeline_service.pages)
    if strategy == "compare":
        assert result["comparison"]["status"] == "match"


def test_real_chrome_profile_to_worker_json(monkeypatch, tmp_path, timeline_service):
    """Optional offline Chrome test. The selected driver only visits a loopback profile."""
    import os
    from fb_graphql_scraper.base.base_page import BasePage

    driver_path = os.environ.get("FB_TEST_CHROMEDRIVER")
    if not driver_path:
        pytest.skip("Set FB_TEST_CHROMEDRIVER for the real Selenium Wire loopback test")
    standard_options = BasePage._build_options

    def options(visible):
        opts = standard_options(visible)
        binary = os.environ.get("FB_TEST_CHROME_BINARY")
        if binary:
            opts.binary_location = binary
        opts.add_argument("--proxy-bypass-list=<-loopback>")
        opts.add_argument("--disable-dev-shm-usage")
        if os.environ.get("FB_TEST_CONTAINER") == "1":
            opts.add_argument("--no-sandbox")
        return opts

    monkeypatch.setattr(BasePage, "_build_options", staticmethod(options))
    monkeypatch.setattr(browser, "get_user_id", Mock(side_effect=AssertionError("extra profile lookup")))
    scraper = core.FacebookGraphqlScraper(driver_path=driver_path)
    try:
        scraper.base_page.driver.set_page_load_timeout(15)
        path = tmp_path / "posts.json"
        result = scraper.get_user_posts("@" + HANDLE, mode="turbo", after="20261201",
                                        before="20261203", workers=2, output_file=path,
                                        display_progress=False)
        assert result == json.loads(path.read_text())
        assert result["profile"] == ["簡介"]
        assert result["profile_picture"] == "https://scontent.fbcdn.net/profile.jpg"
        assert result["fb_username_or_userid"] == TARGET
        assert [p["post_id"] for p in result["posts"]] == EXPECTED
        assert timeline_service.profile_gets == ["/example.user?locale=en_us"]
        assert result["stats"]["requests"] == len(timeline_service.pages)
        assert len({u for u, _ in timeline_service.pages}) == 2
        # A second invocation clears the previous capture, propagates upstream
        # errors and preserves a previously successful output file.
        timeline_service.fail = True
        with pytest.raises(TimelineError, match="1675004"):
            scraper.get_user_posts(HANDLE, mode="turbo", output_file=path, display_progress=False)
        assert json.loads(path.read_text()) == result
    finally:
        scraper.page_optional.quit_driver()


def _bootstrap_driver(monkeypatch, loads):
    """Fake browser: refresh number N exposes loads[N], an optional timeline request."""
    class Driver:
        requests = []
        refreshes = 0
        def find_elements(self, *args):
            return []
        def refresh(self):
            self.refreshes += 1
            self.requests = loads[min(self.refreshes, len(loads) - 1)]

    class QuickWait:
        def __init__(self, driver, timeout):
            self.driver = driver
        def until(self, method):
            result = method(self.driver)
            if not result:
                raise browser.TimeoutException()
            return result

    monkeypatch.setattr(browser, "WebDriverWait", QuickWait)
    monkeypatch.setattr(browser, "open_profile", lambda *_: (HANDLE, TARGET, ["profile"]))
    driver = Driver()
    driver.requests = loads[0]
    scraper = bare_scraper()
    scraper.page_optional = SimpleNamespace(driver=driver, scroll_window_with_parameter=Mock())
    return scraper, driver


def test_bootstrap_reloads_when_facebook_serves_an_empty_page(monkeypatch):
    request = captured()
    request.response = SimpleNamespace(status_code=200, headers={},
                                       body=records(grouped([])).encode())
    scraper, driver = _bootstrap_driver(monkeypatch, [[], [], [request]])
    capture, profile = browser.open_timeline(scraper, HANDLE, False)
    assert capture.user_id == TARGET and profile == ["profile"]
    assert driver.refreshes == 2


def test_bootstrap_gives_up_after_bounded_reloads(monkeypatch):
    scraper, driver = _bootstrap_driver(monkeypatch, [[]])
    with pytest.raises(TimelineError, match="No matching public timeline request"):
        browser.open_timeline(scraper, HANDLE, False)
    assert driver.refreshes == browser._BOOTSTRAP_ATTEMPTS - 1


def test_rejected_browser_query_stops_before_any_worker(monkeypatch):
    request = captured()
    request.response = SimpleNamespace(
        status_code=200, headers={}, body=records({"errors": [{"code": 1675004}]}).encode())
    class Driver:
        def get(self, url):
            self.requests = [request]

    driver = Driver()
    driver.requests = []
    scraper = bare_scraper()
    scraper.page_optional = SimpleNamespace(driver=driver)
    scraper._collect_profile = Mock(return_value=[])
    send = Mock(side_effect=AssertionError("unexpected HTTP request"))
    monkeypatch.setattr(transport.requests, "post", send)
    with pytest.raises(TimelineError, match="1675004"):
        scraper.get_user_posts(TARGET, mode="turbo", after="20261201", before="20261205")
    send.assert_not_called()


def test_initial_workers_can_fetch_different_windows_concurrently(timeline_service, monkeypatch):
    from threading import Barrier

    timeline_service.gate = Barrier(2)
    capture = TimelineRequest.from_request(captured(), TARGET, False)
    monkeypatch.setattr(runner, "open_timeline", lambda *_: (capture, []))
    result = bare_scraper().get_user_posts(TARGET, mode="turbo", after="20261201",
                                           before="20261203", workers=2)
    assert [p["post_id"] for p in result["posts"]] == EXPECTED


def test_empty_comparison_is_distinct_from_a_nonempty_match(monkeypatch, timeline_service):
    timeline_service.posts = []
    capture = TimelineRequest.from_request(captured(), TARGET, False)
    monkeypatch.setattr(runner, "open_timeline", lambda *_: (capture, []))
    result = bare_scraper().get_user_posts(TARGET, mode="turbo", after="20261201",
                                           before="20261203", strategy="compare")
    assert result["posts"] == []
    assert result["comparison"]["status"] == "empty"


def test_single_page_respects_exclusive_cutoff(monkeypatch):
    end = 1796400000
    page = parse_page(records(grouped([edge("excluded", end), edge("included", end - 1)])), TARGET)
    capture = SimpleNamespace(user_id=TARGET, fetch_page=Mock(return_value=page))
    monkeypatch.setattr(runner, "open_timeline", lambda *_: (capture, []))
    result = bare_scraper().get_user_posts(TARGET, mode="turbo", before="20261205")
    assert [p["post_id"] for p in result["posts"]] == ["included"]


def test_failed_json_write_keeps_previous_file(tmp_path):
    path = tmp_path / "previous.json"
    path.write_text("previous output")
    with pytest.raises(TypeError):
        runner._save({"not_serializable": object()}, path)
    assert path.read_text() == "previous output"
    assert list(tmp_path.iterdir()) == [path]


def test_compare_reports_both_set_differences(monkeypatch):
    capture = SimpleNamespace(user_id=TARGET, fetch_page=Mock())
    def run_with(post_id):
        return SimpleNamespace(posts=[{"post_id": post_id, "creation_time": 1}],
                               unique_post_count=1, total_requests=1,
                               partitions_created=1, wall_seconds=0.01)
    monkeypatch.setattr(runner, "open_timeline", lambda *_: (capture, []))
    monkeypatch.setattr(runner, "sequential_fetch_posts", Mock(return_value=run_with("old")))
    monkeypatch.setattr(runner, "parallel_fetch_posts", Mock(return_value=run_with("new")))
    result = bare_scraper().get_user_posts(TARGET, mode="turbo", after="20261201",
                                           before="20261203", strategy="compare")
    assert result["comparison"]["status"] == "mismatch"
    assert result["comparison"]["only_in_sequential"] == ["old"]
    assert result["comparison"]["only_in_parallel"] == ["new"]
    assert result["stats"]["requests"] == 2


def test_explicit_standalone_reader_preserves_cursor_profile_and_json(monkeypatch, tmp_path):
    scraper = bare_scraper()
    start = 1796054400
    def read(*, before_time, cursor):
        assert before_time == start + 86400
        assert cursor in (None, "next")
        return SimpleNamespace(
            posts=[{"post_id": 12 if cursor is None else 11,
                    "creation_time": start + (10 if cursor is None else 1),
                    "comment_count": 3, "context": "貼文"}],
            next_cursor="next" if cursor is None else None, has_next_page=cursor is None,
            request_seconds=0.01, errors=[])

    factory = Mock(return_value=read)
    monkeypatch.setattr(runner, "open_profile", lambda *_: (HANDLE, TARGET, ["profile"]))
    monkeypatch.setattr(runner, "open_timeline", Mock(side_effect=AssertionError))
    path = tmp_path / "posts.json"
    result = scraper.get_user_posts(HANDLE, mode="turbo", after="20261201", before="20261202",
                                    workers=1, page_factory=factory, output_file=path)
    factory.assert_called_once_with(HANDLE)
    assert result == json.loads(path.read_text())
    assert result["profile"] == ["profile"]
    assert [p["post_id"] for p in result["posts"]] == ["12", "11"]
    assert result["posts"][0]["comment_rendering_instance.comments.total_count"] == 3
    assert result["stats"]["requests"] == 2
