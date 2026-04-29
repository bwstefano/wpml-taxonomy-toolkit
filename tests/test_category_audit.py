from __future__ import annotations

import unittest

from scripts import category_audit


class CategoryAuditTests(unittest.TestCase):
    def test_detects_missing_translation_and_duplicate_language(self) -> None:
        rows = [
            {
                "trid": "100",
                "language_code": "pt",
                "term_id": "10",
                "name": "Regiao",
                "slug": "regiao",
                "count": "1",
            },
            {
                "trid": "100",
                "language_code": "en",
                "term_id": "11",
                "name": "Regions",
                "slug": "regions",
                "count": "1",
            },
            {
                "trid": "100",
                "language_code": "en",
                "term_id": "12",
                "name": "Regions duplicate",
                "slug": "regions-2",
                "count": "0",
            },
        ]

        result = category_audit.audit(rows)

        self.assertEqual(result["summary"]["missing_translation_rows"], 1)
        self.assertEqual(result["gaps"][0]["missing_language"], "es")
        self.assertEqual(result["summary"]["duplicate_language_groups"], 1)
        self.assertEqual(result["duplicates"][0]["language_code"], "en")

    def test_detects_split_translation_candidates_across_trids(self) -> None:
        rows = [
            {
                "trid": "100",
                "language_code": "pt",
                "term_id": "10",
                "name": "Agua",
                "slug": "water-pt",
                "count": "5",
            },
            {
                "trid": "200",
                "language_code": "en",
                "term_id": "11",
                "name": "Water",
                "slug": "water",
                "count": "3",
            },
            {
                "trid": "300",
                "language_code": "es",
                "term_id": "12",
                "name": "Agua",
                "slug": "water-es",
                "count": "2",
            },
        ]

        result = category_audit.audit(rows)

        self.assertEqual(result["summary"]["split_translation_candidates"], 1)
        self.assertEqual(result["split_candidates"][0]["concept_key"], "water")
        self.assertEqual(result["split_candidates"][0]["issue"], "possible_split_translation_trids")

    def test_detects_public_label_issue_without_wpml_trids(self) -> None:
        rows = [
            {
                "trid": "",
                "language_code": "en",
                "term_id": "10",
                "name": "Visualizacao de dados",
                "slug": "dataviz-pt-en",
                "count": "1",
            }
        ]

        result = category_audit.audit(rows)

        self.assertEqual(result["summary"]["wpml_identity_available"], 0)
        self.assertEqual(result["summary"]["label_issue_rows"], 1)
        self.assertEqual(result["label_issues"][0]["concept_key"], "data_visualization")


if __name__ == "__main__":
    unittest.main()
