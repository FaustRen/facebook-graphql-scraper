"""One public timeline page per HTTP request; no shared browser or mutable cursor."""
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import perf_counter
from urllib.parse import parse_qs

import requests

from ..utils.utils import (
    find_creation, find_feedback_with_subscription_target_id, find_message_text,
    find_owning_profile,
)

GRAPHQL_URL = "https://www.facebook.com/api/graphql/"
OPERATION = "ProfileCometTimelineFeedRefetchQuery"
_CONNECTIONS = ("timeline_list_feed_units", "timeline_feed_units")
# Facebook rejects this operation (error 1357054) when the Fetch Metadata headers a browser
# sends with a same-origin XHR are missing, so they are replayed or defaulted. Cookies and
# authorization headers are never copied.
_FETCH_METADATA = {"sec-fetch-dest": "empty", "sec-fetch-mode": "cors",
                   "sec-fetch-site": "same-origin"}
_REPLAY_HEADERS = frozenset({
    "accept", "accept-language", "content-type", "user-agent", "origin", "referer",
    "x-fb-friendly-name", "x-fb-lsd", *_FETCH_METADATA})


class TimelineError(RuntimeError):
    """The public timeline did not provide a complete, usable page."""


@dataclass
class Page:
    posts: list
    has_next_page: bool
    next_cursor: str | None
    request_seconds: float = 0
    errors: tuple = ()  # A GraphQL error raises before a page reaches the scheduler.


def normalize_post(row, target):
    """Map either reader's flat post fields to the public timeline schema."""
    if not isinstance(row, dict):
        raise TimelineError("Expected a timeline post object")
    raw_id = row.get("post_id")
    timestamp = row.get("creation_time")
    if type(raw_id) not in (str, int) or not str(raw_id).strip() or type(timestamp) is not int:
        raise TimelineError("Timeline post is missing its ID or integer creation time")
    post_id = str(raw_id)
    try:
        published = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise TimelineError("Timeline post creation time is outside the supported range") from exc
    return {
        "post_id": post_id,
        "post_url": f"https://www.facebook.com/{post_id}",
        "username_or_userid": target,
        "owing_profile": row.get("owning_profile"),
        "published_date": published.strftime("%Y-%m-%d %H:%M:%S"),
        "published_date2": published.date().isoformat(),
        "time": timestamp,
        "creation_time": timestamp,  # partition key, removed at the public API boundary
        "reaction_count.count": row.get("reaction_count"),
        "comment_rendering_instance.comments.total_count": row.get("comment_count"),
        "share_count.count": row.get("share_count"),
        "sub_reactions": row.get("sub_reactions") or {},
        "context": row.get("context"),
        "video_view_count": row.get("video_view_count"),
    }


def _post(node, target):
    if not isinstance(node, dict):
        raise TimelineError("Missing timeline post node")
    feedback = find_feedback_with_subscription_target_id(node) or {}
    timestamp = find_creation(node)
    if timestamp is None:
        timestamp = node.get("creation_time")
    reactions = (feedback.get("top_reactions") or {}).get("edges") or []
    comments = (feedback.get("comment_rendering_instance") or {}).get("comments") or {}
    return normalize_post({
        "post_id": feedback.get("subscription_target_id"),
        "creation_time": timestamp,
        "owning_profile": find_owning_profile(node),
        "reaction_count": (feedback.get("reaction_count") or {}).get("count"),
        "comment_count": comments.get("total_count"),
        "share_count": (feedback.get("share_count") or {}).get("count"),
        "sub_reactions": {edge["node"]["localized_name"]: edge["reaction_count"] for edge in reactions},
        "context": find_message_text(node),
        "video_view_count": feedback.get("video_view_count"),
    }, target)


def response_documents(body):
    """Yield response fragments; stop on either Facebook error envelope."""
    for line in body.removeprefix("for (;;);").splitlines():
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError as exc:
            raise TimelineError("Timeline returned an invalid JSON document") from exc
        if not isinstance(message, dict):
            raise TimelineError("Expected a timeline response object")
        if message.get("error"):
            code = message["error"]
            raise TimelineError(f"Timeline request rejected, code={code!r}")
        errors = message.get("errors")
        if errors:
            first = errors[0]
            code = first.get("code") if isinstance(first, dict) else None
            raise TimelineError(f"Timeline returned {len(errors)} GraphQL error(s), code={code!r}")
        yield message


def parse_page(body, target):
    """Handle grouped initial edges and incremental JSON lines without counting nested posts."""
    posts = []
    info = {}
    for message in response_documents(body):
        data = message.get("data")
        if not isinstance(data, dict):
            continue
        node = data.get("node", data)
        if not isinstance(node, dict):
            continue
        path = message.get("path") or []
        suffix = next((path[i + 1:] for i, key in enumerate(path) if key in _CONNECTIONS), None)
        connection = next((node[key] for key in _CONNECTIONS if isinstance(node.get(key), dict)), None)
        if suffix == []:
            connection = data
        if connection is not None:
            for edge in connection.get("edges", []):
                posts.append(_post(edge.get("node") if isinstance(edge, dict) else None, target))
            info.update(connection.get("page_info") or {})
        elif suffix == ["page_info"]:
            info.update(data)
        elif (suffix and len(suffix) in (2, 3) and suffix[0] == "edges"
              and isinstance(suffix[1], int) and suffix[2:] in ([], ["node"])):
            posts.append(_post(node, target))
        elif not path and find_feedback_with_subscription_target_id(node):
            posts.append(_post(node, target))
        if not path:
            info.update(data.get("page_info") or {})
    more = info.get("has_next_page")
    cursor = info.get("end_cursor")
    if type(more) is not bool:
        raise TimelineError("Missing boolean timeline page_info.has_next_page")
    if more and not (isinstance(cursor, str) and cursor):
        raise TimelineError("Timeline reports another page without an end_cursor")
    return Page(posts, more, cursor)


@dataclass(frozen=True, repr=False)
class TimelineRequest:
    user_id: str
    form: dict = field(repr=False)
    variables: dict = field(repr=False)
    headers: dict = field(repr=False)
    display_progress: bool = False

    @classmethod
    def from_request(cls, request, user_id, display_progress):
        if request.url != GRAPHQL_URL or request.method != "POST" or not request.body:
            return None
        try:
            fields = parse_qs(request.body.decode("utf-8"), keep_blank_values=True)
            form = {k: values[0] if len(values) == 1 else values for k, values in fields.items()}
            name = form.get("fb_api_req_friendly_name") or request.headers.get("x-fb-friendly-name")
            if name != OPERATION or not isinstance(form.get("doc_id"), str) or not form["doc_id"]:
                return None
            variables = json.loads(form.pop("variables"))
            if not isinstance(variables, dict) or str(variables.get("id")) != user_id:
                return None
        except (KeyError, TypeError, UnicodeError, ValueError):
            return None
        # Only use the public, logged-out operation. No cookies or authorization are copied.
        if any(form.get(k) not in (None, "", "0") for k in ("av", "__user")):
            raise TimelineError("Turbo requires a logged-out public timeline")
        for key in ("fb_dtsg", "access_token", "__s", "__hsi", "jazoest"):
            form.pop(key, None)
        headers = dict(_FETCH_METADATA)
        headers.update((k.lower(), v) for k, v in request.headers.items()
                       if k.lower() in _REPLAY_HEADERS)
        return cls(user_id, form, variables, headers, display_progress)

    def fetch_page(self, before_time, cursor=None):
        variables = dict(self.variables, id=self.user_id, beforeTime=before_time,
                         afterTime=None, cursor=cursor, omitPinnedPost=True)
        form = dict(self.form, variables=json.dumps(variables, separators=(",", ":")))
        start = perf_counter()
        response = requests.post(GRAPHQL_URL, data=form, headers=self.headers,
                                 timeout=30, allow_redirects=False)
        response.raise_for_status()
        if response.is_redirect:
            raise TimelineError("Public timeline request was redirected")
        page = parse_page(response.content.decode("utf-8"), self.user_id)
        page.request_seconds = perf_counter() - start
        if self.display_progress:
            print(f"[turbo] before={before_time} posts={len(page.posts)} "
                  f"has_next_page={page.has_next_page}", file=sys.stderr)
        return page
