from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


APPROVED_STATUSES = {"auto_approved", "approved"}
REVIEW_STATUSES = {"needs_review"}
DEFAULT_BATCHES = ("exact_merge",)
SEMANTIC_BATCH = "semantic_merge"


def read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def write_rows(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def load_selected_review_ids(file_path: Path | None, inline_ids: list[str]) -> list[str]:
    selected = [value.strip() for value in inline_ids if value.strip()]
    if not file_path:
        return selected

    for line in file_path.read_text(encoding="utf-8").splitlines():
        candidate = line.strip()
        if not candidate or candidate.startswith("#"):
            continue
        selected.append(candidate)
    return selected


def build_round2_rows(
    approved_rows: list[dict[str, str]],
    review_rows: list[dict[str, str]],
    include_batches: tuple[str, ...],
    selected_review_ids: list[str],
) -> list[dict[str, str]]:
    chosen: list[dict[str, str]] = []

    for row in approved_rows:
        if row.get("review_status") not in APPROVED_STATUSES:
            continue
        if row.get("batch") not in include_batches:
            continue
        chosen.append(dict(row))

    if not selected_review_ids:
        return chosen

    review_lookup = {
        row.get("action_id", ""): row
        for row in review_rows
        if row.get("review_status") in REVIEW_STATUSES
    }
    chosen_ids = {row.get("action_id", "") for row in chosen}

    for action_id in selected_review_ids:
        if action_id in chosen_ids:
            continue
        review_row = review_lookup.get(action_id)
        if not review_row:
            raise ValueError(f"Review action_id not found or not pending review: {action_id}")
        promoted = dict(review_row)
        promoted["review_status"] = "approved"
        chosen.append(promoted)
        chosen_ids.add(action_id)

    return chosen


def build_semantic_review_rows(review_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        dict(row)
        for row in review_rows
        if row.get("batch") == SEMANTIC_BATCH and row.get("review_status") in REVIEW_STATUSES
    ]


def build_summary(
    round2_rows: list[dict[str, str]],
    semantic_review_rows: list[dict[str, str]],
    include_batches: tuple[str, ...],
    selected_review_ids: list[str],
) -> dict[str, object]:
    return {
        "round2_actions": len(round2_rows),
        "round2_batches": sorted({row.get("batch", "") for row in round2_rows}),
        "semantic_review_rows": len(semantic_review_rows),
        "selected_review_action_ids": selected_review_ids,
        "default_batches": list(include_batches),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare a second-round action CSV focused on safe batches and a separate semantic review shortlist."
    )
    parser.add_argument("--approved-input", required=True, type=Path, help="Path to tag_actions_approved.csv from final-check.")
    parser.add_argument("--review-input", required=True, type=Path, help="Path to review_required.csv from final-check.")
    parser.add_argument("--output-actions", required=True, type=Path, help="Output CSV path for the round-2 executable actions.")
    parser.add_argument(
        "--output-semantic-review",
        required=True,
        type=Path,
        help="Output CSV path for pending semantic_merge rows that still need approval.",
    )
    parser.add_argument("--summary-output", type=Path, help="Optional JSON summary path.")
    parser.add_argument(
        "--include-batch",
        action="append",
        default=[],
        help="Approved batch to include in the round-2 actions. Defaults to exact_merge only.",
    )
    parser.add_argument(
        "--include-review-action-id",
        action="append",
        default=[],
        help="Promote a pending review action_id into the round-2 output with review_status=approved.",
    )
    parser.add_argument(
        "--include-review-actions-file",
        type=Path,
        help="Optional text file with one action_id per line to promote from review_required.csv.",
    )
    args = parser.parse_args()

    include_batches = tuple(args.include_batch or DEFAULT_BATCHES)
    selected_review_ids = load_selected_review_ids(args.include_review_actions_file, args.include_review_action_id)

    fieldnames, approved_rows = read_rows(args.approved_input)
    review_fieldnames, review_rows = read_rows(args.review_input)
    output_fieldnames = fieldnames or review_fieldnames

    round2_rows = build_round2_rows(approved_rows, review_rows, include_batches, selected_review_ids)
    semantic_review_rows = build_semantic_review_rows(review_rows)

    write_rows(args.output_actions, output_fieldnames, round2_rows)
    write_rows(args.output_semantic_review, review_fieldnames or output_fieldnames, semantic_review_rows)

    summary = build_summary(round2_rows, semantic_review_rows, include_batches, selected_review_ids)
    if args.summary_output:
        args.summary_output.parent.mkdir(parents=True, exist_ok=True)
        args.summary_output.write_text(json.dumps(summary, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")

    print(
        f"Wrote {len(round2_rows)} round-2 actions to {args.output_actions} "
        f"and {len(semantic_review_rows)} semantic review rows to {args.output_semantic_review}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
