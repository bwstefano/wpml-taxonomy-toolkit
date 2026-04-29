# Safety And Recovery

The toolkit was shaped by real WPML failure modes. The most important lesson is simple: never treat a translated taxonomy term as an isolated row.

## Non-Negotiable Safety Rules

- Always run a database backup before production apply steps.
- Always export affected taxonomies before and after each round.
- Always run `dry-run=1` before `dry-run=0`.
- Always inspect logs for `error` rows and unexpected before/after terms.
- Only enable same-slug normalization with `wpml-same-slug-supported=1` after confirming the site runs WPML 4.8.0 or newer, or after validating same-slug behavior on staging.
- Never delete a zero-count translation sibling if the WPML `trid` has posts through another sibling.
- Never rely only on the WordPress cached `tt.count` value when a recovery decision depends on usage.
- Do not apply high-risk semantic merges without editorial review.
- Do not import redirects until taxonomy changes have stabilized.

## Why Zero-Count Translation Siblings Are Dangerous

In a multilingual site, this pattern can look harmless:

```text
trid=1000
en term count=0
pt term count=221
es term count=0
```

Deleting the `en` or `es` sibling can still be unsafe. WPML filters and language context can resolve operations in surprising ways, especially in WP-CLI, and the delete may affect the wrong sibling or damage the translation group.

The cleanup pipeline therefore distinguishes:

- `cluster_total_count`: usage for a normalized language-specific cluster.
- `group_total_count`: usage across the whole WPML translation group.

`delete_unused` should only be considered when the group-level total is zero.

## Recovery From A Before Export

If a term was deleted but you still have an export from before the deletion, use `build_recovery_manifest.py`:

```bash
python3 scripts/build_recovery_manifest.py \
  --before-export work/baseline/tags_export_before.csv \
  --after-export work/current/tags_export_after.csv \
  --output-actions work/recovery/recovery_actions.csv \
  --summary-output work/recovery/recovery_summary.json \
  --min-count 1
```

The recovery manifest can recreate missing terms and restore post relationships when the before export contains `object_ids`.

Apply through `apply-tag-actions.php`:

```bash
wp eval-file wp-cli/apply-tag-actions.php \
  input=work/recovery/recovery_actions.csv \
  batch=recover_term \
  dry-run=1 \
  wpml-same-slug-supported=1 \
  log=work/recovery/recovery_log.csv
```

Then repeat with `dry-run=0` only after checking the log.

## Repairing WPML Translation Groups

After recovery, some terms may exist but be attached to incorrect or incomplete WPML groups. Build a realignment manifest:

```bash
python3 scripts/build_realign_manifest.py \
  --recovery-actions work/recovery/recovery_actions.csv \
  --current-export work/current/tags_export_after_recovery.csv \
  --output-actions work/recovery/realign_actions.csv \
  --summary-output work/recovery/realign_summary.json
```

Apply the resulting `realign_translation_relationships` batch.

## Verification Queries

On the WordPress host, inspect a group by `trid`:

```bash
wp eval '
global $wpdb;
$trid = 1000;
$rows = $wpdb->get_results($wpdb->prepare(
  "SELECT t.term_id, t.name, t.slug, tt.term_taxonomy_id, tt.count,
          tr.trid, tr.language_code
   FROM {$wpdb->terms} t
   JOIN {$wpdb->term_taxonomy} tt ON tt.term_id = t.term_id
   JOIN {$wpdb->prefix}icl_translations tr
     ON tr.element_id = tt.term_taxonomy_id
    AND tr.element_type = CONCAT(\"tax_\", tt.taxonomy)
   WHERE tt.taxonomy = %s AND tr.trid = %d
   ORDER BY tr.language_code, t.term_id",
  "post_tag",
  $trid
), ARRAY_A);
var_export($rows);
'
```

Inspect actual relationships for a term:

```bash
wp eval '
$term_id = 123;
$posts = get_objects_in_term($term_id, "post_tag");
var_export($posts);
'
```
