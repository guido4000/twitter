#!/usr/bin/env python3
"""Export the authenticated user's X bookmarks to JSON and CSV."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "https://api.x.com"
DEFAULT_JSON_OUT = Path("output/bookmarks.json")
DEFAULT_CSV_OUT = Path("output/bookmarks.csv")


@dataclass
class ApiClient:
    base_url: str
    auth_mode: str
    token: str | None = None
    token_env_name: str | None = None
    refresh_token: str | None = None
    refresh_token_env_name: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    env_file: Path | None = None
    api_key: str | None = None
    api_secret: str | None = None
    access_token: str | None = None
    access_token_secret: str | None = None
    max_rate_limit_sleep: int | None = None

    def build_headers(self, method: str, url: str, params: dict[str, Any] | None = None) -> dict[str, str]:
        if self.auth_mode == "oauth2":
            if not self.token:
                raise RuntimeError("OAuth 2.0 mode selected but no user access token is configured.")
            return {
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/json",
                "User-Agent": "x-bookmarks-export/1.0",
            }

        if self.auth_mode == "oauth1":
            if not all([self.api_key, self.api_secret, self.access_token, self.access_token_secret]):
                raise RuntimeError("OAuth 1.0a mode selected but one or more keys are missing.")
            auth_header = build_oauth1_header(
                method=method,
                url=url,
                params=params or {},
                consumer_key=self.api_key,
                consumer_secret=self.api_secret,
                access_token=self.access_token,
                access_token_secret=self.access_token_secret,
            )
            return {
                "Authorization": auth_header,
                "Accept": "application/json",
                "User-Agent": "x-bookmarks-export/1.0",
            }

        raise RuntimeError(f"Unsupported auth mode: {self.auth_mode}")

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        query = urlencode(params or {})
        url = f"{self.base_url}{path}"
        if query:
            url = f"{url}?{query}"

        attempted_refresh = False
        while True:
            try:
                request = Request(
                    url,
                    headers=self.build_headers(method="GET", url=f"{self.base_url}{path}", params=params),
                    method="GET",
                )
                with urlopen(request) as response:
                    body = response.read().decode("utf-8")
                    return json.loads(body)
            except HTTPError as exc:
                if exc.code == 429:
                    reset_at = exc.headers.get("x-rate-limit-reset")
                    if reset_at and reset_at.isdigit():
                        wait_seconds = max(1, int(reset_at) - int(time.time()) + 1)
                        if self.max_rate_limit_sleep is not None and wait_seconds > self.max_rate_limit_sleep:
                            raise RuntimeError(
                                f"Rate limited by X API. Wait would be {wait_seconds} seconds, which exceeds "
                                f"--max-rate-limit-sleep={self.max_rate_limit_sleep}."
                            ) from exc
                        print(
                            f"Rate limited by X API. Sleeping for {wait_seconds} seconds...",
                            file=sys.stderr,
                        )
                        time.sleep(wait_seconds)
                        continue

                if exc.code == 401 and self.auth_mode == "oauth2" and not attempted_refresh and self.refresh_token:
                    attempted_refresh = True
                    self.refresh_oauth2_token()
                    continue

                error_body = exc.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"X API request failed ({exc.code}) for {url}: {error_body}") from exc
            except URLError as exc:
                raise RuntimeError(f"Network error while calling {url}: {exc}") from exc

    def refresh_oauth2_token(self) -> None:
        if not self.refresh_token:
            raise RuntimeError("Cannot refresh OAuth 2.0 token: missing refresh token.")
        if not self.client_id:
            raise RuntimeError("Cannot refresh OAuth 2.0 token: missing client id.")

        body_params = {
            "refresh_token": self.refresh_token,
            "grant_type": "refresh_token",
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": "x-bookmarks-export/1.0",
        }

        if self.client_secret:
            basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {basic}"
        else:
            body_params["client_id"] = self.client_id

        request = Request(
            f"{self.base_url}/2/oauth2/token",
            data=urlencode(body_params).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        try:
            with urlopen(request) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"OAuth refresh failed ({exc.code}): {error_body}") from exc
        except URLError as exc:
            raise RuntimeError(f"Network error while refreshing OAuth token: {exc}") from exc

        new_access_token = payload.get("access_token")
        if not new_access_token:
            raise RuntimeError(f"OAuth refresh response did not include access_token: {payload}")

        self.token = new_access_token
        if self.token_env_name:
            os.environ[self.token_env_name] = new_access_token
        persist_env_value(self.env_file, self.token_env_name or "X_USER_ACCESS_TOKEN", new_access_token)

        new_refresh_token = payload.get("refresh_token")
        if new_refresh_token:
            self.refresh_token = new_refresh_token
            if self.refresh_token_env_name:
                os.environ[self.refresh_token_env_name] = new_refresh_token
            persist_env_value(self.env_file, self.refresh_token_env_name or "REFRESH", new_refresh_token)


def oauth_percent_encode(value: str) -> str:
    return quote(value, safe="~-._")


def build_oauth1_header(
    method: str,
    url: str,
    params: dict[str, Any],
    consumer_key: str,
    consumer_secret: str,
    access_token: str,
    access_token_secret: str,
) -> str:
    oauth_params = {
        "oauth_consumer_key": consumer_key,
        "oauth_nonce": secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": access_token,
        "oauth_version": "1.0",
    }

    signature_params: list[tuple[str, str]] = []
    for key, value in {**params, **oauth_params}.items():
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            for item in value:
                signature_params.append((oauth_percent_encode(str(key)), oauth_percent_encode(str(item))))
        else:
            signature_params.append((oauth_percent_encode(str(key)), oauth_percent_encode(str(value))))

    signature_params.sort()
    parameter_string = "&".join(f"{key}={value}" for key, value in signature_params)
    signature_base_string = "&".join(
        [
            method.upper(),
            oauth_percent_encode(url),
            oauth_percent_encode(parameter_string),
        ]
    )

    signing_key = "&".join(
        [
            oauth_percent_encode(consumer_secret),
            oauth_percent_encode(access_token_secret),
        ]
    )
    digest = hmac.new(
        signing_key.encode("utf-8"),
        signature_base_string.encode("utf-8"),
        hashlib.sha1,
    ).digest()
    oauth_params["oauth_signature"] = base64.b64encode(digest).decode("ascii")

    header_values = ", ".join(
        f'{oauth_percent_encode(key)}="{oauth_percent_encode(value)}"'
        for key, value in sorted(oauth_params.items())
    )
    return f"OAuth {header_values}"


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
        help="Page size for bookmark requests. X currently supports up to 100.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Optional cap on the total number of bookmarks to export.",
    )
    parser.add_argument(
        "--max-rate-limit-sleep",
        type=int,
        help="If X asks for a longer sleep than this many seconds, stop instead of waiting.",
    )
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT, help="JSON output path.")
    parser.add_argument("--csv-out", type=Path, default=DEFAULT_CSV_OUT, help="CSV output path.")
    return parser.parse_args()


def load_env_file(path: Path) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()

        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue

        value = value.strip()
        if value and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]

        os.environ.setdefault(key, value)


def persist_env_value(path: Path | None, key: str, value: str) -> None:
    os.environ[key] = value
    if path is None:
        return

    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    updated = False
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(f"{key}="):
            new_lines.append(f"{key}={value}")
            updated = True
        else:
            new_lines.append(line)

    if not updated:
        new_lines.append(f"{key}={value}")

    path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def first_env(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return None


def first_present_env_name(*names: str) -> str | None:
    for name in names:
        if os.getenv(name):
            return name
    return None


def resolve_auth_config(args: argparse.Namespace) -> dict[str, Any]:
    token_env_name = first_present_env_name(
        args.token_env,
        "USER_ACCESS_TOKEN",
        "X_OAUTH2_ACCESS_TOKEN",
        "ACCESS",
    )
    oauth2_token = first_env(
        args.token_env,
        "USER_ACCESS_TOKEN",
        "X_OAUTH2_ACCESS_TOKEN",
        "ACCESS",
    )
    refresh_token_env_name = first_present_env_name(
        "X_OAUTH2_REFRESH_TOKEN",
        "REFRESH",
        "REFRESH_TOKEN",
    )
    refresh_token = first_env("X_OAUTH2_REFRESH_TOKEN", "REFRESH", "REFRESH_TOKEN")
    client_id = first_env("CLIENT_ID", "X_CLIENT_ID")
    client_secret = first_env("CLIENT_SECRET", "X_CLIENT_SECRET")
    oauth1_config = {
        "api_key": first_env("X_API_KEY", "API_KEY"),
        "api_secret": first_env("X_API_SECRET", "API_SECRET"),
        "access_token": first_env("X_ACCESS_TOKEN", "ACCESS_TOKEN"),
        "access_token_secret": first_env("X_ACCESS_TOKEN_SECRET", "ACCESS_TOKEN_SECRET"),
    }
    oauth1_ready = all(oauth1_config.values())

    if args.auth_mode == "oauth2":
        if not oauth2_token:
            raise SystemExit(
                f"Missing token. Set {args.token_env} or USER_ACCESS_TOKEN to a valid X user access token."
            )
        return {
            "auth_mode": "oauth2",
            "token": oauth2_token,
            "token_env_name": token_env_name or args.token_env,
            "refresh_token": refresh_token,
            "refresh_token_env_name": refresh_token_env_name or "REFRESH",
            "client_id": client_id,
            "client_secret": client_secret,
            "env_file": args.env_file,
        }

    if args.auth_mode == "oauth1":
        if not oauth1_ready:
            raise SystemExit(
                "Missing OAuth 1.0a credentials. Set X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, and "
                "X_ACCESS_TOKEN_SECRET."
            )
        return {"auth_mode": "oauth1", **oauth1_config}

    if oauth2_token:
        return {
            "auth_mode": "oauth2",
            "token": oauth2_token,
            "token_env_name": token_env_name or args.token_env,
            "refresh_token": refresh_token,
            "refresh_token_env_name": refresh_token_env_name or "REFRESH",
            "client_id": client_id,
            "client_secret": client_secret,
            "env_file": args.env_file,
        }

    if oauth1_ready:
        return {"auth_mode": "oauth1", **oauth1_config}

    raise SystemExit(
        "No usable credentials found. Set either X_USER_ACCESS_TOKEN for OAuth 2.0, or "
        "X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, and X_ACCESS_TOKEN_SECRET for OAuth 1.0a."
    )


def get_current_user_id(client: ApiClient) -> str:
    payload = client.get_json("/2/users/me", params={"user.fields": "id,username"})
    data = payload.get("data") or {}
    user_id = data.get("id")
    if not user_id:
        raise RuntimeError(f"Could not resolve current user id from /2/users/me: {payload}")
    return str(user_id)


def fetch_bookmarks(client: ApiClient, user_id: str, max_results: int, limit: int | None) -> dict[str, Any]:
    tweets: list[dict[str, Any]] = []
    seen_tweet_ids: set[str] = set()
    users_by_id: dict[str, dict[str, Any]] = {}
    media_by_key: dict[str, dict[str, Any]] = {}
    next_token: str | None = None

    while True:
        params: dict[str, Any] = {
            "max_results": min(max_results, 100),
            "tweet.fields": (
                "created_at,author_id,conversation_id,lang,public_metrics,"
                "referenced_tweets,entities,attachments"
            ),
            "expansions": "author_id,attachments.media_keys",
            "user.fields": "id,name,username,verified,protected",
            "media.fields": "media_key,type,url,preview_image_url,width,height,alt_text,duration_ms",
        }
        if next_token:
            params["pagination_token"] = next_token

        payload = client.get_json(f"/2/users/{user_id}/bookmarks", params=params)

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
            if tweet_id and tweet_id not in seen_tweet_ids:
                seen_tweet_ids.add(tweet_id)
                tweets.append(tweet)

        if limit is not None and len(tweets) >= limit:
            tweets = tweets[:limit]
            break

        next_token = payload.get("meta", {}).get("next_token")
        if not next_token:
            break

    return {
        "user_id": user_id,
        "bookmarks": tweets,
        "includes": {
            "users": sorted(users_by_id.values(), key=lambda item: item.get("id", "")),
            "media": sorted(media_by_key.values(), key=lambda item: item.get("media_key", "")),
        },
    }


def build_csv_rows(export_data: dict[str, Any]) -> list[dict[str, Any]]:
    author_by_id = {
        user["id"]: user
        for user in export_data.get("includes", {}).get("users", [])
        if "id" in user
    }

    rows: list[dict[str, Any]] = []
    for tweet in export_data.get("bookmarks", []):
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
                "bookmark_url": post_url,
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
        "bookmark_url",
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

    user_id = args.user_id or get_current_user_id(client)
    export_data = fetch_bookmarks(client, user_id=user_id, max_results=args.max_results, limit=args.limit)

    payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user_id": export_data["user_id"],
        "bookmark_count": len(export_data["bookmarks"]),
        "bookmarks": export_data["bookmarks"],
        "includes": export_data["includes"],
    }
    rows = build_csv_rows(export_data)

    write_json(args.json_out, payload)
    write_csv(args.csv_out, rows)

    print(f"Exported {len(rows)} bookmarks to {args.json_out} and {args.csv_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
