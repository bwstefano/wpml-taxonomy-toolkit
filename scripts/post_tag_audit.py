#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable, Sequence

try:
    from scripts import tag_cleanup_pipeline as pipeline
except ModuleNotFoundError:  # pragma: no cover - used when running this file directly.
    import tag_cleanup_pipeline as pipeline  # type: ignore


DEFAULT_MODEL = "gpt-5.4-nano"
DEFAULT_TERM_QUALITY_MODEL = "gpt-5.4-mini"
DEFAULT_API_BASE = "https://api.openai.com/v1"
DEFAULT_MODE = "remove_only"
DEFAULT_PROMPT_POLICY = "balanced"
PROMPT_POLICIES = ("balanced", "prefer-remove-generic")
DEFAULT_PROJECT_CLUSTERS = ("special-project-alpha", "investigative-series-beta", "cross-border-project-gamma")
DEFAULT_ANEXOS_CLUSTERS = ("anexos", "attachments")
TARGET_LANGS = ("pt", "en", "es")
TERM_QUALITY_LABELS = (
    "project_or_series",
    "proper_noun_or_entity",
    "specific_subject",
    "broad_beat",
    "generic_vague",
    "malformed_or_noise",
    "ambiguous",
)
TERM_KEEP_BIASES = ("protect", "keep", "neutral", "prefer_remove")
TAG_MERGE_DECISIONS = ("merge", "keep_separate", "needs_editorial_review")
TAG_MERGE_TYPES = ("singular_plural", "semantic_equivalent", "broader_narrower", "not_equivalent", "ambiguous")
TAG_MERGE_REDIRECT_FIELDS = ["old_path", "new_path", "reason", "source_term_id", "target_slug"]
ACRONYM_RENAME_DECISIONS = ("rename", "keep", "needs_editorial_review")
LANGUAGE_RENAME_DECISIONS = ("rename", "keep", "needs_editorial_review")
LANGUAGE_RENAME_DETECTED_LANGUAGES = ("pt", "en", "es", "mixed", "proper_noun_or_brand", "unknown")
TRANSLATION_GAP_DECISIONS = (
    "create_translation",
    "link_existing_translation",
    "merge_duplicate_trids",
    "rename_or_reslug_existing_then_link",
    "disambiguate_new_translation",
    "keep_incomplete",
    "needs_editorial_review",
)
TRANSLATION_GAP_RELATIONSHIPS = ("same_concept", "different_concept", "ambiguous", "none")
LANGUAGE_NAMES = {
    "pt": "Brazilian Portuguese",
    "en": "English",
    "es": "Latin American Spanish",
}
LANGUAGE_SIGNAL_WORDS = {
    "pt": {
        "agua",
        "ambiente",
        "ambiental",
        "ativismo",
        "biodiversidade",
        "ciencia",
        "clima",
        "conservacao",
        "dados",
        "desmatamento",
        "direitos",
        "eleicoes",
        "floresta",
        "florestas",
        "garimpo",
        "governo",
        "indigenas",
        "mineracao",
        "mudancas",
        "ouro",
        "petroleo",
        "povos",
        "preservacao",
        "rios",
        "saude",
        "tecnologia",
        "terras",
        "violencia",
    },
    "en": {
        "activism",
        "agriculture",
        "biodiversity",
        "climate",
        "conservation",
        "data",
        "deforestation",
        "election",
        "elections",
        "environment",
        "environmental",
        "forest",
        "forests",
        "gold",
        "government",
        "health",
        "indigenous",
        "land",
        "lands",
        "mining",
        "oil",
        "people",
        "pollution",
        "preservation",
        "rights",
        "rivers",
        "science",
        "technology",
        "violence",
        "water",
    },
    "es": {
        "activismo",
        "agua",
        "ambiente",
        "ambiental",
        "biodiversidad",
        "bosque",
        "bosques",
        "ciencia",
        "clima",
        "conservacion",
        "datos",
        "deforestacion",
        "derechos",
        "elecciones",
        "gobierno",
        "indigenas",
        "mineria",
        "oro",
        "petroleo",
        "preservacion",
        "pueblos",
        "rios",
        "salud",
        "tecnologia",
        "tierras",
        "violencia",
    },
}

POST_EXPORT_FIELDS = [
    "post_id",
    "post_language",
    "post_status",
    "post_type",
    "title",
    "summary",
    "opening_paragraphs",
    "content_hash",
    "current_tag_ids",
    "current_ttid_ids",
    "current_tag_names",
    "current_tag_slugs",
    "current_tag_count",
    "has_external_post",
    "external_meta_key",
    "external_meta_value",
    "has_anexos",
    "has_project_protected_tag",
]

CONTEXT_FIELDS = POST_EXPORT_FIELDS + [
    "current_tag_cluster_keys",
    "current_tag_cluster_total_counts",
    "current_tag_exception_types",
    "low_count_tag_ids",
    "low_count_tag_names",
    "low_count_cluster_keys",
    "low_count_tag_count",
    "project_protected_tag_ids",
    "project_protected_tag_names",
    "proper_noun_tag_ids",
    "proper_noun_tag_names",
    "has_low_count_cluster",
    "eligibility_status",
    "eligibility_reasons",
    "audit_priority",
    "cache_key",
]

SUGGESTION_FIELDS = [
    "post_id",
    "post_language",
    "mode",
    "model",
    "cache_key",
    "current_tag_ids",
    "keep_term_ids",
    "remove_term_ids",
    "confidence",
    "needs_editorial_review",
    "validation_errors",
    "rationale_by_term_json",
]

REVIEW_FIELDS = [
    "review_id",
    "post_id",
    "post_language",
    "post_status",
    "post_type",
    "term_id",
    "term_taxonomy_id",
    "term_name",
    "term_slug",
    "cluster_key",
    "cluster_total_count",
    "exception_type",
    "is_low_count",
    "is_project_protected",
    "is_proper_noun",
    "confidence",
    "needs_editorial_review",
    "rationale",
    "review_status",
    "flags",
    "cache_key",
]

POST_TAG_ACTION_FIELDS = [
    "action_id",
    "batch",
    "action_type",
    "risk",
    "post_id",
    "post_language",
    "post_status",
    "post_type",
    "source_term_id",
    "source_ttid",
    "source_trid",
    "source_lang",
    "current_name",
    "current_slug",
    "current_cluster",
    "current_cluster_total_count",
    "reason",
    "confidence",
    "review_status",
    "flags",
    "content_hash",
]

MODEL_DIVERGENCE_FIELDS = [
    "post_id",
    "post_language",
    "term_id",
    "term_name",
    "term_slug",
    "cluster_key",
    "cluster_total_count",
    "is_low_count",
    "is_project_protected",
    "is_proper_noun",
    "left_label",
    "left_decision",
    "left_confidence",
    "left_needs_editorial_review",
    "left_validation_errors",
    "left_rationale",
    "right_label",
    "right_decision",
    "right_confidence",
    "right_needs_editorial_review",
    "right_validation_errors",
    "right_rationale",
    "review_hint",
]

TERM_QUALITY_FIELDS = [
    "term_id",
    "term_taxonomy_id",
    "language_code",
    "name",
    "slug",
    "cluster_key",
    "cluster_total_count",
    "exception_type",
    "model",
    "cache_key",
    "quality_label",
    "genericity_score",
    "keep_bias",
    "needs_editorial_review",
    "rationale",
    "validation_errors",
]

TAG_MERGE_CANDIDATE_FIELDS = [
    "custom_id",
    "candidate_type",
    "source_term_id",
    "source_ttid",
    "source_trid",
    "source_lang",
    "source_name",
    "source_slug",
    "source_count",
    "source_cluster_key",
    "source_cluster_total_count",
    "source_exception_type",
    "target_term_id",
    "target_ttid",
    "target_trid",
    "target_lang",
    "target_name",
    "target_slug",
    "target_count",
    "target_cluster_key",
    "target_cluster_total_count",
    "target_exception_type",
    "lexical_score",
    "source_plural_score",
    "target_plural_score",
    "target_preference_reason",
    "cache_key",
]

TAG_MERGE_SUGGESTION_FIELDS = TAG_MERGE_CANDIDATE_FIELDS + [
    "model",
    "decision",
    "merge_type",
    "preferred_target_term_id",
    "confidence",
    "needs_editorial_review",
    "rationale",
    "review_status",
    "validation_errors",
]

ACRONYM_RENAME_CANDIDATE_FIELDS = [
    "custom_id",
    "term_id",
    "term_taxonomy_id",
    "trid",
    "language_code",
    "current_name",
    "current_slug",
    "count",
    "cluster_key",
    "cluster_total_count",
    "exception_type",
    "candidate_reason",
    "evidence_posts_json",
    "cache_key",
]

ACRONYM_RENAME_SUGGESTION_FIELDS = ACRONYM_RENAME_CANDIDATE_FIELDS + [
    "model",
    "decision",
    "suggested_name",
    "suggested_slug",
    "expanded_name",
    "acronym",
    "confidence",
    "needs_editorial_review",
    "rationale",
    "review_status",
    "validation_errors",
]

LANGUAGE_RENAME_CANDIDATE_FIELDS = [
    "custom_id",
    "term_id",
    "term_taxonomy_id",
    "trid",
    "language_code",
    "target_language_name",
    "current_name",
    "current_slug",
    "count",
    "cluster_key",
    "cluster_total_count",
    "exception_type",
    "candidate_reason",
    "mismatch_score",
    "evidence_posts_json",
    "cache_key",
]

LANGUAGE_RENAME_SUGGESTION_FIELDS = LANGUAGE_RENAME_CANDIDATE_FIELDS + [
    "model",
    "decision",
    "detected_language",
    "suggested_name",
    "suggested_slug",
    "confidence",
    "needs_editorial_review",
    "rationale",
    "review_status",
    "validation_errors",
]

TRANSLATION_GAP_CONTEXT_FIELDS = [
    "gap_id",
    "source_trid",
    "missing_lang",
    "source_languages",
    "group_languages",
    "group_total_count",
    "group_term_ids",
    "group_names",
    "group_slugs",
    "source_term_id",
    "source_ttid",
    "source_lang",
    "source_name",
    "source_slug",
    "source_count",
    "source_cluster_key",
    "priority_bucket",
    "holdback_count",
    "holdback_reasons",
    "existing_slug_matches_json",
    "candidate_terms_json",
    "evidence_posts_json",
]

TRANSLATION_GAP_CANDIDATE_FIELDS = ["custom_id", "cache_key"] + TRANSLATION_GAP_CONTEXT_FIELDS

TRANSLATION_GAP_SUGGESTION_FIELDS = TRANSLATION_GAP_CANDIDATE_FIELDS + [
    "model",
    "decision",
    "concept_relationship",
    "existing_target_term_id",
    "suggested_name",
    "suggested_slug",
    "confidence",
    "needs_editorial_review",
    "rationale",
    "review_status",
    "validation_errors",
]


def clean(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def normalize_ws(value: object) -> str:
    return re.sub(r"\s+", " ", clean(value)).strip()


def boolish(value: object) -> bool:
    return clean(value).lower() in {"1", "true", "yes", "on"}


def pipe_list(value: object) -> list[str]:
    return [item for item in clean(value).split("|") if item]


def unique_pipe(values: Iterable[object]) -> str:
    seen: set[str] = set()
    items: list[str] = []
    for value in values:
        item = clean(value)
        if not item or item in seen:
            continue
        seen.add(item)
        items.append(item)
    return "|".join(items)


def csv_dicts(path: Path) -> list[dict[str, str]]:
    return pipeline.load_csv(path)


def write_csv(path: Path, fieldnames: list[str], rows: Iterable[dict[str, object]]) -> None:
    pipeline.write_csv(path, fieldnames, rows)


def write_json(path: Path, payload: dict[str, object]) -> None:
    pipeline.write_json(path, payload)


def parse_cluster_arg(value: str | None, defaults: tuple[str, ...]) -> set[str]:
    if value is None or clean(value) == "":
        return set(defaults)
    return {pipeline.slugify(item) for item in re.split(r"[|,]", value) if clean(item)}


def load_tags_by_term(enriched_path: Path) -> dict[str, dict[str, str]]:
    tags: dict[str, dict[str, str]] = {}
    for row in csv_dicts(enriched_path):
        term_id = clean(row.get("term_id"))
        if term_id:
            tags[term_id] = row
    return tags


def tag_is_anexos(row: dict[str, str], anexos_clusters: set[str]) -> bool:
    cluster_key = pipeline.slugify(row.get("cluster_key", ""))
    normalized_name = pipeline.normalize_name_key(row.get("name", ""))
    normalized_slug = pipeline.normalize_slug_key(row.get("slug", ""))
    return cluster_key in anexos_clusters or normalized_name in anexos_clusters or normalized_slug in anexos_clusters


def tag_is_project_protected(row: dict[str, str], project_clusters: set[str]) -> bool:
    cluster_key = pipeline.slugify(row.get("cluster_key", ""))
    normalized_name = pipeline.normalize_name_key(row.get("name", "")).replace(" ", "-")
    normalized_slug = pipeline.normalize_slug_key(row.get("slug", ""))
    return cluster_key in project_clusters or normalized_name in project_clusters or normalized_slug in project_clusters


def tag_is_proper_noun(row: dict[str, str]) -> bool:
    return clean(row.get("exception_type")).lower() == "proper_noun"


def safe_int(value: object) -> int:
    return pipeline.safe_int(clean(value))


def json_list(value: object) -> list[object]:
    try:
        parsed = json.loads(clean(value) or "[]")
    except json.JSONDecodeError:
        return []
    return parsed if isinstance(parsed, list) else []


def json_dict(value: object) -> dict[str, object]:
    try:
        parsed = json.loads(clean(value) or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def choose_translation_gap_source_row(rows: list[dict[str, str]]) -> dict[str, str]:
    language_rank = {"pt": 0, "en": 1, "es": 2}
    candidates = [row for row in rows if clean(row.get("language_code")) in TARGET_LANGS] or rows
    candidates.sort(
        key=lambda row: (
            -safe_int(row.get("count")),
            language_rank.get(clean(row.get("language_code")), 99),
            safe_int(row.get("term_id")),
        )
    )
    return candidates[0] if candidates else {}


def translation_priority_bucket(group_total_count: int) -> str:
    if group_total_count >= 20:
        return "20+"
    if group_total_count >= 5:
        return "5-19"
    if group_total_count > 0:
        return "1-4"
    return "0"


def term_summary(row: dict[str, str]) -> dict[str, object]:
    return {
        "term_id": clean(row.get("term_id")),
        "term_taxonomy_id": clean(row.get("term_taxonomy_id")),
        "trid": clean(row.get("trid")),
        "language_code": clean(row.get("language_code")),
        "name": clean(row.get("name")),
        "slug": clean(row.get("slug")),
        "count": safe_int(row.get("count")),
        "cluster_key": clean(row.get("cluster_key")),
        "cluster_total_count": safe_int(row.get("cluster_total_count")),
        "exception_type": clean(row.get("exception_type")),
    }


def parse_existing_slug_matches(value: object, tags_by_term: dict[str, dict[str, str]]) -> list[dict[str, object]]:
    matches: list[dict[str, object]] = []
    pattern = re.compile(r"(pt|en|es):(\d+):([^|,\[]*)\[(\d+)\]\s+trid=([^|,]+)")
    for language, term_id, name, count, trid in pattern.findall(clean(value)):
        tag = tags_by_term.get(term_id)
        if not tag:
            continue
        matches.append(
            {
                "term_id": term_id,
                "term_taxonomy_id": clean(tag.get("term_taxonomy_id")),
                "trid": clean(tag.get("trid")) or clean(trid),
                "language_code": language,
                "name": clean(tag.get("name")) or normalize_ws(name),
                "slug": clean(tag.get("slug")),
                "count": safe_int(tag.get("count")),
                "cluster_key": clean(tag.get("cluster_key")),
                "source": "holdback_existing_slug",
            }
        )
    return matches


def load_translation_holdbacks(path: Path | None, tags_by_term: dict[str, dict[str, str]]) -> dict[tuple[str, str], list[dict[str, object]]]:
    if not path:
        return {}
    if not path.exists():
        raise FileNotFoundError(path)
    grouped: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for row in csv_dicts(path):
        source_trid = clean(row.get("source_trid"))
        target_lang = clean(row.get("target_lang"))
        if not source_trid or target_lang not in TARGET_LANGS:
            continue
        grouped[(source_trid, target_lang)].append(
            {
                "action_id": clean(row.get("action_id")),
                "holdback_reason": clean(row.get("holdback_reason")),
                "source_term_id": clean(row.get("source_term_id")),
                "source_lang": clean(row.get("source_lang")),
                "current_name": clean(row.get("current_name")),
                "new_name": clean(row.get("new_name")),
                "new_slug": clean(row.get("new_slug")),
                "confidence": clean(row.get("confidence")),
                "existing_slug_matches": parse_existing_slug_matches(row.get("existing_slug_matches"), tags_by_term),
            }
        )
    return grouped


def candidate_terms_for_gap(
    source_trid: str,
    missing_lang: str,
    group_rows: list[dict[str, str]],
    all_tags: list[dict[str, str]],
    holdbacks: list[dict[str, object]],
    max_candidates: int,
) -> list[dict[str, object]]:
    candidate_by_term: dict[str, dict[str, object]] = {}
    group_cluster_keys = {clean(row.get("cluster_key")) for row in group_rows if clean(row.get("cluster_key"))}
    group_names = {pipeline.normalize_name_key(row.get("name", "")) for row in group_rows if clean(row.get("name"))}
    group_slugs = {pipeline.normalize_slug_key(row.get("slug", "")) for row in group_rows if clean(row.get("slug"))}

    def add_candidate(row: dict[str, str] | dict[str, object], source: str) -> None:
        term_id = clean(row.get("term_id"))
        if not term_id:
            return
        if clean(row.get("trid")) == source_trid:
            return
        if clean(row.get("language_code")) != missing_lang:
            return
        item = {
            "term_id": term_id,
            "term_taxonomy_id": clean(row.get("term_taxonomy_id")),
            "trid": clean(row.get("trid")),
            "language_code": clean(row.get("language_code")),
            "name": clean(row.get("name")),
            "slug": clean(row.get("slug")),
            "count": safe_int(row.get("count")),
            "cluster_key": clean(row.get("cluster_key")),
            "source": source,
        }
        if term_id in candidate_by_term:
            existing_source = clean(candidate_by_term[term_id].get("source"))
            candidate_by_term[term_id]["source"] = unique_pipe([existing_source, source])
        else:
            candidate_by_term[term_id] = item

    for holdback in holdbacks:
        for match in holdback.get("existing_slug_matches", []):
            if isinstance(match, dict):
                add_candidate(match, "holdback_existing_slug")

    for row in all_tags:
        if clean(row.get("language_code")) != missing_lang or clean(row.get("trid")) == source_trid:
            continue
        normalized_name = pipeline.normalize_name_key(row.get("name", ""))
        normalized_slug = pipeline.normalize_slug_key(row.get("slug", ""))
        if clean(row.get("cluster_key")) in group_cluster_keys:
            add_candidate(row, "same_cluster_key")
        elif normalized_name and normalized_name in group_names:
            add_candidate(row, "same_normalized_name")
        elif normalized_slug and normalized_slug in group_slugs:
            add_candidate(row, "same_normalized_slug")

    candidates = list(candidate_by_term.values())
    candidates.sort(
        key=lambda row: (
            0 if "holdback_existing_slug" in clean(row.get("source")) else 1,
            0 if "same_cluster_key" in clean(row.get("source")) else 1,
            -safe_int(row.get("count")),
            clean(row.get("name")).lower(),
        )
    )
    return candidates[:max_candidates]


def build_cache_key(
    post: dict[str, str],
    mode: str,
    model: str,
    prompt_policy: str = DEFAULT_PROMPT_POLICY,
    term_quality_fingerprint: str = "",
) -> str:
    current_ids = "|".join(sorted(pipe_list(post.get("current_tag_ids")), key=lambda item: safe_int(item)))
    raw = "|".join(
        [
            clean(post.get("post_id")),
            clean(post.get("content_hash")),
            current_ids,
            clean(mode),
            clean(model),
            clean(prompt_policy),
            clean(term_quality_fingerprint),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_term_quality_cache_key(tag: dict[str, str], model: str) -> str:
    raw = "|".join(
        [
            "term_quality_v1",
            clean(tag.get("term_id")),
            clean(tag.get("term_taxonomy_id")),
            clean(tag.get("language_code")),
            clean(tag.get("name")),
            clean(tag.get("slug")),
            clean(tag.get("cluster_key")),
            clean(tag.get("cluster_total_count")),
            clean(tag.get("exception_type")),
            clean(model),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def merge_name_key(row: dict[str, str], remove_stopwords: bool = False) -> str:
    return pipeline.normalize_name_key(row.get("name") or row.get("slug", ""), remove_stopwords=remove_stopwords)


def singularize_token(token: str) -> str:
    token = clean(token)
    if len(token) <= 3:
        return token
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("oes") and len(token) > 4:
        return token[:-3] + "ao"
    if token.endswith("aes") and len(token) > 4:
        return token[:-3] + "ao"
    if token.endswith("s") and len(token) > 4:
        return token[:-1]
    if token.endswith("es") and len(token) > 4:
        return token[:-2]
    return token


def singularized_name_key(row: dict[str, str], remove_stopwords: bool = False) -> str:
    tokens = merge_name_key(row, remove_stopwords=remove_stopwords).split()
    return " ".join(singularize_token(token) for token in tokens)


def plural_score(row: dict[str, str]) -> int:
    score = 0
    for token in merge_name_key(row).split():
        if len(token) > 3 and (token.endswith("s") or token.endswith("oes") or token.endswith("aes")):
            score += 1
    return score


def token_jaccard(left: str, right: str) -> float:
    left_tokens = {token for token in left.split() if token}
    right_tokens = {token for token in right.split() if token}
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def token_subset_score(left: str, right: str) -> float:
    left_tokens = {token for token in left.split() if token}
    right_tokens = {token for token in right.split() if token}
    if not left_tokens or not right_tokens:
        return 0.0
    shorter = left_tokens if len(left_tokens) <= len(right_tokens) else right_tokens
    longer = right_tokens if shorter is left_tokens else left_tokens
    # A one-token substring is too noisy for this dataset: it produced bad pairs
    # such as "coronavirus..." -> "oro" and "COP 30" -> "COP".
    if len(shorter) < 2:
        return 0.0
    return 0.82 if shorter < longer else 0.0


def lexical_merge_score(source: dict[str, str], target: dict[str, str]) -> float:
    source_key = merge_name_key(source, remove_stopwords=True)
    target_key = merge_name_key(target, remove_stopwords=True)
    source_singular = singularized_name_key(source, remove_stopwords=True)
    target_singular = singularized_name_key(target, remove_stopwords=True)
    scores = [
        SequenceMatcher(None, source_key, target_key).ratio(),
        SequenceMatcher(None, source_singular, target_singular).ratio(),
        token_jaccard(source_key, target_key),
    ]
    scores.append(token_subset_score(source_singular, target_singular))
    return max(scores) if scores else 0.0


def tag_is_merge_protected(row: dict[str, str], project_clusters: set[str]) -> bool:
    return tag_is_project_protected(row, project_clusters) or tag_is_proper_noun(row)


def tag_has_semantic_merge_blocker(row: dict[str, str]) -> bool:
    exception_type = clean(row.get("exception_type")).lower()
    if exception_type:
        return True
    name = clean(row.get("name"))
    if any(ch.isdigit() for ch in name):
        return True
    tokens = [token for token in re.split(r"\s+", name) if token]
    for token in tokens:
        stripped = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿ0-9]", "", token)
        if len(stripped) >= 2 and stripped.isupper():
            return True
    return False


def semantic_merge_candidate_allowed(source: dict[str, str], target: dict[str, str], min_lexical_score: float) -> bool:
    if tag_has_semantic_merge_blocker(source) or tag_has_semantic_merge_blocker(target):
        return False
    source_key = singularized_name_key(source, remove_stopwords=True)
    target_key = singularized_name_key(target, remove_stopwords=True)
    if source_key == target_key:
        return False
    source_tokens = {token for token in source_key.split() if token}
    target_tokens = {token for token in target_key.split() if token}
    if len(source_tokens) < 2 or len(target_tokens) < 2:
        return False
    # Strict subset pairs are usually broader/narrower simplifications, not true
    # equivalence, e.g. "Terra Indigena do Xingu" -> "terra indigena".
    if source_tokens < target_tokens or target_tokens < source_tokens:
        return False
    if token_jaccard(source_key, target_key) < 0.5:
        return False
    return lexical_merge_score(source, target) >= max(min_lexical_score, 0.78)


def load_blocked_merge_term_ids(paths: Sequence[Path] | None) -> set[str]:
    blocked: set[str] = set()
    if not paths:
        return blocked
    blocking_actions = {"delete", "merge_into"}
    blocking_statuses = {"approved", "auto_approved"}
    for path in paths:
        if not path or not path.exists():
            continue
        for row in csv_dicts(path):
            if clean(row.get("review_status")).lower() not in blocking_statuses:
                continue
            if clean(row.get("action_type")).lower() not in blocking_actions:
                continue
            term_id = clean(row.get("source_term_id"))
            if term_id:
                blocked.add(term_id)
    return blocked


def build_tag_merge_cache_key(source: dict[str, str], target: dict[str, str], candidate_type: str, model: str) -> str:
    raw = "|".join(
        [
            "tag_merge_v1",
            clean(candidate_type),
            clean(source.get("term_id")),
            clean(source.get("language_code")),
            clean(source.get("name")),
            clean(source.get("slug")),
            clean(source.get("count")),
            clean(source.get("cluster_key")),
            clean(source.get("cluster_total_count")),
            clean(target.get("term_id")),
            clean(target.get("language_code")),
            clean(target.get("name")),
            clean(target.get("slug")),
            clean(target.get("count")),
            clean(target.get("cluster_key")),
            clean(target.get("cluster_total_count")),
            clean(model),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compact_tag_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", pipeline.strip_accents(clean(value)))


def acronym_case_pattern(value: str) -> str:
    compact = compact_tag_name(value)
    if not compact:
        return ""
    if compact.isupper():
        return "upper"
    if compact.islower():
        return "lower"
    if compact[:1].isupper() and compact[1:].islower():
        return "title"
    return "mixed"


def is_cop_candidate(row: dict[str, str]) -> bool:
    text = pipeline.lower_ascii(" ".join([clean(row.get("name")), clean(row.get("slug")), clean(row.get("cluster_key"))]))
    return bool(re.search(r"\bcop\s*-?\s*\d{1,2}\b|\bcop\b|conferencia[s]?\s+das?\s+partes|conference\s+of\s+the\s+parties", text))


def is_acronym_rename_candidate(row: dict[str, str]) -> tuple[bool, str]:
    name = clean(row.get("name"))
    slug = clean(row.get("slug"))
    if not name or safe_int(row.get("cluster_total_count")) <= 0:
        return False, ""
    if is_cop_candidate(row):
        return True, "cop_tag"
    compact = compact_tag_name(name)
    has_space = bool(re.search(r"\s", name))
    if has_space or not compact or compact.isdigit() or len(compact) < 2 or len(compact) > 10:
        return False, ""
    pattern = acronym_case_pattern(name)
    if pattern == "upper" and len(compact) <= 8:
        return True, "uppercase_acronym"
    if pattern in {"title", "mixed"} and 3 <= len(compact) <= 10:
        return True, "mixed_case_acronym"
    if pattern == "lower" and 4 <= len(compact) <= 8:
        return True, "lowercase_acronym_candidate"
    if re.search(r"[a-zA-Z]{2,}\d{1,2}$", compact) or re.search(r"\d{1,2}[a-zA-Z]{2,}", compact):
        return True, "alphanumeric_acronym"
    if slug and slug.lower() == compact.lower() and clean(row.get("exception_type")).lower() == "proper_noun":
        return True, "proper_noun_short_tag"
    return False, ""


def build_acronym_rename_cache_key(tag: dict[str, str], evidence_posts: list[dict[str, str]], model: str) -> str:
    evidence_fingerprint = "|".join(
        [
            ":".join(
                [
                    clean(post.get("post_id")),
                    clean(post.get("content_hash"))[:16],
                    clean(post.get("title"))[:80],
                ]
            )
            for post in evidence_posts
        ]
    )
    raw = "|".join(
        [
            "acronym_rename_v1",
            clean(tag.get("term_id")),
            clean(tag.get("term_taxonomy_id")),
            clean(tag.get("language_code")),
            clean(tag.get("name")),
            clean(tag.get("slug")),
            clean(tag.get("cluster_key")),
            clean(tag.get("cluster_total_count")),
            evidence_fingerprint,
            clean(model),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def language_target_name(language_code: object) -> str:
    return LANGUAGE_NAMES.get(clean(language_code), clean(language_code))


def language_signal_tokens(row: dict[str, str]) -> set[str]:
    text = " ".join([clean(row.get("name")), clean(row.get("slug")), clean(row.get("cluster_key"))])
    ascii_text = pipeline.lower_ascii(text.replace("-", " "))
    return {token for token in re.findall(r"[a-z0-9]+", ascii_text) if token}


def language_mismatch_signals(row: dict[str, str]) -> tuple[int, list[str]]:
    language = clean(row.get("language_code"))
    text = " ".join([clean(row.get("name")), clean(row.get("slug")), clean(row.get("cluster_key"))])
    ascii_text = pipeline.lower_ascii(text.replace("-", " "))
    tokens = language_signal_tokens(row)
    score = 0
    reasons: list[str] = []

    def add(reason: str, points: int) -> None:
        nonlocal score
        if reason not in reasons:
            reasons.append(reason)
            score += points

    target_words = LANGUAGE_SIGNAL_WORDS.get(language, set())
    english_hits = sorted((tokens & LANGUAGE_SIGNAL_WORDS["en"]) - target_words)
    portuguese_hits = sorted((tokens & LANGUAGE_SIGNAL_WORDS["pt"]) - target_words)
    spanish_hits = sorted((tokens & LANGUAGE_SIGNAL_WORDS["es"]) - target_words)

    english_suffix = re.search(r"\b[a-z]{4,}(tion|tions|ism|isms|ity|ities|ment|ments|ness|ship|ships|ing)\b", ascii_text)
    portuguese_suffix = re.search(r"\b[a-z]{3,}(cao|coes|oes|dade|dades)\b", ascii_text)
    spanish_suffix = re.search(r"\b[a-z]{3,}(cion|ciones|dad|dades)\b", ascii_text)

    if language in {"pt", "es"} and english_suffix:
        add(f"english_suffix_in_{language}", 4)
    if language == "en" and (portuguese_suffix or spanish_suffix):
        add("latin_suffix_in_en", 4)
    if language == "pt" and spanish_suffix:
        add("spanish_suffix_in_pt", 3)
    if language == "es" and portuguese_suffix:
        add("portuguese_suffix_in_es", 3)

    if language != "en" and english_hits:
        add("english_words:" + ",".join(english_hits[:5]), min(5, 1 + len(english_hits)))
    if language != "pt" and portuguese_hits:
        add("portuguese_words:" + ",".join(portuguese_hits[:5]), min(5, 1 + len(portuguese_hits)))
    if language != "es" and spanish_hits:
        add("spanish_words:" + ",".join(spanish_hits[:5]), min(5, 1 + len(spanish_hits)))

    if language == "en" and re.search(r"[ãõáéíóúâêôçñ]", text.lower()):
        add("accented_latin_chars_in_en", 3)

    return score, reasons


def is_language_rename_candidate(
    row: dict[str, str],
    project_clusters: set[str] | None = None,
    include_protected_names: bool = False,
    include_unused: bool = False,
) -> tuple[bool, str, int]:
    language = clean(row.get("language_code"))
    if language not in TARGET_LANGS:
        return False, "unsupported_language", 0
    if not clean(row.get("term_id")) or not clean(row.get("term_taxonomy_id")) or not clean(row.get("trid")):
        return False, "missing_wpml_identity", 0
    if not clean(row.get("name")) and not clean(row.get("slug")):
        return False, "missing_name_slug", 0
    if not include_unused and safe_int(row.get("count")) <= 0 and safe_int(row.get("cluster_total_count")) <= 0:
        return False, "unused", 0
    is_protected_name = tag_is_proper_noun(row) or tag_is_project_protected(row, project_clusters or set())
    if is_protected_name and not include_protected_names:
        return False, "protected_name", 0

    score, reasons = language_mismatch_signals(row)
    if not reasons:
        reasons = ["full_scan"]
    return True, "|".join(reasons), score


def build_language_rename_cache_key(tag: dict[str, str], evidence_posts: list[dict[str, str]], model: str) -> str:
    evidence_fingerprint = "|".join(
        [
            ":".join(
                [
                    clean(post.get("post_id")),
                    clean(post.get("content_hash"))[:16],
                    clean(post.get("title"))[:80],
                ]
            )
            for post in evidence_posts
        ]
    )
    raw = "|".join(
        [
            "language_rename_v1",
            clean(tag.get("term_id")),
            clean(tag.get("term_taxonomy_id")),
            clean(tag.get("trid")),
            clean(tag.get("language_code")),
            clean(tag.get("name")),
            clean(tag.get("slug")),
            clean(tag.get("cluster_key")),
            clean(tag.get("cluster_total_count")),
            clean(tag.get("exception_type")),
            evidence_fingerprint,
            clean(model),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def enrich_post_context(
    post_rows: list[dict[str, str]],
    tags_by_term: dict[str, dict[str, str]],
    project_clusters: set[str],
    anexos_clusters: set[str],
    mode: str,
    model: str,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    context_rows: list[dict[str, object]] = []
    missing_terms = 0
    for post in post_rows:
        term_ids = pipe_list(post.get("current_tag_ids"))
        tag_rows = [tags_by_term[term_id] for term_id in term_ids if term_id in tags_by_term]
        missing_terms += len([term_id for term_id in term_ids if term_id not in tags_by_term])

        low_count_rows = [row for row in tag_rows if safe_int(row.get("cluster_total_count")) < 5]
        project_rows = [row for row in tag_rows if tag_is_project_protected(row, project_clusters)]
        proper_rows = [row for row in tag_rows if tag_is_proper_noun(row)]
        has_anexos = boolish(post.get("has_anexos")) or any(tag_is_anexos(row, anexos_clusters) for row in tag_rows)

        reasons: list[str] = []
        if clean(post.get("post_status")) != "publish":
            reasons.append("non_publish")
        if boolish(post.get("has_external_post")):
            reasons.append("external_post")
        if has_anexos:
            reasons.append("has_anexos")
        if not low_count_rows:
            reasons.append("no_low_count_cluster")

        eligible = not reasons
        low_count_count = len(low_count_rows)
        current_tag_count = safe_int(post.get("current_tag_count")) or len(term_ids)
        output = {field: post.get(field, "") for field in POST_EXPORT_FIELDS}
        output.update(
            {
                "current_tag_cluster_keys": unique_pipe(row.get("cluster_key") for row in tag_rows),
                "current_tag_cluster_total_counts": unique_pipe(row.get("cluster_total_count") for row in tag_rows),
                "current_tag_exception_types": unique_pipe(row.get("exception_type") for row in tag_rows),
                "low_count_tag_ids": unique_pipe(row.get("term_id") for row in low_count_rows),
                "low_count_tag_names": unique_pipe(row.get("name") for row in low_count_rows),
                "low_count_cluster_keys": unique_pipe(row.get("cluster_key") for row in low_count_rows),
                "low_count_tag_count": str(low_count_count),
                "project_protected_tag_ids": unique_pipe(row.get("term_id") for row in project_rows),
                "project_protected_tag_names": unique_pipe(row.get("name") for row in project_rows),
                "proper_noun_tag_ids": unique_pipe(row.get("term_id") for row in proper_rows),
                "proper_noun_tag_names": unique_pipe(row.get("name") for row in proper_rows),
                "has_low_count_cluster": "1" if low_count_rows else "0",
                "has_anexos": "1" if has_anexos else "0",
                "has_project_protected_tag": "1" if project_rows or boolish(post.get("has_project_protected_tag")) else "0",
                "eligibility_status": "eligible" if eligible else "excluded",
                "eligibility_reasons": "|".join(reasons),
                "audit_priority": str((low_count_count * 100) + current_tag_count),
            }
        )
        output["cache_key"] = build_cache_key({key: clean(value) for key, value in output.items()}, mode, model)
        context_rows.append(output)

    summary = {
        "posts": len(post_rows),
        "eligible_posts": sum(1 for row in context_rows if row["eligibility_status"] == "eligible"),
        "excluded_posts": sum(1 for row in context_rows if row["eligibility_status"] != "eligible"),
        "external_posts": sum(1 for row in context_rows if boolish(row.get("has_external_post"))),
        "anexos_posts": sum(1 for row in context_rows if boolish(row.get("has_anexos"))),
        "project_protected_posts": sum(1 for row in context_rows if boolish(row.get("has_project_protected_tag"))),
        "missing_tag_terms": missing_terms,
    }
    return context_rows, summary


def command_prepare_context(args: argparse.Namespace) -> int:
    project_clusters = parse_cluster_arg(args.project_clusters, DEFAULT_PROJECT_CLUSTERS)
    anexos_clusters = parse_cluster_arg(args.anexos_clusters, DEFAULT_ANEXOS_CLUSTERS)
    tags_by_term = load_tags_by_term(args.tags_enriched)
    posts = csv_dicts(args.post_export)
    rows, summary = enrich_post_context(
        posts,
        tags_by_term,
        project_clusters=project_clusters,
        anexos_clusters=anexos_clusters,
        mode=args.mode,
        model=args.model,
    )
    write_csv(args.output, CONTEXT_FIELDS, rows)
    if args.summary:
        write_json(args.summary, summary)
    return 0


def load_cache_keys(cache_path: Path | None) -> set[str]:
    if cache_path is None or not cache_path.exists():
        return set()
    return {clean(row.get("cache_key")) for row in csv_dicts(cache_path) if clean(row.get("cache_key"))}


def load_term_quality_by_term(path: Path | None) -> dict[str, dict[str, str]]:
    if path is None or not path.exists():
        return {}
    return {clean(row.get("term_id")): row for row in csv_dicts(path) if clean(row.get("term_id"))}


def select_pilot_rows(rows: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    eligible = [row for row in rows if row.get("eligibility_status") == "eligible"]
    groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in eligible:
        groups[clean(row.get("post_language")) or "unknown"].append(row)

    for group_rows in groups.values():
        group_rows.sort(
            key=lambda row: (
                safe_int(row.get("low_count_tag_count")),
                safe_int(row.get("current_tag_count")),
                safe_int(row.get("audit_priority")),
                -safe_int(row.get("post_id")),
            ),
            reverse=True,
        )

    languages = [lang for lang in TARGET_LANGS if lang in groups] + sorted(
        lang for lang in groups if lang not in TARGET_LANGS
    )
    selected: list[dict[str, str]] = []
    while len(selected) < limit and any(groups.values()):
        progressed = False
        for language in languages:
            if len(selected) >= limit:
                break
            if not groups[language]:
                continue
            selected.append(groups[language].pop(0))
            progressed = True
        if not progressed:
            break
    return selected


def response_schema() -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            "keep_term_ids": {
                "type": "array",
                "items": {"type": "string"},
            },
            "remove_term_ids": {
                "type": "array",
                "items": {"type": "string"},
            },
            "confidence": {"type": "number"},
            "needs_editorial_review": {"type": "boolean"},
            "rationale_by_term": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "term_id": {"type": "string"},
                        "decision": {"type": "string", "enum": ["keep", "remove"]},
                        "rationale": {"type": "string"},
                    },
                    "required": ["term_id", "decision", "rationale"],
                    "additionalProperties": False,
                },
            },
        },
        "required": [
            "keep_term_ids",
            "remove_term_ids",
            "confidence",
            "needs_editorial_review",
            "rationale_by_term",
        ],
        "additionalProperties": False,
    }


def term_quality_schema() -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            "quality_label": {"type": "string", "enum": list(TERM_QUALITY_LABELS)},
            "genericity_score": {"type": "number"},
            "keep_bias": {"type": "string", "enum": list(TERM_KEEP_BIASES)},
            "needs_editorial_review": {"type": "boolean"},
            "rationale": {"type": "string"},
        },
        "required": [
            "quality_label",
            "genericity_score",
            "keep_bias",
            "needs_editorial_review",
            "rationale",
        ],
        "additionalProperties": False,
    }


def request_custom_id(row: dict[str, str], cache_key: str | None = None) -> str:
    key = clean(cache_key) or clean(row.get("cache_key"))
    return f"post-tag-audit-{clean(row.get('post_id'))}-{key}"


def cache_key_from_custom_id(custom_id: str) -> str:
    match = re.match(r"^post-tag-audit-\d+-([0-9a-f]{64})$", custom_id)
    return match.group(1) if match else ""


def term_quality_custom_id(tag: dict[str, str], cache_key: str) -> str:
    return f"term-quality-{clean(tag.get('term_id'))}-{cache_key}"


def term_id_from_term_quality_custom_id(custom_id: str) -> str:
    match = re.match(r"^term-quality-(\d+)-", custom_id)
    return match.group(1) if match else ""


def term_quality_cache_key_from_custom_id(custom_id: str) -> str:
    match = re.match(r"^term-quality-\d+-([0-9a-f]{64})$", custom_id)
    return match.group(1) if match else ""


def term_quality_fingerprint(
    row: dict[str, str],
    term_quality_by_term: dict[str, dict[str, str]],
) -> str:
    if not term_quality_by_term:
        return ""
    parts: list[str] = []
    for term_id in sorted(pipe_list(row.get("current_tag_ids")), key=lambda item: safe_int(item)):
        quality = term_quality_by_term.get(term_id)
        if not quality:
            continue
        parts.append(
            "|".join(
                [
                    term_id,
                    clean(quality.get("quality_label")),
                    clean(quality.get("genericity_score")),
                    clean(quality.get("keep_bias")),
                    clean(quality.get("validation_errors")),
                ]
            )
        )
    if not parts:
        return ""
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def request_cache_key(
    row: dict[str, str],
    model: str,
    prompt_policy: str = DEFAULT_PROMPT_POLICY,
    term_quality_by_term: dict[str, dict[str, str]] | None = None,
) -> str:
    return build_cache_key(
        row,
        DEFAULT_MODE,
        model,
        prompt_policy=prompt_policy,
        term_quality_fingerprint=term_quality_fingerprint(row, term_quality_by_term or {}),
    )


def tag_payload(
    row: dict[str, str],
    tags_by_term: dict[str, dict[str, str]],
    term_quality_by_term: dict[str, dict[str, str]] | None = None,
) -> list[dict[str, object]]:
    protected_ids = set(pipe_list(row.get("project_protected_tag_ids")))
    proper_ids = set(pipe_list(row.get("proper_noun_tag_ids")))
    low_count_ids = set(pipe_list(row.get("low_count_tag_ids")))
    payload: list[dict[str, object]] = []
    for term_id in pipe_list(row.get("current_tag_ids")):
        tag = tags_by_term.get(term_id, {})
        item: dict[str, object] = {
            "term_id": term_id,
            "term_taxonomy_id": clean(tag.get("term_taxonomy_id")),
            "name": clean(tag.get("name")),
            "slug": clean(tag.get("slug")),
            "cluster_key": clean(tag.get("cluster_key")),
            "cluster_total_count": safe_int(tag.get("cluster_total_count")),
            "is_low_count": term_id in low_count_ids,
            "is_project_protected": term_id in protected_ids,
            "is_proper_noun": term_id in proper_ids,
        }
        quality = (term_quality_by_term or {}).get(term_id)
        if quality:
            item["quality_prior"] = {
                "label": clean(quality.get("quality_label")),
                "genericity_score": clean(quality.get("genericity_score")),
                "keep_bias": clean(quality.get("keep_bias")),
                "needs_editorial_review": boolish(quality.get("needs_editorial_review")),
                "rationale": normalize_ws(quality.get("rationale"))[:280],
            }
        payload.append(item)
    return payload


def post_tag_developer_prompt(prompt_policy: str) -> str:
    developer = (
        "You audit WordPress post tags for a multilingual public-interest news site. "
        "This is a remove-only pilot: do not add tags and do not invent tags. "
        "Every current term_id must be classified as keep or remove. "
        "Keep project-protected tags. Keep proper nouns unless the text clearly proves they are irrelevant. "
        "Remove only tags that are clearly off-topic, redundant noise, malformed editorial labels, or too marginal for the post. "
        "Prefer caution when the evidence is weak."
    )
    if prompt_policy == "prefer-remove-generic":
        developer += (
            " The editorial goal is to simplify an overgrown tag taxonomy. "
            "Treat broad, vague, umbrella, or low-information tags as removal candidates when they add little retrieval value for this specific post. "
            "Examples of weak tags include generic formats, tools, institutions, places, or themes that merely repeat background context, apply to many site posts, or are already covered by a more specific current tag. "
            "Keep a broad tag only when it is one of the post's central subject axes and would make a useful archive page for readers. "
            "If a quality_prior is provided for a tag, use it as an advisory prior, not as a substitute for reading the post context. "
            "A quality_prior with keep_bias=prefer_remove should make you more willing to remove the tag, but project-protected tags still override all other considerations."
        )
    return developer


def build_request_body(
    row: dict[str, str],
    tags_by_term: dict[str, dict[str, str]],
    model: str,
    prompt_policy: str = DEFAULT_PROMPT_POLICY,
    term_quality_by_term: dict[str, dict[str, str]] | None = None,
) -> dict[str, object]:
    developer = post_tag_developer_prompt(prompt_policy)
    user_payload = {
        "mode": DEFAULT_MODE,
        "post": {
            "post_id": clean(row.get("post_id")),
            "language": clean(row.get("post_language")),
            "title": clean(row.get("title")),
            "summary": clean(row.get("summary")),
            "opening_paragraphs": clean(row.get("opening_paragraphs")),
        },
        "current_tags": tag_payload(row, tags_by_term, term_quality_by_term),
        "rules": {
            "allowed_term_ids": pipe_list(row.get("current_tag_ids")),
            "forbidden_to_remove_term_ids": pipe_list(row.get("project_protected_tag_ids")),
            "target_tag_count_after_future_full_audit": "3-5",
            "current_pilot_may_leave_more_than_5_tags": True,
            "prompt_policy": prompt_policy,
        },
    }
    return {
        "model": model,
        "input": [
            {"role": "developer", "content": developer},
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(user_payload, ensure_ascii=False, sort_keys=True),
                    }
                ],
            },
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "post_tag_remove_only",
                "strict": True,
                "schema": response_schema(),
            }
        },
        "max_output_tokens": 1200,
    }


def command_build_requests(args: argparse.Namespace) -> int:
    context_rows = csv_dicts(args.context)
    tags_by_term = load_tags_by_term(args.tags_enriched)
    term_quality_by_term = load_term_quality_by_term(args.term_quality_priors)
    cache_keys = load_cache_keys(args.cache)
    selected = select_pilot_rows(context_rows, args.limit)
    rows_with_cache_keys = [
        (row, request_cache_key(row, args.model, args.prompt_policy, term_quality_by_term)) for row in selected
    ]
    pending = [(row, cache_key) for row, cache_key in rows_with_cache_keys if cache_key not in cache_keys]

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for row, cache_key in pending:
            request = {
                "custom_id": request_custom_id(row, cache_key),
                "method": "POST",
                "url": "/v1/responses",
                "body": build_request_body(
                    row,
                    tags_by_term,
                    args.model,
                    prompt_policy=args.prompt_policy,
                    term_quality_by_term=term_quality_by_term,
                ),
            }
            handle.write(json.dumps(request, ensure_ascii=False, sort_keys=True) + "\n")

    summary = {
        "eligible_posts": sum(1 for row in context_rows if row.get("eligibility_status") == "eligible"),
        "pilot_limit": args.limit,
        "selected_posts": len(selected),
        "cache_hits": len(selected) - len(pending),
        "pending_requests": len(pending),
        "model": args.model,
        "mode": DEFAULT_MODE,
        "prompt_policy": args.prompt_policy,
        "term_quality_priors": str(args.term_quality_priors or ""),
        "current_tags_with_quality_prior": sum(
            1
            for row in selected
            for term_id in pipe_list(row.get("current_tag_ids"))
            if term_id in term_quality_by_term
        ),
        "languages": dict(Counter(clean(row.get("post_language")) or "unknown" for row in selected)),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def term_quality_request_body(tag: dict[str, str], model: str) -> dict[str, object]:
    developer = (
        "You classify the intrinsic editorial usefulness of a WordPress tag for a multilingual public-interest news site. "
        "Do not judge whether the tag is relevant to a specific post; judge the tag itself as a taxonomy item. "
        "The goal is to find low-information, vague, overly broad, malformed, or editorial-noise tags that should usually be removed from posts unless context strongly justifies them. "
        "Project, series, investigation, campaign, product, organization, person, or place names should not be treated as generic just because they are rare. "
        "Use project_or_series for likely newsroom projects or editorial series; use proper_noun_or_entity for named entities that are not clearly projects; use broad_beat for broad but meaningful beats; use generic_vague for weak umbrella terms; use malformed_or_noise for broken labels or workflow artifacts."
    )
    user_payload = {
        "tag": {
            "term_id": clean(tag.get("term_id")),
            "term_taxonomy_id": clean(tag.get("term_taxonomy_id")),
            "language_code": clean(tag.get("language_code")),
            "name": clean(tag.get("name")),
            "slug": clean(tag.get("slug")),
            "cluster_key": clean(tag.get("cluster_key")),
            "cluster_total_count": safe_int(tag.get("cluster_total_count")),
            "count": safe_int(tag.get("count")),
            "exception_type": clean(tag.get("exception_type")),
        },
        "labels": {
            "quality_label": list(TERM_QUALITY_LABELS),
            "keep_bias": list(TERM_KEEP_BIASES),
        },
        "scoring": {
            "genericity_score": "0 means specific/protected; 1 means highly generic/vague/noisy",
            "keep_bias": "protect for project/series tags; prefer_remove for weak generic/noise tags; keep for useful specific tags; neutral for ambiguous cases",
        },
    }
    return {
        "model": model,
        "input": [
            {"role": "developer", "content": developer},
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(user_payload, ensure_ascii=False, sort_keys=True),
                    }
                ],
            },
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "term_quality_prior",
                "strict": True,
                "schema": term_quality_schema(),
            }
        },
        "max_output_tokens": 500,
    }


def tag_merge_schema() -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            "decision": {"type": "string", "enum": list(TAG_MERGE_DECISIONS)},
            "merge_type": {"type": "string", "enum": list(TAG_MERGE_TYPES)},
            "preferred_target_term_id": {"type": "string"},
            "confidence": {"type": "number"},
            "needs_editorial_review": {"type": "boolean"},
            "rationale": {"type": "string"},
        },
        "required": [
            "decision",
            "merge_type",
            "preferred_target_term_id",
            "confidence",
            "needs_editorial_review",
            "rationale",
        ],
        "additionalProperties": False,
    }


def tag_merge_request_body(candidate: dict[str, str], model: str) -> dict[str, object]:
    developer = (
        "You validate whether one existing WordPress tag should be merged into another existing tag for a multilingual public-interest news site. "
        "Only compare the provided source tag and target tag, and never invent a new tag. "
        "Recommend merge only when both tags would serve the same reader-facing archive intent. "
        "For singular/plural candidates, merge only if the difference is essentially grammatical number, casing, accents, or punctuation; prefer the plural target. "
        "For semantic candidates, merge only when they are close synonyms or editorially equivalent in this language; prefer the target because it has more posts assigned. "
        "Do not merge if one tag is a project, series, investigation title, organization, person, or other protected proper noun. "
        "Do not merge merely related broader/narrower topics unless the source is a weak low-usage synonym and the target is the better archive label. "
        "If unsure, choose needs_editorial_review or keep_separate."
    )
    user_payload = {
        "candidate_type": clean(candidate.get("candidate_type")),
        "source_tag": {
            "term_id": clean(candidate.get("source_term_id")),
            "language": clean(candidate.get("source_lang")),
            "name": clean(candidate.get("source_name")),
            "slug": clean(candidate.get("source_slug")),
            "count": safe_int(candidate.get("source_count")),
            "cluster_key": clean(candidate.get("source_cluster_key")),
            "cluster_total_count": safe_int(candidate.get("source_cluster_total_count")),
            "exception_type": clean(candidate.get("source_exception_type")),
        },
        "target_tag": {
            "term_id": clean(candidate.get("target_term_id")),
            "language": clean(candidate.get("target_lang")),
            "name": clean(candidate.get("target_name")),
            "slug": clean(candidate.get("target_slug")),
            "count": safe_int(candidate.get("target_count")),
            "cluster_key": clean(candidate.get("target_cluster_key")),
            "cluster_total_count": safe_int(candidate.get("target_cluster_total_count")),
            "exception_type": clean(candidate.get("target_exception_type")),
        },
        "signals": {
            "lexical_score": clean(candidate.get("lexical_score")),
            "source_plural_score": clean(candidate.get("source_plural_score")),
            "target_plural_score": clean(candidate.get("target_plural_score")),
            "target_preference_reason": clean(candidate.get("target_preference_reason")),
        },
        "rules": {
            "allowed_preferred_target_term_ids": ["", clean(candidate.get("target_term_id"))],
            "prefer_more_used_target": True,
            "prefer_plural_target_for_singular_plural": True,
        },
    }
    return {
        "model": model,
        "input": [
            {"role": "developer", "content": developer},
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(user_payload, ensure_ascii=False, sort_keys=True),
                    }
                ],
            },
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "tag_merge_validation",
                "strict": True,
                "schema": tag_merge_schema(),
            }
        },
        "max_output_tokens": 700,
    }


def acronym_rename_schema() -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            "decision": {"type": "string", "enum": list(ACRONYM_RENAME_DECISIONS)},
            "suggested_name": {"type": "string"},
            "expanded_name": {"type": "string"},
            "acronym": {"type": "string"},
            "confidence": {"type": "number"},
            "needs_editorial_review": {"type": "boolean"},
            "rationale": {"type": "string"},
        },
        "required": [
            "decision",
            "suggested_name",
            "expanded_name",
            "acronym",
            "confidence",
            "needs_editorial_review",
            "rationale",
        ],
        "additionalProperties": False,
    }


def acronym_rename_request_body(candidate: dict[str, str], model: str) -> dict[str, object]:
    developer = (
        "You review short WordPress tag names for a multilingual public-interest news site. "
        "The goal is to make acronym tags editorially clear by renaming them to 'Full name (ACRONYM)' when the full name can be inferred from the supplied post context. "
        "Use the language of the tag and post context. Do not translate names across languages unless the context itself supports that form. "
        "For lowercase or title-case acronyms, preserve the official capitalization inside parentheses, for example 'Fundação Nacional dos Povos Indígenas (Funai)' or a lowercase acronym if that is clearly the official form. "
        "For COP tags, identify the specific Conference of the Parties when possible: climate, biodiversity, desertification, or another convention, and keep the COP number in the name when present. "
        "Recommend rename only when the expansion is strongly supported by the evidence. If the context is weak, ambiguous, or the current tag is already clear enough, choose keep or needs_editorial_review. "
        "Never invent an expansion from general knowledge when the evidence does not support it."
    )
    try:
        evidence = json.loads(candidate.get("evidence_posts_json", "[]"))
    except json.JSONDecodeError:
        evidence = []
    user_payload = {
        "tag": {
            "term_id": clean(candidate.get("term_id")),
            "language_code": clean(candidate.get("language_code")),
            "current_name": clean(candidate.get("current_name")),
            "current_slug": clean(candidate.get("current_slug")),
            "count": safe_int(candidate.get("count")),
            "cluster_key": clean(candidate.get("cluster_key")),
            "cluster_total_count": safe_int(candidate.get("cluster_total_count")),
            "candidate_reason": clean(candidate.get("candidate_reason")),
        },
        "evidence_posts": evidence,
        "rules": {
            "target_format": "Full name (ACRONYM)",
            "no_new_tag": True,
            "rename_existing_tag_only": True,
            "cop_tags_need_convention_type_when_evidence_supports_it": True,
        },
    }
    return {
        "model": model,
        "input": [
            {"role": "developer", "content": developer},
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(user_payload, ensure_ascii=False, sort_keys=True),
                    }
                ],
            },
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "acronym_rename_suggestion",
                "strict": True,
                "schema": acronym_rename_schema(),
            }
        },
        "max_output_tokens": 800,
    }


def language_rename_schema() -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            "decision": {"type": "string", "enum": list(LANGUAGE_RENAME_DECISIONS)},
            "detected_language": {"type": "string", "enum": list(LANGUAGE_RENAME_DETECTED_LANGUAGES)},
            "suggested_name": {"type": "string"},
            "suggested_slug": {"type": "string"},
            "confidence": {"type": "number"},
            "needs_editorial_review": {"type": "boolean"},
            "rationale": {"type": "string"},
        },
        "required": [
            "decision",
            "detected_language",
            "suggested_name",
            "suggested_slug",
            "confidence",
            "needs_editorial_review",
            "rationale",
        ],
        "additionalProperties": False,
    }


def language_rename_request_body(candidate: dict[str, str], model: str) -> dict[str, object]:
    developer = (
        "You audit WPML WordPress tag names and slugs for a multilingual public-interest news site. "
        "Each tag is already assigned to a target WPML language; do not change the tag's language or translation group. "
        "Identify cases where the current tag name or slug is written in a different language than the target language. "
        "If there is a clear mismatch, suggest a concise natural tag name and slug in the target language while preserving the exact same concept. "
        "For Portuguese, use Brazilian Portuguese. For Spanish, use Latin American Spanish. "
        "Keep project names, investigation titles, brands, organizations, people, places, acronyms, Indigenous people names, and other proper nouns even when they are foreign-language strings. "
        "Do not replace a tag with a broader, narrower, or merely related topic. Do not invent a new subject from weak evidence. "
        "If the current tag is already in the target language, is a protected name, or the evidence is uncertain, choose keep or needs_editorial_review."
    )
    try:
        evidence = json.loads(candidate.get("evidence_posts_json", "[]"))
    except json.JSONDecodeError:
        evidence = []
    target_language = clean(candidate.get("language_code"))
    user_payload = {
        "tag": {
            "term_id": clean(candidate.get("term_id")),
            "term_taxonomy_id": clean(candidate.get("term_taxonomy_id")),
            "trid": clean(candidate.get("trid")),
            "target_language_code": target_language,
            "target_language_name": language_target_name(target_language),
            "current_name": clean(candidate.get("current_name")),
            "current_slug": clean(candidate.get("current_slug")),
            "count": safe_int(candidate.get("count")),
            "cluster_key": clean(candidate.get("cluster_key")),
            "cluster_total_count": safe_int(candidate.get("cluster_total_count")),
            "exception_type": clean(candidate.get("exception_type")),
            "candidate_reason": clean(candidate.get("candidate_reason")),
        },
        "evidence_posts": evidence,
        "rules": {
            "rename_existing_tag_only": True,
            "do_not_create_or_merge_tags": True,
            "suggested_name_must_keep_same_concept": True,
            "suggested_slug_should_match_suggested_name": True,
            "keep_proper_nouns_and_project_names": True,
            "example": {
                "target_language_code": "pt",
                "current_name": "activism",
                "expected_suggested_name": "ativismo",
                "expected_suggested_slug": "ativismo",
            },
        },
    }
    return {
        "model": model,
        "input": [
            {"role": "developer", "content": developer},
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(user_payload, ensure_ascii=False, sort_keys=True),
                    }
                ],
            },
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "language_mismatch_rename",
                "strict": True,
                "schema": language_rename_schema(),
            }
        },
        "max_output_tokens": 700,
    }


def translation_gap_schema() -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            "decision": {"type": "string", "enum": list(TRANSLATION_GAP_DECISIONS)},
            "concept_relationship": {"type": "string", "enum": list(TRANSLATION_GAP_RELATIONSHIPS)},
            "existing_target_term_id": {"type": "string"},
            "suggested_name": {"type": "string"},
            "suggested_slug": {"type": "string"},
            "confidence": {"type": "number"},
            "needs_editorial_review": {"type": "boolean"},
            "rationale": {"type": "string"},
        },
        "required": [
            "decision",
            "concept_relationship",
            "existing_target_term_id",
            "suggested_name",
            "suggested_slug",
            "confidence",
            "needs_editorial_review",
            "rationale",
        ],
        "additionalProperties": False,
    }


def translation_gap_request_body(
    candidate: dict[str, str],
    model: str,
    completion_policy: str = "conservative",
) -> dict[str, object]:
    complete_tail = completion_policy == "complete-tail"
    developer = (
        "You resolve incomplete WPML translation groups for WordPress tags on a multilingual public-interest news site. "
        "The unit is an existing WPML trid and one missing target language. "
        "Your job is not to tag posts; it is to decide the safest way to make the tag concept available in the missing language. "
        "Use the existing group terms, candidate target-language terms, previous holdback signals, and post evidence. "
        "Choose create_translation only when no existing target-language tag appears to represent the same concept. "
        "Choose link_existing_translation when one candidate target-language tag is clearly the same concept and should be attached to this trid. "
        "Choose rename_or_reslug_existing_then_link when the candidate is the same concept but should be renamed or reslugged before linking. "
        "Choose disambiguate_new_translation when there is a slug collision but the concepts differ and a new, more specific translated label is needed. "
        "Choose merge_duplicate_trids only when multiple existing WPML groups appear to represent the same concept and a broader editorial merge is needed. "
        "Choose keep_incomplete for rare or low-value tags that should not be completed yet. "
        "Choose needs_editorial_review when evidence is insufficient or the concept is a project, proper noun, acronym, place, people name, or ambiguous entity. "
        "Never invent a broader, narrower, or merely related topic. Preserve proper nouns and project names when appropriate."
    )
    if complete_tail:
        developer += (
            " This run is an aggressive low-usage tail completion pass: do not choose keep_incomplete merely because the tag is rare, low-value, "
            "or attached to only a few posts. Prefer create_translation whenever a faithful same-concept target-language label can be produced and no existing "
            "target-language term should be linked. Prefer link_existing_translation when exactly one existing candidate is clearly the same concept. "
            "Use needs_editorial_review only for true conceptual ambiguity, uncertain proper-noun treatment, possible project/title branding issues, "
            "or when the evidence supports multiple plausible concepts. Preserve names unchanged across languages when that is the normal editorial treatment "
            "for people, places, peoples, acronyms, organizations, datasets, and branded projects; use a standard translated/exonym form only when it is clearly natural "
            "in the target language. For generic topics, translate directly and concisely."
        )
    user_payload = {
        "gap": {
            "gap_id": clean(candidate.get("gap_id")),
            "source_trid": clean(candidate.get("source_trid")),
            "missing_language_code": clean(candidate.get("missing_lang")),
            "missing_language_name": language_target_name(candidate.get("missing_lang")),
            "group_languages": pipe_list(candidate.get("group_languages")),
            "group_total_count": safe_int(candidate.get("group_total_count")),
            "group_term_ids": pipe_list(candidate.get("group_term_ids")),
            "group_names": pipe_list(candidate.get("group_names")),
            "group_slugs": pipe_list(candidate.get("group_slugs")),
            "priority_bucket": clean(candidate.get("priority_bucket")),
            "holdback_reasons": pipe_list(candidate.get("holdback_reasons")),
        },
        "source_pivot": {
            "term_id": clean(candidate.get("source_term_id")),
            "term_taxonomy_id": clean(candidate.get("source_ttid")),
            "language_code": clean(candidate.get("source_lang")),
            "name": clean(candidate.get("source_name")),
            "slug": clean(candidate.get("source_slug")),
            "count": safe_int(candidate.get("source_count")),
            "cluster_key": clean(candidate.get("source_cluster_key")),
        },
        "candidate_target_terms": json_list(candidate.get("candidate_terms_json")),
        "existing_slug_matches": json_list(candidate.get("existing_slug_matches_json")),
        "evidence_posts": json_list(candidate.get("evidence_posts_json")),
        "rules": {
            "allowed_existing_target_term_ids": [
                clean(item.get("term_id"))
                for item in json_list(candidate.get("candidate_terms_json"))
                if isinstance(item, dict) and clean(item.get("term_id"))
            ],
            "target_language_code": clean(candidate.get("missing_lang")),
            "completion_policy": completion_policy,
            "do_not_tag_posts": True,
            "do_not_change_post_relationships": True,
            "same_concept_required_for_linking": True,
            "keep_low_value_rare_tags_incomplete_when_uncertain": not complete_tail,
            "low_usage_is_not_a_keep_incomplete_reason": complete_tail,
        },
    }
    return {
        "model": model,
        "input": [
            {"role": "developer", "content": developer},
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(user_payload, ensure_ascii=False, sort_keys=True),
                    }
                ],
            },
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "translation_gap_resolution",
                "strict": True,
                "schema": translation_gap_schema(),
            }
        },
        "max_output_tokens": 900,
    }


def selected_term_ids_for_quality(context_rows: list[dict[str, str]], limit: int) -> set[str]:
    selected = select_pilot_rows(context_rows, limit)
    term_ids: set[str] = set()
    for row in selected:
        term_ids.update(pipe_list(row.get("current_tag_ids")))
    return term_ids


def tag_merge_custom_id(source: dict[str, str], target: dict[str, str], candidate_type: str, cache_key: str) -> str:
    return (
        f"tag-merge-{clean(source.get('term_id'))}-{clean(target.get('term_id'))}-"
        f"{pipeline.slugify(candidate_type)}-{cache_key[:16]}"
    )


def tag_merge_candidate_row(
    source: dict[str, str],
    target: dict[str, str],
    candidate_type: str,
    lexical_score: float,
    target_preference_reason: str,
    model: str,
) -> dict[str, object]:
    cache_key = build_tag_merge_cache_key(source, target, candidate_type, model)
    return {
        "custom_id": tag_merge_custom_id(source, target, candidate_type, cache_key),
        "candidate_type": candidate_type,
        "source_term_id": clean(source.get("term_id")),
        "source_ttid": clean(source.get("term_taxonomy_id")),
        "source_trid": clean(source.get("trid")),
        "source_lang": clean(source.get("language_code")),
        "source_name": clean(source.get("name")),
        "source_slug": clean(source.get("slug")),
        "source_count": clean(source.get("count")),
        "source_cluster_key": clean(source.get("cluster_key")),
        "source_cluster_total_count": clean(source.get("cluster_total_count")),
        "source_exception_type": clean(source.get("exception_type")),
        "target_term_id": clean(target.get("term_id")),
        "target_ttid": clean(target.get("term_taxonomy_id")),
        "target_trid": clean(target.get("trid")),
        "target_lang": clean(target.get("language_code")),
        "target_name": clean(target.get("name")),
        "target_slug": clean(target.get("slug")),
        "target_count": clean(target.get("count")),
        "target_cluster_key": clean(target.get("cluster_key")),
        "target_cluster_total_count": clean(target.get("cluster_total_count")),
        "target_exception_type": clean(target.get("exception_type")),
        "lexical_score": f"{lexical_score:.3f}",
        "source_plural_score": str(plural_score(source)),
        "target_plural_score": str(plural_score(target)),
        "target_preference_reason": target_preference_reason,
        "cache_key": cache_key,
    }


def choose_singular_plural_target(rows: list[dict[str, str]]) -> dict[str, str]:
    return sorted(
        rows,
        key=lambda row: (
            plural_score(row),
            safe_int(row.get("count")),
            safe_int(row.get("cluster_total_count")),
            safe_int(row.get("term_id")),
        ),
        reverse=True,
    )[0]


def build_tag_merge_candidates(
    tags: list[dict[str, str]],
    project_clusters: set[str],
    model: str,
    max_source_cluster_count: int = 5,
    min_target_count: int = 5,
    min_lexical_score: float = 0.68,
    max_candidates_per_source: int = 4,
    limit: int = 1000,
    include_all_singular_plural: bool = True,
    include_semantic_near: bool = False,
    blocked_term_ids: set[str] | None = None,
) -> list[dict[str, object]]:
    blocked_term_ids = blocked_term_ids or set()
    rows = [
        row
        for row in tags
        if clean(row.get("term_id"))
        and clean(row.get("term_id")) not in blocked_term_ids
        and clean(row.get("language_code"))
        and clean(row.get("language_code")).lower() in TARGET_LANGS
        and safe_int(row.get("cluster_total_count")) > 0
    ]
    by_lang: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_lang[clean(row.get("language_code")).lower()].append(row)

    candidates: list[dict[str, object]] = []
    seen_pairs: set[tuple[str, str]] = set()

    for language, lang_rows in by_lang.items():
        by_singular_key: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in lang_rows:
            key = singularized_name_key(row)
            if key:
                by_singular_key[key].append(row)

        for group in by_singular_key.values():
            normalized_names = {merge_name_key(row) for row in group}
            if len(group) < 2 or len(normalized_names) < 2:
                continue
            target = choose_singular_plural_target(group)
            if tag_is_merge_protected(target, project_clusters):
                continue
            for source in group:
                if source.get("term_id") == target.get("term_id"):
                    continue
                if tag_is_merge_protected(source, project_clusters):
                    continue
                if not include_all_singular_plural and safe_int(source.get("cluster_total_count")) > max_source_cluster_count:
                    continue
                pair = (clean(source.get("term_id")), clean(target.get("term_id")))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                candidates.append(
                    tag_merge_candidate_row(
                        source,
                        target,
                        "singular_plural",
                        lexical_merge_score(source, target),
                        "plural_variant_preferred" if plural_score(target) > plural_score(source) else "higher_usage_preferred",
                        model,
                    )
                )

        if not include_semantic_near:
            continue

        for source in lang_rows:
            if tag_is_merge_protected(source, project_clusters):
                continue
            if tag_has_semantic_merge_blocker(source):
                continue
            if safe_int(source.get("cluster_total_count")) > max_source_cluster_count:
                continue
            source_count = safe_int(source.get("count"))
            scored: list[tuple[float, dict[str, str]]] = []
            for target in lang_rows:
                if source.get("term_id") == target.get("term_id"):
                    continue
                if tag_is_merge_protected(target, project_clusters):
                    continue
                if tag_has_semantic_merge_blocker(target):
                    continue
                if safe_int(target.get("count")) < min_target_count:
                    continue
                if safe_int(target.get("count")) <= source_count and safe_int(target.get("cluster_total_count")) <= safe_int(
                    source.get("cluster_total_count")
                ):
                    continue
                pair = (clean(source.get("term_id")), clean(target.get("term_id")))
                if pair in seen_pairs:
                    continue
                score = lexical_merge_score(source, target)
                if score < min_lexical_score:
                    continue
                if not semantic_merge_candidate_allowed(source, target, min_lexical_score):
                    continue
                scored.append((score, target))
            scored.sort(
                key=lambda item: (
                    item[0],
                    safe_int(item[1].get("count")),
                    safe_int(item[1].get("cluster_total_count")),
                ),
                reverse=True,
            )
            for score, target in scored[:max_candidates_per_source]:
                pair = (clean(source.get("term_id")), clean(target.get("term_id")))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                candidates.append(
                    tag_merge_candidate_row(
                        source,
                        target,
                        "semantic_near",
                        score,
                        "higher_usage_preferred",
                        model,
                    )
                )

    candidates.sort(
        key=lambda row: (
            0 if row["candidate_type"] == "singular_plural" else 1,
            safe_int(row.get("source_cluster_total_count")),
            -float(clean(row.get("lexical_score")) or 0),
            safe_int(row.get("source_term_id")),
        )
    )
    if len(candidates) <= limit:
        return candidates
    return select_balanced_tag_merge_candidates(candidates, limit)


def select_balanced_tag_merge_candidates(candidates: list[dict[str, object]], limit: int) -> list[dict[str, object]]:
    groups: dict[str, list[dict[str, object]]] = defaultdict(list)
    for row in candidates:
        groups[clean(row.get("source_lang")) or "unknown"].append(row)
    languages = [lang for lang in TARGET_LANGS if lang in groups] + sorted(lang for lang in groups if lang not in TARGET_LANGS)
    selected: list[dict[str, object]] = []
    while len(selected) < limit and any(groups.values()):
        progressed = False
        for language in languages:
            if len(selected) >= limit:
                break
            if not groups[language]:
                continue
            selected.append(groups[language].pop(0))
            progressed = True
        if not progressed:
            break
    return selected


def posts_by_term_id(post_rows: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    by_term: dict[str, list[dict[str, str]]] = defaultdict(list)
    for post in post_rows:
        for term_id in pipe_list(post.get("current_tag_ids")):
            by_term[term_id].append(post)
    for rows in by_term.values():
        rows.sort(
            key=lambda post: (
                clean(post.get("eligibility_status")) == "eligible",
                safe_int(post.get("current_tag_count")),
                safe_int(post.get("post_id")),
            ),
            reverse=True,
        )
    return by_term


def evidence_payload_for_posts(
    posts: list[dict[str, str]],
    limit: int,
    summary_chars: int = 450,
    opening_chars: int = 900,
) -> list[dict[str, str]]:
    evidence: list[dict[str, str]] = []
    for post in posts[:limit]:
        evidence.append(
            {
                "post_id": clean(post.get("post_id")),
                "language": clean(post.get("post_language")),
                "title": clean(post.get("title"))[:220],
                "summary": clean(post.get("summary"))[:summary_chars],
                "opening_paragraphs": clean(post.get("opening_paragraphs"))[:opening_chars],
            }
        )
    return evidence


def build_translation_gap_context_rows(
    tags: list[dict[str, str]],
    post_rows: list[dict[str, str]],
    holdbacks_by_gap: dict[tuple[str, str], list[dict[str, object]]] | None = None,
    limit: int = 0,
    evidence_posts_limit: int = 4,
    evidence_summary_chars: int = 450,
    evidence_opening_chars: int = 900,
    max_candidates: int = 8,
    include_zero_usage: bool = False,
) -> list[dict[str, object]]:
    holdbacks_by_gap = holdbacks_by_gap or {}
    by_trid: dict[str, list[dict[str, str]]] = defaultdict(list)
    for tag in tags:
        trid = clean(tag.get("trid"))
        if trid:
            by_trid[trid].append(tag)
    by_term_posts = posts_by_term_id(post_rows)

    rows: list[dict[str, object]] = []
    for trid, group_rows in by_trid.items():
        group_languages = {clean(row.get("language_code")) for row in group_rows if clean(row.get("language_code")) in TARGET_LANGS}
        missing_languages = [lang for lang in TARGET_LANGS if lang not in group_languages]
        if not missing_languages:
            continue
        group_total_count = sum(safe_int(row.get("count")) for row in group_rows)
        if group_total_count <= 0 and not include_zero_usage:
            continue
        source = choose_translation_gap_source_row(group_rows)
        if not source:
            continue
        group_term_ids = [clean(row.get("term_id")) for row in group_rows if clean(row.get("term_id"))]
        evidence_posts: list[dict[str, str]] = []
        seen_posts: set[str] = set()
        for term_id in group_term_ids:
            for post in by_term_posts.get(term_id, []):
                post_id = clean(post.get("post_id"))
                if post_id in seen_posts:
                    continue
                seen_posts.add(post_id)
                evidence_posts.append(post)
        evidence_posts.sort(
            key=lambda post: (
                clean(post.get("eligibility_status")) == "eligible",
                safe_int(post.get("current_tag_count")),
                safe_int(post.get("post_id")),
            ),
            reverse=True,
        )

        for missing_lang in missing_languages:
            holdbacks = holdbacks_by_gap.get((trid, missing_lang), [])
            holdback_reasons = sorted({clean(item.get("holdback_reason")) for item in holdbacks if clean(item.get("holdback_reason"))})
            existing_slug_matches = [
                match
                for holdback in holdbacks
                for match in holdback.get("existing_slug_matches", [])
                if isinstance(match, dict)
            ]
            candidate_terms = candidate_terms_for_gap(
                trid,
                missing_lang,
                group_rows,
                tags,
                holdbacks,
                max_candidates=max_candidates,
            )
            rows.append(
                {
                    "gap_id": f"trid-{trid}-{missing_lang}",
                    "source_trid": trid,
                    "missing_lang": missing_lang,
                    "source_languages": "|".join(sorted(group_languages)),
                    "group_languages": "|".join(sorted(group_languages)),
                    "group_total_count": str(group_total_count),
                    "group_term_ids": unique_pipe(group_term_ids),
                    "group_names": unique_pipe(row.get("name") for row in group_rows),
                    "group_slugs": unique_pipe(row.get("slug") for row in group_rows),
                    "source_term_id": clean(source.get("term_id")),
                    "source_ttid": clean(source.get("term_taxonomy_id")),
                    "source_lang": clean(source.get("language_code")),
                    "source_name": clean(source.get("name")),
                    "source_slug": clean(source.get("slug")),
                    "source_count": clean(source.get("count")),
                    "source_cluster_key": clean(source.get("cluster_key")),
                    "priority_bucket": translation_priority_bucket(group_total_count),
                    "holdback_count": str(len(holdbacks)),
                    "holdback_reasons": "|".join(holdback_reasons),
                    "existing_slug_matches_json": json.dumps(existing_slug_matches, ensure_ascii=False, sort_keys=True),
                    "candidate_terms_json": json.dumps(candidate_terms, ensure_ascii=False, sort_keys=True),
                    "evidence_posts_json": json.dumps(
                        evidence_payload_for_posts(
                            evidence_posts,
                            evidence_posts_limit,
                            summary_chars=evidence_summary_chars,
                            opening_chars=evidence_opening_chars,
                        ),
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                }
            )

    rows.sort(
        key=lambda row: (
            {"20+": 0, "5-19": 1, "1-4": 2, "0": 3}.get(clean(row.get("priority_bucket")), 9),
            -safe_int(row.get("group_total_count")),
            clean(row.get("missing_lang")),
            clean(row.get("source_name")).lower(),
        )
    )
    return rows if limit <= 0 else rows[:limit]


def build_translation_gap_cache_key(row: dict[str, str], model: str, completion_policy: str = "conservative") -> str:
    version_parts = ["translation_gap_v1"]
    if completion_policy != "conservative":
        version_parts.append(f"policy={completion_policy}")
    raw = "|".join(
        [
            *version_parts,
            clean(row.get("gap_id")),
            clean(row.get("source_trid")),
            clean(row.get("missing_lang")),
            clean(row.get("group_term_ids")),
            clean(row.get("group_names")),
            clean(row.get("group_slugs")),
            clean(row.get("group_total_count")),
            clean(row.get("candidate_terms_json")),
            clean(row.get("existing_slug_matches_json")),
            clean(row.get("evidence_posts_json")),
            clean(model),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def translation_gap_custom_id(row: dict[str, str], cache_key: str) -> str:
    return f"translation-gap-{pipeline.slugify(row.get('gap_id'))}-{cache_key[:16]}"


def acronym_rename_custom_id(tag: dict[str, str], cache_key: str) -> str:
    return f"acronym-rename-{clean(tag.get('term_id'))}-{cache_key[:16]}"


def language_rename_custom_id(tag: dict[str, str], cache_key: str) -> str:
    return f"language-rename-{clean(tag.get('term_id'))}-{cache_key[:16]}"


def build_acronym_rename_candidates(
    tags: list[dict[str, str]],
    post_rows: list[dict[str, str]],
    model: str,
    limit: int = 400,
    evidence_posts_limit: int = 4,
) -> list[dict[str, object]]:
    by_term = posts_by_term_id(post_rows)
    candidates: list[dict[str, object]] = []
    for tag in tags:
        is_candidate, reason = is_acronym_rename_candidate(tag)
        if not is_candidate:
            continue
        term_id = clean(tag.get("term_id"))
        evidence_posts = by_term.get(term_id, [])
        if not evidence_posts:
            continue
        evidence = evidence_payload_for_posts(evidence_posts, evidence_posts_limit)
        cache_key = build_acronym_rename_cache_key(tag, evidence_posts[:evidence_posts_limit], model)
        candidates.append(
            {
                "custom_id": acronym_rename_custom_id(tag, cache_key),
                "term_id": term_id,
                "term_taxonomy_id": clean(tag.get("term_taxonomy_id")),
                "trid": clean(tag.get("trid")),
                "language_code": clean(tag.get("language_code")),
                "current_name": clean(tag.get("name")),
                "current_slug": clean(tag.get("slug")),
                "count": clean(tag.get("count")),
                "cluster_key": clean(tag.get("cluster_key")),
                "cluster_total_count": clean(tag.get("cluster_total_count")),
                "exception_type": clean(tag.get("exception_type")),
                "candidate_reason": reason,
                "evidence_posts_json": json.dumps(evidence, ensure_ascii=False, sort_keys=True),
                "cache_key": cache_key,
            }
        )
    candidates.sort(
        key=lambda row: (
            0 if row["candidate_reason"] == "cop_tag" else 1,
            safe_int(row.get("cluster_total_count")),
            clean(row.get("language_code")),
            clean(row.get("current_name")).lower(),
        )
    )
    if len(candidates) <= limit:
        return candidates
    return select_balanced_acronym_candidates(candidates, limit)


def select_balanced_acronym_candidates(candidates: list[dict[str, object]], limit: int) -> list[dict[str, object]]:
    groups: dict[str, list[dict[str, object]]] = defaultdict(list)
    for row in candidates:
        groups[clean(row.get("language_code")) or "unknown"].append(row)
    languages = [lang for lang in TARGET_LANGS if lang in groups] + sorted(lang for lang in groups if lang not in TARGET_LANGS)
    selected: list[dict[str, object]] = []
    while len(selected) < limit and any(groups.values()):
        progressed = False
        for language in languages:
            if len(selected) >= limit:
                break
            if not groups[language]:
                continue
            selected.append(groups[language].pop(0))
            progressed = True
        if not progressed:
            break
    return selected


def build_language_rename_candidates(
    tags: list[dict[str, str]],
    post_rows: list[dict[str, str]],
    model: str,
    project_clusters: set[str],
    limit: int = 0,
    evidence_posts_limit: int = 3,
    include_protected_names: bool = False,
    include_unused: bool = False,
) -> list[dict[str, object]]:
    by_term = posts_by_term_id(post_rows)
    candidates: list[dict[str, object]] = []
    for tag in tags:
        is_candidate, reason, score = is_language_rename_candidate(
            tag,
            project_clusters=project_clusters,
            include_protected_names=include_protected_names,
            include_unused=include_unused,
        )
        if not is_candidate:
            continue
        term_id = clean(tag.get("term_id"))
        all_evidence_posts = by_term.get(term_id, [])
        language = clean(tag.get("language_code"))
        language_evidence_posts = [post for post in all_evidence_posts if clean(post.get("post_language")) == language]
        evidence_posts = language_evidence_posts or all_evidence_posts
        evidence = evidence_payload_for_posts(evidence_posts, evidence_posts_limit)
        cache_key = build_language_rename_cache_key(tag, evidence_posts[:evidence_posts_limit], model)
        candidates.append(
            {
                "custom_id": language_rename_custom_id(tag, cache_key),
                "term_id": term_id,
                "term_taxonomy_id": clean(tag.get("term_taxonomy_id")),
                "trid": clean(tag.get("trid")),
                "language_code": clean(tag.get("language_code")),
                "target_language_name": language_target_name(tag.get("language_code")),
                "current_name": clean(tag.get("name")),
                "current_slug": clean(tag.get("slug")),
                "count": clean(tag.get("count")),
                "cluster_key": clean(tag.get("cluster_key")),
                "cluster_total_count": clean(tag.get("cluster_total_count")),
                "exception_type": clean(tag.get("exception_type")),
                "candidate_reason": reason,
                "mismatch_score": str(score),
                "evidence_posts_json": json.dumps(evidence, ensure_ascii=False, sort_keys=True),
                "cache_key": cache_key,
            }
        )
    candidates.sort(
        key=lambda row: (
            -safe_int(row.get("mismatch_score")),
            safe_int(row.get("cluster_total_count")),
            clean(row.get("language_code")),
            clean(row.get("current_name")).lower(),
        )
    )
    if limit <= 0 or len(candidates) <= limit:
        return candidates
    return select_balanced_language_candidates(candidates, limit)


def select_balanced_language_candidates(candidates: list[dict[str, object]], limit: int) -> list[dict[str, object]]:
    groups: dict[str, list[dict[str, object]]] = defaultdict(list)
    for row in candidates:
        groups[clean(row.get("language_code")) or "unknown"].append(row)
    languages = [lang for lang in TARGET_LANGS if lang in groups] + sorted(lang for lang in groups if lang not in TARGET_LANGS)
    selected: list[dict[str, object]] = []
    while len(selected) < limit and any(groups.values()):
        progressed = False
        for language in languages:
            if len(selected) >= limit:
                break
            if not groups[language]:
                continue
            selected.append(groups[language].pop(0))
            progressed = True
        if not progressed:
            break
    return selected


def command_build_term_quality_requests(args: argparse.Namespace) -> int:
    context_rows = csv_dicts(args.context)
    tags_by_term = load_tags_by_term(args.tags_enriched)
    cache_keys = load_cache_keys(args.cache)
    selected_posts = select_pilot_rows(context_rows, args.limit)
    term_ids: set[str] = set()
    for row in selected_posts:
        term_ids.update(pipe_list(row.get("current_tag_ids")))
    tags = [tags_by_term[term_id] for term_id in term_ids if term_id in tags_by_term]
    tags.sort(
        key=lambda tag: (
            safe_int(tag.get("cluster_total_count")),
            clean(tag.get("cluster_key")),
            safe_int(tag.get("term_id")),
        )
    )
    tags_with_cache_keys = [(tag, build_term_quality_cache_key(tag, args.model)) for tag in tags]
    pending = [(tag, cache_key) for tag, cache_key in tags_with_cache_keys if cache_key not in cache_keys]

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for tag, cache_key in pending:
            request = {
                "custom_id": term_quality_custom_id(tag, cache_key),
                "method": "POST",
                "url": "/v1/responses",
                "body": term_quality_request_body(tag, args.model),
            }
            handle.write(json.dumps(request, ensure_ascii=False, sort_keys=True) + "\n")

    summary = {
        "selected_posts": len(selected_posts),
        "unique_terms": len(tags),
        "cache_hits": len(tags) - len(pending),
        "pending_requests": len(pending),
        "model": args.model,
        "languages": dict(Counter(clean(tag.get("language_code")) or "unknown" for tag in tags)),
        "labels": list(TERM_QUALITY_LABELS),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_build_tag_merge_requests(args: argparse.Namespace) -> int:
    project_clusters = parse_cluster_arg(args.project_clusters, DEFAULT_PROJECT_CLUSTERS)
    tags = csv_dicts(args.tags_enriched)
    cache_keys = load_cache_keys(args.cache)
    blocked_term_ids = load_blocked_merge_term_ids(args.blocked_actions)
    candidates = build_tag_merge_candidates(
        tags,
        project_clusters=project_clusters,
        model=args.model,
        max_source_cluster_count=args.max_source_cluster_count,
        min_target_count=args.min_target_count,
        min_lexical_score=args.min_lexical_score,
        max_candidates_per_source=args.max_candidates_per_source,
        limit=args.limit,
        include_all_singular_plural=not args.no_all_singular_plural,
        include_semantic_near=args.include_semantic_near and not args.no_semantic_near,
        blocked_term_ids=blocked_term_ids,
    )
    pending = [candidate for candidate in candidates if clean(candidate.get("cache_key")) not in cache_keys]

    write_csv(args.candidates_output, TAG_MERGE_CANDIDATE_FIELDS, candidates)
    args.requests_output.parent.mkdir(parents=True, exist_ok=True)
    with args.requests_output.open("w", encoding="utf-8") as handle:
        for candidate in pending:
            request = {
                "custom_id": clean(candidate.get("custom_id")),
                "method": "POST",
                "url": "/v1/responses",
                "body": tag_merge_request_body({key: clean(value) for key, value in candidate.items()}, args.model),
            }
            handle.write(json.dumps(request, ensure_ascii=False, sort_keys=True) + "\n")

    summary = {
        "candidate_pairs": len(candidates),
        "singular_plural_pairs": sum(1 for row in candidates if row.get("candidate_type") == "singular_plural"),
        "semantic_near_pairs": sum(1 for row in candidates if row.get("candidate_type") == "semantic_near"),
        "cache_hits": len(candidates) - len(pending),
        "pending_requests": len(pending),
        "model": args.model,
        "max_source_cluster_count": args.max_source_cluster_count,
        "min_target_count": args.min_target_count,
        "min_lexical_score": args.min_lexical_score,
        "semantic_near_enabled": bool(args.include_semantic_near and not args.no_semantic_near),
        "blocked_action_term_ids": len(blocked_term_ids),
        "languages": dict(Counter(clean(row.get("source_lang")) or "unknown" for row in candidates)),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_build_acronym_rename_requests(args: argparse.Namespace) -> int:
    tags = csv_dicts(args.tags_enriched)
    posts = csv_dicts(args.context)
    cache_keys = load_cache_keys(args.cache)
    candidates = build_acronym_rename_candidates(
        tags,
        posts,
        model=args.model,
        limit=args.limit,
        evidence_posts_limit=args.evidence_posts,
    )
    pending = [candidate for candidate in candidates if clean(candidate.get("cache_key")) not in cache_keys]

    write_csv(args.candidates_output, ACRONYM_RENAME_CANDIDATE_FIELDS, candidates)
    args.requests_output.parent.mkdir(parents=True, exist_ok=True)
    with args.requests_output.open("w", encoding="utf-8") as handle:
        for candidate in pending:
            request = {
                "custom_id": clean(candidate.get("custom_id")),
                "method": "POST",
                "url": "/v1/responses",
                "body": acronym_rename_request_body({key: clean(value) for key, value in candidate.items()}, args.model),
            }
            handle.write(json.dumps(request, ensure_ascii=False, sort_keys=True) + "\n")

    summary = {
        "candidate_tags": len(candidates),
        "cache_hits": len(candidates) - len(pending),
        "pending_requests": len(pending),
        "model": args.model,
        "evidence_posts_per_tag": args.evidence_posts,
        "candidate_reasons": dict(Counter(clean(row.get("candidate_reason")) for row in candidates)),
        "languages": dict(Counter(clean(row.get("language_code")) or "unknown" for row in candidates)),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_build_language_rename_requests(args: argparse.Namespace) -> int:
    tags = csv_dicts(args.tags_enriched)
    posts = csv_dicts(args.context)
    project_clusters = parse_cluster_arg(args.project_clusters, DEFAULT_PROJECT_CLUSTERS)
    cache_keys = load_cache_keys(args.cache)
    candidates = build_language_rename_candidates(
        tags,
        posts,
        model=args.model,
        project_clusters=project_clusters,
        limit=args.limit,
        evidence_posts_limit=args.evidence_posts,
        include_protected_names=args.include_protected_names,
        include_unused=args.include_unused,
    )
    pending = [candidate for candidate in candidates if clean(candidate.get("cache_key")) not in cache_keys]

    write_csv(args.candidates_output, LANGUAGE_RENAME_CANDIDATE_FIELDS, candidates)
    args.requests_output.parent.mkdir(parents=True, exist_ok=True)
    with args.requests_output.open("w", encoding="utf-8") as handle:
        for candidate in pending:
            request = {
                "custom_id": clean(candidate.get("custom_id")),
                "method": "POST",
                "url": "/v1/responses",
                "body": language_rename_request_body({key: clean(value) for key, value in candidate.items()}, args.model),
            }
            handle.write(json.dumps(request, ensure_ascii=False, sort_keys=True) + "\n")

    summary = {
        "candidate_tags": len(candidates),
        "cache_hits": len(candidates) - len(pending),
        "pending_requests": len(pending),
        "model": args.model,
        "limit": args.limit,
        "evidence_posts_per_tag": args.evidence_posts,
        "include_protected_names": bool(args.include_protected_names),
        "include_unused": bool(args.include_unused),
        "likely_mismatch_candidates": sum(1 for row in candidates if safe_int(row.get("mismatch_score")) > 0),
        "candidate_reasons": dict(Counter(clean(row.get("candidate_reason")) for row in candidates)),
        "languages": dict(Counter(clean(row.get("language_code")) or "unknown" for row in candidates)),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_build_translation_gap_context(args: argparse.Namespace) -> int:
    tags = csv_dicts(args.tags_enriched)
    posts = csv_dicts(args.context) if args.context else []
    tags_by_term = {clean(row.get("term_id")): row for row in tags if clean(row.get("term_id"))}
    holdbacks = load_translation_holdbacks(args.holdback_actions, tags_by_term)
    rows = build_translation_gap_context_rows(
        tags,
        posts,
        holdbacks_by_gap=holdbacks,
        limit=args.limit,
        evidence_posts_limit=args.evidence_posts,
        evidence_summary_chars=args.evidence_summary_chars,
        evidence_opening_chars=args.evidence_opening_chars,
        max_candidates=args.max_candidates,
        include_zero_usage=args.include_zero_usage,
    )
    write_csv(args.output, TRANSLATION_GAP_CONTEXT_FIELDS, rows)
    summary = {
        "translation_gaps": len(rows),
        "trids": len({clean(row.get("source_trid")) for row in rows}),
        "with_holdbacks": sum(1 for row in rows if safe_int(row.get("holdback_count")) > 0),
        "with_candidate_terms": sum(1 for row in rows if json_list(row.get("candidate_terms_json"))),
        "languages": dict(Counter(clean(row.get("missing_lang")) or "unknown" for row in rows)),
        "priority_buckets": dict(Counter(clean(row.get("priority_bucket")) or "unknown" for row in rows)),
        "holdback_reasons": dict(
            Counter(reason for row in rows for reason in pipe_list(row.get("holdback_reasons")) if reason)
        ),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_build_translation_gap_requests(args: argparse.Namespace) -> int:
    context_rows = csv_dicts(args.context)
    cache_keys = load_cache_keys(args.cache)
    selected = context_rows if args.limit <= 0 else context_rows[: args.limit]
    completion_policy = getattr(args, "completion_policy", "conservative")
    rows_with_cache_keys = [
        (row, build_translation_gap_cache_key(row, args.model, completion_policy))
        for row in selected
    ]
    pending = [(row, cache_key) for row, cache_key in rows_with_cache_keys if cache_key not in cache_keys]
    candidates: list[dict[str, object]] = []

    args.requests_output.parent.mkdir(parents=True, exist_ok=True)
    with args.requests_output.open("w", encoding="utf-8") as handle:
        for row, cache_key in pending:
            candidate = {
                "custom_id": translation_gap_custom_id(row, cache_key),
                "cache_key": cache_key,
                **{field: row.get(field, "") for field in TRANSLATION_GAP_CONTEXT_FIELDS},
            }
            candidates.append(candidate)
            request = {
                "custom_id": clean(candidate.get("custom_id")),
                "method": "POST",
                "url": "/v1/responses",
                "body": translation_gap_request_body(
                    {key: clean(value) for key, value in candidate.items()},
                    args.model,
                    completion_policy,
                ),
            }
            handle.write(json.dumps(request, ensure_ascii=False, sort_keys=True) + "\n")

    all_candidates = [
        {
            "custom_id": translation_gap_custom_id(row, cache_key),
            "cache_key": cache_key,
            **{field: row.get(field, "") for field in TRANSLATION_GAP_CONTEXT_FIELDS},
        }
        for row, cache_key in rows_with_cache_keys
    ]
    write_csv(args.candidates_output, TRANSLATION_GAP_CANDIDATE_FIELDS, all_candidates)
    summary = {
        "context_rows": len(context_rows),
        "selected_rows": len(selected),
        "cache_hits": len(selected) - len(pending),
        "pending_requests": len(pending),
        "model": args.model,
        "completion_policy": completion_policy,
        "languages": dict(Counter(clean(row.get("missing_lang")) or "unknown" for row in selected)),
        "priority_buckets": dict(Counter(clean(row.get("priority_bucket")) or "unknown" for row in selected)),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def parse_batch_line(line: str) -> tuple[str, dict[str, object] | None, str]:
    payload = json.loads(line)
    custom_id = clean(payload.get("custom_id"))
    if "response" in payload:
        response = payload.get("response") or {}
        if not isinstance(response, dict):
            return custom_id, None, "invalid_response_wrapper"
        status_code = int(response.get("status_code") or 0)
        if status_code < 200 or status_code >= 300:
            return custom_id, None, f"http_{status_code}"
        body = response.get("body")
        return custom_id, body if isinstance(body, dict) else None, "" if isinstance(body, dict) else "missing_body"
    if "body" in payload and isinstance(payload.get("body"), dict):
        return custom_id, payload["body"], ""
    if "output" in payload:
        return custom_id, payload, ""
    return custom_id, payload if isinstance(payload, dict) else None, ""


def post_id_from_custom_id(custom_id: str) -> str:
    match = re.match(r"^post-tag-audit-(\d+)-", custom_id)
    return match.group(1) if match else ""


def parse_model_json(response_body: dict[str, object]) -> dict[str, object]:
    text = pipeline.extract_output_text(response_body)
    return json.loads(text)


def normalize_suggestion(
    post: dict[str, str],
    model_output: dict[str, object] | None,
    model: str,
    wrapper_error: str = "",
    cache_key: str = "",
) -> dict[str, object]:
    current_ids = set(pipe_list(post.get("current_tag_ids")))
    errors: list[str] = []
    if wrapper_error:
        errors.append(wrapper_error)
    if not isinstance(model_output, dict):
        model_output = {}
        errors.append("missing_model_output")

    allowed_keys = {"keep_term_ids", "remove_term_ids", "confidence", "needs_editorial_review", "rationale_by_term"}
    extra_keys = sorted(set(model_output) - allowed_keys)
    if extra_keys:
        errors.append("extra_keys:" + "|".join(extra_keys))

    raw_keep = [clean(item) for item in model_output.get("keep_term_ids", []) if clean(item)] if isinstance(model_output.get("keep_term_ids"), list) else []
    raw_remove = [clean(item) for item in model_output.get("remove_term_ids", []) if clean(item)] if isinstance(model_output.get("remove_term_ids"), list) else []

    outside = sorted((set(raw_keep) | set(raw_remove)) - current_ids, key=lambda item: safe_int(item))
    if outside:
        errors.append("term_ids_outside_current:" + "|".join(outside))

    keep_ids = set(raw_keep) & current_ids
    remove_ids = set(raw_remove) & current_ids
    overlap = keep_ids & remove_ids
    if overlap:
        errors.append("overlap_keep_remove:" + "|".join(sorted(overlap, key=lambda item: safe_int(item))))
        remove_ids -= overlap

    missing = current_ids - keep_ids - remove_ids
    if missing:
        errors.append("missing_current_term_ids:" + "|".join(sorted(missing, key=lambda item: safe_int(item))))
        keep_ids |= missing

    confidence = model_output.get("confidence", 0)
    try:
        confidence_value = float(confidence)
    except (TypeError, ValueError):
        confidence_value = 0.0
        errors.append("invalid_confidence")

    rationale = model_output.get("rationale_by_term", [])
    if not isinstance(rationale, list):
        rationale = []
        errors.append("invalid_rationale_by_term")
    clean_rationale: list[dict[str, str]] = []
    for item in rationale:
        if not isinstance(item, dict):
            errors.append("invalid_rationale_item")
            continue
        term_id = clean(item.get("term_id"))
        if term_id not in current_ids:
            if term_id:
                errors.append(f"rationale_term_outside_current:{term_id}")
            continue
        clean_rationale.append(
            {
                "term_id": term_id,
                "decision": clean(item.get("decision")),
                "rationale": normalize_ws(item.get("rationale")),
            }
        )

    needs_review = bool(model_output.get("needs_editorial_review")) or bool(errors)
    return {
        "post_id": clean(post.get("post_id")),
        "post_language": clean(post.get("post_language")),
        "mode": DEFAULT_MODE,
        "model": model,
        "cache_key": clean(cache_key) or clean(post.get("cache_key")),
        "current_tag_ids": unique_pipe(sorted(current_ids, key=lambda item: safe_int(item))),
        "keep_term_ids": unique_pipe(sorted(keep_ids, key=lambda item: safe_int(item))),
        "remove_term_ids": unique_pipe(sorted(remove_ids, key=lambda item: safe_int(item))),
        "confidence": f"{confidence_value:.2f}",
        "needs_editorial_review": "1" if needs_review else "0",
        "validation_errors": "|".join(errors),
        "rationale_by_term_json": json.dumps(clean_rationale, ensure_ascii=False, sort_keys=True),
    }


def normalize_term_quality(
    tag: dict[str, str],
    model_output: dict[str, object] | None,
    model: str,
    cache_key: str,
    wrapper_error: str = "",
) -> dict[str, object]:
    errors: list[str] = []
    if wrapper_error:
        errors.append(wrapper_error)
    if not isinstance(model_output, dict):
        model_output = {}
        errors.append("missing_model_output")

    allowed_keys = {"quality_label", "genericity_score", "keep_bias", "needs_editorial_review", "rationale"}
    extra_keys = sorted(set(model_output) - allowed_keys)
    if extra_keys:
        errors.append("extra_keys:" + "|".join(extra_keys))

    label = clean(model_output.get("quality_label"))
    if label not in TERM_QUALITY_LABELS:
        if label:
            errors.append("invalid_quality_label:" + label)
        label = "ambiguous"

    keep_bias = clean(model_output.get("keep_bias"))
    if keep_bias not in TERM_KEEP_BIASES:
        if keep_bias:
            errors.append("invalid_keep_bias:" + keep_bias)
        keep_bias = "neutral"

    try:
        genericity_score = float(model_output.get("genericity_score", 0))
    except (TypeError, ValueError):
        genericity_score = 0.0
        errors.append("invalid_genericity_score")
    genericity_score = min(1.0, max(0.0, genericity_score))

    needs_review = bool(model_output.get("needs_editorial_review")) or bool(errors)
    return {
        "term_id": clean(tag.get("term_id")),
        "term_taxonomy_id": clean(tag.get("term_taxonomy_id")),
        "language_code": clean(tag.get("language_code")),
        "name": clean(tag.get("name")),
        "slug": clean(tag.get("slug")),
        "cluster_key": clean(tag.get("cluster_key")),
        "cluster_total_count": clean(tag.get("cluster_total_count")),
        "exception_type": clean(tag.get("exception_type")),
        "model": model,
        "cache_key": clean(cache_key),
        "quality_label": label,
        "genericity_score": f"{genericity_score:.2f}",
        "keep_bias": keep_bias,
        "needs_editorial_review": "1" if needs_review else "0",
        "rationale": normalize_ws(model_output.get("rationale")),
        "validation_errors": "|".join(errors),
    }


def normalize_tag_merge_suggestion(
    candidate: dict[str, str],
    model_output: dict[str, object] | None,
    model: str,
    wrapper_error: str = "",
) -> dict[str, object]:
    errors: list[str] = []
    if wrapper_error:
        errors.append(wrapper_error)
    if not isinstance(model_output, dict):
        model_output = {}
        errors.append("missing_model_output")

    allowed_keys = {
        "decision",
        "merge_type",
        "preferred_target_term_id",
        "confidence",
        "needs_editorial_review",
        "rationale",
    }
    extra_keys = sorted(set(model_output) - allowed_keys)
    if extra_keys:
        errors.append("extra_keys:" + "|".join(extra_keys))

    decision = clean(model_output.get("decision"))
    if decision not in TAG_MERGE_DECISIONS:
        if decision:
            errors.append("invalid_decision:" + decision)
        decision = "needs_editorial_review"

    merge_type = clean(model_output.get("merge_type"))
    if merge_type not in TAG_MERGE_TYPES:
        if merge_type:
            errors.append("invalid_merge_type:" + merge_type)
        merge_type = "ambiguous"

    preferred_target = clean(model_output.get("preferred_target_term_id"))
    target_id = clean(candidate.get("target_term_id"))
    if preferred_target and preferred_target != target_id:
        errors.append("preferred_target_outside_candidate:" + preferred_target)
        preferred_target = ""
    if decision == "merge" and not preferred_target:
        preferred_target = target_id

    try:
        confidence = float(model_output.get("confidence", 0))
    except (TypeError, ValueError):
        confidence = 0.0
        errors.append("invalid_confidence")
    confidence = min(1.0, max(0.0, confidence))

    review_status = "needs_review"
    if decision == "keep_separate":
        review_status = "rejected"
    elif decision == "merge" and errors:
        review_status = "blocked"

    row: dict[str, object] = {field: candidate.get(field, "") for field in TAG_MERGE_CANDIDATE_FIELDS}
    row.update(
        {
            "model": model,
            "decision": decision,
            "merge_type": merge_type,
            "preferred_target_term_id": preferred_target,
            "confidence": f"{confidence:.2f}",
            "needs_editorial_review": "1" if bool(model_output.get("needs_editorial_review")) or bool(errors) else "0",
            "rationale": normalize_ws(model_output.get("rationale")),
            "review_status": review_status,
            "validation_errors": "|".join(errors),
        }
    )
    return row


def tag_merge_action_from_suggestion(suggestion: dict[str, str]) -> dict[str, str]:
    batch = "singular_plural_merge" if suggestion.get("candidate_type") == "singular_plural" else "openai_semantic_merge"
    risk = "low" if suggestion.get("candidate_type") == "singular_plural" else "medium"
    flags = [
        suggestion.get("candidate_type", ""),
        suggestion.get("merge_type", ""),
        "openai_validated",
    ]
    return {
        "action_id": (
            f"term-{suggestion.get('source_term_id', 'na')}-merge_into-"
            f"{pipeline.slugify(batch)}-{suggestion.get('target_term_id', 'na')}"
        ),
        "batch": batch,
        "action_type": "merge_into",
        "risk": risk,
        "source_term_id": suggestion.get("source_term_id", ""),
        "source_ttid": suggestion.get("source_ttid", ""),
        "source_trid": suggestion.get("source_trid", ""),
        "source_lang": suggestion.get("source_lang", ""),
        "target_cluster": suggestion.get("target_cluster_key", ""),
        "target_term_id": suggestion.get("target_term_id", ""),
        "target_ttid": suggestion.get("target_ttid", ""),
        "target_trid": suggestion.get("target_trid", ""),
        "target_lang": suggestion.get("target_lang", ""),
        "target_name": suggestion.get("target_name", ""),
        "target_slug": suggestion.get("target_slug", ""),
        "target_count": suggestion.get("target_count", ""),
        "new_name": "",
        "new_slug": "",
        "reason": suggestion.get("rationale", ""),
        "confidence": suggestion.get("confidence", ""),
        "review_status": "needs_review",
        "flags": unique_pipe(flags),
        "current_name": suggestion.get("source_name", ""),
        "current_slug": suggestion.get("source_slug", ""),
        "current_count": suggestion.get("source_count", ""),
    }


def tag_merge_redirect_from_suggestion(suggestion: dict[str, str]) -> dict[str, str] | None:
    old_slug = clean(suggestion.get("source_slug"))
    new_slug = clean(suggestion.get("target_slug"))
    if not old_slug or not new_slug or old_slug == new_slug:
        return None
    language = clean(suggestion.get("source_lang"))
    old_path = f"/{language}/tag/{old_slug}/" if language else f"/tag/{old_slug}/"
    new_path = f"/{language}/tag/{new_slug}/" if language else f"/tag/{new_slug}/"
    return {
        "old_path": old_path,
        "new_path": new_path,
        "reason": clean(suggestion.get("candidate_type")) or "tag_merge",
        "source_term_id": clean(suggestion.get("source_term_id")),
        "target_slug": new_slug,
    }


def normalize_acronym_rename_suggestion(
    candidate: dict[str, str],
    model_output: dict[str, object] | None,
    model: str,
    wrapper_error: str = "",
) -> dict[str, object]:
    errors: list[str] = []
    if wrapper_error:
        errors.append(wrapper_error)
    if not isinstance(model_output, dict):
        model_output = {}
        errors.append("missing_model_output")

    allowed_keys = {
        "decision",
        "suggested_name",
        "expanded_name",
        "acronym",
        "confidence",
        "needs_editorial_review",
        "rationale",
    }
    extra_keys = sorted(set(model_output) - allowed_keys)
    if extra_keys:
        errors.append("extra_keys:" + "|".join(extra_keys))

    decision = clean(model_output.get("decision"))
    if decision not in ACRONYM_RENAME_DECISIONS:
        if decision:
            errors.append("invalid_decision:" + decision)
        decision = "needs_editorial_review"

    suggested_name = normalize_ws(model_output.get("suggested_name"))
    expanded_name = normalize_ws(model_output.get("expanded_name"))
    acronym = normalize_ws(model_output.get("acronym"))
    current_name = normalize_ws(candidate.get("current_name"))
    if decision == "rename":
        if not suggested_name:
            errors.append("missing_suggested_name")
            decision = "needs_editorial_review"
        elif suggested_name == current_name:
            errors.append("suggested_name_same_as_current")
            decision = "keep"
        elif "(" not in suggested_name or ")" not in suggested_name:
            errors.append("suggested_name_missing_parenthetical_acronym")

    try:
        confidence = float(model_output.get("confidence", 0))
    except (TypeError, ValueError):
        confidence = 0.0
        errors.append("invalid_confidence")
    confidence = min(1.0, max(0.0, confidence))

    review_status = "needs_review"
    if decision == "keep":
        review_status = "rejected"
    elif decision == "rename" and errors:
        review_status = "blocked"

    row: dict[str, object] = {field: candidate.get(field, "") for field in ACRONYM_RENAME_CANDIDATE_FIELDS}
    row.update(
        {
            "model": model,
            "decision": decision,
            "suggested_name": suggested_name,
            "suggested_slug": pipeline.slugify(suggested_name) if suggested_name else "",
            "expanded_name": expanded_name,
            "acronym": acronym,
            "confidence": f"{confidence:.2f}",
            "needs_editorial_review": "1" if bool(model_output.get("needs_editorial_review")) or bool(errors) else "0",
            "rationale": normalize_ws(model_output.get("rationale")),
            "review_status": review_status,
            "validation_errors": "|".join(errors),
        }
    )
    return row


def acronym_rename_actions_from_suggestion(suggestion: dict[str, str]) -> list[dict[str, str]]:
    if suggestion.get("decision") != "rename" or suggestion.get("review_status") != "needs_review":
        return []
    common = {
        "batch": "acronym_rename",
        "risk": "medium",
        "source_term_id": suggestion.get("term_id", ""),
        "source_ttid": suggestion.get("term_taxonomy_id", ""),
        "source_trid": suggestion.get("trid", ""),
        "source_lang": suggestion.get("language_code", ""),
        "target_cluster": suggestion.get("cluster_key", ""),
        "target_term_id": "",
        "target_ttid": "",
        "target_trid": "",
        "target_lang": "",
        "target_name": "",
        "target_slug": "",
        "target_count": "",
        "reason": suggestion.get("rationale", ""),
        "confidence": suggestion.get("confidence", ""),
        "review_status": "needs_review",
        "flags": unique_pipe(["acronym_rename", suggestion.get("candidate_reason", "")]),
        "current_name": suggestion.get("current_name", ""),
        "current_slug": suggestion.get("current_slug", ""),
        "current_count": suggestion.get("count", ""),
    }
    actions = [
        {
            **common,
            "action_id": f"term-{suggestion.get('term_id', 'na')}-rename-acronym",
            "action_type": "rename",
            "new_name": suggestion.get("suggested_name", ""),
            "new_slug": "",
        }
    ]
    suggested_slug = clean(suggestion.get("suggested_slug"))
    if suggested_slug and suggested_slug != clean(suggestion.get("current_slug")):
        actions.append(
            {
                **common,
                "action_id": f"term-{suggestion.get('term_id', 'na')}-reslug-acronym",
                "action_type": "reslug",
                "new_name": "",
                "new_slug": suggested_slug,
            }
        )
    return actions


def acronym_redirect_from_suggestion(suggestion: dict[str, str]) -> dict[str, str] | None:
    old_slug = clean(suggestion.get("current_slug"))
    new_slug = clean(suggestion.get("suggested_slug"))
    if not old_slug or not new_slug or old_slug == new_slug:
        return None
    language = clean(suggestion.get("language_code"))
    old_path = f"/{language}/tag/{old_slug}/" if language else f"/tag/{old_slug}/"
    new_path = f"/{language}/tag/{new_slug}/" if language else f"/tag/{new_slug}/"
    return {
        "old_path": old_path,
        "new_path": new_path,
        "reason": "acronym_rename",
        "source_term_id": clean(suggestion.get("term_id")),
        "target_slug": new_slug,
    }


def normalize_language_rename_suggestion(
    candidate: dict[str, str],
    model_output: dict[str, object] | None,
    model: str,
    wrapper_error: str = "",
) -> dict[str, object]:
    errors: list[str] = []
    if wrapper_error:
        errors.append(wrapper_error)
    if not isinstance(model_output, dict):
        model_output = {}
        errors.append("missing_model_output")

    allowed_keys = {
        "decision",
        "detected_language",
        "suggested_name",
        "suggested_slug",
        "confidence",
        "needs_editorial_review",
        "rationale",
    }
    extra_keys = sorted(set(model_output) - allowed_keys)
    if extra_keys:
        errors.append("extra_keys:" + "|".join(extra_keys))

    decision = clean(model_output.get("decision"))
    if decision not in LANGUAGE_RENAME_DECISIONS:
        if decision:
            errors.append("invalid_decision:" + decision)
        decision = "needs_editorial_review"

    detected_language = clean(model_output.get("detected_language"))
    if detected_language not in LANGUAGE_RENAME_DETECTED_LANGUAGES:
        if detected_language:
            errors.append("invalid_detected_language:" + detected_language)
        detected_language = "unknown"

    suggested_name = normalize_ws(model_output.get("suggested_name"))
    raw_suggested_slug = normalize_ws(model_output.get("suggested_slug"))
    suggested_slug = pipeline.slugify(raw_suggested_slug or suggested_name) if (raw_suggested_slug or suggested_name) else ""
    current_name = normalize_ws(candidate.get("current_name"))
    current_slug = clean(candidate.get("current_slug"))
    target_language = clean(candidate.get("language_code"))

    if decision == "rename":
        if not target_language:
            errors.append("missing_target_language")
        if clean(candidate.get("exception_type")).lower() == "proper_noun":
            errors.append("protected_proper_noun")
        if not suggested_name and not suggested_slug:
            errors.append("missing_suggested_name_or_slug")
            decision = "needs_editorial_review"
        elif suggested_name == current_name and (not suggested_slug or suggested_slug == current_slug):
            errors.append("suggested_values_same_as_current")
            decision = "keep"

    try:
        confidence = float(model_output.get("confidence", 0))
    except (TypeError, ValueError):
        confidence = 0.0
        errors.append("invalid_confidence")
    confidence = min(1.0, max(0.0, confidence))

    review_status = "needs_review"
    if decision == "keep":
        review_status = "rejected"
    elif decision == "rename" and errors:
        review_status = "blocked"

    row: dict[str, object] = {field: candidate.get(field, "") for field in LANGUAGE_RENAME_CANDIDATE_FIELDS}
    row.update(
        {
            "model": model,
            "decision": decision,
            "detected_language": detected_language,
            "suggested_name": suggested_name,
            "suggested_slug": suggested_slug,
            "confidence": f"{confidence:.2f}",
            "needs_editorial_review": "1"
            if decision != "keep" or bool(model_output.get("needs_editorial_review")) or bool(errors)
            else "0",
            "rationale": normalize_ws(model_output.get("rationale")),
            "review_status": review_status,
            "validation_errors": "|".join(errors),
        }
    )
    return row


def language_rename_actions_from_suggestion(suggestion: dict[str, str]) -> list[dict[str, str]]:
    if suggestion.get("decision") != "rename" or suggestion.get("review_status") != "needs_review":
        return []
    common = {
        "batch": "language_mismatch_rename",
        "risk": "medium",
        "source_term_id": suggestion.get("term_id", ""),
        "source_ttid": suggestion.get("term_taxonomy_id", ""),
        "source_trid": suggestion.get("trid", ""),
        "source_lang": suggestion.get("language_code", ""),
        "target_cluster": suggestion.get("cluster_key", ""),
        "target_term_id": "",
        "target_ttid": "",
        "target_trid": "",
        "target_lang": "",
        "target_name": "",
        "target_slug": "",
        "target_count": "",
        "reason": suggestion.get("rationale", ""),
        "confidence": suggestion.get("confidence", ""),
        "review_status": "needs_review",
        "flags": unique_pipe(
            [
                "language_mismatch_rename",
                suggestion.get("candidate_reason", ""),
                "detected:" + clean(suggestion.get("detected_language")),
            ]
        ),
        "current_name": suggestion.get("current_name", ""),
        "current_slug": suggestion.get("current_slug", ""),
        "current_count": suggestion.get("count", ""),
    }
    actions: list[dict[str, str]] = []
    suggested_name = clean(suggestion.get("suggested_name"))
    if suggested_name and suggested_name != clean(suggestion.get("current_name")):
        actions.append(
            {
                **common,
                "action_id": f"term-{suggestion.get('term_id', 'na')}-rename-language",
                "action_type": "rename",
                "new_name": suggested_name,
                "new_slug": "",
            }
        )
    suggested_slug = clean(suggestion.get("suggested_slug"))
    if suggested_slug and suggested_slug != clean(suggestion.get("current_slug")):
        actions.append(
            {
                **common,
                "action_id": f"term-{suggestion.get('term_id', 'na')}-reslug-language",
                "action_type": "reslug",
                "new_name": "",
                "new_slug": suggested_slug,
            }
        )
    return actions


def language_redirect_from_suggestion(suggestion: dict[str, str]) -> dict[str, str] | None:
    old_slug = clean(suggestion.get("current_slug"))
    new_slug = clean(suggestion.get("suggested_slug"))
    if not old_slug or not new_slug or old_slug == new_slug:
        return None
    language = clean(suggestion.get("language_code"))
    old_path = f"/{language}/tag/{old_slug}/" if language else f"/tag/{old_slug}/"
    new_path = f"/{language}/tag/{new_slug}/" if language else f"/tag/{new_slug}/"
    return {
        "old_path": old_path,
        "new_path": new_path,
        "reason": "language_mismatch_rename",
        "source_term_id": clean(suggestion.get("term_id")),
        "target_slug": new_slug,
    }


def translation_gap_candidate_terms(candidate: dict[str, str]) -> dict[str, dict[str, str]]:
    lookup: dict[str, dict[str, str]] = {}
    for item in json_list(candidate.get("candidate_terms_json")):
        if not isinstance(item, dict):
            continue
        row = {key: clean(value) for key, value in item.items()}
        term_id = clean(row.get("term_id"))
        if term_id:
            lookup[term_id] = row
    return lookup


def normalize_translation_gap_suggestion(
    candidate: dict[str, str],
    model_output: dict[str, object] | None,
    model: str,
    wrapper_error: str = "",
) -> dict[str, object]:
    errors: list[str] = []
    if wrapper_error:
        errors.append(wrapper_error)
    if not isinstance(model_output, dict):
        model_output = {}
        errors.append("missing_model_output")

    allowed_keys = {
        "decision",
        "concept_relationship",
        "existing_target_term_id",
        "suggested_name",
        "suggested_slug",
        "confidence",
        "needs_editorial_review",
        "rationale",
    }
    extra_keys = sorted(set(model_output) - allowed_keys)
    if extra_keys:
        errors.append("extra_keys:" + "|".join(extra_keys))

    decision = clean(model_output.get("decision"))
    if decision not in TRANSLATION_GAP_DECISIONS:
        if decision:
            errors.append("invalid_decision:" + decision)
        decision = "needs_editorial_review"

    concept_relationship = clean(model_output.get("concept_relationship"))
    if concept_relationship not in TRANSLATION_GAP_RELATIONSHIPS:
        if concept_relationship:
            errors.append("invalid_concept_relationship:" + concept_relationship)
        concept_relationship = "ambiguous"

    candidate_terms = translation_gap_candidate_terms(candidate)
    existing_target_term_id = clean(model_output.get("existing_target_term_id"))
    if existing_target_term_id and existing_target_term_id not in candidate_terms:
        errors.append("existing_target_term_id_outside_candidates:" + existing_target_term_id)
        existing_target_term_id = ""

    suggested_name = normalize_ws(model_output.get("suggested_name"))
    raw_suggested_slug = normalize_ws(model_output.get("suggested_slug"))
    suggested_slug = pipeline.slugify(raw_suggested_slug or suggested_name) if (raw_suggested_slug or suggested_name) else ""

    if decision in {"create_translation", "disambiguate_new_translation"}:
        if not suggested_name:
            errors.append("missing_suggested_name")
        if not suggested_slug:
            errors.append("missing_suggested_slug")
    if decision in {"link_existing_translation", "rename_or_reslug_existing_then_link"} and not existing_target_term_id:
        errors.append("missing_existing_target_term_id")
    if decision == "link_existing_translation" and concept_relationship != "same_concept":
        errors.append("link_existing_without_same_concept")
    if decision == "rename_or_reslug_existing_then_link" and concept_relationship != "same_concept":
        errors.append("rename_link_without_same_concept")

    try:
        confidence = float(model_output.get("confidence", 0))
    except (TypeError, ValueError):
        confidence = 0.0
        errors.append("invalid_confidence")
    confidence = min(1.0, max(0.0, confidence))

    review_status = "needs_review"
    if decision == "keep_incomplete":
        review_status = "rejected"
    elif decision == "needs_editorial_review":
        review_status = "needs_review"
    elif errors:
        review_status = "blocked"

    row: dict[str, object] = {field: candidate.get(field, "") for field in TRANSLATION_GAP_CANDIDATE_FIELDS}
    row.update(
        {
            "model": model,
            "decision": decision,
            "concept_relationship": concept_relationship,
            "existing_target_term_id": existing_target_term_id,
            "suggested_name": suggested_name,
            "suggested_slug": suggested_slug,
            "confidence": f"{confidence:.2f}",
            "needs_editorial_review": "1" if bool(model_output.get("needs_editorial_review")) or decision != "keep_incomplete" or bool(errors) else "0",
            "rationale": normalize_ws(model_output.get("rationale")),
            "review_status": review_status,
            "validation_errors": "|".join(errors),
        }
    )
    return row


def translation_gap_base_action(suggestion: dict[str, str], batch: str, action_type: str) -> dict[str, str]:
    return {
        "action_id": f"{clean(suggestion.get('gap_id'))}-{action_type}-{batch}",
        "batch": batch,
        "action_type": action_type,
        "risk": "high",
        "source_term_id": suggestion.get("source_term_id", ""),
        "source_ttid": suggestion.get("source_ttid", ""),
        "source_trid": suggestion.get("source_trid", ""),
        "source_lang": suggestion.get("source_lang", ""),
        "target_cluster": suggestion.get("source_cluster_key", ""),
        "target_term_id": "",
        "target_ttid": "",
        "target_trid": "",
        "target_lang": suggestion.get("missing_lang", ""),
        "target_name": "",
        "target_slug": "",
        "target_count": "",
        "new_name": suggestion.get("suggested_name", ""),
        "new_slug": suggestion.get("suggested_slug", ""),
        "reason": suggestion.get("rationale", ""),
        "confidence": suggestion.get("confidence", ""),
        "review_status": "needs_review",
        "flags": unique_pipe(["translation_gap", suggestion.get("decision", ""), suggestion.get("priority_bucket", "")]),
        "current_name": suggestion.get("source_name", ""),
        "current_slug": suggestion.get("source_slug", ""),
        "current_count": suggestion.get("source_count", ""),
    }


def translation_gap_actions_from_suggestion(suggestion: dict[str, str]) -> list[dict[str, str]]:
    if suggestion.get("review_status") != "needs_review":
        return []
    decision = clean(suggestion.get("decision"))
    if decision in {"needs_editorial_review", "keep_incomplete", "merge_duplicate_trids"}:
        return []

    actions: list[dict[str, str]] = []
    if decision in {"create_translation", "disambiguate_new_translation"}:
        action = translation_gap_base_action(suggestion, "translation_gap_create", "create_translation")
        action["action_id"] = f"{suggestion.get('gap_id', 'gap')}-create-translation"
        action["risk"] = "medium" if decision == "create_translation" and not suggestion.get("holdback_reasons") else "high"
        actions.append(action)
        return actions

    candidate_terms = translation_gap_candidate_terms(suggestion)
    target = candidate_terms.get(clean(suggestion.get("existing_target_term_id")))
    if not target:
        return []

    suggested_name = clean(suggestion.get("suggested_name"))
    suggested_slug = clean(suggestion.get("suggested_slug"))
    current_name = clean(target.get("name"))
    current_slug = clean(target.get("slug"))
    if decision == "rename_or_reslug_existing_then_link":
        if suggested_name and suggested_name != current_name:
            rename = translation_gap_base_action(suggestion, "translation_gap_rename", "rename")
            rename.update(
                {
                    "action_id": f"{suggestion.get('gap_id', 'gap')}-rename-existing-{target.get('term_id', '')}",
                    "source_term_id": target.get("term_id", ""),
                    "source_ttid": target.get("term_taxonomy_id", ""),
                    "source_trid": target.get("trid", ""),
                    "source_lang": target.get("language_code", ""),
                    "target_lang": target.get("language_code", ""),
                    "new_name": suggested_name,
                    "new_slug": "",
                    "current_name": current_name,
                    "current_slug": current_slug,
                    "current_count": str(safe_int(target.get("count"))),
                }
            )
            actions.append(rename)
        if suggested_slug and suggested_slug != current_slug:
            reslug = translation_gap_base_action(suggestion, "translation_gap_rename", "reslug")
            reslug.update(
                {
                    "action_id": f"{suggestion.get('gap_id', 'gap')}-reslug-existing-{target.get('term_id', '')}",
                    "source_term_id": target.get("term_id", ""),
                    "source_ttid": target.get("term_taxonomy_id", ""),
                    "source_trid": target.get("trid", ""),
                    "source_lang": target.get("language_code", ""),
                    "target_lang": target.get("language_code", ""),
                    "new_name": "",
                    "new_slug": suggested_slug,
                    "current_name": current_name,
                    "current_slug": current_slug,
                    "current_count": str(safe_int(target.get("count"))),
                }
            )
            actions.append(reslug)

    rebind = translation_gap_base_action(suggestion, "translation_gap_rebind", "rebind_translation")
    rebind.update(
        {
            "action_id": f"{suggestion.get('gap_id', 'gap')}-rebind-existing-{target.get('term_id', '')}",
            "source_term_id": target.get("term_id", ""),
            "source_ttid": target.get("term_taxonomy_id", ""),
            "source_trid": target.get("trid", ""),
            "source_lang": target.get("language_code", ""),
            "target_trid": suggestion.get("source_trid", ""),
            "target_lang": suggestion.get("missing_lang", ""),
            "target_name": suggestion.get("source_name", ""),
            "target_slug": suggestion.get("source_slug", ""),
            "target_count": suggestion.get("group_total_count", ""),
            "new_name": "",
            "new_slug": "",
            "current_name": current_name,
            "current_slug": current_slug,
            "current_count": str(safe_int(target.get("count"))),
        }
    )
    actions.append(rebind)
    return actions


def rationale_lookup(suggestion: dict[str, str]) -> dict[str, str]:
    try:
        rows = json.loads(suggestion.get("rationale_by_term_json", "[]"))
    except json.JSONDecodeError:
        rows = []
    lookup: dict[str, str] = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict):
                term_id = clean(row.get("term_id"))
                if term_id:
                    lookup[term_id] = normalize_ws(row.get("rationale"))
    return lookup


def decision_for_term(suggestion: dict[str, str], term_id: str) -> str:
    if not suggestion:
        return "missing"
    if term_id in set(pipe_list(suggestion.get("remove_term_ids"))):
        return "remove"
    if term_id in set(pipe_list(suggestion.get("keep_term_ids"))):
        return "keep"
    return "missing"


def load_suggestions_by_post(path: Path) -> dict[str, dict[str, str]]:
    return {clean(row.get("post_id")): row for row in csv_dicts(path) if clean(row.get("post_id"))}


def compare_model_suggestions(
    left_suggestions: dict[str, dict[str, str]],
    right_suggestions: dict[str, dict[str, str]],
    context_by_post: dict[str, dict[str, str]],
    tags_by_term: dict[str, dict[str, str]],
    left_label: str,
    right_label: str,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    rows: list[dict[str, object]] = []
    summary = Counter()
    post_ids = sorted(set(left_suggestions) | set(right_suggestions), key=lambda item: safe_int(item))
    for post_id in post_ids:
        post = context_by_post.get(post_id, {})
        left = left_suggestions.get(post_id, {})
        right = right_suggestions.get(post_id, {})
        if not left:
            summary["missing_left_posts"] += 1
        if not right:
            summary["missing_right_posts"] += 1
        current_ids = set(pipe_list(post.get("current_tag_ids")))
        current_ids |= set(pipe_list(left.get("current_tag_ids")))
        current_ids |= set(pipe_list(right.get("current_tag_ids")))
        protected_ids = set(pipe_list(post.get("project_protected_tag_ids")))
        proper_ids = set(pipe_list(post.get("proper_noun_tag_ids")))
        low_ids = set(pipe_list(post.get("low_count_tag_ids")))
        left_rationales = rationale_lookup(left)
        right_rationales = rationale_lookup(right)
        post_has_divergence = False
        for term_id in sorted(current_ids, key=lambda item: safe_int(item)):
            left_decision = decision_for_term(left, term_id)
            right_decision = decision_for_term(right, term_id)
            summary[f"{left_label}_{left_decision}"] += 1
            summary[f"{right_label}_{right_decision}"] += 1
            if left_decision == right_decision:
                continue
            post_has_divergence = True
            tag = tags_by_term.get(term_id, {})
            if left_decision == "remove" and right_decision == "keep":
                hint = f"Review manually; {left_label} is more aggressive."
            elif left_decision == "keep" and right_decision == "remove":
                hint = f"Review manually; {right_label} is more aggressive."
            else:
                hint = "Review manually; one model did not classify this term."
            if term_id in protected_ids:
                hint = "Do not approve removal automatically; project-protected tag."
            elif term_id in proper_ids:
                hint = "Review carefully; proper noun."
            rows.append(
                {
                    "post_id": post_id,
                    "post_language": post.get("post_language", ""),
                    "term_id": term_id,
                    "term_name": tag.get("name", ""),
                    "term_slug": tag.get("slug", ""),
                    "cluster_key": tag.get("cluster_key", ""),
                    "cluster_total_count": tag.get("cluster_total_count", ""),
                    "is_low_count": "1" if term_id in low_ids else "0",
                    "is_project_protected": "1" if term_id in protected_ids else "0",
                    "is_proper_noun": "1" if term_id in proper_ids else "0",
                    "left_label": left_label,
                    "left_decision": left_decision,
                    "left_confidence": left.get("confidence", ""),
                    "left_needs_editorial_review": left.get("needs_editorial_review", ""),
                    "left_validation_errors": left.get("validation_errors", ""),
                    "left_rationale": left_rationales.get(term_id, ""),
                    "right_label": right_label,
                    "right_decision": right_decision,
                    "right_confidence": right.get("confidence", ""),
                    "right_needs_editorial_review": right.get("needs_editorial_review", ""),
                    "right_validation_errors": right.get("validation_errors", ""),
                    "right_rationale": right_rationales.get(term_id, ""),
                    "review_hint": hint,
                }
            )
        summary["compared_posts"] += 1
        if post_has_divergence:
            summary["posts_with_divergence"] += 1
    summary["term_divergences"] = len(rows)
    summary["left_label"] = left_label
    summary["right_label"] = right_label
    return rows, dict(summary)


def build_review_rows(
    suggestions: list[dict[str, object]],
    context_by_post: dict[str, dict[str, str]],
    tags_by_term: dict[str, dict[str, str]],
) -> list[dict[str, object]]:
    review_rows: list[dict[str, object]] = []
    for raw_suggestion in suggestions:
        suggestion = {key: clean(value) for key, value in raw_suggestion.items()}
        post_id = suggestion.get("post_id", "")
        post = context_by_post.get(post_id, {})
        protected_ids = set(pipe_list(post.get("project_protected_tag_ids")))
        proper_ids = set(pipe_list(post.get("proper_noun_tag_ids")))
        low_ids = set(pipe_list(post.get("low_count_tag_ids")))
        rationales = rationale_lookup(suggestion)
        for term_id in pipe_list(suggestion.get("remove_term_ids")):
            tag = tags_by_term.get(term_id, {})
            is_protected = term_id in protected_ids
            flags = []
            if is_protected:
                flags.append("blocked_project_protected")
            if suggestion.get("validation_errors"):
                flags.append("response_validation_error")
            review_rows.append(
                {
                    "review_id": f"post-{post_id}-term-{term_id}-remove",
                    "post_id": post_id,
                    "post_language": post.get("post_language", suggestion.get("post_language", "")),
                    "post_status": post.get("post_status", ""),
                    "post_type": post.get("post_type", ""),
                    "term_id": term_id,
                    "term_taxonomy_id": tag.get("term_taxonomy_id", ""),
                    "term_name": tag.get("name", ""),
                    "term_slug": tag.get("slug", ""),
                    "cluster_key": tag.get("cluster_key", ""),
                    "cluster_total_count": tag.get("cluster_total_count", ""),
                    "exception_type": tag.get("exception_type", ""),
                    "is_low_count": "1" if term_id in low_ids else "0",
                    "is_project_protected": "1" if is_protected else "0",
                    "is_proper_noun": "1" if term_id in proper_ids else "0",
                    "confidence": suggestion.get("confidence", ""),
                    "needs_editorial_review": suggestion.get("needs_editorial_review", "1"),
                    "rationale": rationales.get(term_id, ""),
                    "review_status": "blocked" if is_protected else "needs_review",
                    "flags": "|".join(flags),
                    "cache_key": suggestion.get("cache_key", ""),
                }
            )
    return review_rows


def command_collect_results(args: argparse.Namespace) -> int:
    context_rows = csv_dicts(args.context)
    context_by_post = {clean(row.get("post_id")): row for row in context_rows}
    tags_by_term = load_tags_by_term(args.tags_enriched)
    suggestions: list[dict[str, object]] = []

    with args.batch_output.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            custom_id, response_body, wrapper_error = parse_batch_line(line)
            post_id = post_id_from_custom_id(custom_id)
            post = context_by_post.get(post_id)
            if not post:
                continue
            model_output: dict[str, object] | None = None
            if response_body and not wrapper_error:
                try:
                    model_output = parse_model_json(response_body)
                except (json.JSONDecodeError, RuntimeError, KeyError) as exc:
                    wrapper_error = f"parse_error:{type(exc).__name__}"
            suggestions.append(
                normalize_suggestion(
                    post,
                    model_output,
                    args.model,
                    wrapper_error,
                    cache_key=cache_key_from_custom_id(custom_id),
                )
            )

    review_rows = build_review_rows(suggestions, context_by_post, tags_by_term)
    write_csv(args.suggestions_output, SUGGESTION_FIELDS, suggestions)
    write_csv(args.review_output, REVIEW_FIELDS, review_rows)
    summary = {
        "suggestions": len(suggestions),
        "review_rows": len(review_rows),
        "blocked_review_rows": sum(1 for row in review_rows if row.get("review_status") == "blocked"),
        "validation_error_suggestions": sum(1 for row in suggestions if clean(row.get("validation_errors"))),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_collect_term_quality_results(args: argparse.Namespace) -> int:
    tags_by_term = load_tags_by_term(args.tags_enriched)
    rows: list[dict[str, object]] = []

    with args.batch_output.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            custom_id, response_body, wrapper_error = parse_batch_line(line)
            term_id = term_id_from_term_quality_custom_id(custom_id)
            tag = tags_by_term.get(term_id)
            if not tag:
                continue
            model_output: dict[str, object] | None = None
            if response_body and not wrapper_error:
                try:
                    model_output = parse_model_json(response_body)
                except (json.JSONDecodeError, RuntimeError, KeyError) as exc:
                    wrapper_error = f"parse_error:{type(exc).__name__}"
            rows.append(
                normalize_term_quality(
                    tag,
                    model_output,
                    args.model,
                    cache_key=term_quality_cache_key_from_custom_id(custom_id),
                    wrapper_error=wrapper_error,
                )
            )

    write_csv(args.output, TERM_QUALITY_FIELDS, rows)
    summary = {
        "term_quality_rows": len(rows),
        "validation_error_rows": sum(1 for row in rows if clean(row.get("validation_errors"))),
        "quality_labels": dict(Counter(clean(row.get("quality_label")) or "unknown" for row in rows)),
        "keep_biases": dict(Counter(clean(row.get("keep_bias")) or "unknown" for row in rows)),
        "prefer_remove_rows": sum(1 for row in rows if clean(row.get("keep_bias")) == "prefer_remove"),
        "needs_editorial_review_rows": sum(1 for row in rows if clean(row.get("needs_editorial_review")) == "1"),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_collect_tag_merge_results(args: argparse.Namespace) -> int:
    candidates = {clean(row.get("custom_id")): row for row in csv_dicts(args.candidates) if clean(row.get("custom_id"))}
    suggestions: list[dict[str, object]] = []

    with args.batch_output.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            custom_id, response_body, wrapper_error = parse_batch_line(line)
            candidate = candidates.get(custom_id)
            if not candidate:
                continue
            model_output: dict[str, object] | None = None
            if response_body and not wrapper_error:
                try:
                    model_output = parse_model_json(response_body)
                except (json.JSONDecodeError, RuntimeError, KeyError) as exc:
                    wrapper_error = f"parse_error:{type(exc).__name__}"
            suggestions.append(normalize_tag_merge_suggestion(candidate, model_output, args.model, wrapper_error))

    suggestion_rows = [{key: clean(value) for key, value in row.items()} for row in suggestions]
    actions = [
        tag_merge_action_from_suggestion(row)
        for row in suggestion_rows
        if row.get("decision") == "merge" and row.get("review_status") == "needs_review"
    ]
    redirects = []
    for row in suggestion_rows:
        if row.get("decision") != "merge" or row.get("review_status") != "needs_review":
            continue
        redirect = tag_merge_redirect_from_suggestion(row)
        if redirect:
            redirects.append(redirect)

    write_csv(args.suggestions_output, TAG_MERGE_SUGGESTION_FIELDS, suggestion_rows)
    write_csv(args.actions_output, pipeline.ACTION_FIELDS, actions)
    if args.redirects_output:
        write_csv(args.redirects_output, TAG_MERGE_REDIRECT_FIELDS, redirects)

    summary = {
        "suggestions": len(suggestions),
        "merge_recommendations": len(actions),
        "redirects": len(redirects),
        "validation_error_suggestions": sum(1 for row in suggestion_rows if clean(row.get("validation_errors"))),
        "decisions": dict(Counter(clean(row.get("decision")) or "unknown" for row in suggestion_rows)),
        "merge_types": dict(Counter(clean(row.get("merge_type")) or "unknown" for row in suggestion_rows)),
        "candidate_types": dict(Counter(clean(row.get("candidate_type")) or "unknown" for row in suggestion_rows)),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_collect_acronym_rename_results(args: argparse.Namespace) -> int:
    candidates = {clean(row.get("custom_id")): row for row in csv_dicts(args.candidates) if clean(row.get("custom_id"))}
    suggestions: list[dict[str, object]] = []

    with args.batch_output.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            custom_id, response_body, wrapper_error = parse_batch_line(line)
            candidate = candidates.get(custom_id)
            if not candidate:
                continue
            model_output: dict[str, object] | None = None
            if response_body and not wrapper_error:
                try:
                    model_output = parse_model_json(response_body)
                except (json.JSONDecodeError, RuntimeError, KeyError) as exc:
                    wrapper_error = f"parse_error:{type(exc).__name__}"
            suggestions.append(normalize_acronym_rename_suggestion(candidate, model_output, args.model, wrapper_error))

    suggestion_rows = [{key: clean(value) for key, value in row.items()} for row in suggestions]
    actions: list[dict[str, str]] = []
    redirects: list[dict[str, str]] = []
    for row in suggestion_rows:
        actions.extend(acronym_rename_actions_from_suggestion(row))
        redirect = acronym_redirect_from_suggestion(row)
        if redirect and row.get("decision") == "rename" and row.get("review_status") == "needs_review":
            redirects.append(redirect)

    write_csv(args.suggestions_output, ACRONYM_RENAME_SUGGESTION_FIELDS, suggestion_rows)
    write_csv(args.actions_output, pipeline.ACTION_FIELDS, actions)
    if args.redirects_output:
        write_csv(args.redirects_output, TAG_MERGE_REDIRECT_FIELDS, redirects)

    summary = {
        "suggestions": len(suggestions),
        "rename_recommendations": sum(1 for row in suggestion_rows if row.get("decision") == "rename"),
        "actions": len(actions),
        "redirects": len(redirects),
        "validation_error_suggestions": sum(1 for row in suggestion_rows if clean(row.get("validation_errors"))),
        "decisions": dict(Counter(clean(row.get("decision")) or "unknown" for row in suggestion_rows)),
        "candidate_reasons": dict(Counter(clean(row.get("candidate_reason")) or "unknown" for row in suggestion_rows)),
        "languages": dict(Counter(clean(row.get("language_code")) or "unknown" for row in suggestion_rows)),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_collect_language_rename_results(args: argparse.Namespace) -> int:
    candidates = {clean(row.get("custom_id")): row for row in csv_dicts(args.candidates) if clean(row.get("custom_id"))}
    suggestions: list[dict[str, object]] = []

    with args.batch_output.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            custom_id, response_body, wrapper_error = parse_batch_line(line)
            candidate = candidates.get(custom_id)
            if not candidate:
                continue
            model_output: dict[str, object] | None = None
            if response_body and not wrapper_error:
                try:
                    model_output = parse_model_json(response_body)
                except (json.JSONDecodeError, RuntimeError, KeyError) as exc:
                    wrapper_error = f"parse_error:{type(exc).__name__}"
            suggestions.append(normalize_language_rename_suggestion(candidate, model_output, args.model, wrapper_error))

    suggestion_rows = [{key: clean(value) for key, value in row.items()} for row in suggestions]
    actions: list[dict[str, str]] = []
    redirects: list[dict[str, str]] = []
    for row in suggestion_rows:
        actions.extend(language_rename_actions_from_suggestion(row))
        redirect = language_redirect_from_suggestion(row)
        if redirect and row.get("decision") == "rename" and row.get("review_status") == "needs_review":
            redirects.append(redirect)

    write_csv(args.suggestions_output, LANGUAGE_RENAME_SUGGESTION_FIELDS, suggestion_rows)
    write_csv(args.actions_output, pipeline.ACTION_FIELDS, actions)
    if args.redirects_output:
        write_csv(args.redirects_output, TAG_MERGE_REDIRECT_FIELDS, redirects)

    summary = {
        "suggestions": len(suggestions),
        "rename_recommendations": sum(1 for row in suggestion_rows if row.get("decision") == "rename"),
        "actions": len(actions),
        "redirects": len(redirects),
        "validation_error_suggestions": sum(1 for row in suggestion_rows if clean(row.get("validation_errors"))),
        "decisions": dict(Counter(clean(row.get("decision")) or "unknown" for row in suggestion_rows)),
        "detected_languages": dict(Counter(clean(row.get("detected_language")) or "unknown" for row in suggestion_rows)),
        "languages": dict(Counter(clean(row.get("language_code")) or "unknown" for row in suggestion_rows)),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_collect_translation_gap_results(args: argparse.Namespace) -> int:
    candidates = {clean(row.get("custom_id")): row for row in csv_dicts(args.candidates) if clean(row.get("custom_id"))}
    suggestions: list[dict[str, object]] = []

    with args.batch_output.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            custom_id, response_body, wrapper_error = parse_batch_line(line)
            candidate = candidates.get(custom_id)
            if not candidate:
                continue
            model_output: dict[str, object] | None = None
            if response_body and not wrapper_error:
                try:
                    model_output = parse_model_json(response_body)
                except (json.JSONDecodeError, RuntimeError, KeyError) as exc:
                    wrapper_error = f"parse_error:{type(exc).__name__}"
            suggestions.append(normalize_translation_gap_suggestion(candidate, model_output, args.model, wrapper_error))

    suggestion_rows = [{key: clean(value) for key, value in row.items()} for row in suggestions]
    actions: list[dict[str, str]] = []
    for row in suggestion_rows:
        actions.extend(translation_gap_actions_from_suggestion(row))

    write_csv(args.suggestions_output, TRANSLATION_GAP_SUGGESTION_FIELDS, suggestion_rows)
    write_csv(args.actions_output, pipeline.ACTION_FIELDS, actions)
    summary = {
        "suggestions": len(suggestions),
        "actions": len(actions),
        "validation_error_suggestions": sum(1 for row in suggestion_rows if clean(row.get("validation_errors"))),
        "decisions": dict(Counter(clean(row.get("decision")) or "unknown" for row in suggestion_rows)),
        "relationships": dict(Counter(clean(row.get("concept_relationship")) or "unknown" for row in suggestion_rows)),
        "languages": dict(Counter(clean(row.get("missing_lang")) or "unknown" for row in suggestion_rows)),
        "action_types": dict(Counter(clean(row.get("action_type")) or "unknown" for row in actions)),
        "priority_buckets": dict(Counter(clean(row.get("priority_bucket")) or "unknown" for row in suggestion_rows)),
    }
    if args.summary:
        write_json(args.summary, summary)
    return 0


def build_post_tag_actions(
    review_rows: list[dict[str, str]],
    context_by_post: dict[str, dict[str, str]],
    tags_by_term: dict[str, dict[str, str]],
) -> tuple[list[dict[str, object]], dict[str, object]]:
    actions: list[dict[str, object]] = []
    skipped = Counter()
    for row in review_rows:
        if clean(row.get("review_status")) != "approved":
            skipped["not_approved"] += 1
            continue
        post_id = clean(row.get("post_id"))
        term_id = clean(row.get("term_id"))
        post = context_by_post.get(post_id)
        tag = tags_by_term.get(term_id)
        if not post or not tag:
            skipped["missing_context"] += 1
            continue
        if post.get("eligibility_status") != "eligible":
            skipped["post_not_eligible"] += 1
            continue
        if term_id not in pipe_list(post.get("current_tag_ids")):
            skipped["term_not_on_post"] += 1
            continue
        if term_id in set(pipe_list(post.get("project_protected_tag_ids"))):
            skipped["project_protected"] += 1
            continue
        if boolish(post.get("has_external_post")) or boolish(post.get("has_anexos")):
            skipped["guarded_post"] += 1
            continue
        risk = "medium"
        if row.get("is_low_count") == "1":
            risk = "low"
        if row.get("is_proper_noun") == "1":
            risk = "high"
        actions.append(
            {
                "action_id": f"post-{post_id}-term-{term_id}-remove",
                "batch": "post_tag_remove_only",
                "action_type": "remove_tag_from_post",
                "risk": risk,
                "post_id": post_id,
                "post_language": post.get("post_language", ""),
                "post_status": post.get("post_status", ""),
                "post_type": post.get("post_type", ""),
                "source_term_id": term_id,
                "source_ttid": tag.get("term_taxonomy_id", ""),
                "source_trid": tag.get("trid", ""),
                "source_lang": tag.get("language_code", ""),
                "current_name": tag.get("name", ""),
                "current_slug": tag.get("slug", ""),
                "current_cluster": tag.get("cluster_key", ""),
                "current_cluster_total_count": tag.get("cluster_total_count", ""),
                "reason": row.get("rationale", ""),
                "confidence": row.get("confidence", ""),
                "review_status": "approved",
                "flags": row.get("flags", ""),
                "content_hash": post.get("content_hash", ""),
            }
        )
    return actions, {"actions": len(actions), "skipped": dict(skipped)}


def command_build_actions(args: argparse.Namespace) -> int:
    context_rows = csv_dicts(args.context)
    review_rows = csv_dicts(args.review)
    tags_by_term = load_tags_by_term(args.tags_enriched)
    context_by_post = {clean(row.get("post_id")): row for row in context_rows}
    actions, summary = build_post_tag_actions(review_rows, context_by_post, tags_by_term)
    write_csv(args.output, POST_TAG_ACTION_FIELDS, actions)
    if args.summary:
        write_json(args.summary, summary)
    return 0


def command_compare_suggestions(args: argparse.Namespace) -> int:
    context_rows = csv_dicts(args.context)
    context_by_post = {clean(row.get("post_id")): row for row in context_rows}
    tags_by_term = load_tags_by_term(args.tags_enriched)
    left = load_suggestions_by_post(args.left_suggestions)
    right = load_suggestions_by_post(args.right_suggestions)
    rows, summary = compare_model_suggestions(
        left,
        right,
        context_by_post,
        tags_by_term,
        left_label=args.left_label,
        right_label=args.right_label,
    )
    write_csv(args.output, MODEL_DIVERGENCE_FIELDS, rows)
    if args.summary:
        write_json(args.summary, summary)
    return 0


def api_json_request(method: str, url: str, api_key: str, payload: dict[str, object] | None = None) -> dict[str, object]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenAI API request failed with HTTP {exc.code}: {body}") from exc


def upload_batch_file(api_base: str, api_key: str, path: Path) -> dict[str, object]:
    boundary = "----post-tag-audit-" + uuid.uuid4().hex
    file_bytes = path.read_bytes()
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"purpose\"\r\n\r\nbatch\r\n".encode("utf-8"),
        (
            f"--{boundary}\r\n"
            f"Content-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
            "Content-Type: application/jsonl\r\n\r\n"
        ).encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    request = urllib.request.Request(
        api_base.rstrip("/") + "/files",
        data=b"".join(parts),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenAI file upload failed with HTTP {exc.code}: {body}") from exc


def command_submit_batch(args: argparse.Namespace) -> int:
    api_key = os.environ.get(args.api_key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"Missing API key in environment variable: {args.api_key_env}")
    uploaded = upload_batch_file(args.api_base, api_key, args.requests)
    file_id = clean(uploaded.get("id"))
    batch = api_json_request(
        "POST",
        args.api_base.rstrip("/") + "/batches",
        api_key,
        {
            "input_file_id": file_id,
            "endpoint": "/v1/responses",
            "completion_window": "24h",
        },
    )
    if args.output:
        write_json(args.output, batch)
    else:
        print(json.dumps(batch, ensure_ascii=False, indent=2))
    return 0


def command_download_batch(args: argparse.Namespace) -> int:
    api_key = os.environ.get(args.api_key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"Missing API key in environment variable: {args.api_key_env}")
    batch = api_json_request("GET", args.api_base.rstrip("/") + f"/batches/{args.batch_id}", api_key)
    output_file_id = clean(batch.get("output_file_id"))
    if not output_file_id:
        if args.metadata_output:
            write_json(args.metadata_output, batch)
        raise RuntimeError(f"Batch {args.batch_id} has no output_file_id yet; status={batch.get('status')}")
    download_batch_output(args.api_base, api_key, output_file_id, args.output)
    if args.metadata_output:
        write_json(args.metadata_output, batch)
    return 0


def download_batch_output(api_base: str, api_key: str, output_file_id: str, output: Path) -> None:
    request = urllib.request.Request(
        api_base.rstrip("/") + f"/files/{output_file_id}/content",
        headers={"Authorization": f"Bearer {api_key}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(response.read())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenAI batch output download failed with HTTP {exc.code}: {body}") from exc


def batch_progress_line(batch: dict[str, object]) -> str:
    status = clean(batch.get("status")) or "unknown"
    counts = batch.get("request_counts")
    completed = failed = total = 0
    if isinstance(counts, dict):
        completed = safe_int(counts.get("completed"))
        failed = safe_int(counts.get("failed"))
        total = safe_int(counts.get("total"))
    done = completed + failed
    width = 28
    if total > 0:
        filled = min(width, int(width * done / total))
        bar = "#" * filled + "-" * (width - filled)
        percent = int(100 * done / total)
        progress = f"[{bar}] {percent:3d}% {done}/{total} done, {failed} failed"
    else:
        progress = "[waiting for request counts]"
    return f"status={status} {progress}"


def command_wait_batch(args: argparse.Namespace) -> int:
    api_key = os.environ.get(args.api_key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"Missing API key in environment variable: {args.api_key_env}")

    terminal_statuses = {"completed", "failed", "expired", "cancelled"}
    started = time.monotonic()
    last_line_length = 0
    batch: dict[str, object] = {}
    while True:
        batch = api_json_request("GET", args.api_base.rstrip("/") + f"/batches/{args.batch_id}", api_key)
        line = batch_progress_line(batch)
        padding = " " * max(0, last_line_length - len(line))
        print("\r" + line + padding, end="", flush=True)
        last_line_length = len(line)

        status = clean(batch.get("status"))
        if status in terminal_statuses:
            print()
            break
        if args.timeout_seconds and time.monotonic() - started >= args.timeout_seconds:
            print()
            if args.metadata_output:
                write_json(args.metadata_output, batch)
            raise RuntimeError(f"Timed out waiting for batch {args.batch_id}; latest {line}")
        time.sleep(args.poll_interval)

    if args.metadata_output:
        write_json(args.metadata_output, batch)
    if clean(batch.get("status")) != "completed":
        raise RuntimeError(f"Batch {args.batch_id} ended with status={batch.get('status')}")

    output_file_id = clean(batch.get("output_file_id"))
    if not output_file_id:
        raise RuntimeError(f"Batch {args.batch_id} completed without output_file_id")
    download_batch_output(args.api_base, api_key, output_file_id, args.output)
    print(f"Downloaded output to {args.output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build and review a remove-only post/tag relevance audit.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare-context", help="Join exported post context with enriched tag metadata.")
    prepare.add_argument("--post-export", type=Path, required=True)
    prepare.add_argument("--tags-enriched", type=Path, required=True)
    prepare.add_argument("--output", type=Path, required=True)
    prepare.add_argument("--summary", type=Path)
    prepare.add_argument("--model", default=DEFAULT_MODEL)
    prepare.add_argument("--mode", default=DEFAULT_MODE, choices=[DEFAULT_MODE])
    prepare.add_argument("--project-clusters")
    prepare.add_argument("--anexos-clusters")
    prepare.set_defaults(func=command_prepare_context)

    build = subparsers.add_parser("build-requests", help="Create Batch API JSONL requests for the pilot.")
    build.add_argument("--context", type=Path, required=True)
    build.add_argument("--tags-enriched", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--summary", type=Path)
    build.add_argument("--cache", type=Path)
    build.add_argument("--limit", type=int, default=200)
    build.add_argument("--model", default=DEFAULT_MODEL)
    build.add_argument("--prompt-policy", default=DEFAULT_PROMPT_POLICY, choices=PROMPT_POLICIES)
    build.add_argument("--term-quality-priors", type=Path)
    build.set_defaults(func=command_build_requests)

    term_quality_build = subparsers.add_parser(
        "build-term-quality-requests",
        help="Create Batch API JSONL requests that classify intrinsic tag quality with a cheap model.",
    )
    term_quality_build.add_argument("--context", type=Path, required=True)
    term_quality_build.add_argument("--tags-enriched", type=Path, required=True)
    term_quality_build.add_argument("--output", type=Path, required=True)
    term_quality_build.add_argument("--summary", type=Path)
    term_quality_build.add_argument("--cache", type=Path)
    term_quality_build.add_argument("--limit", type=int, default=200)
    term_quality_build.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    term_quality_build.set_defaults(func=command_build_term_quality_requests)

    tag_merge_build = subparsers.add_parser(
        "build-tag-merge-requests",
        help="Create Batch API JSONL requests that validate singular/plural and semantic tag merges.",
    )
    tag_merge_build.add_argument("--tags-enriched", type=Path, required=True)
    tag_merge_build.add_argument("--requests-output", type=Path, required=True)
    tag_merge_build.add_argument("--candidates-output", type=Path, required=True)
    tag_merge_build.add_argument("--summary", type=Path)
    tag_merge_build.add_argument("--cache", type=Path)
    tag_merge_build.add_argument("--limit", type=int, default=1000)
    tag_merge_build.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    tag_merge_build.add_argument("--project-clusters")
    tag_merge_build.add_argument("--max-source-cluster-count", type=int, default=5)
    tag_merge_build.add_argument("--min-target-count", type=int, default=5)
    tag_merge_build.add_argument("--min-lexical-score", type=float, default=0.68)
    tag_merge_build.add_argument("--max-candidates-per-source", type=int, default=4)
    tag_merge_build.add_argument("--no-all-singular-plural", action="store_true")
    tag_merge_build.add_argument(
        "--include-semantic-near",
        action="store_true",
        help="Also generate conservative semantic-near candidates. Disabled by default for safety.",
    )
    tag_merge_build.add_argument(
        "--no-semantic-near",
        action="store_true",
        help="Deprecated safety alias; semantic-near candidates are already disabled unless --include-semantic-near is passed.",
    )
    tag_merge_build.add_argument(
        "--blocked-actions",
        type=Path,
        action="append",
        help="CSV of already approved tag actions; delete/merge sources in this file are excluded from merge candidates.",
    )
    tag_merge_build.set_defaults(func=command_build_tag_merge_requests)

    acronym_build = subparsers.add_parser(
        "build-acronym-rename-requests",
        help="Create Batch API JSONL requests that suggest clearer acronym tag names from post context.",
    )
    acronym_build.add_argument("--tags-enriched", type=Path, required=True)
    acronym_build.add_argument("--context", type=Path, required=True)
    acronym_build.add_argument("--requests-output", type=Path, required=True)
    acronym_build.add_argument("--candidates-output", type=Path, required=True)
    acronym_build.add_argument("--summary", type=Path)
    acronym_build.add_argument("--cache", type=Path)
    acronym_build.add_argument("--limit", type=int, default=400)
    acronym_build.add_argument("--evidence-posts", type=int, default=4)
    acronym_build.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    acronym_build.set_defaults(func=command_build_acronym_rename_requests)

    language_build = subparsers.add_parser(
        "build-language-rename-requests",
        help="Create Batch API JSONL requests that find tags written in the wrong language for their WPML language.",
    )
    language_build.add_argument("--tags-enriched", type=Path, required=True)
    language_build.add_argument("--context", type=Path, required=True)
    language_build.add_argument("--requests-output", type=Path, required=True)
    language_build.add_argument("--candidates-output", type=Path, required=True)
    language_build.add_argument("--summary", type=Path)
    language_build.add_argument("--cache", type=Path)
    language_build.add_argument("--limit", type=int, default=0)
    language_build.add_argument("--evidence-posts", type=int, default=3)
    language_build.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    language_build.add_argument("--project-clusters")
    language_build.add_argument("--include-protected-names", action="store_true")
    language_build.add_argument("--include-unused", action="store_true")
    language_build.set_defaults(func=command_build_language_rename_requests)

    gap_context = subparsers.add_parser(
        "build-translation-gap-context",
        help="Build context rows for incomplete WPML tag translation groups.",
    )
    gap_context.add_argument("--tags-enriched", type=Path, required=True)
    gap_context.add_argument("--context", type=Path)
    gap_context.add_argument("--holdback-actions", type=Path)
    gap_context.add_argument("--output", type=Path, required=True)
    gap_context.add_argument("--summary", type=Path)
    gap_context.add_argument("--limit", type=int, default=0)
    gap_context.add_argument("--evidence-posts", type=int, default=4)
    gap_context.add_argument("--evidence-summary-chars", type=int, default=450)
    gap_context.add_argument("--evidence-opening-chars", type=int, default=900)
    gap_context.add_argument("--max-candidates", type=int, default=8)
    gap_context.add_argument("--include-zero-usage", action="store_true")
    gap_context.set_defaults(func=command_build_translation_gap_context)

    gap_build = subparsers.add_parser(
        "build-translation-gap-requests",
        help="Create Batch API JSONL requests that resolve incomplete WPML translation groups.",
    )
    gap_build.add_argument("--context", type=Path, required=True)
    gap_build.add_argument("--requests-output", type=Path, required=True)
    gap_build.add_argument("--candidates-output", type=Path, required=True)
    gap_build.add_argument("--summary", type=Path)
    gap_build.add_argument("--cache", type=Path)
    gap_build.add_argument("--limit", type=int, default=0)
    gap_build.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    gap_build.add_argument(
        "--completion-policy",
        choices=["conservative", "complete-tail"],
        default="conservative",
        help="Use conservative review defaults or a more aggressive low-usage tail completion policy.",
    )
    gap_build.set_defaults(func=command_build_translation_gap_requests)

    collect = subparsers.add_parser("collect-results", help="Validate Batch API output and build review CSVs.")
    collect.add_argument("--context", type=Path, required=True)
    collect.add_argument("--tags-enriched", type=Path, required=True)
    collect.add_argument("--batch-output", type=Path, required=True)
    collect.add_argument("--suggestions-output", type=Path, required=True)
    collect.add_argument("--review-output", type=Path, required=True)
    collect.add_argument("--summary", type=Path)
    collect.add_argument("--model", default=DEFAULT_MODEL)
    collect.set_defaults(func=command_collect_results)

    term_quality_collect = subparsers.add_parser(
        "collect-term-quality-results",
        help="Validate Batch API output from build-term-quality-requests and write term quality priors.",
    )
    term_quality_collect.add_argument("--tags-enriched", type=Path, required=True)
    term_quality_collect.add_argument("--batch-output", type=Path, required=True)
    term_quality_collect.add_argument("--output", type=Path, required=True)
    term_quality_collect.add_argument("--summary", type=Path)
    term_quality_collect.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    term_quality_collect.set_defaults(func=command_collect_term_quality_results)

    tag_merge_collect = subparsers.add_parser(
        "collect-tag-merge-results",
        help="Validate Batch API output from build-tag-merge-requests and write reviewable merge actions.",
    )
    tag_merge_collect.add_argument("--candidates", type=Path, required=True)
    tag_merge_collect.add_argument("--batch-output", type=Path, required=True)
    tag_merge_collect.add_argument("--suggestions-output", type=Path, required=True)
    tag_merge_collect.add_argument("--actions-output", type=Path, required=True)
    tag_merge_collect.add_argument("--redirects-output", type=Path)
    tag_merge_collect.add_argument("--summary", type=Path)
    tag_merge_collect.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    tag_merge_collect.set_defaults(func=command_collect_tag_merge_results)

    acronym_collect = subparsers.add_parser(
        "collect-acronym-rename-results",
        help="Validate Batch API output from build-acronym-rename-requests and write reviewable rename actions.",
    )
    acronym_collect.add_argument("--candidates", type=Path, required=True)
    acronym_collect.add_argument("--batch-output", type=Path, required=True)
    acronym_collect.add_argument("--suggestions-output", type=Path, required=True)
    acronym_collect.add_argument("--actions-output", type=Path, required=True)
    acronym_collect.add_argument("--redirects-output", type=Path)
    acronym_collect.add_argument("--summary", type=Path)
    acronym_collect.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    acronym_collect.set_defaults(func=command_collect_acronym_rename_results)

    language_collect = subparsers.add_parser(
        "collect-language-rename-results",
        help="Validate Batch API output from build-language-rename-requests and write reviewable rename actions.",
    )
    language_collect.add_argument("--candidates", type=Path, required=True)
    language_collect.add_argument("--batch-output", type=Path, required=True)
    language_collect.add_argument("--suggestions-output", type=Path, required=True)
    language_collect.add_argument("--actions-output", type=Path, required=True)
    language_collect.add_argument("--redirects-output", type=Path)
    language_collect.add_argument("--summary", type=Path)
    language_collect.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    language_collect.set_defaults(func=command_collect_language_rename_results)

    gap_collect = subparsers.add_parser(
        "collect-translation-gap-results",
        help="Validate Batch API output from build-translation-gap-requests and write reviewable WPML gap actions.",
    )
    gap_collect.add_argument("--candidates", type=Path, required=True)
    gap_collect.add_argument("--batch-output", type=Path, required=True)
    gap_collect.add_argument("--suggestions-output", type=Path, required=True)
    gap_collect.add_argument("--actions-output", type=Path, required=True)
    gap_collect.add_argument("--summary", type=Path)
    gap_collect.add_argument("--model", default=DEFAULT_TERM_QUALITY_MODEL)
    gap_collect.set_defaults(func=command_collect_translation_gap_results)

    actions = subparsers.add_parser("build-actions", help="Build approved post/tag removal actions from reviewed rows.")
    actions.add_argument("--context", type=Path, required=True)
    actions.add_argument("--tags-enriched", type=Path, required=True)
    actions.add_argument("--review", type=Path, required=True)
    actions.add_argument("--output", type=Path, required=True)
    actions.add_argument("--summary", type=Path)
    actions.set_defaults(func=command_build_actions)

    compare = subparsers.add_parser("compare-suggestions", help="Compare two model suggestion CSVs and report term-level divergences.")
    compare.add_argument("--context", type=Path, required=True)
    compare.add_argument("--tags-enriched", type=Path, required=True)
    compare.add_argument("--left-suggestions", type=Path, required=True)
    compare.add_argument("--right-suggestions", type=Path, required=True)
    compare.add_argument("--left-label", default="left")
    compare.add_argument("--right-label", default="right")
    compare.add_argument("--output", type=Path, required=True)
    compare.add_argument("--summary", type=Path)
    compare.set_defaults(func=command_compare_suggestions)

    submit = subparsers.add_parser("submit-batch", help="Upload request JSONL and create an OpenAI Batch job.")
    submit.add_argument("--requests", type=Path, required=True)
    submit.add_argument("--output", type=Path)
    submit.add_argument("--api-key-env", default="OPENAI_API_KEY")
    submit.add_argument("--api-base", default=DEFAULT_API_BASE)
    submit.set_defaults(func=command_submit_batch)

    download = subparsers.add_parser("download-batch", help="Download completed OpenAI Batch output JSONL.")
    download.add_argument("--batch-id", required=True)
    download.add_argument("--output", type=Path, required=True)
    download.add_argument("--metadata-output", type=Path)
    download.add_argument("--api-key-env", default="OPENAI_API_KEY")
    download.add_argument("--api-base", default=DEFAULT_API_BASE)
    download.set_defaults(func=command_download_batch)

    wait = subparsers.add_parser("wait-batch", help="Poll an OpenAI Batch job until it completes, then download output.")
    wait.add_argument("--batch-id", required=True)
    wait.add_argument("--output", type=Path, required=True)
    wait.add_argument("--metadata-output", type=Path)
    wait.add_argument("--api-key-env", default="OPENAI_API_KEY")
    wait.add_argument("--api-base", default=DEFAULT_API_BASE)
    wait.add_argument("--poll-interval", type=int, default=30)
    wait.add_argument("--timeout-seconds", type=int, default=0)
    wait.set_defaults(func=command_wait_batch)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        raise SystemExit(1)
