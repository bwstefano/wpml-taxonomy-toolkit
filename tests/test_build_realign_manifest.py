from __future__ import annotations

import unittest

from scripts import build_realign_manifest


class BuildRealignManifestTests(unittest.TestCase):
    def test_builds_realign_actions_for_recovered_terms_with_siblings(self) -> None:
        recovery_rows = [
            {
                "source_trid": "100",
                "source_lang": "pt",
                "new_slug": "yanomami",
                "current_slug": "yanomami",
            }
        ]
        export_rows = [
            {
                "trid": "100",
                "language_code": "pt",
                "term_id": "10",
                "term_taxonomy_id": "10",
                "name": "Yanomami",
                "slug": "yanomami",
                "count": "25",
            },
            {
                "trid": "100",
                "language_code": "en",
                "term_id": "11",
                "term_taxonomy_id": "11",
                "name": "Yanomami",
                "slug": "yanomami",
                "count": "7",
            },
        ]

        actions, summary = build_realign_manifest.build_realign_actions(recovery_rows, export_rows)

        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["batch"], "realign_translation_relationships")
        self.assertEqual(actions[0]["action_type"], "realign_translation_relationships")
        self.assertEqual(actions[0]["source_term_id"], "10")
        self.assertEqual(actions[0]["source_lang"], "pt")
        self.assertEqual(actions[0]["source_trid"], "100")
        self.assertEqual(actions[0]["current_slug"], "yanomami")
        self.assertEqual(summary["realign_actions_total"], 1)

    def test_skips_recovered_terms_without_siblings(self) -> None:
        recovery_rows = [
            {
                "source_trid": "200",
                "source_lang": "pt",
                "new_slug": "isolado",
                "current_slug": "isolado",
            }
        ]
        export_rows = [
            {
                "trid": "200",
                "language_code": "pt",
                "term_id": "20",
                "term_taxonomy_id": "20",
                "name": "Isolado",
                "slug": "isolado",
                "count": "1",
            }
        ]

        actions, summary = build_realign_manifest.build_realign_actions(recovery_rows, export_rows)

        self.assertEqual(actions, [])
        self.assertEqual(summary["realign_actions_total"], 0)


if __name__ == "__main__":
    unittest.main()
