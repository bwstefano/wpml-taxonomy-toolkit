#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
from pathlib import Path

try:
    from scripts import category_audit
except ModuleNotFoundError:
    import category_audit  # type: ignore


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


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ACTION_FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean(row.get(field, "")) for field in ACTION_FIELDS})


def row_count(row: dict[str, str]) -> int:
    object_ids = [value for value in clean(row.get("object_ids")).split("|") if value]
    try:
        count = int(clean(row.get("count")) or "0")
    except ValueError:
        count = 0
    return max(count, len(object_ids))


def build_actions(categories_csv: Path, suggestions_csv: Path) -> list[dict[str, object]]:
    _, category_rows = read_csv(categories_csv)
    _, suggestion_rows = read_csv(suggestions_csv)
    categories_by_term_id = {clean(row.get("term_id")): row for row in category_rows}

    actions: list[dict[str, object]] = []
    for index, suggestion in enumerate(suggestion_rows, start=1):
        if clean(suggestion.get("suggestion_status")) != "approved":
            continue
        if not clean(suggestion.get("suggested_name")):
            continue

        source_term_id = clean(suggestion.get("source_term_id"))
        source = categories_by_term_id.get(source_term_id)
        if not source:
            raise ValueError(f"Source term {source_term_id} from {suggestions_csv} was not found in {categories_csv}")

        target_lang = clean(suggestion.get("missing_language"))
        source_name = clean(source.get("name"))
        source_slug = clean(source.get("slug"))
        concept = category_audit.concept_key({"name": source_name, "slug": source_slug})
        confidence = clean(suggestion.get("confidence")) or "0.84"

        actions.append(
            {
                "action_id": f"category-create-translation-{len(actions) + 1:04d}",
                "batch": "create_translation",
                "action_type": "create_translation",
                "execution_status": "approved_for_staging",
                "review_status": "approved",
                "risk": "low",
                "concept_key": concept,
                "source_term_id": source_term_id,
                "source_ttid": clean(source.get("term_taxonomy_id")),
                "source_trid": clean(source.get("trid")),
                "source_lang": clean(source.get("language_code")),
                "source_name": source_name,
                "source_slug": source_slug,
                "source_count": str(row_count(source)),
                "target_term_id": "",
                "target_ttid": "",
                "target_trid": "",
                "target_lang": target_lang,
                "target_name": "",
                "target_slug": "",
                "target_count": "",
                "new_name": clean(suggestion.get("suggested_name")),
                "new_slug": clean(suggestion.get("suggested_slug")),
                "reason": clean(suggestion.get("reason")),
                "confidence": confidence,
            }
        )

    return actions


def main() -> int:
    parser = argparse.ArgumentParser(description="Build executable create_translation actions for approved category suggestions.")
    parser.add_argument("--categories-input", required=True, type=Path)
    parser.add_argument("--suggestions-input", required=True, type=Path)
    parser.add_argument("--actions-output", required=True, type=Path)
    args = parser.parse_args()

    actions = build_actions(args.categories_input, args.suggestions_input)
    write_csv(args.actions_output, actions)
    print(f"Wrote {len(actions)} create_translation actions to {args.actions_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
