"""Resolve a public Facebook username to the numeric ID used by timeline queries."""

import json
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

import requests

_FB_HOSTS = {"www.facebook.com", "facebook.com", "web.facebook.com", "m.facebook.com"}


def _walk_json(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_json(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_json(child)


class MissingProfileID(ValueError):
    """The profile document did not include a usable public ID."""


def profile_url(username: str) -> str:
    handle = username.strip().removeprefix("@")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", handle):
        raise ValueError("Expected a Facebook username such as example.page")
    return f"https://www.facebook.com/{handle}"


def _check_profile_url(url, handle):
    """Check the destination and return its ID if Facebook uses a numeric URL."""
    parsed = urlsplit(url)
    if parsed.scheme in {"http", "https"} and parsed.hostname in _FB_HOSTS:
        path = parsed.path.rstrip("/")
        if path.casefold() == f"/{handle}".casefold():
            return None
        if path == "/profile.php":
            ids = parse_qs(parsed.query).get("id", [])
            if len(ids) == 1 and re.fullmatch(r"[1-9][0-9]*", ids[0]):
                return ids[0]
        match = re.fullmatch(r"/(?:people/[^/]+/)?([1-9][0-9]*)", path)
        if match:
            return match[1]
    raise ValueError(f"Facebook did not return the requested public profile for {handle!r}")


class _ProfilePage(HTMLParser):
    def __init__(self, handle):
        super().__init__()
        self.handle = handle.casefold()
        self.ids = set()
        self.canonical_urls = set()
        self.in_head = True
        self.in_json_script = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "body":
            self.in_head = False
        elif tag == "script":
            self.in_json_script = attrs.get("type") == "application/json"
        elif self.in_head and tag == "link" and "canonical" in (attrs.get("rel") or "").split():
            if attrs.get("href"):
                self.canonical_urls.add(attrs["href"])
        elif self.in_head and tag == "meta":
            prop = attrs.get("property")
            content = attrs.get("content") or ""
            if prop == "og:url" and content:
                self.canonical_urls.add(content)
            elif prop in {"al:android:url", "al:ios:url"}:
                match = re.fullmatch(r"fb://profile/([1-9][0-9]*)/?(?:[?#].*)?", content)
                if match:
                    self.ids.add(match[1])

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_json_script = False
        elif tag == "head":
            self.in_head = False

    def handle_data(self, data):
        if not self.in_json_script or '"userVanity"' not in data or '"userID"' not in data:
            return
        try:
            document = json.loads(data)
        except ValueError:
            return
        for obj in _walk_json(document):
            vanity = obj.get("userVanity")
            if isinstance(vanity, str) and vanity.casefold() == self.handle:
                user_id = str(obj.get("userID"))
                if re.fullmatch(r"[1-9][0-9]*", user_id):
                    self.ids.add(user_id)


def get_user_id(username: str) -> str:
    """Look up one public profile over HTTP. Return decimal digits as a string."""
    url = profile_url(username)
    handle = urlsplit(url).path[1:]
    try:
        response = requests.get(url, headers={"Accept": "text/html"}, timeout=30)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise ValueError(f"Could not load Facebook profile {handle!r}: {exc}") from exc

    return profile_id_from_html(handle, response.url, response.text)


def profile_id_from_html(handle: str, url: str, html: str) -> str:
    """Resolve from the browser's existing document without another navigation."""
    redirected_id = _check_profile_url(url, handle)
    page = _ProfilePage(handle)
    page.feed(html)
    page.close()
    if not page.ids:
        raise MissingProfileID(f"No public profile ID found for {handle!r}")
    if redirected_id:
        page.ids.add(redirected_id)
    for canonical in page.canonical_urls:
        canonical_id = _check_profile_url(urljoin(url, canonical), handle)
        if canonical_id:
            page.ids.add(canonical_id)
    if len(page.ids) != 1:
        raise ValueError(f"Conflicting Facebook profile IDs for {handle!r}")
    return next(iter(page.ids))
