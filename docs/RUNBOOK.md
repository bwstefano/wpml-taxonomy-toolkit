# Integrated Runbook

This runbook combines the taxonomy cleanup, recovery, translation, post/tag audit, partner migration, and redirect workflows into one conservative sequence.

## Phase 0: Prepare

Create a working directory outside the repository:

```bash
mkdir -p work/round-001
```

On the WordPress host:

```bash
wp eval-file wp-cli/export-tags.php output=/tmp/tags_export_before.csv
```

Copy the export to your local working directory if you run Python locally.

Before any production apply step, confirm:

- You have a fresh database backup.
- WPML is active.
- The apply script is the same version you tested.
- You have enough disk space for exports and logs.
- Object/page caches can be purged after taxonomy changes.

## Phase 1: Initial Tag Cleanup Package

Build enriched rows, suggested actions, redirects, and review files:

```bash
python3 scripts/tag_cleanup_pipeline.py all \
  --input work/round-001/tags_export_before.csv \
  --out-dir work/round-001 \
  --glossary examples/tag_glossary.example.csv \
  --whitelist examples/editorial_whitelist.example.txt \
  --run-spellcheck off \
  --run-translation off
```

Review:

- `work/round-001/tag_actions_approved.csv`
- `work/round-001/review_required.csv`
- `work/round-001/actions_summary.json`
- `work/round-001/redirects.csv`

Only promote reviewed rows to executable batches.

## Phase 2: Apply Safe Rename And Reslug Actions

Run each batch with `dry-run=1` first:

```bash
wp eval-file wp-cli/apply-tag-actions.php \
  input=work/round-001/tag_actions_approved.csv \
  batch=rename_slug \
  dry-run=1 \
  wpml-same-slug-supported=1 \
  log=work/round-001/rename_slug_log.csv
```

If clean, run:

```bash
wp eval-file wp-cli/apply-tag-actions.php \
  input=work/round-001/tag_actions_approved.csv \
  batch=rename_slug \
  dry-run=0 \
  wpml-same-slug-supported=1 \
  log=work/round-001/rename_slug_log.csv
```

Repeat this pattern for other batches such as:

- `create_translation`
- `merge`
- `realign_translation_relationships`
- `repair_recovered_cluster`

Do not run `delete_unused` until semantic consolidation, recovery checks, translation completion, and editorial review are stable.

## Phase 3: Re-Export And Verify

After every apply round:

```bash
wp eval-file wp-cli/export-tags.php output=/tmp/tags_export_after_round_001.csv
```

Run the cleanup pipeline again against the new export and compare:

- The number of low-count clusters.
- The number of incomplete translation groups.
- The number of review-required rows.
- Any unexpected decreases by language.

If counts dropped sharply, stop and run the recovery workflow before continuing.

## Phase 4: Recovery Workflow

Use this only when terms or relationships were accidentally deleted or detached.

Build recovery actions from a known-good before export and the current after export:

```bash
python3 scripts/build_recovery_manifest.py \
  --before-export work/baseline/tags_export_before.csv \
  --after-export work/current/tags_export_after.csv \
  --output-actions work/recovery/recovery_actions.csv \
  --summary-output work/recovery/recovery_summary.json \
  --min-count 1
```

Apply with:

```bash
wp eval-file wp-cli/apply-tag-actions.php \
  input=work/recovery/recovery_actions.csv \
  batch=recover_term \
  dry-run=1 \
  wpml-same-slug-supported=1 \
  log=work/recovery/recovery_log.csv
```

Then repeat with `dry-run=0` if the log is clean.

If recovered clusters need WPML realignment:

```bash
python3 scripts/build_realign_manifest.py \
  --recovery-actions work/recovery/recovery_actions.csv \
  --current-export work/current/tags_export_after_recovery.csv \
  --output-actions work/recovery/realign_actions.csv \
  --summary-output work/recovery/realign_summary.json
```

Apply `realign_translation_relationships` through `apply-tag-actions.php`.

## Phase 5: Semantic Consolidation

For low-count clusters, build a review batch:

```bash
python3 scripts/build_semantic_merge_pretriage.py \
  --input work/current/tags_export.csv \
  --out-dir work/semantic-batch-001 \
  --review-batch-size 200 \
  --batch-label batch-001
```

Editors should mark decisions with the accepted vocabulary:

- `approve_merge`
- `approve_rebind`
- `rename_only`
- `defer`
- `reject`

Convert decisions to actions:

```bash
python3 scripts/build_semantic_merge_actions_from_decisions.py \
  --decisions work/semantic-batch-001/semantic_merge_review_decisions.csv \
  --export work/current/tags_export.csv \
  --out-dir work/semantic-batch-001/actions
```

Apply the generated action CSVs through `apply-tag-actions.php`, dry-run first.

## Phase 6: Translation Completion

If OpenAI translation suggestions are enabled:

```bash
python3 scripts/tag_cleanup_pipeline.py translate \
  --input work/current/tags_enriched.csv \
  --output work/translations/translation_suggestions.csv \
  --summary work/translations/translation_summary.json \
  --cache work/translations/translation_cache.json \
  --api-key-env OPENAI_API_KEY
```

Review translation suggestions. Then generate and apply `create_translation` or `link_existing_translation` batches.

## Phase 7: Post/Tag Relevance Audit

Export post context:

```bash
wp eval-file wp-cli/export-post-tag-context.php output=/tmp/post_tag_context.csv
```

Prepare local context:

```bash
python3 scripts/post_tag_audit.py prepare-context \
  --posts /tmp/post_tag_context.csv \
  --tags work/current/tags_enriched.csv \
  --output work/post-tag-audit/context.csv \
  --summary work/post-tag-audit/context_summary.json
```

Build OpenAI Batch API requests, collect results, review them, and build approved post/tag actions. See [OpenAI Audits](OPENAI_AUDITS.md) for details.

## Phase 8: Zero-Use Deletes

Only delete a cluster when the sum across the full WPML group is zero. Do not delete a single zero-count translation sibling if another sibling has posts.

Generate a fresh cleanup package after all merge and relevance work. Then apply the `delete_unused` batch only if:

- The row is cluster-level zero-use.
- No sibling in the WPML group has relationships.
- The term is not a protected project, proper noun, or editorial exception.
- The dry-run log resolves the same term ID you intend to delete.

## Phase 9: Redirects

Generate redirect manifests only after taxonomy edits stabilize:

```bash
python3 scripts/consolidate_yoast_tag_redirects.py \
  --baseline work/baseline/tags_export_before.csv \
  --final work/current/tags_export_final.csv \
  --output-dir work/redirects \
  --search-root work
```

Review and import:

- `yoast_redirects_301.csv`
- `yoast_redirects_410.csv`
- conflicts or unresolved redirects

See [Redirects](REDIRECTS.md).

## Parallel Workflow: Categories

Categories should be handled in a separate review cycle from tags. They are structural navigation, can be hierarchical, and can affect menus, templates, feeds, and SEO paths.

Use the category workflow when category translation groups have missing languages, duplicate languages, legacy language codes, parent alignment issues, or label/slug mismatches:

```bash
wp eval-file wp-cli/export-categories.php output=/tmp/categories_export.csv

python3 scripts/category_audit.py \
  --input /tmp/categories_export.csv \
  --out-dir work/categories/audit
```

Then continue with [Category Workflow](CATEGORY_WORKFLOW.md). Apply category actions only after a dry run and a fresh re-export.
