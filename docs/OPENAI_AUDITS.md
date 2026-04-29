# OpenAI-Assisted Audits

The OpenAI workflows are designed for review at scale. They do not directly change WordPress. They generate request files, collect structured results, and produce CSVs that editors can review before any action is applied.

## Principles

- Analyze only the minimum post context needed: title, summary, and opening paragraphs.
- Keep proper nouns, projects, people, places, organizations, and ambiguous entities out of automatic deletion.
- Prefer `needs_editorial_review` when evidence is weak.
- Limit each post to the most relevant tags when building final action plans.
- Use Batch API for cost and reproducibility.
- Store request JSONL, result JSONL, reviewed CSVs, and action CSVs together.

## Export Post Context

On the WordPress host:

```bash
wp eval-file wp-cli/export-post-tag-context.php output=/tmp/post_tag_context.csv
```

## Prepare Context

```bash
python3 scripts/post_tag_audit.py prepare-context \
  --posts /tmp/post_tag_context.csv \
  --tags work/current/tags_enriched.csv \
  --output work/post-tag-audit/context.csv \
  --summary work/post-tag-audit/context_summary.json
```

## Build Post/Tag Relevance Requests

```bash
python3 scripts/post_tag_audit.py build-requests \
  --input work/post-tag-audit/context.csv \
  --output work/post-tag-audit/relevance_requests.jsonl \
  --model gpt-5.4-nano \
  --mode remove_only
```

Submit:

```bash
python3 scripts/post_tag_audit.py submit-batch \
  --input work/post-tag-audit/relevance_requests.jsonl \
  --endpoint /v1/responses \
  --completion-window 24h \
  --metadata '{"workflow":"post_tag_relevance"}'
```

Download or wait:

```bash
python3 scripts/post_tag_audit.py wait-batch \
  --batch-id batch_abc123 \
  --output work/post-tag-audit/relevance_results.jsonl
```

Collect:

```bash
python3 scripts/post_tag_audit.py collect-results \
  --input work/post-tag-audit/relevance_results.jsonl \
  --context work/post-tag-audit/context.csv \
  --output work/post-tag-audit/relevance_review.csv \
  --summary work/post-tag-audit/relevance_summary.json
```

## Other Audit Types

The same script can build and collect:

- Term-quality reviews for vague or malformed tags.
- Semantic merge validation.
- Acronym expansion suggestions.
- Language mismatch rename/reslug suggestions.
- Translation gap resolution.

Use `python3 scripts/post_tag_audit.py --help` and each subcommand's `--help` output for exact arguments.

## Building Apply Actions

After editorial review:

```bash
python3 scripts/post_tag_audit.py build-actions \
  --input work/post-tag-audit/relevance_review_approved.csv \
  --output work/post-tag-audit/post_tag_actions.csv \
  --summary work/post-tag-audit/post_tag_actions_summary.json
```

Apply on WordPress:

```bash
wp eval-file wp-cli/apply-post-tag-actions.php \
  input=work/post-tag-audit/post_tag_actions.csv \
  dry-run=1 \
  log=work/post-tag-audit/apply_post_tag_actions_log.csv
```

Then repeat with `dry-run=0` only after reviewing the dry-run log.

