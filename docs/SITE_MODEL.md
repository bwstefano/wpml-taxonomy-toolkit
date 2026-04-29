# Site Model

This toolkit is built for a multilingual WordPress site where taxonomies are reader-facing navigation surfaces, not only internal metadata.

## Core Assumptions

- WordPress stores terms in `wp_terms`.
- WordPress stores each taxonomy-specific term instance in `wp_term_taxonomy`.
- Post-to-term assignments are stored in `wp_term_relationships`.
- WPML stores taxonomy translation metadata in `wp_icl_translations`.
- For taxonomy terms, WPML links `icl_translations.element_id` to `term_taxonomy_id`.
- WPML uses `element_type = tax_{taxonomy}`, for example `tax_post_tag`.

That means a correct query for translated tags normally joins:

```sql
wp_terms.term_id
wp_term_taxonomy.term_taxonomy_id
wp_icl_translations.element_id
wp_icl_translations.trid
wp_icl_translations.language_code
```

## Languages

The scripts default to:

- `pt`: Brazilian Portuguese
- `en`: English
- `es`: Latin American Spanish

These defaults can be changed in script constants or wrapper scripts. If your site uses different language codes, update the language lists before running the cleanup pipeline.

## Archives And Redirects

The redirect tooling assumes tag archives are public URLs. A common pattern is:

- Default language: `/tag/{slug}/`
- English: `/en/tag/{slug}/`
- Spanish: `/es/tag/{slug}/`

The Media Partners optional module in the main Newspack plugin registers a `partner` taxonomy for media partners. Partner archives may use different bases from tag archives, such as:

- Default language: `/partners/{slug}/`
- English: `/en/partners/{slug}/`
- Spanish: `/es/aliados/{slug}/`

Treat these paths as configuration. Verify your actual permalink structure before importing Yoast redirects.

## Media Partner Taxonomy

The `partner` taxonomy is registered by the Media Partners optional module in the main Newspack plugin. It is used for organizations associated with posts, including media partners, sources, sponsors, collaborators, republishing partners, or institutional partners depending on the site.

Editors and administrators manage partner records through the Newspack/WordPress interface. The cleanup scripts work with those records after they exist: exporting them, consolidating duplicate translated terms, migrating legacy tag relationships into `partner`, repairing WPML translation groups, and generating redirects.

Historically, Media Partners also existed as a standalone [`Automattic/newspack-media-partners`](https://github.com/Automattic/newspack-media-partners) plugin repository. That repository is archived; the current public implementation is in [`Automattic/newspack-plugin`](https://github.com/Automattic/newspack-plugin) under [`includes/optional-modules/class-media-partners.php`](https://github.com/Automattic/newspack-plugin/blob/trunk/includes/optional-modules/class-media-partners.php).

The partner taxonomy has extra concerns that ordinary tags do not:

- Partner terms may carry metadata such as a logo or homepage URL.
- Yoast may store a primary partner for a post in `_yoast_wpseo_primary_partner`.
- Partner archive URLs may use a different base than tag archives.
- Partner-like names may exist twice, once as a legacy `post_tag` and once as a `partner` term.
- WPML may create separate translated partner terms that later need to be merged or relinked.

## Why Counts Can Be Misleading

WordPress stores a cached `count` on `term_taxonomy`, but it can drift from actual rows in `term_relationships`, especially after manual repairs, imports, multilingual filters, or raw SQL changes. Some scripts therefore compare both:

- `tt.count`: WordPress cached taxonomy count.
- `rel_count`: actual relationship count.

If they disagree, run a recount or re-export after cache cleanup.

## WPML Same-Slug Behavior

Older WPML behavior often produced translated taxonomy slugs with language or uniqueness suffixes, such as `topic-en`, `topic-pt`, or `topic-2`, because WordPress enforces slug uniqueness inside a taxonomy. WPML documented this limitation in an errata page and marked it resolved in WPML 4.8.0.

WPML 4.8.0 added support for using the same term slug in different languages. That means translated siblings such as these can be valid:

```text
/tag/example/
/en/tag/example/
/es/tag/example/
```

The apply scripts include a `wpml-same-slug-supported=1` option and WPML-aware fallback paths. They only use the fallback when a duplicate slug conflict belongs to another WPML language, and they refuse same-language or missing-language conflicts. Slug operations must still be tested in dry-run mode.

See [WPML Same-Slug Taxonomy Terms](WPML_SAME_SLUGS.md) for sources and the validation method used by this workflow.

## Term IDs Versus Translation Groups

Do not assume one semantic tag equals one `term_id`. In a healthy translated cluster, each language usually has its own term and `term_taxonomy_id`, all linked by one WPML `trid`.

Do not assume deleting a zero-count sibling is harmless. If the sibling belongs to a translation group with posts in another language, deletion can break the cluster or resolve through WPML filters to an unexpected sibling.
