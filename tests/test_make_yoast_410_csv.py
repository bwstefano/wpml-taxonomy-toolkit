from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from scripts import make_yoast_410_csv


class MakeYoast410CsvTests(unittest.TestCase):
    def write_csv(self, path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    def test_builds_deduplicated_410_rows_from_export_urls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            actions = root / "tag_actions_approved.csv"
            export = root / "tags_export.csv"

            self.write_csv(
                actions,
                ["batch", "action_type", "review_status", "source_term_id", "source_lang", "current_slug"],
                [
                    {
                        "batch": "delete_unused",
                        "action_type": "delete",
                        "review_status": "auto_approved",
                        "source_term_id": "10",
                        "source_lang": "pt",
                        "current_slug": "antiga",
                    },
                    {
                        "batch": "delete_unused",
                        "action_type": "delete",
                        "review_status": "auto_approved",
                        "source_term_id": "11",
                        "source_lang": "pt",
                        "current_slug": "duplicada",
                    },
                    {
                        "batch": "delete_unused",
                        "action_type": "delete",
                        "review_status": "needs_review",
                        "source_term_id": "12",
                        "source_lang": "pt",
                        "current_slug": "pendente",
                    },
                ],
            )
            self.write_csv(
                export,
                ["term_id", "archive_url"],
                [
                    {"term_id": "10", "archive_url": "https://example.org/tag/antiga/"},
                    {"term_id": "11", "archive_url": "https://example.org/tag/antiga/"},
                ],
            )

            rows = make_yoast_410_csv.build_rows(actions, export, "delete_unused")

            self.assertEqual(rows, [{"Origin": "/tag/antiga/", "Target": "", "Type": "410", "Format": "plain"}])

    def test_falls_back_to_language_slug_and_writes_unix_line_endings(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            actions = root / "tag_actions_approved.csv"
            export = root / "missing_export.csv"
            output = root / "yoast.csv"

            self.write_csv(
                actions,
                ["batch", "action_type", "review_status", "source_term_id", "source_lang", "current_slug"],
                [
                    {
                        "batch": "delete_unused",
                        "action_type": "delete",
                        "review_status": "approved",
                        "source_term_id": "20",
                        "source_lang": "es",
                        "current_slug": "vieja",
                    }
                ],
            )

            rows = make_yoast_410_csv.build_rows(actions, export, "delete_unused")
            make_yoast_410_csv.write_rows(output, rows)

            self.assertEqual(rows[0]["Origin"], "/es/tag/vieja/")
            data = output.read_bytes()
            self.assertIn(b"Origin,Target,Type,Format\n", data)
            self.assertNotIn(b"\r\n", data)


if __name__ == "__main__":
    unittest.main()
