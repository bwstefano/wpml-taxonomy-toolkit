<?php

function category_cleanup_parse_assoc_args(): array
{
    $parsed = [];
    if (isset($GLOBALS['assoc_args']) && is_array($GLOBALS['assoc_args'])) {
        $parsed = $GLOBALS['assoc_args'];
    }

    $argv = $GLOBALS['argv'] ?? [];
    foreach ($argv as $argument) {
        if (preg_match('/^--([^=]+)=(.*)$/', (string) $argument, $matches)) {
            $parsed[$matches[1]] = $matches[2];
        } elseif (preg_match('/^([^=]+)=(.*)$/', (string) $argument, $matches)) {
            $parsed[$matches[1]] = $matches[2];
        }
    }

    return $parsed;
}

function category_cleanup_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function category_cleanup_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function category_cleanup_taxonomy(): string
{
    return 'category';
}

function category_cleanup_taxonomy_element_type(): string
{
    $elementType = has_filter('wpml_element_type')
        ? apply_filters('wpml_element_type', category_cleanup_taxonomy())
        : 'tax_category';

    if ($elementType === category_cleanup_taxonomy()) {
        return 'tax_category';
    }

    return str_starts_with((string) $elementType, 'tax_')
        ? (string) $elementType
        : 'tax_' . (string) $elementType;
}

function category_cleanup_current_language(): ?string
{
    if (!has_filter('wpml_current_language')) {
        return defined('ICL_LANGUAGE_CODE') ? (string) ICL_LANGUAGE_CODE : null;
    }

    $language = apply_filters('wpml_current_language', null);
    return is_string($language) && $language !== '' ? $language : null;
}

function category_cleanup_run_in_language(?string $languageCode, callable $callback): mixed
{
    if (!$languageCode || !has_action('wpml_switch_language')) {
        return $callback();
    }

    $previousLanguage = category_cleanup_current_language();
    do_action('wpml_switch_language', $languageCode);

    try {
        return $callback();
    } finally {
        do_action('wpml_switch_language', $previousLanguage);
    }
}

function category_cleanup_term_taxonomy_id(int $termId): int
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT term_taxonomy_id
           FROM {$wpdb->term_taxonomy}
          WHERE term_id = %d
            AND taxonomy = %s",
        $termId,
        category_cleanup_taxonomy()
    ));
}

function category_cleanup_term_id_from_taxonomy_id(int $termTaxonomyId): int
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT term_id
           FROM {$wpdb->term_taxonomy}
          WHERE term_taxonomy_id = %d
            AND taxonomy = %s",
        $termTaxonomyId,
        category_cleanup_taxonomy()
    ));
}

function category_cleanup_translation_term_id(int|string $trid, string $languageCode): int
{
    if (!$trid || $languageCode === '') {
        return 0;
    }

    if (has_filter('wpml_get_element_translations')) {
        $translations = apply_filters('wpml_get_element_translations', null, $trid, category_cleanup_taxonomy_element_type());
        if (is_array($translations) && isset($translations[$languageCode])) {
            $translation = $translations[$languageCode];
            if (is_object($translation) && !empty($translation->element_id)) {
                $termId = category_cleanup_term_id_from_taxonomy_id((int) $translation->element_id);
                if ($termId > 0) {
                    return $termId;
                }
            }
        }
    }

    global $wpdb;

    $termTaxonomyId = (int) $wpdb->get_var($wpdb->prepare(
        "SELECT element_id
           FROM {$wpdb->prefix}icl_translations
          WHERE trid = %d
            AND language_code = %s
            AND element_type = %s
          LIMIT 1",
        (int) $trid,
        $languageCode,
        category_cleanup_taxonomy_element_type()
    ));

    return $termTaxonomyId > 0 ? category_cleanup_term_id_from_taxonomy_id($termTaxonomyId) : 0;
}

function category_cleanup_raw_term_row(int $termId): ?array
{
    global $wpdb;

    $row = $wpdb->get_row($wpdb->prepare(
        "SELECT
            t.term_id,
            t.name,
            t.slug,
            tt.term_taxonomy_id,
            tt.parent,
            tt.count,
            tr.trid,
            tr.language_code,
            tr.source_language_code
          FROM {$wpdb->terms} t
          JOIN {$wpdb->term_taxonomy} tt
            ON tt.term_id = t.term_id
          LEFT JOIN {$wpdb->prefix}icl_translations tr
            ON tr.element_id = tt.term_taxonomy_id
           AND tr.element_type = %s
          WHERE t.term_id = %d
            AND tt.taxonomy = %s
          LIMIT 1",
        category_cleanup_taxonomy_element_type(),
        $termId,
        category_cleanup_taxonomy()
    ), ARRAY_A);

    return is_array($row) ? $row : null;
}

function category_cleanup_raw_wpml_details(int $termTaxonomyId): ?array
{
    global $wpdb;

    $row = $wpdb->get_row($wpdb->prepare(
        "SELECT trid, language_code, source_language_code
           FROM {$wpdb->prefix}icl_translations
          WHERE element_id = %d
            AND element_type = %s
          LIMIT 1",
        $termTaxonomyId,
        category_cleanup_taxonomy_element_type()
    ), ARRAY_A);

    return is_array($row) ? $row : null;
}

function category_cleanup_raw_child_term_ids(int $termId): array
{
    global $wpdb;

    $ids = $wpdb->get_col($wpdb->prepare(
        "SELECT term_id
           FROM {$wpdb->term_taxonomy}
          WHERE taxonomy = %s
            AND parent = %d
          ORDER BY term_id",
        category_cleanup_taxonomy(),
        $termId
    ));

    return array_map('intval', is_array($ids) ? $ids : []);
}

function category_cleanup_raw_object_ids_for_ttid(int $termTaxonomyId): array
{
    global $wpdb;

    $ids = $wpdb->get_col($wpdb->prepare(
        "SELECT object_id
           FROM {$wpdb->term_relationships}
          WHERE term_taxonomy_id = %d
          ORDER BY object_id",
        $termTaxonomyId
    ));

    return array_map('intval', is_array($ids) ? $ids : []);
}

function category_cleanup_parent_term_id_for_translation(int $sourceTermId, string $targetLanguage): array
{
    $source = category_cleanup_raw_term_row($sourceTermId);
    if (!$source) {
        return ['ok' => false, 'message' => sprintf('Unable to resolve source category %d.', $sourceTermId)];
    }

    $sourceParentId = (int) ($source['parent'] ?? 0);
    if ($sourceParentId <= 0) {
        return ['ok' => true, 'parent_term_id' => 0];
    }

    $sourceParentTtid = category_cleanup_term_taxonomy_id($sourceParentId);
    if ($sourceParentTtid <= 0) {
        return ['ok' => false, 'message' => sprintf('Unable to resolve parent term_taxonomy_id for category %d.', $sourceParentId)];
    }

    $sourceParentDetails = category_cleanup_raw_wpml_details($sourceParentTtid);
    if (!$sourceParentDetails || empty($sourceParentDetails['trid'])) {
        return ['ok' => false, 'message' => sprintf('Parent category %d has no WPML trid.', $sourceParentId)];
    }

    $parentTrid = (int) $sourceParentDetails['trid'];
    $targetParentId = category_cleanup_translation_term_id($parentTrid, $targetLanguage);
    if ($targetParentId <= 0 && $targetLanguage === (string) ($sourceParentDetails['language_code'] ?? '')) {
        $targetParentId = $sourceParentId;
    }
    if ($targetParentId <= 0 && $targetLanguage === 'pt') {
        $targetParentId = category_cleanup_translation_term_id($parentTrid, 'pt-pt');
    }
    if ($targetParentId <= 0) {
        return [
            'ok' => false,
            'message' => sprintf('Missing %s translation for parent category trid %d.', $targetLanguage, $parentTrid),
        ];
    }

    return ['ok' => true, 'parent_term_id' => $targetParentId];
}

function category_cleanup_source_language_for_trid(int|string $trid, string $languageCode): ?string
{
    global $wpdb;

    $rows = $wpdb->get_results($wpdb->prepare(
        "SELECT language_code, source_language_code
           FROM {$wpdb->prefix}icl_translations
          WHERE trid = %d
            AND element_type = %s",
        (int) $trid,
        category_cleanup_taxonomy_element_type()
    ), ARRAY_A);

    foreach ($rows as $row) {
        $sourceLanguage = (string) ($row['language_code'] ?? '');
        $sourceMarker = (string) ($row['source_language_code'] ?? '');
        if ($sourceMarker === '' && $sourceLanguage !== '') {
            return $sourceLanguage !== $languageCode ? $sourceLanguage : null;
        }
    }

    foreach ($rows as $row) {
        $sourceLanguage = (string) ($row['source_language_code'] ?? '');
        if ($sourceLanguage !== '') {
            return $sourceLanguage !== $languageCode ? $sourceLanguage : null;
        }
    }

    return null;
}

function category_cleanup_same_language_element_in_trid(int|string $trid, string $languageCode, int $excludingTtid): int
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT element_id
           FROM {$wpdb->prefix}icl_translations
          WHERE trid = %d
            AND language_code = %s
            AND element_type = %s
            AND element_id <> %d
          LIMIT 1",
        (int) $trid,
        $languageCode,
        category_cleanup_taxonomy_element_type(),
        $excludingTtid
    ));
}

function category_cleanup_set_wpml_details(int $termTaxonomyId, int|string|false $trid, string $languageCode, ?string $sourceLanguageCode): void
{
    do_action('wpml_set_element_language_details', [
        'element_id' => $termTaxonomyId,
        'element_type' => category_cleanup_taxonomy_element_type(),
        'trid' => $trid ?: false,
        'language_code' => $languageCode,
        'source_language_code' => $sourceLanguageCode,
    ]);
}

function category_cleanup_force_wpml_details(int $termTaxonomyId, int|string $trid, string $languageCode, ?string $sourceLanguageCode): array
{
    global $wpdb;

    $existingSameLanguage = category_cleanup_same_language_element_in_trid($trid, $languageCode, $termTaxonomyId);
    if ($existingSameLanguage > 0) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing direct WPML fallback because trid %s already has language %s at element_id %d.',
                (string) $trid,
                $languageCode,
                $existingSameLanguage
            ),
        ];
    }

    $current = category_cleanup_raw_wpml_details($termTaxonomyId);
    if (!$current) {
        if ($sourceLanguageCode === null) {
            $inserted = $wpdb->query($wpdb->prepare(
                "INSERT INTO {$wpdb->prefix}icl_translations
                    (element_type, element_id, trid, language_code, source_language_code)
                 VALUES (%s, %d, %d, %s, NULL)",
                category_cleanup_taxonomy_element_type(),
                $termTaxonomyId,
                (int) $trid,
                $languageCode
            ));
        } else {
            $inserted = $wpdb->query($wpdb->prepare(
                "INSERT INTO {$wpdb->prefix}icl_translations
                    (element_type, element_id, trid, language_code, source_language_code)
                 VALUES (%s, %d, %d, %s, %s)",
                category_cleanup_taxonomy_element_type(),
                $termTaxonomyId,
                (int) $trid,
                $languageCode,
                $sourceLanguageCode
            ));
        }

        if ($inserted === false) {
            return ['ok' => false, 'message' => 'Direct WPML fallback insert failed: ' . $wpdb->last_error];
        }

        return ['ok' => true, 'used_direct_fallback' => true];
    }

    if ($sourceLanguageCode === null) {
        $updated = $wpdb->query($wpdb->prepare(
            "UPDATE {$wpdb->prefix}icl_translations
                SET trid = %d,
                    language_code = %s,
                    source_language_code = NULL
              WHERE element_id = %d
                AND element_type = %s",
            (int) $trid,
            $languageCode,
            $termTaxonomyId,
            category_cleanup_taxonomy_element_type()
        ));
    } else {
        $updated = $wpdb->query($wpdb->prepare(
            "UPDATE {$wpdb->prefix}icl_translations
                SET trid = %d,
                    language_code = %s,
                    source_language_code = %s
              WHERE element_id = %d
                AND element_type = %s",
            (int) $trid,
            $languageCode,
            $sourceLanguageCode,
            $termTaxonomyId,
            category_cleanup_taxonomy_element_type()
        ));
    }

    if ($updated === false) {
        return ['ok' => false, 'message' => 'Direct WPML fallback update failed: ' . $wpdb->last_error];
    }

    return ['ok' => true, 'used_direct_fallback' => true];
}

function category_cleanup_set_wpml_details_verified(int $termTaxonomyId, int|string $trid, string $languageCode, ?string $sourceLanguageCode): array
{
    if (category_cleanup_same_language_element_in_trid($trid, $languageCode, $termTaxonomyId) > 0) {
        return [
            'ok' => false,
            'message' => sprintf('Target trid %s already has a %s category.', (string) $trid, $languageCode),
        ];
    }

    category_cleanup_set_wpml_details($termTaxonomyId, $trid, $languageCode, $sourceLanguageCode);

    $details = category_cleanup_raw_wpml_details($termTaxonomyId);
    if (
        $details
        && trim((string) ($details['trid'] ?? '')) === trim((string) $trid)
        && trim((string) ($details['language_code'] ?? '')) === $languageCode
    ) {
        return ['ok' => true, 'used_direct_fallback' => false];
    }

    $forced = category_cleanup_force_wpml_details($termTaxonomyId, $trid, $languageCode, $sourceLanguageCode);
    if (!($forced['ok'] ?? false)) {
        return $forced;
    }

    $details = category_cleanup_raw_wpml_details($termTaxonomyId);
    if (
        $details
        && trim((string) ($details['trid'] ?? '')) === trim((string) $trid)
        && trim((string) ($details['language_code'] ?? '')) === $languageCode
    ) {
        return ['ok' => true, 'used_direct_fallback' => true];
    }

    return ['ok' => false, 'message' => 'Unable to verify WPML language binding after update.'];
}

function category_cleanup_validate_raw_term_identity(int $termId, array $action, string $prefix, bool $requireWpmlIdentity = true): array
{
    $before = category_cleanup_raw_term_row($termId);
    if (!$before) {
        return ['ok' => false, 'message' => sprintf('Category term %d does not exist.', $termId)];
    }

    $expectedTtid = (int) ($action[$prefix . '_ttid'] ?? 0);
    if ($requireWpmlIdentity && $expectedTtid <= 0) {
        return ['ok' => false, 'message' => sprintf('Missing expected %s_ttid for term %d.', $prefix, $termId)];
    }
    $actualTtid = (int) ($before['term_taxonomy_id'] ?? 0);
    if ($expectedTtid > 0 && $actualTtid !== $expectedTtid) {
        return [
            'ok' => false,
            'message' => sprintf('Term %d has term_taxonomy_id %d, not expected %d.', $termId, $actualTtid, $expectedTtid),
        ];
    }

    $expectedTrid = trim((string) ($action[$prefix . '_trid'] ?? ''));
    if ($requireWpmlIdentity && $expectedTrid === '') {
        return ['ok' => false, 'message' => sprintf('Missing expected %s_trid for term %d.', $prefix, $termId)];
    }
    $actualTrid = trim((string) ($before['trid'] ?? ''));
    if ($expectedTrid !== '' && $actualTrid !== $expectedTrid) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Term %d has WPML trid %s, not expected %s.',
                $termId,
                $actualTrid !== '' ? $actualTrid : '(empty)',
                $expectedTrid
            ),
        ];
    }

    $expectedLanguage = trim((string) ($action[$prefix . '_lang'] ?? ''));
    if ($requireWpmlIdentity && $expectedLanguage === '') {
        return ['ok' => false, 'message' => sprintf('Missing expected %s_lang for term %d.', $prefix, $termId)];
    }
    $actualLanguage = trim((string) ($before['language_code'] ?? ''));
    if ($requireWpmlIdentity && $actualLanguage === '') {
        return ['ok' => false, 'message' => sprintf('Term %d has no raw WPML language.', $termId)];
    }
    if ($expectedLanguage !== '' && $actualLanguage !== $expectedLanguage) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Term %d has WPML language %s, not expected %s.',
                $termId,
                $actualLanguage !== '' ? $actualLanguage : '(empty)',
                $expectedLanguage
            ),
        ];
    }

    return ['ok' => true, 'row' => $before];
}

function category_cleanup_term_snapshot(int $termId): ?array
{
    $term = get_term($termId, category_cleanup_taxonomy());
    if (!$term || is_wp_error($term)) {
        return null;
    }

    return [
        'name' => (string) $term->name,
        'slug' => (string) $term->slug,
    ];
}

function category_cleanup_find_term_slug_rows(string $slug, int $parent = 0): array
{
    global $wpdb;

    $rows = $wpdb->get_results($wpdb->prepare(
        "SELECT t.term_id, tt.term_taxonomy_id, tr.language_code
           FROM {$wpdb->terms} t
           JOIN {$wpdb->term_taxonomy} tt
             ON t.term_id = tt.term_id
           LEFT JOIN {$wpdb->prefix}icl_translations tr
             ON tt.term_taxonomy_id = tr.element_id
            AND tr.element_type = %s
          WHERE t.slug = %s
            AND tt.taxonomy = %s
            AND tt.parent = %d",
        category_cleanup_taxonomy_element_type(),
        $slug,
        category_cleanup_taxonomy(),
        $parent
    ), ARRAY_A);

    return is_array($rows) ? $rows : [];
}

function category_cleanup_directly_update_term_fields(int $termId, array $fields): array|WP_Error
{
    global $wpdb;

    $data = [];
    if (array_key_exists('name', $fields) && $fields['name'] !== '') {
        $data['name'] = (string) $fields['name'];
    }
    if (array_key_exists('slug', $fields) && $fields['slug'] !== '') {
        $data['slug'] = (string) $fields['slug'];
    }
    if (!$data) {
        return new WP_Error('invalid_term_update', 'No direct term fields were provided.');
    }

    $updated = $wpdb->update(
        $wpdb->terms,
        $data,
        ['term_id' => $termId],
        array_fill(0, count($data), '%s'),
        ['%d']
    );

    if ($updated === false) {
        return new WP_Error('db_update_error', $wpdb->last_error ?: 'Unable to update category directly.');
    }

    clean_term_cache($termId, category_cleanup_taxonomy());
    return ['term_id' => $termId, 'term_taxonomy_id' => category_cleanup_term_taxonomy_id($termId)];
}

function category_cleanup_update_term_wpml_aware(int $termId, array $args, ?string $languageCode): array
{
    $updated = category_cleanup_run_in_language($languageCode, static function () use ($termId, $args) {
        return wp_update_term($termId, category_cleanup_taxonomy(), $args);
    });

    if (!is_wp_error($updated)) {
        return ['ok' => true, 'used_slug_fallback' => false, 'message' => 'Updated category via wp_update_term.'];
    }

    $term = get_term($termId, category_cleanup_taxonomy());
    if (!$term || is_wp_error($term)) {
        return ['ok' => false, 'message' => $updated->get_error_message(), 'used_slug_fallback' => false];
    }

    $slug = isset($args['slug']) && $args['slug'] !== '' ? (string) $args['slug'] : (string) $term->slug;
    if ($slug === '' || !$languageCode || !in_array($updated->get_error_code(), ['duplicate_term_slug', 'term_exists'], true)) {
        return ['ok' => false, 'message' => $updated->get_error_message(), 'used_slug_fallback' => false];
    }

    $parent = isset($term->parent) ? (int) $term->parent : 0;
    $sameLanguageConflicts = [];
    $otherLanguageConflicts = [];
    $missingLanguageConflicts = [];

    foreach (category_cleanup_find_term_slug_rows($slug, $parent) as $row) {
        $rowTermId = (int) ($row['term_id'] ?? 0);
        if ($rowTermId === $termId) {
            continue;
        }

        $rowLanguage = (string) ($row['language_code'] ?? '');
        if ($rowLanguage === '') {
            $missingLanguageConflicts[] = $row;
        } elseif ($rowLanguage === $languageCode) {
            $sameLanguageConflicts[] = $row;
        } else {
            $otherLanguageConflicts[] = $row;
        }
    }

    if ($sameLanguageConflicts || $missingLanguageConflicts || !$otherLanguageConflicts) {
        return ['ok' => false, 'message' => $updated->get_error_message(), 'used_slug_fallback' => false];
    }

    $directFields = [];
    if (array_key_exists('name', $args) && $args['name'] !== '') {
        $directFields['name'] = $args['name'];
    }
    if (array_key_exists('slug', $args) && $args['slug'] !== '') {
        $directFields['slug'] = $slug;
    }

    $directUpdate = category_cleanup_directly_update_term_fields($termId, $directFields);
    if (is_wp_error($directUpdate)) {
        return ['ok' => false, 'message' => $directUpdate->get_error_message(), 'used_slug_fallback' => false];
    }

    return [
        'ok' => true,
        'used_slug_fallback' => true,
        'message' => 'Updated category via WPML-aware cross-language slug fallback.',
    ];
}

function category_cleanup_has_children(int $termId): bool
{
    return count(category_cleanup_raw_child_term_ids($termId)) > 0;
}

function category_cleanup_refresh_counts(array $termIds): void
{
    $termTaxonomyIds = [];
    foreach ($termIds as $termId) {
        $termTaxonomyId = category_cleanup_term_taxonomy_id((int) $termId);
        if ($termTaxonomyId > 0) {
            $termTaxonomyIds[] = $termTaxonomyId;
        }
    }

    if ($termTaxonomyIds) {
        wp_update_term_count_now(array_values(array_unique($termTaxonomyIds)), category_cleanup_taxonomy());
    }
}

function category_cleanup_directly_delete_category_term(int $termId, array $termRow, array $action): array
{
    global $wpdb;

    $termTaxonomyId = (int) ($termRow['term_taxonomy_id'] ?? 0);
    if ($termTaxonomyId <= 0) {
        return ['ok' => false, 'message' => sprintf('Unable to resolve term_taxonomy_id for category %d.', $termId)];
    }

    $deletedRelationships = $wpdb->delete(
        $wpdb->term_relationships,
        ['term_taxonomy_id' => $termTaxonomyId],
        ['%d']
    );
    if ($deletedRelationships === false) {
        return ['ok' => false, 'message' => $wpdb->last_error ?: sprintf('Unable to remove relationships for category %d.', $termId)];
    }

    $deletedTranslations = $wpdb->delete(
        $wpdb->prefix . 'icl_translations',
        [
            'element_id' => $termTaxonomyId,
            'element_type' => category_cleanup_taxonomy_element_type(),
        ],
        ['%d', '%s']
    );
    if ($deletedTranslations === false) {
        return ['ok' => false, 'message' => $wpdb->last_error ?: sprintf('Unable to remove WPML translation row for category %d.', $termId)];
    }

    $deletedTaxonomy = $wpdb->delete(
        $wpdb->term_taxonomy,
        [
            'term_taxonomy_id' => $termTaxonomyId,
            'term_id' => $termId,
            'taxonomy' => category_cleanup_taxonomy(),
        ],
        ['%d', '%d', '%s']
    );
    if ($deletedTaxonomy === false || (int) $deletedTaxonomy !== 1) {
        return ['ok' => false, 'message' => $wpdb->last_error ?: sprintf('Unable to remove category taxonomy row for %d.', $termId)];
    }

    $remainingTaxonomies = (int) $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(*)
           FROM {$wpdb->term_taxonomy}
          WHERE term_id = %d",
        $termId
    ));

    if ($remainingTaxonomies === 0) {
        if (!empty($wpdb->termmeta)) {
            $wpdb->delete($wpdb->termmeta, ['term_id' => $termId], ['%d']);
        }
        $deletedTerm = $wpdb->delete($wpdb->terms, ['term_id' => $termId], ['%d']);
        if ($deletedTerm === false || (int) $deletedTerm !== 1) {
            return ['ok' => false, 'message' => $wpdb->last_error ?: sprintf('Unable to remove term row for category %d.', $termId)];
        }
    }

    clean_term_cache($termId, category_cleanup_taxonomy());
    wp_cache_delete($termTaxonomyId, 'term_taxonomy');

    return [
        'ok' => true,
        'message' => sprintf('Deleted category directly after removing %d source relationships.', (int) $deletedRelationships),
    ];
}

function category_cleanup_delete_term_wpml_aware(int $termId, array $action): array
{
    $validation = category_cleanup_validate_raw_term_identity($termId, $action, 'source', true);
    if (!($validation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $validation['message'] ?? 'Unable to validate source category.'];
    }

    $children = category_cleanup_raw_child_term_ids($termId);
    if ($children) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing to delete category %d because it still has raw child categories: %s.',
                $termId,
                implode('|', $children)
            ),
        ];
    }

    $deleted = category_cleanup_directly_delete_category_term($termId, $validation['row'], $action);
    if (!($deleted['ok'] ?? false)) {
        return $deleted;
    }

    if (category_cleanup_raw_term_row($termId)) {
        return ['ok' => false, 'message' => sprintf('Deletion did not remove category %d.', $termId)];
    }

    return ['ok' => true, 'message' => $deleted['message'] ?? 'Deleted category.'];
}

function category_cleanup_move_relationships(int $sourceTermId, int $targetTermId, array $action, bool $dryRun): array
{
    $sourceValidation = category_cleanup_validate_raw_term_identity($sourceTermId, $action, 'source', true);
    if (!($sourceValidation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $sourceValidation['message'] ?? 'Unable to validate source category.'];
    }

    $targetValidation = category_cleanup_validate_raw_term_identity($targetTermId, $action, 'target', true);
    if (!($targetValidation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $targetValidation['message'] ?? 'Unable to validate target category.'];
    }

    $rawChildren = category_cleanup_raw_child_term_ids($sourceTermId);
    if ($rawChildren) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing to merge category %d because it still has raw child categories: %s.',
                $sourceTermId,
                implode('|', $rawChildren)
            ),
        ];
    }

    $sourceTermTaxonomyId = (int) ($sourceValidation['row']['term_taxonomy_id'] ?? 0);
    $objectIds = category_cleanup_raw_object_ids_for_ttid($sourceTermTaxonomyId);

    if ($dryRun) {
        return [
            'ok' => true,
            'message' => sprintf('Dry-run: would move %d objects from %d to %d and delete source.', count($objectIds), $sourceTermId, $targetTermId),
        ];
    }

    foreach ($objectIds as $objectId) {
        $result = wp_add_object_terms((int) $objectId, $targetTermId, category_cleanup_taxonomy(), true);
        if (is_wp_error($result)) {
            return ['ok' => false, 'message' => $result->get_error_message()];
        }
    }

    $deleteResult = category_cleanup_delete_term_wpml_aware($sourceTermId, $action);
    if (!($deleteResult['ok'] ?? false)) {
        return ['ok' => false, 'message' => $deleteResult['message'] ?? 'Unable to delete source category after moving relationships.'];
    }

    category_cleanup_refresh_counts([$sourceTermId, $targetTermId]);

    return ['ok' => true, 'message' => sprintf('Moved %d objects from %d to %d.', count($objectIds), $sourceTermId, $targetTermId)];
}

function category_cleanup_update_category(int $termId, array $action, bool $dryRun): array
{
    $validation = category_cleanup_validate_raw_term_identity($termId, $action, 'source', true);
    if (!($validation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $validation['message'] ?? 'Unable to validate source category.'];
    }

    $args = [];
    if (!empty($action['new_name'])) {
        $args['name'] = $action['new_name'];
    }
    if (!empty($action['new_slug'])) {
        $args['slug'] = $action['new_slug'];
    }
    if (!$args) {
        return ['ok' => false, 'message' => 'Rename action has no new_name or new_slug.'];
    }

    if ($dryRun) {
        return ['ok' => true, 'message' => 'Dry-run: would update category name/slug.'];
    }

    $language = trim((string) ($action['source_lang'] ?? ''));
    $updated = category_cleanup_update_term_wpml_aware($termId, $args, $language ?: null);

    if (!($updated['ok'] ?? false)) {
        return ['ok' => false, 'message' => $updated['message'] ?? 'Unable to update category.'];
    }

    return ['ok' => true, 'message' => $updated['message'] ?? 'Updated category name/slug.'];
}

function category_cleanup_rebind_translation(int $sourceTermId, array $action, bool $dryRun): array
{
    if (!has_action('wpml_set_element_language_details') && !has_filter('wpml_element_language_details')) {
        return ['ok' => false, 'message' => 'WPML hooks are not available for rebind_translation.'];
    }

    $sourceValidation = category_cleanup_validate_raw_term_identity($sourceTermId, $action, 'source', true);
    if (!($sourceValidation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $sourceValidation['message'] ?? 'Unable to validate source category.'];
    }

    $targetTermId = (int) ($action['target_term_id'] ?? 0);
    if ($targetTermId > 0) {
        $targetValidation = category_cleanup_validate_raw_term_identity($targetTermId, $action, 'target', true);
        if (!($targetValidation['ok'] ?? false)) {
            return ['ok' => false, 'message' => $targetValidation['message'] ?? 'Unable to validate target category.'];
        }
    }

    $targetTrid = trim((string) ($action['target_trid'] ?? ''));
    $sourceLanguage = trim((string) ($action['source_lang'] ?? ''));
    $sourceTtid = (int) ($action['source_ttid'] ?? 0);
    if ($targetTrid === '' || $sourceLanguage === '' || $sourceTtid <= 0) {
        return ['ok' => false, 'message' => 'Missing source_ttid, source_lang, or target_trid for rebind_translation.'];
    }

    $existingSameLanguage = category_cleanup_same_language_element_in_trid($targetTrid, $sourceLanguage, $sourceTtid);
    if ($existingSameLanguage > 0) {
        return [
            'ok' => false,
            'message' => sprintf('Refusing rebind because trid %s already has language %s at element_id %d.', $targetTrid, $sourceLanguage, $existingSameLanguage),
        ];
    }

    if ($dryRun) {
        return ['ok' => true, 'message' => sprintf('Dry-run: would rebind category %d to trid %s as %s.', $sourceTermId, $targetTrid, $sourceLanguage)];
    }

    $sourceLanguageCode = category_cleanup_source_language_for_trid($targetTrid, $sourceLanguage);
    $wpmlUpdate = category_cleanup_set_wpml_details_verified($sourceTtid, $targetTrid, $sourceLanguage, $sourceLanguageCode);
    if (!($wpmlUpdate['ok'] ?? false)) {
        return ['ok' => false, 'message' => $wpmlUpdate['message'] ?? 'Unable to verify WPML rebind.'];
    }

    $message = sprintf('Rebound category %d to trid %s as %s.', $sourceTermId, $targetTrid, $sourceLanguage);
    if (($wpmlUpdate['used_direct_fallback'] ?? false)) {
        $message .= ' Verified with direct WPML fallback.';
    }

    return ['ok' => true, 'message' => $message];
}

function category_cleanup_convert_language(int $sourceTermId, array $action, bool $dryRun): array
{
    if (!has_action('wpml_set_element_language_details') && !has_filter('wpml_element_language_details')) {
        return ['ok' => false, 'message' => 'WPML hooks are not available for convert_language.'];
    }

    $sourceValidation = category_cleanup_validate_raw_term_identity($sourceTermId, $action, 'source', true);
    if (!($sourceValidation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $sourceValidation['message'] ?? 'Unable to validate source category.'];
    }

    $sourceTtid = (int) ($action['source_ttid'] ?? 0);
    $targetTrid = trim((string) ($action['target_trid'] ?? ''));
    if ($targetTrid === '') {
        $targetTrid = trim((string) ($action['source_trid'] ?? ''));
    }
    $targetLanguage = trim((string) ($action['target_lang'] ?? ''));
    if ($sourceTtid <= 0 || $targetTrid === '' || $targetLanguage === '') {
        return ['ok' => false, 'message' => 'Missing source_ttid, target_trid, or target_lang for convert_language.'];
    }

    $existingSameLanguage = category_cleanup_same_language_element_in_trid($targetTrid, $targetLanguage, $sourceTtid);
    if ($existingSameLanguage > 0) {
        return [
            'ok' => false,
            'message' => sprintf('Refusing conversion because trid %s already has language %s at element_id %d.', $targetTrid, $targetLanguage, $existingSameLanguage),
        ];
    }

    $updateArgs = [];
    if (!empty($action['new_name'])) {
        $updateArgs['name'] = $action['new_name'];
    }
    if (!empty($action['new_slug'])) {
        $updateArgs['slug'] = $action['new_slug'];
    }

    if ($dryRun) {
        $message = sprintf('Dry-run: would convert category %d from %s to %s in trid %s.', $sourceTermId, (string) ($action['source_lang'] ?? ''), $targetLanguage, $targetTrid);
        if ($updateArgs) {
            $message .= ' Would also update name/slug.';
        }
        return ['ok' => true, 'message' => $message];
    }

    if ($updateArgs) {
        $sourceLanguage = trim((string) ($action['source_lang'] ?? ''));
        $updated = category_cleanup_update_term_wpml_aware($sourceTermId, $updateArgs, $sourceLanguage ?: null);
        if (!($updated['ok'] ?? false)) {
            return ['ok' => false, 'message' => $updated['message'] ?? 'Unable to update category before language conversion.'];
        }
    }

    $wpmlUpdate = category_cleanup_set_wpml_details_verified($sourceTtid, $targetTrid, $targetLanguage, null);
    if (!($wpmlUpdate['ok'] ?? false)) {
        return ['ok' => false, 'message' => $wpmlUpdate['message'] ?? 'Unable to verify WPML language conversion.'];
    }

    $message = sprintf('Converted category %d to language %s in trid %s.', $sourceTermId, $targetLanguage, $targetTrid);
    if (($wpmlUpdate['used_direct_fallback'] ?? false)) {
        $message .= ' Verified with direct WPML fallback.';
    }

    return ['ok' => true, 'message' => $message];
}

function category_cleanup_create_translation(int $sourceTermId, array $action, bool $dryRun): array
{
    if (!has_action('wpml_set_element_language_details') && !has_filter('wpml_element_language_details')) {
        return ['ok' => false, 'message' => 'WPML hooks are not available for create_translation.'];
    }

    $sourceValidation = category_cleanup_validate_raw_term_identity($sourceTermId, $action, 'source', true);
    if (!($sourceValidation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $sourceValidation['message'] ?? 'Unable to validate source category.'];
    }

    $targetLanguage = trim((string) ($action['target_lang'] ?? ''));
    $sourceTrid = trim((string) ($action['source_trid'] ?? ''));
    $sourceLanguage = trim((string) ($action['source_lang'] ?? ''));
    $newName = trim((string) ($action['new_name'] ?? ''));
    $newSlug = trim((string) ($action['new_slug'] ?? ''));

    if ($targetLanguage === '' || $sourceTrid === '' || $newName === '') {
        return ['ok' => false, 'message' => 'Missing target_lang, source_trid, or new_name for create_translation.'];
    }
    if ($newSlug === '') {
        $newSlug = sanitize_title($newName);
    }

    $parent = category_cleanup_parent_term_id_for_translation($sourceTermId, $targetLanguage);
    if (!($parent['ok'] ?? false)) {
        return ['ok' => false, 'message' => $parent['message'] ?? 'Unable to resolve translated parent category.'];
    }
    $targetParentId = (int) ($parent['parent_term_id'] ?? 0);

    $existingTranslationTermId = category_cleanup_translation_term_id($sourceTrid, $targetLanguage);
    if ($dryRun) {
        if ($existingTranslationTermId > 0) {
            return [
                'ok' => true,
                'message' => sprintf('Dry-run: would update existing %s translation category %d.', $targetLanguage, $existingTranslationTermId),
            ];
        }

        return [
            'ok' => true,
            'message' => sprintf('Dry-run: would create %s translation "%s" under parent %d.', $targetLanguage, $newName, $targetParentId),
        ];
    }

    if ($existingTranslationTermId > 0) {
        $updated = category_cleanup_run_in_language($targetLanguage, static function () use ($existingTranslationTermId, $newName, $newSlug, $targetParentId) {
            return wp_update_term($existingTranslationTermId, category_cleanup_taxonomy(), [
                'name' => $newName,
                'slug' => $newSlug,
                'parent' => $targetParentId,
            ]);
        });

        if (is_wp_error($updated)) {
            return ['ok' => false, 'message' => $updated->get_error_message()];
        }

        return ['ok' => true, 'message' => sprintf('Updated existing %s translation category %d.', $targetLanguage, $existingTranslationTermId)];
    }

    $inserted = category_cleanup_run_in_language($targetLanguage, static function () use ($newName, $newSlug, $targetParentId) {
        return wp_insert_term($newName, category_cleanup_taxonomy(), [
            'slug' => $newSlug,
            'parent' => $targetParentId,
        ]);
    });

    if (is_wp_error($inserted)) {
        return ['ok' => false, 'message' => $inserted->get_error_message()];
    }

    $newTermId = (int) ($inserted['term_id'] ?? 0);
    $newTtid = category_cleanup_term_taxonomy_id($newTermId);
    if ($newTermId <= 0 || $newTtid <= 0) {
        return ['ok' => false, 'message' => 'Unable to resolve inserted category identity.'];
    }

    $sourceLanguageCode = $sourceLanguage !== '' && $sourceLanguage !== $targetLanguage ? $sourceLanguage : null;
    $wpmlUpdate = category_cleanup_set_wpml_details_verified($newTtid, $sourceTrid, $targetLanguage, $sourceLanguageCode);
    if (!($wpmlUpdate['ok'] ?? false)) {
        return ['ok' => false, 'message' => $wpmlUpdate['message'] ?? 'Unable to verify WPML language binding for created category.'];
    }

    $message = sprintf('Created %s translation category %d.', $targetLanguage, $newTermId);
    if (($wpmlUpdate['used_direct_fallback'] ?? false)) {
        $message .= ' Verified with direct WPML fallback.';
    }

    return ['ok' => true, 'message' => $message];
}

function category_cleanup_load_actions(string $inputPath): array
{
    $handle = fopen($inputPath, 'rb');
    if ($handle === false) {
        throw new RuntimeException("Unable to open action file: {$inputPath}");
    }

    $header = fgetcsv($handle);
    if (!is_array($header)) {
        fclose($handle);
        throw new RuntimeException("The action file is empty: {$inputPath}");
    }

    $actions = [];
    while (($row = fgetcsv($handle)) !== false) {
        $action = [];
        foreach ($header as $index => $column) {
            $action[$column] = $row[$index] ?? '';
        }
        $actions[] = $action;
    }

    fclose($handle);
    return $actions;
}

function category_cleanup_prepare_log(string $path)
{
    $directory = dirname($path);
    if (!is_dir($directory)) {
        wp_mkdir_p($directory);
    }

    $exists = file_exists($path);
    $handle = fopen($path, 'ab');
    if ($handle === false) {
        throw new RuntimeException("Unable to open log file: {$path}");
    }

    if (!$exists) {
        fputcsv($handle, [
            'timestamp',
            'dry_run',
            'status',
            'action_id',
            'batch',
            'action_type',
            'source_term_id',
            'target_term_id',
            'message',
            'before_name',
            'before_slug',
            'after_name',
            'after_slug',
        ]);
    }

    return $handle;
}

function category_cleanup_log_action($handle, array $payload): void
{
    fputcsv($handle, [
        gmdate('c'),
        $payload['dry_run'] ? '1' : '0',
        $payload['status'],
        $payload['action_id'],
        $payload['batch'],
        $payload['action_type'],
        $payload['source_term_id'],
        $payload['target_term_id'],
        $payload['message'],
        $payload['before_name'],
        $payload['before_slug'],
        $payload['after_name'],
        $payload['after_slug'],
    ]);
}

function category_cleanup_apply_action(array $action, bool $dryRun): array
{
    $sourceTermId = (int) ($action['source_term_id'] ?? 0);
    $targetTermId = (int) ($action['target_term_id'] ?? 0);
    $actionType = trim((string) ($action['action_type'] ?? ''));

    $term = $sourceTermId > 0 ? get_term($sourceTermId, category_cleanup_taxonomy()) : null;
    $beforeName = $term && !is_wp_error($term) ? (string) $term->name : '';
    $beforeSlug = $term && !is_wp_error($term) ? (string) $term->slug : '';

    $result = [
        'ok' => true,
        'message' => 'No-op.',
        'before_name' => $beforeName,
        'before_slug' => $beforeSlug,
        'after_name' => $beforeName,
        'after_slug' => $beforeSlug,
    ];

    if ($sourceTermId <= 0) {
        return ['ok' => false, 'message' => 'Missing source_term_id.'] + $result;
    }

    if ($actionType === 'rename' || $actionType === 'reslug') {
        $updated = category_cleanup_update_category($sourceTermId, $action, $dryRun);
        if (!($updated['ok'] ?? false)) {
            return $updated + $result;
        }
        $snapshot = category_cleanup_term_snapshot($sourceTermId);
        $result['message'] = $updated['message'] ?? 'Updated category.';
        $result['after_name'] = $snapshot['name'] ?? ($action['new_name'] ?: $beforeName);
        $result['after_slug'] = $snapshot['slug'] ?? ($action['new_slug'] ?: $beforeSlug);
        return $result;
    }

    if ($actionType === 'merge_into') {
        if ($targetTermId <= 0 || $targetTermId === $sourceTermId) {
            return ['ok' => false, 'message' => 'Invalid merge source or target term.'] + $result;
        }
        $merged = category_cleanup_move_relationships($sourceTermId, $targetTermId, $action, $dryRun);
        if (!($merged['ok'] ?? false)) {
            return $merged + $result;
        }
        $target = get_term($targetTermId, category_cleanup_taxonomy());
        $result['message'] = $merged['message'] ?? 'Merged category.';
        $result['after_name'] = $target && !is_wp_error($target) ? (string) $target->name : '';
        $result['after_slug'] = $target && !is_wp_error($target) ? (string) $target->slug : '';
        return $result;
    }

    if ($actionType === 'rebind_translation') {
        $rebound = category_cleanup_rebind_translation($sourceTermId, $action, $dryRun);
        if (!($rebound['ok'] ?? false)) {
            return $rebound + $result;
        }
        $snapshot = category_cleanup_term_snapshot($sourceTermId);
        $result['message'] = $rebound['message'] ?? 'Rebound translation.';
        $result['after_name'] = $snapshot['name'] ?? $beforeName;
        $result['after_slug'] = $snapshot['slug'] ?? $beforeSlug;
        return $result;
    }

    if ($actionType === 'convert_language') {
        $converted = category_cleanup_convert_language($sourceTermId, $action, $dryRun);
        if (!($converted['ok'] ?? false)) {
            return $converted + $result;
        }
        $snapshot = category_cleanup_term_snapshot($sourceTermId);
        $result['message'] = $converted['message'] ?? 'Converted language.';
        $result['after_name'] = $snapshot['name'] ?? ($action['new_name'] ?: $beforeName);
        $result['after_slug'] = $snapshot['slug'] ?? ($action['new_slug'] ?: $beforeSlug);
        return $result;
    }

    if ($actionType === 'create_translation') {
        $created = category_cleanup_create_translation($sourceTermId, $action, $dryRun);
        if (!($created['ok'] ?? false)) {
            return $created + $result;
        }
        $result['message'] = $created['message'] ?? 'Created translation.';
        $result['after_name'] = $action['new_name'] ?: $beforeName;
        $result['after_slug'] = $action['new_slug'] ?: $beforeSlug;
        return $result;
    }

    return ['ok' => false, 'message' => "Unsupported action type: {$actionType}"] + $result;
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

$args = category_cleanup_parse_assoc_args();
$inputPath = $args['input'] ?? '';
$batchFilter = array_values(array_filter(array_map('trim', explode(',', $args['batch'] ?? ''))));
$logPath = $args['log'] ?? (getcwd() . '/output/category_apply_log.csv');
$dryRun = category_cleanup_bool($args['dry-run'] ?? true);
$allowNeedsReview = category_cleanup_bool($args['allow-needs-review'] ?? false);
$allowedStatuses = $allowNeedsReview ? ['auto_approved', 'approved', 'needs_review'] : ['auto_approved', 'approved'];
$batchOrder = array_flip([
    'rename_slug',
    'same_language_duplicate_merge',
    'legacy_language_absorb',
    'legacy_language_merge',
    'legacy_language_convert',
    'split_trid_rebind',
    'create_translation',
]);

if (!$inputPath) {
    fwrite(STDERR, "Missing input argument. With wp eval-file, pass input=/path/to/category_wpml_repair_actions_approved.csv.\n");
    exit(1);
}

$actions = category_cleanup_load_actions($inputPath);
$actions = array_values(array_filter($actions, static function (array $action) use ($allowedStatuses, $batchFilter): bool {
    if (!in_array($action['review_status'] ?? '', $allowedStatuses, true)) {
        return false;
    }
    if ($batchFilter && !in_array($action['batch'] ?? '', $batchFilter, true)) {
        return false;
    }
    return true;
}));

usort($actions, static function (array $left, array $right) use ($batchOrder): int {
    $leftBatch = $batchOrder[$left['batch'] ?? ''] ?? 999;
    $rightBatch = $batchOrder[$right['batch'] ?? ''] ?? 999;
    if ($leftBatch === $rightBatch) {
        return strcmp($left['action_id'] ?? '', $right['action_id'] ?? '');
    }
    return $leftBatch <=> $rightBatch;
});

$logHandle = category_cleanup_prepare_log($logPath);
$success = 0;
$failures = 0;

foreach ($actions as $action) {
    $payload = category_cleanup_apply_action($action, $dryRun);
    if (!($payload['ok'] ?? false)) {
        $failures++;
    } else {
        $success++;
    }

    category_cleanup_log_action($logHandle, [
        'dry_run' => $dryRun,
        'status' => ($payload['ok'] ?? false) ? 'ok' : 'error',
        'action_id' => $action['action_id'] ?? '',
        'batch' => $action['batch'] ?? '',
        'action_type' => $action['action_type'] ?? '',
        'source_term_id' => $action['source_term_id'] ?? '',
        'target_term_id' => $action['target_term_id'] ?? '',
        'message' => $payload['message'] ?? '',
        'before_name' => $payload['before_name'] ?? '',
        'before_slug' => $payload['before_slug'] ?? '',
        'after_name' => $payload['after_name'] ?? '',
        'after_slug' => $payload['after_slug'] ?? '',
    ]);
}

fclose($logHandle);

category_cleanup_log(sprintf(
    'Processed %d category actions from %s (%d ok, %d errors, dry-run=%s).',
    count($actions),
    $inputPath,
    $success,
    $failures,
    $dryRun ? 'true' : 'false'
));

if ($failures > 0) {
    exit(1);
}
