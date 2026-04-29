#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path


ENTITY_KEYWORDS = {
    "association",
    "associacao",
    "committee",
    "comite",
    "comissao",
    "conselho",
    "council",
    "district",
    "estado",
    "government",
    "governo",
    "institut",
    "map",
    "mapa",
    "ministry",
    "ministerio",
    "movement",
    "movimento",
    "municipal",
    "municipio",
    "park",
    "parque",
    "president",
    "project",
    "projeto",
    "reserve",
    "reserva",
    "river",
    "rio",
    "secretaria",
    "secretariat",
    "tribunal",
    "university",
    "universidade",
    "unit",
    "watch",
}

CONNECTORS = {"de", "da", "do", "dos", "das", "del", "la", "las", "los", "y", "e"}


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def strip_accents(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def normalize_tokens(text: str) -> tuple[str, ...]:
    text = strip_accents(text).lower()
    return tuple(re.findall(r"[a-z0-9]+", text))


def is_person_like(name: str) -> bool:
    parts = [part for part in re.split(r"\s+", name.strip()) if part]
    if len(parts) < 2:
        return False
    capitalized = 0
    for part in parts:
        if part.lower() in CONNECTORS:
            continue
        if part and part[0].isalpha() and part[0].upper() == part[0] and part[0].lower() != part[0]:
            capitalized += 1
    return capitalized >= 2


def is_acronym_like(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Z0-9.-]{2,}", name.strip()))


@dataclass
class Cluster:
    trid: str
    total_count: int
    positive_rows: list[dict[str, str]]

    @property
    def languages(self) -> tuple[str, ...]:
        return tuple(sorted({row["language_code"] for row in self.positive_rows if row.get("language_code")}))

    @property
    def names_repr(self) -> str:
        return " | ".join(f"{row['language_code']}:{row['name']}[{row['count']}]" for row in self.positive_rows)

    @property
    def slugs_repr(self) -> str:
        return " | ".join(f"{row['language_code']}:{row['slug']}" for row in self.positive_rows)

    @property
    def archive_urls(self) -> str:
        return " | ".join(sorted({row["archive_url"] for row in self.positive_rows if row.get("archive_url")}))

    @property
    def entity_like(self) -> bool:
        joined = " ".join(f"{row['name']} {row['slug']}".lower() for row in self.positive_rows)
        if any(keyword in joined for keyword in ENTITY_KEYWORDS):
            return True
        if any(is_person_like(row["name"]) for row in self.positive_rows):
            return True
        if any(is_acronym_like(row["name"]) for row in self.positive_rows):
            return True
        return False

    @property
    def weak_term_heuristic(self) -> bool:
        if self.total_count != 1 or len(self.languages) != 1 or self.entity_like:
            return False
        row = self.positive_rows[0]
        name = row["name"].strip()
        slug = row["slug"].strip()
        if not name or any(char.isdigit() for char in name):
            return False
        if name != name.lower():
            return False
        if is_acronym_like(name):
            return False
        tokens = normalize_tokens(name)
        if not tokens or len(tokens) > 2:
            return False
        # Keep this strict on purpose. This is a planning hint, not an action queue.
        if len(strip_accents(name)) > 18:
            return False
        if slug.count("-") > 1:
            return False
        return True


def build_clusters(rows: list[dict[str, str]]) -> dict[str, Cluster]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        trid = row.get("trid", "").strip()
        if not trid:
            continue
        grouped[trid].append(row)

    clusters: dict[str, Cluster] = {}
    for trid, cluster_rows in grouped.items():
        positive_rows = [row for row in cluster_rows if int(row.get("count") or 0) > 0]
        total_count = sum(int(row.get("count") or 0) for row in cluster_rows)
        clusters[trid] = Cluster(trid=trid, total_count=total_count, positive_rows=positive_rows)
    return clusters


def load_overlap_map(pretriage_dir: Path | None) -> dict[str, str]:
    if not pretriage_dir:
        return {}
    overlap_map: dict[str, str] = {}
    files = {
        "round13a_semantic_merge_candidates_plausible.csv": "reviewable_exact_overlap",
        "round13b_semantic_merge_excluded_entity_like.csv": "entity_like_exact_overlap",
        "round13c_semantic_merge_excluded_low_confidence.csv": "low_confidence_exact_overlap",
    }
    for filename, bucket in files.items():
        path = pretriage_dir / filename
        if not path.exists():
            continue
        for row in csv.DictReader(path.open(newline="")):
            source_trid = row.get("source_trid", "").strip()
            if source_trid:
                overlap_map[source_trid] = bucket
    return overlap_map


def build_rows(clusters: dict[str, Cluster], overlap_map: dict[str, str]) -> tuple[list[dict[str, object]], dict[str, object]]:
    count_distribution: Counter[int] = Counter()
    language_count_distribution: Counter[int] = Counter()
    language_combo_distribution: Counter[str] = Counter()
    macro_bucket_counts: Counter[str] = Counter()

    low_count_rows: list[dict[str, object]] = []
    for cluster in clusters.values():
        if not (0 < cluster.total_count < 5):
            continue
        count_distribution[cluster.total_count] += 1
        language_count_distribution[len(cluster.languages)] += 1
        language_combo_distribution[",".join(cluster.languages)] += 1

        overlap_bucket = overlap_map.get(cluster.trid, "")
        if overlap_bucket == "reviewable_exact_overlap":
            macro_bucket = "reviewable_exact_overlap"
        elif overlap_bucket == "entity_like_exact_overlap":
            macro_bucket = "entity_like_exact_overlap"
        elif overlap_bucket == "low_confidence_exact_overlap":
            macro_bucket = "low_confidence_exact_overlap"
        elif cluster.weak_term_heuristic:
            macro_bucket = "weak_term_editorial_heuristic"
        elif cluster.entity_like:
            macro_bucket = "entity_like_long_tail"
        else:
            macro_bucket = "long_tail_no_exact_overlap_signal"

        macro_bucket_counts[macro_bucket] += 1
        low_count_rows.append(
            {
                "trid": cluster.trid,
                "total_count": cluster.total_count,
                "languages": ",".join(cluster.languages),
                "language_count": len(cluster.languages),
                "macro_bucket": macro_bucket,
                "names": cluster.names_repr,
                "slugs": cluster.slugs_repr,
                "archive_urls": cluster.archive_urls,
            }
        )

    low_count_rows.sort(key=lambda row: (row["macro_bucket"], int(row["total_count"]), row["languages"], row["trid"]))

    summary = {
        "clusters_total": len(clusters),
        "clusters_zero_total": sum(1 for cluster in clusters.values() if cluster.total_count == 0),
        "clusters_positive_total": sum(1 for cluster in clusters.values() if cluster.total_count > 0),
        "clusters_1_to_4_total": sum(1 for cluster in clusters.values() if 0 < cluster.total_count < 5),
        "clusters_1_to_5_total": sum(1 for cluster in clusters.values() if 0 < cluster.total_count <= 5),
        "clusters_exactly_5_total": sum(1 for cluster in clusters.values() if cluster.total_count == 5),
        "count_distribution_1_to_4": {str(key): count_distribution[key] for key in sorted(count_distribution)},
        "language_count_distribution_1_to_4": {str(key): language_count_distribution[key] for key in sorted(language_count_distribution)},
        "language_combo_distribution_1_to_4": {
            key: value for key, value in sorted(language_combo_distribution.items(), key=lambda item: (-item[1], item[0]))
        },
        "macro_bucket_counts_1_to_4": {
            key: value for key, value in sorted(macro_bucket_counts.items(), key=lambda item: (-item[1], item[0]))
        },
        "notes": [
            "reviewable_exact_overlap reflects the exact-label semantic merge queue that was useful in Round 13. If this is zero, that phase is effectively exhausted.",
            "weak_term_editorial_heuristic is intentionally strict and low-confidence. It is a planning hint, not a ready-made delete batch.",
            "entity_like_long_tail and the exact-overlap entity buckets protect likely names, places, organizations, projects and similar entities from batch consolidation.",
        ],
    }
    return low_count_rows, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a macro overview of low-count tag clusters.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--pretriage-dir", type=Path, default=None)
    parser.add_argument("--sample-size", type=int, default=150)
    args = parser.parse_args()

    rows = load_csv(args.input)
    clusters = build_clusters(rows)
    overlap_map = load_overlap_map(args.pretriage_dir)
    low_count_rows, summary = build_rows(clusters, overlap_map)

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    write_json(out_dir / "round15_low_count_overview_summary.json", {"input": str(args.input), **summary})

    write_csv(
        out_dir / "round15a_low_count_clusters.csv",
        ["trid", "total_count", "languages", "language_count", "macro_bucket", "names", "slugs", "archive_urls"],
        low_count_rows,
    )

    distribution_rows = []
    for total_str, count in summary["count_distribution_1_to_4"].items():
        distribution_rows.append({"metric": "cluster_total_count", "value": total_str, "clusters": count})
    for lang_count, count in summary["language_count_distribution_1_to_4"].items():
        distribution_rows.append({"metric": "language_count", "value": lang_count, "clusters": count})
    for combo, count in summary["language_combo_distribution_1_to_4"].items():
        distribution_rows.append({"metric": "language_combo", "value": combo, "clusters": count})
    for bucket, count in summary["macro_bucket_counts_1_to_4"].items():
        distribution_rows.append({"metric": "macro_bucket", "value": bucket, "clusters": count})
    write_csv(out_dir / "round15b_low_count_distribution.csv", ["metric", "value", "clusters"], distribution_rows)

    weak_rows = [row for row in low_count_rows if row["macro_bucket"] == "weak_term_editorial_heuristic"][: args.sample_size]
    write_csv(
        out_dir / "round15c_weak_term_editorial_heuristic_sample.csv",
        ["trid", "total_count", "languages", "language_count", "macro_bucket", "names", "slugs", "archive_urls"],
        weak_rows,
    )

    overlap_rows = [
        row
        for row in low_count_rows
        if row["macro_bucket"] in {"reviewable_exact_overlap", "entity_like_exact_overlap", "low_confidence_exact_overlap"}
    ]
    write_csv(
        out_dir / "round15d_exact_overlap_residuals.csv",
        ["trid", "total_count", "languages", "language_count", "macro_bucket", "names", "slugs", "archive_urls"],
        overlap_rows,
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
