#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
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

LEGACY_LANGS = {"pt-pt", "pt-br"}


def clean(value: object) -> str:
    return "" if value is None else str(value).strip()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [{key: clean(value) for key, value in row.items()} for row in csv.DictReader(handle)]


def read_optional_csv(path: Path | None) -> list[dict[str, str]]:
    return read_csv(path) if path else []


def load_legacy_merge_targets(path: Path | None) -> dict[str, str]:
    targets: dict[str, str] = {}
    for row in read_optional_csv(path):
        source = clean(row.get("source_term_id"))
        target = clean(row.get("target_term_id"))
        if source and target:
            targets[source] = target
    return targets


def load_legacy_conversions(path: Path | None) -> dict[str, tuple[str, str]]:
    conversions: dict[str, tuple[str, str]] = {}
    for row in read_optional_csv(path):
        source = clean(row.get("source_term_id"))
        name = clean(row.get("new_name"))
        slug = clean(row.get("new_slug"))
        if source and name and slug:
            conversions[source] = (name, slug)
    return conversions


def load_label_fixes(path: Path | None) -> dict[str, tuple[str, str, str]]:
    fixes: dict[str, tuple[str, str, str]] = {}
    for row in read_optional_csv(path):
        source = clean(row.get("source_term_id"))
        name = clean(row.get("new_name"))
        slug = clean(row.get("new_slug"))
        reason = clean(row.get("reason")) or "Editorial category label fix supplied by review CSV."
        if source and name and slug:
            fixes[source] = (name, slug, reason)
    return fixes


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ACTION_FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean(row.get(field, "")) for field in ACTION_FIELDS})


def write_review_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean(row.get(field, "")) for field in fieldnames})


def safe_int(value: object) -> int:
    try:
        return int(clean(value) or "0")
    except ValueError:
        return 0


def row_count(row: dict[str, str]) -> int:
    return safe_int(row.get("count"))


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")


def source_fields(row: dict[str, str]) -> dict[str, object]:
    return {
        "source_term_id": clean(row.get("term_id")),
        "source_ttid": clean(row.get("term_taxonomy_id")),
        "source_trid": clean(row.get("trid")),
        "source_lang": clean(row.get("language_code")),
        "source_name": clean(row.get("name")),
        "source_slug": clean(row.get("slug")),
        "source_count": str(row_count(row)),
    }


def target_fields(row: dict[str, str]) -> dict[str, object]:
    return {
        "target_term_id": clean(row.get("term_id")),
        "target_ttid": clean(row.get("term_taxonomy_id")),
        "target_trid": clean(row.get("trid")),
        "target_lang": clean(row.get("language_code")),
        "target_name": clean(row.get("name")),
        "target_slug": clean(row.get("slug")),
        "target_count": str(row_count(row)),
    }


def action_row(action_id: str, **values: object) -> dict[str, object]:
    row = {field: "" for field in ACTION_FIELDS}
    row.update(values)
    row["action_id"] = action_id
    return row


def build_legacy_actions(
    rows: list[dict[str, str]],
    legacy_merge_targets: dict[str, str],
    legacy_conversions: dict[str, tuple[str, str]],
) -> tuple[list[dict[str, object]], set[str], set[str]]:
    by_trid: dict[str, list[dict[str, str]]] = defaultdict(list)
    by_term = {clean(row.get("term_id")): row for row in rows}
    for row in rows:
        by_trid[clean(row.get("trid"))].append(row)

    actions: list[dict[str, object]] = []
    merged_source_terms: set[str] = set()
    converted_terms: set[str] = set()

    for row in sorted(rows, key=lambda item: safe_int(item.get("term_id"))):
        language = clean(row.get("language_code"))
        if language not in LEGACY_LANGS:
            continue

        term_id = clean(row.get("term_id"))
        if term_id in legacy_conversions:
            new_name, new_slug = legacy_conversions[term_id]
            actions.append(
                action_row(
                    f"category-legacy-language-{len(actions) + 1:04d}",
                    batch="legacy_language_convert",
                    action_type="convert_language",
                    execution_status="approved_for_staging",
                    review_status="approved",
                    risk="medium" if row_count(row) > 0 else "low",
                    concept_key=slugify(new_name).replace("-", " "),
                    **source_fields(row),
                    target_trid=clean(row.get("trid")),
                    target_lang="pt",
                    new_name=new_name,
                    new_slug=new_slug,
                    reason="Converter categoria legada pt-pt para pt; não há termo pt equivalente no trid.",
                    confidence="0.86",
                )
            )
            converted_terms.add(term_id)
            continue

        target: dict[str, str] | None = None
        explicit_target = legacy_merge_targets.get(term_id)
        if explicit_target:
            target = by_term.get(explicit_target)
        if target is None:
            pt_rows = [candidate for candidate in by_trid[clean(row.get("trid"))] if clean(candidate.get("language_code")) == "pt"]
            if pt_rows:
                target = sorted(pt_rows, key=lambda candidate: row_count(candidate), reverse=True)[0]
        if target is None:
            raise ValueError(f"No pt target or conversion rule for legacy term {term_id} ({row.get('name')})")

        actions.append(
            action_row(
                f"category-legacy-language-{len(actions) + 1:04d}",
                batch="legacy_language_merge",
                action_type="merge_into",
                execution_status="approved_for_staging",
                review_status="approved",
                risk="medium" if row_count(row) > 0 else "low",
                concept_key=slugify(clean(target.get("name"))).replace("-", " "),
                **source_fields(row),
                **target_fields(target),
                reason="Mesclar categoria legada pt-pt/pt-br no termo canônico pt.",
                confidence="0.86",
            )
        )
        merged_source_terms.add(term_id)

    return actions, merged_source_terms, converted_terms


def build_slug_actions(
    rows: list[dict[str, str]],
    removed_terms: set[str],
    converted_terms: set[str],
    label_fixes: dict[str, tuple[str, str, str]],
) -> list[dict[str, object]]:
    actions: list[dict[str, object]] = []
    for row in sorted(rows, key=lambda item: safe_int(item.get("term_id"))):
        term_id = clean(row.get("term_id"))
        if term_id in removed_terms or term_id in converted_terms:
            continue
        if clean(row.get("language_code")) in LEGACY_LANGS:
            continue

        label_fix = label_fixes.get(term_id)
        if label_fix:
            desired_name, desired_slug, reason = label_fix
        else:
            desired_name = clean(row.get("name"))
            desired_slug = slugify(desired_name)
            reason = "Normalizar slug para corresponder ao nome visível da categoria."

        if clean(row.get("name")) == desired_name and clean(row.get("slug")) == desired_slug:
            continue

        actions.append(
            action_row(
                f"category-slug-label-{len(actions) + 1:04d}",
                batch="rename_slug",
                action_type="rename",
                execution_status="approved_for_staging",
                review_status="approved",
                risk="medium",
                concept_key=slugify(desired_name).replace("-", " "),
                **source_fields(row),
                new_name=desired_name if clean(row.get("name")) != desired_name else "",
                new_slug=desired_slug,
                reason=reason,
                confidence="0.84",
            )
        )

    return actions


def build_review_rows(rows: list[dict[str, str]], slug_actions: list[dict[str, object]]) -> list[dict[str, object]]:
    by_term = {clean(row.get("term_id")): row for row in rows}
    review = []
    for action in slug_actions:
        row = by_term[clean(action.get("source_term_id"))]
        review.append(
            {
                "action_id": action["action_id"],
                "term_id": row["term_id"],
                "trid": row["trid"],
                "language_code": row["language_code"],
                "name_before": row["name"],
                "slug_before": row["slug"],
                "name_after": clean(action.get("new_name")) or row["name"],
                "slug_after": action["new_slug"],
                "count": str(row_count(row)),
                "parent_name": row.get("parent_name", ""),
                "reason": action["reason"],
            }
        )
    return review


def main() -> int:
    parser = argparse.ArgumentParser(description="Build category hygiene actions for legacy languages, labels, and slugs.")
    parser.add_argument("--categories-input", required=True, type=Path)
    parser.add_argument("--legacy-actions-output", required=True, type=Path)
    parser.add_argument("--slug-actions-output", required=True, type=Path)
    parser.add_argument("--slug-review-output", required=True, type=Path)
    parser.add_argument("--summary-output", required=True, type=Path)
    parser.add_argument("--legacy-merge-targets", type=Path, help="Optional CSV with source_term_id,target_term_id.")
    parser.add_argument("--legacy-conversions", type=Path, help="Optional CSV with source_term_id,new_name,new_slug.")
    parser.add_argument("--label-fixes", type=Path, help="Optional CSV with source_term_id,new_name,new_slug,reason.")
    args = parser.parse_args()

    rows = read_csv(args.categories_input)
    legacy_merge_targets = load_legacy_merge_targets(args.legacy_merge_targets)
    legacy_conversions = load_legacy_conversions(args.legacy_conversions)
    label_fixes = load_label_fixes(args.label_fixes)
    legacy_actions, removed_terms, converted_terms = build_legacy_actions(rows, legacy_merge_targets, legacy_conversions)
    slug_actions = build_slug_actions(rows, removed_terms, converted_terms, label_fixes)
    slug_review = build_review_rows(rows, slug_actions)

    write_csv(args.legacy_actions_output, legacy_actions)
    write_csv(args.slug_actions_output, slug_actions)
    write_review_csv(
        args.slug_review_output,
        ["action_id", "term_id", "trid", "language_code", "name_before", "slug_before", "name_after", "slug_after", "count", "parent_name", "reason"],
        slug_review,
    )

    summary = {
        "legacy_language_actions": len(legacy_actions),
        "legacy_merges": sum(1 for action in legacy_actions if action["action_type"] == "merge_into"),
        "legacy_conversions": sum(1 for action in legacy_actions if action["action_type"] == "convert_language"),
        "slug_label_actions": len(slug_actions),
        "label_fix_actions": sum(1 for action in slug_actions if clean(action.get("source_term_id")) in label_fixes),
        "slug_only_actions": sum(1 for action in slug_actions if clean(action.get("source_term_id")) not in label_fixes),
    }
    args.summary_output.parent.mkdir(parents=True, exist_ok=True)
    args.summary_output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
