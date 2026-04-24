#!/usr/bin/env python3
"""Derive a richer persona from likes data and likes profile."""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any


DEFAULT_PROFILE_INPUT = Path("output/likes_profile.json")
DEFAULT_LIKES_INPUT = Path("output/likes.json")
DEFAULT_JSON_OUT = Path("output/likes_persona.json")
DEFAULT_MD_OUT = Path("output/likes_persona.md")

DIMENSION_RULES = {
    "technical_tilt": {
        "positive": {
            "interests": {"AI and LLMs", "Software Engineering", "Data and Analytics", "Automation and Productivity"},
            "keywords": {
                "api",
                "python",
                "react",
                "typescript",
                "docker",
                "kubernetes",
                "agent",
                "agents",
                "automation",
                "workflow",
                "analytics",
                "benchmark",
                "tool",
                "tools",
            },
            "domains": {"github.com", "huggingface.co", "openai.com", "anthropic.com"},
        },
        "negative": {
            "interests": {"Creator and Content"},
            "keywords": {"audience", "newsletter", "youtube", "podcast"},
            "domains": {"substack.com", "youtube.com", "medium.com"},
        },
        "label_low": "business/content-leaning",
        "label_high": "technical/builder-leaning",
    },
    "business_tilt": {
        "positive": {
            "interests": {"Startups and SaaS", "Marketing and SEO", "Creator and Content", "Design and Product"},
            "keywords": {
                "growth",
                "pricing",
                "mrr",
                "saas",
                "founder",
                "startup",
                "seo",
                "traffic",
                "audience",
                "product",
                "launch",
            },
            "domains": {"producthunt.com", "substack.com", "ahrefs.com", "semrush.com"},
        },
        "negative": {
            "interests": {"Software Engineering"},
            "keywords": {"python", "typescript", "docker", "javascript"},
            "domains": {"github.com"},
        },
        "label_low": "technology-first",
        "label_high": "business/growth-first",
    },
    "builder_signal": {
        "positive": {
            "interests": {"Software Engineering", "Automation and Productivity", "Design and Product"},
            "keywords": {"build", "builder", "ship", "launch", "prototype", "template", "tool", "tools", "workflow"},
            "domains": {"github.com", "figma.com", "notion.site"},
        },
        "negative": {
            "interests": set(),
            "keywords": {"watch", "follow", "read"},
            "domains": set(),
        },
        "label_low": "observer/consumer",
        "label_high": "builder/maker",
    },
    "curator_signal": {
        "positive": {
            "interests": {"Creator and Content", "Marketing and SEO"},
            "keywords": {"list", "lists", "best", "top", "collection", "resources", "directory", "links", "below"},
            "domains": {"medium.com", "substack.com"},
        },
        "negative": {
            "interests": set(),
            "keywords": {"prototype", "implement", "deploy"},
            "domains": {"github.com"},
        },
        "label_low": "original-build bias",
        "label_high": "curation/aggregation bias",
    },
    "novelty_seeking": {
        "positive": {
            "interests": {"AI and LLMs", "Crypto and Web3"},
            "keywords": {"new", "future", "trend", "trends", "latest", "experiment", "emerging", "launch"},
            "domains": {"openai.com", "anthropic.com"},
        },
        "negative": {
            "interests": {"Automation and Productivity"},
            "keywords": {"checklist", "template", "system", "process"},
            "domains": {"notion.so"},
        },
        "label_low": "stability/process bias",
        "label_high": "novelty/experimentation bias",
    },
    "practicality": {
        "positive": {
            "interests": {"Automation and Productivity", "Marketing and SEO", "Software Engineering"},
            "keywords": {"how", "step", "template", "workflow", "guide", "system", "practical", "use", "tool"},
            "domains": {"github.com", "notion.so"},
        },
        "negative": {
            "interests": set(),
            "keywords": {"vision", "future", "theory"},
            "domains": set(),
        },
        "label_low": "idea-heavy",
        "label_high": "actionable/practical",
    },
    "creator_signal": {
        "positive": {
            "interests": {"Creator and Content"},
            "keywords": {"newsletter", "writing", "youtube", "podcast", "creator", "audience", "blog", "content"},
            "domains": {"substack.com", "youtube.com", "medium.com"},
        },
        "negative": {"interests": set(), "keywords": {"backend", "docker"}, "domains": {"github.com"}},
        "label_low": "operator/builder",
        "label_high": "creator/publisher",
    },
    "operator_signal": {
        "positive": {
            "interests": {"Marketing and SEO", "Startups and SaaS", "Data and Analytics"},
            "keywords": {"seo", "traffic", "growth", "pricing", "mrr", "metrics", "conversion", "distribution"},
            "domains": {"ahrefs.com", "semrush.com"},
        },
        "negative": {"interests": set(), "keywords": {"art", "inspiration"}, "domains": set()},
        "label_low": "less operator-focused",
        "label_high": "operator/growth-focused",
    },
    "politics_tilt": {
        "positive": {
            "interests": {"Politics and Government"},
            "keywords": {"politics", "election", "government", "president", "congress", "policy", "trump", "biden", "democrat", "republican"},
            "domains": {"cnn.com", "foxnews.com", "nytimes.com", "politico.com"},
        },
        "negative": {
            "interests": {"AI and LLMs", "Software Engineering", "Startups and SaaS"},
            "keywords": {"python", "ai", "startup", "saas"},
            "domains": {"github.com", "openai.com"},
        },
        "label_low": "tech/business-centric",
        "label_high": "politics/government-engaged",
    },
    "religion_tilt": {
        "positive": {
            "interests": {"Religion and Spirituality"},
            "keywords": {"religion", "god", "faith", "bible", "prayer", "jesus", "allah", "christian", "muslim"},
            "domains": {"biblegateway.com", "quran.com", "catholic.com"},
        },
        "negative": {
            "interests": {"Science and Physics", "AI and LLMs"},
            "keywords": {"science", "physics", "quantum", "atheism"},
            "domains": {"arxiv.org", "phys.org"},
        },
        "label_low": "secular/science-oriented",
        "label_high": "religious/spiritual-oriented",
    },
    "health_tilt": {
        "positive": {
            "interests": {"Health and Wellness", "Fitness", "Nutrition"},
            "keywords": {"health", "fitness", "nutrition", "diet", "vaccine", "therapy", "workout", "calorie"},
            "domains": {"webmd.com", "myfitnesspal.com", "healthline.com"},
        },
        "negative": {
            "interests": {"Crypto and Web3", "Finance and Investing"},
            "keywords": {"crypto", "bitcoin", "stock", "trading"},
            "domains": {"coindesk.com"},
        },
        "label_low": "finance/crypto-focused",
        "label_high": "health/wellness-focused",
    },
    "sexuality_tilt": {
        "positive": {
            "interests": {"Sexuality and LGBTQ"},
            "keywords": {"sex", "lgbt", "gay", "trans", "sexual", "porn", "bisexual", "abortion"},
            "domains": {"plannedparenthood.org", "glaad.org"},
        },
        "negative": {
            "interests": {"Software Engineering", "Data and Analytics"},
            "keywords": {"python", "analytics", "database"},
            "domains": {"github.com"},
        },
        "label_low": "technical/data-oriented",
        "label_high": "sexuality/lgbtq-engaged",
    },
    "identity_tilt": {
        "positive": {
            "interests": {"Ethnicity and Race", "Gender and Feminism"},
            "keywords": {"race", "ethnicity", "gender", "feminist", "racism", "diversity", "patriarchy"},
            "domains": {"naacp.org", "now.org"},
        },
        "negative": {
            "interests": {"Automation and Productivity", "Design and Product"},
            "keywords": {"workflow", "ux", "prototype"},
            "domains": {"notion.so"},
        },
        "label_low": "practical/design-focused",
        "label_high": "identity/race-gender-focused",
    },
    "conspiracy_tilt": {
        "positive": {
            "interests": {"Conspiracy Theories"},
            "keywords": {"conspiracy", "qanon", "flatearth", "illuminati", "deepstate", "ufos"},
            "domains": {"infowars.com", "reddit.com/r/conspiracy"},
        },
        "negative": {
            "interests": {"Science and Physics", "Data and Analytics", "Education and Learning"},
            "keywords": {"science", "analytics", "education", "experiment"},
            "domains": {"nature.com", "khanacademy.org"},
        },
        "label_low": "evidence/education-based",
        "label_high": "conspiracy/alternative-narrative",
    },
}

NON_SENSITIVE_BOUNDARY = (
    ""
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile-input", type=Path, default=DEFAULT_PROFILE_INPUT, help="Input likes profile JSON.")
    parser.add_argument("--likes-input", type=Path, default=DEFAULT_LIKES_INPUT, help="Input likes JSON.")
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT, help="JSON output path.")
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT, help="Markdown output path.")
    return parser.parse_args()


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9+\-]{2,}", text.casefold())
    return tokens


def flatten_counter_items(items: list[dict[str, Any]]) -> Counter[str]:
    counter: Counter[str] = Counter()
    for item in items:
        value = item.get("value")
        count = item.get("count", 0)
        if value:
            counter[str(value)] += int(count)
    return counter


def gather_raw_signals(likes_payload: dict[str, Any]) -> dict[str, Counter[str]]:
    keyword_counter: Counter[str] = Counter()
    domain_counter: Counter[str] = Counter()
    author_counter: Counter[str] = Counter()
    text_lengths: list[int] = []

    authors_by_id = {
        user["id"]: user
        for user in likes_payload.get("includes", {}).get("users", [])
        if "id" in user
    }

    for tweet in likes_payload.get("likes", []):
        text = tweet.get("text", "")
        text_lengths.append(len(text))
        keyword_counter.update(tokenize(text))
        for url in tweet.get("entities", {}).get("urls", []):
            expanded = url.get("expanded_url") or ""
            domain_match = re.search(r"https?://([^/]+)", expanded)
            if domain_match:
                domain = domain_match.group(1).casefold().removeprefix("www.")
                if domain not in {"x.com", "twitter.com", "t.co"}:
                    domain_counter[domain] += 1
        author = authors_by_id.get(tweet.get("author_id", ""), {})
        username = author.get("username")
        if username:
            author_counter[str(username)] += 1

    return {
        "keywords": keyword_counter,
        "domains": domain_counter,
        "authors": author_counter,
        "text_lengths": Counter({"avg_len": int(sum(text_lengths) / len(text_lengths)) if text_lengths else 0}),
    }


def safe_divide(numerator: float, denominator: float) -> float:
    if denominator == 0:
        return 0.0
    return numerator / denominator


def interest_strength(count: int, like_count: int) -> float:
    share = safe_divide(count, like_count)
    return min(1.0, share / 0.12)


def keyword_strength(count: int) -> float:
    return min(1.0, math.log1p(count) / math.log(12))


def domain_strength(count: int) -> float:
    return min(1.0, math.log1p(count) / math.log(8))


def select_main_interests(profile: dict[str, Any]) -> list[str]:
    interests = profile.get("interests", [])
    if not interests:
        return []

    like_count = max(1, int(profile.get("like_count", 0)))
    strongest_count = max(int(item["count"]) for item in interests)

    selected: list[str] = []
    for item in interests:
        count = int(item["count"])
        share = safe_divide(count, like_count)
        relative = safe_divide(count, strongest_count)
        if count >= 5 and (share >= 0.03 or relative >= 0.35):
            selected.append(item["category"])
        if len(selected) >= 6:
            break

    if selected:
        return selected

    return [item["category"] for item in interests[:4]]


def score_dimension(
    name: str,
    profile: dict[str, Any],
    raw_signals: dict[str, Counter[str]],
) -> dict[str, Any]:
    rules = DIMENSION_RULES[name]
    like_count = max(1, int(profile.get("like_count", 0)))
    interests = {item["category"]: int(item["count"]) for item in profile.get("interests", [])}
    profile_keywords = flatten_counter_items(profile.get("top_keywords", []))
    profile_domains = flatten_counter_items(profile.get("top_domains", []))
    combined_keywords = profile_keywords + raw_signals["keywords"]
    combined_domains = profile_domains + raw_signals["domains"]

    positive = 0.0
    negative = 0.0
    evidence: list[tuple[float, str]] = []

    for interest, count in interests.items():
        strength = interest_strength(count, like_count)
        if interest in rules["positive"]["interests"]:
            contribution = 2.6 * strength
            positive += contribution
            evidence.append((contribution, f"interest:{interest}"))
        if interest in rules["negative"]["interests"]:
            negative += 2.1 * strength

    for keyword, count in combined_keywords.items():
        strength = keyword_strength(count)
        if keyword in rules["positive"]["keywords"]:
            contribution = 1.2 * strength
            positive += contribution
            evidence.append((contribution, f"keyword:{keyword}"))
        if keyword in rules["negative"]["keywords"]:
            negative += 1.0 * strength

    for domain, count in combined_domains.items():
        strength = domain_strength(count)
        if domain in rules["positive"]["domains"]:
            contribution = 1.5 * strength
            positive += contribution
            evidence.append((contribution, f"domain:{domain}"))
        if domain in rules["negative"]["domains"]:
            negative += 1.3 * strength

    net = positive - negative
    score = round(50 + 34 * math.tanh(net / 4.5))
    score = max(10, min(90, score))

    if score >= 65:
        label = rules["label_high"]
    elif score <= 35:
        label = rules["label_low"]
    else:
        label = "mixed"

    return {
        "name": name,
        "score": score,
        "label": label,
        "evidence": [text for _weight, text in sorted(evidence, reverse=True)[:6]],
        "raw_net": round(net, 3),
        "positive_signal": round(positive, 3),
        "negative_signal": round(negative, 3),
    }


def derive_summary(profile: dict[str, Any], raw_signals: dict[str, Counter[str]]) -> dict[str, Any]:
    dimensions = {
        name: score_dimension(name, profile, raw_signals)
        for name in DIMENSION_RULES
    }

    interest_names = select_main_interests(profile)
    top_authors = [item["value"] for item in profile.get("top_authors", [])[:5]]
    top_domains = [item["value"] for item in profile.get("top_domains", [])[:5]]
    top_keywords = [item["value"] for item in profile.get("top_keywords", [])[:8]]

    author_variety = len(raw_signals["authors"])
    domain_variety = len(raw_signals["domains"])
    breadth_score = min(100, 20 + author_variety * 4 + domain_variety * 3 + len(interest_names) * 8)
    depth_score = min(
        100,
        20
        + max(0, dimensions["technical_tilt"]["score"] - 50)
        + max(0, dimensions["practicality"]["score"] - 50)
        + max(0, dimensions["operator_signal"]["score"] - 50),
    )

    confidence = "low"
    if profile.get("like_count", 0) >= 75:
        confidence = "high"
    elif profile.get("like_count", 0) >= 20:
        confidence = "medium"

    overview_parts: list[str] = []
    if dimensions["technical_tilt"]["score"] >= 60:
        overview_parts.append("leans technical")
    if dimensions["business_tilt"]["score"] >= 60:
        overview_parts.append("keeps a strong business/growth lens")
    if dimensions["builder_signal"]["score"] >= 60:
        overview_parts.append("shows builder tendencies")
    if dimensions["creator_signal"]["score"] >= 60:
        overview_parts.append("has clear creator/publisher signals")
    if dimensions["operator_signal"]["score"] >= 60:
        overview_parts.append("tracks operational/growth execution")
    if not overview_parts:
        overview_parts.append("shows a mixed set of interests without a single dominant mode")

    return {
        "boundary_note": NON_SENSITIVE_BOUNDARY,
        "confidence": confidence,
        "overview": ", ".join(overview_parts),
        "main_interests": interest_names,
        "favorite_authors": top_authors,
        "favorite_domains": top_domains,
        "recurring_keywords": top_keywords,
        "dimensions": dimensions,
        "meta": {
            "breadth_score": round(breadth_score),
            "depth_score": round(depth_score),
            "likes_analyzed": profile.get("like_count", 0),
            "since": profile.get("since"),
            "time_basis": profile.get("time_basis"),
        },
    }


def render_markdown(persona: dict[str, Any]) -> str:
    lines = [
        "# Likes Persona",
        "",
        f"- Confidence: {persona['confidence']}",
        f"- Likes analyzed: {persona['meta']['likes_analyzed']}",
        f"- Since filter: {persona['meta'].get('since') or 'none'}",
        f"- Time basis: {persona['meta'].get('time_basis') or 'unknown'}",
        f"- Breadth score: {persona['meta']['breadth_score']}",
        f"- Depth score: {persona['meta']['depth_score']}",
        "",
        "## Overview",
        "",
        persona["overview"],
        "",
        "## Main Interests",
        "",
    ]
    for item in persona.get("main_interests", []):
        lines.append(f"- {item}")
    lines.extend(["", "## Dimensions", ""])
    for item in persona["dimensions"].values():
        evidence = ", ".join(item["evidence"]) if item["evidence"] else "limited evidence"
        lines.append(f"- {item['name']}: {item['score']} ({item['label']}) | {evidence}")
    lines.extend(["", "## Favorite Authors", ""])
    for item in persona.get("favorite_authors", []):
        lines.append(f"- {item}")
    lines.extend(["", "## Favorite Domains", ""])
    for item in persona.get("favorite_domains", []):
        lines.append(f"- {item}")
    lines.extend(["", "## Recurring Keywords", ""])
    for item in persona.get("recurring_keywords", []):
        lines.append(f"- {item}")
    return "\n".join(lines) + "\n"


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_markdown(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main() -> int:
    args = parse_args()
    profile = load_json(args.profile_input)
    likes = load_json(args.likes_input) if args.likes_input.exists() else {"likes": [], "includes": {}}
    raw_signals = gather_raw_signals(likes)
    persona = derive_summary(profile, raw_signals)
    write_json(args.json_out, persona)
    write_markdown(args.md_out, render_markdown(persona))
    print(f"Wrote likes persona to {args.json_out} and {args.md_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
