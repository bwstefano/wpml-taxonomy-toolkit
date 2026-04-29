from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


ACTION_FIELDNAMES = [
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


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build_realign_actions(
    recovery_rows: list[dict[str, str]],
    current_export_rows: list[dict[str, str]],
) -> tuple[list[dict[str, str]], dict[str, object]]:
    recovered_trids = {row["source_trid"] for row in recovery_rows if row.get("source_trid")}
    export_index: dict[tuple[str, str, str], dict[str, str]] = {}
    by_trid: dict[str, list[dict[str, str]]] = {}
    for row in current_export_rows:
        key = (row.get("trid", ""), row.get("language_code", ""), row.get("slug", ""))
        export_index[key] = row
        by_trid.setdefault(row.get("trid", ""), []).append(row)

    actions: list[dict[str, str]] = []
    for recovery_row in recovery_rows:
        trid = recovery_row.get("source_trid", "")
        language = recovery_row.get("source_lang", "")
        slug = recovery_row.get("new_slug") or recovery_row.get("current_slug") or ""
        if trid not in recovered_trids or not language or not slug:
            continue

        current_row = export_index.get((trid, language, slug))
        if not current_row:
            continue

        sibling_rows = [row for row in by_trid.get(trid, []) if row.get("language_code") != language]
        if not sibling_rows:
            continue

        actions.append(
            {
                "action_id": f"term-{current_row['term_id']}-realign_translation_relationships",
                "batch": "realign_translation_relationships",
                "action_type": "realign_translation_relationships",
                "risk": "high",
                "source_term_id": current_row.get("term_id", ""),
                "source_ttid": current_row.get("term_taxonomy_id", ""),
                "source_trid": trid,
                "source_lang": language,
                "target_cluster": current_row.get("slug", ""),
                "target_term_id": "",
                "target_ttid": "",
                "target_trid": trid,
                "target_lang": "",
                "target_name": "",
                "target_slug": "",
                "target_count": "",
                "new_name": "",
                "new_slug": "",
                "reason": "Move recovered tag relationships back to the sibling translation that matches each post language.",
                "confidence": "1.00",
                "review_status": "auto_approved",
                "flags": "recovery|realign_by_post_language",
                "current_name": current_row.get("name", ""),
                "current_slug": current_row.get("slug", ""),
                "current_count": current_row.get("count", ""),
            }
        )

    actions.sort(key=lambda row: (row["source_lang"], row["current_slug"], row["action_id"]))
    summary = {
        "recovered_trids_total": len(recovered_trids),
        "realign_actions_total": len(actions),
    }
    return actions, summary


def write_actions(path: Path, actions: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ACTION_FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(actions)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a realignment manifest for recovered translation relationships.")
    parser.add_argument("--recovery-actions", type=Path, required=True)
    parser.add_argument("--current-export", type=Path, required=True)
    parser.add_argument("--output-actions", type=Path, required=True)
    parser.add_argument("--summary-output", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    actions, summary = build_realign_actions(load_rows(args.recovery_actions), load_rows(args.current_export))
    write_actions(args.output_actions, actions)
    args.summary_output.parent.mkdir(parents=True, exist_ok=True)
    args.summary_output.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
