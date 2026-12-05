"""Adapt a public single-page fetcher from the standalone turbo project."""
import sys
from dataclasses import dataclass
from typing import Callable

from .transport import Page, TimelineError, normalize_post


@dataclass
class StandaloneTimeline:
    user_id: str
    fetch: Callable
    display_progress: bool

    def fetch_page(self, before_time, cursor=None):
        page = self.fetch(before_time=before_time, cursor=cursor)
        if page.errors:
            raise TimelineError("Standalone timeline returned an upstream error")
        if type(page.has_next_page) is not bool:
            raise TimelineError("Standalone timeline is missing boolean has_next_page")
        if page.has_next_page and not (isinstance(page.next_cursor, str) and page.next_cursor):
            raise TimelineError("Standalone timeline reports another page without a valid cursor")
        posts = [normalize_post(row, self.user_id) for row in page.posts]
        if self.display_progress:
            print(f"[turbo] before={before_time} posts={len(posts)} "
                  f"has_next_page={page.has_next_page}", file=sys.stderr)
        return Page(posts, page.has_next_page, page.next_cursor, page.request_seconds)
