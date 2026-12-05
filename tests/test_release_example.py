import json
import sys
from types import ModuleType
from unittest.mock import Mock

import pytest

from fb_graphql_scraper import example
from fb_graphql_scraper import facebook_graphql_scraper as core
from fb_graphql_scraper.turbo import ReaderPage, TimelineError, runner


@pytest.fixture
def local_profile(monkeypatch):
    # Exercise the real public class and the example without connecting to Facebook.
    page = Mock()
    monkeypatch.setattr(core, "BasePage", Mock())
    monkeypatch.setattr(core, "PageOptional", Mock(return_value=page))
    monkeypatch.setattr(core, "time", Mock())
    monkeypatch.setattr(runner, "open_profile", lambda *_: ("example.page", "42", ["Public profile"]))
    return page


def test_example_uses_selected_reader_and_writes_complete_json(local_profile, monkeypatch, tmp_path, capsys):
    provider = ModuleType("public_reader")
    read_page = Mock(return_value=ReaderPage(
        posts=[{"post_id": 101, "creation_time": 1795406400, "reaction_count": 2}],
        has_next_page=False, next_cursor=None, request_seconds=0.2,
    ))
    provider.make_fetch_page = Mock(return_value=read_page)
    monkeypatch.setitem(sys.modules, provider.__name__, provider)
    path = tmp_path / "posts.json"
    code = example.main(["turbo", "example.page", "--before", "20261128", "--quiet",
                         "--page-factory", "public_reader:make_fetch_page", "--output-file", str(path)])
    assert code == 0
    provider.make_fetch_page.assert_called_once_with("example.page")
    read_page.assert_called_once_with(before_time=1795795200, cursor=None)
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["posts"][0]["reaction_count.count"] == 2
    assert result["posts"][0]["published_date"] == "2026-11-23 04:00:00"
    assert str(path) in capsys.readouterr().out
    local_profile.quit_driver.assert_called_once()


def test_cli_legacy_keeps_day_limit_and_closes_browser(local_profile, monkeypatch):
    read = Mock(return_value={"posts": []})
    monkeypatch.setattr(core.FacebookGraphqlScraper, "_get_legacy_posts", read)
    assert example.main(["legacy", "example.page", "--days-limit", "20", "--quiet"]) == 0
    read.assert_called_once_with("example.page", 20, False)
    local_profile.quit_driver.assert_called_once()


def test_reader_errors_propagate_with_stage_and_keep_previous_output(local_profile, tmp_path):
    rejection = ValueError("Upstream error, code=1357054")
    reader = Mock(side_effect=rejection)
    output = tmp_path / "result.json"
    output.write_text("previous result", encoding="utf-8")
    with pytest.raises(ValueError) as raised:
        with core.FacebookGraphqlScraper() as scraper:
            scraper.get_user_posts("example.page", mode="turbo", before="20261128",
                                   page_factory=lambda _: reader, output_file=output)
    assert raised.value is rejection
    assert raised.value.__notes__ == ["Turbo custom reader, first page, before_time=1795795200."]
    assert output.read_text(encoding="utf-8") == "previous result"
    scraper.close()
    local_profile.quit_driver.assert_called_once()


@pytest.mark.parametrize("page", [
    ReaderPage([{"post_id": None, "creation_time": 10}], False, None),
    ReaderPage([{"post_id": "one", "creation_time": True}], False, None),
    ReaderPage([], True, 42),
])
def test_malformed_reader_results_fail_without_publishing_json(local_profile, tmp_path, page):
    output = tmp_path / "posts.json"
    with core.FacebookGraphqlScraper() as scraper, pytest.raises(TimelineError):
        scraper.get_user_posts("example.page", mode="turbo", before="20261128",
                               page_factory=lambda _: lambda **kwargs: page, output_file=output)
    assert not output.exists()
