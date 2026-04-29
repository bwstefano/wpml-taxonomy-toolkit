from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable


ACTION_FIELDNAMES = [
    "action_id",
    "batch",
    "action_type",
    "review_status",
    "source_term_id",
    "source_ttid",
    "source_trid",
    "source_lang",
    "source_name",
    "source_slug",
    "source_count",
    "source_object_ids",
    "source_primary_object_ids",
    "source_archive_url",
    "target_term_id",
    "target_ttid",
    "target_trid",
    "target_lang",
    "target_name",
    "target_slug",
    "target_count",
    "target_archive_url",
    "new_name",
    "new_slug",
    "new_archive_url",
    "copy_logo",
    "copy_partner_homepage_url",
    "move_object_ids",
    "update_primary_object_ids",
    "delete_source",
    "canonical_reason",
    "notes",
]

GROUP_FIELDNAMES = [
    "group_key",
    "trid",
    "languages",
    "term_ids",
    "term_names",
    "term_slugs",
    "total_relationships",
    "total_primary_refs",
    "canonical_term_id",
    "canonical_ttid",
    "canonical_lang",
    "canonical_name",
    "canonical_slug",
    "canonical_desired_slug",
    "canonical_desired_archive_url",
    "needs_reslug",
    "canonical_reason",
    "action_count",
    "merge_action_count",
    "reslug_action_count",
    "review_status",
]

REDIRECT_FIELDNAMES = [
    "source_term_id",
    "source_slug",
    "source_archive_url",
    "target_term_id",
    "target_slug",
    "target_archive_url",
    "redirect_type",
    "notes",
]


def clean(value: object) -> str:
    return str(value or "").strip()


def as_int(value: object) -> int:
    try:
        return int(clean(value))
    except ValueError:
        return 0


def pipe_values(value: object) -> list[str]:
    return [part for part in clean(value).split("|") if part]


def normalize_partner_key(value: object) -> str:
    text = unicodedata.normalize("NFKD", clean(value))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def replace_archive_slug(archive_url: object, new_slug: str) -> str:
    url = clean(archive_url)
    new_slug = clean(new_slug)
    if not url or not new_slug:
        return ""

    trailing = "/" if url.endswith("/") else ""
    stripped = url[:-1] if trailing else url
    prefix, separator, _old_slug = stripped.rpartition("/")
    if not separator:
        return url
    return f"{prefix}/{new_slug}{trailing}"


def usage_count(row: dict[str, str]) -> int:
    return max(as_int(row.get("count")), len(pipe_values(row.get("object_ids"))))


def primary_ref_count(row: dict[str, str]) -> int:
    return len(pipe_values(row.get("primary_object_ids")))


def meta_score(row: dict[str, str]) -> int:
    return int(bool(clean(row.get("logo")))) + int(bool(clean(row.get("partner_homepage_url"))))


def group_export_rows(rows: Iterable[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        trid = clean(row.get("trid"))
        term_id = clean(row.get("term_id"))
        key = f"trid:{trid}" if trid else f"term:{term_id}"
        grouped[key].append(row)
    return dict(grouped)


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def add(self, item: str) -> None:
        if item not in self.parent:
            self.parent[item] = item

    def find(self, item: str) -> str:
        self.add(item)
        if self.parent[item] != item:
            self.parent[item] = self.find(self.parent[item])
        return self.parent[item]

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self.parent[right_root] = left_root


def group_concept_rows(rows: list[dict[str, str]], mode: str) -> dict[str, list[dict[str, str]]]:
    if mode == "wpml":
        return group_export_rows(rows)

    uf = UnionFind()
    row_ids: list[str] = []
    by_trid: dict[str, list[str]] = defaultdict(list)
    by_name: dict[str, list[str]] = defaultdict(list)
    rows_by_id: dict[str, dict[str, str]] = {}

    for index, row in enumerate(rows):
        row_id = f"row:{index}"
        row_ids.append(row_id)
        rows_by_id[row_id] = row
        uf.add(row_id)

        trid = clean(row.get("trid"))
        if trid:
            by_trid[trid].append(row_id)

        name_key = normalize_partner_key(row.get("name"))
        if name_key:
            by_name[name_key].append(row_id)

    for bucket in list(by_trid.values()) + list(by_name.values()):
        if len(bucket) < 2:
            continue
        first = bucket[0]
        for row_id in bucket[1:]:
            uf.union(first, row_id)

    grouped_ids: dict[str, list[str]] = defaultdict(list)
    for row_id in row_ids:
        grouped_ids[uf.find(row_id)].append(row_id)

    concept_groups: dict[str, list[dict[str, str]]] = {}
    for ids in grouped_ids.values():
        group = [rows_by_id[row_id] for row_id in ids]
        trids = sorted({clean(row.get("trid")) for row in group if clean(row.get("trid"))})
        name_keys = sorted({normalize_partner_key(row.get("name")) for row in group if normalize_partner_key(row.get("name"))})
        if trids:
            key = "concept:" + "+".join(trids)
        elif name_keys:
            key = "name:" + "+".join(name_keys)
        else:
            key = "term:" + clean(group[0].get("term_id"))
        concept_groups[key] = group

    return concept_groups


def canonical_score(row: dict[str, str], language_order: list[str], preferred_lang: str) -> tuple[int, ...]:
    language = clean(row.get("language_code"))
    try:
        language_rank = language_order.index(language)
    except ValueError:
        language_rank = len(language_order)

    return (
        usage_count(row),
        primary_ref_count(row),
        meta_score(row),
        int(clean(row.get("source_language_code")) == ""),
        int(language == preferred_lang),
        -language_rank,
        -as_int(row.get("term_id")),
    )


def canonical_reason(row: dict[str, str], language_order: list[str], preferred_lang: str) -> str:
    return (
        f"usage={usage_count(row)}; "
        f"primary_refs={primary_ref_count(row)}; "
        f"meta_score={meta_score(row)}/2; "
        f"source_original={1 if clean(row.get('source_language_code')) == '' else 0}; "
        f"preferred_lang={1 if clean(row.get('language_code')) == preferred_lang else 0}; "
        f"language_order={','.join(language_order)}"
    )


def choose_canonical(
    rows: list[dict[str, str]],
    language_order: list[str],
    preferred_lang: str,
) -> dict[str, str]:
    return max(rows, key=lambda row: canonical_score(row, language_order, preferred_lang))


def join_unique(values: Iterable[str]) -> str:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        value = clean(value)
        if value and value not in seen:
            seen.add(value)
            ordered.append(value)
    return "|".join(ordered)


def build_plan(
    rows: list[dict[str, str]],
    *,
    preferred_lang: str,
    language_order: list[str],
    review_status: str,
    grouping: str = "wpml_or_name",
) -> tuple[list[dict[str, str]], list[dict[str, str]], dict[str, object]]:
    actions: list[dict[str, str]] = []
    group_rows: list[dict[str, str]] = []
    grouped = group_concept_rows(rows, grouping)
    actionable_groups = 0
    skipped_singletons = 0
    skipped_without_trid = 0

    for group_key, group in sorted(grouped.items()):
        has_trid = any(clean(row.get("trid")) for row in group)
        if not has_trid:
            skipped_without_trid += 1
            continue
        if len(group) < 2:
            skipped_singletons += 1
            continue

        canonical = choose_canonical(group, language_order, preferred_lang)
        reason = canonical_reason(canonical, language_order, preferred_lang)
        desired_slug = normalize_partner_key(canonical.get("name"))
        current_slug = clean(canonical.get("slug"))
        desired_archive_url = replace_archive_slug(canonical.get("archive_url"), desired_slug)
        needs_reslug = bool(desired_slug and current_slug and desired_slug != current_slug)
        group_actions: list[dict[str, str]] = []
        merge_actions: list[dict[str, str]] = []
        reslug_actions: list[dict[str, str]] = []

        for source in sorted(group, key=lambda row: as_int(row.get("term_id"))):
            if clean(source.get("term_id")) == clean(canonical.get("term_id")):
                continue

            copy_logo = int(not clean(canonical.get("logo")) and bool(clean(source.get("logo"))))
            copy_url = int(
                not clean(canonical.get("partner_homepage_url"))
                and bool(clean(source.get("partner_homepage_url")))
            )
            action = {
                "action_id": f"partner-unify-{clean(source.get('term_id'))}-into-{clean(canonical.get('term_id'))}",
                "batch": "merge_partner",
                "action_type": "merge_partner",
                "review_status": review_status,
                "source_term_id": clean(source.get("term_id")),
                "source_ttid": clean(source.get("term_taxonomy_id")),
                "source_trid": clean(source.get("trid")),
                "source_lang": clean(source.get("language_code")),
                "source_name": clean(source.get("name")),
                "source_slug": clean(source.get("slug")),
                "source_count": clean(source.get("count")),
                "source_object_ids": clean(source.get("object_ids")),
                "source_primary_object_ids": clean(source.get("primary_object_ids")),
                "source_archive_url": clean(source.get("archive_url")),
                "target_term_id": clean(canonical.get("term_id")),
                "target_ttid": clean(canonical.get("term_taxonomy_id")),
                "target_trid": clean(canonical.get("trid")),
                "target_lang": clean(canonical.get("language_code")),
                "target_name": clean(canonical.get("name")),
                "target_slug": clean(canonical.get("slug")),
                "target_count": clean(canonical.get("count")),
                "target_archive_url": clean(canonical.get("archive_url")),
                "new_name": "",
                "new_slug": "",
                "new_archive_url": "",
                "copy_logo": str(copy_logo),
                "copy_partner_homepage_url": str(copy_url),
                "move_object_ids": clean(source.get("object_ids")),
                "update_primary_object_ids": clean(source.get("primary_object_ids")),
                "delete_source": "1",
                "canonical_reason": reason,
                "notes": "",
            }
            actions.append(action)
            group_actions.append(action)
            merge_actions.append(action)

        if needs_reslug:
            action = {
                "action_id": f"partner-reslug-{clean(canonical.get('term_id'))}-to-{desired_slug}",
                "batch": "reslug_partner",
                "action_type": "reslug_partner",
                "review_status": review_status,
                "source_term_id": clean(canonical.get("term_id")),
                "source_ttid": clean(canonical.get("term_taxonomy_id")),
                "source_trid": clean(canonical.get("trid")),
                "source_lang": clean(canonical.get("language_code")),
                "source_name": clean(canonical.get("name")),
                "source_slug": current_slug,
                "source_count": clean(canonical.get("count")),
                "source_object_ids": clean(canonical.get("object_ids")),
                "source_primary_object_ids": clean(canonical.get("primary_object_ids")),
                "source_archive_url": clean(canonical.get("archive_url")),
                "target_term_id": clean(canonical.get("term_id")),
                "target_ttid": clean(canonical.get("term_taxonomy_id")),
                "target_trid": clean(canonical.get("trid")),
                "target_lang": clean(canonical.get("language_code")),
                "target_name": clean(canonical.get("name")),
                "target_slug": current_slug,
                "target_count": clean(canonical.get("count")),
                "target_archive_url": clean(canonical.get("archive_url")),
                "new_name": clean(canonical.get("name")),
                "new_slug": desired_slug,
                "new_archive_url": desired_archive_url,
                "copy_logo": "0",
                "copy_partner_homepage_url": "0",
                "move_object_ids": "",
                "update_primary_object_ids": "",
                "delete_source": "0",
                "canonical_reason": reason,
                "notes": "Normalize canonical partner slug after merge actions have freed old slugs.",
            }
            actions.append(action)
            group_actions.append(action)
            reslug_actions.append(action)

        actionable_groups += 1
        group_rows.append(
            {
                "group_key": group_key,
                "trid": join_unique(row.get("trid", "") for row in group),
                "languages": join_unique(row.get("language_code", "") for row in group),
                "term_ids": join_unique(row.get("term_id", "") for row in group),
                "term_names": join_unique(row.get("name", "") for row in group),
                "term_slugs": join_unique(row.get("slug", "") for row in group),
                "total_relationships": str(sum(usage_count(row) for row in group)),
                "total_primary_refs": str(sum(primary_ref_count(row) for row in group)),
                "canonical_term_id": clean(canonical.get("term_id")),
                "canonical_ttid": clean(canonical.get("term_taxonomy_id")),
                "canonical_lang": clean(canonical.get("language_code")),
                "canonical_name": clean(canonical.get("name")),
                "canonical_slug": clean(canonical.get("slug")),
                "canonical_desired_slug": desired_slug,
                "canonical_desired_archive_url": desired_archive_url,
                "needs_reslug": "1" if needs_reslug else "0",
                "canonical_reason": reason,
                "action_count": str(len(group_actions)),
                "merge_action_count": str(len(merge_actions)),
                "reslug_action_count": str(len(reslug_actions)),
                "review_status": review_status,
            }
        )

    merge_action_rows = [action for action in actions if action["action_type"] == "merge_partner"]
    reslug_action_rows = [action for action in actions if action["action_type"] == "reslug_partner"]
    summary = {
        "input_rows": len(rows),
        "grouping": grouping,
        "groups": len(grouped),
        "wpml_groups": len({clean(row.get("trid")) for row in rows if clean(row.get("trid"))}),
        "actionable_groups": actionable_groups,
        "skipped_singletons": skipped_singletons,
        "skipped_without_trid": skipped_without_trid,
        "actions": len(actions),
        "merge_actions": len(merge_action_rows),
        "reslug_actions": len(reslug_action_rows),
        "review_status": dict(Counter(action["review_status"] for action in actions)),
        "target_terms": len({action["target_term_id"] for action in actions}),
        "merge_source_terms": len({action["source_term_id"] for action in merge_action_rows}),
        "reslug_target_terms": len({action["target_term_id"] for action in reslug_action_rows}),
    }
    return actions, group_rows, summary


def build_redirects(actions: list[dict[str, str]]) -> list[dict[str, str]]:
    redirects: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    final_archive_by_term = {
        clean(action.get("target_term_id")): clean(action.get("new_archive_url"))
        for action in actions
        if action.get("action_type") == "reslug_partner" and clean(action.get("new_archive_url"))
    }
    for action in actions:
        if action.get("action_type") == "reslug_partner":
            source_url = clean(action.get("source_archive_url"))
            target_url = clean(action.get("new_archive_url"))
        else:
            source_url = clean(action.get("source_archive_url"))
            target_url = final_archive_by_term.get(clean(action.get("target_term_id"))) or clean(
                action.get("target_archive_url")
            )
        if not source_url or not target_url or source_url == target_url:
            continue
        key = (source_url, target_url)
        if key in seen:
            continue
        seen.add(key)
        redirects.append(
            {
                "source_term_id": clean(action.get("source_term_id")),
                "source_slug": clean(action.get("source_slug")),
                "source_archive_url": source_url,
                "target_term_id": clean(action.get("target_term_id")),
                "target_slug": clean(action.get("new_slug")) or clean(action.get("target_slug")),
                "target_archive_url": target_url,
                "redirect_type": "301",
                "notes": "Generated from Media Partners unification action.",
            }
        )
    return redirects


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


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build reviewable Media Partners unification actions.")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument(
        "--actions-output",
        default=Path("media_partners_unification/output/partner_unification_actions.csv"),
        type=Path,
    )
    parser.add_argument(
        "--groups-output",
        default=Path("media_partners_unification/output/partner_unification_groups.csv"),
        type=Path,
    )
    parser.add_argument(
        "--redirects-output",
        default=Path("media_partners_unification/output/partner_redirects.csv"),
        type=Path,
    )
    parser.add_argument(
        "--summary",
        default=Path("media_partners_unification/output/partner_unification_summary.json"),
        type=Path,
    )
    parser.add_argument("--preferred-lang", default="pt")
    parser.add_argument("--language-order", default="pt,en,es")
    parser.add_argument(
        "--review-status",
        choices=["needs_review", "approved", "auto_approved"],
        default="needs_review",
    )
    parser.add_argument(
        "--grouping",
        choices=["wpml", "wpml_or_name"],
        default="wpml_or_name",
        help="Use wpml_or_name to connect translated terms and exact same partner names across different WPML groups.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = read_csv(args.input)
    language_order = [part.strip() for part in args.language_order.split(",") if part.strip()]
    actions, groups, summary = build_plan(
        rows,
        preferred_lang=args.preferred_lang,
        language_order=language_order,
        review_status=args.review_status,
        grouping=args.grouping,
    )
    write_csv(args.actions_output, ACTION_FIELDNAMES, actions)
    write_csv(args.groups_output, GROUP_FIELDNAMES, groups)
    redirects = build_redirects(actions)
    write_csv(args.redirects_output, REDIRECT_FIELDNAMES, redirects)
    write_json(args.summary, summary)
    print(f"Wrote {len(actions)} actions to {args.actions_output}")
    print(f"Wrote {len(groups)} group summaries to {args.groups_output}")
    print(f"Wrote {len(redirects)} redirects to {args.redirects_output}")
    print(f"Wrote summary to {args.summary}")


if __name__ == "__main__":
    main()
