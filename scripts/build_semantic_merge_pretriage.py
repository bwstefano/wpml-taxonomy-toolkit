#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


STOPWORDS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "da",
    "das",
    "de",
    "del",
    "do",
    "dos",
    "e",
    "el",
    "en",
    "for",
    "in",
    "la",
    "las",
    "los",
    "na",
    "no",
    "of",
    "o",
    "on",
    "para",
    "por",
    "the",
    "um",
    "uma",
    "y",
}

ENTITY_KEYWORDS = {
    "association",
    "associacao",
    "association",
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

GENERIC_WHITELIST = {
    "agrotoxico",
    "agrofloresta",
    "animal",
    "area protegida",
    "assentamento",
    "bioeconomia",
    "cancer",
    "carbon credit",
    "carbono turvo",
    "carretera",
    "ciencia",
    "climate justice",
    "cobertura colaborativa",
    "crime",
    "cultura",
    "drone",
    "ecosystem",
    "emergencia climatica",
    "environment",
    "especie invasora",
    "fire",
    "flood",
    "forest",
    "frog",
    "gang",
    "garimpo",
    "gas",
    "grupo armado",
    "guerrilla",
    "hidrovia",
    "human right",
    "impact",
    "indigenou territory",
    "indigenou tribe",
    "infrastructure",
    "internet",
    "jaguar",
    "land",
    "livestock farming",
    "mapa",
    "multa",
    "politica publica",
    "public policy",
    "quilombola",
    "selva",
    "technology",
    "video",
}

SUGGESTED_DEFER_KEYS = {
    "ganaderia": "Target cluster still needs language normalization before consolidation.",
    "human right": "Target cluster still has a pt label in English; normalize it before consolidating.",
    "science": "The pt source label is still in English; normalize it before consolidating.",
}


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
    text = re.sub(r"[^a-z0-9]+", " ", text)
    tokens: list[str] = []
    for token in text.split():
        if token in STOPWORDS:
            continue
        if len(token) > 4 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 4 and token.endswith("s"):
            token = token[:-1]
        tokens.append(token)
    return tuple(tokens)


def is_person_like(name: str) -> bool:
    parts = [part for part in re.split(r"\s+", name.strip()) if part]
    if len(parts) < 2:
        return False
    connectors = {"de", "da", "do", "dos", "das", "del", "la", "las", "los", "y", "e"}
    capitalized = 0
    for part in parts:
        if part.lower() in connectors:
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
    names: list[str]
    slugs: list[str]
    languages: list[str]
    term_ids: list[str]
    normalized_keys: set[tuple[str, ...]]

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
    def generic_whitelisted(self) -> bool:
        keys = {" ".join(key) for key in self.normalized_keys if key}
        return bool(keys & GENERIC_WHITELIST)


def build_clusters(rows: list[dict[str, str]]) -> dict[str, Cluster]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        trid = row.get("trid", "").strip()
        if not trid:
            continue
        if int(row.get("count") or 0) <= 0:
            continue
        grouped[trid].append(row)

    clusters: dict[str, Cluster] = {}
    for trid, cluster_rows in grouped.items():
        normalized_keys: set[tuple[str, ...]] = set()
        for row in cluster_rows:
            for key in {normalize_tokens(row["name"]), normalize_tokens(row["slug"])}:
                if key:
                    normalized_keys.add(key)
        clusters[trid] = Cluster(
            trid=trid,
            total_count=sum(int(row.get("count") or 0) for row in cluster_rows),
            positive_rows=cluster_rows,
            names=[f"{row['language_code']}:{row['name']}[{row['count']}]" for row in cluster_rows],
            slugs=[f"{row['language_code']}:{row['slug']}" for row in cluster_rows],
            languages=sorted({row["language_code"] for row in cluster_rows if row.get("language_code")}),
            term_ids=[row["term_id"] for row in cluster_rows],
            normalized_keys=normalized_keys,
        )
    return clusters


def cluster_repr(cluster: Cluster) -> str:
    return " | ".join(cluster.names)


def slug_repr(cluster: Cluster) -> str:
    return " | ".join(cluster.slugs)


def detect_batch_label(path: Path) -> str:
    match = re.search(r"batch(\d+)", path.name)
    if match:
        return f"batch{match.group(1)}"
    return "batch1"


def split_languages(value: str) -> set[str]:
    return {part.strip() for part in value.split(",") if part.strip()}


def suggest_review_decision(record: dict[str, object]) -> tuple[str, str]:
    normalized_key = str(record.get("normalized_key", "")).strip()
    if normalized_key in SUGGESTED_DEFER_KEYS:
        return "defer", SUGGESTED_DEFER_KEYS[normalized_key]

    source_langs = split_languages(str(record.get("source_languages", "")))
    target_langs = split_languages(str(record.get("target_languages", "")))

    if source_langs and source_langs.issubset(target_langs):
        return "approve_merge", "Suggested direct merge: the target cluster already has the source language."

    return "approve_rebind", "Suggested cluster consolidation by rebind: preserve the source-language term and attach it to the approved target cluster."


def build_candidates(clusters: dict[str, Cluster]) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    key_index: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for trid, cluster in clusters.items():
        for key in cluster.normalized_keys:
            key_index[key].add(trid)

    plausible: list[dict[str, object]] = []
    entity_like: list[dict[str, object]] = []
    low_confidence: list[dict[str, object]] = []

    for trid, source in clusters.items():
        if not (0 < source.total_count < 5):
            continue

        candidate_ids: set[str] = set()
        for key in source.normalized_keys:
            candidate_ids.update(key_index[key])
        candidate_ids.discard(trid)

        ranked: list[tuple[int, int, str, tuple[str, ...]]] = []
        for target_id in candidate_ids:
            target = clusters[target_id]
            if target.total_count <= source.total_count:
                continue
            shared_keys = sorted(source.normalized_keys & target.normalized_keys)
            if not shared_keys:
                continue
            best_key = max(shared_keys, key=lambda key: (len(key), " ".join(key)))
            ranked.append((len(best_key), target.total_count, target_id, best_key))

        if not ranked:
            continue

        ranked.sort(key=lambda item: (-item[0], -item[1], item[2]))
        top_key_len, top_target_total, top_target_id, top_key = ranked[0]
        top_target = clusters[top_target_id]

        target_options = [
            {
                "target_trid": target_id,
                "target_total_count": target_total,
                "normalized_key": " ".join(key),
            }
            for key_len, target_total, target_id, key in ranked[:3]
        ]
        ambiguous = len(ranked) > 1 and ranked[1][0] == top_key_len and ranked[1][1] >= max(1, top_target_total - 2)

        record = {
            "source_trid": trid,
            "source_total_count": source.total_count,
            "source_languages": ",".join(source.languages),
            "source_term_ids": "|".join(source.term_ids),
            "source_names": cluster_repr(source),
            "source_slugs": slug_repr(source),
            "target_trid": top_target_id,
            "target_total_count": top_target.total_count,
            "target_languages": ",".join(top_target.languages),
            "target_term_ids": "|".join(top_target.term_ids),
            "target_names": cluster_repr(top_target),
            "target_slugs": slug_repr(top_target),
            "normalized_key": " ".join(top_key),
            "candidate_count": len(ranked),
            "ambiguous": "1" if ambiguous else "0",
            "target_options": json.dumps(target_options, ensure_ascii=False),
            "reason": "Exact normalized label overlap across different clusters.",
            "score": round((top_key_len * 10) + min(top_target.total_count, 50) - source.total_count, 2),
        }

        if source.entity_like or top_target.entity_like:
            record["exclusion_reason"] = "entity_like"
            entity_like.append(record)
        elif not source.generic_whitelisted and not top_target.generic_whitelisted:
            record["exclusion_reason"] = "low_confidence_generic"
            low_confidence.append(record)
        elif ambiguous:
            record["exclusion_reason"] = "ambiguous_target"
            low_confidence.append(record)
        else:
            plausible.append(record)

    plausible.sort(key=lambda row: (-float(row["score"]), int(row["source_total_count"]), -int(row["target_total_count"]), str(row["source_trid"])))
    entity_like.sort(key=lambda row: (int(row["source_total_count"]), -int(row["target_total_count"]), str(row["source_trid"])))
    low_confidence.sort(key=lambda row: (row["exclusion_reason"], int(row["source_total_count"]), -int(row["target_total_count"]), str(row["source_trid"])))

    return plausible, entity_like, low_confidence


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build semantic merge pre-triage artifacts from the current tag export.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--review-batch-size", type=int, default=30)
    parser.add_argument("--batch-label", default="")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    rows = load_csv(args.input)
    clusters = build_clusters(rows)
    plausible, entity_like, low_confidence = build_candidates(clusters)
    batch_label = args.batch_label or detect_batch_label(args.out_dir)

    fieldnames = [
        "source_trid",
        "source_total_count",
        "source_languages",
        "source_term_ids",
        "source_names",
        "source_slugs",
        "target_trid",
        "target_total_count",
        "target_languages",
        "target_term_ids",
        "target_names",
        "target_slugs",
        "normalized_key",
        "candidate_count",
        "ambiguous",
        "reason",
        "score",
        "exclusion_reason",
        "target_options",
    ]

    review_batch = plausible[: args.review_batch_size]
    review_template = []
    for row in review_batch:
        decision, notes = suggest_review_decision(row)
        review_template.append({"decision": decision, "notes": notes, **row})

    write_csv(args.out_dir / "round13a_semantic_merge_candidates_plausible.csv", fieldnames, plausible)
    write_csv(args.out_dir / "round13b_semantic_merge_excluded_entity_like.csv", fieldnames, entity_like)
    write_csv(args.out_dir / "round13c_semantic_merge_excluded_low_confidence.csv", fieldnames, low_confidence)
    write_csv(args.out_dir / f"round13d_semantic_merge_review_{batch_label}.csv", fieldnames, review_batch)
    write_csv(
        args.out_dir / f"round13e_semantic_merge_review_{batch_label}_decisions_template.csv",
        ["decision", "notes"] + fieldnames,
        review_template,
    )

    summary = {
        "input": str(args.input),
        "clusters_total": len(clusters),
        "clusters_lt5_positive": sum(1 for cluster in clusters.values() if 0 < cluster.total_count < 5),
        "plausible_candidates": len(plausible),
        "excluded_entity_like": len(entity_like),
        "excluded_low_confidence": len(low_confidence),
        "review_batch_size": len(review_batch),
        "notes": [
            "This pre-triage only considers low-usage clusters with exact normalized label overlap across different clusters.",
            "Entity-like exclusions are heuristic and meant to protect people, places, organizations, projects and other likely named entities from batch semantic review.",
            "Low-confidence exclusions include ambiguous targets and cases that did not hit the generic concept whitelist.",
            "The review template now pre-fills decision suggestions using approve_merge, approve_rebind and defer.",
        ],
    }
    write_json(args.out_dir / "round13_semantic_merge_pretriage_summary.json", summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
