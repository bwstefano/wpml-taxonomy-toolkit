# WPML Same-Slug Taxonomy Terms

One major cleanup target was legacy translated taxonomy slugs such as `topic-2`, `topic-en`, or `topic-pt`. Many of these existed because older WPML behavior did not reliably allow translated taxonomy terms to keep the same slug as the original term.

## Source Evidence

WPML documents the old limitation in its errata page ["It's not possible to have the translated term slug identical to the original term slug"](https://wpml.org/errata/translated-term-slug-identical-to-the-original-term-slug/). The errata explains that translated terms could receive a language-code suffix because the WordPress API did not allow more than one occurrence of a slug in a taxonomy. The same page is now marked resolved in WPML 4.8.0.

WPML's [4.8.0 release notes](https://wpml.org/version/wpml-4-8-0/) include this feature note: "It is now allowed to have the same term slug in different languages."

Together, those sources explain why an older multilingual site can contain years of suffix-based taxonomy slugs and why a WPML 4.8+ cleanup can attempt to normalize translated siblings back to the same canonical slug.

## How The Toolkit Validates Same-Slug Support

The apply script does not blindly assume every duplicate slug is safe. It uses this sequence:

1. Try the normal WordPress term API first.
2. If WordPress returns a duplicate-slug error and `wpml-same-slug-supported=1` is enabled, inspect terms with the requested slug in the same taxonomy and parent.
3. Refuse the fallback if any conflict is in the same language or has no WPML language metadata.
4. Allow the fallback only when the existing conflicts are in other WPML languages.
5. Update the term fields directly and clean term caches.

This matches the practical conclusion from the cleanup: same slugs are acceptable for translated siblings in different languages on WPML 4.8+, but a same-language duplicate or a term with missing language metadata is still unsafe.

## Production Probe Used During Cleanup

Before applying bulk slug normalization, the workflow inspected WPML's runtime hooks and classes on the target site:

```bash
wp eval '
function dump_hook($hook) {
  global $wp_filter;
  echo "HOOK=$hook\n";
  if (empty($wp_filter[$hook])) { echo "  <none>\n"; return; }
  foreach ($wp_filter[$hook]->callbacks as $priority => $callbacks) {
    foreach ($callbacks as $cb) {
      $fn = $cb["function"];
      if (is_array($fn)) {
        $obj = is_object($fn[0]) ? get_class($fn[0]) : $fn[0];
        $name = $obj . "::" . $fn[1];
      } elseif ($fn instanceof Closure) {
        $name = "Closure";
      } else {
        $name = (string) $fn;
      }
      echo "  $priority $name\n";
    }
  }
}
dump_hook("wp_unique_term_slug");
dump_hook("wp_insert_term_duplicate_term_check");
'
```

The relevant WPML callbacks were `WPML_Slug_Filter::wp_unique_term_slug` and `WPML_Slug_Filter::wp_insert_term_duplicate_term_check`. Reflection then confirmed the slug checks delegated to `WPML_Terms_Translations::term_unique_slug()` and `WPML_Terms_Translations::term_slug_exists()`, which evaluate existing slugs by taxonomy, parent, and language.

The workflow then ran small same-slug probes with `wpml-same-slug-supported=1`, re-exported terms, and verified that translated terms in different languages could keep the same slug without resolving to the wrong term.

## Operational Guidance

- Use WPML 4.8.0 or newer for same-slug normalization.
- Keep `wpml-same-slug-supported=0` if you are running older WPML versions or have not validated behavior on staging.
- Always dry-run `rename_slug` batches first.
- Verify a sample of same-slug translation groups with direct SQL joins against `icl_translations`.
- Do not use same slugs for unrelated terms in the same language.
- Treat terms with missing WPML language metadata as unsafe until repaired.

