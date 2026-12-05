"""Reproduce the README's offline comparison from a source checkout."""
import json
from statistics import median

from fb_graphql_scraper.turbo.pagination import parallel_fetch_posts, sequential_fetch_posts

from .datasets import generate_dataset
from .mock_api import MockFacebookAPI


def main():
    tail = 1_795_190_400
    head = tail + 14 * 86_400 - 1
    dataset = generate_dataset(head, tail, 240, seed=41)
    expected = [post.post_id for post in dataset]
    timings = {"sequential": [], "parallel": []}
    requests = {}
    for trial in range(5):
        order = ("sequential", "parallel") if trial % 2 == 0 else ("parallel", "sequential")
        for strategy in order:
            fetch = MockFacebookAPI(
                dataset, page_size=3, base_latency=0.020, latency_jitter=0,
                short_page_probability=0, seed=41,
            ).make_fetcher()
            if strategy == "sequential":
                run = sequential_fetch_posts(fetch, head=head, tail=tail)
            else:
                run = parallel_fetch_posts(fetch, head=head, tail=tail, workers=4)
            if [post["post_id"] for post in run.posts] != expected:
                raise RuntimeError(f"{strategy} did not reproduce the fixture's ordered post IDs")
            timings[strategy].append(run.wall_seconds)
            requests[strategy] = run.total_requests

    summary = {
        strategy: {
            "median_seconds": round(median(samples), 3),
            "requests": requests[strategy],
            "verified_posts": len(expected),
        }
        for strategy, samples in timings.items()
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
