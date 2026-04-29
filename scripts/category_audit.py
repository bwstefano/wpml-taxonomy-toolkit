#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable

TARGET_LANGS = ("pt", "en", "es")
LEGACY_LANGS = ("pt-pt",)

OVERVIEW_FIELDS = [
    "group_key",
    "trid",
    "languages",
    "missing_languages",
    "duplicate_languages",
    "term_ids",
    "names_by_language",
    "slugs_by_language",
    "parent_trids",
    "parent_names_by_language",
    "total_count",
    "status_flags",
]
GAP_FIELDS = [
    "trid",
    "group_key",
    "missing_language",
    "available_languages",
    "source_language",
    "source_term_id",
    "source_name",
    "source_slug",
    "source_count",
    "status",
]
DUPLICATE_FIELDS = [
    "trid",
    "language_code",
    "term_ids",
    "names",
    "slugs",
    "counts",
    "issue",
]
PARENT_FIELDS = [
    "issue",
    "trid",
    "term_id",
    "language_code",
    "name",
    "slug",
    "parent_term_id",
    "parent_trid",
    "parent_language_code",
    "parent_name",
    "parent_slug",
    "details",
]
SPLIT_FIELDS = [
    "concept_key",
    "issue",
    "languages",
    "trids",
    "term_ids",
    "names_by_language",
    "slugs_by_language",
    "counts_by_language",
    "confidence",
    "reason",
]
LABEL_FIELDS = [
    "issue",
    "term_id",
    "trid",
    "language_code",
    "name",
    "slug",
    "concept_key",
    "expected_name",
    "confidence",
    "reason",
]
REVIEW_FIELDS = [
    "priority",
    "issue",
    "term_id",
    "trid",
    "language_code",
    "name",
    "slug",
    "details",
]

EXPECTED_LABELS = {
    "agriculture": {"pt": "Agropecuária", "en": "Agriculture", "es": "Agricultura"},
    "audio": {"pt": "Audio", "en": "Audio", "es": "Audio"},
    "biodiversity": {"pt": "Biodiversidade", "en": "Biodiversity", "es": "Biodiversidad"},
    "bioeconomy": {"pt": "Bioeconomia", "en": "Bioeconomy", "es": "Bioeconomia"},
    "bolivia": {"pt": "Bolivia", "en": "Bolivia", "es": "Bolivia"},
    "brazil": {"pt": "Brasil", "en": "Brazil", "es": "Brasil"},
    "carbon_credit": {"pt": "Credito de carbono", "en": "Carbon credit", "es": "Credito de carbono"},
    "climate_change": {"pt": "Mudanca climatica", "en": "Climate Change", "es": "Cambio climatico"},
    "colombia": {"pt": "Colombia", "en": "Colombia", "es": "Colombia"},
    "corruption": {"pt": "Corrupcao", "en": "Corruption", "es": "Corrupcion"},
    "covid_19": {"pt": "Covid-19", "en": "Covid-19", "es": "Covid-19"},
    "culture": {"pt": "Cultura", "en": "Culture", "es": "Cultura"},
    "data_visualization": {"pt": "Visualizacao de dados", "en": "Data visualization", "es": "Visualizacion de datos"},
    "defenders": {"pt": "Defensores ambientais", "en": "Defenders", "es": "Defensores ambientales"},
    "deforestation": {"pt": "Desmatamento", "en": "Deforestation", "es": "Deforestacion"},
    "ecuador": {"pt": "Equador", "en": "Ecuador", "es": "Ecuador"},
    "education": {"pt": "Educacao", "en": "Education", "es": "Educacion"},
    "environmental_crime": {"pt": "Crime ambiental", "en": "Environmental Crime", "es": "Crimen ambiental"},
    "fire": {"pt": "Queimadas", "en": "Fire", "es": "Incendio Forestal"},
    "guyana": {"pt": "Guiana", "en": "Guyana", "es": "Guyana"},
    "health": {"pt": "Saude", "en": "Health", "es": "Salud"},
    "hydro": {"pt": "Hidreletricas", "en": "Hydroelectric Power", "es": "Energia hidroelectrica"},
    "image_gallery": {"pt": "Galeria de imagens", "en": "Image gallery", "es": "Galeria de imagenes"},
    "indigenous_lands": {"pt": "Terras indigenas", "en": "Indigenous lands", "es": "Tierras indigenas"},
    "indigenous_people": {"pt": "Indigenas", "en": "Indigenous people", "es": "Personas indigenas"},
    "interview": {"pt": "Entrevista", "en": "Interview", "es": "Entrevista"},
    "map": {"pt": "Mapas", "en": "Maps", "es": "Mapa"},
    "militia": {"pt": "Milicia", "en": "Militia", "es": "Milicia"},
    "migrate": {"pt": "Emigrar", "en": "Migrate", "es": "Emigrar"},
    "mining": {"pt": "Mineracao", "en": "Mining", "es": "Mineria"},
    "news": {"pt": "Noticias", "en": "News", "es": "Noticias"},
    "oil": {"pt": "Petroleo", "en": "Oil", "es": "Petroleo"},
    "opinion": {"pt": "Opiniao", "en": "Opinion", "es": "Opinion"},
    "peru": {"pt": "Peru", "en": "Peru", "es": "Peru"},
    "politics": {"pt": "Politica", "en": "Politics", "es": "Politica"},
    "pollution": {"pt": "Poluicao", "en": "Pollution", "es": "Contaminacion"},
    "protected_area": {"pt": "Areas protegidas", "en": "Protected Areas", "es": "Areas protegidas"},
    "regions": {"pt": "Regiao", "en": "Regions", "es": "Region"},
    "religion": {"pt": "Religiao", "en": "Religion", "es": "Religion"},
    "roads": {"pt": "Estradas", "en": "Roads", "es": "Carreteras"},
    "science": {"pt": "Ciencia", "en": "Science", "es": "Ciencia"},
    "suriname": {"pt": "Suriname", "en": "Suriname", "es": "Surinam"},
    "sustainable_products": {"pt": "Sustentabilidade", "en": "Sustainable Products", "es": "Productos sustentables"},
    "topics": {"pt": "Topicos", "en": "Topics", "es": "Temas"},
    "type": {"pt": "Tipo", "en": "Type", "es": "Tipo"},
    "uncategorized": {"pt": "Sem categoria", "en": "Uncategorized", "es": "Sin categoria"},
    "venezuela": {"pt": "Venezuela", "en": "Venezuela", "es": "Venezuela"},
    "video": {"pt": "Video", "en": "Video", "es": "Video"},
    "water": {"pt": "Agua", "en": "Water", "es": "Agua"},
    "woman": {"pt": "Mulher", "en": "Woman", "es": "Mujer"},
}

ALIAS_GROUPS = {
    "agriculture": ["agropecuaria", "agricultura", "cattle", "cattle ranching", "pecuaria bovina", "ganaderia bovina"],
    "audio": ["audio"],
    "biodiversity": ["biodiversidade", "biodiversity", "biodiversidad"],
    "bioeconomy": ["bioeconomia", "bioeconomics", "bioeconomy"],
    "bolivia": ["bolivia"],
    "brazil": ["brasil", "brazil"],
    "carbon_credit": ["carbon credit", "credito de carbono"],
    "climate_change": ["mudanca climatica", "climate change", "cambio climatico"],
    "colombia": ["colombia"],
    "corruption": ["corrupcao", "corruption", "corrupcion"],
    "covid_19": ["covid 19"],
    "culture": ["cultura", "culture"],
    "data_visualization": ["dataviz", "visualizacao de dados", "data visualization", "visualizacion de datos"],
    "defenders": ["defensores ambientais", "defenders", "defensores ambientales"],
    "deforestation": ["desmatamento", "deforestation", "deforest", "deforestacion"],
    "ecuador": ["equador", "ecuador"],
    "education": ["educacao", "education", "educacion"],
    "environmental_crime": ["crime ambiental", "environmental crime", "crimen ambiental"],
    "fire": ["queimadas", "fire", "incendio forestal"],
    "guyana": ["guiana", "guyana"],
    "health": ["saude", "health", "salud"],
    "hydro": ["hidreletricas", "hydro", "hydroelectric power", "energia hidroelectrica"],
    "image_gallery": ["galeria de imagens", "image gallery", "galeria de imagenes"],
    "indigenous_lands": ["terras indigenas", "indigenous", "indigenous lands", "tierras indigenas"],
    "indigenous_people": ["indigenas", "povos indigenas", "indigenous people", "personas indigenas"],
    "interview": ["entrevista", "interview"],
    "map": ["mapa", "mapas", "map", "maps"],
    "militia": ["milicia", "militia"],
    "migrate": ["emigrar", "migrate"],
    "mining": ["mineracao", "mining", "mineria"],
    "news": ["noticias", "news"],
    "oil": ["petroleo", "oil"],
    "opinion": ["opiniao", "opinion"],
    "peru": ["peru"],
    "politics": ["politica", "politics"],
    "pollution": ["poluicao", "pollution", "contaminacion"],
    "protected_area": ["areas protegidas", "protected area", "protected areas"],
    "regions": ["regiao", "region", "regions", "regiones"],
    "religion": ["religiao", "religion"],
    "roads": ["estradas", "roads", "carreteras"],
    "science": ["ciencia", "science"],
    "suriname": ["suriname", "surinam"],
    "sustainable_products": ["sustentabilidade", "sustainable products", "productos sustentables"],
    "topics": ["topicos", "topics", "temas"],
    "type": ["tipo", "type"],
    "uncategorized": ["sem categoria", "uncategorized", "sin categoria"],
    "venezuela": ["venezuela"],
    "video": ["video"],
    "water": ["agua", "water"],
    "woman": ["mulher", "woman", "mujer"],
}

ALIASES: dict[str, str] = {}
for concept, aliases in ALIAS_GROUPS.items():
    for alias in aliases:
        ALIASES[alias] = concept


def clean(value: object) -> str:
    return "" if value is None else str(value).strip()


def safe_int(value: object) -> int:
    try:
        return int(clean(value) or "0")
    except ValueError:
        return 0


def strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def normalize_key(value: str) -> str:
    value = strip_accents(value).lower()
    value = value.replace("&", " e ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def normalize_slug(value: str) -> str:
    return normalize_key(value).replace(" ", "-")


def strip_language_suffixes(slug: str) -> str:
    value = normalize_slug(slug)
    suffixes = (
        "-pt-en",
        "-pt-es",
        "-en",
        "-es",
        "-pt",
        "-topicos-es",
        "-topicos",
        "-topics",
        "-categoria-es",
    )
    changed = True
    while changed:
        changed = False
        for suffix in suffixes:
            if value.endswith(suffix) and len(value) > len(suffix):
                value = value[: -len(suffix)]
                changed = True
    value = re.sub(r"-[2-9]$", "", value)
    return value


def concept_key(row: dict[str, str]) -> str:
    name_key = normalize_key(row.get("name", ""))
    slug_key = normalize_key(strip_language_suffixes(row.get("slug", "")))
    for candidate in [name_key, slug_key]:
        if candidate in ALIASES:
            return ALIASES[candidate]
    return slug_key or name_key


def group_identity(row: dict[str, str]) -> str:
    trid = clean(row.get("trid"))
    if trid:
        return f"trid:{trid}"
    term_id = clean(row.get("term_id"))
    return f"term:{term_id}" if term_id else "term:unknown"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [{key: clean(value) for key, value in row.items()} for row in csv.DictReader(handle)]


def write_csv(path: Path, fieldnames: list[str], rows: Iterable[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: clean(row.get(field, "")) for field in fieldnames})


def lang_join(rows: list[dict[str, str]], field: str) -> str:
    grouped: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        language = clean(row.get("language_code")) or "unknown"
        value = clean(row.get(field))
        if value:
            grouped[language].append(value)
    return "; ".join(f"{language}:{'|'.join(values)}" for language, values in sorted(grouped.items()))


def best_source_row(rows: list[dict[str, str]]) -> dict[str, str]:
    preferred = sorted(
        rows,
        key=lambda row: (
            clean(row.get("source_language_code")) == "",
            clean(row.get("language_code")) == "pt",
            safe_int(row.get("count")),
        ),
        reverse=True,
    )
    return preferred[0] if preferred else {}


def build_overview(rows: list[dict[str, str]]) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        groups[group_identity(row)].append(row)

    overview: list[dict[str, object]] = []
    gaps: list[dict[str, object]] = []
    duplicates: list[dict[str, object]] = []

    for key, group in sorted(groups.items()):
        trid = clean(group[0].get("trid"))
        languages = sorted({clean(row.get("language_code")) for row in group if clean(row.get("language_code"))})
        target_languages = {language for language in languages if language in TARGET_LANGS}
        missing = [language for language in TARGET_LANGS if language not in target_languages]
        lang_counts = Counter(clean(row.get("language_code")) for row in group if clean(row.get("language_code")))
        duplicate_languages = sorted(language for language, count in lang_counts.items() if count > 1)
        parent_trids = sorted({clean(row.get("parent_trid")) for row in group if clean(row.get("parent_trid"))})
        flags: list[str] = []
        if not trid:
            flags.append("missing_trid")
        if missing and target_languages and trid:
            flags.append("missing_translation")
        if duplicate_languages:
            flags.append("duplicate_language_in_trid")
        if len(parent_trids) > 1:
            flags.append("parent_trid_mismatch")
        if any(clean(row.get("parent_term_id")) for row in group) and not all(clean(row.get("parent_term_id")) for row in group):
            flags.append("mixed_parent_presence")

        overview.append(
            {
                "group_key": key,
                "trid": trid,
                "languages": "|".join(languages),
                "missing_languages": "|".join(missing if target_languages else []),
                "duplicate_languages": "|".join(duplicate_languages),
                "term_ids": "|".join(clean(row.get("term_id")) for row in group if clean(row.get("term_id"))),
                "names_by_language": lang_join(group, "name"),
                "slugs_by_language": lang_join(group, "slug"),
                "parent_trids": "|".join(parent_trids),
                "parent_names_by_language": lang_join(group, "parent_name"),
                "total_count": sum(safe_int(row.get("count")) for row in group),
                "status_flags": "|".join(flags),
            }
        )

        if missing and target_languages and trid:
            source = best_source_row(group)
            for language in missing:
                gaps.append(
                    {
                        "trid": trid,
                        "group_key": key,
                        "missing_language": language,
                        "available_languages": "|".join(languages),
                        "source_language": clean(source.get("language_code")),
                        "source_term_id": clean(source.get("term_id")),
                        "source_name": clean(source.get("name")),
                        "source_slug": clean(source.get("slug")),
                        "source_count": clean(source.get("count")),
                        "status": "needs_review",
                    }
                )

        for language in duplicate_languages:
            matches = [row for row in group if clean(row.get("language_code")) == language]
            duplicates.append(
                {
                    "trid": trid,
                    "language_code": language,
                    "term_ids": "|".join(clean(row.get("term_id")) for row in matches),
                    "names": "|".join(clean(row.get("name")) for row in matches),
                    "slugs": "|".join(clean(row.get("slug")) for row in matches),
                    "counts": "|".join(clean(row.get("count")) for row in matches),
                    "issue": "duplicate_language_in_trid",
                }
            )

    return overview, gaps, duplicates


def build_parent_issues(rows: list[dict[str, str]]) -> list[dict[str, object]]:
    issues: list[dict[str, object]] = []
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    has_wpml_identity = any(clean(row.get("trid")) for row in rows)
    for row in rows:
        groups[group_identity(row)].append(row)
        language = clean(row.get("language_code"))
        parent_language = clean(row.get("parent_language_code"))
        if parent_language and language and parent_language != language:
            issues.append(parent_issue_row("parent_language_mismatch", row, f"parent language is {parent_language}"))
        if has_wpml_identity and clean(row.get("parent_term_id")) and not clean(row.get("parent_trid")):
            issues.append(parent_issue_row("parent_missing_wpml_trid", row, "parent category has no exported parent_trid"))

    for key, group in groups.items():
        parent_trids = sorted({clean(row.get("parent_trid")) for row in group if clean(row.get("parent_trid"))})
        if len(parent_trids) <= 1:
            continue
        for row in group:
            issues.append(
                parent_issue_row(
                    "translation_group_parent_trid_mismatch",
                    row,
                    f"{key} has parent trids {'|'.join(parent_trids)}",
                )
            )
    return issues


def parent_issue_row(issue: str, row: dict[str, str], details: str) -> dict[str, object]:
    return {
        "issue": issue,
        "trid": clean(row.get("trid")),
        "term_id": clean(row.get("term_id")),
        "language_code": clean(row.get("language_code")),
        "name": clean(row.get("name")),
        "slug": clean(row.get("slug")),
        "parent_term_id": clean(row.get("parent_term_id")),
        "parent_trid": clean(row.get("parent_trid")),
        "parent_language_code": clean(row.get("parent_language_code")),
        "parent_name": clean(row.get("parent_name")),
        "parent_slug": clean(row.get("parent_slug")),
        "details": details,
    }


def build_split_candidates(rows: list[dict[str, str]]) -> list[dict[str, object]]:
    by_concept: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        key = concept_key(row)
        if key:
            by_concept[key].append(row)

    candidates: list[dict[str, object]] = []
    for key, group in sorted(by_concept.items()):
        languages = sorted({clean(row.get("language_code")) for row in group if clean(row.get("language_code")) in TARGET_LANGS})
        if len(languages) < 2:
            continue
        trids = sorted({clean(row.get("trid")) for row in group if clean(row.get("trid"))})
        identities = sorted({group_identity(row) for row in group})
        non_empty_trid_count = len(trids)
        if non_empty_trid_count <= 1 and all(clean(row.get("trid")) for row in group):
            continue

        issue = "possible_split_translation_trids" if non_empty_trid_count > 1 else "public_concept_match_without_trids"
        reason = (
            "Rows share a conservative concept key but are attached to multiple WPML trids."
            if non_empty_trid_count > 1
            else "Rows share a conservative concept key, but this input does not include WPML trids."
        )
        confidence = "0.86" if key in EXPECTED_LABELS else "0.72"
        candidates.append(
            {
                "concept_key": key,
                "issue": issue,
                "languages": "|".join(languages),
                "trids": "|".join(trids) if trids else "|".join(identities),
                "term_ids": "|".join(clean(row.get("term_id")) for row in group if clean(row.get("term_id"))),
                "names_by_language": lang_join(group, "name"),
                "slugs_by_language": lang_join(group, "slug"),
                "counts_by_language": lang_join(group, "count"),
                "confidence": confidence,
                "reason": reason,
            }
        )
    return candidates


def build_label_issues(rows: list[dict[str, str]]) -> list[dict[str, object]]:
    issues: list[dict[str, object]] = []
    for row in rows:
        language = clean(row.get("language_code"))
        key = concept_key(row)
        expected = EXPECTED_LABELS.get(key, {}).get(language)
        if not expected:
            continue
        if normalize_key(row.get("name", "")) == normalize_key(expected):
            continue
        issues.append(
            {
                "issue": "label_differs_from_expected_translation",
                "term_id": clean(row.get("term_id")),
                "trid": clean(row.get("trid")),
                "language_code": language,
                "name": clean(row.get("name")),
                "slug": clean(row.get("slug")),
                "concept_key": key,
                "expected_name": expected,
                "confidence": "0.84",
                "reason": "Conservative category glossary expects a different visible label for this language.",
            }
        )
    return issues


def build_review_focus(
    gaps: list[dict[str, object]],
    duplicates: list[dict[str, object]],
    parents: list[dict[str, object]],
    splits: list[dict[str, object]],
    labels: list[dict[str, object]],
) -> list[dict[str, object]]:
    focus: list[dict[str, object]] = []
    for row in splits:
        focus.append(
            {
                "priority": "1",
                "issue": row["issue"],
                "term_id": row["term_ids"],
                "trid": row["trids"],
                "language_code": row["languages"],
                "name": row["names_by_language"],
                "slug": row["slugs_by_language"],
                "details": row["reason"],
            }
        )
    for row in labels:
        focus.append(
            {
                "priority": "2",
                "issue": row["issue"],
                "term_id": row["term_id"],
                "trid": row["trid"],
                "language_code": row["language_code"],
                "name": row["name"],
                "slug": row["slug"],
                "details": f"expected {row['expected_name']} for {row['concept_key']}",
            }
        )
    for row in gaps:
        focus.append(
            {
                "priority": "3",
                "issue": "missing_language_in_trid",
                "term_id": row["source_term_id"],
                "trid": row["trid"],
                "language_code": row["missing_language"],
                "name": row["source_name"],
                "slug": row["source_slug"],
                "details": f"available languages: {row['available_languages']}",
            }
        )
    for row in duplicates:
        focus.append(
            {
                "priority": "2",
                "issue": row["issue"],
                "term_id": row["term_ids"],
                "trid": row["trid"],
                "language_code": row["language_code"],
                "name": row["names"],
                "slug": row["slugs"],
                "details": "same trid has more than one category for this language",
            }
        )
    for row in parents:
        focus.append(
            {
                "priority": "2",
                "issue": row["issue"],
                "term_id": row["term_id"],
                "trid": row["trid"],
                "language_code": row["language_code"],
                "name": row["name"],
                "slug": row["slug"],
                "details": row["details"],
            }
        )
    return sorted(focus, key=lambda row: (safe_int(row["priority"]), clean(row["issue"]), clean(row["term_id"])))


def audit(rows: list[dict[str, str]]) -> dict[str, object]:
    overview, gaps, duplicates = build_overview(rows)
    parent_issues = build_parent_issues(rows)
    split_candidates = build_split_candidates(rows)
    label_issues = build_label_issues(rows)
    review_focus = build_review_focus(gaps, duplicates, parent_issues, split_candidates, label_issues)
    languages = Counter(clean(row.get("language_code")) or "unknown" for row in rows)

    summary = {
        "rows": len(rows),
        "languages": dict(sorted(languages.items())),
        "groups": len(overview),
        "wpml_identity_available": int(any(clean(row.get("trid")) for row in rows)),
        "groups_with_missing_translations": sum(1 for row in overview if "missing_translation" in clean(row["status_flags"]).split("|")),
        "missing_translation_rows": len(gaps),
        "duplicate_language_groups": len(duplicates),
        "parent_issue_rows": len(parent_issues),
        "split_translation_candidates": len(split_candidates),
        "label_issue_rows": len(label_issues),
        "review_focus_rows": len(review_focus),
    }
    return {
        "summary": summary,
        "overview": overview,
        "gaps": gaps,
        "duplicates": duplicates,
        "parent_issues": parent_issues,
        "split_candidates": split_candidates,
        "label_issues": label_issues,
        "review_focus": review_focus,
    }


def write_outputs(result: dict[str, object], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "category_audit_summary.json").write_text(
        json.dumps(result["summary"], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    write_csv(out_dir / "category_wpml_group_overview.csv", OVERVIEW_FIELDS, result["overview"])
    write_csv(out_dir / "category_translation_gaps.csv", GAP_FIELDS, result["gaps"])
    write_csv(out_dir / "category_duplicate_languages.csv", DUPLICATE_FIELDS, result["duplicates"])
    write_csv(out_dir / "category_parent_alignment_issues.csv", PARENT_FIELDS, result["parent_issues"])
    write_csv(out_dir / "category_split_translation_candidates.csv", SPLIT_FIELDS, result["split_candidates"])
    write_csv(out_dir / "category_label_issues.csv", LABEL_FIELDS, result["label_issues"])
    write_csv(out_dir / "category_review_focus.csv", REVIEW_FIELDS, result["review_focus"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate WordPress/WPML category translation health from a category export CSV.")
    parser.add_argument("--input", required=True, type=Path, help="Category export CSV.")
    parser.add_argument("--out-dir", required=True, type=Path, help="Directory for audit artifacts.")
    args = parser.parse_args(argv)

    rows = read_csv(args.input)
    result = audit(rows)
    write_outputs(result, args.out_dir)
    print(json.dumps(result["summary"], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
