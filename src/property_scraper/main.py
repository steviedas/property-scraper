from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup
from rapidfuzz import fuzz

BASE_URL = "https://www.rightmove.co.uk"
LISTING_PATH_RE = re.compile(r"^/properties/\d+")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)


@dataclass(slots=True)
class ListingMatch:
    postcode: str
    listing_url: str
    term: str
    score: float
    snippet: str


def rightmove_search_url(postcode: str) -> str:
    encoded = quote_plus(postcode.strip())
    return (
        f"{BASE_URL}/property-for-sale/find.html"
        f"?keywords={encoded}&sortType=6&propertyTypes=&mustHave=&dontShow=&furnishTypes="
    )


def fetch(url: str, session: requests.Session, timeout: float = 20) -> str:
    response = session.get(url, timeout=timeout)
    response.raise_for_status()
    return response.text


def extract_listing_urls(search_html: str) -> list[str]:
    soup = BeautifulSoup(search_html, "lxml")
    found: set[str] = set()

    for link in soup.select("a[href]"):
        href = link.get("href", "")
        if LISTING_PATH_RE.match(href):
            found.add(f"{BASE_URL}{href.split('?')[0]}")

    return sorted(found)


def extract_description_text(listing_html: str) -> str:
    soup = BeautifulSoup(listing_html, "lxml")

    candidates = []
    selectors = [
        "div[data-testid='property-description']",
        "section[data-testid='description']",
        "div.STw8udCxUaBUMfOOZu0iL",
        "div._2uQQ3SV0eMHL1P6t5ZDo2q",
    ]

    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            text = node.get_text(" ", strip=True)
            if text:
                candidates.append(text)

    if candidates:
        return " ".join(candidates)

    return soup.get_text(" ", strip=True)


def best_fuzzy_match(text: str, terms: Iterable[str]) -> tuple[str, float]:
    best_term = ""
    best_score = 0.0
    for term in terms:
        score = float(fuzz.token_set_ratio(term, text))
        if score > best_score:
            best_score = score
            best_term = term
    return best_term, best_score


def text_snippet(text: str, term: str, size: int = 220) -> str:
    if not text:
        return ""

    idx = text.lower().find(term.lower())
    if idx == -1:
        return text[:size]

    start = max(0, idx - (size // 2))
    end = min(len(text), start + size)
    return text[start:end]


def read_items(raw_items: str | None, file_path: str | None) -> list[str]:
    items: list[str] = []

    if raw_items:
        items.extend([x.strip() for x in raw_items.split(",") if x.strip()])

    if file_path:
        for line in Path(file_path).read_text(encoding="utf-8").splitlines():
            value = line.strip()
            if value:
                items.append(value)

    # Preserve order while deduplicating
    seen: set[str] = set()
    deduped: list[str] = []
    for item in items:
        key = item.lower()
        if key not in seen:
            deduped.append(item)
            seen.add(key)
    return deduped


def search_listings(
    postcodes: list[str],
    terms: list[str],
    min_score: float,
    delay_seconds: float,
) -> list[ListingMatch]:
    if not postcodes:
        raise ValueError("No postcodes were provided.")
    if not terms:
        raise ValueError("No terms were provided.")

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    matches: list[ListingMatch] = []
    for postcode in postcodes:
        search_url = rightmove_search_url(postcode)
        search_html = fetch(search_url, session)
        listing_urls = extract_listing_urls(search_html)

        print(f"[{postcode}] found {len(listing_urls)} listing URLs")

        for listing_url in listing_urls:
            try:
                listing_html = fetch(listing_url, session)
                description = extract_description_text(listing_html)
                term, score = best_fuzzy_match(description, terms)
                if score >= min_score:
                    matches.append(
                        ListingMatch(
                            postcode=postcode,
                            listing_url=listing_url,
                            term=term,
                            score=score,
                            snippet=text_snippet(description, term),
                        )
                    )
                    print(f"  MATCH {score:.1f} [{term}] {listing_url}")
            except requests.RequestException as exc:
                print(f"  ERROR {listing_url} -> {exc}", file=sys.stderr)

            time.sleep(delay_seconds)

    return matches


def write_csv(matches: list[ListingMatch], path: str) -> None:
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["postcode", "listing_url", "term", "score", "snippet"],
        )
        writer.writeheader()
        for match in matches:
            writer.writerow(
                {
                    "postcode": match.postcode,
                    "listing_url": match.listing_url,
                    "term": match.term,
                    "score": f"{match.score:.2f}",
                    "snippet": match.snippet,
                }
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Search Rightmove listings by postcode and fuzzy match listing descriptions."
    )
    parser.add_argument(
        "--postcodes",
        help="Comma-separated list of postcodes (e.g. 'SW1A 1AA,EC1A 1BB').",
    )
    parser.add_argument(
        "--postcodes-file",
        help="Path to a text file with one postcode per line.",
    )
    parser.add_argument(
        "--terms",
        help="Comma-separated list of fuzzy-match terms.",
    )
    parser.add_argument(
        "--terms-file",
        help="Path to a text file with one term per line.",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=80.0,
        help="Minimum fuzzy score (0-100). Default: 80.",
    )
    parser.add_argument(
        "--delay-seconds",
        type=float,
        default=1.5,
        help="Delay between listing fetches in seconds. Default: 1.5.",
    )
    parser.add_argument(
        "--output",
        default="matches.csv",
        help="CSV output path. Default: matches.csv.",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    postcodes = read_items(args.postcodes, args.postcodes_file)
    terms = read_items(args.terms, args.terms_file)

    try:
        matches = search_listings(
            postcodes=postcodes,
            terms=terms,
            min_score=args.min_score,
            delay_seconds=max(args.delay_seconds, 0),
        )
    except ValueError as exc:
        parser.error(str(exc))

    write_csv(matches, args.output)
    print(f"Saved {len(matches)} matches to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
