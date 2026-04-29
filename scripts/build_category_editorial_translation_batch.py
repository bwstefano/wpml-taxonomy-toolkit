#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

try:
    from scripts import build_category_create_translation_actions
except ModuleNotFoundError:
    import build_category_create_translation_actions  # type: ignore


SUGGESTION_FIELDS = [
    "suggestion_id",
    "trid",
    "missing_language",
    "source_term_id",
    "source_lang",
    "source_name",
    "source_slug",
    "source_count",
    "suggested_name",
    "suggested_slug",
    "suggestion_status",
    "reason",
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


def load_editorial_translation_map(path: Path) -> tuple[dict[tuple[str, str], tuple[str, str, str]], dict[tuple[str, str], str]]:
    _, rows = read_csv(path)
    translations: dict[tuple[str, str], tuple[str, str, str]] = {}
    held_back: dict[tuple[str, str], str] = {}
    for row in rows:
        key = (clean(row.get("trid")), clean(row.get("missing_language")))
        if not key[0] or not key[1]:
            continue
        status = clean(row.get("suggestion_status")) or "approved"
        reason = clean(row.get("reason")) or "Editorial category translation supplied by review CSV."
        if status == "held_for_rebind":
            held_back[key] = reason
            continue
        name = clean(row.get("suggested_name"))
        slug = clean(row.get("suggested_slug"))
        if name and slug:
            translations[key] = (name, slug, reason)
    return translations, held_back


def fill_suggestions(
    rows: list[dict[str, str]],
    translations: dict[tuple[str, str], tuple[str, str, str]],
    held_back_translations: dict[tuple[str, str], str],
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    filled: list[dict[str, object]] = []
    approved: list[dict[str, object]] = []
    missing_keys: list[tuple[str, str]] = []
    held_back: list[dict[str, object]] = []

    for row in rows:
        promoted: dict[str, object] = dict(row)
        key = (clean(row.get("trid")), clean(row.get("missing_language")))
        translation = translations.get(key)
        if translation:
            promoted["suggested_name"] = translation[0]
            promoted["suggested_slug"] = translation[1]
            promoted["suggestion_status"] = "approved"
            promoted["reason"] = translation[2]
            approved.append(promoted)
        elif key in held_back_translations:
            promoted["suggestion_status"] = "held_for_rebind"
            promoted["reason"] = held_back_translations[key]
            held_back.append(promoted)
        else:
            missing_keys.append(key)
        filled.append(promoted)

    if missing_keys:
        formatted = ", ".join(f"{trid}:{language}" for trid, language in missing_keys)
        raise ValueError(f"Missing editorial translations for: {formatted}")

    return filled, approved, held_back


def main() -> int:
    parser = argparse.ArgumentParser(description="Fill final category translation gaps with editorial translations and build actions.")
    parser.add_argument("--categories-input", required=True, type=Path)
    parser.add_argument("--suggestions-input", required=True, type=Path)
    parser.add_argument("--suggestions-output", required=True, type=Path)
    parser.add_argument("--approved-suggestions-output", required=True, type=Path)
    parser.add_argument("--actions-output", required=True, type=Path)
    parser.add_argument("--summary-output", required=True, type=Path)
    parser.add_argument(
        "--editorial-translations",
        required=True,
        type=Path,
        help="CSV with trid, missing_language, suggested_name, suggested_slug, optional suggestion_status and reason.",
    )
    args = parser.parse_args()

    suggestion_fields, suggestion_rows = read_csv(args.suggestions_input)
    translations, held_back_translations = load_editorial_translation_map(args.editorial_translations)
    filled, approved, held_back = fill_suggestions(suggestion_rows, translations, held_back_translations)
    write_csv(args.suggestions_output, suggestion_fields or SUGGESTION_FIELDS, filled)
    write_csv(args.approved_suggestions_output, suggestion_fields or SUGGESTION_FIELDS, approved)

    actions = build_category_create_translation_actions.build_actions(args.categories_input, args.approved_suggestions_output)
    build_category_create_translation_actions.write_csv(args.actions_output, actions)

    summary = {
        "source_suggestions": len(suggestion_rows),
        "approved_translation_suggestions": len(approved),
        "create_translation_actions": len(actions),
        "held_back": len(held_back),
        "held_back_keys": [
            {
                "trid": clean(row.get("trid")),
                "missing_language": clean(row.get("missing_language")),
                "reason": clean(row.get("reason")),
            }
            for row in held_back
        ],
    }
    args.summary_output.parent.mkdir(parents=True, exist_ok=True)
    args.summary_output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
