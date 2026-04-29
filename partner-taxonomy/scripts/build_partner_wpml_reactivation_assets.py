from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlparse


LANGUAGES = ("pt", "en", "es")
PT_BASE = "/partners"
EN_BASE = "/en/partners"
ES_BASE = "/es/aliados"

# Optional site-specific overrides.
#
# Keep this public toolkit neutral: downstream projects can copy this file or load
# their own wrapper to populate these dictionaries with known proper names,
# duplicate partner IDs, or official translations.
DUPLICATE_PARTNER_TARGET_TERM_ID = ""
DUPLICATE_PARTNER_SOURCE_TERM_ID = ""

EXCEPTION_TRANSLATIONS: dict[str, dict[str, tuple[str, str]]] = {}

EXCEPTION_REVIEW_NOTES: dict[str, str] = {}

PLAN_FIELDNAMES = [
    "source_term_id",
    "source_ttid",
    "source_trid",
    "current_language",
    "current_name",
    "current_slug",
    "current_parent",
    "target_language",
    "target_name",
    "target_slug",
    "action",
    "review_status",
    "notes",
]

MERGE_FIELDNAMES = [
    "action",
    "source_term_id",
    "source_name",
    "source_slug",
    "target_term_id",
    "target_name",
    "target_slug",
    "new_target_name",
    "new_target_slug",
    "review_status",
    "notes",
]

EXCEPTION_FIELDNAMES = [
    "source_term_id",
    "language",
    "name",
    "slug",
    "review_status",
    "notes",
]

YOAST_FIELDNAMES = ["Origin", "Target", "Type", "Format"]


def clean(value: object) -> str:
    return str(value or "").strip()


def normalize_ascii(value: str) -> str:
    text = unicodedata.normalize("NFKD", clean(value))
    return "".join(char for char in text if not unicodedata.combining(char))


def slugify(value: str) -> str:
    text = normalize_ascii(value).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def path_from_url(url_or_path: str) -> str:
    value = clean(url_or_path)
    if not value:
        return ""
    if value.startswith("http://") or value.startswith("https://"):
        path = urlparse(value).path
    else:
        path = value
    if not path.startswith("/"):
        path = "/" + path
    if not path.endswith("/"):
        path += "/"
    return path


def language_from_path(path: str) -> str:
    path = path_from_url(path)
    if path.startswith("/en/"):
        return "en"
    if path.startswith("/es/"):
        return "es"
    return "pt"


def localized_path(language: str, slug: str) -> str:
    slug = clean(slug)
    if language == "en":
        return f"{EN_BASE}/{slug}/"
    if language == "es":
        return f"{ES_BASE}/{slug}/"
    return f"{PT_BASE}/{slug}/"


def desired_translation(row: dict[str, str], language: str) -> tuple[str, str, str]:
    term_id = clean(row.get("term_id"))
    if term_id in EXCEPTION_TRANSLATIONS:
        name, slug = EXCEPTION_TRANSLATIONS[term_id][language]
        return name, slug, EXCEPTION_REVIEW_NOTES.get(term_id, "Review exception.")

    name = clean(row.get("name"))
    slug = clean(row.get("slug")) or slugify(name)
    return name, slug, "proper noun copied across languages"


def canonical_source_id(term_id: str) -> str:
    if DUPLICATE_PARTNER_SOURCE_TERM_ID and term_id == DUPLICATE_PARTNER_SOURCE_TERM_ID:
        return DUPLICATE_PARTNER_TARGET_TERM_ID
    return term_id


def build_translation_plan(rows: list[dict[str, str]]) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    plan_rows: list[dict[str, str]] = []
    exception_rows: list[dict[str, str]] = []
    merge_rows: list[dict[str, str]] = []

    rows_by_id = {clean(row.get("term_id")): row for row in rows}
    duplicate_source = rows_by_id.get(DUPLICATE_PARTNER_SOURCE_TERM_ID)
    duplicate_target = rows_by_id.get(DUPLICATE_PARTNER_TARGET_TERM_ID)
    if duplicate_source and duplicate_target:
        merge_rows.append(
            {
                "action": "merge_partner",
                "source_term_id": DUPLICATE_PARTNER_SOURCE_TERM_ID,
                "source_name": clean(duplicate_source.get("name")),
                "source_slug": clean(duplicate_source.get("slug")),
                "target_term_id": DUPLICATE_PARTNER_TARGET_TERM_ID,
                "target_name": clean(duplicate_target.get("name")),
                "target_slug": clean(duplicate_target.get("slug")),
                "new_target_name": clean(duplicate_target.get("name")),
                "new_target_slug": clean(duplicate_target.get("slug")),
                "review_status": "needs_review",
                "notes": "Review and merge a known duplicate partner before recreating WPML translations.",
            }
        )

    for row in rows:
        term_id = clean(row.get("term_id"))
        if DUPLICATE_PARTNER_SOURCE_TERM_ID and term_id == DUPLICATE_PARTNER_SOURCE_TERM_ID:
            continue

        for language in LANGUAGES:
            target_name, target_slug, note = desired_translation(row, language)
            action = "set_original" if language == "pt" else "ensure_translation"
            review_status = "needs_review" if term_id in EXCEPTION_TRANSLATIONS else "approved"

            plan_rows.append(
                {
                    "source_term_id": term_id,
                    "source_ttid": clean(row.get("term_taxonomy_id")),
                    "source_trid": clean(row.get("trid")),
                    "current_language": clean(row.get("language_code")),
                    "current_name": clean(row.get("name")),
                    "current_slug": clean(row.get("slug")),
                    "current_parent": clean(row.get("parent")),
                    "target_language": language,
                    "target_name": target_name,
                    "target_slug": target_slug,
                    "action": action,
                    "review_status": review_status,
                    "notes": note,
                }
            )

            if term_id in EXCEPTION_TRANSLATIONS:
                exception_rows.append(
                    {
                        "source_term_id": term_id,
                        "language": language,
                        "name": target_name,
                        "slug": target_slug,
                        "review_status": review_status,
                        "notes": note,
                    }
                )

    return plan_rows, merge_rows, exception_rows


def translation_slug_map(plan_rows: list[dict[str, str]]) -> dict[tuple[str, str], str]:
    return {
        (clean(row.get("source_term_id")), clean(row.get("target_language"))): clean(row.get("target_slug"))
        for row in plan_rows
    }


def add_redirect(
    redirects: dict[str, dict[str, str]],
    conflicts: list[dict[str, str]],
    origin: str,
    target: str,
    note: str,
) -> None:
    origin = path_from_url(origin)
    target = path_from_url(target)
    if not origin or not target or origin == target:
        return

    if origin in redirects and redirects[origin]["Target"] != target:
        conflicts.append(
            {
                "Origin": origin,
                "ExistingTarget": redirects[origin]["Target"],
                "NewTarget": target,
                "Note": note,
            }
        )
        return

    redirects[origin] = {
        "Origin": origin,
        "Target": target,
        "Type": "301",
        "Format": "plain",
    }


def build_redirects(
    rows: list[dict[str, str]],
    actions: list[dict[str, str]],
    plan_rows: list[dict[str, str]],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    redirects: dict[str, dict[str, str]] = {}
    conflicts: list[dict[str, str]] = []
    slug_by_term_lang = translation_slug_map(plan_rows)
    rows_by_id = {clean(row.get("term_id")): row for row in rows}

    for action in actions:
        action_type = clean(action.get("action_type"))
        if action_type not in {"merge_partner", "reslug_partner"}:
            continue

        origin = clean(action.get("source_archive_url"))
        if not origin:
            continue

        target_id = clean(action.get("target_term_id") or action.get("source_term_id"))
        target_id = canonical_source_id(target_id)
        lang = language_from_path(origin)
        target_slug = slug_by_term_lang.get((target_id, lang))
        if not target_slug and target_id in rows_by_id:
            target_slug = clean(rows_by_id[target_id].get("slug"))
        if not target_slug:
            continue
        add_redirect(
            redirects,
            conflicts,
            origin,
            localized_path(lang, target_slug),
            "previous merge/reslug source",
        )

    for row in rows:
        term_id = clean(row.get("term_id"))
        slug = clean(row.get("slug"))
        if not slug:
            continue

        target_id = canonical_source_id(term_id)
        target_slug = slug_by_term_lang.get((target_id, "pt")) or slug
        add_redirect(
            redirects,
            conflicts,
            f"/partners/{slug}/",
            localized_path("pt", target_slug),
            "current non-localized Portuguese archive",
        )

    if DUPLICATE_PARTNER_SOURCE_TERM_ID in rows_by_id and DUPLICATE_PARTNER_TARGET_TERM_ID:
        target_slug = slug_by_term_lang.get((DUPLICATE_PARTNER_TARGET_TERM_ID, "pt"))
        source_slug = clean(rows_by_id[DUPLICATE_PARTNER_SOURCE_TERM_ID].get("slug"))
        if not target_slug or not source_slug:
            return sorted(redirects.values(), key=lambda row: row["Origin"]), conflicts
        add_redirect(
            redirects,
            conflicts,
            f"/partners/{source_slug}/",
            localized_path("pt", target_slug),
            "known duplicate partner merge",
        )

    return sorted(redirects.values(), key=lambda row: row["Origin"]), conflicts


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build assets for reactivating WPML partner translations.")
    parser.add_argument("--final-export", required=True, type=Path)
    parser.add_argument("--previous-actions", required=True, type=Path)
    parser.add_argument("--translation-plan-output", required=True, type=Path)
    parser.add_argument("--merge-plan-output", required=True, type=Path)
    parser.add_argument("--exceptions-output", required=True, type=Path)
    parser.add_argument("--yoast-output", required=True, type=Path)
    parser.add_argument("--conflicts-output", required=True, type=Path)
    parser.add_argument("--summary-output", required=True, type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = read_csv(args.final_export)
    actions = read_csv(args.previous_actions)

    plan_rows, merge_rows, exception_rows = build_translation_plan(rows)
    redirects, conflicts = build_redirects(rows, actions, plan_rows)

    write_csv(args.translation_plan_output, PLAN_FIELDNAMES, plan_rows)
    write_csv(args.merge_plan_output, MERGE_FIELDNAMES, merge_rows)
    write_csv(args.exceptions_output, EXCEPTION_FIELDNAMES, exception_rows)
    write_csv(args.yoast_output, YOAST_FIELDNAMES, redirects)
    write_csv(args.conflicts_output, ["Origin", "ExistingTarget", "NewTarget", "Note"], conflicts)
    write_json(
        args.summary_output,
        {
            "input_terms": len(rows),
            "terms_after_duplicate_merge": len(rows)
            - (
                1
                if DUPLICATE_PARTNER_SOURCE_TERM_ID
                and any(clean(row.get("term_id")) == DUPLICATE_PARTNER_SOURCE_TERM_ID for row in rows)
                else 0
            ),
            "translation_plan_rows": len(plan_rows),
            "merge_plan_rows": len(merge_rows),
            "exception_rows": len(exception_rows),
            "yoast_redirect_rows": len(redirects),
            "redirect_conflicts": len(conflicts),
            "languages": list(LANGUAGES),
            "bases": {"pt": PT_BASE, "en": EN_BASE, "es": ES_BASE},
        },
    )

    print(f"Wrote {len(plan_rows)} translation plan rows to {args.translation_plan_output}")
    print(f"Wrote {len(merge_rows)} merge plan rows to {args.merge_plan_output}")
    print(f"Wrote {len(exception_rows)} exception rows to {args.exceptions_output}")
    print(f"Wrote {len(redirects)} Yoast redirects to {args.yoast_output}")
    print(f"Wrote {len(conflicts)} redirect conflicts to {args.conflicts_output}")


if __name__ == "__main__":
    main()
