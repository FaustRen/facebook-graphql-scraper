"""Run a turbo or legacy collection. See python -m fb_graphql_scraper.example --help."""
import argparse
import json
from importlib import import_module
from pathlib import Path


def _load_factory(spec):
    module_name, separator, name = spec.partition(":")
    if not (module_name and separator and name.isidentifier()):
        raise argparse.ArgumentTypeError("Use an importable module:function for --page-factory")
    try:
        factory = getattr(import_module(module_name), name)
    except (ImportError, AttributeError) as exc:
        raise argparse.ArgumentTypeError(f"Could not load {spec}: {exc}") from exc
    if not callable(factory):
        raise argparse.ArgumentTypeError(f"{spec} must be callable")
    return factory


def main(argv=None):
    parser = argparse.ArgumentParser(description="Collect posts from a public Facebook profile.")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("profile", help="Public Facebook username or numeric ID")
    common.add_argument("--driver-path", help="Path to a ChromeDriver; omit to let Selenium Manager provide one")
    common.add_argument("--open-browser", action="store_true", help="Show the Chrome window")
    common.add_argument("--quiet", action="store_true", help="Disable optional progress messages")
    modes = parser.add_subparsers(dest="mode", required=True)

    turbo = modes.add_parser("turbo", parents=[common], help="Fetch one page or a date range")
    turbo.add_argument("--after", help="Inclusive date, YYYYMMDD, Asia/Taipei")
    turbo.add_argument("--before", help="Exclusive date, YYYYMMDD, Asia/Taipei (default: now)")
    turbo.add_argument("--strategy", choices=("page", "sequential", "parallel", "compare"),
                       help="Default: one page without --after, parallel with --after")
    turbo.add_argument("--workers", type=int, help="Parallel workers (default: 2 for a range)")
    turbo.add_argument("--partitions", type=int, help="Initial date intervals (default: workers)")
    turbo.add_argument("--dynamic", action="store_true", default=None,
                       help="Let idle workers split remaining date intervals")
    turbo.add_argument("--page-factory", type=_load_factory, metavar="MODULE:FUNCTION",
                       help="Use your own importable public page reader")
    turbo.add_argument("--output-file", type=Path, help="Save the complete result as UTF-8 JSON")
    legacy = modes.add_parser("legacy", parents=[common], help="Use the original day-limit API")
    legacy.add_argument("--days-limit", type=int, default=61, help="Days back from today (default: 61)")
    args = parser.parse_args(argv)

    from fb_graphql_scraper.facebook_graphql_scraper import FacebookGraphqlScraper

    with FacebookGraphqlScraper(driver_path=args.driver_path, open_browser=args.open_browser) as scraper:
        if args.mode == "legacy":
            result = scraper.get_user_posts(
                args.profile, days_limit=args.days_limit, display_progress=not args.quiet
            )
            print(f"{len(result['posts'])} posts")
            return 0

        result = scraper.get_user_posts(
            args.profile,
            mode="turbo",
            after=args.after,
            before=args.before,
            workers=args.workers,
            strategy=args.strategy,
            partitions=args.partitions,
            dynamic=args.dynamic,
            page_factory=args.page_factory,
            output_file=args.output_file,
            display_progress=not args.quiet,
        )

    print(json.dumps(result["stats"], indent=2))
    if args.output_file:
        print(f"Saved {len(result['posts'])} posts to {args.output_file.resolve()}")
    if "comparison" in result:
        comparison = result["comparison"]
        print(json.dumps(comparison, indent=2))
        return {"match": 0, "mismatch": 1, "empty": 3}[comparison["status"]]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
