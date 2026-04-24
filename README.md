# X / Twitter Personal Export Notes

Last updated: 2026-04-24

## What I verified

- X's current developer docs now describe a `pay-per-use` model rather than only the older flat monthly tiers.
- The docs explicitly call out `Owned Reads` for your own data.
- X says requests for your own `posts, bookmarks, followers, likes, and more` are priced at `$0.001 per resource`.
- For a one-time personal export, the built-in account archive is still the cheapest first step.
- X also exposes bookmark lookup and liked-post lookup through the API.

## Practical conclusion

Use both paths:

1. Request the account archive for a broad personal backup.
2. Use the API for a cleaner programmable pull of bookmarks now that credits are available.

## Current workflow status

- Archive request: submitted
- API credits: topped up
- Next step: use a script to pull bookmarks via the X API

## Relevant X endpoints

- Bookmarks: `GET /2/users/:id/bookmarks`
- Liked posts: `GET /2/users/:id/liked_tweets`
- Current-user lookup: `GET /2/users/me`

## Auth notes

- The app-only `Bearer Token` is not the right credential for private bookmark export.
- Bookmark export needs user-context authentication.
- X's current docs say OAuth 2.0 is the required path for X API v2 user-context endpoints.
- The script can read either OAuth 2.0 credentials or OAuth 1.0a credentials, but for bookmark export you should plan to use OAuth 2.0 on the app shown in the Developer Console.

### OAuth 2.0 option

Use this if you configure `User authentication settings` in the X console.

- Recommended scopes:
  - `bookmark.read`
  - `tweet.read`
  - `users.read` if you want the script to resolve your user id automatically through `/2/users/me`

If your token does not include `users.read`, pass your numeric user id to the script with `--user-id`.

### OAuth 1.0a option

Use this if you want to work with the keys already shown in the console:

- `Consumer Key`
- `Consumer Secret`
- `Access Token`
- `Access Token Secret`

These are user-context credentials for your own account and can be used for personal automation, but X may still reject them for v2 user-context endpoints such as bookmarks. If that happens, switch to OAuth 2.0 on the same app.

## Files in this repo

- `scripts/x_bookmarks.py`: pulls bookmarked posts through the X API and writes JSON + CSV
- `scripts/x_likes.py`: pulls liked posts through the X API and writes JSON + CSV
- `scripts/profile_likes.py`: builds a non-sensitive interest profile from exported likes
- `scripts/persona_likes.py`: derives a richer non-sensitive persona from likes and likes profile
- `scripts/extract_dr_sites.py`: extracts website/domain-rating pairs from the bookmark export
- `pyproject.toml`: uv project metadata for the OCR-enabled extractor
- `.gitignore`: keeps tokens and exports out of git

## Usage

Typical future workflow:

1. Refresh bookmarks from X into `output/bookmarks.json`
2. Run the extractor against that bookmark export

Install project dependencies with uv:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync
```

Option 1: OAuth 2.0 user token

```bash
export X_USER_ACCESS_TOKEN='...'
uv run python scripts/x_bookmarks.py
```

Option 2: OAuth 1.0a keys from the console

```bash
export X_API_KEY='...'
export X_API_SECRET='...'
export X_ACCESS_TOKEN='...'
export X_ACCESS_TOKEN_SECRET='...'
uv run python scripts/x_bookmarks.py --auth-mode oauth1
```

If you omit `--auth-mode`, the script auto-detects credentials. It prefers OAuth 2.0 when `X_USER_ACCESS_TOKEN` is present, otherwise it uses OAuth 1.0a if all four OAuth 1.0a variables are set.

You can also pass your numeric user id explicitly:

```bash
uv run python scripts/x_bookmarks.py --user-id 123456789
```

Outputs are written to `output/bookmarks.json` and `output/bookmarks.csv`.

Then extract website + DR pairs from the bookmark export:

```bash
uv run python scripts/extract_dr_sites.py
```

Or use OCR for harder image-based cases:

```bash
uv run python scripts/extract_dr_sites.py --ocr-images
```

This writes:

- `output/bookmark_dr_mentions.csv`: every extracted site/DR mention with source tweet metadata
- `output/bookmark_dr_sites.csv`: deduplicated site summary with highest DR seen
- `output/bookmark_dr_sites.json`: JSON summary

Complete example:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync
uv run python scripts/x_bookmarks.py --auth-mode oauth2
uv run python scripts/extract_dr_sites.py --ocr-images
```

## Likes Workflow

Refresh liked posts:

```bash
uv run python scripts/x_likes.py --auth-mode oauth2
```

Download the most recent 200 liked posts for testing:

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --recent 200
```

If OAuth 2.0 access tokens expire or your refresh flow is not configured correctly, you can use the working OAuth 1.0a path instead:

```bash
uv run python scripts/x_likes.py --auth-mode oauth1
```

Filter liked posts to the last 3 calendar months:

```bash
uv run python scripts/x_likes.py --auth-mode oauth2 --months 3
```

If you do not want the script to wait through a long X rate-limit window, cap the allowed sleep and stop early instead:

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --months 3 --max-rate-limit-sleep 60
```

Or filter by an explicit cutoff date:

```bash
uv run python scripts/x_likes.py --auth-mode oauth2 --since 2026-01-01
```

Important limitation:

- X's liked-post lookup returns the liked posts themselves, but not when you clicked like.
- The `--months` and `--since` filters therefore use the post's `created_at`, not the timestamp when you liked it.
- If an export stops early because credits are depleted, `output/likes.json` will include `partial`, `stop_reason`, and `next_pagination_token`. You can top up credits and resume with:

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --start-token <next_pagination_token>
```

Build a structured profile from the likes export:

```bash
uv run python scripts/profile_likes.py
```

Derive a richer persona from the profile and raw likes:

```bash
uv run python scripts/persona_likes.py
```

This writes:

- `output/likes.json`: raw likes export
- `output/likes.csv`: tabular likes export
- `output/likes_profile.json`: structured profile summary
- `output/likes_profile.md`: readable markdown summary
- `output/likes_persona.json`: richer structured persona
- `output/likes_persona.md`: readable persona summary

Notes on the profile and persona layers:

- `profile_likes.py` extracts broad interest buckets, top authors, linked domains, recurring keywords, hashtags, and languages.
- `persona_likes.py` prioritizes the strongest interests rather than listing every detected category.
- `persona_likes.py` computes weighted dimensions such as `technical_tilt`, `business_tilt`, `builder_signal`, `curator_signal`, `novelty_seeking`, `practicality`, `creator_signal`, and `operator_signal`.
- The dimension scores are weighted, normalized scores rather than binary labels.

Typical future likes workflow:

1. Export liked posts
2. Build the structured profile
3. Build the richer persona layer

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync
uv run python scripts/x_likes.py --auth-mode oauth1 --recent 200 --max-rate-limit-sleep 60
uv run python scripts/profile_likes.py
uv run python scripts/persona_likes.py
```

Recommended starting point:

- Use `--recent 200` for testing before attempting a larger export.
- Use `--max-rate-limit-sleep 60` if you prefer the script to stop instead of waiting through a long X rate-limit window.
- If the run stops early, resume with `--start-token <next_pagination_token>` from `output/likes.json`.

The OCR mode downloads attached photos into `output/media_cache/` and caches OCR results in `output/ocr_cache/`.

## Official sources

- X archive help: https://help.x.com/managing-your-account/how-to-download-your-twitter-archive
- X data access help: https://help.x.com/en/managing-your-account/accessing-your-twitter-data
- X developer overview: https://docs.x.com/
- X API pricing: https://docs.x.com/x-api/getting-started/pricing
- Likes docs: https://docs.x.com/x-api/posts/likes/introduction
- Bookmarks docs: https://docs.x.com/x-api/posts/bookmarks/introduction
- Get bookmarks reference: https://docs.x.com/x-api/users/get-bookmarks
