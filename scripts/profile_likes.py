#!/usr/bin/env python3
"""Build a non-sensitive interest profile from exported liked posts."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


DEFAULT_INPUT = Path("output/likes.json")
DEFAULT_JSON_OUT = Path("output/likes_profile.json")
DEFAULT_MD_OUT = Path("output/likes_profile.md")

STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "how",
    "i",
    "if",
    "in",
    "is",
    "it",
    "its",
    "of",
    "on",
    "or",
    "our",
    "that",
    "the",
    "this",
    "to",
    "we",
    "with",
    "you",
    "your",
    "die",
    "der",
    "now",
    "new",
    "das",
    "und",
    "will",
    "can",
    "but",
    "also",
    "nicht",
    "all",
    "was",
    "not",
    "have",
    "what",
    "just",
    "their",
    "get",
    "way",
    "model",
    "they",
    "ist",
    "von",
    "ein",
    "has",
    "more",
    "use",
    "out",
    "than",
    "most",
    "about",
    
    

    
}

INTEREST_RULES = {
    "AI and LLMs": {
        "keywords": {"ai", "llm", "gpt", "openai", "anthropic", "claude", "prompt", "prompting", "agent", "agents", "ki", "kuenstlicheintelligenz", "sprachmodell", "agenten"},
        "domains": {"openai.com", "anthropic.com", "huggingface.co"},
    },
    "Software Engineering": {
        "keywords": {
            "python",
            "javascript",
            "typescript",
            "react",
            "rust",
            "api",
            "backend",
            "frontend",
            "database",
            "docker",
            "kubernetes",
            "github",
            "programmierung", "softwareentwicklung", "backend", "frontend", "datenbank",
        },
        "domains": {"github.com", "stackoverflow.com"},
    },
    "Startups and SaaS": {
        "keywords": {"startup", "startups", "saas", "founder", "mrr", "pmf", "launch", "pricing", "growth", "startup", "gruender", "saas", "pmf", "wachstum"},
        "domains": {"producthunt.com", "ycombinator.com"},
    },
    "Marketing and SEO": {
        "keywords": {"seo", "backlink", "backlinks", "organic", "traffic", "keyword", "ranking", "serp", "copywriting", "seo", "backlink", "keyword", "ranking", "traffic"},
        "domains": {"ahrefs.com", "semrush.com", "moz.com"},
    },
    "Creator and Content": {
        "keywords": {"creator", "content", "newsletter", "substack", "youtube", "podcast", "blog", "writing", "audience", "inhalt", "youtube", "podcast", "blog", "schreiben"},
        "domains": {"substack.com", "youtube.com", "medium.com"},
    },
    "Design and Product": {
        "keywords": {"design", "ux", "ui", "figma", "prototype", "product", "roadmap", "wireframe", "design", "ux", "ui", "figma", "prototyp", "produkt"},
        "domains": {"figma.com", "dribbble.com", "behance.net"},
    },
    "Data and Analytics": {
        "keywords": {"data", "analytics", "metric", "metrics", "dashboard", "experiment", "benchmark", "analysis", "daten", "analyse", "metrik", "dashboard", "experiment"},
        "domains": {"tableau.com", "looker.com"},
    },
    "Automation and Productivity": {
        "keywords": {"automation", "workflow", "productivity", "tool", "tools", "shortcut", "template", "system", "automatisierung", "workflow", "produktivitaet", "werkzeug", "vorlage"},
        "domains": {"zapier.com", "notion.so", "notion.site"},
    },
    "Crypto and Web3": {
        "keywords": {"crypto", "bitcoin", "ethereum", "solana", "token", "defi", "web3", "nft", "krypto", "bitcoin", "ethereum", "token", "defi", "nft"},
        "domains": {"coindesk.com", "mirror.xyz"},
    },
    "Politics and Government": {
        "keywords": {"politics", "election", "vote", "democrat", "republican", "trump", "biden", "government", "congress", "senate", "president", "policy", "law", "fbi", "cia", "politik", "wahl", "regierung", "demokrat", "republikaner", "parlament"},
        "domains": {"cnn.com", "foxnews.com", "nytimes.com", "breitbart.com", "politico.com", "thehill.com"},
    },
    "Religion and Spirituality": {
        "keywords": {"religion", "god", "christian", "muslim", "jewish", "bible", "quran", "jesus", "allah", "prayer", "faith", "atheism", "buddhism", "hindu", "religion", "gott", "christlich", "muslimisch", "juedisch", "bibel", "gebet"},
        "domains": {"biblegateway.com", "quran.com", "catholic.com", "islamqa.info", "chabad.org"},
    },
    "Health and Wellness": {
        "keywords": {"health", "doctor", "medicine", "vaccine", "covid", "cancer", "diet", "fitness", "therapy", "mentalhealth", "pharma", "obesity", "autism", "gesundheit", "arzt", "medizin", "impfung", "krebs", "ernaehrung", "fitness"},
        "domains": {"webmd.com", "mayoclinic.org", "cdc.gov", "who.int", "healthline.com"},
    },
    "Sexuality and LGBTQ": {
        "keywords": {"sex", "sexual", "lgbt", "gay", "lesbian", "trans", "bisexual", "porn", "fetish", "bdsm", "orgasm", "abortion", "contraception", "sex", "sexualitaet", "lgbt", "schwul", "lesbe", "trans", "porno"},
        "domains": {"pornhub.com", "plannedparenthood.org", "glaad.org", "hrc.org"},
    },
    "Ethnicity and Race": {
        "keywords": {"race", "ethnicity", "black", "white", "asian", "latino", "hispanic", "indigenous", "racism", "diversity", "affirmativeaction", "slavery", "rasse", "ethnie", "schwarz", "weiss", "asiatisch", "lateinamerikanisch", "rassismus"},
        "domains": {"ancestry.com", "23andme.com", "naacp.org", "adl.org"},
    },
    "Gender and Feminism": {
        "keywords": {"gender", "feminist", "woman", "man", "patriarchy", "misogyny", "nonbinary", "incel", "metoo", "geschlecht", "feminist", "frau", "mann", "patriarchat", "misogynie"},
        "domains": {"now.org", "feministfrequency.com", "mensrights.com"},
    },
    "Finance and Investing": {
        "keywords": {"finance", "stock", "investing", "etf", "trading", "wealth", "retirement", "dividend", "broker", "finanzen", "aktie", "investieren", "handel", "vermoegen"},
        "domains": {"investing.com", "finance.yahoo.com", "bloomberg.com", "finanznachrichten.de", "morningstar.com"},
    },
    "Education and Learning": {
        "keywords": {"education", "learning", "school", "university", "course", "degree", "onlinecourse", "tutor", "bildungs", "lernen", "schule", "universitaet", "kurs"},
        "domains": {"coursera.org", "khanacademy.org", "edx.org", "duolingo.com"},
    },
    "Science and Physics": {
        "keywords": {"science", "physics", "quantum", "astronomy", "biology", "chemistry", "experiment", "theory", "wissenschaft", "physik", "quant", "astronomie", "biologie"},
        "domains": {"nature.com", "sciencemag.org", "arxiv.org", "phys.org"},
    },
    "Fitness": {
        "keywords": {"fitness", "workout", "gym", "crossfit", "yoga", "running", "bodybuilding", "cardio", "fitness", "training", "gym", "yoga", "laufen", "muskelaufbau"},
        "domains": {"bodybuilding.com", "myfitnesspal.com", "nike.com/training", "fitbit.com"},
    },
    "Nutrition": {
        "keywords": {"nutrition", "diet", "calorie", "keto", "vegan", "protein", "supplement", "fasting", "ernaehrung", "diaet", "kalorie", "vegan", "protein"},
        "domains": {"nutritionfacts.org", "eatright.org", "myfitnesspal.com", "cronometer.com"},
    },
    "Conspiracy Theories": {
        "keywords": {"conspiracy", "qanon", "flatearth", "illuminati", "deepstate", "ufos", "mkultra", "verschwoerung", "qanon", "deepstate", "ufos"},
        "domains": {"infowars.com", "reddit.com/r/conspiracy", "beforeitsnews.com", "vigilantcitizen.com"},
    },
}

SENSITIVE_NOTE = (
    ""
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Likes JSON export.")
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT, help="JSON output path.")
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT, help="Markdown summary output path.")
    parser.add_argument("--top", type=int, default=15, help="How many top items to include in each section.")
    return parser.parse_args()


def load_payload(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def author_index(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        user["id"]: user
        for user in payload.get("includes", {}).get("users", [])
        if "id" in user
    }


def extract_domains(tweet: dict[str, Any]) -> list[str]:
    domains: list[str] = []
    for url in tweet.get("entities", {}).get("urls", []):
        expanded = url.get("expanded_url")
        if not expanded:
            continue
        parsed = urlparse(expanded)
        hostname = (parsed.hostname or "").casefold()
        if hostname.startswith("www."):
            hostname = hostname[4:]
        if hostname and hostname not in {"x.com", "twitter.com", "t.co"}:
            domains.append(hostname)
    return domains


def tokenize(text: str) -> list[str]:
    cleaned = re.sub(r"https?://\S+", " ", text)
    cleaned = re.sub(r"[@#]\w+", " ", cleaned)
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9+\-]{2,}", cleaned.casefold())
    return [token for token in tokens if token not in STOPWORDS]


def build_post_url(tweet: dict[str, Any], authors_by_id: dict[str, dict[str, Any]]) -> str:
    tweet_id = tweet.get("id", "")
    author = authors_by_id.get(tweet.get("author_id", ""), {})
    username = author.get("username")
    if username and tweet_id:
        return f"https://x.com/{username}/status/{tweet_id}"
    if tweet_id:
        return f"https://x.com/i/web/status/{tweet_id}"
    return ""


def top_items(counter: Counter[str], limit: int) -> list[dict[str, Any]]:
    return [{"value": value, "count": count} for value, count in counter.most_common(limit)]


def classify_interests(tweets: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for tweet in tweets:
        tokens = set(tokenize(tweet.get("text", "")))
        domains = set(extract_domains(tweet))
        for category, rules in INTEREST_RULES.items():
            if tokens & rules["keywords"] or domains & rules["domains"]:
                grouped[category].append(tweet)
    return grouped


def summarize(payload: dict[str, Any], top_n: int) -> dict[str, Any]:
    likes = payload.get("likes", [])
    authors_by_id = author_index(payload)

    author_counter: Counter[str] = Counter()
    language_counter: Counter[str] = Counter()
    domain_counter: Counter[str] = Counter()
    keyword_counter: Counter[str] = Counter()
    hashtag_counter: Counter[str] = Counter()

    tweet_summaries: list[dict[str, Any]] = []
    for tweet in likes:
        author = authors_by_id.get(tweet.get("author_id", ""), {})
        author_label = author.get("username") or author.get("name") or tweet.get("author_id", "")
        if author_label:
            author_counter[str(author_label)] += 1

        if tweet.get("lang"):
            language_counter[str(tweet["lang"])] += 1

        for domain in extract_domains(tweet):
            domain_counter[domain] += 1

        for token in tokenize(tweet.get("text", "")):
            keyword_counter[token] += 1

        for hashtag in tweet.get("entities", {}).get("hashtags", []):
            tag = hashtag.get("tag")
            if tag:
                hashtag_counter[str(tag).casefold()] += 1

        tweet_summaries.append(
            {
                "id": tweet.get("id", ""),
                "created_at": tweet.get("created_at", ""),
                "url": build_post_url(tweet, authors_by_id),
                "text": tweet.get("text", ""),
                "domains": extract_domains(tweet),
            }
        )

    interest_groups = classify_interests(likes)
    interests: list[dict[str, Any]] = []
    for category, tweets in sorted(interest_groups.items(), key=lambda item: (-len(item[1]), item[0])):
        examples = [
            {
                "id": tweet.get("id", ""),
                "created_at": tweet.get("created_at", ""),
                "url": build_post_url(tweet, authors_by_id),
                "text": tweet.get("text", "")[:240],
            }
            for tweet in tweets[:3]
        ]
        interests.append({"category": category, "count": len(tweets), "examples": examples})

    created_values = [tweet.get("created_at", "") for tweet in likes if tweet.get("created_at")]
    date_range = {
        "oldest_post_created_at": min(created_values) if created_values else None,
        "newest_post_created_at": max(created_values) if created_values else None,
    }

    return {
        "generated_from": str(payload.get("mode", "likes")),
        "time_basis": payload.get("time_basis"),
        "since": payload.get("since"),
        "like_count": len(likes),
        "date_range": date_range,
        "safety_note": SENSITIVE_NOTE,
        "top_authors": top_items(author_counter, top_n),
        "top_languages": top_items(language_counter, top_n),
        "top_domains": top_items(domain_counter, top_n),
        "top_keywords": top_items(keyword_counter, top_n),
        "top_hashtags": top_items(hashtag_counter, top_n),
        "interests": interests[:top_n],
        "sample_likes": tweet_summaries[:top_n],
    }


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def render_markdown(profile: dict[str, Any]) -> str:
    lines = [
        "# Likes Profile",
        "",
        profile["safety_note"],
        "",
        f"- Likes analyzed: {profile['like_count']}",
        f"- Time basis: {profile.get('time_basis') or 'unknown'}",
        f"- Since filter: {profile.get('since') or 'none'}",
        f"- Oldest post created at: {profile['date_range'].get('oldest_post_created_at') or 'n/a'}",
        f"- Newest post created at: {profile['date_range'].get('newest_post_created_at') or 'n/a'}",
        "",
        "## Interest Clusters",
        "",
    ]

    for item in profile.get("interests", []):
        lines.append(f"- {item['category']}: {item['count']} likes")
    lines.extend(["", "## Top Authors", ""])
    for item in profile.get("top_authors", []):
        lines.append(f"- {item['value']}: {item['count']}")
    lines.extend(["", "## Top Domains", ""])
    for item in profile.get("top_domains", []):
        lines.append(f"- {item['value']}: {item['count']}")
    lines.extend(["", "## Top Keywords", ""])
    for item in profile.get("top_keywords", []):
        lines.append(f"- {item['value']}: {item['count']}")
    lines.extend(["", "## Top Languages", ""])
    for item in profile.get("top_languages", []):
        lines.append(f"- {item['value']}: {item['count']}")
    return "\n".join(lines) + "\n"


def write_markdown(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def main() -> int:
    args = parse_args()
    payload = load_payload(args.input)
    profile = summarize(payload, top_n=args.top)
    write_json(args.json_out, profile)
    write_markdown(args.md_out, render_markdown(profile))
    print(f"Wrote likes profile to {args.json_out} and {args.md_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
