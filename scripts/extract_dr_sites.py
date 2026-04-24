#!/usr/bin/env python3
"""Extract website/domain-rating pairs from exported X bookmarks."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError


DEFAULT_BOOKMARKS_JSON = Path("output/bookmarks.json")
DEFAULT_ROWS_CSV = Path("output/bookmark_dr_mentions.csv")
DEFAULT_UNIQUE_CSV = Path("output/bookmark_dr_sites.csv")
DEFAULT_JSON_OUT = Path("output/bookmark_dr_sites.json")
DEFAULT_MEDIA_CACHE_DIR = Path("output/media_cache")
DEFAULT_OCR_CACHE_DIR = Path("output/ocr_cache")

SITE_DR_PATTERN = re.compile(
    r"""
    ^\s*
    (?:[-*>\u2022]\s*|\d+[.)]\s*)?
    (?P<site>.+?)
    \s*
    (?:[-:]\s*|\(\s*|\s+)?
    (?:
        DR\s*:?\s*(?P<dr>\d{1,3})
        |
        Domain\ Rating\s*:?\s*(?P<domain_rating>\d{1,3})
    )
    \b
    """,
    re.IGNORECASE | re.VERBOSE,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_BOOKMARKS_JSON, help="Bookmarks JSON export.")
    parser.add_argument("--rows-csv", type=Path, default=DEFAULT_ROWS_CSV, help="All extracted mentions.")
    parser.add_argument("--unique-csv", type=Path, default=DEFAULT_UNIQUE_CSV, help="Unique websites summary.")
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT, help="JSON output for all matches.")
    parser.add_argument(
        "--ocr-images",
        action="store_true",
        help="Download attached photos and OCR them for additional site/DR pairs.",
    )
    parser.add_argument(
        "--media-cache-dir",
        type=Path,
        default=DEFAULT_MEDIA_CACHE_DIR,
        help="Where downloaded attached images are cached.",
    )
    parser.add_argument(
        "--ocr-cache-dir",
        type=Path,
        default=DEFAULT_OCR_CACHE_DIR,
        help="Where OCR JSON results are cached.",
    )
    return parser.parse_args()


def load_bookmarks(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def clean_site_name(raw_site: str) -> str:
    site = raw_site.strip()
    site = site.replace("[.]", ".").replace("(.)", ".")
    site = re.sub(r"\s*\.\s*", ".", site)
    site = re.sub(r"\s+", " ", site)
    site = re.sub(r"^[\"'`(]+|[\"'`)\],:;!?]+$", "", site)
    site = re.sub(r"^(?:go to|launch on|from)\s+", "", site, flags=re.IGNORECASE)
    site = re.sub(r"^@", "", site)
    site = site.strip(" -")
    return site.strip()


def normalize_site_key(site: str) -> str:
    normalized = site.casefold()
    normalized = normalized.replace("&", "and")
    normalized = re.sub(r"[^a-z0-9.]+", "", normalized)
    return normalized


def looks_like_domain(text: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", text.casefold()))


def normalize_dr(value: int) -> int | None:
    if 1 <= value <= 100:
        return value

    text = str(value)
    if len(text) >= 2:
        candidate = int(text[:2])
        if 1 <= candidate <= 100:
            return candidate

    if len(text) >= 3:
        candidate = int(text[:3])
        if candidate == 100:
            return candidate

    return None


def extract_line_matches(text: str) -> list[tuple[int, str, int]]:
    matches: list[tuple[int, str, int]] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        match = SITE_DR_PATTERN.search(raw_line)
        if not match:
            continue

        site = clean_site_name(match.group("site"))
        if not site:
            continue

        lowered = site.casefold()
        if lowered in {"free", "get a", "get an", "want a backlink", "domain rating"}:
            continue
        if len(site) < 2:
            continue

        dr_text = match.group("dr") or match.group("domain_rating")
        dr = normalize_dr(int(dr_text))
        if dr is None:
            continue
        matches.append((line_number, site, dr))
    return matches


def extract_image_matches(text: str) -> list[tuple[int, str, int]]:
    matches = extract_line_matches(text)
    if matches:
        return matches

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    joined = "\n".join(lines)
    compact = re.sub(r"\s+", "", joined)
    deglued = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", compact)
    profile_match = re.search(
        r"Backlink profile for\s+([A-Za-z0-9.-]+\.[A-Za-z]{2,10})(?=\s|$)",
        joined,
        flags=re.IGNORECASE,
    )
    dr_match = re.search(
        r"Domain Rating(?:\s*[:\-])?(?:\s|\n|[A-Za-z]){0,40}?(\d{1,3})",
        joined,
        flags=re.IGNORECASE,
    )

    if profile_match and dr_match:
        dr_value = normalize_dr(int(dr_match.group(1)))
        if dr_value is not None:
            return [(1, clean_site_name(profile_match.group(1)), dr_value)]
        return []

    compact_profile_match = re.search(
        r"Backlinkprofilefor\s*([A-Za-z0-9.-]+\.[A-Za-z]{2,10})(?=\s|Domain|URL|Backlinks|$)",
        deglued,
        flags=re.IGNORECASE,
    )
    compact_dr_match = re.search(
        r"DomainRating[^0-9]{0,40}?(\d{1,3})",
        compact,
        flags=re.IGNORECASE,
    )
    if compact_profile_match and compact_dr_match:
        dr_value = normalize_dr(int(compact_dr_match.group(1)))
        if dr_value is not None:
            return [(1, clean_site_name(compact_profile_match.group(1)), dr_value)]
        return []

    candidates = [line for line in lines if looks_like_domain(clean_site_name(line))]
    if not candidates:
        return []

    for index, line in enumerate(lines):
        dr_inline = re.search(r"\b(?:DR|Domain Rating)\s*:?\s*(\d{1,3})\b", line, flags=re.IGNORECASE)
        if dr_inline:
            dr_value = normalize_dr(int(dr_inline.group(1)))
            if dr_value is not None:
                return [(index + 1, clean_site_name(candidates[0]), dr_value)]
            return []

    for index, line in enumerate(lines[:-1]):
        if re.search(r"\bDomain Rating\b", line, flags=re.IGNORECASE):
            for lookahead in lines[index + 1 : index + 5]:
                dr_value = re.search(r"\b(\d{1,3})\b", lookahead)
                if dr_value:
                    normalized = normalize_dr(int(dr_value.group(1)))
                    if normalized is not None:
                        return [(index + 1, clean_site_name(candidates[0]), normalized)]
                    return []

    for index, line in enumerate(lines[:-1]):
        if re.search(r"DomainRating", line, flags=re.IGNORECASE):
            for lookahead in lines[index + 1 : index + 5]:
                dr_value = re.search(r"\b(\d{1,3})\b", lookahead)
                if dr_value:
                    normalized = normalize_dr(int(dr_value.group(1)))
                    if normalized is not None:
                        return [(index + 1, clean_site_name(candidates[0]), normalized)]
                    return []

    return []


def build_tweet_url(tweet: dict[str, Any], authors_by_id: dict[str, dict[str, Any]]) -> str:
    tweet_id = tweet.get("id", "")
    author = authors_by_id.get(tweet.get("author_id", ""), {})
    username = author.get("username")
    if username and tweet_id:
        return f"https://x.com/{username}/status/{tweet_id}"
    if tweet_id:
        return f"https://x.com/i/web/status/{tweet_id}"
    return ""


def make_row(
    *,
    site: str,
    dr: int,
    tweet: dict[str, Any],
    tweet_url: str,
    line_number: int,
    source: str,
    media_key: str = "",
    media_url: str = "",
) -> dict[str, Any]:
    return {
        "site": site,
        "site_key": normalize_site_key(site),
        "dr": dr,
        "tweet_id": tweet.get("id", ""),
        "tweet_created_at": tweet.get("created_at", ""),
        "tweet_url": tweet_url,
        "line_number": line_number,
        "source": source,
        "media_key": media_key,
        "media_url": media_url,
    }


def extract_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    authors_by_id = {
        user["id"]: user
        for user in payload.get("includes", {}).get("users", [])
        if "id" in user
    }

    rows: list[dict[str, Any]] = []
    for tweet in payload.get("bookmarks", []):
        tweet_url = build_tweet_url(tweet, authors_by_id)
        for line_number, site, dr in extract_line_matches(tweet.get("text", "")):
            rows.append(
                make_row(
                    site=site,
                    dr=dr,
                    tweet=tweet,
                    tweet_url=tweet_url,
                    line_number=line_number,
                    source="tweet_text",
                )
            )
    return rows


def media_file_extension(media_url: str) -> str:
    suffix = Path(media_url.split("?", 1)[0]).suffix
    return suffix or ".img"


def download_media_file(media_url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(
        media_url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "Referer": "https://x.com/",
        },
    )
    with urllib.request.urlopen(request) as response:
        destination.write_bytes(response.read())


def import_ocr_engine() -> Any:
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        raise SystemExit(
            "Image OCR requires rapidocr-onnxruntime. Run this script via `uv run python` or `uv sync` first."
        ) from exc
    return RapidOCR()


def sort_ocr_results(results: list[list[Any]]) -> list[list[Any]]:
    return sorted(
        results,
        key=lambda item: (
            min(point[1] for point in item[0]),
            min(point[0] for point in item[0]),
        ),
    )


def run_ocr(engine: Any, image_paths: list[Path]) -> list[dict[str, Any]]:
    outputs: list[dict[str, Any]] = []
    for image_path in image_paths:
        result, _elapsed = engine(str(image_path))
        ordered = sort_ocr_results(result or [])
        lines = [str(item[1]).strip() for item in ordered if len(item) > 1 and str(item[1]).strip()]
        outputs.append(
            {
                "path": str(image_path),
                "text": "\n".join(lines),
                "lines": lines,
                "error": None,
            }
        )
    return outputs


def extract_rows_from_images(
    payload: dict[str, Any],
    *,
    media_cache_dir: Path,
    ocr_cache_dir: Path,
) -> list[dict[str, Any]]:
    authors_by_id = {
        user["id"]: user
        for user in payload.get("includes", {}).get("users", [])
        if "id" in user
    }
    media_by_key = {
        media["media_key"]: media
        for media in payload.get("includes", {}).get("media", [])
        if "media_key" in media
    }

    jobs: list[tuple[dict[str, Any], str, str, Path, Path]] = []
    for tweet in payload.get("bookmarks", []):
        for media_key in tweet.get("attachments", {}).get("media_keys", []):
            media = media_by_key.get(media_key, {})
            if media.get("type") != "photo":
                continue
            media_url = media.get("url")
            if not media_url:
                continue

            media_path = media_cache_dir / f"{media_key}{media_file_extension(media_url)}"
            ocr_path = ocr_cache_dir / f"{media_key}.json"
            jobs.append((tweet, media_key, media_url, media_path, ocr_path))

    paths_to_ocr: list[Path] = []
    for _, _, media_url, media_path, ocr_path in jobs:
        if not media_path.exists():
            print(f"Downloading {media_url}", file=sys.stderr)
            try:
                download_media_file(media_url, media_path)
            except (HTTPError, URLError) as exc:
                print(f"Skipping {media_url}: {exc}", file=sys.stderr)
                continue
        if not ocr_path.exists():
            paths_to_ocr.append(media_path)

    if paths_to_ocr:
        engine = import_ocr_engine()
        ocr_cache_dir.mkdir(parents=True, exist_ok=True)
        results = run_ocr(engine, paths_to_ocr)
        for result in results:
            path = Path(result["path"])
            cache_path = ocr_cache_dir / f"{path.stem}.json"
            cache_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    rows: list[dict[str, Any]] = []
    for tweet, media_key, media_url, media_path, ocr_path in jobs:
        if not ocr_path.exists():
            continue

        ocr_result = json.loads(ocr_path.read_text(encoding="utf-8"))
        if ocr_result.get("error"):
            continue

        ocr_text = ocr_result.get("text") or ""
        tweet_url = build_tweet_url(tweet, authors_by_id)
        for line_number, site, dr in extract_image_matches(ocr_text):
            rows.append(
                make_row(
                    site=site,
                    dr=dr,
                    tweet=tweet,
                    tweet_url=tweet_url,
                    line_number=line_number,
                    source="image_ocr",
                    media_key=media_key,
                    media_url=media_url,
                )
            )

    return rows


def build_unique_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["site_key"], []).append(row)

    unique_rows: list[dict[str, Any]] = []
    for site_key, group in grouped.items():
        names = Counter(row["site"] for row in group)
        canonical_site = names.most_common(1)[0][0]
        highest = max(group, key=lambda row: (row["dr"], row["tweet_created_at"], row["tweet_id"]))
        unique_rows.append(
            {
                "site": canonical_site,
                "site_key": site_key,
                "highest_dr": highest["dr"],
                "mentions": len(group),
                "example_tweet_url": highest["tweet_url"],
                "example_tweet_id": highest["tweet_id"],
                "latest_seen_at": max(row["tweet_created_at"] for row in group),
                "sources": ",".join(sorted({row["source"] for row in group})),
            }
        )

    unique_rows.sort(key=lambda row: (-row["highest_dr"], row["site"].casefold()))
    return unique_rows


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    args = parse_args()
    payload = load_bookmarks(args.input)
    rows = extract_rows(payload)
    if args.ocr_images:
        rows.extend(
            extract_rows_from_images(
                payload,
                media_cache_dir=args.media_cache_dir,
                ocr_cache_dir=args.ocr_cache_dir,
            )
        )
    unique_rows = build_unique_rows(rows)

    write_csv(
        args.rows_csv,
        rows,
        fieldnames=[
            "site",
            "site_key",
            "dr",
            "tweet_id",
            "tweet_created_at",
            "tweet_url",
            "line_number",
            "source",
            "media_key",
            "media_url",
        ],
    )
    write_csv(
        args.unique_csv,
        unique_rows,
        fieldnames=[
            "site",
            "site_key",
            "highest_dr",
            "mentions",
            "example_tweet_url",
            "example_tweet_id",
            "latest_seen_at",
            "sources",
        ],
    )
    write_json(
        args.json_out,
        {
            "source_bookmark_count": payload.get("bookmark_count", 0),
            "match_count": len(rows),
            "unique_site_count": len(unique_rows),
            "used_image_ocr": args.ocr_images,
            "sites": unique_rows,
        },
    )

    print(
        f"Extracted {len(rows)} site/DR mentions and {len(unique_rows)} unique sites "
        f"to {args.rows_csv}, {args.unique_csv}, and {args.json_out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
