from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_partner_unification_actions.py"
SPEC = importlib.util.spec_from_file_location("build_partner_unification_actions", SCRIPT)
assert SPEC is not None
module = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(module)


class PartnerUnificationActionTests(unittest.TestCase):
    def test_builds_merge_actions_for_wpml_group(self) -> None:
        rows = [
            {
                "trid": "100",
                "language_code": "pt",
                "source_language_code": "",
                "term_id": "10",
                "term_taxonomy_id": "110",
                "name": "Parceiro Oficial",
                "slug": "parceiro-oficial",
                "count": "5",
                "object_ids": "1|2|3|4|5",
                "primary_object_ids": "1|3",
                "logo": "55",
                "partner_homepage_url": "https://example.org",
                "archive_url": "https://example.org/partners/parceiro-oficial/",
            },
            {
                "trid": "100",
                "language_code": "en",
                "source_language_code": "pt",
                "term_id": "11",
                "term_taxonomy_id": "111",
                "name": "Official Partner",
                "slug": "official-partner",
                "count": "1",
                "object_ids": "6",
                "primary_object_ids": "6",
                "logo": "",
                "partner_homepage_url": "",
                "archive_url": "https://example.org/partners/official-partner/",
            },
            {
                "trid": "100",
                "language_code": "es",
                "source_language_code": "pt",
                "term_id": "12",
                "term_taxonomy_id": "112",
                "name": "Aliado Oficial",
                "slug": "aliado-oficial",
                "count": "0",
                "object_ids": "",
                "primary_object_ids": "",
                "logo": "",
                "partner_homepage_url": "",
                "archive_url": "https://example.org/partners/aliado-oficial/",
            },
        ]

        actions, groups, summary = module.build_plan(
            rows,
            preferred_lang="pt",
            language_order=["pt", "en", "es"],
            review_status="needs_review",
            grouping="wpml_or_name",
        )

        self.assertEqual(len(actions), 2)
        self.assertEqual(groups[0]["canonical_term_id"], "10")
        self.assertEqual({action["source_term_id"] for action in actions}, {"11", "12"})
        self.assertTrue(all(action["target_term_id"] == "10" for action in actions))
        self.assertEqual(summary["actions"], 2)

        redirects = module.build_redirects(actions)
        self.assertEqual(len(redirects), 2)
        self.assertEqual(redirects[0]["target_archive_url"], "https://example.org/partners/parceiro-oficial/")

    def test_copies_missing_target_meta_from_source(self) -> None:
        rows = [
            {
                "trid": "200",
                "language_code": "pt",
                "source_language_code": "",
                "term_id": "20",
                "term_taxonomy_id": "220",
                "name": "Parceiro",
                "slug": "parceiro",
                "count": "10",
                "object_ids": "1|2",
                "primary_object_ids": "",
                "logo": "",
                "partner_homepage_url": "",
            },
            {
                "trid": "200",
                "language_code": "en",
                "source_language_code": "pt",
                "term_id": "21",
                "term_taxonomy_id": "221",
                "name": "Partner",
                "slug": "partner",
                "count": "1",
                "object_ids": "3",
                "primary_object_ids": "",
                "logo": "99",
                "partner_homepage_url": "https://partner.test",
            },
        ]

        actions, _, _ = module.build_plan(
            rows,
            preferred_lang="pt",
            language_order=["pt", "en", "es"],
            review_status="approved",
            grouping="wpml_or_name",
        )

        self.assertEqual(actions[0]["target_term_id"], "20")
        self.assertEqual(actions[0]["copy_logo"], "1")
        self.assertEqual(actions[0]["copy_partner_homepage_url"], "1")
        self.assertEqual(actions[0]["review_status"], "approved")

    def test_ignores_singletons_and_terms_without_trid(self) -> None:
        rows = [
            {
                "trid": "300",
                "language_code": "pt",
                "term_id": "30",
                "term_taxonomy_id": "330",
                "name": "Singleton",
                "slug": "singleton",
                "count": "1",
            },
            {
                "trid": "",
                "language_code": "",
                "term_id": "31",
                "term_taxonomy_id": "331",
                "name": "No WPML",
                "slug": "no-wpml",
                "count": "1",
            },
        ]

        actions, groups, summary = module.build_plan(
            rows,
            preferred_lang="pt",
            language_order=["pt", "en", "es"],
            review_status="needs_review",
            grouping="wpml_or_name",
        )

        self.assertEqual(actions, [])
        self.assertEqual(groups, [])
        self.assertEqual(summary["skipped_singletons"], 1)
        self.assertEqual(summary["skipped_without_trid"], 1)

    def test_connects_same_partner_name_across_different_trids(self) -> None:
        rows = [
            {
                "trid": "400",
                "language_code": "pt",
                "source_language_code": "",
                "term_id": "40",
                "term_taxonomy_id": "440",
                "name": "PlenaMata",
                "slug": "plenamata",
                "count": "10",
                "object_ids": "1|2|3",
            },
            {
                "trid": "401",
                "language_code": "en",
                "source_language_code": "",
                "term_id": "41",
                "term_taxonomy_id": "441",
                "name": "PlenaMata",
                "slug": "plenamata-2",
                "count": "5",
                "object_ids": "4|5",
            },
        ]

        actions, groups, summary = module.build_plan(
            rows,
            preferred_lang="pt",
            language_order=["pt", "en", "es"],
            review_status="needs_review",
            grouping="wpml_or_name",
        )

        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["canonical_term_id"], "40")
        self.assertEqual(groups[0]["trid"], "400|401")
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["source_term_id"], "41")
        self.assertEqual(actions[0]["target_term_id"], "40")
        self.assertEqual(summary["actionable_groups"], 1)

    def test_adds_reslug_action_after_merge_when_canonical_slug_is_suffix(self) -> None:
        rows = [
            {
                "trid": "500",
                "language_code": "en",
                "source_language_code": "",
                "term_id": "50",
                "term_taxonomy_id": "550",
                "name": "Ojo Público",
                "slug": "ojo-publico",
                "count": "1",
                "object_ids": "1",
                "archive_url": "https://example.org/en/partners/ojo-publico/",
            },
            {
                "trid": "500",
                "language_code": "pt",
                "source_language_code": "en",
                "term_id": "51",
                "term_taxonomy_id": "551",
                "name": "Ojo Público",
                "slug": "ojo-publico-2",
                "count": "10",
                "object_ids": "2|3|4",
                "archive_url": "https://example.org/partners/ojo-publico-2/",
            },
        ]

        actions, groups, summary = module.build_plan(
            rows,
            preferred_lang="pt",
            language_order=["pt", "en", "es"],
            review_status="needs_review",
            grouping="wpml_or_name",
        )

        self.assertEqual([action["action_type"] for action in actions], ["merge_partner", "reslug_partner"])
        self.assertEqual(actions[0]["source_term_id"], "50")
        self.assertEqual(actions[0]["target_term_id"], "51")
        self.assertEqual(actions[1]["target_term_id"], "51")
        self.assertEqual(actions[1]["new_slug"], "ojo-publico")
        self.assertEqual(actions[1]["new_archive_url"], "https://example.org/partners/ojo-publico/")
        self.assertEqual(groups[0]["needs_reslug"], "1")
        self.assertEqual(summary["merge_actions"], 1)
        self.assertEqual(summary["reslug_actions"], 1)

        redirects = module.build_redirects(actions)
        self.assertEqual(len(redirects), 2)
        self.assertEqual(redirects[0]["target_archive_url"], "https://example.org/partners/ojo-publico/")
        self.assertEqual(redirects[1]["source_archive_url"], "https://example.org/partners/ojo-publico-2/")


if __name__ == "__main__":
    unittest.main()
