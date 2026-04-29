#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse


YOAST_FIELDS = ["Origin", "Target", "Type", "Format"]
INVENTORY_FIELDS = [
    "redirect_type",
    "source_path",
    "target_path",
    "source_term_id",
    "target_term_id",
    "source_lang",
    "target_lang",
    "reason",
    "evidence_type",
    "evidence_file",
]
REVIEW_FIELDS = INVENTORY_FIELDS + ["review_reason", "candidate_targets"]
APPLIED_REVIEW_STATUSES = {"", "approved", "auto_approved"}
MERGE_ACTION_TYPES = {"merge", "merge_into", "semantic_merge"}
RENAME_ACTION_TYPES = {"rename", "reslug"}
DELETE_ACTION_TYPES = {"delete"}


def clean(value: object) -> str:
    return str(value or "").strip()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def normalize_path(value: str) -> str:
    value = clean(value)
    if not value:
        return ""

    if value.startswith("http://") or value.startswith("https://"):
        value = urlparse(value).path

    if not value.startswith("/"):
        value = f"/{value}"
    if not value.endswith("/"):
        value = f"{value}/"

    # Many WPML sites keep the default-language tag archives outside /pt/.
    if value.startswith("/pt/tag/"):
        value = value.removeprefix("/pt")

    return value


def tag_path(language_code: str, slug: str) -> str:
    slug = clean(slug).strip("/")
    if not slug:
        return ""

    language_code = clean(language_code).lower()
    if language_code in {"", "pt"}:
        return f"/tag/{slug}/"
    return f"/{language_code}/tag/{slug}/"


def language_from_path(path: str) -> str:
    parts = normalize_path(path).strip("/").split("/")
    if len(parts) >= 2 and parts[0] == "tag":
        return "pt"
    if len(parts) >= 3 and parts[1] == "tag":
        return parts[0]
    return ""


def discover_files(search_roots: list[Path], output_dir: Path) -> dict[str, list[Path]]:
    files: dict[str, list[Path]] = {"exports": [], "redirects": [], "actions": [], "logs": []}
    output_dir = output_dir.resolve()

    for root in search_roots:
        if not root.exists():
            continue
        for path in root.rglob("*.csv"):
            resolved = path.resolve()
            if output_dir in resolved.parents or "SIMULATED" in str(path):
                continue

            name = path.name
            if name.startswith("tags_export") or name == "tags_export.csv":
                files["exports"].append(path)
            elif name == "tag_redirects.csv" or name.endswith("_redirects_review.csv") or "yoast_redirects" in name:
                files["redirects"].append(path)
            elif name.endswith("_apply.csv") or name.endswith("_all_approved.csv"):
                files["actions"].append(path)
            elif name.endswith("_log.csv") or name.endswith("_apply_log.csv"):
                files["logs"].append(path)

    return {key: sorted(set(value)) for key, value in files.items()}


def load_export_rows(paths: list[Path]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for path in paths:
        try:
            for row in read_csv(path):
                if "term_id" not in row or "slug" not in row:
                    continue
                row = dict(row)
                row["_source_file"] = str(path)
                rows.append(row)
        except (OSError, csv.Error, UnicodeDecodeError):
            continue
    return rows


def load_final_rows(path: Path) -> list[dict[str, str]]:
    rows = read_csv(path)
    required = {"term_id", "language_code", "slug"}
    if not rows:
        return []
    missing = required - set(rows[0])
    if missing:
        raise SystemExit(f"Final export is missing required columns: {', '.join(sorted(missing))}")
    return rows


def add_candidate(candidates: list[dict[str, str]], **kwargs: object) -> None:
    source_path = normalize_path(clean(kwargs.get("source_path")))
    target_path = normalize_path(clean(kwargs.get("target_path")))
    redirect_type = clean(kwargs.get("redirect_type"))
    if not source_path or redirect_type not in {"301", "410"}:
        return
    if redirect_type == "301" and (not target_path or source_path == target_path):
        return

    row = {
        "redirect_type": redirect_type,
        "source_path": source_path,
        "target_path": target_path if redirect_type == "301" else "",
        "source_term_id": clean(kwargs.get("source_term_id")),
        "target_term_id": clean(kwargs.get("target_term_id")),
        "source_lang": clean(kwargs.get("source_lang")) or language_from_path(source_path),
        "target_lang": clean(kwargs.get("target_lang")) or language_from_path(target_path),
        "reason": clean(kwargs.get("reason")),
        "evidence_type": clean(kwargs.get("evidence_type")),
        "evidence_file": clean(kwargs.get("evidence_file")),
    }
    candidates.append(row)


def collect_redirect_file_candidates(paths: list[Path], candidates: list[dict[str, str]]) -> None:
    for path in paths:
        try:
            rows = read_csv(path)
        except (OSError, csv.Error, UnicodeDecodeError):
            continue
        if not rows:
            continue

        fields = set(rows[0])
        if {"Origin", "Target", "Type", "Format"} <= fields:
            for row in rows:
                redirect_type = clean(row.get("Type"))
                if redirect_type not in {"301", "410"}:
                    continue
                add_candidate(
                    candidates,
                    redirect_type=redirect_type,
                    source_path=row.get("Origin"),
                    target_path=row.get("Target"),
                    reason="existing_yoast_manifest",
                    evidence_type="redirect_csv",
                    evidence_file=path,
                )
        elif {"old_path", "new_path"} <= fields:
            for row in rows:
                add_candidate(
                    candidates,
                    redirect_type="301",
                    source_path=row.get("old_path"),
                    target_path=row.get("new_path"),
                    source_term_id=row.get("source_term_id"),
                    target_term_id=row.get("target_term_id"),
                    source_lang=row.get("source_lang"),
                    target_lang=row.get("target_lang"),
                    reason=row.get("reason") or "tag_redirects",
                    evidence_type="redirect_csv",
                    evidence_file=path,
                )


def load_manual_overrides(paths: list[Path]) -> dict[str, dict[str, str]]:
    overrides: dict[str, dict[str, str]] = {}
    for path in paths:
        try:
            rows = read_csv(path)
        except (OSError, csv.Error, UnicodeDecodeError):
            continue
        if not rows:
            continue

        fields = set(rows[0])
        for row in rows:
            if {"Origin", "Target", "Type"} <= fields:
                redirect_type = clean(row.get("Type"))
                source_path = normalize_path(row.get("Origin", ""))
                target_path = normalize_path(row.get("Target", ""))
                reason = clean(row.get("Reason")) or "manual_override"
            else:
                redirect_type = clean(row.get("redirect_type"))
                source_path = normalize_path(row.get("source_path", ""))
                target_path = normalize_path(row.get("target_path", ""))
                reason = clean(row.get("reason")) or "manual_override"

            if redirect_type not in {"301", "410"} or not source_path:
                continue
            if redirect_type == "301" and not target_path:
                continue

            overrides[source_path] = {
                "redirect_type": redirect_type,
                "source_path": source_path,
                "target_path": target_path if redirect_type == "301" else "",
                "source_term_id": clean(row.get("source_term_id")),
                "target_term_id": clean(row.get("target_term_id")),
                "source_lang": clean(row.get("source_lang")) or language_from_path(source_path),
                "target_lang": clean(row.get("target_lang")) or language_from_path(target_path),
                "reason": reason,
                "evidence_type": "manual_override",
                "evidence_file": str(path),
            }
    return overrides


def collect_action_candidates(
    paths: list[Path],
    candidates: list[dict[str, str]],
    final_by_term_id: dict[str, dict[str, str]],
) -> set[str]:
    delete_source_paths: set[str] = set()

    for path in paths:
        try:
            rows = read_csv(path)
        except (OSError, csv.Error, UnicodeDecodeError):
            continue
        if not rows or "action_type" not in rows[0]:
            continue

        for row in rows:
            review_status = clean(row.get("review_status"))
            if review_status not in APPLIED_REVIEW_STATUSES:
                continue

            action_type = clean(row.get("action_type"))
            source_lang = clean(row.get("source_lang"))
            source_slug = clean(row.get("current_slug"))
            source_term_id = clean(row.get("source_term_id"))
            source_path = tag_path(source_lang, source_slug)

            target_term_id = clean(row.get("target_term_id"))
            target_row = final_by_term_id.get(target_term_id, {})
            target_lang = clean(target_row.get("language_code")) or clean(row.get("target_lang")) or source_lang
            target_slug = clean(target_row.get("slug")) or clean(row.get("target_slug"))

            if action_type in MERGE_ACTION_TYPES and source_slug and target_slug:
                add_candidate(
                    candidates,
                    redirect_type="301",
                    source_path=source_path,
                    target_path=tag_path(target_lang, target_slug),
                    source_term_id=source_term_id,
                    target_term_id=target_term_id,
                    source_lang=source_lang,
                    target_lang=target_lang,
                    reason=clean(row.get("batch")) or action_type,
                    evidence_type="action_csv",
                    evidence_file=path,
                )
            elif action_type in RENAME_ACTION_TYPES and source_slug and clean(row.get("new_slug")):
                add_candidate(
                    candidates,
                    redirect_type="301",
                    source_path=source_path,
                    target_path=tag_path(source_lang, row.get("new_slug", "")),
                    source_term_id=source_term_id,
                    source_lang=source_lang,
                    target_lang=source_lang,
                    reason=clean(row.get("batch")) or action_type,
                    evidence_type="action_csv",
                    evidence_file=path,
                )
            elif action_type in DELETE_ACTION_TYPES and source_slug:
                if source_path:
                    delete_source_paths.add(source_path)
                add_candidate(
                    candidates,
                    redirect_type="410",
                    source_path=source_path,
                    source_term_id=source_term_id,
                    source_lang=source_lang,
                    reason=clean(row.get("batch")) or action_type,
                    evidence_type="action_csv",
                    evidence_file=path,
                )

    return delete_source_paths


def collect_log_candidates(
    paths: list[Path],
    candidates: list[dict[str, str]],
    historical_by_term_id: dict[str, list[dict[str, str]]],
    final_by_term_id: dict[str, dict[str, str]],
) -> None:
    for path in paths:
        try:
            rows = read_csv(path)
        except (OSError, csv.Error, UnicodeDecodeError):
            continue
        if not rows or not {"dry_run", "status", "action_type", "source_term_id"} <= set(rows[0]):
            continue

        for row in rows:
            if clean(row.get("dry_run")) not in {"0", "false", "False"} or clean(row.get("status")) != "ok":
                continue

            action_type = clean(row.get("action_type"))
            source_term_id = clean(row.get("source_term_id"))
            target_term_id = clean(row.get("target_term_id"))
            source_lang = ""
            if source_term_id in historical_by_term_id and historical_by_term_id[source_term_id]:
                source_lang = clean(historical_by_term_id[source_term_id][-1].get("language_code"))
            target_row = final_by_term_id.get(target_term_id, {})
            target_lang = clean(target_row.get("language_code")) or source_lang
            target_slug = clean(target_row.get("slug")) or clean(row.get("after_slug"))

            if action_type in MERGE_ACTION_TYPES and clean(row.get("before_slug")) and target_slug:
                add_candidate(
                    candidates,
                    redirect_type="301",
                    source_path=tag_path(source_lang, row.get("before_slug", "")),
                    target_path=tag_path(target_lang, target_slug),
                    source_term_id=source_term_id,
                    target_term_id=target_term_id,
                    source_lang=source_lang,
                    target_lang=target_lang,
                    reason=clean(row.get("batch")) or action_type,
                    evidence_type="apply_log",
                    evidence_file=path,
                )
            elif action_type in RENAME_ACTION_TYPES and clean(row.get("before_slug")) and clean(row.get("after_slug")):
                add_candidate(
                    candidates,
                    redirect_type="301",
                    source_path=tag_path(source_lang, row.get("before_slug", "")),
                    target_path=tag_path(source_lang, row.get("after_slug", "")),
                    source_term_id=source_term_id,
                    source_lang=source_lang,
                    target_lang=source_lang,
                    reason=clean(row.get("batch")) or action_type,
                    evidence_type="apply_log",
                    evidence_file=path,
                )
            elif action_type in DELETE_ACTION_TYPES and clean(row.get("before_slug")):
                add_candidate(
                    candidates,
                    redirect_type="410",
                    source_path=tag_path(source_lang, row.get("before_slug", "")),
                    source_term_id=source_term_id,
                    source_lang=source_lang,
                    reason=clean(row.get("batch")) or action_type,
                    evidence_type="apply_log",
                    evidence_file=path,
                )


def collect_diff_candidates(
    candidates: list[dict[str, str]],
    historical_by_term_id: dict[str, list[dict[str, str]]],
    final_by_term_id: dict[str, dict[str, str]],
) -> set[str]:
    historical_paths: set[str] = set()

    for term_id, versions in historical_by_term_id.items():
        final_row = final_by_term_id.get(term_id)
        final_path = ""
        if final_row:
            final_path = tag_path(final_row.get("language_code", ""), final_row.get("slug", ""))

        seen_versions: set[tuple[str, str]] = set()
        for row in versions:
            language_code = clean(row.get("language_code"))
            slug = clean(row.get("slug"))
            path = tag_path(language_code, slug)
            if not path:
                continue
            historical_paths.add(path)

            version_key = (language_code, slug)
            if version_key in seen_versions:
                continue
            seen_versions.add(version_key)

            if final_path and path != final_path:
                add_candidate(
                    candidates,
                    redirect_type="301",
                    source_path=path,
                    target_path=final_path,
                    source_term_id=term_id,
                    target_term_id=term_id,
                    source_lang=language_code,
                    target_lang=clean(final_row.get("language_code")),
                    reason="term_slug_changed_between_exports",
                    evidence_type="export_diff",
                    evidence_file=row.get("_source_file"),
                )

    return historical_paths


def resolve_target(source: str, redirect_map: dict[str, str]) -> tuple[str, bool]:
    seen = {source}
    target = redirect_map[source]
    while target in redirect_map:
        if target in seen:
            return target, True
        seen.add(target)
        target = redirect_map[target]
    return target, False


def consolidate(
    candidates: list[dict[str, str]],
    gone_candidate_paths: set[str],
    alive_paths: set[str],
    manual_overrides: dict[str, dict[str, str]],
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    inventory = sorted(
        {(row["redirect_type"], row["source_path"], row["target_path"], row["source_term_id"], row["target_term_id"], row["source_lang"], row["target_lang"], row["reason"], row["evidence_type"], row["evidence_file"]): row for row in candidates}.values(),
        key=lambda row: (row["source_path"], row["redirect_type"], row["target_path"], row["evidence_file"]),
    )

    review: list[dict[str, str]] = []
    raw_301: dict[str, list[dict[str, str]]] = defaultdict(list)
    raw_410: dict[str, list[dict[str, str]]] = defaultdict(list)

    for row in inventory:
        if row["source_path"] in alive_paths:
            if row["redirect_type"] == "301":
                review.append({**row, "review_reason": "source_path_still_exists_in_final_export", "candidate_targets": row["target_path"]})
            continue
        if row["redirect_type"] == "301":
            raw_301[row["source_path"]].append(row)
        elif row["redirect_type"] == "410":
            raw_410[row["source_path"]].append(row)

    single_redirect_map: dict[str, str] = {}
    for source, rows in raw_301.items():
        targets = {row["target_path"] for row in rows if row["target_path"]}
        if len(targets) == 1:
            single_redirect_map[source] = next(iter(targets))

    redirects_301: list[dict[str, str]] = []
    accepted_301_sources: set[str] = set()
    all_301_sources = set(raw_301) | {source for source, row in manual_overrides.items() if row["redirect_type"] == "301"}
    for source in sorted(all_301_sources):
        rows = raw_301.get(source, [])
        manual_override = manual_overrides.get(source)
        if manual_override and manual_override["redirect_type"] == "301":
            target = manual_override["target_path"]
            if source in alive_paths:
                review.append({**manual_override, "review_reason": "manual_override_source_path_still_exists_in_final_export", "candidate_targets": target})
                continue
            if target not in alive_paths:
                review.append({**manual_override, "review_reason": "manual_override_target_path_not_found_in_final_export", "candidate_targets": target})
                continue
            redirects_301.append(manual_override)
            accepted_301_sources.add(source)
            continue

        resolved_targets: set[str] = set()
        loop_detected = False
        for row in rows:
            target = row["target_path"]
            if source in single_redirect_map:
                target, loop = resolve_target(source, single_redirect_map)
                loop_detected = loop_detected or loop
            elif target in single_redirect_map:
                target, loop = resolve_target(target, single_redirect_map)
                loop_detected = loop_detected or loop
            resolved_targets.add(target)

        if loop_detected:
            review.append({**rows[0], "review_reason": "redirect_loop_detected", "candidate_targets": " | ".join(sorted(resolved_targets))})
            continue

        alive_resolved_targets = {target for target in resolved_targets if target in alive_paths}
        if len(alive_resolved_targets) == 1:
            resolved_targets = alive_resolved_targets
        elif len(alive_resolved_targets) > 1:
            review.append({**rows[0], "review_reason": "conflicting_301_targets", "candidate_targets": " | ".join(sorted(resolved_targets))})
            continue
        elif len(resolved_targets) != 1:
            review.append({**rows[0], "review_reason": "conflicting_301_targets", "candidate_targets": " | ".join(sorted(resolved_targets))})
            continue

        target = next(iter(resolved_targets))
        if target == source:
            continue
        if target not in alive_paths:
            review.append({**rows[0], "target_path": target, "review_reason": "target_path_not_found_in_final_export", "candidate_targets": target})
            continue

        evidence = rows[0]
        redirects_301.append(
            {
                "redirect_type": "301",
                "source_path": source,
                "target_path": target,
                "source_term_id": evidence.get("source_term_id", ""),
                "target_term_id": evidence.get("target_term_id", ""),
                "source_lang": evidence.get("source_lang", ""),
                "target_lang": evidence.get("target_lang", ""),
                "reason": evidence.get("reason", ""),
                "evidence_type": evidence.get("evidence_type", ""),
                "evidence_file": evidence.get("evidence_file", ""),
            }
        )
        accepted_301_sources.add(source)

    redirects_410: list[dict[str, str]] = []
    manual_410_sources = {source for source, row in manual_overrides.items() if row["redirect_type"] == "410"}
    missing_historical_paths = (gone_candidate_paths | manual_410_sources) - alive_paths - accepted_301_sources
    for source in sorted(set(raw_410) | missing_historical_paths):
        if source in alive_paths or source in accepted_301_sources:
            continue
        evidence_rows = raw_410.get(source) or []
        evidence = evidence_rows[0] if evidence_rows else {}
        if source in manual_overrides and manual_overrides[source]["redirect_type"] == "410":
            evidence = manual_overrides[source]
        redirects_410.append(
            {
                "redirect_type": "410",
                "source_path": source,
                "target_path": "",
                "source_term_id": evidence.get("source_term_id", ""),
                "target_term_id": "",
                "source_lang": evidence.get("source_lang", "") or language_from_path(source),
                "target_lang": "",
                "reason": evidence.get("reason", "") or "path_seen_in_history_but_absent_from_final_export",
                "evidence_type": evidence.get("evidence_type", "") or "export_diff",
                "evidence_file": evidence.get("evidence_file", ""),
            }
        )

    redirects_301.sort(key=lambda row: row["source_path"])
    redirects_410.sort(key=lambda row: row["source_path"])
    review.sort(key=lambda row: (row["review_reason"], row["source_path"], row["target_path"]))
    return redirects_301, redirects_410, review, inventory


def to_yoast_rows(rows_301: list[dict[str, str]], rows_410: list[dict[str, str]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for row in rows_301:
        rows.append({"Origin": row["source_path"], "Target": row["target_path"], "Type": "301", "Format": "plain"})
    for row in rows_410:
        rows.append({"Origin": row["source_path"], "Target": "", "Type": "410", "Format": "plain"})
    return sorted(rows, key=lambda row: (row["Origin"], row["Type"], row["Target"]))


def main() -> int:
    parser = argparse.ArgumentParser(description="Consolidate tag URL changes into Yoast SEO Premium redirect CSVs.")
    parser.add_argument("--baseline", required=True, type=Path, help="Earliest known tag export.")
    parser.add_argument("--final", required=True, type=Path, help="Final/current tag export.")
    parser.add_argument("--output-dir", required=True, type=Path, help="Directory for redirect artifacts.")
    parser.add_argument("--search-root", action="append", type=Path, default=[], help="Root to scan for exports, redirect hints, action CSVs and logs.")
    parser.add_argument("--manual-redirects", action="append", type=Path, default=[], help="Manual Yoast redirects that override ambiguous candidates.")
    args = parser.parse_args()

    output_dir = args.output_dir
    search_roots = args.search_root or [args.baseline.parent, args.final.parent]
    discovered = discover_files(search_roots, output_dir)

    export_paths = sorted(set(discovered["exports"] + [args.baseline, args.final]))
    baseline_rows = load_export_rows([args.baseline])
    historical_rows = load_export_rows(export_paths)
    final_rows = load_final_rows(args.final)
    final_by_term_id = {clean(row.get("term_id")): row for row in final_rows if clean(row.get("term_id"))}
    historical_by_term_id: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in historical_rows:
        term_id = clean(row.get("term_id"))
        if term_id:
            historical_by_term_id[term_id].append(row)

    alive_paths = {
        tag_path(row.get("language_code", ""), row.get("slug", ""))
        for row in final_rows
        if tag_path(row.get("language_code", ""), row.get("slug", ""))
    }

    candidates: list[dict[str, str]] = []
    collect_diff_candidates(candidates, historical_by_term_id, final_by_term_id)
    baseline_paths = {
        tag_path(row.get("language_code", ""), row.get("slug", ""))
        for row in baseline_rows
        if tag_path(row.get("language_code", ""), row.get("slug", ""))
    }
    collect_redirect_file_candidates(discovered["redirects"], candidates)
    delete_source_paths = collect_action_candidates(discovered["actions"], candidates, final_by_term_id)
    collect_log_candidates(discovered["logs"], candidates, historical_by_term_id, final_by_term_id)
    manual_overrides = load_manual_overrides(args.manual_redirects)

    gone_candidate_paths = baseline_paths | delete_source_paths
    redirects_301, redirects_410, review, inventory = consolidate(candidates, gone_candidate_paths, alive_paths, manual_overrides)
    yoast_rows = to_yoast_rows(redirects_301, redirects_410)

    write_csv(output_dir / "yoast_redirects_import.csv", YOAST_FIELDS, yoast_rows)
    write_csv(output_dir / "yoast_redirects_301.csv", INVENTORY_FIELDS, redirects_301)
    write_csv(output_dir / "yoast_redirects_410.csv", INVENTORY_FIELDS, redirects_410)
    write_csv(output_dir / "yoast_redirects_review.csv", REVIEW_FIELDS, review)
    write_csv(output_dir / "yoast_redirects_inventory.csv", INVENTORY_FIELDS, inventory)

    review_counts = Counter(row["review_reason"] for row in review)
    summary = {
        "baseline": str(args.baseline),
        "final": str(args.final),
        "output_dir": str(output_dir),
        "url_strategy": {
            "pt": "/tag/{slug}/",
            "en": "/en/tag/{slug}/",
            "es": "/es/tag/{slug}/",
            "other": "/{language_code}/tag/{slug}/",
            "note": "The export archive_url can be WPML-context-dependent; paths are built from language_code + slug.",
        },
        "discovered_files": {key: [str(path) for path in value] for key, value in discovered.items()},
        "counts": {
            "historical_export_files": len(export_paths),
            "historical_export_rows": len(historical_rows),
            "final_rows": len(final_rows),
            "alive_final_paths": len(alive_paths),
            "raw_candidates": len(candidates),
            "inventory_rows": len(inventory),
            "yoast_import_rows": len(yoast_rows),
            "redirect_301_rows": len(redirects_301),
            "redirect_410_rows": len(redirects_410),
            "review_rows": len(review),
            "manual_override_rows": len(manual_overrides),
        },
        "review_reasons": dict(sorted(review_counts.items())),
        "yoast_csv_format": "Origin,Target,Type,Format",
        "yoast_410_target_rule": "Target is empty for 410 rows.",
    }
    write_json(output_dir / "yoast_redirects_summary.json", summary)

    print(
        f"Wrote {len(yoast_rows)} Yoast rows "
        f"({len(redirects_301)}x 301, {len(redirects_410)}x 410) "
        f"and {len(review)} review rows to {output_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
