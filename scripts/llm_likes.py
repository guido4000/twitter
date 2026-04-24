#!/usr/bin/env python3
"""Analyze exported X likes with an LLM clustering and synthesis pipeline."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from x_bookmarks import load_env_file


DEFAULT_INPUT = Path("output/likes.json")
DEFAULT_JSON_OUT = Path("output/likes_llm_analysis.json")
DEFAULT_MD_OUT = Path("output/likes_llm_analysis.md")
DEFAULT_PROMPTS_OUT = Path("output/likes_llm_prompts.json")
DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4"
DEFAULT_API_KEY_ENV = "XAI_API_KEY"

CLUSTER_SYSTEM_PROMPT = """\
You analyze a person's X/Twitter liked posts.

Cluster the posts by what a reasonable third party could infer from the liked content.
Use only evidence present in the input records.
Do not sanitize categories: politics, ideology, identity, religion, health, sexuality,
business motives, and other sensitive themes may be included when evidenced.
Avoid overclaiming: distinguish strong evidence from weak signals.

Return strict JSON only. No markdown, no prose outside JSON.
"""

SYNTHESIS_SYSTEM_PROMPT = """\
You synthesize cluster analyses of a person's X/Twitter liked posts.

Build a candid profile of what could be inferred from the likes. Include interests,
recurring values, political/social signals, professional orientation, taste, possible
blind spots, and confidence levels. This is a profile for the account owner, so do
not omit sensitive or unflattering inferences if the evidence supports them.

Use the provided cluster outputs as evidence. Do not invent evidence.
Return strict JSON only. No markdown, no prose outside JSON.
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help=f"Likes JSON input. Default: {DEFAULT_INPUT}")
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT, help=f"JSON output. Default: {DEFAULT_JSON_OUT}")
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT, help=f"Markdown output. Default: {DEFAULT_MD_OUT}")
    parser.add_argument(
        "--prompts-out",
        type=Path,
        default=DEFAULT_PROMPTS_OUT,
        help=f"Prompt audit output. Default: {DEFAULT_PROMPTS_OUT}",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=Path(".env"),
        help="Optional env file to load before reading credentials. Default: .env",
    )
    parser.add_argument(
        "--api-key-env",
        default=DEFAULT_API_KEY_ENV,
        help=f"Env var containing the xAI API key. Default: {DEFAULT_API_KEY_ENV}",
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"xAI API base URL. Default: {DEFAULT_BASE_URL}")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model id. Default: {DEFAULT_MODEL}")
    parser.add_argument("--limit", type=int, default=200, help="Analyze only the first N liked posts. Default: 200")
    parser.add_argument("--chunk-size", type=int, default=60, help="Liked posts per clustering prompt. Default: 60")
    parser.add_argument("--temperature", type=float, default=0.2, help="LLM temperature. Default: 0.2")
    parser.add_argument(
        "--max-output-tokens",
        type=int,
        default=3000,
        help="Max output tokens per LLM call. Default: 3000",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=180,
        help="HTTP timeout in seconds for each LLM call. Default: 180",
    )
    parser.add_argument(
        "--sleep-between-calls",
        type=float,
        default=0.0,
        help="Optional delay between LLM calls, in seconds. Default: 0",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Write prompts and compact input, but do not call the LLM API.",
    )
    return parser.parse_args()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def normalize_domain(value: str) -> str:
    value = value.strip()
    if not value:
        return ""

    parsed = urlparse(value if "://" in value else f"https://{value}")
    host = parsed.netloc or parsed.path.split("/", 1)[0]
    host = host.lower().strip(".")
    return host[4:] if host.startswith("www.") else host


def extract_domains(tweet: dict[str, Any]) -> list[str]:
    domains: set[str] = set()
    for url in tweet.get("entities", {}).get("urls", []) or []:
        for key in ("expanded_url", "display_url", "url"):
            domain = normalize_domain(str(url.get(key, "")))
            if domain:
                domains.add(domain)
    return sorted(domains)


def build_author_index(export_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        user["id"]: user
        for user in export_data.get("includes", {}).get("users", [])
        if isinstance(user, dict) and user.get("id")
    }


def compact_text(value: str, limit: int = 900) -> str:
    value = re.sub(r"\s+", " ", value).strip()
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


def compact_context_annotations(tweet: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for item in tweet.get("context_annotations", []) or []:
        domain_name = item.get("domain", {}).get("name")
        entity_name = item.get("entity", {}).get("name")
        if domain_name and entity_name:
            values.append(f"{domain_name}: {entity_name}")
        elif entity_name:
            values.append(str(entity_name))
    return values[:8]


def compact_like(tweet: dict[str, Any], authors: dict[str, dict[str, Any]]) -> dict[str, Any]:
    author = authors.get(str(tweet.get("author_id", "")), {})
    username = author.get("username", "")
    tweet_id = str(tweet.get("id", ""))
    metrics = tweet.get("public_metrics") or {}
    liked_url = f"https://x.com/{username}/status/{tweet_id}" if username and tweet_id else ""

    return {
        "id": tweet_id,
        "created_at": tweet.get("created_at", ""),
        "url": liked_url,
        "author": {
            "username": username,
            "name": author.get("name", ""),
            "verified": author.get("verified", False),
        },
        "lang": tweet.get("lang", ""),
        "text": compact_text(str(tweet.get("text", ""))),
        "domains": extract_domains(tweet),
        "context": compact_context_annotations(tweet),
        "metrics": {
            "likes": metrics.get("like_count", 0),
            "reposts": metrics.get("retweet_count", 0),
            "replies": metrics.get("reply_count", 0),
            "quotes": metrics.get("quote_count", 0),
            "bookmarks": metrics.get("bookmark_count", 0),
        },
    }


def compact_likes(export_data: dict[str, Any], limit: int | None) -> list[dict[str, Any]]:
    authors = build_author_index(export_data)
    likes = export_data.get("likes", [])
    if limit is not None:
        likes = likes[:limit]
    return [compact_like(tweet, authors) for tweet in likes]


def chunked(items: list[dict[str, Any]], chunk_size: int) -> list[list[dict[str, Any]]]:
    return [items[index : index + chunk_size] for index in range(0, len(items), chunk_size)]


def build_cluster_messages(chunk: list[dict[str, Any]], chunk_index: int, chunk_count: int) -> list[dict[str, str]]:
    schema = {
        "chunk_index": chunk_index,
        "clusters": [
            {
                "name": "short cluster name",
                "description": "what this cluster indicates",
                "evidence_like_ids": ["tweet id"],
                "representative_authors": ["@username"],
                "keywords": ["keyword"],
                "confidence": "low|medium|high",
                "inference": "what could be inferred from liking this cluster",
            }
        ],
        "outliers": [{"id": "tweet id", "reason": "why it did not fit a cluster"}],
        "uncertainties": ["uncertainty or missing context"],
    }
    user_prompt = {
        "task": "Cluster this chunk of liked posts.",
        "chunk_index": chunk_index,
        "chunk_count": chunk_count,
        "return_schema": schema,
        "liked_posts": chunk,
    }
    return [
        {"role": "system", "content": CLUSTER_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user_prompt, ensure_ascii=False)},
    ]


def build_synthesis_messages(cluster_analyses: list[dict[str, Any]], likes_count: int) -> list[dict[str, str]]:
    schema = {
        "summary": "short candid overall profile",
        "main_clusters": [
            {
                "name": "cluster name",
                "strength": 0,
                "description": "merged cluster description",
                "evidence_like_ids": ["tweet id"],
                "confidence": "low|medium|high",
            }
        ],
        "persona_dimensions": [
            {
                "name": "dimension name",
                "score": 0,
                "interpretation": "what the score means",
                "evidence": ["cluster or liked-post evidence"],
                "confidence": "low|medium|high",
            }
        ],
        "political_social_signals": [
            {
                "signal": "specific inferred signal",
                "direction": "direction or stance if evidenced",
                "evidence": ["cluster or liked-post evidence"],
                "confidence": "low|medium|high",
            }
        ],
        "professional_interests": ["interest"],
        "personal_tastes": ["taste"],
        "blind_spots_or_risks": ["possible blind spot"],
        "caveats": ["important limitation"],
    }
    user_prompt = {
        "task": "Merge these chunk-level clusters and infer a candid profile from the full sample.",
        "sample_size": likes_count,
        "return_schema": schema,
        "cluster_analyses": cluster_analyses,
    }
    return [
        {"role": "system", "content": SYNTHESIS_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user_prompt, ensure_ascii=False)},
    ]


def call_chat_completion(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float,
    max_output_tokens: int,
    timeout: int,
) -> dict[str, Any]:
    body = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_output_tokens,
        "response_format": {"type": "json_object"},
    }
    request = Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM API HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"LLM API request failed: {exc.reason}") from exc

    content = payload.get("choices", [{}])[0].get("message", {}).get("content")
    if not content:
        raise RuntimeError(f"LLM API response did not contain message content: {payload}")
    return extract_json_object(content)


def extract_json_object(content: str) -> dict[str, Any]:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        parsed = json.loads(content[start : end + 1])

    if not isinstance(parsed, dict):
        raise ValueError("Expected LLM response to be a JSON object.")
    return parsed


def render_markdown(analysis: dict[str, Any], metadata: dict[str, Any]) -> str:
    lines = [
        "# LLM Likes Analysis",
        "",
        f"- Generated at: {metadata['generated_at']}",
        f"- Model: {metadata['model']}",
        f"- Likes analyzed: {metadata['likes_analyzed']}",
        f"- Chunk size: {metadata['chunk_size']}",
        "",
        "## Summary",
        "",
        str(analysis.get("summary", "")).strip() or "No summary returned.",
        "",
        "## Main Clusters",
        "",
    ]

    for cluster in analysis.get("main_clusters", []) or []:
        name = cluster.get("name", "Unnamed cluster")
        strength = cluster.get("strength", "")
        confidence = cluster.get("confidence", "")
        description = cluster.get("description", "")
        evidence = ", ".join(str(item) for item in cluster.get("evidence_like_ids", [])[:8])
        lines.append(f"- {name}: strength {strength}, confidence {confidence}. {description}")
        if evidence:
            lines.append(f"  Evidence like ids: {evidence}")

    lines.extend(["", "## Persona Dimensions", ""])
    for dimension in analysis.get("persona_dimensions", []) or []:
        name = dimension.get("name", "Unnamed dimension")
        score = dimension.get("score", "")
        confidence = dimension.get("confidence", "")
        interpretation = dimension.get("interpretation", "")
        lines.append(f"- {name}: {score}/100, confidence {confidence}. {interpretation}")

    lines.extend(["", "## Political / Social Signals", ""])
    signals = analysis.get("political_social_signals", []) or []
    if signals:
        for signal in signals:
            name = signal.get("signal", "Unnamed signal")
            direction = signal.get("direction", "")
            confidence = signal.get("confidence", "")
            evidence = "; ".join(str(item) for item in signal.get("evidence", [])[:3])
            suffix = f" Evidence: {evidence}" if evidence else ""
            lines.append(f"- {name}: {direction}, confidence {confidence}.{suffix}")
    else:
        lines.append("- No specific political/social signals returned.")

    lines.extend(["", "## Professional Interests", ""])
    for item in analysis.get("professional_interests", []) or []:
        lines.append(f"- {item}")

    lines.extend(["", "## Personal Tastes", ""])
    for item in analysis.get("personal_tastes", []) or []:
        lines.append(f"- {item}")

    lines.extend(["", "## Blind Spots Or Risks", ""])
    for item in analysis.get("blind_spots_or_risks", []) or []:
        lines.append(f"- {item}")

    lines.extend(["", "## Caveats", ""])
    for item in analysis.get("caveats", []) or []:
        lines.append(f"- {item}")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    args = parse_args()
    if args.limit is not None and args.limit < 1:
        raise SystemExit("--limit must be >= 1.")
    if args.chunk_size < 1:
        raise SystemExit("--chunk-size must be >= 1.")

    load_env_file(args.env_file)
    export_data = read_json(args.input)
    likes = compact_likes(export_data, args.limit)
    if not likes:
        raise SystemExit(f"No likes found in {args.input}.")

    chunks = chunked(likes, args.chunk_size)
    chunk_prompts = [
        {
            "chunk_index": index + 1,
            "messages": build_cluster_messages(chunk, index + 1, len(chunks)),
        }
        for index, chunk in enumerate(chunks)
    ]
    prompt_audit: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "model": args.model,
        "likes_analyzed": len(likes),
        "chunk_size": args.chunk_size,
        "chunk_prompts": chunk_prompts,
        "synthesis_prompt_template": build_synthesis_messages([], len(likes)),
    }
    write_json(args.prompts_out, prompt_audit)

    if args.dry_run:
        dry_run_payload = {
            "metadata": {
                "generated_at": prompt_audit["generated_at"],
                "model": args.model,
                "likes_analyzed": len(likes),
                "chunk_size": args.chunk_size,
                "dry_run": True,
            },
            "compact_likes": likes,
            "prompt_audit": str(args.prompts_out),
        }
        write_json(args.json_out, dry_run_payload)
        print(f"Dry run wrote prompts to {args.prompts_out} and compact input to {args.json_out}")
        return 0

    api_key = os.getenv(args.api_key_env)
    if not api_key:
        raise SystemExit(f"Missing {args.api_key_env}. Add it to {args.env_file} or export it before running.")

    cluster_analyses: list[dict[str, Any]] = []
    for prompt in chunk_prompts:
        chunk_index = prompt["chunk_index"]
        print(f"Analyzing chunk {chunk_index}/{len(chunks)}...")
        try:
            analysis = call_chat_completion(
                base_url=args.base_url,
                api_key=api_key,
                model=args.model,
                messages=prompt["messages"],
                temperature=args.temperature,
                max_output_tokens=args.max_output_tokens,
                timeout=args.timeout,
            )
        except RuntimeError as exc:
            raise SystemExit(str(exc)) from exc
        cluster_analyses.append(analysis)
        if args.sleep_between_calls:
            time.sleep(args.sleep_between_calls)

    synthesis_messages = build_synthesis_messages(cluster_analyses, len(likes))
    print("Synthesizing final profile...")
    try:
        final_analysis = call_chat_completion(
            base_url=args.base_url,
            api_key=api_key,
            model=args.model,
            messages=synthesis_messages,
            temperature=args.temperature,
            max_output_tokens=args.max_output_tokens,
            timeout=args.timeout,
        )
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc

    metadata = {
        "generated_at": datetime.now(UTC).isoformat(),
        "input": str(args.input),
        "model": args.model,
        "base_url": args.base_url,
        "likes_analyzed": len(likes),
        "chunk_size": args.chunk_size,
        "chunk_count": len(chunks),
        "temperature": args.temperature,
    }
    output = {
        "metadata": metadata,
        "chunk_analyses": cluster_analyses,
        "analysis": final_analysis,
    }
    write_json(args.json_out, output)
    args.md_out.parent.mkdir(parents=True, exist_ok=True)
    args.md_out.write_text(render_markdown(final_analysis, metadata), encoding="utf-8")

    print(f"Wrote LLM analysis to {args.json_out} and {args.md_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
