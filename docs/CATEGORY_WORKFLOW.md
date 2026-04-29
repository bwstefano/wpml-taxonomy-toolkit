# Category Workflow

The category workflow is separate from tag cleanup because categories are usually structural navigation, not lightweight editorial metadata. Category changes can affect menus, parent/child archives, templates, feeds, and SEO paths, so the scripts are more conservative and review-oriented.

## What The Category Tools Cover

- Export WPML-aware category rows from WordPress.
- Audit category translation groups, missing languages, duplicate languages, parent alignment, split concepts, and label mismatches.
- Build review decisions from public REST exports or full WPML exports.
- Repair split WPML translation groups.
- Create missing category translations from reviewed editorial suggestions.
- Normalize legacy language codes such as `pt-pt` or `pt-br` into the intended target language.
- Rename labels/slugs after editorial approval.
- Recover partially removed legacy category terms and relationships.

## Export Categories

On the WordPress host:

```bash
wp eval-file wp-cli/export-categories.php output=/tmp/categories_export.csv
```

For a public REST snapshot:

```bash
python3 scripts/category_public_snapshot.py \
  --base-url https://example.org \
  --output work/categories/categories_public_rest.csv \
  --languages pt,en,es
```

The WP-CLI export is preferred for apply planning because it includes WPML `trid`, language metadata, parent IDs, and relationship context.

## Audit Category Health

```bash
python3 scripts/category_audit.py \
  --input work/categories/categories_export.csv \
  --out-dir work/categories/audit
```

Important outputs:

- `category_wpml_group_overview.csv`
- `category_translation_gaps.csv`
- `category_duplicate_languages.csv`
- `category_parent_alignment_issues.csv`
- `category_split_translation_candidates.csv`
- `category_label_issues.csv`
- `category_review_focus.csv`
- `category_audit_summary.json`

## Build Review Decisions

```bash
python3 scripts/build_category_review_decisions.py \
  --categories work/categories/categories_export.csv \
  --label-issues work/categories/audit/category_label_issues.csv \
  --decisions-output work/categories/category_review_decisions.csv \
  --actions-output work/categories/category_proposed_actions.csv \
  --summary-output work/categories/category_review_decisions_summary.json \
  --term-label-decisions examples/category_label_fixes.example.csv
```

`--term-label-decisions` is optional. Use it for reviewed label fixes, renames, or merge decisions keyed by term ID. The public toolkit ships only synthetic examples; production IDs should live in local working files, not in git.

## Build WPML Repair Plan

```bash
python3 scripts/build_category_wpml_repair_plan.py \
  --categories work/categories/categories_export.csv \
  --translation-gaps work/categories/audit/category_translation_gaps.csv \
  --actions-output work/categories/category_wpml_repair_actions.csv \
  --translation-suggestions-output work/categories/category_translation_suggestions.csv \
  --summary-output work/categories/category_wpml_repair_summary.json \
  --term-label-decisions examples/category_label_fixes.example.csv
```

Review all rows before applying. Categories are structural; do not treat `needs_review` as executable without editorial approval.

## Editorial Translation Completion

Create an editorial translation CSV:

```csv
trid,missing_language,suggested_name,suggested_slug,suggestion_status,reason
1000,en,Example Category,example-category,approved,Editorial translation supplied by review.
1000,es,Categoría de ejemplo,categoria-de-ejemplo,approved,Editorial translation supplied by review.
```

Then fill suggestions and build create-translation actions:

```bash
python3 scripts/build_category_editorial_translation_batch.py \
  --categories-input work/categories/categories_export.csv \
  --suggestions-input work/categories/category_translation_suggestions.csv \
  --editorial-translations work/categories/category_editorial_translations.csv \
  --suggestions-output work/categories/category_translation_suggestions_reviewed.csv \
  --approved-suggestions-output work/categories/category_translation_suggestions_approved.csv \
  --actions-output work/categories/category_create_translation_actions.csv \
  --summary-output work/categories/category_editorial_translation_summary.json
```

If you already have approved suggestion rows, build actions directly:

```bash
python3 scripts/build_category_create_translation_actions.py \
  --categories-input work/categories/categories_export.csv \
  --suggestions-input work/categories/category_translation_suggestions_approved.csv \
  --actions-output work/categories/category_create_translation_actions.csv
```

## Hygiene Actions

Use the hygiene builder for legacy language rows, label fixes, and slug normalization:

```bash
python3 scripts/build_category_hygiene_actions.py \
  --categories-input work/categories/categories_export.csv \
  --legacy-actions-output work/categories/category_legacy_language_actions.csv \
  --slug-actions-output work/categories/category_slug_label_actions.csv \
  --slug-review-output work/categories/category_slug_label_review.csv \
  --summary-output work/categories/category_hygiene_summary.json \
  --legacy-merge-targets examples/category_legacy_merge_targets.example.csv \
  --legacy-conversions examples/category_legacy_conversions.example.csv \
  --label-fixes examples/category_label_fixes.example.csv
```

All three config CSVs are optional. Without explicit merge targets or conversions, the script can still merge legacy language terms into an existing `pt` sibling in the same WPML group when one is present.

## Approve A Repair Plan

If a reviewed action/suggestion file is ready for staging:

```bash
python3 scripts/approve_category_wpml_plan.py \
  --actions-input work/categories/category_wpml_repair_actions.csv \
  --suggestions-input work/categories/category_translation_suggestions.csv \
  --categories-input work/categories/categories_export.csv \
  --actions-output work/categories/category_wpml_repair_actions_approved.csv \
  --suggestions-output work/categories/category_translation_suggestions_reviewed.csv \
  --create-candidates-output work/categories/category_translation_suggestions_approved.csv \
  --summary-output work/categories/category_wpml_approval_summary.json
```

This script only promotes existing reviewed rows. Put production-specific exceptions in local CSVs, not in code.

## Apply Category Actions

Always dry-run first:

```bash
wp eval-file wp-cli/apply-category-actions.php \
  input=work/categories/category_wpml_repair_actions_approved.csv \
  dry-run=1 \
  log=work/categories/apply_category_actions_log.csv
```

Then repeat with `dry-run=0` only after reviewing the log.

Supported action types include:

- `rename`
- `merge_into`
- `rebind_translation`
- `create_translation`
- `convert_language`

## Normalize WPML Source Languages

Some legacy category groups can have non-canonical WPML `source_language_code` values after repairs. Use:

```bash
wp eval-file wp-cli/normalize-category-wpml-source-language.php \
  dry-run=1 \
  log=work/categories/normalize_category_source_language_log.csv
```

Run live only after the dry-run is clean.

## Recover Partial Legacy Category Changes

If a legacy-language category action partially applied and left relationships or terms in an inconsistent state:

```bash
wp eval-file wp-cli/recover-category-legacy-partial.php \
  input=work/categories/category_legacy_partial_recovery_actions.csv \
  dry-run=1 \
  log=work/categories/category_legacy_partial_recovery_log.csv
```

Use this only with an export/log trail from the failed or partial run.

## Verification Checklist

- Re-export categories after every apply round.
- Confirm every WPML group has at most one category per target language.
- Confirm category parents have corresponding translated parents.
- Confirm public category archives resolve in every enabled language.
- Confirm menus, feeds, templates, and SEO paths still point to intended categories.
- Generate redirects after category slug/merge work stabilizes.

