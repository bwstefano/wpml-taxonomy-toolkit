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
except ModuleNotFoundError:
    import category_audit  # type: ignore

DECISION_FIELDS = [
    "decision_id",
    "issue",
    "decision",
    "proposed_action",
    "review_status",
    "needs_wpml_export",
    "concept_key",
    "languages",
    "missing_languages",
    "term_ids",
    "target_term_id",
    "target_language",
    "target_name",
    "target_slug",
    "new_name",
    "new_slug",
    "confidence",
    "notes",
    "evidence_names",
    "evidence_slugs",
]

ACTION_FIELDS = [
    "action_id",
    "action_type",
    "execution_status",
    "concept_key",
    "source_term_id",
    "source_lang",
    "source_name",
    "source_slug",
    "target_term_id",
    "target_lang",
    "target_name",
    "target_slug",
    "new_name",
    "new_slug",
    "reason",
    "prerequisite",
    "confidence",
]

TRANSLATIONS = {
    "cop": {"pt": ("COP", "cop"), "en": ("COP", "cop"), "es": ("COP", "cop")},
    "cop27": {"pt": ("COP27", "cop27"), "en": ("COP27", "cop27"), "es": ("COP27", "cop27")},
    "eleicoes 2022": {
        "pt": ("Eleições 2022", "eleicoes-2022"),
        "en": ("Elections 2022", "elections-2022"),
        "es": ("Elecciones 2022", "elecciones-2022"),
    },
    "indigenous_people": {
        "pt": ("Indígenas", "indigenas"),
        "en": ("Indigenous people", "indigenous-people"),
        "es": ("Personas indígenas", "personas-indigenas"),
    },
    "indigenous_lands": {
        "pt": ("Terras indígenas", "terras-indigenas"),
        "en": ("Indigenous lands", "indigenous"),
        "es": ("Tierras indígenas", "indigenous-es"),
    },
    "guyana": {
        "pt": ("Guiana", "guiana"),
        "en": ("Guyana", "guyana"),
        "es": ("Guyana", "guyana"),
    },
    "militia": {
        "pt": ("Milícia", "milicia"),
        "en": ("Militia", "militia"),
        "es": ("Milicia", "milicia"),
    },
    "politics": {"pt": ("Política", "politica"), "en": ("Politics", "politics"), "es": ("Política", "politica")},
    "povos tradicionais": {
        "pt": ("Povos tradicionais", "povos-tradicionais"),
        "en": ("Traditional peoples", "traditional-peoples"),
        "es": ("Pueblos tradicionales", "pueblos-tradicionales"),
    },
    "public policy": {
        "pt": ("Política pública", "politica-publica"),
        "en": ("Public Policy", "public-policy"),
        "es": ("Política Pública", "politica-publica"),
    },
    "religion": {"pt": ("Religião", "religiao"), "en": ("Religion", "religion"), "es": ("Religión", "religion")},
}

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


def load_term_label_decisions(path: Path | None) -> dict[str, dict[str, str]]:
    if not path:
        return {}
    decisions: dict[str, dict[str, str]] = {}
    for row in read_csv(path):
        term_id = clean(row.get("term_id")) or clean(row.get("source_term_id"))
        if term_id:
            decisions[term_id] = {
                "decision": clean(row.get("decision")),
                "new_name": clean(row.get("new_name")),
                "new_slug": clean(row.get("new_slug")),
                "target_term_id": clean(row.get("target_term_id")),
                "notes": clean(row.get("notes")) or clean(row.get("reason")),
            }
    return decisions


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean(row.get(field, "")) for field in fieldnames})


def join_lang_values(rows: list[dict[str, str]], field: str) -> str:
    values: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        language = clean(row.get("language_code")) or "unknown"
        value = clean(row.get(field))
        if value:
            values[language].append(value)
    return "; ".join(f"{language}:{'|'.join(items)}" for language, items in sorted(values.items()))


def choose_language_canonical(rows: list[dict[str, str]]) -> dict[str, str]:
    return sorted(
        rows,
        key=lambda row: (
            safe_int(row.get("count")),
            category_audit.normalize_key(row.get("name", "")) == category_audit.normalize_key(row.get("slug", "")),
            -safe_int(row.get("term_id")),
        ),
        reverse=True,
    )[0]


def choose_group_canonical(rows: list[dict[str, str]]) -> dict[str, str]:
    language_rank = {"pt": 3, "en": 2, "es": 1}
    return sorted(
        rows,
        key=lambda row: (
            language_rank.get(clean(row.get("language_code")), 0),
            safe_int(row.get("count")),
            -safe_int(row.get("term_id")),
        ),
        reverse=True,
    )[0]


def action_exists(actions: list[dict[str, object]], action_type: str, source_term_id: str, target_term_id: str = "") -> bool:
    return any(
        clean(action.get("action_type")) == action_type
        and clean(action.get("source_term_id")) == source_term_id
        and clean(action.get("target_term_id")) == target_term_id
        for action in actions
    )


def make_action(action_number: int, **values: object) -> dict[str, object]:
    row = {field: "" for field in ACTION_FIELDS}
    row.update(values)
    row["action_id"] = f"category-action-{action_number:04d}"
    return row


def make_decision(decision_number: int, **values: object) -> dict[str, object]:
    row = {field: "" for field in DECISION_FIELDS}
    row.update(values)
    row["decision_id"] = f"category-decision-{decision_number:04d}"
    return row


def build_group_decisions(rows: list[dict[str, str]]) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        key = category_audit.concept_key(row)
        if key:
            groups[key].append(row)

    decisions: list[dict[str, object]] = []
    actions: list[dict[str, object]] = []
    decision_number = 1
    action_number = 1

    for concept, group in sorted(groups.items()):
        languages = sorted({clean(row.get("language_code")) for row in group if clean(row.get("language_code")) in category_audit.TARGET_LANGS})
        if len(languages) < 2:
            continue

        by_language: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in group:
            language = clean(row.get("language_code"))
            if language in category_audit.TARGET_LANGS:
                by_language[language].append(row)

        duplicate_languages = [language for language, matches in by_language.items() if len(matches) > 1]
        canonical_by_language = {
            language: choose_language_canonical(matches)
            for language, matches in by_language.items()
        }
        group_canonical = choose_group_canonical(list(canonical_by_language.values()))
        missing_languages = [language for language in category_audit.TARGET_LANGS if language not in by_language]
        proposed_actions = ["rebind_translation"]
        if duplicate_languages:
            proposed_actions.append("merge_into")
        if missing_languages:
            proposed_actions.append("create_translation")

        decisions.append(
            make_decision(
                decision_number,
                issue="public_concept_match_without_trids",
                decision="ok_para_agrupar_com_merge" if duplicate_languages else "ok_para_agrupar",
                proposed_action="|".join(proposed_actions),
                review_status="proposed",
                needs_wpml_export="1",
                concept_key=concept,
                languages="|".join(languages),
                missing_languages="|".join(missing_languages),
                term_ids="|".join(clean(row.get("term_id")) for row in group),
                target_term_id=clean(group_canonical.get("term_id")),
                target_language=clean(group_canonical.get("language_code")),
                target_name=clean(group_canonical.get("name")),
                target_slug=clean(group_canonical.get("slug")),
                confidence="0.86" if concept in category_audit.EXPECTED_LABELS or concept in TRANSLATIONS else "0.72",
                notes="Confirmar trids no export WPML; se estiverem separados, reagrupar como traduções do mesmo conceito.",
                evidence_names=join_lang_values(group, "name"),
                evidence_slugs=join_lang_values(group, "slug"),
            )
        )
        decision_number += 1

        for language, matches in sorted(by_language.items()):
            canonical = canonical_by_language[language]
            for source in matches:
                if clean(source.get("term_id")) == clean(canonical.get("term_id")):
                    continue
                actions.append(
                    make_action(
                        action_number,
                        action_type="merge_into",
                        execution_status="blocked_pending_wpml_export",
                        concept_key=concept,
                        source_term_id=clean(source.get("term_id")),
                        source_lang=language,
                        source_name=clean(source.get("name")),
                        source_slug=clean(source.get("slug")),
                        target_term_id=clean(canonical.get("term_id")),
                        target_lang=language,
                        target_name=clean(canonical.get("name")),
                        target_slug=clean(canonical.get("slug")),
                        reason="Mesma língua aparece mais de uma vez no mesmo conceito público.",
                        prerequisite="Export WPML de categorias com trid e validação de posts antes de aplicar.",
                        confidence="0.82",
                    )
                )
                action_number += 1

        for language, canonical in sorted(canonical_by_language.items()):
            if clean(canonical.get("term_id")) == clean(group_canonical.get("term_id")):
                continue
            actions.append(
                make_action(
                    action_number,
                    action_type="rebind_translation",
                    execution_status="blocked_pending_wpml_export",
                    concept_key=concept,
                    source_term_id=clean(canonical.get("term_id")),
                    source_lang=language,
                    source_name=clean(canonical.get("name")),
                    source_slug=clean(canonical.get("slug")),
                    target_term_id=clean(group_canonical.get("term_id")),
                    target_lang=clean(group_canonical.get("language_code")),
                    target_name=clean(group_canonical.get("name")),
                    target_slug=clean(group_canonical.get("slug")),
                    reason="Categorias parecem traduções do mesmo conceito, mas precisam ser vinculadas ao mesmo trid.",
                    prerequisite="Export WPML de categorias com source_trid/target_trid reais.",
                    confidence="0.86" if concept in category_audit.EXPECTED_LABELS or concept in TRANSLATIONS else "0.72",
                )
            )
            action_number += 1

        for missing_language in missing_languages:
            translated = TRANSLATIONS.get(concept, {}).get(missing_language)
            if not translated:
                continue
            new_name, new_slug = translated
            decisions.append(
                make_decision(
                    decision_number,
                    issue="missing_public_language_match",
                    decision="criar_traducao_faltante",
                    proposed_action="create_translation",
                    review_status="proposed",
                    needs_wpml_export="1",
                    concept_key=concept,
                    languages="|".join(languages),
                    missing_languages=missing_language,
                    term_ids="|".join(clean(row.get("term_id")) for row in group),
                    target_term_id=clean(group_canonical.get("term_id")),
                    target_language=missing_language,
                    target_name=clean(group_canonical.get("name")),
                    target_slug=clean(group_canonical.get("slug")),
                    new_name=new_name,
                    new_slug=new_slug,
                    confidence="0.80",
                    notes="Criar a categoria ausente como tradução do conceito depois de confirmar o trid canônico no export WPML.",
                    evidence_names=join_lang_values(group, "name"),
                    evidence_slugs=join_lang_values(group, "slug"),
                )
            )
            decision_number += 1
            actions.append(
                make_action(
                    action_number,
                    action_type="create_translation",
                    execution_status="blocked_pending_wpml_export",
                    concept_key=concept,
                    source_term_id=clean(group_canonical.get("term_id")),
                    source_lang=clean(group_canonical.get("language_code")),
                    source_name=clean(group_canonical.get("name")),
                    source_slug=clean(group_canonical.get("slug")),
                    target_lang=missing_language,
                    new_name=new_name,
                    new_slug=new_slug,
                    reason="Idioma alvo não apareceu no agrupamento público deste conceito.",
                    prerequisite="Export WPML de categorias e confirmação de que não existe categoria equivalente fora do REST público.",
                    confidence="0.80",
                )
            )
            action_number += 1

    return decisions, actions


def build_label_decisions(
    rows: list[dict[str, str]],
    label_issues: list[dict[str, str]],
    term_label_decisions: dict[str, dict[str, str]],
    existing_actions: list[dict[str, object]],
    decision_offset: int,
    action_offset: int,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    rows_by_id = {clean(row.get("term_id")): row for row in rows}
    issue_ids = {clean(row.get("term_id")) for row in label_issues}
    issue_ids.update(term_label_decisions)

    decisions: list[dict[str, object]] = []
    actions: list[dict[str, object]] = []
    decision_number = decision_offset
    action_number = action_offset

    for term_id in sorted(issue_ids, key=lambda value: safe_int(value)):
        row = rows_by_id.get(term_id)
        if not row:
            continue
        concept = category_audit.concept_key(row)
        config = term_label_decisions.get(term_id, {})
        decision = clean(config.get("decision")) or "investigar_editorial"
        proposed_action = ""
        new_name = clean(config.get("new_name"))
        new_slug = clean(config.get("new_slug"))
        target_term_id = clean(config.get("target_term_id"))
        needs_wpml_export = "1"
        notes = clean(config.get("notes")) or "Confirmar rótulo editorial antes de alterar."

        if decision == "renomear":
            proposed_action = "rename"
        elif decision == "fundir":
            proposed_action = "merge_into"
        elif decision == "manter_label":
            proposed_action = "keep"
            needs_wpml_export = "0"

        decisions.append(
            make_decision(
                decision_number,
                issue="label_differs_from_expected_translation",
                decision=decision,
                proposed_action=proposed_action,
                review_status="proposed",
                needs_wpml_export=needs_wpml_export,
                concept_key=concept,
                languages=clean(row.get("language_code")),
                term_ids=term_id,
                target_term_id=target_term_id,
                target_language=clean(row.get("language_code")),
                target_name=clean(row.get("name")),
                target_slug=clean(row.get("slug")),
                new_name=new_name,
                new_slug=new_slug,
                confidence="0.84",
                notes=notes,
                evidence_names=f"{clean(row.get('language_code'))}:{clean(row.get('name'))}",
                evidence_slugs=f"{clean(row.get('language_code'))}:{clean(row.get('slug'))}",
            )
        )
        decision_number += 1

        if decision == "renomear" and new_name:
            actions.append(
                make_action(
                    action_number,
                    action_type="rename",
                    execution_status="blocked_pending_wpml_export",
                    concept_key=concept,
                    source_term_id=term_id,
                    source_lang=clean(row.get("language_code")),
                    source_name=clean(row.get("name")),
                    source_slug=clean(row.get("slug")),
                    new_name=new_name,
                    new_slug=new_slug,
                    reason=notes,
                    prerequisite="Export WPML de categorias para validar identidade antes de alterar termo.",
                    confidence="0.84",
                )
            )
            action_number += 1
        elif decision == "fundir" and target_term_id and not action_exists(existing_actions + actions, "merge_into", term_id, target_term_id):
            target = rows_by_id.get(target_term_id, {})
            actions.append(
                make_action(
                    action_number,
                    action_type="merge_into",
                    execution_status="blocked_pending_wpml_export",
                    concept_key=concept,
                    source_term_id=term_id,
                    source_lang=clean(row.get("language_code")),
                    source_name=clean(row.get("name")),
                    source_slug=clean(row.get("slug")),
                    target_term_id=target_term_id,
                    target_lang=clean(target.get("language_code")),
                    target_name=clean(target.get("name")),
                    target_slug=clean(target.get("slug")),
                    reason=notes,
                    prerequisite="Export WPML de categorias e validação de relações de posts antes de fundir.",
                    confidence="0.82",
                )
            )
            action_number += 1

    return decisions, actions


def build(
    rows: list[dict[str, str]],
    label_issues: list[dict[str, str]],
    term_label_decisions: dict[str, dict[str, str]],
) -> tuple[list[dict[str, object]], list[dict[str, object]], dict[str, object]]:
    group_decisions, group_actions = build_group_decisions(rows)
    label_decisions, label_actions = build_label_decisions(
        rows,
        label_issues,
        term_label_decisions,
        group_actions,
        decision_offset=len(group_decisions) + 1,
        action_offset=len(group_actions) + 1,
    )
    decisions = group_decisions + label_decisions
    actions = group_actions + label_actions
    action_counts = Counter(clean(action.get("action_type")) for action in actions)
    decision_counts = Counter(clean(decision.get("decision")) for decision in decisions)
    summary = {
        "decisions": len(decisions),
        "actions": len(actions),
        "decision_counts": dict(sorted(decision_counts.items())),
        "action_counts": dict(sorted(action_counts.items())),
        "blocked_pending_wpml_export": sum(1 for action in actions if clean(action.get("execution_status")) == "blocked_pending_wpml_export"),
    }
    return decisions, actions, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build proposed category review decisions and action manifests.")
    parser.add_argument("--categories", required=True, type=Path, help="Category export CSV, public or WPML.")
    parser.add_argument("--label-issues", required=True, type=Path, help="category_label_issues.csv from category_audit.py.")
    parser.add_argument("--decisions-output", required=True, type=Path, help="Destination category_review_decisions.csv.")
    parser.add_argument("--actions-output", required=True, type=Path, help="Destination category_proposed_actions.csv.")
    parser.add_argument("--summary-output", required=True, type=Path, help="Destination JSON summary.")
    parser.add_argument("--term-label-decisions", type=Path, help="Optional CSV with term_id,decision,new_name,new_slug,target_term_id,notes.")
    args = parser.parse_args(argv)

    rows = read_csv(args.categories)
    label_issues = read_csv(args.label_issues)
    term_label_decisions = load_term_label_decisions(args.term_label_decisions)
    decisions, actions, summary = build(rows, label_issues, term_label_decisions)
    write_csv(args.decisions_output, DECISION_FIELDS, decisions)
    write_csv(args.actions_output, ACTION_FIELDS, actions)
    args.summary_output.parent.mkdir(parents=True, exist_ok=True)
    args.summary_output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
