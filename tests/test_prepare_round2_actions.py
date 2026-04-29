from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from scripts import prepare_round2_actions


class PrepareRound2ActionsTests(unittest.TestCase):
    def write_csv(self, path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    def read_csv(self, path: Path) -> list[dict[str, str]]:
        with path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def test_build_round2_defaults_to_exact_merge_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            approved = root / "tag_actions_approved.csv"
            review = root / "review_required.csv"
            output_actions = root / "round2_actions.csv"
            output_review = root / "semantic_review.csv"
            summary = root / "summary.json"
            fieldnames = ["action_id", "batch", "action_type", "review_status", "source_term_id"]

            self.write_csv(
                approved,
                fieldnames,
                [
                    {
                        "action_id": "term-1-merge_into",
                        "batch": "exact_merge",
                        "action_type": "merge_into",
                        "review_status": "auto_approved",
                        "source_term_id": "1",
                    },
                    {
                        "action_id": "term-2-reslug-slug",
                        "batch": "rename_slug",
                        "action_type": "reslug",
                        "review_status": "auto_approved",
                        "source_term_id": "2",
                    },
                ],
            )
            self.write_csv(
                review,
                fieldnames,
                [
                    {
                        "action_id": "term-3-merge_into",
                        "batch": "semantic_merge",
                        "action_type": "merge_into",
                        "review_status": "needs_review",
                        "source_term_id": "3",
                    }
                ],
            )

            round2_rows = prepare_round2_actions.build_round2_rows(
                self.read_csv(approved),
                self.read_csv(review),
                prepare_round2_actions.DEFAULT_BATCHES,
                [],
            )
            semantic_rows = prepare_round2_actions.build_semantic_review_rows(self.read_csv(review))
            prepare_round2_actions.write_rows(output_actions, fieldnames, round2_rows)
            prepare_round2_actions.write_rows(output_review, fieldnames, semantic_rows)
            summary.write_text(
                json.dumps(
                    prepare_round2_actions.build_summary(
                        round2_rows,
                        semantic_rows,
                        prepare_round2_actions.DEFAULT_BATCHES,
                        [],
                    ),
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

            self.assertEqual(self.read_csv(output_actions), [self.read_csv(approved)[0]])
            self.assertEqual(self.read_csv(output_review), self.read_csv(review))
            summary_data = json.loads(summary.read_text(encoding="utf-8"))
            self.assertEqual(summary_data["round2_actions"], 1)
            self.assertEqual(summary_data["semantic_review_rows"], 1)
            self.assertEqual(summary_data["round2_batches"], ["exact_merge"])

    def test_can_promote_selected_semantic_merge_to_round2_output(self) -> None:
        approved_rows = [
            {
                "action_id": "term-1-merge_into",
                "batch": "exact_merge",
                "action_type": "merge_into",
                "review_status": "auto_approved",
                "source_term_id": "1",
            }
        ]
        review_rows = [
            {
                "action_id": "term-3-merge_into",
                "batch": "semantic_merge",
                "action_type": "merge_into",
                "review_status": "needs_review",
                "source_term_id": "3",
            }
        ]

        rows = prepare_round2_actions.build_round2_rows(
            approved_rows,
            review_rows,
            prepare_round2_actions.DEFAULT_BATCHES,
            ["term-3-merge_into"],
        )

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["action_id"], "term-3-merge_into")
        self.assertEqual(rows[1]["review_status"], "approved")


if __name__ == "__main__":
    unittest.main()
