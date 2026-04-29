# Media Partner Taxonomy Workflow

The Media Partners optional module in the main Newspack plugin registers a dedicated `partner` taxonomy for organizations associated with posts. Depending on the site, these terms may represent publishers, sources, institutional partners, sponsors, newsroom collaborators, republishing outlets, or content distribution partners.

This toolkit includes a separate workflow for cleaning and consolidating those Newspack partner terms, especially when a multilingual site has duplicate translated partner records or when legacy partner names were also stored as ordinary `post_tag` terms.

Media partners are not topical tags. A tag such as `water` or `elections` describes what an article is about. A partner term such as `Example Organization` describes who is institutionally associated with that article.

## Expected Data Model

A partner term normally has:

- A `term_id` and `term_taxonomy_id` in the `partner` taxonomy.
- Optional WPML language metadata, if the `partner` taxonomy is translated.
- Post relationships in `term_relationships`.
- Optional Yoast primary-term metadata in `_yoast_wpseo_primary_partner`.
- Optional Newspack partner metadata such as `logo` or `partner_homepage_url`.
- A public archive URL, such as `/partners/example-organization/`.

If your site stores partners in a different taxonomy name, update the WP-CLI scripts before running them. The public scripts intentionally default to Newspack's `partner` taxonomy because that was the taxonomy used by the reusable workflow.

The old standalone [`Automattic/newspack-media-partners`](https://github.com/Automattic/newspack-media-partners) repository is archived; current Newspack sites should expect this feature to come from the main [`Automattic/newspack-plugin`](https://github.com/Automattic/newspack-plugin) codebase, specifically the [`class-media-partners.php`](https://github.com/Automattic/newspack-plugin/blob/trunk/includes/optional-modules/class-media-partners.php) optional module.

## When To Use

Use the partner-taxonomy workflow when:

- Partner/source names are mixed into `post_tag`.
- The same organization exists more than once because translated partner terms were created as separate records.
- Partner archives should have different URL bases from tag archives.
- Partner terms have metadata that should be preserved, such as logos or homepage URLs.
- Yoast primary partner references should move together with post relationships.
- WPML translations for partner terms need to be rebuilt or reactivated.
- Partner redirects must be generated separately from tag redirects.

## Suggested Sequence

1. Export current partner terms from the `partner` taxonomy.
2. If partner names also exist as tags, scan for matching `post_tag` terms and plan relationship migration.
3. Build a unification plan for duplicate partner records.
4. Review canonical partner terms, merges, metadata copying, and protected terms.
5. Apply partner unification in dry-run mode.
6. Apply partner unification in live mode.
7. Re-export and verify relationships, Yoast primary partner references, logos, homepage URLs, and archive URLs.
8. Reactivate WPML partner translations if the taxonomy is translated.
9. Generate partner-specific Yoast redirects.

## Migrating Partner-Like Tags

If the site historically stored partner names as tags, first build a tag/partner plan:

```bash
wp eval-file partner-taxonomy/wp-cli/migrate-matching-tags-to-partners.php \
  mode=scan \
  plan=work/partners/tag_partner_plan.csv
```

Review the plan before adding relationships. The script matches normalized tag names against existing Newspack partner terms.

Add missing partner relationships:

```bash
wp eval-file partner-taxonomy/wp-cli/migrate-matching-tags-to-partners.php \
  mode=relationships \
  plan=work/partners/tag_partner_plan.csv \
  dry-run=1 \
  log=work/partners/tag_partner_relationships_log.csv
```

Then repeat with `dry-run=0` if clean. Delete or clean legacy tags only after confirming every affected post has the expected partner relationship.

## Build Partner Actions

```bash
python3 partner-taxonomy/scripts/build_partner_unification_actions.py \
  --input work/partners/partner_export.csv \
  --actions-output work/partners/partner_actions.csv \
  --redirects-output work/partners/partner_redirects.csv \
  --summary-output work/partners/partner_summary.json \
  --review-output work/partners/partner_review.csv \
  --preferred-lang pt \
  --language-order pt,en,es
```

Apply on WordPress:

```bash
wp eval-file partner-taxonomy/wp-cli/apply-partner-unification.php \
  input=work/partners/partner_actions.csv \
  dry-run=1 \
  log=work/partners/apply_partner_log.csv
```

Then repeat with `dry-run=0` if clean.

## Reactivate WPML Partner Translations

```bash
python3 partner-taxonomy/scripts/build_partner_wpml_reactivation_assets.py \
  --final-export work/partners/partner_export_final.csv \
  --previous-actions work/partners/partner_actions.csv \
  --translation-plan-output work/partners/partner_translation_plan.csv \
  --merge-plan-output work/partners/partner_merge_plan.csv \
  --exceptions-output work/partners/partner_exceptions.csv \
  --yoast-output work/partners/partner_yoast_redirects.csv \
  --conflicts-output work/partners/partner_redirect_conflicts.csv \
  --summary-output work/partners/partner_reactivation_summary.json
```

The public version intentionally has no embedded site-specific partner exceptions or hardcoded duplicate IDs. Downstream projects can populate `EXCEPTION_TRANSLATIONS`, `EXCEPTION_REVIEW_NOTES`, `DUPLICATE_PARTNER_SOURCE_TERM_ID`, and `DUPLICATE_PARTNER_TARGET_TERM_ID` in a private wrapper or fork.

## WPML Configuration

The file `partner-taxonomy/config/wpml-config-partner-not-translatable.xml` is an example WPML configuration snippet for making a taxonomy non-translatable during migration. Review it carefully before using it. Whether a partner taxonomy should be translated is an editorial and permalink decision.

## Verification Checklist

- Partner archive URLs resolve in every enabled language.
- Posts that previously had partner-like tags now have the expected `partner` term.
- Legacy tags are not removed until partner relationships are confirmed.
- Yoast primary partner metadata points to the surviving canonical partner.
- Logos and homepage URLs were copied only when the target partner was missing them.
- Duplicate translated partner records were merged into the intended canonical term.
- WPML `trid` groups contain the expected language siblings.
- Redirects from old partner archives point to the surviving archive.
