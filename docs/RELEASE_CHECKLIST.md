# Release Checklist

Use this checklist before publishing a fork or public repository.

## Repository Hygiene

- Confirm `git status` does not include exports, logs, backups, `.env`, API keys, or production action CSVs.
- Run a leak scan for site domains, personal paths, account IDs, and private project names.
- Confirm examples are synthetic.
- Confirm one-off production repair scripts were not copied.
- Add an explicit open-source license chosen by the repository owner.

## Suggested Leak Scan

```bash
grep -RIn "example-secret-pattern" .
grep -RIn "/Users/" .
grep -RIn "/home/" .
grep -RIn "wp-content/uploads/private" .
```

Customize the patterns for your own site name, domains, server users, and project names.

## Validation

```bash
python3 -m unittest discover -s tests
python3 -m unittest discover -s partner-taxonomy/tests
find wp-cli partner-taxonomy/wp-cli -name '*.php' -print -exec php -l {} \;
```

## Documentation Review

- README explains why the toolkit exists.
- Site model explains WPML `term_taxonomy_id` behavior.
- Runbook has a full safe sequence from export to redirects.
- Safety notes describe zero-count sibling risk.
- OpenAI docs explain that model output is advisory and review-based.
- Redirect docs distinguish `301` and `410`.

