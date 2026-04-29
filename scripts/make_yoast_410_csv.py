from __future__ import annotations

import argparse
import csv
from pathlib import Path
from urllib.parse import urlparse


YOAST_FIELDS = ["Origin", "Target", "Type", "Format"]
ALLOWED_STATUSES = {"auto_approved", "approved"}


def load_export_urls(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}

    urls: dict[str, str] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            term_id = (row.get("term_id") or "").strip()
            archive_url = (row.get("archive_url") or "").strip()
            if term_id and archive_url:
                urls[term_id] = archive_url
    return urls


def origin_from_url(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path or url
    if not path.startswith("/"):
        path = f"/{path}"
    if not path.endswith("/"):
        path = f"{path}/"
    return path


def fallback_origin(language_code: str, slug: str) -> str:
    slug = slug.strip("/")
    if not slug:
        return ""
    language_code = language_code.lower()
    if language_code in {"en", "es"}:
        return f"/{language_code}/tag/{slug}/"
    return f"/tag/{slug}/"


def build_rows(actions_path: Path, export_path: Path, batch: str) -> list[dict[str, str]]:
    export_urls = load_export_urls(export_path)
    rows: list[dict[str, str]] = []
    seen: set[str] = set()

    with actions_path.open(newline="", encoding="utf-8") as handle:
        for action in csv.DictReader(handle):
            if action.get("batch") != batch:
                continue
            if action.get("action_type") != "delete":
                continue
            if action.get("review_status") not in ALLOWED_STATUSES:
                continue

            term_id = (action.get("source_term_id") or "").strip()
            origin = origin_from_url(export_urls.get(term_id, ""))
            if not origin or origin == "/":
                origin = fallback_origin(action.get("source_lang", ""), action.get("current_slug", ""))
            if not origin or origin in seen:
                continue

            seen.add(origin)
            rows.append({"Origin": origin, "Target": "", "Type": "410", "Format": "plain"})

    rows.sort(key=lambda row: row["Origin"])
    return rows


def write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=YOAST_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a Yoast SEO Premium 410 Gone CSV for deleted tags.")
    parser.add_argument("--actions", required=True, type=Path, help="Path to tag_actions_approved.csv")
    parser.add_argument("--export", required=True, type=Path, help="Path to the tag export used to create the actions")
    parser.add_argument("--output", required=True, type=Path, help="Output CSV path")
    parser.add_argument("--batch", default="delete_unused", help="Action batch to convert into 410 rows")
    args = parser.parse_args()

    rows = build_rows(args.actions, args.export, args.batch)
    write_rows(args.output, rows)
    print(f"Wrote {len(rows)} Yoast 410 rows to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
