from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable


ACTION_FIELDNAMES = [
    "action_id",
    "batch",
    "action_type",
    "risk",
    "source_term_id",
    "source_ttid",
    "source_trid",
    "source_lang",
    "target_cluster",
    "target_term_id",
    "target_ttid",
    "target_trid",
    "target_lang",
    "target_name",
    "target_slug",
    "target_count",
    "new_name",
    "new_slug",
    "reason",
    "confidence",
    "review_status",
    "flags",
    "current_name",
    "current_slug",
    "current_count",
    "source_language_code",
    "object_ids",
    "archive_url",
    "last_used_at",
]


def safe_int(value: str | None) -> int:
    try:
        return int((value or "").strip() or "0")
    except ValueError:
        return 0


def object_ids_count(value: str | None) -> int:
    return len([item for item in (value or "").split("|") if item.strip()])


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def choose_reference_row(
    missing_row: dict[str, str],
    surviving_rows: list[dict[str, str]],
) -> dict[str, str]:
    original_language = (missing_row.get("source_language_code") or "").strip()
    missing_language = (missing_row.get("language_code") or "").strip()

    if original_language:
        for row in surviving_rows:
            if row.get("language_code") == original_language:
                return row

    for row in surviving_rows:
        if row.get("source_language_code", "").strip() == "":
            return row

    for row in surviving_rows:
        if row.get("language_code") != missing_language:
            return row

    return surviving_rows[0]


def build_recovery_actions(
    before_rows: Iterable[dict[str, str]],
    after_rows: Iterable[dict[str, str]],
    *,
    min_count: int = 1,
    languages: set[str] | None = None,
    touched_trids: set[str] | None = None,
) -> tuple[list[dict[str, str]], dict[str, object]]:
    before_rows = list(before_rows)
    after_rows = list(after_rows)
    after_term_ids = {row.get("term_id", "") for row in after_rows}
    after_by_trid: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in after_rows:
        after_by_trid[row.get("trid", "")].append(row)

    actions: list[dict[str, str]] = []
    summary = {
        "missing_terms_total": 0,
        "missing_with_posts_total": 0,
        "recovery_actions_total": 0,
        "recovery_posts_total": 0,
        "missing_by_language": {},
        "missing_with_posts_by_language": {},
        "recovery_by_language": {},
        "missing_with_posts_without_surviving_cluster": 0,
        "min_count": min_count,
        "languages": sorted(languages) if languages else [],
    }

    missing_by_language: Counter[str] = Counter()
    missing_with_posts_by_language: Counter[str] = Counter()
    recovery_by_language: Counter[str] = Counter()

    for row in before_rows:
        term_id = row.get("term_id", "")
        if term_id in after_term_ids:
            continue

        language = (row.get("language_code") or "").strip()
        count = safe_int(row.get("count"))
        relationship_count = object_ids_count(row.get("object_ids"))
        trid = row.get("trid", "")
        if touched_trids is not None and trid not in touched_trids:
            continue
        surviving_rows = after_by_trid.get(trid, [])

        summary["missing_terms_total"] += 1
        missing_by_language[language] += 1

        if count <= 0 and relationship_count <= 0:
            continue

        summary["missing_with_posts_total"] += 1
        missing_with_posts_by_language[language] += 1

        if languages and language not in languages:
            continue
        if max(count, relationship_count) < min_count:
            continue
        if not surviving_rows:
            summary["missing_with_posts_without_surviving_cluster"] += 1
            reference: dict[str, str] = {}
        else:
            reference = choose_reference_row(row, surviving_rows)
        action = {
            "action_id": f"term-{term_id}-recover_translation",
            "batch": "recover_translation",
            "action_type": "recover_translation",
            "risk": "high",
            "source_term_id": term_id,
            "source_ttid": row.get("term_taxonomy_id", ""),
            "source_trid": trid,
            "source_lang": language,
            "target_cluster": row.get("slug", ""),
            "target_term_id": reference.get("term_id", ""),
            "target_ttid": reference.get("term_taxonomy_id", ""),
            "target_trid": reference.get("trid", ""),
            "target_lang": reference.get("language_code", ""),
            "target_name": reference.get("name", ""),
            "target_slug": reference.get("slug", ""),
            "target_count": reference.get("count", ""),
            "new_name": row.get("name", ""),
            "new_slug": row.get("slug", ""),
            "reason": "Recreate the missing translated tag from the pre-delete export and restore its original post relationships.",
            "confidence": "1.00",
            "review_status": "auto_approved",
            "flags": "recovery|missing_after_delete",
            "current_name": row.get("name", ""),
            "current_slug": row.get("slug", ""),
            "current_count": row.get("count", ""),
            "source_language_code": row.get("source_language_code", ""),
            "object_ids": row.get("object_ids", ""),
            "archive_url": row.get("archive_url", ""),
            "last_used_at": row.get("last_used_at", ""),
        }
        actions.append(action)
        recovery_by_language[language] += 1
        summary["recovery_posts_total"] += max(count, relationship_count)

    actions.sort(
        key=lambda row: (
            row["source_trid"],
            1 if row.get("source_language_code") else 0,
            row["source_lang"],
            row["current_slug"],
            row["action_id"],
        )
    )
    summary["recovery_actions_total"] = len(actions)
    summary["missing_by_language"] = dict(sorted(missing_by_language.items()))
    summary["missing_with_posts_by_language"] = dict(sorted(missing_with_posts_by_language.items()))
    summary["recovery_by_language"] = dict(sorted(recovery_by_language.items()))
    return actions, summary


def write_actions(path: Path, actions: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ACTION_FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(actions)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a recovery manifest for tags lost between two exports.")
    parser.add_argument("--before-export", type=Path, required=True)
    parser.add_argument("--after-export", type=Path, required=True)
    parser.add_argument("--output-actions", type=Path, required=True)
    parser.add_argument("--summary-output", type=Path, required=True)
    parser.add_argument("--min-count", type=int, default=1)
    parser.add_argument("--languages", default="")
    parser.add_argument(
        "--touched-trids-from-actions",
        type=Path,
        default=None,
        help="Optional action CSV; only recover missing rows whose trid appears as source_trid in this file.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    languages = {value.strip() for value in args.languages.split(",") if value.strip()} or None
    touched_trids = None
    if args.touched_trids_from_actions:
        touched_trids = {
            row.get("source_trid", "").strip()
            for row in load_rows(args.touched_trids_from_actions)
            if row.get("source_trid", "").strip()
        }
    actions, summary = build_recovery_actions(
        load_rows(args.before_export),
        load_rows(args.after_export),
        min_count=args.min_count,
        languages=languages,
        touched_trids=touched_trids,
    )
    write_actions(args.output_actions, actions)
    args.summary_output.parent.mkdir(parents=True, exist_ok=True)
    args.summary_output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
