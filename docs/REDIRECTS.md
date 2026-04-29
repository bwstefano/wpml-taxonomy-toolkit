# Redirects

Redirects should be the final phase of taxonomy cleanup. Earlier phases may rename, merge, delete, recover, or relink terms, so importing redirects too early can produce stale rules.

## Redirect Types

- Use `301` when a tag archive moved to a better surviving archive.
- Use `410` when the archive was intentionally deleted and has no meaningful replacement.

## Generate Consolidated Redirects

After the final taxonomy export:

```bash
python3 scripts/consolidate_yoast_tag_redirects.py \
  --baseline work/baseline/tags_export_before.csv \
  --final work/current/tags_export_final.csv \
  --output-dir work/redirects \
  --search-root work
```

Optional manual redirects can override ambiguous cases:

```bash
python3 scripts/consolidate_yoast_tag_redirects.py \
  --baseline work/baseline/tags_export_before.csv \
  --final work/current/tags_export_final.csv \
  --output-dir work/redirects \
  --search-root work \
  --manual-redirects work/manual_redirects.csv
```

Review:

- `yoast_redirects_301.csv`
- `yoast_redirects_410.csv`
- conflict/unresolved files in the output directory

## Generate 410 Rows From Delete Actions

For a smaller delete-only batch:

```bash
python3 scripts/make_yoast_410_csv.py \
  --actions work/round-001/tag_actions_approved.csv \
  --export work/current/tags_export.csv \
  --output work/redirects/yoast_410.csv \
  --batch delete_unused
```

## Import Checklist

Before importing into Yoast:

- Confirm public archive URLs are correct for each language.
- Confirm old URLs return an archive or 404 before import.
- Confirm 301 targets return a valid page.
- Confirm 410 rows are intentional and not recoverable tags.
- Keep the import CSV and Yoast export after import.
- Clear page/CDN caches after import.

## Manual Redirect CSV Format

Use the same column names Yoast expects:

```csv
Origin,Target,Type,Format
/tag/old-slug/,/tag/new-slug/,301,plain
/tag/deleted-slug/,,410,plain
```

