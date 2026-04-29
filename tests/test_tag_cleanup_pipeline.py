from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import tag_cleanup_pipeline as pipeline


class TagCleanupPipelineTests(unittest.TestCase):
    def write_csv(self, path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)

    def test_unused_null_row_becomes_delete_action(self) -> None:
        rows = [
            {
                "trid": "",
                "language_code": "",
                "term_id": "10",
                "term_taxonomy_id": "10",
                "name": "frase perdida",
                "slug": "frase-perdida",
                "count": "0",
            }
        ]
        glossary, lookup = pipeline.load_glossary(None)
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        actions, redirects, summary = pipeline.build_actions(enriched, glossary)

        self.assertEqual(actions[0]["action_type"], "delete")
        self.assertEqual(actions[0]["review_status"], "needs_review")
        self.assertFalse(redirects)
        self.assertEqual(summary["delete_actions"], 1)

    def test_zero_count_translation_stub_is_not_unused_when_cluster_has_usage(self) -> None:
        rows = [
            {
                "trid": "100",
                "language_code": "en",
                "term_id": "10",
                "term_taxonomy_id": "10",
                "name": "gold",
                "slug": "gold",
                "count": "5",
            },
            {
                "trid": "100",
                "language_code": "pt",
                "term_id": "11",
                "term_taxonomy_id": "11",
                "name": "ouro",
                "slug": "ouro",
                "count": "0",
            },
            {
                "trid": "100",
                "language_code": "es",
                "term_id": "12",
                "term_taxonomy_id": "12",
                "name": "oro",
                "slug": "oro",
                "count": "0",
            },
        ]
        glossary = {
            "gold": {
                "pt_name": "ouro",
                "pt_slug": "ouro",
                "en_name": "gold",
                "en_slug": "gold",
                "es_name": "oro",
                "es_slug": "oro",
                "_exception_type": "",
            }
        }
        lookup = {
            pipeline.normalize_name_key("gold"): "gold",
            pipeline.normalize_name_key("ouro"): "gold",
            pipeline.normalize_name_key("oro"): "gold",
        }

        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        ouro = next(row for row in enriched if row["term_id"] == "11")
        oro = next(row for row in enriched if row["term_id"] == "12")

        self.assertEqual(ouro["cluster_total_count"], "5")
        self.assertEqual(ouro["group_total_count"], "5")
        self.assertNotIn("unused", ouro["flags"].split("|"))
        self.assertNotIn("unused", oro["flags"].split("|"))

        actions, redirects, summary = pipeline.build_actions(enriched, glossary)

        self.assertFalse(any(action["source_term_id"] == "11" and action["batch"] == "delete_unused" for action in actions))
        self.assertFalse(any(action["source_term_id"] == "12" and action["batch"] == "delete_unused" for action in actions))
        self.assertEqual(summary["delete_actions"], 0)
        self.assertFalse(redirects)

    def test_zero_count_cluster_row_is_not_unused_when_wpml_group_has_usage(self) -> None:
        rows = [
            {
                "trid": "300",
                "language_code": "en",
                "term_id": "30",
                "term_taxonomy_id": "30",
                "name": "gold",
                "slug": "gold",
                "count": "5",
            },
            {
                "trid": "300",
                "language_code": "es",
                "term_id": "31",
                "term_taxonomy_id": "31",
                "name": "oro",
                "slug": "oro",
                "count": "0",
            },
        ]
        glossary, lookup = pipeline.load_glossary(None)

        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        oro = next(row for row in enriched if row["term_id"] == "31")

        self.assertEqual(oro["cluster_total_count"], "0")
        self.assertEqual(oro["group_total_count"], "5")
        self.assertNotIn("unused", oro["flags"].split("|"))

        actions, _, summary = pipeline.build_actions(enriched, glossary)

        self.assertFalse(any(action["source_term_id"] == "31" and action["batch"] == "delete_unused" for action in actions))
        self.assertEqual(summary["delete_actions"], 0)

    def test_zero_count_translation_stub_is_not_unused_when_wpml_group_has_usage(self) -> None:
        rows = [
            {
                "trid": "1615995",
                "language_code": "en",
                "source_language_code": "es",
                "term_id": "12564",
                "term_taxonomy_id": "12564",
                "name": "Project Alpha partners",
                "slug": "project-alpha-partners",
                "count": "0",
            },
            {
                "trid": "1615995",
                "language_code": "pt",
                "source_language_code": "",
                "term_id": "12952",
                "term_taxonomy_id": "12952",
                "name": "Parceiros Project Alpha",
                "slug": "parceiros-project-alpha",
                "count": "221",
            },
        ]
        glossary, lookup = pipeline.load_glossary(None)

        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        stub = next(row for row in enriched if row["term_id"] == "12564")

        self.assertEqual(stub["cluster_total_count"], "0")
        self.assertEqual(stub["group_total_count"], "221")
        self.assertNotIn("unused", stub["flags"].split("|"))

        actions, redirects, summary = pipeline.build_actions(enriched, glossary)

        self.assertFalse(
            any(action["source_term_id"] == "12564" and action["batch"] == "delete_unused" for action in actions)
        )
        self.assertEqual(summary["delete_actions"], 0)
        self.assertFalse(redirects)

    def test_object_relationships_count_as_usage_for_delete_safety(self) -> None:
        rows = [
            {
                "trid": "221293",
                "language_code": "en",
                "term_id": "106",
                "term_taxonomy_id": "106",
                "name": "agricultural",
                "slug": "agricultural",
                "count": "0",
                "object_ids": "3570|6829|8181",
            }
        ]
        glossary, lookup = pipeline.load_glossary(None)

        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        row = enriched[0]

        self.assertEqual(row["cluster_total_count"], "3")
        self.assertEqual(row["group_total_count"], "3")
        self.assertNotIn("unused", row["flags"].split("|"))

        actions, _, summary = pipeline.build_actions(enriched, glossary)

        self.assertFalse(any(action["source_term_id"] == "106" and action["batch"] == "delete_unused" for action in actions))
        self.assertEqual(summary["delete_actions"], 0)

    def test_cluster_with_zero_usage_in_all_languages_is_marked_unused(self) -> None:
        rows = [
            {
                "trid": "200",
                "language_code": "en",
                "term_id": "20",
                "term_taxonomy_id": "20",
                "name": "gold",
                "slug": "gold",
                "count": "0",
            },
            {
                "trid": "200",
                "language_code": "pt",
                "term_id": "21",
                "term_taxonomy_id": "21",
                "name": "ouro",
                "slug": "ouro",
                "count": "0",
            },
            {
                "trid": "200",
                "language_code": "es",
                "term_id": "22",
                "term_taxonomy_id": "22",
                "name": "oro",
                "slug": "oro",
                "count": "0",
            },
        ]
        glossary = {
            "gold": {
                "pt_name": "ouro",
                "pt_slug": "ouro",
                "en_name": "gold",
                "en_slug": "gold",
                "es_name": "oro",
                "es_slug": "oro",
                "_exception_type": "",
            }
        }
        lookup = {
            pipeline.normalize_name_key("gold"): "gold",
            pipeline.normalize_name_key("ouro"): "gold",
            pipeline.normalize_name_key("oro"): "gold",
        }

        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)

        for row in enriched:
            self.assertEqual(row["cluster_total_count"], "0")
            self.assertIn("unused", row["flags"].split("|"))

        actions, _, summary = pipeline.build_actions(enriched, glossary)
        delete_ids = {action["source_term_id"] for action in actions if action["batch"] == "delete_unused"}

        self.assertEqual(delete_ids, {"20", "21", "22"})
        self.assertEqual(summary["delete_actions"], 3)

    def test_duplicate_low_count_variant_merges_into_canonical(self) -> None:
        rows = [
            {
                "trid": "100",
                "language_code": "pt",
                "term_id": "1",
                "term_taxonomy_id": "1",
                "name": "mudança climática",
                "slug": "mudanca-climatica",
                "count": "12",
            },
            {
                "trid": "200",
                "language_code": "pt",
                "term_id": "2",
                "term_taxonomy_id": "2",
                "name": "mudanca climatica",
                "slug": "mudanca-climatica-2",
                "count": "1",
            },
        ]
        glossary = {
            "climate-change": {
                "pt_name": "mudança climática",
                "pt_slug": "mudanca-climatica",
                "en_name": "climate change",
                "en_slug": "climate-change",
                "es_name": "cambio climático",
                "es_slug": "cambio-climatico",
                "_exception_type": "",
            }
        }
        lookup = {
            pipeline.normalize_name_key("mudança climática"): "climate-change",
            pipeline.normalize_name_key("mudanca climatica"): "climate-change",
        }
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        actions, redirects, summary = pipeline.build_actions(enriched, glossary)

        merge = next(action for action in actions if action["source_term_id"] == "2" and action["action_type"] == "merge_into")
        self.assertEqual(merge["review_status"], "auto_approved")
        self.assertEqual(merge["target_term_id"], "1")
        self.assertEqual(merge["target_name"], "mudança climática")
        self.assertEqual(merge["target_slug"], "mudanca-climatica")
        self.assertEqual(merge["target_count"], "12")
        self.assertEqual(merge["target_lang"], "pt")
        self.assertTrue(any(redirect["source_term_id"] == "2" for redirect in redirects))
        self.assertEqual(summary["merge_actions"], 1)

    def test_legacy_ptpt_and_missing_translations_generate_expected_actions(self) -> None:
        rows = [
            {
                "trid": "62243",
                "language_code": "pt",
                "term_id": "5662",
                "term_taxonomy_id": "5662",
                "name": "deforestation",
                "slug": "deforestation-pt",
                "count": "614",
            },
            {
                "trid": "62243",
                "language_code": "pt-pt",
                "term_id": "1739",
                "term_taxonomy_id": "2",
                "name": "deforestation",
                "slug": "deforestation",
                "count": "612",
            },
        ]
        glossary = {
            "deforestation": {
                "pt_name": "desmatamento",
                "pt_slug": "desmatamento",
                "en_name": "deforestation",
                "en_slug": "deforestation",
                "es_name": "deforestación",
                "es_slug": "deforestacion",
                "_exception_type": "",
            }
        }
        lookup = {pipeline.normalize_name_key("deforestation"): "deforestation"}
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        actions, redirects, summary = pipeline.build_actions(enriched, glossary)

        rebind = next(action for action in actions if action["action_type"] == "rebind_translation")
        self.assertEqual(rebind["target_term_id"], "5662")
        self.assertEqual(rebind["target_name"], "deforestation")
        self.assertEqual(rebind["target_slug"], "deforestation-pt")
        self.assertEqual(rebind["target_count"], "614")
        self.assertEqual(rebind["review_status"], "auto_approved")

        translations = [action for action in actions if action["action_type"] == "create_translation"]
        self.assertEqual({action["target_lang"] for action in translations}, {"en", "es"})
        self.assertGreaterEqual(summary["create_translation_actions"], 2)
        self.assertTrue(any(redirect["reason"] == "legacy_ptpt" for redirect in redirects))

    def test_same_slug_policy_defaults_to_true_for_identical_cross_language_slugs(self) -> None:
        rows = [
            {
                "trid": "1",
                "language_code": "pt",
                "term_id": "101",
                "term_taxonomy_id": "101",
                "name": "Amazon",
                "slug": "amazon-pt",
                "count": "10",
            }
        ]
        glossary = {
            "amazon": {
                "pt_name": "Amazon",
                "pt_slug": "amazon",
                "en_name": "Amazon",
                "en_slug": "amazon",
                "es_name": "Amazon",
                "es_slug": "amazon",
                "_exception_type": "proper_noun",
            }
        }
        lookup = {pipeline.normalize_name_key("Amazon"): "amazon"}
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        actions, _, _ = pipeline.build_actions(enriched, glossary, same_slug_supported=True)

        create_actions = [action for action in actions if action["action_type"] == "create_translation"]
        self.assertEqual({action["new_slug"] for action in create_actions}, {"amazon"})

    def test_same_slug_policy_can_suffix_non_pt_languages_when_disabled(self) -> None:
        rows = [
            {
                "trid": "1",
                "language_code": "pt",
                "term_id": "101",
                "term_taxonomy_id": "101",
                "name": "Amazon",
                "slug": "amazon",
                "count": "10",
            }
        ]
        glossary = {
            "amazon": {
                "pt_name": "Amazon",
                "pt_slug": "amazon",
                "en_name": "Amazon",
                "en_slug": "amazon",
                "es_name": "Amazon",
                "es_slug": "amazon",
                "_exception_type": "proper_noun",
            }
        }
        lookup = {pipeline.normalize_name_key("Amazon"): "amazon"}
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        actions, _, _ = pipeline.build_actions(enriched, glossary, same_slug_supported=False)

        create_actions = {action["target_lang"]: action["new_slug"] for action in actions if action["action_type"] == "create_translation"}
        self.assertEqual(create_actions["en"], "amazon-en")
        self.assertEqual(create_actions["es"], "amazon-es")

    def test_glossary_can_translate_explicit_proper_noun_by_language(self) -> None:
        rows = [
            {
                "trid": "1",
                "language_code": "pt",
                "term_id": "101",
                "term_taxonomy_id": "101",
                "name": "Brazil",
                "slug": "brazil-pt",
                "count": "10",
            }
        ]
        glossary = {
            "brazil": {
                "pt_name": "Brasil",
                "pt_slug": "brasil",
                "en_name": "Brazil",
                "en_slug": "brazil",
                "es_name": "Brasil",
                "es_slug": "brasil",
                "_exception_type": "proper_noun",
            }
        }
        lookup = {pipeline.normalize_name_key("Brazil"): "brazil", pipeline.normalize_name_key("Brasil"): "brazil"}
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        actions, _, _ = pipeline.build_actions(enriched, glossary)

        rename = next(action for action in actions if action["action_type"] == "rename")
        self.assertEqual(rename["new_name"], "Brasil")
        self.assertEqual(rename["review_status"], "auto_approved")

    def test_spellcheck_suggestion_generates_rename(self) -> None:
        rows = [
            {
                "trid": "10",
                "language_code": "es",
                "term_id": "500",
                "term_taxonomy_id": "500",
                "name": "Contaminacion",
                "slug": "contaminacion",
                "count": "9",
            }
        ]
        glossary, lookup = pipeline.load_glossary(None)
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        spellcheck = {
            "500": {
                "term_id": "500",
                "language_code": "es",
                "suggested_name": "Contaminación",
                "confidence": "0.98",
                "review_required": "0",
                "reason": "Correct spelling based on Hunspell dictionary suggestions.",
            }
        }
        actions, _, _ = pipeline.build_actions(enriched, glossary, spellcheck_suggestions=spellcheck)

        rename = next(action for action in actions if action["action_type"] == "rename")
        self.assertEqual(rename["new_name"], "Contaminación")
        self.assertEqual(rename["review_status"], "auto_approved")

    def test_spellcheck_whitelist_can_skip_full_term(self) -> None:
        rows = [
            {
                "trid": "10",
                "language_code": "pt",
                "term_id": "501",
                "term_taxonomy_id": "501",
                "name": "Arara do Rio Amônia",
                "slug": "arara-do-rio-amonia",
                "count": "9",
                "exception_type": "",
            }
        ]

        class DummyChecker:
            def __init__(self) -> None:
                self.calls: list[tuple[str, list[str]]] = []

            def check_tokens(self, language_code: str, tokens: list[str]) -> dict[str, dict[str, object]]:
                self.calls.append((language_code, tokens))
                return {}

        checker = DummyChecker()
        suggestions, summary = pipeline.build_spellcheck_suggestions(
            rows,
            checker,  # type: ignore[arg-type]
            whitelist={"Arara do Rio Amônia"},
        )

        self.assertEqual(suggestions, [])
        self.assertEqual(summary["rows_considered"], 0)
        self.assertEqual(checker.calls, [])

    def test_glossary_ignores_ambiguous_aliases_and_preserves_canonicals(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            path = Path(tempdir) / "glossary.csv"
            self.write_csv(
                path,
                ["cluster_key", "pt_name", "pt_slug", "en_name", "en_slug", "es_name", "es_slug", "exception_type", "aliases"],
                [
                    {
                        "cluster_key": "one",
                        "pt_name": "Povo Um",
                        "pt_slug": "povo-um",
                        "en_name": "Povo Um",
                        "en_slug": "povo-um",
                        "es_name": "Povo Um",
                        "es_slug": "povo-um",
                        "exception_type": "proper_noun",
                        "aliases": "Nome Compartilhado|Povo Dois",
                    },
                    {
                        "cluster_key": "two",
                        "pt_name": "Povo Dois",
                        "pt_slug": "povo-dois",
                        "en_name": "Povo Dois",
                        "en_slug": "povo-dois",
                        "es_name": "Povo Dois",
                        "es_slug": "povo-dois",
                        "exception_type": "proper_noun",
                        "aliases": "Nome Compartilhado",
                    },
                ],
            )

            _, lookup = pipeline.load_glossary(path)

        self.assertNotIn(pipeline.normalize_name_key("Nome Compartilhado"), lookup)
        self.assertEqual(lookup[pipeline.normalize_name_key("Povo Dois")], "two")

    def test_translation_suggestion_generates_missing_translation(self) -> None:
        rows = [
            {
                "trid": "11",
                "language_code": "pt",
                "term_id": "600",
                "term_taxonomy_id": "600",
                "name": "barragens",
                "slug": "barragens",
                "count": "15",
            }
        ]
        glossary, lookup = pipeline.load_glossary(None)
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)
        translations = {
            "barragens": {
                "cluster_key": "barragens",
                "pt_name": "barragens",
                "en_name": "dams",
                "es_name": "represas",
                "exception_type": "",
                "confidence": "0.97",
                "review_required": "0",
            }
        }
        actions, _, _ = pipeline.build_actions(enriched, glossary, translation_suggestions=translations)

        create_actions = [action for action in actions if action["action_type"] == "create_translation"]
        self.assertEqual({action["target_lang"] for action in create_actions}, {"en", "es"})
        self.assertEqual({action["review_status"] for action in create_actions}, {"auto_approved"})

    def test_complete_wpml_group_with_different_cluster_keys_does_not_generate_translation(self) -> None:
        rows = [
            {
                "trid": "222928",
                "language_code": "en",
                "term_id": "1709",
                "term_taxonomy_id": "1756",
                "name": "president",
                "slug": "president",
                "count": "1",
            },
            {
                "trid": "222928",
                "language_code": "es",
                "term_id": "15125",
                "term_taxonomy_id": "15125",
                "name": "presidente",
                "slug": "presidente",
                "count": "0",
            },
            {
                "trid": "222928",
                "language_code": "pt",
                "term_id": "8214",
                "term_taxonomy_id": "8214",
                "name": "presidente",
                "slug": "presidente",
                "count": "1",
            },
        ]
        glossary, lookup = pipeline.load_glossary(None)
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)

        self.assertTrue(any(row["cluster_key"] == "president" for row in enriched))
        self.assertTrue(any(row["cluster_key"] == "presidente" for row in enriched))
        self.assertFalse(any("missing_translation" in row["flags"].split("|") for row in enriched))

        translations = {
            "president": {
                "cluster_key": "president",
                "pt_name": "presidente",
                "en_name": "president",
                "es_name": "presidente",
                "confidence": "0.99",
                "review_required": "0",
            }
        }
        actions, _, summary = pipeline.build_actions(enriched, glossary, translation_suggestions=translations)

        self.assertFalse(any(action["action_type"] == "create_translation" for action in actions))
        self.assertEqual(summary["create_translation_actions"], 0)

    def test_translation_candidates_are_wpml_group_aware(self) -> None:
        rows = [
            {
                "trid": "222928",
                "language_code": "en",
                "term_id": "1709",
                "term_taxonomy_id": "1756",
                "name": "president",
                "slug": "president",
                "count": "1",
            },
            {
                "trid": "222928",
                "language_code": "es",
                "term_id": "15125",
                "term_taxonomy_id": "15125",
                "name": "presidente",
                "slug": "presidente",
                "count": "0",
            },
            {
                "trid": "222928",
                "language_code": "pt",
                "term_id": "8214",
                "term_taxonomy_id": "8214",
                "name": "presidente",
                "slug": "presidente",
                "count": "1",
            },
        ]
        glossary, lookup = pipeline.load_glossary(None)
        enriched = pipeline.build_enriched_rows(rows, glossary, lookup)

        self.assertEqual(pipeline.build_translation_candidates(enriched), [])

    def test_review_command_writes_decisions_template(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            temp_path = Path(tempdir)
            actions_path = temp_path / "tag_actions.csv"
            approved_path = temp_path / "tag_actions_approved.csv"
            review_path = temp_path / "review_required.csv"
            summary_path = temp_path / "review_summary.json"

            self.write_csv(
                actions_path,
                pipeline.ACTION_FIELDS,
                [
                    {
                        "action_id": "term-1-merge_into",
                        "batch": "semantic_merge",
                        "action_type": "merge_into",
                        "risk": "high",
                        "source_term_id": "1",
                        "source_lang": "pt",
                        "target_cluster": "amazonia",
                        "target_term_id": "2",
                        "target_ttid": "2",
                        "target_trid": "100",
                        "target_lang": "pt",
                        "target_name": "Amazônia",
                        "target_slug": "amazonia",
                        "target_count": "59",
                        "reason": "Needs editorial review.",
                        "confidence": "0.63",
                        "review_status": "needs_review",
                        "flags": "duplicate_cluster",
                        "current_name": "amazonia",
                        "current_slug": "amazonia-2",
                        "current_count": "32",
                    }
                ],
            )

            exit_code = pipeline.command_review(
                type(
                    "Args",
                    (),
                    {
                        "input": actions_path,
                        "approved_output": approved_path,
                        "review_output": review_path,
                        "decisions": None,
                        "summary": summary_path,
                    },
                )()
            )

            decisions_path = temp_path / "review_decisions.csv"
            with decisions_path.open(newline="") as handle:
                decisions = list(csv.DictReader(handle))

            self.assertEqual(exit_code, 0)
            self.assertTrue(approved_path.exists())
            self.assertTrue(review_path.exists())
            self.assertTrue(decisions_path.exists())
            self.assertEqual(decisions[0]["action_id"], "term-1-merge_into")
            self.assertEqual(decisions[0]["review_status"], "needs_review")
            self.assertEqual(decisions[0]["notes"], "")
            self.assertEqual(decisions[0]["current_name"], "amazonia")
            self.assertEqual(decisions[0]["target_name"], "Amazônia")
            self.assertEqual(decisions[0]["target_lang"], "pt")

    def test_review_command_refreshes_context_columns_in_existing_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            temp_path = Path(tempdir)
            actions_path = temp_path / "tag_actions.csv"
            decisions_path = temp_path / "review_decisions.csv"

            self.write_csv(
                actions_path,
                pipeline.ACTION_FIELDS,
                [
                    {
                        "action_id": "term-1-merge_into",
                        "batch": "semantic_merge",
                        "action_type": "merge_into",
                        "risk": "high",
                        "target_term_id": "2",
                        "target_lang": "es",
                        "target_name": "brasil",
                        "target_slug": "brasil-es",
                        "target_count": "57",
                        "review_status": "needs_review",
                        "current_name": "Brazil",
                    }
                ],
            )
            self.write_csv(
                decisions_path,
                ["action_id", "review_status", "notes", "target_lang", "target_name"],
                [
                    {
                        "action_id": "term-1-merge_into",
                        "review_status": "approved",
                        "notes": "Confirmed.",
                        "target_lang": "",
                        "target_name": "",
                    }
                ],
            )

            pipeline.command_review(
                type(
                    "Args",
                    (),
                    {
                        "input": actions_path,
                        "approved_output": temp_path / "tag_actions_approved.csv",
                        "review_output": temp_path / "review_required.csv",
                        "decisions": decisions_path,
                        "summary": temp_path / "review_summary.json",
                    },
                )()
            )

            with decisions_path.open(newline="") as handle:
                decisions = list(csv.DictReader(handle))

            self.assertEqual(decisions[0]["review_status"], "approved")
            self.assertEqual(decisions[0]["notes"], "Confirmed.")
            self.assertEqual(decisions[0]["target_lang"], "es")
            self.assertEqual(decisions[0]["target_name"], "brasil")

    def test_review_decisions_reject_invalid_status(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            temp_path = Path(tempdir)
            actions_path = temp_path / "tag_actions.csv"
            decisions_path = temp_path / "review_decisions.csv"

            self.write_csv(
                actions_path,
                pipeline.ACTION_FIELDS,
                [
                    {
                        "action_id": "term-1-merge_into",
                        "batch": "semantic_merge",
                        "action_type": "merge_into",
                        "risk": "high",
                        "review_status": "needs_review",
                    }
                ],
            )
            self.write_csv(
                decisions_path,
                ["action_id", "review_status", "notes"],
                [{"action_id": "term-1-merge_into", "review_status": "approve", "notes": ""}],
            )

            with self.assertRaises(ValueError):
                pipeline.command_review(
                    type(
                        "Args",
                        (),
                        {
                            "input": actions_path,
                            "approved_output": temp_path / "tag_actions_approved.csv",
                            "review_output": temp_path / "review_required.csv",
                            "decisions": decisions_path,
                            "summary": temp_path / "review_summary.json",
                        },
                    )()
                )

    def test_cli_all_writes_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tempdir:
            temp_path = Path(tempdir)
            input_path = temp_path / "input.csv"
            glossary_path = temp_path / "glossary.csv"
            out_dir = temp_path / "out"

            self.write_csv(
                input_path,
                ["trid", "language_code", "term_id", "term_taxonomy_id", "name", "slug", "count"],
                [
                    {
                        "trid": "1",
                        "language_code": "pt",
                        "term_id": "101",
                        "term_taxonomy_id": "101",
                        "name": "mudança climática",
                        "slug": "mudanca-climatica",
                        "count": "4",
                    }
                ],
            )
            self.write_csv(
                glossary_path,
                ["cluster_key", "pt_name", "pt_slug", "en_name", "en_slug", "es_name", "es_slug", "exception_type", "aliases"],
                [
                    {
                        "cluster_key": "climate-change",
                        "pt_name": "mudança climática",
                        "pt_slug": "mudanca-climatica",
                        "en_name": "climate change",
                        "en_slug": "climate-change",
                        "es_name": "cambio climático",
                        "es_slug": "cambio-climatico",
                        "exception_type": "",
                        "aliases": "mudanca climatica|climate change|cambio climatico",
                    }
                ],
            )

            exit_code = pipeline.command_all(
                type(
                    "Args",
                    (),
                    {
                        "input": input_path,
                        "out_dir": out_dir,
                        "glossary": glossary_path,
                        "decisions": None,
                        "wpml_same_slug_supported": True,
                        "run_spellcheck": "off",
                        "run_translation": "off",
                        "whitelist": temp_path / "editorial_whitelist.txt",
                        "hunspell_command": "hunspell",
                        "hunspell_dict_pt": "pt_BR",
                        "hunspell_dict_en": "en_US",
                        "hunspell_dict_es": "es_ES",
                        "api_key_env": "OPENAI_API_KEY",
                        "openai_model": "gpt-5.4",
                        "openai_api_url": pipeline.DEFAULT_OPENAI_API_URL,
                        "openai_timeout": 180,
                        "translation_batch_size": 100,
                    },
                )()
            )

            self.assertEqual(exit_code, 0)
            self.assertTrue((out_dir / "tags_export.csv").exists())
            self.assertTrue((out_dir / "input.csv").exists())
            self.assertTrue((out_dir / "glossary.csv").exists())
            self.assertTrue((out_dir / "tags_enriched.csv").exists())
            self.assertTrue((out_dir / "tag_spellcheck_suggestions.csv").exists())
            self.assertTrue((out_dir / "tag_translation_suggestions.csv").exists())
            self.assertTrue((out_dir / "tag_actions.csv").exists())
            self.assertTrue((out_dir / "tag_actions_approved.csv").exists())
            self.assertTrue((out_dir / "review_required.csv").exists())
            self.assertTrue((out_dir / "review_decisions.csv").exists())


if __name__ == "__main__":
    unittest.main()
