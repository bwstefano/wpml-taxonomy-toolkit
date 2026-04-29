from __future__ import annotations

import unittest

from scripts import build_recovery_manifest


class BuildRecoveryManifestTests(unittest.TestCase):
    def test_builds_recovery_actions_for_missing_terms_with_posts(self) -> None:
        before_rows = [
            {
                "trid": "100",
                "language_code": "pt",
                "source_language_code": "",
                "term_id": "10",
                "term_taxonomy_id": "10",
                "name": "Altamira",
                "slug": "altamira",
                "count": "2",
                "object_ids": "101|102",
                "archive_url": "https://example.com/pt/tag/altamira/",
                "last_used_at": "2026-04-20 12:00:00",
            },
            {
                "trid": "200",
                "language_code": "pt",
                "source_language_code": "",
                "term_id": "20",
                "term_taxonomy_id": "20",
                "name": "Sem posts",
                "slug": "sem-posts",
                "count": "0",
                "object_ids": "",
                "archive_url": "",
                "last_used_at": "",
            },
        ]
        after_rows = [
            {
                "trid": "100",
                "language_code": "en",
                "source_language_code": "pt",
                "term_id": "11",
                "term_taxonomy_id": "11",
                "name": "Altamira",
                "slug": "altamira",
                "count": "3",
            }
        ]

        actions, summary = build_recovery_manifest.build_recovery_actions(before_rows, after_rows)

        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["batch"], "recover_translation")
        self.assertEqual(actions[0]["action_type"], "recover_translation")
        self.assertEqual(actions[0]["source_term_id"], "10")
        self.assertEqual(actions[0]["source_lang"], "pt")
        self.assertEqual(actions[0]["target_term_id"], "11")
        self.assertEqual(actions[0]["new_name"], "Altamira")
        self.assertEqual(actions[0]["new_slug"], "altamira")
        self.assertEqual(actions[0]["object_ids"], "101|102")
        self.assertEqual(summary["recovery_actions_total"], 1)
        self.assertEqual(summary["recovery_posts_total"], 2)
        self.assertEqual(summary["missing_with_posts_by_language"], {"pt": 1})
        self.assertEqual(summary["recovery_by_language"], {"pt": 1})

    def test_prefers_original_language_survivor_as_reference(self) -> None:
        before_rows = [
            {
                "trid": "300",
                "language_code": "pt",
                "source_language_code": "",
                "term_id": "30",
                "term_taxonomy_id": "30",
                "name": "Prodes",
                "slug": "prodes",
                "count": "1",
                "object_ids": "201",
            }
        ]
        after_rows = [
            {
                "trid": "300",
                "language_code": "es",
                "source_language_code": "pt",
                "term_id": "31",
                "term_taxonomy_id": "31",
                "name": "Prodes",
                "slug": "prodes",
                "count": "0",
            },
            {
                "trid": "300",
                "language_code": "en",
                "source_language_code": "",
                "term_id": "32",
                "term_taxonomy_id": "32",
                "name": "Prodes",
                "slug": "prodes",
                "count": "0",
            },
        ]

        actions, _summary = build_recovery_manifest.build_recovery_actions(before_rows, after_rows)

        self.assertEqual(actions[0]["target_term_id"], "32")
        self.assertEqual(actions[0]["target_lang"], "en")


if __name__ == "__main__":
    unittest.main()
