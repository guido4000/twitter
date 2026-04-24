#!/usr/bin/env python3
"""Export the authenticated user's liked posts to JSON and CSV."""

from __future__ import annotations

import argparse
import csv
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from x_bookmarks import ApiClient, get_current_user_id, load_env_file, resolve_auth_config


DEFAULT_BASE_URL = "https://api.x.com"
DEFAULT_JSON_OUT = Path("output/likes.json")
DEFAULT_CSV_OUT = Path("output/likes.csv")


class PartialExportError(RuntimeError):
    def __init__(self, message: str, export_data: dict[str, Any]) -> None:
        super().__init__(message)
        self.export_data = export_data


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", help="Numeric X user id. If omitted, the script calls /2/users/me.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"API base URL. Default: {DEFAULT_BASE_URL}")
    parser.add_argument(
        "--env-file",
        type=Path,
        default=Path(".env"),
        help="Optional env file to load before reading credentials. Default: .env",
    )
    parser.add_argument(
        "--auth-mode",
        choices=["auto", "oauth1", "oauth2"],
        default="auto",
        help="Authentication mode. Default: auto-detect from environment variables.",
    )
    parser.add_argument(
        "--token-env",
        default="X_USER_ACCESS_TOKEN",
        help="Environment variable that contains the user access token.",
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=100,
        help="Page size for liked-post requests. X currently supports up to 100.",
    )
    parser.add_argument(
        "--max-rate-limit-sleep",
        type=int,
        help="If X asks for a longer sleep than this many seconds, stop instead of waiting.",
    )
    parser.add_argument(
        "--start-token",
        help="Optional pagination token to resume a previously interrupted export.",
    )
    parser.add_argument(
        "--recent",
        type=int,
        help="Download the most recent N liked posts. Recommended primary control for testing.",
    )
    parser.add_argument("--limit", type=int, help="Legacy alias for --recent.")
    parser.add_argument(
        "--since",
        help="Filter liked posts by post creation date >= YYYY-MM-DD. Note: X does not return when you liked a post.",
    )
    parser.add_argument(
        "--months",
        type=int,
        help="Alternative to --since. Keep posts created within the last N calendar months.",
    )
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT, help="JSON output path.")
    parser.add_argument("--csv-out", type=Path, default=DEFAULT_CSV_OUT, help="CSV output path.")
    return parser.parse_args()


def parse_since(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)


def subtract_months(today: date, months: int) -> date:
    year = today.year
    month = today.month - months
    while month <= 0:
        month += 12
        year -= 1

    max_day = days_in_month(year, month)
    day = min(today.day, max_day)
    return date(year, month, day)


def days_in_month(year: int, month: int) -> int:
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    return (next_month - date(year, month, 1)).days


def resolve_since_cutoff(args: argparse.Namespace) -> datetime | None:
    if args.since and args.months:
        raise SystemExit("Use either --since or --months, not both.")

    if args.since:
        return parse_since(args.since)

    if args.months is not None:
        if args.months < 1:
            raise SystemExit("--months must be >= 1.")
        today = datetime.now(UTC).date()
        cutoff_date = subtract_months(today, args.months)
        return datetime.combine(cutoff_date, datetime.min.time(), tzinfo=UTC)

    return None


def resolve_recent_limit(args: argparse.Namespace) -> int | None:
    if args.recent is not None and args.limit is not None and args.recent != args.limit:
        raise SystemExit("Use either --recent or --limit, not both with different values.")

    value = args.recent if args.recent is not None else args.limit
    if value is not None and value < 1:
        raise SystemExit("--recent must be >= 1.")
    return value


def parse_post_created_at(value: str) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def fetch_likes(
    client: ApiClient,
    user_id: str,
    max_results: int,
    limit: int | None,
    since_cutoff: datetime | None,
    start_token: str | None = None,
) -> dict[str, Any]:
    tweets: list[dict[str, Any]] = []
    seen_tweet_ids: set[str] = set()
    users_by_id: dict[str, dict[str, Any]] = {}
    media_by_key: dict[str, dict[str, Any]] = {}
    next_token: str | None = start_token

    while True:
        params: dict[str, Any] = {
            "max_results": min(max_results, 100),
            "tweet.fields": (
                "created_at,author_id,conversation_id,lang,public_metrics,"
                "referenced_tweets,entities,attachments,context_annotations"
            ),
            "expansions": "author_id,attachments.media_keys",
            "user.fields": "id,name,username,verified,protected",
            "media.fields": "media_key,type,url,preview_image_url,width,height,alt_text,duration_ms",
        }
        if next_token:
            params["pagination_token"] = next_token

        try:
            payload = client.get_json(f"/2/users/{user_id}/liked_tweets", params=params)
        except RuntimeError as exc:
            if tweets:
                raise PartialExportError(
                    str(exc),
                    {
                        "user_id": user_id,
                        "likes": tweets,
                        "includes": {
                            "users": sorted(users_by_id.values(), key=lambda item: item.get("id", "")),
                            "media": sorted(media_by_key.values(), key=lambda item: item.get("media_key", "")),
                        },
                        "partial": True,
                        "next_pagination_token": next_token,
                        "stop_reason": str(exc),
                    },
                ) from exc
            raise

        for user in payload.get("includes", {}).get("users", []):
            user_id_value = user.get("id")
            if user_id_value:
                users_by_id[user_id_value] = user

        for media in payload.get("includes", {}).get("media", []):
            media_key = media.get("media_key")
            if media_key:
                media_by_key[media_key] = media

        for tweet in payload.get("data", []):
            tweet_id = tweet.get("id")
            if not tweet_id or tweet_id in seen_tweet_ids:
                continue

            created_at = parse_post_created_at(tweet.get("created_at", ""))
            if since_cutoff and created_at and created_at < since_cutoff:
                continue

            seen_tweet_ids.add(tweet_id)
            tweets.append(tweet)

            if limit is not None and len(tweets) >= limit:
                break

        if limit is not None and len(tweets) >= limit:
            tweets = tweets[:limit]
            break

        next_token = payload.get("meta", {}).get("next_token")
        if not next_token:
            break

    return {
        "user_id": user_id,
        "likes": tweets,
        "includes": {
            "users": sorted(users_by_id.values(), key=lambda item: item.get("id", "")),
            "media": sorted(media_by_key.values(), key=lambda item: item.get("media_key", "")),
        },
        "partial": False,
        "next_pagination_token": None,
        "stop_reason": None,
    }


def build_csv_rows(export_data: dict[str, Any]) -> list[dict[str, Any]]:
    author_by_id = {
        user["id"]: user
        for user in export_data.get("includes", {}).get("users", [])
        if "id" in user
    }

    rows: list[dict[str, Any]] = []
    for tweet in export_data.get("likes", []):
        public_metrics = tweet.get("public_metrics") or {}
        author = author_by_id.get(tweet.get("author_id", ""), {})
        username = author.get("username")
        post_id = tweet.get("id", "")

        if username and post_id:
            post_url = f"https://x.com/{username}/status/{post_id}"
        elif post_id:
            post_url = f"https://x.com/i/web/status/{post_id}"
        else:
            post_url = ""

        rows.append(
            {
                "id": post_id,
                "created_at": tweet.get("created_at", ""),
                "author_id": tweet.get("author_id", ""),
                "author_username": username or "",
                "author_name": author.get("name", ""),
                "lang": tweet.get("lang", ""),
                "liked_url": post_url,
                "text": tweet.get("text", "").replace("\r\n", "\n").replace("\r", "\n"),
                "like_count": public_metrics.get("like_count", ""),
                "retweet_count": public_metrics.get("retweet_count", ""),
                "reply_count": public_metrics.get("reply_count", ""),
                "quote_count": public_metrics.get("quote_count", ""),
            }
        )
    return rows


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "id",
        "created_at",
        "author_id",
        "author_username",
        "author_name",
        "lang",
        "liked_url",
        "text",
        "like_count",
        "retweet_count",
        "reply_count",
        "quote_count",
    ]

    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    args = parse_args()
    load_env_file(args.env_file)
    auth_config = resolve_auth_config(args)
    client = ApiClient(
        base_url=args.base_url.rstrip("/"),
        max_rate_limit_sleep=args.max_rate_limit_sleep,
        **auth_config,
    )

    since_cutoff = resolve_since_cutoff(args)
    recent_limit = resolve_recent_limit(args)
    user_id = args.user_id or get_current_user_id(client)
    try:
        payload_source = fetch_likes(
            client,
            user_id=user_id,
            max_results=args.max_results,
            limit=recent_limit,
            since_cutoff=since_cutoff,
            start_token=args.start_token,
        )
        exit_code = 0
    except PartialExportError as exc:
        payload_source = exc.export_data
        exit_code = 2

    # Keep the write path shared for complete and partial exports.
    payload = {
        "exported_at": datetime.now(UTC).isoformat(),
        "user_id": payload_source["user_id"],
        "mode": "likes",
        "time_basis": "tweet_created_at",
        "since": since_cutoff.date().isoformat() if since_cutoff else None,
        "months": args.months,
        "recent": recent_limit,
        "partial": payload_source.get("partial", False),
        "next_pagination_token": payload_source.get("next_pagination_token"),
        "stop_reason": payload_source.get("stop_reason"),
        "like_count": len(payload_source["likes"]),
        "likes": payload_source["likes"],
        "includes": payload_source["includes"],
    }
    rows = build_csv_rows(payload_source)

    write_json(args.json_out, payload)
    write_csv(args.csv_out, rows)

    print(f"Exported {len(rows)} liked posts to {args.json_out} and {args.csv_out}")
    if exit_code == 2:
        print(
            "Export stopped early. Check next_pagination_token and stop_reason in the JSON output to resume later.",
            file=sys.stderr,
        )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
