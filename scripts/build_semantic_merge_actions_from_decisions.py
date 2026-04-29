#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path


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

DIRTY_TARGET_SLUGS = {
    "118": "infrastructure",
    "742": "forest",
    "749": "environment",
}

DIRECT_MERGE_DECISIONS = {"approve_merge", "approve_direct_merge"}
REBIND_DECISIONS = {"approve_rebind"}
NON_MUTATING_DECISIONS = {"", "defer", "keep_distinct", "reject", "rejected"}


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def row_by_trid_lang(rows: list[dict[str, str]]) -> dict[tuple[str, str], dict[str, str]]:
    index: dict[tuple[str, str], dict[str, str]] = {}
    for row in rows:
        trid = row.get("trid", "").strip()
        lang = row.get("language_code", "").strip()
        if trid and lang:
            index[(trid, lang)] = row
    return index


def rows_by_term_id(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {row.get("term_id", "").strip(): row for row in rows if row.get("term_id", "").strip()}


def term_ids(value: str) -> list[str]:
    return [part.strip() for part in value.split("|") if part.strip()]


def detect_batch_label(path: Path) -> str:
    match = re.search(r"batch(\d+)", path.name)
    if match:
        return f"batch{match.group(1)}"
    return "batch1"


def decision_mode(decisions: list[dict[str, str]]) -> str:
    verdicts = {(row.get("decision") or "").strip() for row in decisions}
    if verdicts & REBIND_DECISIONS:
        return "explicit"
    if verdicts & {"approve_direct_merge"}:
        return "explicit"
    return "legacy"


def action_base(source: dict[str, str], batch_label: str) -> dict[str, object]:
    return {
        "risk": "medium",
        "source_term_id": source.get("term_id", ""),
        "source_ttid": source.get("term_taxonomy_id", ""),
        "source_trid": source.get("trid", ""),
        "source_lang": source.get("language_code", ""),
        "reason": f"Editorially approved semantic consolidation from round 13 {batch_label}.",
        "confidence": "0.90",
        "review_status": "approved",
        "flags": "round13_semantic_merge",
        "current_name": source.get("name", ""),
        "current_slug": source.get("slug", ""),
        "current_count": source.get("count", ""),
    }


def make_merge_action(source: dict[str, str], target: dict[str, str], batch_label: str) -> dict[str, object]:
    action = action_base(source, batch_label)
    action.update(
        {
            "action_id": f"round13-term-{source['term_id']}-merge_into-{target['term_id']}",
            "batch": "semantic_merge",
            "action_type": "merge_into",
            "target_cluster": target.get("slug", ""),
            "target_term_id": target.get("term_id", ""),
            "target_ttid": target.get("term_taxonomy_id", ""),
            "target_trid": target.get("trid", ""),
            "target_lang": target.get("language_code", ""),
            "target_name": target.get("name", ""),
            "target_slug": target.get("slug", ""),
            "target_count": target.get("count", ""),
        }
    )
    return action


def make_rebind_action(source: dict[str, str], target_trid: str, batch_label: str) -> dict[str, object]:
    action = action_base(source, batch_label)
    action.update(
        {
            "action_id": f"round13-term-{source['term_id']}-rebind_to-{target_trid}-{source['language_code']}",
            "batch": "semantic_merge",
            "action_type": "rebind_translation",
            # The apply script's rebind path uses source_trid as the destination trid.
            "source_trid": target_trid,
            "target_trid": target_trid,
            "target_lang": source.get("language_code", ""),
            "reason": "Editorially approved cluster consolidation; rebind source term as the missing target-language translation.",
            "flags": "round13_semantic_rebind",
        }
    )
    return action


def make_reslug_action(target: dict[str, str], new_slug: str) -> dict[str, object]:
    return {
        "action_id": f"round13-term-{target['term_id']}-post_merge_reslug",
        "batch": "rename_slug",
        "action_type": "reslug",
        "risk": "low",
        "source_term_id": target.get("term_id", ""),
        "source_ttid": target.get("term_taxonomy_id", ""),
        "source_trid": target.get("trid", ""),
        "source_lang": target.get("language_code", ""),
        "target_cluster": "",
        "target_term_id": "",
        "target_ttid": "",
        "target_trid": "",
        "target_lang": "",
        "target_name": "",
        "target_slug": "",
        "target_count": "",
        "new_name": target.get("name", ""),
        "new_slug": new_slug,
        "reason": "Fix target slug after approved semantic merge removed the same-language slug conflict.",
        "confidence": "0.95",
        "review_status": "approved",
        "flags": "round13_post_merge_target_reslug",
        "current_name": target.get("name", ""),
        "current_slug": target.get("slug", ""),
        "current_count": target.get("count", ""),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build round 13 semantic merge action files from editorial decisions.")
    parser.add_argument("--decisions", type=Path, required=True)
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    decisions = load_csv(args.decisions)
    export_rows = load_csv(args.export)
    by_trid_lang = row_by_trid_lang(export_rows)
    by_term = rows_by_term_id(export_rows)
    batch_label = detect_batch_label(args.decisions)
    mode = decision_mode(decisions)

    merge_actions: list[dict[str, object]] = []
    rebind_actions: list[dict[str, object]] = []
    reslug_actions_by_term: dict[str, dict[str, object]] = {}
    deferred: list[dict[str, object]] = []

    for decision in decisions:
        verdict = decision.get("decision", "").strip()
        if verdict in NON_MUTATING_DECISIONS:
            deferred.append({**decision, "holdback_reason": verdict or "no_decision"})
            continue

        if verdict not in DIRECT_MERGE_DECISIONS and verdict not in REBIND_DECISIONS:
            deferred.append({**decision, "holdback_reason": f"unsupported_decision:{verdict}"})
            continue

        target_trid = decision.get("target_trid", "").strip()
        for source_term_id in term_ids(decision.get("source_term_ids", "")):
            source = by_term.get(source_term_id)
            if not source:
                deferred.append({**decision, "holdback_reason": f"missing_source_term:{source_term_id}"})
                continue

            source_lang = source.get("language_code", "").strip()
            target = by_trid_lang.get((target_trid, source_lang))

            if verdict in REBIND_DECISIONS:
                if target:
                    deferred.append({**decision, "holdback_reason": f"approve_rebind_but_target_exists:{source_term_id}"})
                    continue
                rebind_actions.append(make_rebind_action(source, target_trid, batch_label))
                continue

            if target:
                merge_actions.append(make_merge_action(source, target, batch_label))
                target_term_id = target.get("term_id", "")
                dirty_slug = DIRTY_TARGET_SLUGS.get(target_term_id)
                if dirty_slug and target.get("slug") != dirty_slug:
                    reslug_actions_by_term[target_term_id] = make_reslug_action(target, dirty_slug)
            elif mode == "legacy":
                rebind_actions.append(make_rebind_action(source, target_trid, batch_label))
            else:
                deferred.append({**decision, "holdback_reason": f"missing_same_language_target_for_merge:{source_term_id}"})

    write_csv(args.out_dir / f"round13f_semantic_merge_{batch_label}_merge_safe.csv", ACTION_FIELDS, merge_actions)
    write_csv(args.out_dir / f"round13g_semantic_merge_{batch_label}_rebind_safe.csv", ACTION_FIELDS, rebind_actions)
    write_csv(args.out_dir / f"round13h_semantic_merge_{batch_label}_post_merge_reslug.csv", ACTION_FIELDS, list(reslug_actions_by_term.values()))
    write_csv(args.out_dir / f"round13i_semantic_merge_{batch_label}_deferred.csv", list(decisions[0].keys()) + ["holdback_reason"], deferred)

    summary = {
        "decisions": str(args.decisions),
        "export": str(args.export),
        "mode": mode,
        "direct_merge_decisions": sum(1 for row in decisions if (row.get("decision") or "").strip() in DIRECT_MERGE_DECISIONS),
        "rebind_decisions": sum(1 for row in decisions if (row.get("decision") or "").strip() in REBIND_DECISIONS),
        "deferred_decisions": len(deferred),
        "merge_actions": len(merge_actions),
        "rebind_actions": len(rebind_actions),
        "post_merge_reslug_actions": len(reslug_actions_by_term),
        "notes": [
            "merge_actions only target terms in the same language as the source term.",
            "rebind_actions preserve the source term and attach it as the missing target-language translation in the approved target cluster.",
            "post_merge_reslug_actions must run after the merge batch because the source slug conflict is removed by the merge.",
        ],
    }
    (args.out_dir / f"round13_semantic_merge_{batch_label}_actions_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
