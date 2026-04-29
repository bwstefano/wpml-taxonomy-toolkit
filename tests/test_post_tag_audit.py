from __future__ import annotations

import unittest

from scripts import post_tag_audit as audit


class PostTagAuditTests(unittest.TestCase):
    def test_prepare_context_filters_external_anexos_and_keeps_project_context(self) -> None:
        posts = [
            {
                "post_id": "101",
                "post_language": "pt",
                "post_status": "publish",
                "post_type": "post",
                "title": "Valid post",
                "summary": "",
                "opening_paragraphs": "Body",
                "content_hash": "hash-101",
                "current_tag_ids": "10|20",
                "current_tag_count": "2",
                "has_external_post": "0",
                "has_anexos": "0",
            },
            {
                "post_id": "102",
                "post_language": "pt",
                "post_status": "publish",
                "post_type": "post",
                "title": "External",
                "summary": "",
                "opening_paragraphs": "Body",
                "content_hash": "hash-102",
                "current_tag_ids": "10",
                "current_tag_count": "1",
                "has_external_post": "1",
                "has_anexos": "0",
            },
            {
                "post_id": "103",
                "post_language": "en",
                "post_status": "publish",
                "post_type": "post",
                "title": "Attachment",
                "summary": "",
                "opening_paragraphs": "Body",
                "content_hash": "hash-103",
                "current_tag_ids": "10|30",
                "current_tag_count": "2",
                "has_external_post": "0",
                "has_anexos": "0",
            },
            {
                "post_id": "104",
                "post_language": "pt",
                "post_status": "publish",
                "post_type": "post",
                "title": "No rare tags",
                "summary": "",
                "opening_paragraphs": "Body",
                "content_hash": "hash-104",
                "current_tag_ids": "40",
                "current_tag_count": "1",
                "has_external_post": "0",
                "has_anexos": "0",
            },
        ]
        tags = {
            "10": {
                "term_id": "10",
                "name": "rare tag",
                "slug": "rare-tag",
                "cluster_key": "rare-tag",
                "cluster_total_count": "1",
                "exception_type": "",
            },
            "20": {
                "term_id": "20",
                "name": "Special Project Alpha",
                "slug": "special-project-alpha",
                "cluster_key": "special-project-alpha",
                "cluster_total_count": "75",
                "exception_type": "proper_noun",
            },
            "30": {
                "term_id": "30",
                "name": "attachments",
                "slug": "attachments",
                "cluster_key": "attachments",
                "cluster_total_count": "4",
                "exception_type": "",
            },
            "40": {
                "term_id": "40",
                "name": "Amazon",
                "slug": "amazon",
                "cluster_key": "amazonia",
                "cluster_total_count": "200",
                "exception_type": "",
            },
        }

        rows, summary = audit.enrich_post_context(
            posts,
            tags,
            project_clusters={"special-project-alpha"},
            anexos_clusters={"anexos", "attachments"},
            mode=audit.DEFAULT_MODE,
            model=audit.DEFAULT_MODEL,
        )
        by_post = {row["post_id"]: row for row in rows}

        self.assertEqual(summary["eligible_posts"], 1)
        self.assertEqual(by_post["101"]["eligibility_status"], "eligible")
        self.assertEqual(by_post["101"]["project_protected_tag_ids"], "20")
        self.assertEqual(by_post["101"]["proper_noun_tag_ids"], "20")
        self.assertIn("external_post", by_post["102"]["eligibility_reasons"])
        self.assertIn("has_anexos", by_post["103"]["eligibility_reasons"])
        self.assertIn("no_low_count_cluster", by_post["104"]["eligibility_reasons"])

    def test_schema_validation_never_keeps_outside_term_ids(self) -> None:
        post = {
            "post_id": "201",
            "post_language": "pt",
            "current_tag_ids": "10|20",
            "cache_key": "cache",
        }
        suggestion = audit.normalize_suggestion(
            post,
            {
                "keep_term_ids": ["10"],
                "remove_term_ids": ["20", "999"],
                "confidence": 0.91,
                "needs_editorial_review": False,
                "rationale_by_term": [
                    {"term_id": "20", "decision": "remove", "rationale": "Clearly unrelated."},
                    {"term_id": "999", "decision": "remove", "rationale": "Invalid."},
                ],
            },
            audit.DEFAULT_MODEL,
        )

        self.assertEqual(suggestion["remove_term_ids"], "20")
        self.assertNotIn("999", suggestion["keep_term_ids"])
        self.assertNotIn("999", suggestion["remove_term_ids"])
        self.assertIn("term_ids_outside_current:999", suggestion["validation_errors"])
        self.assertEqual(suggestion["needs_editorial_review"], "1")

    def test_project_protected_tag_never_becomes_action(self) -> None:
        context = {
            "301": {
                "post_id": "301",
                "post_language": "pt",
                "post_status": "publish",
                "post_type": "post",
                "current_tag_ids": "20",
                "project_protected_tag_ids": "20",
                "has_external_post": "0",
                "has_anexos": "0",
                "eligibility_status": "eligible",
                "content_hash": "hash",
            }
        }
        tags = {
            "20": {
                "term_id": "20",
                "term_taxonomy_id": "200",
                "trid": "300",
                "language_code": "pt",
                "name": "Cross-Border Project Gamma",
                "slug": "cross-border-project-gamma",
                "cluster_key": "cross-border-project-gamma",
                "cluster_total_count": "54",
            }
        }
        review = [
            {
                "review_id": "post-301-term-20-remove",
                "post_id": "301",
                "term_id": "20",
                "is_low_count": "0",
                "is_proper_noun": "1",
                "rationale": "Approved by mistake.",
                "confidence": "0.95",
                "review_status": "approved",
                "flags": "",
            }
        ]

        actions, summary = audit.build_post_tag_actions(review, context, tags)

        self.assertEqual(actions, [])
        self.assertEqual(summary["skipped"]["project_protected"], 1)

    def test_response_schema_allows_only_remove_only_top_level_fields(self) -> None:
        schema = audit.response_schema()
        self.assertEqual(
            set(schema["properties"].keys()),
            {"keep_term_ids", "remove_term_ids", "confidence", "needs_editorial_review", "rationale_by_term"},
        )
        self.assertFalse(schema["additionalProperties"])

    def test_term_quality_schema_is_strict(self) -> None:
        schema = audit.term_quality_schema()
        self.assertEqual(
            set(schema["properties"].keys()),
            {"quality_label", "genericity_score", "keep_bias", "needs_editorial_review", "rationale"},
        )
        self.assertFalse(schema["additionalProperties"])

    def test_tag_merge_schema_is_strict(self) -> None:
        schema = audit.tag_merge_schema()
        self.assertEqual(
            set(schema["properties"].keys()),
            {"decision", "merge_type", "preferred_target_term_id", "confidence", "needs_editorial_review", "rationale"},
        )
        self.assertFalse(schema["additionalProperties"])

    def test_acronym_rename_schema_is_strict(self) -> None:
        schema = audit.acronym_rename_schema()
        self.assertEqual(
            set(schema["properties"].keys()),
            {"decision", "suggested_name", "expanded_name", "acronym", "confidence", "needs_editorial_review", "rationale"},
        )
        self.assertFalse(schema["additionalProperties"])

    def test_language_rename_schema_is_strict(self) -> None:
        schema = audit.language_rename_schema()
        self.assertEqual(
            set(schema["properties"].keys()),
            {
                "decision",
                "detected_language",
                "suggested_name",
                "suggested_slug",
                "confidence",
                "needs_editorial_review",
                "rationale",
            },
        )
        self.assertFalse(schema["additionalProperties"])

    def test_translation_gap_schema_is_strict(self) -> None:
        schema = audit.translation_gap_schema()
        self.assertEqual(
            set(schema["properties"].keys()),
            {
                "decision",
                "concept_relationship",
                "existing_target_term_id",
                "suggested_name",
                "suggested_slug",
                "confidence",
                "needs_editorial_review",
                "rationale",
            },
        )
        self.assertFalse(schema["additionalProperties"])

    def test_acronym_candidates_include_upper_lower_title_and_cop(self) -> None:
        rows = [
            {"name": "ANM", "slug": "anm", "cluster_key": "anm", "cluster_total_count": "3"},
            {"name": "fospa", "slug": "fospa", "cluster_key": "fospa", "cluster_total_count": "3"},
            {"name": "Funai", "slug": "funai", "cluster_key": "funai", "cluster_total_count": "20"},
            {"name": "COP26", "slug": "cop26", "cluster_key": "cop26", "cluster_total_count": "4"},
            {"name": "rio", "slug": "rio", "cluster_key": "rio", "cluster_total_count": "4"},
        ]

        results = [audit.is_acronym_rename_candidate(row) for row in rows]

        self.assertEqual(results[0], (True, "uppercase_acronym"))
        self.assertEqual(results[1], (True, "lowercase_acronym_candidate"))
        self.assertEqual(results[2], (True, "mixed_case_acronym"))
        self.assertEqual(results[3], (True, "cop_tag"))
        self.assertEqual(results[4], (False, ""))

    def test_build_acronym_rename_candidates_uses_post_evidence(self) -> None:
        tags = [
            {
                "term_id": "10",
                "term_taxonomy_id": "10",
                "trid": "10",
                "language_code": "pt",
                "name": "ANM",
                "slug": "anm",
                "count": "1",
                "cluster_key": "anm",
                "cluster_total_count": "1",
                "exception_type": "",
            }
        ]
        posts = [
            {
                "post_id": "100",
                "post_language": "pt",
                "title": "Agência Nacional de Mineração fiscaliza garimpo",
                "summary": "A Agência Nacional de Mineração (ANM) foi citada.",
                "opening_paragraphs": "A Agência Nacional de Mineração, ANM, publicou dados.",
                "content_hash": "abc",
                "current_tag_ids": "10",
                "current_tag_count": "2",
                "eligibility_status": "eligible",
            }
        ]

        candidates = audit.build_acronym_rename_candidates(tags, posts, "gpt-5.4-mini")

        self.assertEqual(len(candidates), 1)
        self.assertIn("Agência Nacional de Mineração", candidates[0]["evidence_posts_json"])

    def test_normalize_acronym_rename_outputs_rename_and_reslug_actions(self) -> None:
        candidate = {
            "term_id": "10",
            "term_taxonomy_id": "10",
            "trid": "10",
            "language_code": "pt",
            "current_name": "ANM",
            "current_slug": "anm",
            "count": "1",
            "cluster_key": "anm",
            "cluster_total_count": "1",
            "candidate_reason": "uppercase_acronym",
        }
        row = audit.normalize_acronym_rename_suggestion(
            candidate,
            {
                "decision": "rename",
                "suggested_name": "Agência Nacional de Mineração (ANM)",
                "expanded_name": "Agência Nacional de Mineração",
                "acronym": "ANM",
                "confidence": 0.92,
                "needs_editorial_review": False,
                "rationale": "The context expands ANM.",
            },
            "gpt-5.4-mini",
        )
        actions = audit.acronym_rename_actions_from_suggestion({key: str(value) for key, value in row.items()})

        self.assertEqual(row["review_status"], "needs_review")
        self.assertEqual(row["suggested_slug"], "agencia-nacional-de-mineracao-anm")
        self.assertEqual([action["action_type"] for action in actions], ["rename", "reslug"])

    def test_language_rename_candidate_catches_english_tag_in_portuguese(self) -> None:
        row = {
            "term_id": "5749",
            "term_taxonomy_id": "5749",
            "trid": "500",
            "language_code": "pt",
            "name": "activism",
            "slug": "activism",
            "count": "2",
            "cluster_key": "activism",
            "cluster_total_count": "2",
            "exception_type": "",
        }

        is_candidate, reason, score = audit.is_language_rename_candidate(row, project_clusters=set())

        self.assertTrue(is_candidate)
        self.assertGreater(score, 0)
        self.assertIn("english", reason)

    def test_language_rename_candidates_use_post_evidence(self) -> None:
        tags = [
            {
                "term_id": "5749",
                "term_taxonomy_id": "5749",
                "trid": "500",
                "language_code": "pt",
                "name": "activism",
                "slug": "activism",
                "count": "2",
                "cluster_key": "activism",
                "cluster_total_count": "2",
                "exception_type": "",
            }
        ]
        posts = [
            {
                "post_id": "100",
                "post_language": "pt",
                "title": "Ativismo indígena cresce na Amazônia",
                "summary": "Movimentos cobram direitos.",
                "opening_paragraphs": "O ativismo aparece como eixo central da reportagem.",
                "content_hash": "abc",
                "current_tag_ids": "5749",
                "current_tag_count": "2",
                "eligibility_status": "eligible",
            }
        ]

        candidates = audit.build_language_rename_candidates(tags, posts, "gpt-5.4-mini", project_clusters=set())

        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["target_language_name"], "Brazilian Portuguese")
        self.assertIn("Ativismo indígena", candidates[0]["evidence_posts_json"])

    def test_normalize_language_rename_outputs_rename_and_reslug_actions(self) -> None:
        candidate = {
            "term_id": "5749",
            "term_taxonomy_id": "5749",
            "trid": "500",
            "language_code": "pt",
            "target_language_name": "Brazilian Portuguese",
            "current_name": "activism",
            "current_slug": "activism",
            "count": "2",
            "cluster_key": "activism",
            "cluster_total_count": "2",
            "exception_type": "",
            "candidate_reason": "english_suffix_in_pt",
            "mismatch_score": "4",
        }
        row = audit.normalize_language_rename_suggestion(
            candidate,
            {
                "decision": "rename",
                "detected_language": "en",
                "suggested_name": "ativismo",
                "suggested_slug": "ativismo",
                "confidence": 0.91,
                "needs_editorial_review": False,
                "rationale": "The tag is assigned to Portuguese but uses the English word activism.",
            },
            "gpt-5.4-mini",
        )
        actions = audit.language_rename_actions_from_suggestion({key: str(value) for key, value in row.items()})

        self.assertEqual(row["review_status"], "needs_review")
        self.assertEqual(row["suggested_slug"], "ativismo")
        self.assertEqual([action["action_type"] for action in actions], ["rename", "reslug"])

    def test_translation_gap_context_includes_holdback_candidate_and_evidence(self) -> None:
        tags = [
            {
                "term_id": "1",
                "term_taxonomy_id": "11",
                "trid": "100",
                "language_code": "pt",
                "name": "Acordo de Escazú",
                "slug": "acordo-de-escazu",
                "count": "8",
                "cluster_key": "acordo-escazu",
                "cluster_total_count": "11",
                "exception_type": "",
            },
            {
                "term_id": "2",
                "term_taxonomy_id": "22",
                "trid": "100",
                "language_code": "en",
                "name": "Escazu Agreement",
                "slug": "escazu-agreement",
                "count": "3",
                "cluster_key": "escazu-agreement",
                "cluster_total_count": "11",
                "exception_type": "",
            },
            {
                "term_id": "3",
                "term_taxonomy_id": "33",
                "trid": "200",
                "language_code": "es",
                "name": "Acuerdo de Escazú",
                "slug": "acuerdo-de-escazu",
                "count": "2",
                "cluster_key": "acuerdo-escazu",
                "cluster_total_count": "2",
                "exception_type": "",
            },
        ]
        posts = [
            {
                "post_id": "900",
                "post_language": "pt",
                "title": "Acordo de Escazú avança",
                "summary": "Tratado regional de proteção ambiental.",
                "opening_paragraphs": "O Acordo de Escazú protege defensores ambientais.",
                "content_hash": "hash",
                "current_tag_ids": "1",
                "current_tag_count": "3",
                "eligibility_status": "eligible",
            }
        ]
        holdbacks = {
            ("100", "es"): [
                {
                    "holdback_reason": "existing_same_language_slug",
                    "existing_slug_matches": [
                        {
                            "term_id": "3",
                            "term_taxonomy_id": "33",
                            "trid": "200",
                            "language_code": "es",
                            "name": "Acuerdo de Escazú",
                            "slug": "acuerdo-de-escazu",
                            "count": 2,
                            "cluster_key": "acuerdo-escazu",
                        }
                    ],
                }
            ]
        }

        rows = audit.build_translation_gap_context_rows(tags, posts, holdbacks_by_gap=holdbacks)

        row = next(item for item in rows if item["gap_id"] == "trid-100-es")
        self.assertEqual(row["missing_lang"], "es")
        self.assertEqual(row["holdback_reasons"], "existing_same_language_slug")
        self.assertIn('"term_id": "3"', row["candidate_terms_json"])
        self.assertIn("Acordo de Escazú avança", row["evidence_posts_json"])

    def test_translation_gap_link_existing_outputs_rebind_action(self) -> None:
        candidate = {
            "custom_id": "translation-gap-trid-100-es-abc",
            "cache_key": "abc",
            "gap_id": "trid-100-es",
            "source_trid": "100",
            "missing_lang": "es",
            "source_languages": "en|pt",
            "group_languages": "en|pt",
            "group_total_count": "11",
            "group_term_ids": "1|2",
            "group_names": "Acordo de Escazú|Escazu Agreement",
            "group_slugs": "acordo-de-escazu|escazu-agreement",
            "source_term_id": "1",
            "source_ttid": "11",
            "source_lang": "pt",
            "source_name": "Acordo de Escazú",
            "source_slug": "acordo-de-escazu",
            "source_count": "8",
            "source_cluster_key": "acordo-escazu",
            "priority_bucket": "5-19",
            "holdback_count": "1",
            "holdback_reasons": "existing_same_language_slug",
            "existing_slug_matches_json": "[]",
            "candidate_terms_json": (
                '[{"term_id":"3","term_taxonomy_id":"33","trid":"200",'
                '"language_code":"es","name":"Acuerdo de Escazú","slug":"acuerdo-de-escazu",'
                '"count":2,"cluster_key":"acuerdo-escazu"}]'
            ),
            "evidence_posts_json": "[]",
        }
        row = audit.normalize_translation_gap_suggestion(
            candidate,
            {
                "decision": "link_existing_translation",
                "concept_relationship": "same_concept",
                "existing_target_term_id": "3",
                "suggested_name": "",
                "suggested_slug": "",
                "confidence": 0.94,
                "needs_editorial_review": False,
                "rationale": "The Spanish candidate is the same agreement.",
            },
            "gpt-5.4-mini",
        )
        actions = audit.translation_gap_actions_from_suggestion({key: str(value) for key, value in row.items()})

        self.assertEqual(row["review_status"], "needs_review")
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["action_type"], "rebind_translation")
        self.assertEqual(actions[0]["source_term_id"], "3")
        self.assertEqual(actions[0]["source_trid"], "200")
        self.assertEqual(actions[0]["target_trid"], "100")
        self.assertEqual(actions[0]["target_lang"], "es")

    def test_translation_gap_create_outputs_create_translation_action(self) -> None:
        candidate = {
            "custom_id": "translation-gap-trid-100-es-abc",
            "cache_key": "abc",
            "gap_id": "trid-100-es",
            "source_trid": "100",
            "missing_lang": "es",
            "source_languages": "pt",
            "group_languages": "pt",
            "group_total_count": "8",
            "group_term_ids": "1",
            "group_names": "desmatamento",
            "group_slugs": "desmatamento",
            "source_term_id": "1",
            "source_ttid": "11",
            "source_lang": "pt",
            "source_name": "desmatamento",
            "source_slug": "desmatamento",
            "source_count": "8",
            "source_cluster_key": "desmatamento",
            "priority_bucket": "5-19",
            "holdback_count": "0",
            "holdback_reasons": "",
            "existing_slug_matches_json": "[]",
            "candidate_terms_json": "[]",
            "evidence_posts_json": "[]",
        }
        row = audit.normalize_translation_gap_suggestion(
            candidate,
            {
                "decision": "create_translation",
                "concept_relationship": "none",
                "existing_target_term_id": "",
                "suggested_name": "deforestación",
                "suggested_slug": "deforestacion",
                "confidence": 0.96,
                "needs_editorial_review": False,
                "rationale": "No existing Spanish equivalent was supplied.",
            },
            "gpt-5.4-mini",
        )
        actions = audit.translation_gap_actions_from_suggestion({key: str(value) for key, value in row.items()})

        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["action_type"], "create_translation")
        self.assertEqual(actions[0]["target_lang"], "es")
        self.assertEqual(actions[0]["new_name"], "deforestación")

    def test_tag_merge_candidates_prefer_plural_for_singular_plural(self) -> None:
        tags = [
            {
                "term_id": "1",
                "term_taxonomy_id": "1",
                "trid": "1",
                "language_code": "pt",
                "name": "unidade de conservação",
                "slug": "unidade-de-conservacao",
                "count": "9",
                "cluster_key": "unidade-conservacao",
                "cluster_total_count": "9",
                "exception_type": "",
            },
            {
                "term_id": "2",
                "term_taxonomy_id": "2",
                "trid": "2",
                "language_code": "pt",
                "name": "Unidades de Conservação",
                "slug": "unidades-de-conservacao",
                "count": "3",
                "cluster_key": "unidades-conservacao",
                "cluster_total_count": "3",
                "exception_type": "",
            },
        ]

        candidates = audit.build_tag_merge_candidates(
            tags,
            project_clusters=set(),
            model="gpt-5.4-mini",
            max_source_cluster_count=5,
            min_target_count=5,
            include_all_singular_plural=True,
        )

        singular = [row for row in candidates if row["candidate_type"] == "singular_plural"]
        self.assertEqual(len(singular), 1)
        self.assertEqual(singular[0]["source_term_id"], "1")
        self.assertEqual(singular[0]["target_term_id"], "2")
        self.assertEqual(singular[0]["target_preference_reason"], "plural_variant_preferred")

    def test_tag_merge_candidates_reject_overbroad_semantic_pairs(self) -> None:
        tags = [
            {
                "term_id": "10",
                "term_taxonomy_id": "10",
                "trid": "10",
                "language_code": "es",
                "name": "COP 30",
                "slug": "cop-30",
                "count": "1",
                "cluster_key": "cop-30",
                "cluster_total_count": "1",
                "exception_type": "acronym",
            },
            {
                "term_id": "20",
                "term_taxonomy_id": "20",
                "trid": "20",
                "language_code": "es",
                "name": "COP",
                "slug": "cop",
                "count": "20",
                "cluster_key": "cop",
                "cluster_total_count": "20",
                "exception_type": "acronym",
            },
            {
                "term_id": "30",
                "term_taxonomy_id": "30",
                "trid": "30",
                "language_code": "pt",
                "name": "Terra Indígena do Xingu",
                "slug": "terra-indigena-do-xingu",
                "count": "1",
                "cluster_key": "terra-indigena-xingu",
                "cluster_total_count": "1",
                "exception_type": "",
            },
            {
                "term_id": "40",
                "term_taxonomy_id": "40",
                "trid": "40",
                "language_code": "pt",
                "name": "terra indígena",
                "slug": "terra-indigena",
                "count": "20",
                "cluster_key": "terra-indigena",
                "cluster_total_count": "20",
                "exception_type": "",
            },
        ]

        candidates = audit.build_tag_merge_candidates(
            tags,
            project_clusters=set(),
            model="gpt-5.4-mini",
            max_source_cluster_count=5,
            min_target_count=5,
            min_lexical_score=0.60,
            include_semantic_near=True,
        )

        semantic = [row for row in candidates if row["candidate_type"] == "semantic_near"]
        self.assertFalse(any(row["source_term_id"] == "10" and row["target_term_id"] == "20" for row in semantic))
        self.assertFalse(any(row["source_term_id"] == "30" and row["target_term_id"] == "40" for row in semantic))

    def test_tag_merge_candidates_exclude_blocked_action_terms(self) -> None:
        tags = [
            {
                "term_id": "1",
                "term_taxonomy_id": "1",
                "trid": "1",
                "language_code": "pt",
                "name": "unidade de conservação",
                "slug": "unidade-de-conservacao",
                "count": "1",
                "cluster_key": "unidade-conservacao",
                "cluster_total_count": "1",
                "exception_type": "",
            },
            {
                "term_id": "2",
                "term_taxonomy_id": "2",
                "trid": "2",
                "language_code": "pt",
                "name": "Unidades de Conservação",
                "slug": "unidades-de-conservacao",
                "count": "12",
                "cluster_key": "unidades-conservacao",
                "cluster_total_count": "12",
                "exception_type": "",
            },
        ]

        candidates = audit.build_tag_merge_candidates(
            tags,
            project_clusters=set(),
            model="gpt-5.4-mini",
            max_source_cluster_count=5,
            min_target_count=5,
            include_all_singular_plural=True,
            blocked_term_ids={"2"},
        )

        self.assertEqual(candidates, [])

    def test_normalize_tag_merge_blocks_target_outside_candidate(self) -> None:
        candidate = {
            "custom_id": "candidate",
            "candidate_type": "semantic_near",
            "source_term_id": "10",
            "source_name": "conservação",
            "target_term_id": "20",
            "target_name": "preservação",
        }

        row = audit.normalize_tag_merge_suggestion(
            candidate,
            {
                "decision": "merge",
                "merge_type": "semantic_equivalent",
                "preferred_target_term_id": "999",
                "confidence": 0.9,
                "needs_editorial_review": False,
                "rationale": "Close synonym.",
            },
            "gpt-5.4-mini",
        )

        self.assertEqual(row["review_status"], "blocked")
        self.assertIn("preferred_target_outside_candidate:999", row["validation_errors"])

    def test_prefer_remove_generic_policy_adds_prior_and_changes_cache_key(self) -> None:
        post = {
            "post_id": "401",
            "post_language": "pt",
            "title": "Post",
            "summary": "",
            "opening_paragraphs": "Texto sobre garimpo ilegal.",
            "content_hash": "hash-401",
            "current_tag_ids": "10",
            "project_protected_tag_ids": "",
            "proper_noun_tag_ids": "",
            "low_count_tag_ids": "10",
        }
        tags = {
            "10": {
                "term_id": "10",
                "term_taxonomy_id": "100",
                "name": "apps",
                "slug": "apps",
                "cluster_key": "apps",
                "cluster_total_count": "4",
            }
        }
        priors = {
            "10": {
                "term_id": "10",
                "quality_label": "generic_vague",
                "genericity_score": "0.90",
                "keep_bias": "prefer_remove",
                "needs_editorial_review": "0",
                "rationale": "Generic tool label with weak editorial value.",
            }
        }

        body = audit.build_request_body(
            post,
            tags,
            "gpt-5.4",
            prompt_policy="prefer-remove-generic",
            term_quality_by_term=priors,
        )
        text = body["input"][0]["content"]
        self.assertIn("broad, vague, umbrella", text)
        payload = body["input"][1]["content"][0]["text"]
        self.assertIn("quality_prior", payload)
        self.assertNotEqual(
            audit.request_cache_key(post, "gpt-5.4", "balanced", {}),
            audit.request_cache_key(post, "gpt-5.4", "prefer-remove-generic", priors),
        )

    def test_normalize_term_quality_clamps_invalid_output(self) -> None:
        tag = {
            "term_id": "10",
            "term_taxonomy_id": "100",
            "language_code": "pt",
            "name": "apps",
            "slug": "apps",
            "cluster_key": "apps",
            "cluster_total_count": "4",
        }

        row = audit.normalize_term_quality(
            tag,
            {
                "quality_label": "bad_label",
                "genericity_score": 2,
                "keep_bias": "bad_bias",
                "needs_editorial_review": False,
                "rationale": "x",
            },
            "gpt-5.4-mini",
            "cache",
        )

        self.assertEqual(row["quality_label"], "ambiguous")
        self.assertEqual(row["genericity_score"], "1.00")
        self.assertEqual(row["keep_bias"], "neutral")
        self.assertEqual(row["needs_editorial_review"], "1")
        self.assertIn("invalid_quality_label", row["validation_errors"])

    def test_batch_progress_line_shows_counts(self) -> None:
        line = audit.batch_progress_line(
            {
                "status": "in_progress",
                "request_counts": {
                    "total": 200,
                    "completed": 50,
                    "failed": 2,
                },
            }
        )

        self.assertIn("status=in_progress", line)
        self.assertIn("52/200 done", line)
        self.assertIn("2 failed", line)

    def test_compare_model_suggestions_reports_term_divergence(self) -> None:
        left = {
            "10": {
                "post_id": "10",
                "current_tag_ids": "1|2",
                "keep_term_ids": "1",
                "remove_term_ids": "2",
                "confidence": "0.80",
                "needs_editorial_review": "0",
                "validation_errors": "",
                "rationale_by_term_json": '[{"term_id":"2","decision":"remove","rationale":"Too broad."}]',
            }
        }
        right = {
            "10": {
                "post_id": "10",
                "current_tag_ids": "1|2",
                "keep_term_ids": "1|2",
                "remove_term_ids": "",
                "confidence": "0.90",
                "needs_editorial_review": "0",
                "validation_errors": "",
                "rationale_by_term_json": '[{"term_id":"2","decision":"keep","rationale":"Central topic."}]',
            }
        }
        context = {
            "10": {
                "post_id": "10",
                "post_language": "pt",
                "current_tag_ids": "1|2",
                "low_count_tag_ids": "2",
                "project_protected_tag_ids": "",
                "proper_noun_tag_ids": "",
            }
        }
        tags = {
            "2": {
                "term_id": "2",
                "name": "energia",
                "slug": "energia",
                "cluster_key": "energia",
                "cluster_total_count": "2",
            }
        }

        rows, summary = audit.compare_model_suggestions(left, right, context, tags, "nano", "mini")

        self.assertEqual(summary["term_divergences"], 1)
        self.assertEqual(summary["posts_with_divergence"], 1)
        self.assertEqual(rows[0]["term_id"], "2")
        self.assertEqual(rows[0]["left_decision"], "remove")
        self.assertEqual(rows[0]["right_decision"], "keep")
        self.assertIn("nano", rows[0]["review_hint"])


if __name__ == "__main__":
    unittest.main()
