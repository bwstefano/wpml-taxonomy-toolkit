#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

try:
    from scripts import category_audit
    from scripts.build_category_review_decisions import TRANSLATIONS, load_term_label_decisions
except ModuleNotFoundError:
    import category_audit  # type: ignore
    from build_category_review_decisions import TRANSLATIONS, load_term_label_decisions  # type: ignore

TARGET_LANGS = ("pt", "en", "es")
LEGACY_LANGS = ("pt-pt", "pt-br")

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

TRANSLATION_FIELDS = [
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

SUMMARY_FIELDS = [
    "actions",
    "rebind_translation",
    "merge_into",
    "rename",
    "create_translation_suggestions",
    "needs_review_actions",
    "auto_candidate_actions",
]


def clean(value: object) -> str:
    return "" if value is None else str(value).strip()


def safe_int(value: object) -> int:
    try:
        return int(clean(value) or "0")
    except ValueError:
        return 0


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [{key: clean(value) for key, value in row.items()} for row in csv.DictReader(handle)]


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean(row.get(field, "")) for field in fieldnames})


def row_count(row: dict[str, str]) -> int:
    object_ids = [value for value in clean(row.get("object_ids")).split("|") if value]
    return max(safe_int(row.get("count")), len(object_ids))


def row_identity(row: dict[str, str]) -> tuple[str, str, str]:
    return (clean(row.get("term_id")), clean(row.get("term_taxonomy_id")), clean(row.get("trid")))


def language_rank(language: str) -> int:
    return {"pt": 4, "en": 3, "es": 2, "pt-br": 1, "pt-pt": 0}.get(language, -1)


def choose_target_trid(rows: list[dict[str, str]]) -> str:
    by_trid: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        trid = clean(row.get("trid"))
        if trid:
            by_trid[trid].append(row)

    def score(item: tuple[str, list[dict[str, str]]]) -> tuple[int, int, int, int, int]:
        trid, group = item
        target_languages = {clean(row.get("language_code")) for row in group if clean(row.get("language_code")) in TARGET_LANGS}
        legacy_languages = {clean(row.get("language_code")) for row in group if clean(row.get("language_code")) in LEGACY_LANGS}
        has_pt = int("pt" in target_languages)
        total = sum(row_count(row) for row in group if clean(row.get("language_code")) in TARGET_LANGS)
        return (has_pt, len(target_languages), total, -len(legacy_languages), -safe_int(trid))

    return sorted(by_trid.items(), key=score, reverse=True)[0][0]


def choose_target_row(rows: list[dict[str, str]], preferred_language: str | None = None) -> dict[str, str]:
    candidates = rows
    if preferred_language:
        language_matches = [row for row in rows if clean(row.get("language_code")) == preferred_language]
        if language_matches:
            candidates = language_matches
    return sorted(
        candidates,
        key=lambda row: (
            language_rank(clean(row.get("language_code"))),
            row_count(row),
            -safe_int(row.get("term_id")),
        ),
        reverse=True,
    )[0]


def choose_language_canonical(rows: list[dict[str, str]]) -> dict[str, str]:
    def slug_penalty(row: dict[str, str]) -> int:
        slug = clean(row.get("slug"))
        if slug.endswith("-2") or slug.endswith("-3") or slug.endswith("-pt-en"):
            return 1
        return 0

    return sorted(
        rows,
        key=lambda row: (
            row_count(row),
            -slug_penalty(row),
            -safe_int(row.get("term_id")),
        ),
        reverse=True,
    )[0]


def action_row(action_number: int, **values: object) -> dict[str, object]:
    row = {field: "" for field in ACTION_FIELDS}
    row.update(values)
    row["action_id"] = f"category-wpml-action-{action_number:04d}"
    return row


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


def build_split_repair_actions(rows: list[dict[str, str]]) -> list[dict[str, object]]:
    by_concept: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        concept = category_audit.concept_key(row)
        if concept and clean(row.get("trid")):
            by_concept[concept].append(row)

    actions: list[dict[str, object]] = []
    action_number = 1
    seen: set[tuple[str, str, str, str]] = set()

    for concept, group in sorted(by_concept.items()):
        target_langs = {clean(row.get("language_code")) for row in group if clean(row.get("language_code")) in TARGET_LANGS}
        trids = {clean(row.get("trid")) for row in group if clean(row.get("trid"))}
        if len(target_langs) < 2 or len(trids) <= 1:
            continue

        target_trid = choose_target_trid(group)
        target_group = [row for row in group if clean(row.get("trid")) == target_trid]
        fallback_target = choose_target_row(target_group)
        target_pt = choose_target_row(target_group, "pt")
        rows_by_language: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in group:
            language = clean(row.get("language_code"))
            if language in TARGET_LANGS:
                rows_by_language[language].append(row)

        merged_sources: set[str] = set()

        for language in TARGET_LANGS:
            language_rows = rows_by_language.get(language, [])
            if len(language_rows) <= 1:
                continue
            canonical = choose_language_canonical(language_rows)
            for source in language_rows:
                if row_identity(source) == row_identity(canonical):
                    continue
                key = ("merge_into", clean(source.get("term_id")), clean(canonical.get("term_id")), clean(canonical.get("trid")))
                if key in seen:
                    continue
                seen.add(key)
                merged_sources.add(clean(source.get("term_id")))
                confidence = "0.86" if concept in category_audit.EXPECTED_LABELS or concept in TRANSLATIONS else "0.72"
                actions.append(
                    action_row(
                        action_number,
                        batch="same_language_duplicate_merge",
                        action_type="merge_into",
                        execution_status="staging_candidate",
                        review_status="needs_review",
                        risk="medium" if row_count(source) > 0 else "low",
                        concept_key=concept,
                        **source_fields(source),
                        **target_fields(canonical),
                        reason="Mesma categoria/idioma aparece em outro trid; preservar o termo de maior uso antes de reagrupar traduções.",
                        confidence=confidence,
                    )
                )
                action_number += 1

            if clean(canonical.get("trid")) != target_trid:
                key = ("rebind_translation", clean(canonical.get("term_id")), clean(fallback_target.get("term_id")), target_trid)
                if key not in seen:
                    seen.add(key)
                    confidence = "0.86" if concept in category_audit.EXPECTED_LABELS or concept in TRANSLATIONS else "0.72"
                    actions.append(
                        action_row(
                            action_number,
                            batch="split_trid_rebind",
                            action_type="rebind_translation",
                            execution_status="staging_candidate",
                            review_status="needs_review",
                            risk="medium",
                            concept_key=concept,
                            **source_fields(canonical),
                            **target_fields(fallback_target),
                            reason="Depois da fusão de duplicata no mesmo idioma, vincular o termo preservado ao trid canônico.",
                            confidence=confidence,
                        )
                    )
                    action_number += 1

        for source in sorted(group, key=lambda row: (clean(row.get("trid")), clean(row.get("language_code")), safe_int(row.get("term_id")))):
            if clean(source.get("trid")) == target_trid:
                continue
            source_lang = clean(source.get("language_code"))
            if clean(source.get("term_id")) in merged_sources:
                continue
            if source_lang not in TARGET_LANGS + LEGACY_LANGS:
                continue

            if source_lang in LEGACY_LANGS:
                target = target_pt
                action_type = "merge_into"
                batch = "legacy_language_absorb"
                reason = "Absorver categoria legada pt-pt/pt-br no termo canônico em pt do mesmo conceito."
                risk = "medium" if row_count(source) > 0 else "low"
            else:
                target = fallback_target
                action_type = "rebind_translation"
                batch = "split_trid_rebind"
                reason = "Categoria existente é tradução do mesmo conceito, mas está em trid separado."
                risk = "medium"

            key = (action_type, clean(source.get("term_id")), clean(target.get("term_id")), target_trid)
            if key in seen:
                continue
            seen.add(key)
            confidence = "0.86" if concept in category_audit.EXPECTED_LABELS or concept in TRANSLATIONS else "0.72"
            actions.append(
                action_row(
                    action_number,
                    batch=batch,
                    action_type=action_type,
                    execution_status="staging_candidate",
                    review_status="needs_review",
                    risk=risk,
                    concept_key=concept,
                    **source_fields(source),
                    **target_fields(target),
                    reason=reason,
                    confidence=confidence,
                )
            )
            action_number += 1

    return actions


def build_label_actions(
    rows: list[dict[str, str]],
    action_offset: int,
    term_label_decisions: dict[str, dict[str, str]],
) -> list[dict[str, object]]:
    rows_by_id = {clean(row.get("term_id")): row for row in rows}
    actions: list[dict[str, object]] = []
    action_number = action_offset
    for term_id, config in sorted(term_label_decisions.items(), key=lambda item: safe_int(item[0])):
        row = rows_by_id.get(term_id)
        if not row:
            continue
        decision = clean(config.get("decision"))
        if decision != "renomear":
            continue
        new_name = clean(config.get("new_name"))
        new_slug = clean(config.get("new_slug"))
        if clean(row.get("name")) == new_name and clean(row.get("slug")) == new_slug:
            continue
        concept = category_audit.concept_key(row)
        actions.append(
            action_row(
                action_number,
                batch="rename_slug",
                action_type="rename",
                execution_status="staging_candidate",
                review_status="needs_review",
                risk="low",
                concept_key=concept,
                **source_fields(row),
                new_name=new_name,
                new_slug=new_slug,
                reason=clean(config.get("notes")),
                confidence="0.84",
            )
        )
        action_number += 1
    return actions


def build_translation_suggestions(gap_rows: list[dict[str, str]]) -> list[dict[str, object]]:
    suggestions: list[dict[str, object]] = []
    for index, row in enumerate(gap_rows, start=1):
        source_name = clean(row.get("source_name"))
        source_slug = clean(row.get("source_slug"))
        missing_language = clean(row.get("missing_language"))
        concept = category_audit.concept_key({"name": source_name, "slug": source_slug})
        translated = TRANSLATIONS.get(concept, {}).get(missing_language)
        if translated:
            suggested_name, suggested_slug = translated
            status = "suggested"
            reason = "Tradução conhecida por mapa conservador de categorias."
        elif source_name.isupper() or any(char.isdigit() for char in source_name):
            suggested_name = source_name
            suggested_slug = category_audit.normalize_slug(source_name)
            status = "suggested"
            reason = "Nome próprio/sigla; manter rótulo entre idiomas."
        else:
            suggested_name = ""
            suggested_slug = ""
            status = "needs_editorial_translation"
            reason = "Precisa de tradução editorial antes de criar termo."

        suggestions.append(
            {
                "suggestion_id": f"category-translation-suggestion-{index:04d}",
                "trid": clean(row.get("trid")),
                "missing_language": missing_language,
                "source_term_id": clean(row.get("source_term_id")),
                "source_lang": clean(row.get("source_language")),
                "source_name": source_name,
                "source_slug": source_slug,
                "source_count": clean(row.get("source_count")),
                "suggested_name": suggested_name,
                "suggested_slug": suggested_slug,
                "suggestion_status": status,
                "reason": reason,
            }
        )
    return suggestions


def write_summary(path: Path, actions: list[dict[str, object]], suggestions: list[dict[str, object]]) -> None:
    action_counts = Counter(clean(action.get("action_type")) for action in actions)
    summary = {
        "actions": len(actions),
        "rebind_translation": action_counts["rebind_translation"],
        "merge_into": action_counts["merge_into"],
        "rename": action_counts["rename"],
        "create_translation_suggestions": len(suggestions),
        "needs_review_actions": sum(1 for action in actions if clean(action.get("review_status")) == "needs_review"),
        "auto_candidate_actions": sum(1 for action in actions if clean(action.get("review_status")) == "auto_candidate"),
        "translation_suggestions_by_status": dict(Counter(clean(row.get("suggestion_status")) for row in suggestions)),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a WPML-aware category repair plan from category export and audit artifacts.")
    parser.add_argument("--categories", required=True, type=Path)
    parser.add_argument("--translation-gaps", required=True, type=Path)
    parser.add_argument("--actions-output", required=True, type=Path)
    parser.add_argument("--translation-suggestions-output", required=True, type=Path)
    parser.add_argument("--summary-output", required=True, type=Path)
    parser.add_argument("--term-label-decisions", type=Path, help="Optional CSV with term_id,decision,new_name,new_slug,target_term_id,notes.")
    args = parser.parse_args(argv)

    rows = read_csv(args.categories)
    gap_rows = read_csv(args.translation_gaps)
    term_label_decisions = load_term_label_decisions(args.term_label_decisions)
    split_actions = build_split_repair_actions(rows)
    label_actions = build_label_actions(rows, len(split_actions) + 1, term_label_decisions)
    actions = split_actions + label_actions
    suggestions = build_translation_suggestions(gap_rows)

    write_csv(args.actions_output, ACTION_FIELDS, actions)
    write_csv(args.translation_suggestions_output, TRANSLATION_FIELDS, suggestions)
    write_summary(args.summary_output, actions, suggestions)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
