# WPML Taxonomy Maintenance Toolkit

This repository contains a reusable toolkit for cleaning, repairing, translating, and redirecting multilingual WordPress taxonomies managed with WPML.

It grew out of a large newsroom taxonomy cleanup where years of editorial work had produced thousands of low-use tags, language-mismatched labels, duplicate translation groups, slug suffixes such as `-2` or language suffixes, and stale translated terms. Some of those suffixes came from older WPML behavior: until WPML 4.8, translated taxonomy terms with the same slug as the original often received a language suffix because WordPress enforced term-slug uniqueness inside a taxonomy. WPML 4.8.0 introduced support for using the same term slug in different languages, which made it possible to normalize many legacy translated slugs safely after verification.

See [WPML Same-Slug Taxonomy Terms](docs/WPML_SAME_SLUGS.md) for the WPML sources and the validation method used by this workflow.

The goal was not just to delete clutter. The goal was to make reader-facing archives clearer, preserve SEO value with redirects, avoid breaking WPML relationships, and keep enough audit trail that every change could be reviewed or reversed.

The code has been sanitized for public reuse. It does not include production exports, logs, database backups, API keys, site domains, personal paths, or one-off term IDs. Treat the included examples as synthetic placeholders.

## Site Model

The original workflow assumed a WordPress site with:

- WPML managing three languages, typically `pt`, `en`, and `es`.
- `post_tag` terms translated through WPML translation groups (`trid` values).
- A `partner` taxonomy registered by the Media Partners optional module in the main Newspack plugin, used for media partners, sources, institutional partners, or republishing partners.
- Yoast SEO Premium redirects, exported/imported as CSV.
- Public archive URLs where the default language uses paths such as `/tag/example/`, while translated languages use localized prefixes such as `/en/tag/example/` or `/es/tag/example/`.

For WPML taxonomies, the important identifier is usually `term_taxonomy_id`, not only `term_id`. WPML stores taxonomy translation rows in `icl_translations` with `element_id = term_taxonomy_id` and `element_type = tax_{taxonomy}`. Most safety checks in this toolkit are built around that detail.

Media partners are therefore not ordinary topic tags. They are terms managed through Newspack's Media Partners module and attached to posts to describe an institutional relationship, while tags describe article subjects. Some legacy sites may still have partner-like organization names stored as `post_tag` terms; the partner workflow can migrate those relationships into the Newspack `partner` taxonomy while preserving post relationships, partner metadata, WPML translations, and redirects.

## What The Toolkit Does

- Exports WPML-aware tag, category, partner, and post/tag context from WordPress through WP-CLI.
- Builds normalized tag clusters across languages using names, slugs, translation groups, and editorial glossary hints.
- Flags likely safe actions, such as rename, reslug, translation creation, merge, recovery, and zero-use deletion.
- Audits and repairs WPML category groups, including duplicate languages, parent alignment, missing translations, legacy language codes, label fixes, and slug normalization.
- Prevents a dangerous deletion pattern: a zero-count translation sibling must not be deleted if its WPML group still has posts in another language.
- Supports small or large semantic-merge review batches and converts editor decisions into executable action CSVs.
- Uses OpenAI Batch API workflows to audit post/tag relevance, tag quality, semantic merge candidates, acronym expansion, language mismatches, and missing translations.
- Repairs recovered terms and WPML translation groups after accidental deletion or restore operations.
- Generates Yoast redirect manifests for `301` tag moves and `410` deleted archive pages.
- Includes a media-partner taxonomy workflow for moving partner-like tags into a dedicated `partner` taxonomy, preserving post relationships, Yoast primary partner metadata, logos, homepage URLs, WPML translations, and partner archive redirects.

## Repository Structure

```text
.
├── docs/
│   ├── CSV_SCHEMAS.md
│   ├── CATEGORY_WORKFLOW.md
│   ├── OPENAI_AUDITS.md
│   ├── PARTNER_TAXONOMY.md
│   ├── REDIRECTS.md
│   ├── RUNBOOK.md
│   ├── SAFETY_AND_RECOVERY.md
│   ├── SCRIPT_REFERENCE.md
│   ├── SITE_MODEL.md
│   └── WPML_SAME_SLUGS.md
├── examples/
│   ├── editorial_whitelist.example.txt
│   ├── project_clusters.example.txt
│   ├── review_decisions.example.csv
│   ├── tag_glossary.example.csv
│   └── tags_export.sample.csv
├── partner-taxonomy/
│   ├── config/
│   ├── scripts/
│   ├── tests/
│   └── wp-cli/
├── scripts/
├── tests/
└── wp-cli/
```

## Requirements

- Python 3.11 or newer is recommended.
- WP-CLI on the WordPress host.
- WordPress with WPML active for taxonomy repair/apply scripts.
- WPML 4.8.0 or newer is recommended when normalizing translated taxonomy terms to share the same slug across languages. Older WPML versions may require suffixes or manual workarounds.
- Yoast SEO Premium if you intend to import generated redirect CSVs.
- Optional: Hunspell dictionaries for local spelling suggestions.
- Optional: an OpenAI API key for translation and post/tag relevance audits.

## Quick Start

Run tests locally:

```bash
python3 -m unittest discover -s tests
python3 -m unittest discover -s partner-taxonomy/tests
```

Export current tags from WordPress:

```bash
wp eval-file wp-cli/export-tags.php output=/tmp/tags_export.csv
```

Build a first cleanup review package:

```bash
python3 scripts/tag_cleanup_pipeline.py all \
  --input /tmp/tags_export.csv \
  --out-dir work/round-001 \
  --glossary examples/tag_glossary.example.csv \
  --whitelist examples/editorial_whitelist.example.txt \
  --run-spellcheck off \
  --run-translation off
```

Apply only reviewed actions, first as a dry run:

```bash
wp eval-file wp-cli/apply-tag-actions.php \
  input=work/round-001/tag_actions_approved.csv \
  batch=rename_slug \
  dry-run=1 \
  wpml-same-slug-supported=1 \
  log=work/round-001/apply_rename_slug_log.csv
```

Then run the same command with `dry-run=0` after reviewing the log.

## Safety First

This project is intentionally conservative. Before production changes:

- Take a database backup.
- Export the affected taxonomy before every action round.
- Run every WP-CLI action with `dry-run=1` first.
- Review `review_required.csv` and never blindly apply medium/high-risk rows.
- Do not delete a term just because its own count is zero. Check the whole WPML translation group.
- Keep every action CSV and log until redirects and recovery checks are complete.

See [Safety and Recovery](docs/SAFETY_AND_RECOVERY.md) for the failure modes that shaped these safeguards.

## Common Workflow

1. Export taxonomy data from WordPress.
2. Normalize and enrich rows into multilingual clusters.
3. Generate proposed actions and split them into approved/review-needed files.
4. Review semantic merges, translations, editorial deletes, and high-risk rows.
5. Apply actions in small batches, always with a dry run first.
6. Re-export and verify counts, WPML groups, and public archives.
7. Generate Yoast `301` and `410` redirect manifests only after taxonomy changes stabilize.

The full integrated process is documented in [Runbook](docs/RUNBOOK.md).

For a file-by-file overview, see [Script Reference](docs/SCRIPT_REFERENCE.md).

## OpenAI-Assisted Audits

The OpenAI workflows are optional but useful for large editorial reviews. They create JSONL request files, submit Batch API jobs, collect validated CSV outputs, and convert approved suggestions into action manifests. The default prompts are cautious and designed to keep proper nouns, projects, people, places, and uncertain cases out of automatic deletion.

See [OpenAI Audits](docs/OPENAI_AUDITS.md).

## Category Workflow

Categories are handled separately from tags because they are structural navigation. The category tools export WPML-aware category data, audit translation groups and parent alignment, build repair plans, complete editorial translations, normalize legacy language rows, and apply reviewed changes through WP-CLI.

Start with [Category Workflow](docs/CATEGORY_WORKFLOW.md) before changing category labels, slugs, parents, or WPML groups.

## Media Partner Workflow

The partner workflow is separate from tag cleanup because partner terms answer a different editorial question: "who is associated with this article?" rather than "what is this article about?" It can export current partner terms, identify duplicate translated partner records, move post relationships to a canonical partner term, copy missing partner metadata, update Yoast primary partner references, reactivate WPML translations, and generate partner archive redirects.

Start with [Partner Taxonomy Workflow](docs/PARTNER_TAXONOMY.md) if your site uses a `partner` taxonomy or if legacy partner names are mixed into ordinary tags.

## Publication Notes

Before publishing your fork:

- Replace example language codes and URL bases if your site does not use `pt`, `en`, and `es`.
- Keep real exports, logs, backups, `.env` files, API keys, and production action CSVs out of git.
- Review any local customizations for project names, term IDs, or site domains.

## License

MIT. See [LICENSE](LICENSE).

🤖 Created with Codex.
