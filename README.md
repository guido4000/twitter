# X / Twitter Personal Export Tools

Last updated: 2026-04-25

This repo has two main use cases:

1. Export bookmarks and extract website + DR data from them
2. Export likes and derive a profile/persona from them

## Setup

### 1. Install dependencies

```bash
UV_CACHE_DIR=/tmp/uv-cache uv sync
```

### 2. Configure credentials

Create a `.env` file in the repo root.

Supported auth options:

- OAuth 2.0 user token
- OAuth 1.0a user-context keys

Typical `.env` values:

```bash
X_USER_ACCESS_TOKEN=...
REFRESH=...
CLIENT_ID=...
CLIENT_SECRET=...

X_API_KEY=...
X_API_SECRET=...
X_ACCESS_TOKEN=...
X_ACCESS_TOKEN_SECRET=...

XAI_API_KEY=...
```

The `.env` loader also accepts `export XAI_API_KEY=...`.

Notes:

- Bookmarks worked best here with OAuth 2.0.
- Likes currently work reliably with OAuth 1.0a on this app.
- The app-only bearer token is not used for these private exports.
- `XAI_API_KEY` is only needed for the optional Grok / xAI likes analysis.
- xAI/Grok credits are separate from X API credits. A valid `XAI_API_KEY` still fails if the xAI team has no credits or license.

### 3. Know the X API limits

- X charges owned reads for your own data.
- `liked_tweets` can hit rate limits, so the scripts support `--max-rate-limit-sleep`.
- If you do not want to wait through a long reset window, set a small limit like `--max-rate-limit-sleep 60`.

## Use Case 1: Bookmarks -> Website / DR Extraction

### What this workflow does

1. Download your bookmarks from X
2. Extract website and DR pairs from tweet text
3. Optionally OCR attached images to catch harder cases

### Required command sequence

Export bookmarks:

```bash
uv run python scripts/x_bookmarks.py --auth-mode oauth2
```

Extract website + DR pairs from bookmark text:

```bash
uv run python scripts/extract_dr_sites.py
```

Use OCR for attached images too:

```bash
uv run python scripts/extract_dr_sites.py --ocr-images
```

### Output files

- `output/bookmarks.json`: raw bookmark export
- `output/bookmarks.csv`: flat bookmark table
- `output/bookmark_dr_mentions.csv`: every extracted site/DR mention with source tweet metadata
- `output/bookmark_dr_sites.csv`: deduplicated site summary
- `output/bookmark_dr_sites.json`: JSON summary of extracted sites

### Most common command

```bash
uv run python scripts/x_bookmarks.py --auth-mode oauth2
uv run python scripts/extract_dr_sites.py --ocr-images
```

## Use Case 2: Likes -> Profile / Persona

### What this workflow does

1. Download your recent liked posts
2. Build a deterministic structured profile from them
3. Build a deterministic richer persona layer from that profile
4. Optionally run a Grok / xAI prompt pipeline for LLM-based clustering and synthesis

### Recommended starting command

Start with the most recent 200 likes:

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --recent 200 --max-rate-limit-sleep 60
```

Then build the profile:

```bash
uv run python scripts/profile_likes.py
```

Then build the persona:

```bash
uv run python scripts/persona_likes.py
```

Optionally run the LLM-based analysis:

```bash
uv run python scripts/llm_likes.py --limit 200 --dry-run
uv run python scripts/llm_likes.py --limit 200
```

Run `--dry-run` first if you want to inspect the exact prompts before spending xAI credits.

For a larger but still practical LLM run, use 500 likes:

```bash
uv run python scripts/llm_likes.py --limit 500 --chunk-size 75 --model grok-4.20-0309-non-reasoning
```

### Other likes export options

Export a different number of recent likes:

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --recent 500 --max-rate-limit-sleep 60
```

Filter by post creation date:

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --since 2026-01-01
```

Filter by the last N calendar months:

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --months 3
```

Resume a partial export:

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --start-token <next_pagination_token>
```

### Important limitation

X does not return when you clicked like. It returns the liked posts themselves.

That means:

- `--recent` means the most recent liked posts returned by the API
- `--since` and `--months` use the post's `created_at`, not the timestamp when you liked it

### Output files

- `output/likes.json`: raw likes export
- `output/likes.csv`: flat likes table
- `output/likes_profile.json`: structured profile summary
- `output/likes_profile.md`: readable profile summary
- `output/likes_persona.json`: richer persona summary
- `output/likes_persona.md`: readable persona summary
- `output/likes_llm_prompts.json`: prompt audit for the LLM pipeline
- `output/likes_llm_analysis.json`: LLM cluster and synthesis output
- `output/likes_llm_analysis.md`: readable LLM analysis output

### Deterministic analysis command

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --recent 200 --max-rate-limit-sleep 60
uv run python scripts/profile_likes.py
uv run python scripts/persona_likes.py
```

### LLM analysis command

```bash
uv run python scripts/x_likes.py --auth-mode oauth1 --recent 200 --max-rate-limit-sleep 60
uv run python scripts/llm_likes.py --limit 200 --dry-run
uv run python scripts/llm_likes.py --limit 200
```

Recommended scale-up path:

```bash
uv run python scripts/llm_likes.py --limit 20 --model grok-4.20-0309-non-reasoning
uv run python scripts/llm_likes.py --limit 100 --chunk-size 50 --model grok-4.20-0309-non-reasoning
uv run python scripts/llm_likes.py --limit 500 --chunk-size 75 --model grok-4.20-0309-non-reasoning
```

The LLM script uses a two-stage prompt workflow:

- Stage 1 clusters chunks of liked posts by inferred themes.
- Stage 2 merges those clusters into a candid profile with dimensions, political/social signals, professional interests, personal tastes, risks, and caveats.

Useful controls:

- `--limit 200`: number of exported likes to analyze.
- `--chunk-size 60`: number of likes per clustering prompt.
- `--model grok-4`: xAI model id to use.
- `--model grok-4.20-0309-non-reasoning`: tested model for faster clustering/synthesis runs.
- `--dry-run`: write prompts and compact input without calling the API.
- `--sleep-between-calls 1`: optional delay between LLM calls.

## Key Files

### Exporters

- `scripts/x_bookmarks.py`: exports bookmarks from X into JSON and CSV
- `scripts/x_likes.py`: exports likes from X into JSON and CSV, supports `--recent`, `--since`, `--months`, and resume with `--start-token`

### Analysis

- `scripts/extract_dr_sites.py`: extracts website / DR pairs from bookmarks, with optional OCR on attached images
- `scripts/profile_likes.py`: builds a structured summary from likes, including interests, authors, domains, keywords, hashtags, and languages
- `scripts/persona_likes.py`: derives higher-level dimensions from the likes profile, such as technical tilt, business tilt, builder signal, curator signal, novelty seeking, practicality, creator signal, and operator signal
- `scripts/llm_likes.py`: runs the optional Grok / xAI prompt pipeline that clusters likes first, then synthesizes a broader profile

### Project files

- `pyproject.toml`: uv project metadata
- `uv.lock`: locked dependency set
- `.gitignore`: excludes local secrets, outputs, caches, and virtualenv files

## Operational Notes

- `output/` is ignored by git and is intended for generated exports only.
- `.env` is ignored by git and should hold your local credentials.
- `.venv/` is ignored by git and managed by `uv sync`.
- If X asks the script to sleep for a long time, that usually comes from the API's reset header. Use `--max-rate-limit-sleep` if you prefer to stop and resume later.

## Official Sources

- X archive help: https://help.x.com/managing-your-account/how-to-download-your-twitter-archive
- X data access help: https://help.x.com/en/managing-your-account/accessing-your-twitter-data
- X developer overview: https://docs.x.com/
- X API pricing: https://docs.x.com/x-api/getting-started/pricing
- X rate limits: https://docs.x.com/x-api/fundamentals/rate-limits
- Likes docs: https://docs.x.com/x-api/posts/likes/introduction
- Bookmarks docs: https://docs.x.com/x-api/posts/bookmarks/introduction
- Get bookmarks reference: https://docs.x.com/x-api/users/get-bookmarks
- xAI REST API reference: https://docs.x.ai/developers/rest-api-reference
- xAI chat completions docs: https://docs.x.ai/developers/model-capabilities/legacy/chat-completions
