#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Iterable

LANGUAGES = ("pt", "en", "es")
CATEGORY_FIELDS = [
    "trid",
    "language_code",
    "source_language_code",
    "term_id",
    "term_taxonomy_id",
    "parent_term_id",
    "parent_ttid",
    "parent_trid",
    "parent_language_code",
    "parent_name",
    "parent_slug",
    "path_ids",
    "path_names",
    "path_slugs",
    "name",
    "slug",
    "count",
    "object_ids",
    "post_statuses",
    "last_used_at",
    "archive_url",
    "data_source",
]


def clean_base_url(value: str) -> str:
    return value.rstrip("/")


def fetch_json(url: str, timeout: int) -> list[dict[str, object]]:
    request = urllib.request.Request(url, headers={"User-Agent": "category-audit/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read().decode("utf-8")
    data = json.loads(payload)
    if not isinstance(data, list):
        raise RuntimeError(f"Expected a JSON list from {url}")
    return [item for item in data if isinstance(item, dict)]


def category_url(base_url: str, language: str, page: int, per_page: int) -> str:
    params = {
        "per_page": str(per_page),
        "page": str(page),
        "lang": language,
        "_fields": "id,count,link,name,slug,parent",
    }
    return f"{base_url}/wp-json/wp/v2/categories?{urllib.parse.urlencode(params)}"


def fetch_language(base_url: str, language: str, per_page: int, timeout: int) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    page = 1
    while True:
        data = fetch_json(category_url(base_url, language, page, per_page), timeout)
        if not data:
            break
        rows.extend(data)
        if len(data) < per_page:
            break
        page += 1
    return rows


def path_for(row: dict[str, object], by_id: dict[str, dict[str, object]], field: str) -> str:
    parts: list[str] = []
    current = row
    seen: set[str] = set()
    while current:
        term_id = str(current.get("id") or "")
        if not term_id or term_id in seen:
            break
        seen.add(term_id)
        if field == "id":
            parts.append(term_id)
        else:
            parts.append(str(current.get(field) or ""))
        parent_id = str(current.get("parent") or "")
        current = by_id.get(parent_id, {})
    return "|".join(reversed([part for part in parts if part]))


def build_csv_rows(raw_by_language: dict[str, list[dict[str, object]]]) -> list[dict[str, str]]:
    by_language_id = {
        language: {str(row.get("id") or ""): row for row in rows}
        for language, rows in raw_by_language.items()
    }

    output_rows: list[dict[str, str]] = []
    for language, rows in raw_by_language.items():
        by_id = by_language_id[language]
        for row in rows:
            term_id = str(row.get("id") or "")
            parent_id = str(row.get("parent") or "")
            parent = by_id.get(parent_id, {})
            output_rows.append(
                {
                    "trid": "",
                    "language_code": language,
                    "source_language_code": "",
                    "term_id": term_id,
                    "term_taxonomy_id": term_id,
                    "parent_term_id": parent_id if parent_id != "0" else "",
                    "parent_ttid": parent_id if parent_id != "0" else "",
                    "parent_trid": "",
                    "parent_language_code": language if parent_id and parent_id != "0" else "",
                    "parent_name": str(parent.get("name") or ""),
                    "parent_slug": str(parent.get("slug") or ""),
                    "path_ids": path_for(row, by_id, "id"),
                    "path_names": path_for(row, by_id, "name"),
                    "path_slugs": path_for(row, by_id, "slug"),
                    "name": str(row.get("name") or ""),
                    "slug": str(row.get("slug") or ""),
                    "count": str(row.get("count") or "0"),
                    "object_ids": "",
                    "post_statuses": "",
                    "last_used_at": "",
                    "archive_url": str(row.get("link") or ""),
                    "data_source": "wp_rest_public_categories",
                }
            )
    return output_rows


def write_csv(path: Path, rows: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CATEGORY_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export public WordPress category REST data to the category audit CSV shape.")
    parser.add_argument("--base-url", default="https://example.org", help="WordPress site base URL.")
    parser.add_argument("--output", required=True, type=Path, help="Destination CSV path.")
    parser.add_argument("--languages", default=",".join(LANGUAGES), help="Comma-separated WPML language codes.")
    parser.add_argument("--per-page", default=100, type=int, help="REST page size.")
    parser.add_argument("--timeout", default=30, type=int, help="HTTP timeout in seconds.")
    args = parser.parse_args(argv)

    base_url = clean_base_url(args.base_url)
    languages = [language.strip() for language in args.languages.split(",") if language.strip()]
    raw_by_language: dict[str, list[dict[str, object]]] = {}
    for language in languages:
        raw_by_language[language] = fetch_language(base_url, language, args.per_page, args.timeout)

    rows = build_csv_rows(raw_by_language)
    write_csv(args.output, rows)
    print(f"Wrote {len(rows)} public category rows to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
