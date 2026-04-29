#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ACTION_FIELDS = [
    "action_id",
    "batch",
    "action_type",
    "execution_status",
    "review_status",
    "risk",
    "concept_key",
    "source_term_id",
    "source_ttid",
    "source_trid",
    "source_lang",
    "source_name",
    "source_slug",
    "source_count",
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
]

def clean(value: object) -> str:
    return "" if value is None else str(value).strip()


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [{key: clean(value) for key, value in row.items()} for row in reader]


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean(row.get(field, "")) for field in fieldnames})


def approve_actions(rows: list[dict[str, str]]) -> list[dict[str, object]]:
    approved: list[dict[str, object]] = []
    for row in rows:
        promoted = dict(row)
        promoted["execution_status"] = "approved_for_staging"
        promoted["review_status"] = "approved"
        approved.append(promoted)

    return approved


def approve_suggestions(rows: list[dict[str, str]]) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    approved_rows: list[dict[str, object]] = []
    create_candidates: list[dict[str, object]] = []

    for row in rows:
        promoted: dict[str, object] = dict(row)
        if clean(row.get("suggested_name")):
            promoted["suggestion_status"] = "approved"

        approved_rows.append(promoted)
        if clean(promoted.get("suggestion_status")) == "approved" and clean(promoted.get("suggested_name")):
            create_candidates.append(promoted)

    return approved_rows, create_candidates


def main() -> int:
    parser = argparse.ArgumentParser(description="Promote approved category WPML repair decisions into execution-ready CSVs.")
    parser.add_argument("--actions-input", required=True, type=Path)
    parser.add_argument("--suggestions-input", required=True, type=Path)
    parser.add_argument("--categories-input", required=True, type=Path)
    parser.add_argument("--actions-output", required=True, type=Path)
    parser.add_argument("--suggestions-output", required=True, type=Path)
    parser.add_argument("--create-candidates-output", required=True, type=Path)
    parser.add_argument("--summary-output", required=True, type=Path)
    args = parser.parse_args()

    action_fields, action_rows = read_csv(args.actions_input)
    suggestion_fields, suggestion_rows = read_csv(args.suggestions_input)

    approved_actions = approve_actions(action_rows)
    approved_suggestions, create_candidates = approve_suggestions(suggestion_rows)

    write_csv(args.actions_output, action_fields or ACTION_FIELDS, approved_actions)
    write_csv(args.suggestions_output, suggestion_fields, approved_suggestions)
    write_csv(args.create_candidates_output, suggestion_fields, create_candidates)

    action_type_counts: dict[str, int] = {}
    for row in approved_actions:
        action_type = clean(row.get("action_type"))
        action_type_counts[action_type] = action_type_counts.get(action_type, 0) + 1

    status_counts: dict[str, int] = {}
    for row in approved_suggestions:
        status = clean(row.get("suggestion_status"))
        status_counts[status] = status_counts.get(status, 0) + 1

    summary = {
        "approved_actions": len(approved_actions),
        "approved_actions_by_type": action_type_counts,
        "approved_translation_suggestions": len(create_candidates),
        "translation_suggestions_by_status": status_counts,
        "unresolved_translation_suggestions": status_counts.get("needs_editorial_translation", 0),
    }
    args.summary_output.parent.mkdir(parents=True, exist_ok=True)
    args.summary_output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        f"Wrote {len(approved_actions)} approved actions, "
        f"{len(create_candidates)} approved translation suggestions, "
        f"{status_counts.get('needs_editorial_translation', 0)} unresolved suggestions."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
