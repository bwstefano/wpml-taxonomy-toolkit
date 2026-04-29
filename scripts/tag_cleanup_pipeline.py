#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable

TARGET_LANGS = ("pt", "en", "es")
ALL_LANGS = TARGET_LANGS + ("pt-pt",)
DEFAULT_WPML_SAME_SLUG_SUPPORTED = True
DEFAULT_HUNSPELL_DICTIONARIES = {
    "pt": "pt_BR",
    "en": "en_US",
    "es": "es_ES",
}
DEFAULT_OPENAI_MODEL = "gpt-5.4"
DEFAULT_OPENAI_API_URL = "https://api.openai.com/v1/responses"
MANUAL_REVIEW_STATUSES = {"approved", "rejected", "needs_review"}
STOPWORDS = {
    "a",
    "an",
    "and",
    "ao",
    "aos",
    "as",
    "at",
    "by",
    "da",
    "das",
    "de",
    "del",
    "des",
    "do",
    "dos",
    "e",
    "el",
    "en",
    "for",
    "la",
    "las",
    "los",
    "na",
    "nas",
    "no",
    "nos",
    "o",
    "of",
    "os",
    "para",
    "por",
    "the",
    "uma",
    "um",
    "un",
    "una",
    "y",
}
PHRASE_STARTERS = {
    "a",
    "afirma",
    "antes",
    "as",
    "e",
    "ela",
    "ele",
    "em",
    "explica",
    "na",
    "no",
    "o",
    "os",
    "para",
    "que",
    "registrou-se",
    "se",
}
EXPORT_FIELDS = [
    "trid",
    "language_code",
    "source_language_code",
    "term_id",
    "term_taxonomy_id",
    "name",
    "slug",
    "count",
    "object_ids",
    "post_statuses",
    "last_used_at",
    "archive_url",
    "data_source",
]
ACTION_FIELDS = [
    "action_id",
    "batch",
    "action_type",
    "risk",
    "source_term_id",
    "source_ttid",
    "source_trid",
    "source_lang",
    "target_cluster",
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
    "review_status",
    "flags",
    "current_name",
    "current_slug",
    "current_count",
]
DECISION_FIELDS = [
    "action_id",
    "review_status",
    "notes",
    "action_type",
    "risk",
    "batch",
    "source_term_id",
    "source_ttid",
    "source_trid",
    "source_lang",
    "target_cluster",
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
    "flags",
    "current_name",
    "current_slug",
    "current_count",
]
SUMMARY_FIELDS = [
    "rows",
    "clusters",
    "actions",
    "review_required",
    "delete_actions",
    "merge_actions",
    "rename_actions",
    "reslug_actions",
    "create_translation_actions",
    "legacy_ptpt_actions",
]
SPELLCHECK_FIELDS = [
    "term_id",
    "language_code",
    "current_name",
    "suggested_name",
    "corrected_tokens",
    "provider",
    "confidence",
    "review_required",
    "reason",
]
TRANSLATION_FIELDS = [
    "cluster_key",
    "source_term_id",
    "source_lang",
    "source_name",
    "pt_name",
    "en_name",
    "es_name",
    "exception_type",
    "provider",
    "model",
    "confidence",
    "review_required",
    "notes",
]


def clean_value(value: str | None) -> str:
    if value is None:
        return ""
    value = value.strip()
    if value.upper() == "NULL":
        return ""
    return value


def safe_int(value: str | None) -> int:
    value = clean_value(value)
    if not value:
        return 0
    try:
        return int(value)
    except ValueError:
        return 0


def normalize_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def lower_ascii(value: str) -> str:
    return strip_accents(value).lower()


def slugify(value: str) -> str:
    value = lower_ascii(value)
    value = value.replace("&", " e ")
    value = re.sub(r"#+", " ", value)
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = re.sub(r"-{2,}", "-", value)
    return value.strip("-")


def normalize_name_key(value: str, remove_stopwords: bool = False) -> str:
    value = lower_ascii(normalize_whitespace(value))
    value = re.sub(r"#+", " ", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    tokens = [token for token in value.split() if token]
    if remove_stopwords:
        tokens = [token for token in tokens if token not in STOPWORDS]
    return " ".join(tokens)


def normalize_slug_key(value: str) -> str:
    return slugify(value).replace("-", " ")


def command_exists(command: str) -> bool:
    return bool(shutil.which(command))


def parse_bool_arg(value: object, default: bool = DEFAULT_WPML_SAME_SLUG_SUPPORTED) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def has_numeric_slug_suffix(slug: str) -> bool:
    return bool(re.search(r"-\d+$", slug or ""))


def has_lang_slug_suffix(slug: str) -> bool:
    return bool(re.search(r"(?:^|-)(" + "|".join(ALL_LANGS) + r")(?:-|$)", slug or ""))


def usage_bucket(count: int) -> str:
    if count == 0:
        return "0"
    if count == 1:
        return "1"
    if count == 2:
        return "2"
    if count == 3:
        return "3"
    if count <= 5:
        return "4-5"
    if count <= 10:
        return "6-10"
    return "11+"


def object_ids_count(value: str | None) -> int:
    return len([item for item in (value or "").split("|") if item.strip()])


def row_usage_count(row: dict[str, str]) -> int:
    return max(safe_int(row.get("count")), object_ids_count(row.get("object_ids")))


def wpml_group_key(row: dict[str, str]) -> str:
    return clean_value(row.get("trid")) or f"term-{clean_value(row.get('term_id'))}"


def looks_phrase_like(name: str) -> bool:
    candidate = normalize_whitespace(name)
    if not candidate:
        return False
    lowered = lower_ascii(candidate)
    words = lowered.split()
    if len(candidate) > 60 or len(words) >= 6:
        return True
    if any(mark in candidate for mark in ('"', "“", "”", ".", ";", ":", "?", "!")):
        return True
    if words and words[0] in PHRASE_STARTERS and len(words) >= 3:
        return True
    return False


def guess_exception_type(name: str) -> str:
    name = normalize_whitespace(name)
    if not name:
        return ""
    if name.startswith("#"):
        return "hashtag"
    if re.fullmatch(r"[A-Z0-9][A-Z0-9\-/ ]{1,12}", name):
        return "acronym"
    if re.fullmatch(r"[A-Z][A-Za-z0-9]+(?: [A-Z][A-Za-z0-9]+){1,3}", strip_accents(name)):
        return "proper_noun"
    return ""


def is_exception(entry: dict[str, str], row: dict[str, str]) -> bool:
    return bool(entry.get("_exception_type") or entry.get("exception_type") or row.get("_exception_type") or row.get("exception_type"))


def parse_pipe_list(value: str) -> list[str]:
    return [chunk for chunk in clean_value(value).split("|") if chunk]


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_nonempty_lines(path: Path | None) -> set[str]:
    if path is None or not path.exists():
        return set()
    return {
        normalize_whitespace(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if normalize_whitespace(line) and not normalize_whitespace(line).startswith("#")
    }


def write_csv(path: Path, fieldnames: list[str], rows: Iterable[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


class ProgressReporter:
    def __init__(self, enabled: bool | None = None) -> None:
        self.enabled = sys.stderr.isatty() if enabled is None else enabled
        self.interactive = sys.stderr.isatty()
        self._open_bar = False

    def step(self, message: str) -> None:
        if not self.enabled:
            return
        if self._open_bar:
            print(file=sys.stderr, flush=True)
            self._open_bar = False
        print(message, file=sys.stderr, flush=True)

    def update(self, label: str, current: int, total: int, detail: str = "") -> None:
        if not self.enabled:
            return
        total = max(total, 0)
        current = max(0, min(current, total)) if total else max(0, current)
        if total:
            width = 24
            filled = int(width * current / total)
            bar = "#" * filled + "-" * (width - filled)
            line = f"{label} [{bar}] {current}/{total}"
        else:
            line = f"{label} {current}"
        if detail:
            line = f"{line} {detail}"

        if self.interactive:
            end = "\n" if total and current >= total else "\r"
            print(f"\r{line}", file=sys.stderr, end=end, flush=True)
            self._open_bar = not (total and current >= total)
            return

        print(line, file=sys.stderr, flush=True)


def progress_from_args(args: argparse.Namespace) -> ProgressReporter:
    return ProgressReporter(getattr(args, "progress", None))


def add_progress_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--progress",
        dest="progress",
        action="store_true",
        default=None,
        help="Show step and progress output on stderr. Defaults to on when stderr is a terminal.",
    )
    parser.add_argument(
        "--no-progress",
        dest="progress",
        action="store_false",
        help="Disable progress output.",
    )


def extract_output_text(response_payload: dict[str, object]) -> str:
    output_text = response_payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text
    chunks: list[str] = []
    for item in response_payload.get("output", []):
        if not isinstance(item, dict):
            continue
        for content in item.get("content", []):
            if not isinstance(content, dict):
                continue
            if content.get("type") == "refusal":
                raise RuntimeError(f"OpenAI refused the translation request: {content.get('refusal', '')}")
            if content.get("type") == "output_text" and isinstance(content.get("text"), str):
                chunks.append(content["text"])
    if chunks:
        return "".join(chunks)
    raise RuntimeError("OpenAI response did not contain structured output text.")


def tokenize_for_spellcheck(value: str) -> list[str]:
    return re.findall(r"[A-Za-zÀ-ÿ0-9]+(?:[-'][A-Za-zÀ-ÿ0-9]+)*", value or "")


def is_spellcheck_exempt_token(token: str, whitelist: set[str], lowercase_whitelist: set[str] | None = None) -> bool:
    normalized = normalize_whitespace(token)
    if not normalized:
        return True
    lowercase_whitelist = lowercase_whitelist or {lower_ascii(item) for item in whitelist}
    if normalized in whitelist or lower_ascii(normalized) in lowercase_whitelist:
        return True
    if normalized.startswith("#"):
        return True
    if normalized.isdigit():
        return True
    if re.fullmatch(r"[A-Z0-9]{2,}", normalized):
        return True
    return False


class HunspellChecker:
    def __init__(self, command: str = "hunspell", dictionaries: dict[str, str] | None = None, timeout: int = 60) -> None:
        self.command = command
        self.dictionaries = dictionaries or dict(DEFAULT_HUNSPELL_DICTIONARIES)
        self.timeout = timeout

    def available(self) -> bool:
        return command_exists(self.command)

    def check_tokens(self, language_code: str, tokens: list[str]) -> dict[str, dict[str, object]]:
        if not tokens:
            return {}
        dictionary = self.dictionaries.get(language_code)
        if not dictionary:
            return {}
        if not self.available():
            raise RuntimeError(f"Hunspell command not found: {self.command}")

        completed = subprocess.run(
            [self.command, "-d", dictionary, "-a"],
            input="\n".join(tokens) + "\n",
            capture_output=True,
            encoding="utf-8",
            timeout=self.timeout,
            check=False,
        )
        if completed.returncode not in (0, 1):
            raise RuntimeError(completed.stderr.strip() or f"Hunspell exited with code {completed.returncode}.")

        raw_lines = completed.stdout.splitlines()
        lines: list[str] = []
        for line in raw_lines:
            if not line.strip():
                continue
            if line.startswith("@(#)"):
                continue
            lines.append(line)

        if len(lines) < len(tokens):
            lines.extend(["#"] * (len(tokens) - len(lines)))

        results: dict[str, dict[str, object]] = {}
        for token, line in zip(tokens, lines):
            stripped = line.strip()
            if stripped.startswith(("*", "+", "-")):
                results[token] = {"correct": True, "suggestions": []}
                continue
            if stripped.startswith("&"):
                parts = stripped.split(":", 1)
                suggestions = []
                if len(parts) == 2:
                    suggestions = [normalize_whitespace(chunk) for chunk in parts[1].split(",") if normalize_whitespace(chunk)]
                results[token] = {"correct": False, "suggestions": suggestions}
                continue
            if stripped.startswith("#"):
                results[token] = {"correct": False, "suggestions": []}
                continue
            results[token] = {"correct": True, "suggestions": []}
        return results


class OpenAITranslationProvider:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_OPENAI_MODEL,
        api_url: str = DEFAULT_OPENAI_API_URL,
        timeout: int = 180,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.api_url = api_url
        self.timeout = timeout

    def translate_batch(self, items: list[dict[str, str]]) -> list[dict[str, str]]:
        developer_instructions = (
            "You normalize WordPress news-site tags for Brazilian Portuguese, English, and Spanish. "
            "Translate concise topic labels faithfully. Preserve proper nouns, organizations, peoples, hashtags, acronyms, and place names when they should stay unchanged. "
            "Return concise tag labels, never sentences, and avoid explanatory prose in the labels."
        )
        schema = {
            "type": "object",
            "properties": {
                "suggestions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "cluster_key": {"type": "string"},
                            "pt_name": {"type": "string"},
                            "en_name": {"type": "string"},
                            "es_name": {"type": "string"},
                            "exception_type": {"type": "string"},
                            "confidence": {"type": "number"},
                            "review_required": {"type": "boolean"},
                            "notes": {"type": "string"},
                        },
                        "required": [
                            "cluster_key",
                            "pt_name",
                            "en_name",
                            "es_name",
                            "exception_type",
                            "confidence",
                            "review_required",
                            "notes",
                        ],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["suggestions"],
            "additionalProperties": False,
        }
        payload = {
            "model": self.model,
            "input": [
                {"role": "developer", "content": developer_instructions},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": (
                                "Translate and normalize the following tag clusters. "
                                "Use the existing forms as hints, but prefer natural editorial terms in each language. "
                                "Return JSON only.\n"
                                + json.dumps(items, ensure_ascii=False)
                            ),
                        }
                    ],
                },
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "tag_translation_batch",
                    "strict": True,
                    "schema": schema,
                }
            },
        }

        request = urllib.request.Request(
            self.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                response_payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"OpenAI API request failed with HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"OpenAI API request failed: {exc}") from exc

        parsed = json.loads(extract_output_text(response_payload))
        suggestions = parsed.get("suggestions", [])
        if not isinstance(suggestions, list):
            raise RuntimeError("OpenAI structured output did not contain a suggestions array.")
        normalized: list[dict[str, str]] = []
        for row in suggestions:
            if not isinstance(row, dict):
                continue
            normalized.append(
                {
                    "cluster_key": clean_value(str(row.get("cluster_key", ""))),
                    "pt_name": normalize_whitespace(str(row.get("pt_name", ""))),
                    "en_name": normalize_whitespace(str(row.get("en_name", ""))),
                    "es_name": normalize_whitespace(str(row.get("es_name", ""))),
                    "exception_type": clean_value(str(row.get("exception_type", ""))),
                    "confidence": str(row.get("confidence", "")),
                    "review_required": "1" if row.get("review_required") else "0",
                    "notes": normalize_whitespace(str(row.get("notes", ""))),
                }
            )
        return normalized


def prepare_export_rows(rows: list[dict[str, str]], data_source: str) -> list[dict[str, str]]:
    prepared: list[dict[str, str]] = []
    for row in rows:
        prepared.append(
            {
                "trid": clean_value(row.get("trid")),
                "language_code": clean_value(row.get("language_code")),
                "source_language_code": clean_value(row.get("source_language_code")),
                "term_id": clean_value(row.get("term_id")),
                "term_taxonomy_id": clean_value(row.get("term_taxonomy_id")),
                "name": normalize_whitespace(row.get("name", "")),
                "slug": clean_value(row.get("slug")),
                "count": str(safe_int(row.get("count"))),
                "object_ids": clean_value(row.get("object_ids")),
                "post_statuses": clean_value(row.get("post_statuses")),
                "last_used_at": clean_value(row.get("last_used_at")),
                "archive_url": clean_value(row.get("archive_url")),
                "data_source": clean_value(row.get("data_source")) or data_source,
            }
        )
    return prepared


def load_glossary(path: Path | None) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    if path is None or not path.exists():
        return {}, {}
    by_cluster: dict[str, dict[str, str]] = {}
    canonical_lookup: dict[str, str] = {}
    canonical_conflicts: set[str] = set()
    alias_candidates: dict[str, set[str]] = defaultdict(set)

    def register_canonical(value: str, cluster_key: str) -> None:
        for normalized_value in (normalize_name_key(value), normalize_slug_key(value)):
            if not normalized_value:
                continue
            existing = canonical_lookup.get(normalized_value)
            if existing and existing != cluster_key:
                canonical_conflicts.add(normalized_value)
                continue
            canonical_lookup[normalized_value] = cluster_key

    def register_alias(value: str, cluster_key: str) -> None:
        for normalized_value in (normalize_name_key(value), normalize_slug_key(value)):
            if normalized_value:
                alias_candidates[normalized_value].add(cluster_key)

    for row in load_csv(path):
        cluster_key = clean_value(row.get("cluster_key"))
        if not cluster_key:
            continue
        normalized = {key: clean_value(value) for key, value in row.items()}
        normalized["_exception_type"] = normalized.get("exception_type", "")
        by_cluster[cluster_key] = normalized
        for language in TARGET_LANGS:
            for field in (f"{language}_name", f"{language}_slug"):
                value = normalized.get(field, "")
                if value:
                    register_canonical(value, cluster_key)
        aliases = parse_pipe_list(normalized.get("aliases", ""))
        for alias in aliases:
            register_alias(alias, cluster_key)
    lookup = {key: cluster_key for key, cluster_key in canonical_lookup.items() if key not in canonical_conflicts}
    for alias_key, cluster_keys in alias_candidates.items():
        if len(cluster_keys) != 1:
            continue
        cluster_key = next(iter(cluster_keys))
        existing = lookup.get(alias_key)
        if not existing or existing == cluster_key:
            lookup[alias_key] = cluster_key
    return by_cluster, lookup


def infer_cluster_key(row: dict[str, str], glossary_lookup: dict[str, str]) -> str:
    for candidate in (
        normalize_name_key(row.get("name", "")),
        normalize_name_key(row.get("name", ""), remove_stopwords=True),
        normalize_slug_key(row.get("slug", "")),
    ):
        if candidate and candidate in glossary_lookup:
            return glossary_lookup[candidate]
    fallback = normalize_name_key(row.get("name", ""), remove_stopwords=True)
    if fallback:
        return fallback.replace(" ", "-")
    return slugify(row.get("slug") or row.get("name", "")) or "unclassified"


def canonical_sort_key(row: dict[str, object], expected_name: str, expected_slug: str) -> tuple[int, int, int, int, int, int]:
    count = int(row.get("_usage_count", row["_count"]))
    clean_slug = 1 if not has_numeric_slug_suffix(str(row["slug"])) else 0
    clean_slug += 1 if not has_lang_slug_suffix(str(row["slug"])) else 0
    exact_name_match = 1 if expected_name and normalize_whitespace(str(row["name"])) == normalize_whitespace(expected_name) else 0
    name_match = 1 if expected_name and normalize_name_key(str(row["name"])) == normalize_name_key(expected_name) else 0
    slug_match = 1 if expected_slug and slugify(str(row["slug"])) == slugify(expected_slug) else 0
    return (exact_name_match, name_match, slug_match, clean_slug, count, -safe_int(str(row["term_id"])))


def build_enriched_rows(rows: list[dict[str, str]], glossary_by_cluster: dict[str, dict[str, str]], glossary_lookup: dict[str, str]) -> list[dict[str, str]]:
    prepared = prepare_export_rows(rows, data_source="seed_csv")
    by_trid: dict[str, list[dict[str, object]]] = defaultdict(list)
    by_cluster: dict[str, list[dict[str, object]]] = defaultdict(list)
    by_cluster_lang: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)

    enriched_rows: list[dict[str, object]] = []
    for row in prepared:
        language_code = clean_value(row["language_code"]).lower()
        cluster_key = infer_cluster_key(row, glossary_lookup)
        glossary_entry = glossary_by_cluster.get(cluster_key, {})
        derived = dict(row)
        derived["_lang"] = language_code
        derived["_count"] = safe_int(row["count"])
        derived["_object_count"] = object_ids_count(row.get("object_ids"))
        derived["_usage_count"] = max(int(derived["_count"]), int(derived["_object_count"]))
        derived["_cluster_key"] = cluster_key
        derived["_glossary"] = glossary_entry
        derived["_exception_type"] = glossary_entry.get("_exception_type") or guess_exception_type(row["name"])
        derived["_name_key"] = normalize_name_key(row["name"])
        derived["_name_key_loose"] = normalize_name_key(row["name"], remove_stopwords=True)
        derived["_slug_key"] = normalize_slug_key(row["slug"])
        trid_key = row["trid"] or f"term-{row['term_id']}"
        by_trid[trid_key].append(derived)
        by_cluster[cluster_key].append(derived)
        if language_code:
            by_cluster_lang[(cluster_key, language_code)].append(derived)
        enriched_rows.append(derived)

    canonical_by_cluster_lang: dict[tuple[str, str], dict[str, object]] = {}
    cluster_languages: dict[str, set[str]] = defaultdict(set)
    for (cluster_key, language_code), cluster_rows in by_cluster_lang.items():
        glossary_entry = glossary_by_cluster.get(cluster_key, {})
        expected_name = glossary_entry.get(f"{language_code}_name", "")
        expected_slug = glossary_entry.get(f"{language_code}_slug", "")
        canonical = sorted(cluster_rows, key=lambda current: canonical_sort_key(current, expected_name, expected_slug), reverse=True)[0]
        canonical_by_cluster_lang[(cluster_key, language_code)] = canonical
        cluster_languages[cluster_key].add(language_code)

    pivot_by_cluster: dict[str, dict[str, object]] = {}
    for cluster_key, cluster_rows in by_cluster.items():
        preferred = [row for row in cluster_rows if row["_lang"] == "pt"] or [
            row for row in cluster_rows if row["_lang"] in TARGET_LANGS
        ]
        if not preferred:
            preferred = cluster_rows
        pivot_by_cluster[cluster_key] = sorted(preferred, key=lambda row: int(row["_usage_count"]), reverse=True)[0]

    target_lang_set = set(TARGET_LANGS)
    cluster_total_counts: dict[str, int] = {
        cluster_key: sum(int(row["_usage_count"]) for row in cluster_rows if row["_lang"])
        for cluster_key, cluster_rows in by_cluster.items()
    }
    group_total_counts: dict[str, int] = {
        trid_key: sum(int(row["_usage_count"]) for row in group_rows if row["_lang"])
        for trid_key, group_rows in by_trid.items()
    }
    final_rows: list[dict[str, str]] = []
    for current in enriched_rows:
        cluster_key = str(current["_cluster_key"])
        language_code = str(current["_lang"])
        glossary_entry = glossary_by_cluster.get(cluster_key, {})
        trid_key = current["trid"] or f"term-{current['term_id']}"
        group_rows = by_trid[trid_key]
        cluster_total_count = cluster_total_counts.get(cluster_key, 0)
        group_total_count = group_total_counts.get(trid_key, 0)
        group_languages = sorted({str(item["_lang"]) or "unassigned" for item in group_rows})
        missing_group_languages = sorted(target_lang_set - {item["_lang"] for item in group_rows if item["_lang"] in target_lang_set})
        missing_cluster_languages = sorted(target_lang_set - cluster_languages.get(cluster_key, set()))
        canonical = canonical_by_cluster_lang.get((cluster_key, language_code))
        canonical_name = canonical["name"] if canonical else current["name"]
        canonical_slug = canonical["slug"] if canonical else current["slug"]
        comparison_current = lower_ascii(str(current["name"]))
        comparison_canonical = lower_ascii(str(canonical_name))
        flags: set[str] = set()
        if not language_code:
            flags.add("missing_language")
        # Deletion safety is tied to the WPML translation group, not the editorial cluster key.
        if group_total_count == 0:
            flags.add("unused")
        if language_code == "pt-pt":
            flags.add("legacy_ptpt")
        if missing_group_languages:
            flags.add("missing_translation")
        if looks_phrase_like(str(current["name"])):
            flags.add("phrase_like")
        if has_numeric_slug_suffix(str(current["slug"])):
            flags.add("numeric_slug_suffix")
        if has_lang_slug_suffix(str(current["slug"])):
            flags.add("lang_suffix_slug")
        if canonical and canonical["term_id"] != current["term_id"]:
            flags.add("duplicate_cluster")
            if comparison_current == comparison_canonical and str(current["name"]) != str(canonical_name):
                if str(current["name"]).lower() == str(canonical_name).lower():
                    flags.add("case_variant")
                elif strip_accents(str(current["name"])).lower() == strip_accents(str(canonical_name)).lower():
                    flags.add("accent_variant")
                else:
                    flags.add("punctuation_variant")
            else:
                score = SequenceMatcher(None, comparison_current, comparison_canonical).ratio()
                if score >= 0.88:
                    flags.add("probable_typo")
        expected_name = glossary_entry.get(f"{language_code}_name", "")
        if expected_name and normalize_name_key(str(current["name"])) != normalize_name_key(expected_name) and not is_exception(glossary_entry, current):
            flags.add("language_mismatch")
        final_rows.append(
            {
                **{key: str(value) for key, value in current.items() if not key.startswith("_")},
                "usage_bucket": usage_bucket(int(current["_usage_count"])),
                "cluster_key": cluster_key,
                "cluster_languages": "|".join(sorted(cluster_languages.get(cluster_key, set()))),
                "cluster_total_count": str(cluster_total_count),
                "group_languages": "|".join(group_languages),
                "group_total_count": str(group_total_count),
                "missing_group_languages": "|".join(missing_group_languages),
                "missing_cluster_languages": "|".join(missing_cluster_languages),
                "flags": "|".join(sorted(flags)),
                "canonical_term_id": str(canonical["term_id"]) if canonical else str(current["term_id"]),
                "canonical_name": str(canonical_name),
                "canonical_slug": str(canonical_slug),
                "canonical_count": str(int(canonical["_count"])) if canonical else str(int(current["_count"])),
                "pivot_term_id": str(pivot_by_cluster[cluster_key]["term_id"]),
                "pivot_lang": str(pivot_by_cluster[cluster_key]["_lang"]),
                "exception_type": str(current["_exception_type"]),
                "normalized_name": str(current["_name_key"]),
                "normalized_slug": str(current["_slug_key"]),
            }
        )
    return final_rows


def build_spellcheck_suggestions(
    rows: list[dict[str, str]],
    checker: HunspellChecker,
    whitelist: set[str] | None = None,
    progress: ProgressReporter | None = None,
) -> tuple[list[dict[str, str]], dict[str, int]]:
    progress = progress or ProgressReporter(False)
    whitelist = whitelist or set()
    lowercase_whitelist = {lower_ascii(item) for item in whitelist}
    unique_tokens: dict[str, set[str]] = defaultdict(set)
    candidate_rows: list[dict[str, str]] = []

    progress.step(f"[spellcheck] scanning {len(rows)} enriched rows")
    for row in rows:
        language_code = row.get("language_code", "").lower()
        if language_code not in TARGET_LANGS:
            continue
        row_name = normalize_whitespace(row.get("name", ""))
        if row_name in whitelist or lower_ascii(row_name) in lowercase_whitelist:
            continue
        if row.get("exception_type") in {"proper_noun", "acronym", "hashtag"}:
            continue
        if safe_int(row.get("count")) == 0:
            continue
        tokens = tokenize_for_spellcheck(row.get("name", ""))
        filtered = []
        for token in tokens:
            if is_spellcheck_exempt_token(token, whitelist, lowercase_whitelist):
                continue
            filtered.append(token)
            unique_tokens[language_code].add(token)
        if filtered:
            candidate_rows.append({**row, "_spell_tokens": "|".join(filtered)})

    token_results: dict[tuple[str, str], dict[str, object]] = {}
    language_token_batches = sorted(unique_tokens.items())
    total_tokens = sum(len(tokens) for _, tokens in language_token_batches)
    progress.step(
        f"[spellcheck] {len(candidate_rows)} candidate rows; {total_tokens} unique tokens across {len(language_token_batches)} dictionaries"
    )
    for index, (language_code, tokens) in enumerate(language_token_batches, start=1):
        progress.update("[spellcheck] Hunspell", index - 1, len(language_token_batches), f"{language_code} ({len(tokens)} tokens)")
        batch_results = checker.check_tokens(language_code, sorted(tokens))
        for token, result in batch_results.items():
            token_results[(language_code, token)] = result
        progress.update("[spellcheck] Hunspell", index, len(language_token_batches), f"{language_code} done")

    suggestions: list[dict[str, str]] = []
    for index, row in enumerate(candidate_rows, start=1):
        language_code = row["language_code"].lower()
        tokens = row["_spell_tokens"].split("|")
        replacements: dict[str, str] = {}
        corrected_tokens: list[str] = []
        confidence = 1.0
        review_required = False
        for token in tokens:
            result = token_results.get((language_code, token))
            if not result or result.get("correct"):
                continue
            options = [normalize_whitespace(str(option)) for option in result.get("suggestions", []) if normalize_whitespace(str(option))]
            if not options:
                review_required = True
                continue
            best = options[0]
            similarity = SequenceMatcher(None, lower_ascii(token), lower_ascii(best)).ratio()
            if similarity < 0.55 and lower_ascii(token) != lower_ascii(best):
                review_required = True
                continue
            replacements[token] = best
            corrected_tokens.append(f"{token}->{best}")
            confidence = min(confidence, 0.98 if strip_accents(token).lower() == strip_accents(best).lower() else 0.84)
            if len(options) > 3 and similarity < 0.8:
                review_required = True
        if not replacements:
            continue

        corrected_name = row["name"]
        for token, best in replacements.items():
            corrected_name = re.sub(
                rf"\b{re.escape(token)}\b",
                best,
                corrected_name,
                count=1,
            )
        corrected_name = normalize_whitespace(corrected_name)
        if corrected_name == row["name"]:
            continue
        suggestions.append(
            {
                "term_id": row["term_id"],
                "language_code": row["language_code"],
                "current_name": row["name"],
                "suggested_name": corrected_name,
                "corrected_tokens": "|".join(corrected_tokens),
                "provider": "hunspell",
                "confidence": f"{confidence:.2f}",
                "review_required": "1" if review_required else "0",
                "reason": "Correct spelling based on Hunspell dictionary suggestions.",
            }
        )
        if index == 1 or index % 100 == 0 or index == len(candidate_rows):
            progress.update("[spellcheck] suggestions", index, len(candidate_rows), f"{len(suggestions)} suggestions")

    summary = {
        "rows_considered": len(candidate_rows),
        "suggestions": len(suggestions),
        "review_required": sum(1 for row in suggestions if row["review_required"] == "1"),
    }
    return suggestions, summary


def build_translation_candidates(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    by_group: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_group[wpml_group_key(row)].append(row)

    candidates: list[dict[str, str]] = []
    for group_rows in by_group.values():
        target_rows = [row for row in group_rows if row.get("language_code", "").lower() in TARGET_LANGS]
        if not target_rows:
            continue
        target_languages = {row.get("language_code", "").lower() for row in target_rows}
        missing_languages = set(TARGET_LANGS) - target_languages
        needs_translation = bool(missing_languages)
        if not needs_translation:
            for row in target_rows:
                flags = set(row.get("flags", "").split("|"))
                if "language_mismatch" in flags:
                    needs_translation = True
                    break
        if not target_rows or not needs_translation:
            continue
        pivot = sorted(
            target_rows,
            key=lambda row: (
                row.get("language_code", "").lower() == "pt",
                row.get("language_code", "").lower() in TARGET_LANGS,
                row_usage_count(row),
                -safe_int(row.get("term_id")),
            ),
            reverse=True,
        )[0]
        cluster_key = pivot.get("cluster_key", "")
        existing = {row["language_code"].lower(): row["name"] for row in target_rows}
        candidates.append(
            {
                "cluster_key": cluster_key,
                "source_term_id": pivot.get("term_id", ""),
                "source_lang": pivot.get("language_code", ""),
                "source_name": pivot.get("name", ""),
                "pt_name_current": existing.get("pt", ""),
                "en_name_current": existing.get("en", ""),
                "es_name_current": existing.get("es", ""),
                "exception_type": pivot.get("exception_type", ""),
                "flags": "|".join(sorted({flag for row in target_rows for flag in row.get("flags", "").split("|") if flag})),
            }
        )
    return candidates


def build_translation_suggestions(
    rows: list[dict[str, str]],
    provider: OpenAITranslationProvider,
    batch_size: int = 100,
    existing_cache: dict[str, dict[str, str]] | None = None,
    progress: ProgressReporter | None = None,
) -> tuple[list[dict[str, str]], dict[str, int]]:
    progress = progress or ProgressReporter(False)
    candidates = build_translation_candidates(rows)
    cache = existing_cache or {}
    suggestions: list[dict[str, str]] = []
    pending: list[dict[str, str]] = []

    for candidate in candidates:
        cached = cache.get(candidate["cluster_key"])
        if cached:
            suggestions.append(cached)
        else:
            pending.append(candidate)

    total_batches = (len(pending) + batch_size - 1) // batch_size if pending else 0
    progress.step(
        f"[translation] {len(candidates)} candidate clusters; {len(suggestions)} loaded from cache; {len(pending)} pending API clusters"
    )
    for batch_index, start in enumerate(range(0, len(pending), batch_size), start=1):
        chunk = pending[start : start + batch_size]
        progress.update("[translation] OpenAI batches", batch_index - 1, total_batches, f"{len(chunk)} clusters")
        response_rows = provider.translate_batch(chunk)
        by_cluster = {row["cluster_key"]: row for row in response_rows}
        for candidate in chunk:
            translated = by_cluster.get(candidate["cluster_key"])
            if not translated:
                continue
            suggestions.append(
                {
                    "cluster_key": candidate["cluster_key"],
                    "source_term_id": candidate["source_term_id"],
                    "source_lang": candidate["source_lang"],
                    "source_name": candidate["source_name"],
                    "pt_name": translated.get("pt_name", ""),
                    "en_name": translated.get("en_name", ""),
                    "es_name": translated.get("es_name", ""),
                    "exception_type": translated.get("exception_type", ""),
                    "provider": "openai",
                    "model": provider.model,
                    "confidence": translated.get("confidence", ""),
                    "review_required": translated.get("review_required", "1"),
                    "notes": translated.get("notes", ""),
                }
            )
        progress.update("[translation] OpenAI batches", batch_index, total_batches, f"{len(suggestions)} suggestions total")

    summary = {
        "candidate_clusters": len(candidates),
        "translated_clusters": len(suggestions),
        "review_required": sum(1 for row in suggestions if row.get("review_required") == "1"),
    }
    return suggestions, summary


def load_spellcheck_suggestions(path: Path | None) -> dict[str, dict[str, str]]:
    if path is None or not path.exists():
        return {}
    return {
        row["term_id"]: row
        for row in load_csv(path)
        if clean_value(row.get("term_id")) and clean_value(row.get("suggested_name"))
    }


def load_translation_suggestions(path: Path | None) -> dict[str, dict[str, str]]:
    if path is None or not path.exists():
        return {}
    return {
        row["cluster_key"]: row
        for row in load_csv(path)
        if clean_value(row.get("cluster_key"))
    }


def apply_same_slug_policy(base_slug: str, row: dict[str, str], glossary_entry: dict[str, str], same_slug_supported: bool) -> str:
    if same_slug_supported or not base_slug:
        return base_slug
    language_code = row.get("language_code", "").lower()
    if language_code in {"", "pt"}:
        return base_slug
    return f"{base_slug}-{language_code}"


def clean_slug_for_policy(row: dict[str, str], expected_name: str, expected_slug: str, same_slug_supported: bool) -> str:
    if expected_slug:
        return apply_same_slug_policy(expected_slug, row, row.get("_glossary_entry", {}), same_slug_supported)
    current_slug = row.get("slug", "")
    generated = slugify(expected_name or row.get("name", ""))
    if not current_slug:
        return apply_same_slug_policy(generated, row, row.get("_glossary_entry", {}), same_slug_supported)
    if has_numeric_slug_suffix(current_slug) or has_lang_slug_suffix(current_slug):
        return apply_same_slug_policy(generated, row, row.get("_glossary_entry", {}), same_slug_supported)
    if slugify(current_slug) != current_slug:
        return apply_same_slug_policy(generated, row, row.get("_glossary_entry", {}), same_slug_supported)
    return apply_same_slug_policy(current_slug, row, row.get("_glossary_entry", {}), same_slug_supported)


def choose_expected_name(
    row: dict[str, str],
    glossary_entry: dict[str, str],
    translation_entry: dict[str, str] | None = None,
    spellcheck_entry: dict[str, str] | None = None,
) -> str:
    language_code = row.get("language_code", "").lower()
    glossary_name = clean_value(glossary_entry.get(f"{language_code}_name"))
    if glossary_name:
        current_name = normalize_whitespace(row.get("name", ""))
        if not is_exception(glossary_entry, row) or normalize_whitespace(glossary_name) != current_name:
            return glossary_name
    if translation_entry and clean_value(translation_entry.get(f"{language_code}_name")) and not is_exception(translation_entry, row):
        return clean_value(translation_entry[f"{language_code}_name"])
    if spellcheck_entry and clean_value(spellcheck_entry.get("suggested_name")):
        return clean_value(spellcheck_entry["suggested_name"])
    return row.get("name", "")


def has_explicit_glossary_name_override(row: dict[str, str], glossary_entry: dict[str, str]) -> bool:
    language_code = row.get("language_code", "").lower()
    glossary_name = clean_value(glossary_entry.get(f"{language_code}_name"))
    return bool(glossary_name and normalize_whitespace(glossary_name) != normalize_whitespace(row.get("name", "")))


def choose_expected_slug(
    row: dict[str, str],
    glossary_entry: dict[str, str],
    expected_name: str,
    same_slug_supported: bool,
) -> str:
    language_code = row.get("language_code", "").lower()
    row_with_glossary = dict(row)
    row_with_glossary["_glossary_entry"] = glossary_entry
    return clean_slug_for_policy(
        row_with_glossary,
        expected_name,
        glossary_entry.get(f"{language_code}_slug", ""),
        same_slug_supported,
    )


def add_redirect(redirects: list[dict[str, str]], row: dict[str, str], new_slug: str, reason: str) -> None:
    old_slug = row.get("slug", "")
    if not old_slug or old_slug == new_slug:
        return
    language_code = clean_value(row.get("language_code"))
    source_path = f"/{language_code}/tag/{old_slug}/" if language_code else f"/tag/{old_slug}/"
    target_path = f"/{language_code}/tag/{new_slug}/" if language_code else f"/tag/{new_slug}/"
    redirects.append(
        {
            "old_path": source_path,
            "new_path": target_path,
            "reason": reason,
            "source_term_id": row.get("term_id", ""),
            "target_slug": new_slug,
        }
    )


def create_action_id(row: dict[str, str], action_type: str, suffix: str = "") -> str:
    base = f"term-{row.get('term_id', 'na')}-{action_type}"
    if suffix:
        return f"{base}-{suffix}"
    return base


def make_action(
    row: dict[str, str],
    action_type: str,
    batch: str,
    risk: str,
    review_status: str,
    reason: str,
    confidence: float,
    target_lang: str = "",
    target_term_id: str = "",
    target_row: dict[str, str] | None = None,
    new_name: str = "",
    new_slug: str = "",
    suffix: str = "",
) -> dict[str, str]:
    target_row = target_row or {}
    resolved_target_term_id = target_term_id or target_row.get("term_id", "")
    resolved_target_lang = target_lang or target_row.get("language_code", "")
    return {
        "action_id": create_action_id(row, action_type, suffix),
        "batch": batch,
        "action_type": action_type,
        "risk": risk,
        "source_term_id": row.get("term_id", ""),
        "source_ttid": row.get("term_taxonomy_id", ""),
        "source_trid": row.get("trid", ""),
        "source_lang": row.get("language_code", ""),
        "target_cluster": row.get("cluster_key", ""),
        "target_term_id": resolved_target_term_id,
        "target_ttid": target_row.get("term_taxonomy_id", ""),
        "target_trid": target_row.get("trid", ""),
        "target_lang": resolved_target_lang,
        "target_name": target_row.get("name", ""),
        "target_slug": target_row.get("slug", ""),
        "target_count": target_row.get("count", ""),
        "new_name": new_name,
        "new_slug": new_slug,
        "reason": reason,
        "confidence": f"{confidence:.2f}",
        "review_status": review_status,
        "flags": row.get("flags", ""),
        "current_name": row.get("name", ""),
        "current_slug": row.get("slug", ""),
        "current_count": row.get("count", "0"),
    }


def group_rows_by_key(rows: list[dict[str, str]], key: str) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped[row.get(key, "")].append(row)
    return grouped


def build_actions(
    rows: list[dict[str, str]],
    glossary_by_cluster: dict[str, dict[str, str]],
    spellcheck_suggestions: dict[str, dict[str, str]] | None = None,
    translation_suggestions: dict[str, dict[str, str]] | None = None,
    same_slug_supported: bool = DEFAULT_WPML_SAME_SLUG_SUPPORTED,
) -> tuple[list[dict[str, str]], list[dict[str, str]], dict[str, int]]:
    spellcheck_suggestions = spellcheck_suggestions or {}
    translation_suggestions = translation_suggestions or {}
    cluster_rows = group_rows_by_key(rows, "cluster_key")
    group_rows: dict[str, list[dict[str, str]]] = defaultdict(list)
    canonical_by_cluster_lang: dict[tuple[str, str], dict[str, str]] = {}
    cluster_target_languages: dict[str, set[str]] = defaultdict(set)
    group_target_languages: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        language_code = row.get("language_code", "").lower()
        group_key = wpml_group_key(row)
        group_rows[group_key].append(row)
        if not language_code:
            continue
        if row.get("term_id") == row.get("canonical_term_id"):
            canonical_by_cluster_lang[(row["cluster_key"], language_code)] = row
        if language_code in TARGET_LANGS:
            cluster_target_languages[row["cluster_key"]].add(language_code)
            group_target_languages[group_key].add(language_code)

    pivot_by_cluster: dict[str, dict[str, str]] = {}
    for cluster_key, group in cluster_rows.items():
        preferred = [row for row in group if row.get("pivot_term_id") == row.get("term_id")]
        pivot_by_cluster[cluster_key] = preferred[0] if preferred else group[0]

    pivot_by_group: dict[str, dict[str, str]] = {}
    for group_key, group in group_rows.items():
        candidates = [row for row in group if row.get("language_code", "").lower() in TARGET_LANGS]
        if not candidates:
            candidates = group
        pivot_by_group[group_key] = sorted(
            candidates,
            key=lambda row: (
                row.get("cluster_key", "") in glossary_by_cluster,
                row.get("cluster_key", "") in translation_suggestions,
                row.get("language_code", "").lower() == "pt",
                row_usage_count(row),
                -safe_int(row.get("term_id")),
            ),
            reverse=True,
        )[0]

    actions: list[dict[str, str]] = []
    redirects: list[dict[str, str]] = []
    created_translations: set[tuple[str, str]] = set()
    action_counts = Counter()

    for row in sorted(rows, key=lambda item: (item.get("cluster_key", ""), safe_int(item.get("term_id")))):
        language_code = row.get("language_code", "").lower()
        count = safe_int(row.get("count"))
        cluster_total_count = safe_int(row.get("cluster_total_count"))
        group_total_count = safe_int(row.get("group_total_count"))
        has_wpml_identity = bool(row.get("term_taxonomy_id") and row.get("trid") and language_code)
        flags = {flag for flag in row.get("flags", "").split("|") if flag}
        cluster_key = row.get("cluster_key", "")
        group_key = wpml_group_key(row)
        glossary_entry = glossary_by_cluster.get(cluster_key, {})
        translation_entry = translation_suggestions.get(cluster_key)
        spellcheck_entry = spellcheck_suggestions.get(row.get("term_id", ""))
        canonical = canonical_by_cluster_lang.get((cluster_key, language_code))
        expected_name = choose_expected_name(row, glossary_entry, translation_entry, spellcheck_entry)
        expected_slug = choose_expected_slug(row, glossary_entry, expected_name, same_slug_supported)
        exception = is_exception(glossary_entry, row)
        action_added = False

        if not language_code:
            status = "needs_review"
            actions.append(
                make_action(
                    row,
                    action_type="delete",
                    batch="delete_unused",
                    risk="high",
                    review_status=status,
                    reason=(
                        "Review orphan tag row without a valid WPML language; deletion is not auto-approved without raw WPML identity."
                        if group_total_count == 0
                        else "Remove orphan tag row without a valid WPML language."
                    ),
                    confidence=0.65,
                )
            )
            action_counts["delete"] += 1
            continue

        if group_total_count == 0:
            protected_phrase_like = "phrase_like" in flags
            zero_usage_status = "auto_approved" if has_wpml_identity and not protected_phrase_like else "needs_review"
            zero_usage_risk = "low" if has_wpml_identity and not protected_phrase_like else "high"
            zero_usage_confidence = 0.99 if has_wpml_identity and not protected_phrase_like else 0.65
            if canonical and canonical.get("term_id") != row.get("term_id"):
                actions.append(
                    make_action(
                        row,
                        action_type="merge_into",
                        batch="exact_merge",
                        risk=zero_usage_risk,
                        review_status=zero_usage_status,
                        reason=(
                            "Review zero-usage phrase-like duplicate before merging; official names and acronym expansions are not auto-merged."
                            if protected_phrase_like
                            else
                            "Delete zero-usage duplicate tag by merging it into the canonical variant."
                            if has_wpml_identity
                            else "Review zero-usage duplicate; deletion is not auto-approved without raw WPML identity."
                        ),
                        confidence=zero_usage_confidence,
                        target_term_id=canonical.get("term_id", ""),
                        target_row=canonical,
                    )
                )
                add_redirect(redirects, row, canonical.get("slug", ""), "merge_unused")
                action_counts["merge_into"] += 1
            else:
                actions.append(
                    make_action(
                        row,
                        action_type="delete",
                        batch="delete_unused",
                        risk=zero_usage_risk,
                        review_status=zero_usage_status,
                        reason=(
                            "Review zero-usage phrase-like tag before deletion; official names and acronym expansions are not auto-deleted."
                            if protected_phrase_like
                            else
                            "Delete tag with zero usage in its WPML translation group."
                            if has_wpml_identity
                            else "Review zero-usage tag; deletion is not auto-approved without raw WPML identity."
                        ),
                        confidence=zero_usage_confidence,
                    )
                )
                action_counts["delete"] += 1
            continue

        if language_code == "pt-pt":
            pt_canonical = canonical_by_cluster_lang.get((cluster_key, "pt"))
            if pt_canonical and pt_canonical.get("term_id") != row.get("term_id"):
                actions.append(
                    make_action(
                        row,
                        action_type="rebind_translation",
                        batch="legacy_ptpt",
                        risk="low",
                        review_status="auto_approved",
                        reason="Absorb legacy pt-pt term into the pt canonical tag.",
                        confidence=0.96,
                        target_term_id=pt_canonical.get("term_id", ""),
                        target_lang="pt",
                        target_row=pt_canonical,
                        new_name=pt_canonical.get("name", ""),
                        new_slug=pt_canonical.get("slug", ""),
                    )
                )
                add_redirect(redirects, row, pt_canonical.get("slug", ""), "legacy_ptpt")
            else:
                actions.append(
                    make_action(
                        row,
                        action_type="rebind_translation",
                        batch="legacy_ptpt",
                        risk="low",
                        review_status="auto_approved",
                        reason="Promote the legacy pt-pt tag to pt and keep the cluster alive.",
                        confidence=0.90,
                        target_term_id=row.get("term_id", ""),
                        target_lang="pt",
                        target_row=row,
                        new_name=glossary_entry.get("pt_name", row.get("name", "")),
                        new_slug=glossary_entry.get("pt_slug", expected_slug),
                    )
                )
                add_redirect(redirects, row, glossary_entry.get("pt_slug", expected_slug), "legacy_ptpt")
            action_counts["legacy_ptpt"] += 1
            continue

        if "phrase_like" in flags and count <= 3 and not exception:
            if canonical and canonical.get("term_id") != row.get("term_id"):
                actions.append(
                    make_action(
                        row,
                        action_type="merge_into",
                        batch="semantic_merge",
                        risk="high",
                        review_status="needs_review",
                        reason="Review low-usage phrase-like tag before merging; it may be an official title, acronym expansion, or editorial label.",
                        confidence=0.65,
                        target_term_id=canonical.get("term_id", ""),
                        target_row=canonical,
                    )
                )
                add_redirect(redirects, row, canonical.get("slug", ""), "phrase_merge")
                action_counts["merge_into"] += 1
            else:
                actions.append(
                    make_action(
                        row,
                        action_type="delete",
                        batch="delete_unused",
                        risk="high",
                        review_status="needs_review",
                        reason="Review low-usage phrase-like tag before deletion; it may be an official title, acronym expansion, or editorial label.",
                        confidence=0.65,
                    )
                )
                action_counts["delete"] += 1
            continue

        if canonical and canonical.get("term_id") != row.get("term_id"):
            duplicate_like = bool(
                flags.intersection({"duplicate_cluster", "accent_variant", "case_variant", "punctuation_variant", "probable_typo"})
            )
            if "phrase_like" in flags and count <= 3:
                actions.append(
                    make_action(
                        row,
                        action_type="merge_into" if canonical else "delete",
                        batch="semantic_merge" if canonical else "delete_unused",
                        risk="high",
                        review_status="needs_review",
                        reason="Review low-usage phrase-like tag before merging or deleting; it may be an official title, acronym expansion, or editorial label.",
                        confidence=0.65,
                        target_term_id=canonical.get("term_id", "") if canonical else "",
                        target_row=canonical,
                    )
                )
                if canonical:
                    add_redirect(redirects, row, canonical.get("slug", ""), "phrase_merge")
                action_counts["merge_into" if canonical else "delete"] += 1
                action_added = True
            elif canonical and ((count <= 3 and (duplicate_like or cluster_key in glossary_by_cluster)) or (count <= 5 and duplicate_like)):
                batch = "exact_merge" if duplicate_like else "semantic_merge"
                actions.append(
                    make_action(
                        row,
                        action_type="merge_into",
                        batch=batch,
                        risk="low" if duplicate_like else "medium",
                        review_status="auto_approved",
                        reason="Merge low-usage duplicate into the canonical tag for this language.",
                        confidence=0.95 if duplicate_like else 0.82,
                        target_term_id=canonical.get("term_id", ""),
                        target_row=canonical,
                    )
                )
                add_redirect(redirects, row, canonical.get("slug", ""), batch)
                action_counts["merge_into"] += 1
                action_added = True
            elif canonical and duplicate_like:
                actions.append(
                    make_action(
                        row,
                        action_type="merge_into",
                        batch="semantic_merge",
                        risk="high",
                        review_status="needs_review",
                        reason="High-usage duplicate needs editorial review before merging into the canonical tag.",
                        confidence=0.63,
                        target_term_id=canonical.get("term_id", ""),
                        target_row=canonical,
                    )
                )
                action_counts["merge_into"] += 1
                action_added = True

        if not action_added and expected_name and normalize_whitespace(row.get("name", "")) != normalize_whitespace(expected_name):
            reason = "Align the tag label with the canonical glossary translation for this language."
            risk = "low" if cluster_key in glossary_by_cluster else "medium"
            explicit_glossary_override = has_explicit_glossary_name_override(row, glossary_entry)
            review_status = (
                "auto_approved"
                if cluster_key in glossary_by_cluster and (not exception or explicit_glossary_override)
                else "needs_review"
            )
            confidence = 0.93 if cluster_key in glossary_by_cluster else 0.70
            if translation_entry and clean_value(translation_entry.get(f"{language_code}_name")) and cluster_key not in glossary_by_cluster:
                reason = "Align the tag label with the GPT-5.4 translation suggestion for this cluster."
                confidence = float(clean_value(translation_entry.get("confidence")) or "0.70")
                review_status = "needs_review" if translation_entry.get("review_required") == "1" else "auto_approved"
            elif spellcheck_entry and clean_value(spellcheck_entry.get("suggested_name")):
                reason = spellcheck_entry.get("reason", "Apply the Hunspell spelling correction for this tag.")
                confidence = float(clean_value(spellcheck_entry.get("confidence")) or "0.84")
                review_status = "needs_review" if spellcheck_entry.get("review_required") == "1" else "auto_approved"
            actions.append(
                make_action(
                    row,
                    action_type="rename",
                    batch="rename_slug",
                    risk=risk,
                    review_status=review_status,
                    reason=reason,
                    confidence=confidence,
                    new_name=expected_name,
                )
            )
            action_counts["rename"] += 1
            action_added = True

        if expected_slug and row.get("slug") != expected_slug:
            actions.append(
                make_action(
                    row,
                    action_type="reslug",
                    batch="rename_slug",
                    risk="low",
                    review_status="auto_approved",
                    reason="Normalize the slug to the canonical ASCII policy for this cluster and language.",
                    confidence=0.96,
                    new_slug=expected_slug,
                    suffix="slug",
                )
            )
            add_redirect(redirects, row, expected_slug, "reslug")
            action_counts["reslug"] += 1
            action_added = True

        pivot = pivot_by_group.get(group_key)
        if pivot and pivot.get("term_id") == row.get("term_id") and language_code in TARGET_LANGS:
            missing_languages = [lang for lang in TARGET_LANGS if lang not in group_target_languages.get(group_key, set())]
            for missing_lang in missing_languages:
                if (group_key, missing_lang) in created_translations:
                    continue
                translated_name = glossary_entry.get(f"{missing_lang}_name", "")
                translated_slug = glossary_entry.get(f"{missing_lang}_slug", "")
                translation_review_required = False
                translation_confidence = 0.60
                translation_reason = "Create the missing translated tag from the approved glossary cluster."
                has_glossary_translation = bool(translated_name and translated_slug)
                if not has_glossary_translation and translation_entry and clean_value(translation_entry.get(f"{missing_lang}_name")):
                    translated_name = clean_value(translation_entry.get(f"{missing_lang}_name"))
                    translated_slug = slugify(translated_name)
                    translation_review_required = translation_entry.get("review_required") == "1"
                    translation_confidence = float(clean_value(translation_entry.get("confidence")) or "0.75")
                    translation_reason = "Create the missing translated tag from the GPT-5.4 translation suggestion."
                if not translated_name or not translated_slug:
                    continue
                if not same_slug_supported and missing_lang != "pt":
                    translated_slug = f"{translated_slug}-{missing_lang}"
                created_translations.add((group_key, missing_lang))
                auto = cluster_key in glossary_by_cluster and row_usage_count(pivot) >= 6
                review_status = "auto_approved" if auto else "needs_review"
                confidence = 0.84 if auto else 0.60
                risk = "medium" if auto else "high"
                if translation_entry and clean_value(translation_entry.get(f"{missing_lang}_name")) and cluster_key not in glossary_by_cluster:
                    review_status = "needs_review" if translation_review_required else "auto_approved"
                    confidence = translation_confidence
                    risk = "medium" if not translation_review_required else "high"
                actions.append(
                    make_action(
                        row,
                        action_type="create_translation",
                        batch="create_translation",
                        risk=risk,
                        review_status=review_status,
                        reason=translation_reason,
                        confidence=confidence,
                        target_lang=missing_lang,
                        new_name=translated_name,
                        new_slug=translated_slug,
                        suffix=missing_lang,
                    )
                )
                action_counts["create_translation"] += 1
                action_added = True

        if not action_added:
            action_type = "exception" if exception else "keep"
            actions.append(
                make_action(
                    row,
                    action_type=action_type,
                    batch="review",
                    risk="low",
                    review_status="keep",
                    reason="No automatic change is needed for this tag in the current pass.",
                    confidence=1.00,
                )
            )
            action_counts[action_type] += 1

    summary = {
        "rows": len(rows),
        "clusters": len(cluster_rows),
        "actions": len(actions),
        "review_required": sum(1 for action in actions if action["review_status"] == "needs_review"),
        "delete_actions": action_counts["delete"],
        "merge_actions": action_counts["merge_into"],
        "rename_actions": action_counts["rename"],
        "reslug_actions": action_counts["reslug"],
        "create_translation_actions": action_counts["create_translation"],
        "legacy_ptpt_actions": action_counts["legacy_ptpt"],
        "wpml_same_slug_supported": int(same_slug_supported),
        "spellcheck_suggestions_loaded": len(spellcheck_suggestions),
        "translation_suggestions_loaded": len(translation_suggestions),
    }
    return actions, redirects, summary


def overlay_review_decisions(actions: list[dict[str, str]], decision_path: Path | None) -> list[dict[str, str]]:
    if decision_path is None or not decision_path.exists():
        return actions
    decisions: dict[str, str] = {}
    for row in load_csv(decision_path):
        action_id = clean_value(row.get("action_id"))
        review_status = clean_value(row.get("review_status"))
        if not action_id or not review_status:
            continue
        if review_status not in MANUAL_REVIEW_STATUSES:
            raise ValueError(
                f"Invalid review_status {review_status!r} for action_id {action_id!r}. "
                f"Expected one of: {', '.join(sorted(MANUAL_REVIEW_STATUSES))}."
            )
        decisions[action_id] = review_status
    updated: list[dict[str, str]] = []
    for action in actions:
        cloned = dict(action)
        if cloned["action_id"] in decisions:
            cloned["review_status"] = decisions[cloned["action_id"]]
        updated.append(cloned)
    return updated


def decision_template_row(action: dict[str, str]) -> dict[str, str]:
    row = {field: action.get(field, "") for field in DECISION_FIELDS}
    row["review_status"] = action.get("review_status") or "needs_review"
    row.setdefault("notes", "")
    return row


def read_csv_fieldnames(path: Path) -> list[str]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        return next(reader, [])


def sync_review_decisions_template(
    decision_path: Path,
    review_required: list[dict[str, str]],
    reviewed_actions: list[dict[str, str]],
) -> None:
    existing_rows = load_csv(decision_path) if decision_path.exists() else []
    existing_fields = read_csv_fieldnames(decision_path)
    fieldnames = list(DECISION_FIELDS)
    for field in existing_fields:
        if field not in fieldnames:
            fieldnames.append(field)

    template_by_id = {row["action_id"]: decision_template_row(row) for row in review_required}
    reviewed_by_id = {row["action_id"]: decision_template_row(row) for row in reviewed_actions}
    rows_by_id: dict[str, dict[str, str]] = {}
    output_rows: list[dict[str, str]] = []

    for row in existing_rows:
        action_id = clean_value(row.get("action_id"))
        if action_id and action_id in reviewed_by_id:
            template = reviewed_by_id[action_id]
            merged = dict(template)
            merged["review_status"] = row.get("review_status", merged["review_status"])
            merged["notes"] = row.get("notes", merged.get("notes", ""))
            for field, value in row.items():
                if field not in merged:
                    merged[field] = value
            if not clean_value(merged.get("review_status")):
                merged["review_status"] = "needs_review"
            rows_by_id[action_id] = merged
            output_rows.append(merged)
        else:
            output_rows.append(row)
            if action_id:
                rows_by_id[action_id] = row

    for action_id, template in template_by_id.items():
        if action_id not in rows_by_id:
            output_rows.append(template)

    write_csv(decision_path, fieldnames, output_rows)


def command_spellcheck(args: argparse.Namespace) -> int:
    progress = progress_from_args(args)
    checker = HunspellChecker(
        command=args.hunspell_command,
        dictionaries={
            "pt": args.hunspell_dict_pt,
            "en": args.hunspell_dict_en,
            "es": args.hunspell_dict_es,
        },
    )
    if not checker.available():
        raise RuntimeError(f"Hunspell command not found: {args.hunspell_command}")
    rows = load_csv(args.input)
    whitelist = read_nonempty_lines(args.whitelist)
    suggestions, summary = build_spellcheck_suggestions(rows, checker, whitelist=whitelist, progress=progress)
    summary["whitelist_terms"] = len(whitelist)
    write_csv(args.output, SPELLCHECK_FIELDS, suggestions)
    if args.summary:
        write_json(args.summary, summary)
    progress.step(f"[spellcheck] wrote {len(suggestions)} suggestions to {args.output}")
    return 0


def command_translate(args: argparse.Namespace) -> int:
    progress = progress_from_args(args)
    api_key = os.environ.get(args.api_key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"Missing API key in environment variable: {args.api_key_env}")
    rows = load_csv(args.input)
    cache = load_translation_suggestions(args.cache) if args.cache else {}
    provider = OpenAITranslationProvider(
        api_key=api_key,
        model=args.model,
        api_url=args.api_url,
        timeout=args.timeout,
    )
    suggestions, summary = build_translation_suggestions(
        rows,
        provider,
        batch_size=args.batch_size,
        existing_cache=cache,
        progress=progress,
    )
    write_csv(args.output, TRANSLATION_FIELDS, suggestions)
    if args.summary:
        write_json(args.summary, summary)
    progress.step(f"[translation] wrote {len(suggestions)} suggestions to {args.output}")
    return 0


def command_export(args: argparse.Namespace) -> int:
    rows = load_csv(args.input)
    prepared = prepare_export_rows(rows, data_source="seed_csv")
    write_csv(args.output, EXPORT_FIELDS, prepared)
    return 0


def command_enrich(args: argparse.Namespace) -> int:
    rows = load_csv(args.input)
    glossary_by_cluster, glossary_lookup = load_glossary(args.glossary)
    enriched = build_enriched_rows(rows, glossary_by_cluster, glossary_lookup)
    write_csv(args.output, list(enriched[0].keys()) if enriched else [], enriched)
    if args.summary:
        summary = {
            "rows": len(enriched),
            "clusters": len({row["cluster_key"] for row in enriched}),
            "legacy_ptpt": sum(1 for row in enriched if "legacy_ptpt" in row["flags"]),
            "missing_translation": sum(1 for row in enriched if "missing_translation" in row["flags"]),
            "unused": sum(1 for row in enriched if "unused" in row["flags"]),
        }
        write_json(args.summary, summary)
    return 0


def command_generate_actions(args: argparse.Namespace) -> int:
    rows = load_csv(args.input)
    glossary_by_cluster, _ = load_glossary(args.glossary)
    spellcheck_suggestions = load_spellcheck_suggestions(getattr(args, "spellcheck_suggestions", None))
    translation_suggestions = load_translation_suggestions(getattr(args, "translation_suggestions", None))
    actions, redirects, summary = build_actions(
        rows,
        glossary_by_cluster,
        spellcheck_suggestions=spellcheck_suggestions,
        translation_suggestions=translation_suggestions,
        same_slug_supported=parse_bool_arg(getattr(args, "wpml_same_slug_supported", None)),
    )
    write_csv(args.actions_output, ACTION_FIELDS, actions)
    write_csv(
        args.redirects_output,
        ["old_path", "new_path", "reason", "source_term_id", "target_slug"],
        redirects,
    )
    write_json(args.summary_output, summary)
    return 0


def command_review(args: argparse.Namespace) -> int:
    actions = load_csv(args.input)
    decision_path = args.decisions or (args.review_output.parent / "review_decisions.csv")
    reviewed = overlay_review_decisions(actions, decision_path)
    approved = [row for row in reviewed if row["review_status"] in {"auto_approved", "approved"}]
    review_required = [row for row in reviewed if row["review_status"] == "needs_review"]
    write_csv(args.approved_output, ACTION_FIELDS, approved)
    write_csv(args.review_output, ACTION_FIELDS, review_required)
    sync_review_decisions_template(decision_path, review_required, reviewed)
    if args.summary:
        summary = {
            "approved": len(approved),
            "review_required": len(review_required),
            "keep": sum(1 for row in reviewed if row["review_status"] == "keep"),
            "decisions_path": str(decision_path),
        }
        write_json(args.summary, summary)
    return 0


def command_all(args: argparse.Namespace) -> int:
    progress = progress_from_args(args)
    out_dir = args.out_dir
    export_path = out_dir / "tags_export.csv"
    input_snapshot_path = out_dir / args.input.name
    glossary_snapshot_path = out_dir / args.glossary.name
    enriched_path = out_dir / "tags_enriched.csv"
    spellcheck_path = out_dir / "tag_spellcheck_suggestions.csv"
    translation_path = out_dir / "tag_translation_suggestions.csv"
    actions_path = out_dir / "tag_actions.csv"
    redirects_path = out_dir / "tag_redirects.csv"
    review_path = out_dir / "review_required.csv"
    approved_path = out_dir / "tag_actions_approved.csv"

    out_dir.mkdir(parents=True, exist_ok=True)
    progress.step(f"[all] writing artifacts to {out_dir}")
    if args.input.resolve() != input_snapshot_path.resolve():
        progress.step(f"[all] snapshot input -> {input_snapshot_path}")
        shutil.copy2(args.input, input_snapshot_path)
    if args.glossary and args.glossary.exists() and args.glossary.resolve() != glossary_snapshot_path.resolve():
        progress.step(f"[all] snapshot glossary -> {glossary_snapshot_path}")
        shutil.copy2(args.glossary, glossary_snapshot_path)

    progress.step("[all] export")
    command_export(argparse.Namespace(input=args.input, output=export_path))
    progress.step("[all] enrich")
    command_enrich(
        argparse.Namespace(
            input=export_path,
            output=enriched_path,
            glossary=args.glossary,
            summary=out_dir / "enrich_summary.json",
        )
    )

    run_spellcheck = getattr(args, "run_spellcheck", "auto")
    if run_spellcheck in {"on", "required"} or (run_spellcheck == "auto" and command_exists(args.hunspell_command)):
        progress.step("[all] spellcheck")
        command_spellcheck(
            argparse.Namespace(
                input=enriched_path,
                output=spellcheck_path,
                summary=out_dir / "spellcheck_summary.json",
                hunspell_command=args.hunspell_command,
                hunspell_dict_pt=args.hunspell_dict_pt,
                hunspell_dict_en=args.hunspell_dict_en,
                hunspell_dict_es=args.hunspell_dict_es,
                whitelist=args.whitelist,
                progress=progress.enabled,
            )
        )
    else:
        progress.step("[all] spellcheck skipped")
        write_csv(spellcheck_path, SPELLCHECK_FIELDS, [])
        write_json(
            out_dir / "spellcheck_summary.json",
            {"skipped": True, "reason": "Hunspell unavailable or spellcheck disabled."},
        )

    run_translation = getattr(args, "run_translation", "auto")
    api_key_available = bool(os.environ.get(args.api_key_env, "").strip())
    if run_translation in {"on", "required"} or (run_translation == "auto" and api_key_available):
        progress.step("[all] translation")
        command_translate(
            argparse.Namespace(
                input=enriched_path,
                output=translation_path,
                summary=out_dir / "translation_summary.json",
                cache=translation_path if translation_path.exists() else None,
                api_key_env=args.api_key_env,
                model=args.openai_model,
                api_url=args.openai_api_url,
                timeout=args.openai_timeout,
                batch_size=args.translation_batch_size,
                progress=progress.enabled,
            )
        )
    else:
        progress.step("[all] translation skipped")
        write_csv(translation_path, TRANSLATION_FIELDS, [])
        write_json(
            out_dir / "translation_summary.json",
            {"skipped": True, "reason": "OPENAI_API_KEY unavailable or translation disabled."},
        )

    progress.step("[all] generate actions")
    command_generate_actions(
        argparse.Namespace(
            input=enriched_path,
            glossary=args.glossary,
            spellcheck_suggestions=spellcheck_path,
            translation_suggestions=translation_path,
            actions_output=actions_path,
            redirects_output=redirects_path,
            summary_output=out_dir / "actions_summary.json",
            wpml_same_slug_supported=getattr(args, "wpml_same_slug_supported", DEFAULT_WPML_SAME_SLUG_SUPPORTED),
        )
    )
    progress.step("[all] review")
    command_review(
        argparse.Namespace(
            input=actions_path,
            decisions=args.decisions,
            approved_output=approved_path,
            review_output=review_path,
            summary=out_dir / "review_summary.json",
        )
    )
    progress.step("[all] done")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build and review a WPML tag cleanup pipeline.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    export_parser = subparsers.add_parser("export", help="Normalize an input CSV into the pipeline export schema.")
    export_parser.add_argument("--input", type=Path, required=True)
    export_parser.add_argument("--output", type=Path, required=True)
    export_parser.set_defaults(func=command_export)

    enrich_parser = subparsers.add_parser("enrich", help="Add cluster, flag and canonical metadata to an export CSV.")
    enrich_parser.add_argument("--input", type=Path, required=True)
    enrich_parser.add_argument("--output", type=Path, required=True)
    enrich_parser.add_argument("--glossary", type=Path, default=Path("tag_glossary.csv"))
    enrich_parser.add_argument("--summary", type=Path)
    enrich_parser.set_defaults(func=command_enrich)

    spellcheck_parser = subparsers.add_parser("spellcheck", help="Run Hunspell-based spelling suggestions on enriched tag rows.")
    spellcheck_parser.add_argument("--input", type=Path, required=True)
    spellcheck_parser.add_argument("--output", type=Path, required=True)
    spellcheck_parser.add_argument("--summary", type=Path)
    spellcheck_parser.add_argument("--whitelist", type=Path)
    spellcheck_parser.add_argument("--hunspell-command", default="hunspell")
    spellcheck_parser.add_argument("--hunspell-dict-pt", default=DEFAULT_HUNSPELL_DICTIONARIES["pt"])
    spellcheck_parser.add_argument("--hunspell-dict-en", default=DEFAULT_HUNSPELL_DICTIONARIES["en"])
    spellcheck_parser.add_argument("--hunspell-dict-es", default=DEFAULT_HUNSPELL_DICTIONARIES["es"])
    add_progress_arguments(spellcheck_parser)
    spellcheck_parser.set_defaults(func=command_spellcheck)

    translate_parser = subparsers.add_parser("translate", help="Run GPT-5.4 translation suggestions on enriched tag clusters.")
    translate_parser.add_argument("--input", type=Path, required=True)
    translate_parser.add_argument("--output", type=Path, required=True)
    translate_parser.add_argument("--summary", type=Path)
    translate_parser.add_argument("--cache", type=Path)
    translate_parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    translate_parser.add_argument("--model", default=DEFAULT_OPENAI_MODEL)
    translate_parser.add_argument("--api-url", default=DEFAULT_OPENAI_API_URL)
    translate_parser.add_argument("--timeout", type=int, default=180)
    translate_parser.add_argument("--batch-size", type=int, default=100)
    add_progress_arguments(translate_parser)
    translate_parser.set_defaults(func=command_translate)

    actions_parser = subparsers.add_parser("generate-actions", help="Create tag action, redirect and summary artifacts.")
    actions_parser.add_argument("--input", type=Path, required=True)
    actions_parser.add_argument("--glossary", type=Path, default=Path("tag_glossary.csv"))
    actions_parser.add_argument("--spellcheck-suggestions", type=Path)
    actions_parser.add_argument("--translation-suggestions", type=Path)
    actions_parser.add_argument("--actions-output", type=Path, required=True)
    actions_parser.add_argument("--redirects-output", type=Path, required=True)
    actions_parser.add_argument("--summary-output", type=Path, required=True)
    actions_parser.add_argument(
        "--wpml-same-slug-supported",
        default=str(DEFAULT_WPML_SAME_SLUG_SUPPORTED).lower(),
        help="When true, allow the same slug in different languages, as supported by modern WPML versions.",
    )
    actions_parser.set_defaults(func=command_generate_actions)

    review_parser = subparsers.add_parser("review", help="Split actions into approved and review-required CSVs.")
    review_parser.add_argument("--input", type=Path, required=True)
    review_parser.add_argument("--approved-output", type=Path, required=True)
    review_parser.add_argument("--review-output", type=Path, required=True)
    review_parser.add_argument("--decisions", type=Path)
    review_parser.add_argument("--summary", type=Path)
    review_parser.set_defaults(func=command_review)

    all_parser = subparsers.add_parser("all", help="Run export, enrich, generate-actions and review in one shot.")
    all_parser.add_argument("--input", type=Path, required=True)
    all_parser.add_argument("--out-dir", type=Path, required=True)
    all_parser.add_argument("--glossary", type=Path, default=Path("tag_glossary.csv"))
    all_parser.add_argument("--decisions", type=Path)
    all_parser.add_argument("--run-spellcheck", choices=["auto", "on", "off", "required"], default="auto")
    all_parser.add_argument("--run-translation", choices=["auto", "on", "off", "required"], default="auto")
    all_parser.add_argument("--whitelist", type=Path, default=Path("editorial_whitelist.txt"))
    all_parser.add_argument("--hunspell-command", default="hunspell")
    all_parser.add_argument("--hunspell-dict-pt", default=DEFAULT_HUNSPELL_DICTIONARIES["pt"])
    all_parser.add_argument("--hunspell-dict-en", default=DEFAULT_HUNSPELL_DICTIONARIES["en"])
    all_parser.add_argument("--hunspell-dict-es", default=DEFAULT_HUNSPELL_DICTIONARIES["es"])
    all_parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    all_parser.add_argument("--openai-model", default=DEFAULT_OPENAI_MODEL)
    all_parser.add_argument("--openai-api-url", default=DEFAULT_OPENAI_API_URL)
    all_parser.add_argument("--openai-timeout", type=int, default=180)
    all_parser.add_argument("--translation-batch-size", type=int, default=100)
    add_progress_arguments(all_parser)
    all_parser.add_argument(
        "--wpml-same-slug-supported",
        default=str(DEFAULT_WPML_SAME_SLUG_SUPPORTED).lower(),
        help="When true, keep identical slugs across languages when that is the canonical value.",
    )
    all_parser.set_defaults(func=command_all)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
