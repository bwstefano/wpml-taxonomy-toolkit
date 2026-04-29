<?php

function tag_cleanup_parse_assoc_args(): array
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

function tag_cleanup_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function tag_cleanup_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function tag_cleanup_taxonomy_element_type(): string
{
    $elementType = apply_filters('wpml_element_type', 'post_tag');
    return $elementType === 'post_tag' ? 'tax_post_tag' : (string) $elementType;
}

function tag_cleanup_wpml_details(int $termTaxonomyId): ?object
{
    if (!has_filter('wpml_element_language_details')) {
        return null;
    }

    $details = apply_filters('wpml_element_language_details', null, [
        'element_id' => $termTaxonomyId,
        'element_type' => 'post_tag',
    ]);

    return is_object($details) ? $details : null;
}

function tag_cleanup_set_wpml_details(int $termTaxonomyId, int|string|false $trid, string $languageCode, ?string $sourceLanguageCode): void
{
    do_action('wpml_set_element_language_details', [
        'element_id' => $termTaxonomyId,
        'element_type' => tag_cleanup_taxonomy_element_type(),
        'trid' => $trid ?: false,
        'language_code' => $languageCode,
        'source_language_code' => $sourceLanguageCode,
    ]);
}

function tag_cleanup_raw_wpml_details(int $termTaxonomyId): ?array
{
    global $wpdb;

    $row = $wpdb->get_row($wpdb->prepare(
        "SELECT trid, language_code, source_language_code
           FROM {$wpdb->prefix}icl_translations
          WHERE element_id = %d
            AND element_type = %s
          LIMIT 1",
        $termTaxonomyId,
        tag_cleanup_taxonomy_element_type()
    ), ARRAY_A);

    return is_array($row) ? $row : null;
}

function tag_cleanup_source_language_for_trid(int|string $trid, string $languageCode): ?string
{
    global $wpdb;

    $rows = $wpdb->get_results($wpdb->prepare(
        "SELECT language_code, source_language_code
           FROM {$wpdb->prefix}icl_translations
          WHERE trid = %d
            AND element_type = %s",
        (int) $trid,
        tag_cleanup_taxonomy_element_type()
    ), ARRAY_A);

    foreach ($rows as $row) {
        if (($row['source_language_code'] ?? null) === null || $row['source_language_code'] === '') {
            $sourceLanguage = (string) ($row['language_code'] ?? '');
            return $sourceLanguage !== '' && $sourceLanguage !== $languageCode ? $sourceLanguage : null;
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

function tag_cleanup_force_wpml_details(int $termTaxonomyId, int|string $trid, string $languageCode, ?string $sourceLanguageCode): array
{
    global $wpdb;

    $elementType = tag_cleanup_taxonomy_element_type();
    $existingSameLanguage = $wpdb->get_var($wpdb->prepare(
        "SELECT element_id
           FROM {$wpdb->prefix}icl_translations
          WHERE trid = %d
            AND language_code = %s
            AND element_type = %s
            AND element_id <> %d
          LIMIT 1",
        (int) $trid,
        $languageCode,
        $elementType,
        $termTaxonomyId
    ));

    if ($existingSameLanguage) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing direct WPML fallback because trid %s already has language %s at element_id %d.',
                (string) $trid,
                $languageCode,
                (int) $existingSameLanguage
            ),
        ];
    }

    $current = tag_cleanup_raw_wpml_details($termTaxonomyId);
    if (!$current) {
        $inserted = $wpdb->insert(
            "{$wpdb->prefix}icl_translations",
            [
                'element_type' => $elementType,
                'element_id' => $termTaxonomyId,
                'trid' => (int) $trid,
                'language_code' => $languageCode,
                'source_language_code' => $sourceLanguageCode,
            ],
            ['%s', '%d', '%d', '%s', $sourceLanguageCode === null ? null : '%s']
        );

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
            $elementType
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
            $elementType
        ));
    }

    if ($updated === false) {
        return ['ok' => false, 'message' => 'Direct WPML fallback update failed: ' . $wpdb->last_error];
    }

    return ['ok' => true, 'used_direct_fallback' => true];
}

function tag_cleanup_set_wpml_details_verified(int $termTaxonomyId, int|string|false $trid, string $languageCode, ?string $sourceLanguageCode): array
{
    tag_cleanup_set_wpml_details($termTaxonomyId, $trid, $languageCode, $sourceLanguageCode);

    $desiredTrid = trim((string) $trid);
    $details = tag_cleanup_raw_wpml_details($termTaxonomyId);
    if (
        $details
        && trim((string) ($details['trid'] ?? '')) === $desiredTrid
        && trim((string) ($details['language_code'] ?? '')) === $languageCode
    ) {
        return ['ok' => true, 'used_direct_fallback' => false];
    }

    $forced = tag_cleanup_force_wpml_details($termTaxonomyId, $desiredTrid, $languageCode, $sourceLanguageCode);
    if (!($forced['ok'] ?? false)) {
        return $forced;
    }

    $details = tag_cleanup_raw_wpml_details($termTaxonomyId);
    if (
        $details
        && trim((string) ($details['trid'] ?? '')) === $desiredTrid
        && trim((string) ($details['language_code'] ?? '')) === $languageCode
    ) {
        return ['ok' => true, 'used_direct_fallback' => true];
    }

    return [
        'ok' => false,
        'message' => sprintf(
            'Unable to verify WPML language binding after update. Expected trid=%s language=%s, found trid=%s language=%s.',
            $desiredTrid,
            $languageCode,
            $details ? (string) ($details['trid'] ?? '') : '(missing)',
            $details ? (string) ($details['language_code'] ?? '') : '(missing)'
        ),
    ];
}

function tag_cleanup_current_language(): ?string
{
    if (!has_filter('wpml_current_language')) {
        return defined('ICL_LANGUAGE_CODE') ? (string) ICL_LANGUAGE_CODE : null;
    }

    $language = apply_filters('wpml_current_language', null);
    return is_string($language) && $language !== '' ? $language : null;
}

function tag_cleanup_run_in_language(?string $languageCode, callable $callback): mixed
{
    if (!$languageCode || !has_action('wpml_switch_language')) {
        return $callback();
    }

    $previousLanguage = tag_cleanup_current_language();
    do_action('wpml_switch_language', $languageCode);

    try {
        return $callback();
    } finally {
        do_action('wpml_switch_language', $previousLanguage);
    }
}

function tag_cleanup_term_taxonomy_id(int $termId): int
{
    global $wpdb;
    $taxonomy = 'post_tag';

    $value = $wpdb->get_var($wpdb->prepare(
        "SELECT term_taxonomy_id FROM {$wpdb->term_taxonomy} WHERE term_id = %d AND taxonomy = %s",
        $termId,
        $taxonomy
    ));

    return (int) $value;
}

function tag_cleanup_term_id_from_taxonomy_id(int $termTaxonomyId): int
{
    global $wpdb;

    $value = $wpdb->get_var($wpdb->prepare(
        "SELECT term_id FROM {$wpdb->term_taxonomy} WHERE term_taxonomy_id = %d",
        $termTaxonomyId
    ));

    return (int) $value;
}

function tag_cleanup_raw_term_row(int $termId, string $taxonomy): ?array
{
    global $wpdb;

    $query = "SELECT
                t.term_id,
                t.name,
                t.slug,
                tt.term_taxonomy_id,
                tt.count,
                tr.trid,
                tr.language_code
              FROM {$wpdb->terms} t
              JOIN {$wpdb->term_taxonomy} tt
                ON tt.term_id = t.term_id
              LEFT JOIN {$wpdb->prefix}icl_translations tr
                ON tr.element_id = tt.term_taxonomy_id
               AND tr.element_type = CONCAT('tax_', tt.taxonomy)
              WHERE t.term_id = %d
                AND tt.taxonomy = %s
              LIMIT 1";

    $row = $wpdb->get_row($wpdb->prepare($query, $termId, $taxonomy), ARRAY_A);
    return is_array($row) ? $row : null;
}

function tag_cleanup_validate_raw_term_identity(
    int $termId,
    string $taxonomy,
    array $action,
    string $prefix,
    bool $requireWpmlIdentity = true
): array
{
    $before = tag_cleanup_raw_term_row($termId, $taxonomy);
    if (!$before) {
        return [
            'ok' => false,
            'message' => sprintf('Term %d does not exist in taxonomy %s.', $termId, $taxonomy),
        ];
    }

    $expectedTtid = (int) ($action[$prefix . '_ttid'] ?? 0);
    if ($requireWpmlIdentity && $expectedTtid <= 0) {
        return [
            'ok' => false,
            'message' => sprintf('Refusing to mutate term %d because expected %s_ttid is missing.', $termId, $prefix),
        ];
    }
    $actualTtid = (int) ($before['term_taxonomy_id'] ?? 0);
    if ($expectedTtid > 0 && $actualTtid !== $expectedTtid) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing to mutate term %d because raw term_taxonomy_id is %d, not expected %d.',
                $termId,
                $actualTtid,
                $expectedTtid
            ),
        ];
    }

    $expectedTrid = trim((string) ($action[$prefix . '_trid'] ?? ''));
    if ($requireWpmlIdentity && $expectedTrid === '') {
        return [
            'ok' => false,
            'message' => sprintf('Refusing to mutate term %d because expected %s_trid is missing.', $termId, $prefix),
        ];
    }
    $actualTrid = trim((string) ($before['trid'] ?? ''));
    if ($expectedTrid !== '' && $actualTrid !== $expectedTrid) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing to mutate term %d because raw WPML trid is %s, not expected %s.',
                $termId,
                $actualTrid !== '' ? $actualTrid : '(empty)',
                $expectedTrid
            ),
        ];
    }

    $expectedLanguage = trim((string) ($action[$prefix . '_lang'] ?? ''));
    if ($requireWpmlIdentity && $expectedLanguage === '') {
        return [
            'ok' => false,
            'message' => sprintf('Refusing to mutate term %d because expected %s_lang is missing.', $termId, $prefix),
        ];
    }
    $actualLanguage = trim((string) ($before['language_code'] ?? ''));
    if ($requireWpmlIdentity && $actualLanguage === '') {
        return [
            'ok' => false,
            'message' => sprintf('Refusing to mutate term %d because raw WPML language is missing.', $termId),
        ];
    }
    if ($expectedLanguage !== '' && $actualLanguage !== $expectedLanguage) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing to mutate term %d because raw WPML language is %s, not expected %s.',
                $termId,
                $actualLanguage !== '' ? $actualLanguage : '(empty)',
                $expectedLanguage
            ),
        ];
    }

    return ['ok' => true, 'row' => $before];
}

function tag_cleanup_delete_term_wpml_aware(int $termId, string $taxonomy, array $action): array
{
    $validation = tag_cleanup_validate_raw_term_identity($termId, $taxonomy, $action, 'source', true);
    if (!($validation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $validation['message'] ?? 'Unable to validate term identity.'];
    }

    $expectedLanguage = trim((string) ($action['source_lang'] ?? ''));
    $deleteResult = tag_cleanup_run_in_language($expectedLanguage ?: null, static function () use ($termId, $taxonomy) {
        return wp_delete_term($termId, $taxonomy);
    });

    if (is_wp_error($deleteResult)) {
        return ['ok' => false, 'message' => $deleteResult->get_error_message()];
    }

    $after = tag_cleanup_raw_term_row($termId, $taxonomy);
    if ($after) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Deletion did not remove expected raw term %d; stop and inspect WPML language resolution before continuing.',
                $termId
            ),
        ];
    }

    return ['ok' => true, 'message' => 'Deleted term.'];
}

function tag_cleanup_term_snapshot(int $termId, string $taxonomy): ?array
{
    global $wpdb;

    $query = "SELECT t.name, t.slug
              FROM {$wpdb->terms} t
              JOIN {$wpdb->term_taxonomy} tt
                ON tt.term_id = t.term_id
              WHERE t.term_id = %d
                AND tt.taxonomy = %s
              LIMIT 1";

    $row = $wpdb->get_row($wpdb->prepare($query, $termId, $taxonomy), ARRAY_A);
    if (!is_array($row)) {
        return null;
    }

    return [
        'name' => (string) ($row['name'] ?? ''),
        'slug' => (string) ($row['slug'] ?? ''),
    ];
}

function tag_cleanup_find_term_slug_rows(string $slug, string $taxonomy, int $parent = 0): array
{
    global $wpdb;

    if (!has_filter('wpml_element_language_details')) {
        return [];
    }

    $query = "SELECT t.term_id, tt.term_taxonomy_id, tr.language_code
              FROM {$wpdb->terms} t
              JOIN {$wpdb->term_taxonomy} tt
                ON t.term_id = tt.term_id
              LEFT JOIN {$wpdb->prefix}icl_translations tr
                ON tt.term_taxonomy_id = tr.element_id
                    AND tr.element_type = CONCAT('tax_', %s)
              WHERE t.slug = %s
                AND tt.taxonomy = %s
                AND tt.parent = %d";

    $prepared = $wpdb->prepare($query, $taxonomy, $slug, $taxonomy, $parent);
    $rows = $wpdb->get_results($prepared, ARRAY_A);

    return is_array($rows) ? $rows : [];
}

function tag_cleanup_directly_update_term_fields(int $termId, string $taxonomy, array $fields): array|WP_Error
{
    global $wpdb;

    $data = [];
    if (array_key_exists('name', $fields)) {
        $data['name'] = (string) $fields['name'];
    }
    if (array_key_exists('slug', $fields)) {
        $data['slug'] = (string) $fields['slug'];
    }

    if (!$data) {
        return new WP_Error('invalid_term_update', 'No supported direct-update fields were provided.');
    }

    $formats = array_fill(0, count($data), '%s');
    $updated = $wpdb->update(
        $wpdb->terms,
        $data,
        ['term_id' => $termId],
        $formats,
        ['%d']
    );

    if ($updated === false) {
        return new WP_Error('db_update_error', $wpdb->last_error ?: 'Unable to update the term directly.');
    }

    clean_term_cache($termId, $taxonomy);

    return [
        'term_id' => $termId,
        'term_taxonomy_id' => tag_cleanup_term_taxonomy_id($termId),
    ];
}

function tag_cleanup_update_term_wpml_aware(
    int $termId,
    string $taxonomy,
    array $args,
    ?string $languageCode,
    bool $sameSlugSupported
): array {
    $updated = tag_cleanup_run_in_language($languageCode, static function () use ($termId, $taxonomy, $args) {
        return wp_update_term($termId, $taxonomy, $args);
    });

    if (!is_wp_error($updated)) {
        return [
            'ok' => true,
            'updated' => $updated,
            'used_slug_fallback' => false,
            'message' => 'Updated term via wp_update_term.',
        ];
    }

    $term = get_term($termId, $taxonomy);
    if (!$term || is_wp_error($term)) {
        return [
            'ok' => false,
            'error' => $updated,
            'used_slug_fallback' => false,
            'message' => $updated->get_error_message(),
        ];
    }

    $slug = '';
    if (isset($args['slug']) && $args['slug'] !== '') {
        $slug = (string) $args['slug'];
    } elseif (isset($term->slug)) {
        $slug = (string) $term->slug;
    }

    if (
        !$sameSlugSupported
        || $slug === ''
        || !$languageCode
        || $updated->get_error_code() !== 'duplicate_term_slug'
    ) {
        return [
            'ok' => false,
            'error' => $updated,
            'used_slug_fallback' => false,
            'message' => $updated->get_error_message(),
        ];
    }

    $parent = isset($term->parent) ? (int) $term->parent : 0;
    $slugRows = tag_cleanup_find_term_slug_rows($slug, $taxonomy, $parent);
    $sameLanguageConflicts = [];
    $otherLanguageConflicts = [];
    $missingLanguageConflicts = [];

    foreach ($slugRows as $row) {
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
        return [
            'ok' => false,
            'error' => $updated,
            'used_slug_fallback' => false,
            'message' => $updated->get_error_message(),
        ];
    }

    $directFields = [];
    if (array_key_exists('name', $args) && $args['name'] !== '') {
        $directFields['name'] = $args['name'];
    }
    if (array_key_exists('slug', $args) && $args['slug'] !== '') {
        $directFields['slug'] = $slug;
    }

    if (!$directFields) {
        return [
            'ok' => false,
            'error' => $updated,
            'used_slug_fallback' => false,
            'message' => $updated->get_error_message(),
        ];
    }

    $directUpdate = tag_cleanup_directly_update_term_fields($termId, $taxonomy, $directFields);
    if (is_wp_error($directUpdate)) {
        return [
            'ok' => false,
            'error' => $directUpdate,
            'used_slug_fallback' => false,
            'message' => $directUpdate->get_error_message(),
        ];
    }

    return [
        'ok' => true,
        'updated' => $directUpdate,
        'used_slug_fallback' => true,
        'message' => 'Updated term via WPML-aware cross-language slug fallback.',
    ];
}

function tag_cleanup_translation_term_id(int|string $trid, string $languageCode): int
{
    if (!$trid) {
        return 0;
    }

    if (has_filter('wpml_get_element_translations')) {
        $translations = apply_filters('wpml_get_element_translations', null, $trid, tag_cleanup_taxonomy_element_type());
        if (is_array($translations) && isset($translations[$languageCode])) {
            $translation = $translations[$languageCode];
            if (is_object($translation) && !empty($translation->element_id)) {
                $termId = tag_cleanup_term_id_from_taxonomy_id((int) $translation->element_id);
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
        tag_cleanup_taxonomy_element_type()
    ));
    if ($termTaxonomyId <= 0) {
        return 0;
    }

    return tag_cleanup_term_id_from_taxonomy_id($termTaxonomyId);
}

function tag_cleanup_post_language(int $postId, string $postType): ?string
{
    if (!has_filter('wpml_element_language_details')) {
        return null;
    }

    $details = apply_filters('wpml_element_language_details', null, [
        'element_id' => $postId,
        'element_type' => apply_filters('wpml_element_type', $postType),
    ]);

    if (!is_object($details) || empty($details->language_code)) {
        return null;
    }

    return (string) $details->language_code;
}

function tag_cleanup_refresh_counts(array $termIds): void
{
    $termTaxonomyIds = [];
    foreach ($termIds as $termId) {
        $termId = (int) $termId;
        if ($termId <= 0) {
            continue;
        }
        $termTaxonomyId = tag_cleanup_term_taxonomy_id($termId);
        if ($termTaxonomyId > 0) {
            $termTaxonomyIds[] = $termTaxonomyId;
        }
    }

    if ($termTaxonomyIds) {
        wp_update_term_count_now(array_values(array_unique($termTaxonomyIds)), 'post_tag');
    }
}

function tag_cleanup_restore_object_relationships(int $termId, string $taxonomy, string $objectIdsRaw): array
{
    $rawIds = array_filter(array_map('trim', explode('|', $objectIdsRaw)));
    $objectIds = array_values(array_unique(array_filter(array_map('intval', $rawIds))));
    if (!$objectIds) {
        return ['ok' => true, 'attempted' => 0, 'restored' => 0, 'skipped_missing_posts' => 0];
    }

    $restored = 0;
    $skipped = 0;
    foreach ($objectIds as $objectId) {
        if ($objectId <= 0) {
            continue;
        }

        $post = get_post($objectId);
        if (!$post) {
            $skipped++;
            continue;
        }

        $result = wp_add_object_terms($objectId, $termId, $taxonomy, true);
        if (is_wp_error($result)) {
            return ['ok' => false, 'message' => $result->get_error_message()];
        }
        $restored++;
    }

    tag_cleanup_refresh_counts([$termId]);

    return [
        'ok' => true,
        'attempted' => count($objectIds),
        'restored' => $restored,
        'skipped_missing_posts' => $skipped,
    ];
}

function tag_cleanup_realign_translation_relationships(
    int $sourceTermId,
    int $sourceTtid,
    int|string $trid,
    string $sourceLanguage
): array {
    if ($sourceTermId <= 0 || !$trid || $sourceLanguage === '') {
        return ['ok' => false, 'message' => 'Missing source term context for relationship realignment.'];
    }
    if ($sourceTtid <= 0) {
        return ['ok' => false, 'message' => 'Missing source term_taxonomy_id for relationship realignment.'];
    }

    global $wpdb;

    $objectIds = get_objects_in_term($sourceTermId, 'post_tag');
    if (is_wp_error($objectIds)) {
        return ['ok' => false, 'message' => $objectIds->get_error_message()];
    }

    $movedByLanguage = [];
    $touchedTermIds = [$sourceTermId];
    $keptSameLanguage = 0;
    $skippedNoLanguage = 0;
    $skippedMissingTarget = 0;
    $moved = 0;

    foreach ($objectIds as $objectId) {
        $objectId = (int) $objectId;
        if ($objectId <= 0) {
            continue;
        }

        $post = get_post($objectId);
        if (!$post) {
            $skippedNoLanguage++;
            continue;
        }

        $postLanguage = tag_cleanup_post_language($objectId, (string) $post->post_type);
        if (!$postLanguage) {
            $skippedNoLanguage++;
            continue;
        }

        if ($postLanguage === $sourceLanguage || ($sourceLanguage === 'pt' && $postLanguage === 'pt-pt')) {
            $keptSameLanguage++;
            continue;
        }

        $targetTermId = tag_cleanup_translation_term_id($trid, $postLanguage);
        if ($targetTermId <= 0 && $postLanguage === 'pt-pt') {
            $targetTermId = tag_cleanup_translation_term_id($trid, 'pt');
        }
        if ($targetTermId <= 0 || $targetTermId === $sourceTermId) {
            $skippedMissingTarget++;
            continue;
        }

        $targetTtid = tag_cleanup_term_taxonomy_id($targetTermId);
        if ($targetTtid <= 0) {
            return ['ok' => false, 'message' => sprintf('Unable to resolve target term_taxonomy_id for term %d.', $targetTermId)];
        }
        $targetValidationAction = [
            'target_ttid' => $targetTtid,
            'target_trid' => (string) $trid,
            'target_lang' => $postLanguage === 'pt-pt' ? 'pt' : $postLanguage,
        ];
        $targetValidation = tag_cleanup_validate_raw_term_identity($targetTermId, 'post_tag', $targetValidationAction, 'target', true);
        if (!($targetValidation['ok'] ?? false)) {
            return ['ok' => false, 'message' => $targetValidation['message'] ?? 'Unable to validate realignment target term identity.'];
        }

        $inserted = $wpdb->query($wpdb->prepare(
            "INSERT IGNORE INTO {$wpdb->term_relationships} (object_id, term_taxonomy_id, term_order)
             VALUES (%d, %d, 0)",
            $objectId,
            $targetTtid
        ));
        if ($inserted === false) {
            return ['ok' => false, 'message' => 'Failed to add exact target term relationship during realignment: ' . $wpdb->last_error];
        }

        $removeResult = wp_remove_object_terms($objectId, $sourceTermId, 'post_tag');
        if (is_wp_error($removeResult)) {
            return ['ok' => false, 'message' => $removeResult->get_error_message()];
        }
        $sourceStillLinked = (int) $wpdb->get_var($wpdb->prepare(
            "SELECT COUNT(*)
               FROM {$wpdb->term_relationships}
              WHERE object_id = %d
                AND term_taxonomy_id = %d",
            $objectId,
            $sourceTtid
        ));
        if ($removeResult === false || $sourceStillLinked > 0) {
            $deleted = $wpdb->delete(
                $wpdb->term_relationships,
                ['object_id' => $objectId, 'term_taxonomy_id' => $sourceTtid],
                ['%d', '%d']
            );
            if ($deleted !== 1) {
                return ['ok' => false, 'message' => 'Failed to remove the exact source term relationship during realignment.'];
            }
        }

        $moved++;
        $movedByLanguage[$postLanguage] = ($movedByLanguage[$postLanguage] ?? 0) + 1;
        $touchedTermIds[] = $targetTermId;
    }

    tag_cleanup_refresh_counts(array_values(array_unique($touchedTermIds)));

    $parts = [];
    foreach ($movedByLanguage as $language => $count) {
        $parts[] = sprintf('%s=%d', $language, $count);
    }
    $distribution = $parts ? implode(', ', $parts) : 'none';

    return [
        'ok' => true,
        'message' => sprintf(
            'Realigned %d relationships from %d by post language (%s). Kept %d same-language, skipped %d without language, skipped %d without sibling target.',
            $moved,
            $sourceTermId,
            $distribution,
            $keptSameLanguage,
            $skippedNoLanguage,
            $skippedMissingTarget
        ),
    ];
}

function tag_cleanup_move_relationships(int $sourceTermId, int $targetTermId, array $action): array
{
    $sourceValidation = tag_cleanup_validate_raw_term_identity($sourceTermId, 'post_tag', $action, 'source', true);
    if (!($sourceValidation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $sourceValidation['message'] ?? 'Unable to validate source term identity.'];
    }

    $targetValidation = tag_cleanup_validate_raw_term_identity($targetTermId, 'post_tag', $action, 'target', true);
    if (!($targetValidation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $targetValidation['message'] ?? 'Unable to validate target term identity.'];
    }

    $objectIds = get_objects_in_term($sourceTermId, 'post_tag');
    if (is_wp_error($objectIds)) {
        return ['ok' => false, 'message' => $objectIds->get_error_message()];
    }

    foreach ($objectIds as $objectId) {
        $result = wp_add_object_terms((int) $objectId, $targetTermId, 'post_tag', true);
        if (is_wp_error($result)) {
            return ['ok' => false, 'message' => $result->get_error_message()];
        }
    }

    $deleteResult = tag_cleanup_delete_term_wpml_aware($sourceTermId, 'post_tag', $action);
    if (!($deleteResult['ok'] ?? false)) {
        return ['ok' => false, 'message' => $deleteResult['message'] ?? 'Unable to delete the source term after moving relationships.'];
    }

    tag_cleanup_refresh_counts([$sourceTermId, $targetTermId]);

    return ['ok' => true, 'message' => sprintf('Moved %d objects from %d to %d', count($objectIds), $sourceTermId, $targetTermId)];
}

function tag_cleanup_load_actions(string $inputPath): array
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

function tag_cleanup_prepare_log(string $path)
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

function tag_cleanup_log_action($handle, array $payload): void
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

function tag_cleanup_apply_action(array $action, bool $dryRun, bool $sameSlugSupported): array
{
    $sourceTermId = (int) ($action['source_term_id'] ?? 0);
    $targetTermId = (int) ($action['target_term_id'] ?? 0);
    $actionType = $action['action_type'] ?? '';

    $term = $sourceTermId > 0 ? get_term($sourceTermId, 'post_tag') : null;
    $beforeName = $term && !is_wp_error($term) ? (string) $term->name : ($action['current_name'] ?? '');
    $beforeSlug = $term && !is_wp_error($term) ? (string) $term->slug : ($action['current_slug'] ?? '');

    $result = [
        'ok' => true,
        'message' => 'No-op',
        'before_name' => $beforeName,
        'before_slug' => $beforeSlug,
        'after_name' => $beforeName,
        'after_slug' => $beforeSlug,
    ];

    if (in_array($actionType, ['keep', 'exception'], true)) {
        $result['message'] = 'Skipped non-mutating action.';
        return $result;
    }

    if ($dryRun) {
        $result['message'] = 'Dry-run: action not applied.';
        $result['after_name'] = $action['new_name'] ?: $beforeName;
        $result['after_slug'] = $action['new_slug'] ?: $beforeSlug;
        return $result;
    }

    if ($actionType === 'rename' || $actionType === 'reslug') {
        if ($sourceTermId <= 0) {
            return ['ok' => false, 'message' => 'Missing source_term_id for rename/reslug'];
        }
        $sourceValidation = tag_cleanup_validate_raw_term_identity($sourceTermId, 'post_tag', $action, 'source', true);
        if (!($sourceValidation['ok'] ?? false)) {
            return ['ok' => false, 'message' => $sourceValidation['message'] ?? 'Unable to validate source term identity.'];
        }
        $args = [];
        if (!empty($action['new_name'])) {
            $args['name'] = $action['new_name'];
        }
        if (!empty($action['new_slug'])) {
            $args['slug'] = $action['new_slug'];
        }
        $updated = tag_cleanup_update_term_wpml_aware(
            $sourceTermId,
            'post_tag',
            $args,
            $action['source_lang'] ?? null,
            $sameSlugSupported
        );
        if (!($updated['ok'] ?? false)) {
            return ['ok' => false, 'message' => $updated['message'] ?? 'Unable to update the term.'];
        }
        $snapshot = tag_cleanup_term_snapshot($sourceTermId, 'post_tag');
        $term = get_term($sourceTermId, 'post_tag');
        $result['message'] = ($updated['used_slug_fallback'] ?? false)
            ? 'Updated term fields via WPML-aware slug fallback.'
            : 'Updated term fields.';
        $result['after_name'] = $snapshot['name'] ?? ($term && !is_wp_error($term) ? (string) $term->name : ($action['new_name'] ?: $beforeName));
        $result['after_slug'] = $snapshot['slug'] ?? ($term && !is_wp_error($term) ? (string) $term->slug : ($action['new_slug'] ?: $beforeSlug));
        return $result;
    }

    if ($actionType === 'delete') {
        if ($sourceTermId <= 0) {
            return ['ok' => false, 'message' => 'Missing source_term_id for delete'];
        }
        $deleted = tag_cleanup_delete_term_wpml_aware($sourceTermId, 'post_tag', $action);
        if (!($deleted['ok'] ?? false)) {
            return ['ok' => false, 'message' => $deleted['message'] ?? 'Unable to delete term.'];
        }
        $result['message'] = $deleted['message'] ?? 'Deleted term.';
        $result['after_name'] = '';
        $result['after_slug'] = '';
        return $result;
    }

    if ($actionType === 'merge_into') {
        if ($sourceTermId <= 0 || $targetTermId <= 0 || $sourceTermId === $targetTermId) {
            return ['ok' => false, 'message' => 'Invalid merge source or target term.'];
        }
        $mergeResult = tag_cleanup_move_relationships($sourceTermId, $targetTermId, $action);
        if (!$mergeResult['ok']) {
            return $mergeResult + ['before_name' => $beforeName, 'before_slug' => $beforeSlug, 'after_name' => '', 'after_slug' => ''];
        }
        $target = get_term($targetTermId, 'post_tag');
        $result['message'] = $mergeResult['message'];
        $result['after_name'] = $target && !is_wp_error($target) ? (string) $target->name : ($action['new_name'] ?? '');
        $result['after_slug'] = $target && !is_wp_error($target) ? (string) $target->slug : ($action['new_slug'] ?? '');
        return $result;
    }

    if ($actionType === 'create_translation') {
        if (!has_action('wpml_set_element_language_details') && !has_filter('wpml_element_language_details')) {
            return ['ok' => false, 'message' => 'WPML hooks are not available for translation creation.'];
        }
        if ($sourceTermId <= 0) {
            return ['ok' => false, 'message' => 'Missing source_term_id for create_translation'];
        }
        $sourceTtid = (int) ($action['source_ttid'] ?? 0);
        $sourceDetails = $sourceTtid > 0 ? tag_cleanup_wpml_details($sourceTtid) : null;
        $sourceLanguage = $sourceDetails->language_code ?? ($action['source_lang'] ?: 'pt');
        $sourceTrid = $sourceDetails->trid ?? ($action['source_trid'] ?: false);
        $hasExplicitSourceLanguageCode = array_key_exists('source_language_code', $action);
        $explicitSourceLanguageCode = $hasExplicitSourceLanguageCode ? trim((string) $action['source_language_code']) : null;
        $sourceLanguageCode = $hasExplicitSourceLanguageCode
            ? ($explicitSourceLanguageCode !== '' ? $explicitSourceLanguageCode : null)
            : ($sourceLanguage ?: null);
        $newName = $action['new_name'] ?: $beforeName;
        $newSlug = $action['new_slug'] ?: sanitize_title($newName);
        $targetLanguage = $action['target_lang'] ?? '';
        $existingTranslationTermId = tag_cleanup_translation_term_id($sourceTrid, $targetLanguage);

        if ($existingTranslationTermId > 0) {
            $updated = tag_cleanup_update_term_wpml_aware(
                $existingTranslationTermId,
                'post_tag',
                [
                    'name' => $newName,
                    'slug' => $newSlug,
                ],
                $targetLanguage,
                $sameSlugSupported
            );
            if (!($updated['ok'] ?? false)) {
                return ['ok' => false, 'message' => $updated['message'] ?? 'Unable to update the translated term.'];
            }
            $restoreResult = tag_cleanup_restore_object_relationships(
                $existingTranslationTermId,
                'post_tag',
                (string) ($action['object_ids'] ?? '')
            );
            if (!($restoreResult['ok'] ?? false)) {
                return ['ok' => false, 'message' => $restoreResult['message'] ?? 'Unable to restore post relationships for the translated tag.'];
            }
            $snapshot = tag_cleanup_term_snapshot($existingTranslationTermId, 'post_tag');
            $newTerm = get_term($existingTranslationTermId, 'post_tag');
            $result['message'] = ($updated['used_slug_fallback'] ?? false)
                ? 'Updated the existing translated tag via WPML-aware slug fallback.'
                : 'Updated the existing translated tag.';
            if (($restoreResult['attempted'] ?? 0) > 0) {
                $result['message'] .= sprintf(
                    ' Restored %d post relationships.',
                    (int) ($restoreResult['restored'] ?? 0)
                );
            }
            $result['after_name'] = $snapshot['name'] ?? ($newTerm && !is_wp_error($newTerm) ? (string) $newTerm->name : $newName);
            $result['after_slug'] = $snapshot['slug'] ?? ($newTerm && !is_wp_error($newTerm) ? (string) $newTerm->slug : $newSlug);
            return $result;
        }

        $inserted = tag_cleanup_run_in_language($targetLanguage, static function () use ($newName, $newSlug) {
            return wp_insert_term($newName, 'post_tag', ['slug' => $newSlug]);
        });

        if (is_wp_error($inserted)) {
            if ($sameSlugSupported && $inserted->get_error_code() === 'term_exists') {
                return [
                    'ok' => false,
                    'message' => 'WPML reported an existing term for the target slug while same-slug support is enabled. Check whether the target language context is filtered correctly before retrying.',
                ];
            }

            $existingFallback = term_exists($newSlug, 'post_tag');
            $newTermId = is_array($existingFallback) ? (int) $existingFallback['term_id'] : (is_int($existingFallback) ? $existingFallback : 0);
            if ($newTermId <= 0) {
                return ['ok' => false, 'message' => $inserted->get_error_message()];
            }
        } else {
            $newTermId = (int) $inserted['term_id'];
        }

        $newTtid = tag_cleanup_term_taxonomy_id($newTermId);
        $wpmlUpdate = tag_cleanup_set_wpml_details_verified($newTtid, $sourceTrid, $targetLanguage, $sourceLanguageCode);
        if (!($wpmlUpdate['ok'] ?? false)) {
            return ['ok' => false, 'message' => $wpmlUpdate['message'] ?? 'Unable to verify WPML language binding for the translated tag.'];
        }
        $restoreResult = tag_cleanup_restore_object_relationships(
            $newTermId,
            'post_tag',
            (string) ($action['object_ids'] ?? '')
        );
        if (!($restoreResult['ok'] ?? false)) {
            return ['ok' => false, 'message' => $restoreResult['message'] ?? 'Unable to restore post relationships for the translated tag.'];
        }
        $newTerm = get_term($newTermId, 'post_tag');
        $result['message'] = 'Created or linked translated tag.';
        if (($wpmlUpdate['used_direct_fallback'] ?? false)) {
            $result['message'] .= ' Verified with direct WPML fallback.';
        }
        if (($restoreResult['attempted'] ?? 0) > 0) {
            $result['message'] .= sprintf(
                ' Restored %d post relationships.',
                (int) ($restoreResult['restored'] ?? 0)
            );
        }
        $result['after_name'] = $newTerm && !is_wp_error($newTerm) ? (string) $newTerm->name : $newName;
        $result['after_slug'] = $newTerm && !is_wp_error($newTerm) ? (string) $newTerm->slug : $newSlug;
        return $result;
    }

    if ($actionType === 'recover_translation') {
        if (!has_action('wpml_set_element_language_details') && !has_filter('wpml_element_language_details')) {
            return ['ok' => false, 'message' => 'WPML hooks are not available for recovery.'];
        }

        $recoverLanguage = trim((string) ($action['source_lang'] ?? ''));
        if ($recoverLanguage === '') {
            return ['ok' => false, 'message' => 'Missing source_lang for recover_translation'];
        }

        $recoverTrid = (int) ($action['source_trid'] ?? 0);
        $referenceTtid = (int) ($action['target_ttid'] ?? 0);
        if ($recoverTrid <= 0 && $referenceTtid > 0) {
            $referenceDetails = tag_cleanup_wpml_details($referenceTtid);
            $recoverTrid = (int) ($referenceDetails->trid ?? 0);
        }
        if ($recoverTrid <= 0) {
            return ['ok' => false, 'message' => 'Missing source_trid for recover_translation'];
        }

        $hasExplicitSourceLanguageCode = array_key_exists('source_language_code', $action);
        $explicitSourceLanguageCode = $hasExplicitSourceLanguageCode ? trim((string) $action['source_language_code']) : null;
        $sourceLanguageCode = $hasExplicitSourceLanguageCode
            ? ($explicitSourceLanguageCode !== '' ? $explicitSourceLanguageCode : null)
            : null;
        $newName = $action['new_name'] ?: ($action['current_name'] ?: $beforeName);
        $newSlug = $action['new_slug'] ?: ($action['current_slug'] ?: sanitize_title($newName));
        $existingTranslationTermId = tag_cleanup_translation_term_id($recoverTrid, $recoverLanguage);

        if ($existingTranslationTermId > 0) {
            $updated = tag_cleanup_update_term_wpml_aware(
                $existingTranslationTermId,
                'post_tag',
                [
                    'name' => $newName,
                    'slug' => $newSlug,
                ],
                $recoverLanguage,
                $sameSlugSupported
            );
            if (!($updated['ok'] ?? false)) {
                return ['ok' => false, 'message' => $updated['message'] ?? 'Unable to update the recovered translated tag.'];
            }
            $existingTtid = tag_cleanup_term_taxonomy_id($existingTranslationTermId);
            tag_cleanup_set_wpml_details($existingTtid, $recoverTrid, $recoverLanguage, $sourceLanguageCode);
            $restoreResult = tag_cleanup_restore_object_relationships(
                $existingTranslationTermId,
                'post_tag',
                (string) ($action['object_ids'] ?? '')
            );
            if (!($restoreResult['ok'] ?? false)) {
                return ['ok' => false, 'message' => $restoreResult['message'] ?? 'Unable to restore post relationships for the recovered tag.'];
            }
            $snapshot = tag_cleanup_term_snapshot($existingTranslationTermId, 'post_tag');
            $term = get_term($existingTranslationTermId, 'post_tag');
            $result['message'] = ($updated['used_slug_fallback'] ?? false)
                ? 'Recovered the existing translated tag via WPML-aware slug fallback.'
                : 'Recovered the existing translated tag.';
            if (($restoreResult['attempted'] ?? 0) > 0) {
                $result['message'] .= sprintf(
                    ' Restored %d post relationships.',
                    (int) ($restoreResult['restored'] ?? 0)
                );
            }
            $result['after_name'] = $snapshot['name'] ?? ($term && !is_wp_error($term) ? (string) $term->name : $newName);
            $result['after_slug'] = $snapshot['slug'] ?? ($term && !is_wp_error($term) ? (string) $term->slug : $newSlug);
            return $result;
        }

        $inserted = tag_cleanup_run_in_language($recoverLanguage, static function () use ($newName, $newSlug) {
            return wp_insert_term($newName, 'post_tag', ['slug' => $newSlug]);
        });

        if (is_wp_error($inserted)) {
            $existingFallback = term_exists($newSlug, 'post_tag');
            $newTermId = is_array($existingFallback) ? (int) $existingFallback['term_id'] : (is_int($existingFallback) ? $existingFallback : 0);
            if ($newTermId <= 0) {
                return ['ok' => false, 'message' => $inserted->get_error_message()];
            }
        } else {
            $newTermId = (int) $inserted['term_id'];
        }

        $newTtid = tag_cleanup_term_taxonomy_id($newTermId);
        tag_cleanup_set_wpml_details($newTtid, $recoverTrid, $recoverLanguage, $sourceLanguageCode);
        $restoreResult = tag_cleanup_restore_object_relationships(
            $newTermId,
            'post_tag',
            (string) ($action['object_ids'] ?? '')
        );
        if (!($restoreResult['ok'] ?? false)) {
            return ['ok' => false, 'message' => $restoreResult['message'] ?? 'Unable to restore post relationships for the recovered tag.'];
        }
        $newTerm = get_term($newTermId, 'post_tag');
        $result['message'] = 'Recovered missing translated tag.';
        if (($restoreResult['attempted'] ?? 0) > 0) {
            $result['message'] .= sprintf(
                ' Restored %d post relationships.',
                (int) ($restoreResult['restored'] ?? 0)
            );
        }
        $result['after_name'] = $newTerm && !is_wp_error($newTerm) ? (string) $newTerm->name : $newName;
        $result['after_slug'] = $newTerm && !is_wp_error($newTerm) ? (string) $newTerm->slug : $newSlug;
        return $result;
    }

    if ($actionType === 'realign_translation_relationships') {
        $sourceTtid = (int) ($action['source_ttid'] ?? 0);
        if ($sourceTtid <= 0 && $sourceTermId > 0) {
            $sourceTtid = tag_cleanup_term_taxonomy_id($sourceTermId);
        }
        $sourceValidation = tag_cleanup_validate_raw_term_identity($sourceTermId, 'post_tag', $action, 'source', true);
        if (!($sourceValidation['ok'] ?? false)) {
            return ['ok' => false, 'message' => $sourceValidation['message'] ?? 'Unable to validate source term identity.'];
        }

        $realignResult = tag_cleanup_realign_translation_relationships(
            $sourceTermId,
            $sourceTtid,
            $action['source_trid'] ?? '',
            (string) ($action['source_lang'] ?? '')
        );
        if (!($realignResult['ok'] ?? false)) {
            return ['ok' => false, 'message' => $realignResult['message'] ?? 'Unable to realign translation relationships.'];
        }

        $snapshot = tag_cleanup_term_snapshot($sourceTermId, 'post_tag');
        $term = get_term($sourceTermId, 'post_tag');
        $result['message'] = $realignResult['message'] ?? 'Realigned translation relationships.';
        $result['after_name'] = $snapshot['name'] ?? ($term && !is_wp_error($term) ? (string) $term->name : $beforeName);
        $result['after_slug'] = $snapshot['slug'] ?? ($term && !is_wp_error($term) ? (string) $term->slug : $beforeSlug);
        return $result;
    }

    if ($actionType === 'rebind_translation') {
        if (!has_action('wpml_set_element_language_details') && !has_filter('wpml_element_language_details')) {
            return ['ok' => false, 'message' => 'WPML hooks are not available for rebind_translation.'];
        }
        if ($targetTermId > 0 && $targetTermId !== $sourceTermId) {
            $mergeResult = tag_cleanup_move_relationships($sourceTermId, $targetTermId, $action);
            if (!$mergeResult['ok']) {
                return $mergeResult + ['before_name' => $beforeName, 'before_slug' => $beforeSlug, 'after_name' => '', 'after_slug' => ''];
            }
            $target = get_term($targetTermId, 'post_tag');
            $result['message'] = 'Merged legacy translation into canonical pt term.';
            $result['after_name'] = $target && !is_wp_error($target) ? (string) $target->name : ($action['new_name'] ?? '');
            $result['after_slug'] = $target && !is_wp_error($target) ? (string) $target->slug : ($action['new_slug'] ?? '');
            return $result;
        }

        if ($sourceTermId <= 0) {
            return ['ok' => false, 'message' => 'Missing source_term_id for rebind_translation'];
        }
        $sourceValidation = tag_cleanup_validate_raw_term_identity($sourceTermId, 'post_tag', $action, 'source', true);
        if (!($sourceValidation['ok'] ?? false)) {
            return ['ok' => false, 'message' => $sourceValidation['message'] ?? 'Unable to validate source term identity.'];
        }
        $desiredTrid = trim((string) ($action['target_trid'] ?? ''));
        if ($desiredTrid === '') {
            $desiredTrid = trim((string) ($action['source_trid'] ?? ''));
        }
        $desiredLanguage = trim((string) ($action['target_lang'] ?? ''));
        if ($desiredTrid === '' || $desiredLanguage === '') {
            return ['ok' => false, 'message' => 'Missing target_trid or target_lang for rebind_translation'];
        }

        $updateArgs = [];
        $updated = ['used_slug_fallback' => false];
        if (!empty($action['new_name'])) {
            $updateArgs['name'] = $action['new_name'];
        }
        if (!empty($action['new_slug'])) {
            $updateArgs['slug'] = $action['new_slug'];
        }
        if ($updateArgs) {
            $updated = tag_cleanup_update_term_wpml_aware(
                $sourceTermId,
                'post_tag',
                $updateArgs,
                $action['target_lang'] ?? null,
                $sameSlugSupported
            );
            if (!($updated['ok'] ?? false)) {
                return ['ok' => false, 'message' => $updated['message'] ?? 'Unable to update the legacy translation tag.'];
            }
        }

        $sourceTtid = (int) ($action['source_ttid'] ?? 0);
        if ($sourceTtid <= 0) {
            $sourceTtid = tag_cleanup_term_taxonomy_id($sourceTermId);
        }
        $sourceLanguageCode = tag_cleanup_source_language_for_trid($desiredTrid, $desiredLanguage);
        $wpmlUpdate = tag_cleanup_set_wpml_details_verified($sourceTtid, $desiredTrid, $desiredLanguage, $sourceLanguageCode);
        if (!($wpmlUpdate['ok'] ?? false)) {
            return ['ok' => false, 'message' => $wpmlUpdate['message'] ?? 'Unable to verify WPML language binding update.'];
        }
        $snapshot = tag_cleanup_term_snapshot($sourceTermId, 'post_tag');
        $term = get_term($sourceTermId, 'post_tag');
        $usedDirectFallback = (bool) ($wpmlUpdate['used_direct_fallback'] ?? false);
        $result['message'] = ($updated['used_slug_fallback'] ?? false)
            ? 'Updated language binding for the legacy tag via WPML-aware slug fallback.'
            : 'Updated language binding for the legacy tag.';
        if ($usedDirectFallback) {
            $result['message'] .= ' Verified with direct WPML fallback.';
        }
        $result['after_name'] = $snapshot['name'] ?? ($term && !is_wp_error($term) ? (string) $term->name : ($action['new_name'] ?: $beforeName));
        $result['after_slug'] = $snapshot['slug'] ?? ($term && !is_wp_error($term) ? (string) $term->slug : ($action['new_slug'] ?: $beforeSlug));
        return $result;
    }

    return ['ok' => false, 'message' => "Unsupported action type: {$actionType}"];
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

$args = tag_cleanup_parse_assoc_args();
$inputPath = $args['input'] ?? '';
$batchFilter = array_values(array_filter(array_map('trim', explode(',', $args['batch'] ?? ''))));
$logPath = $args['log'] ?? (getcwd() . '/output/tag_apply_log.csv');
$dryRun = tag_cleanup_bool($args['dry-run'] ?? true);
$sameSlugSupported = tag_cleanup_bool($args['wpml-same-slug-supported'] ?? true);
$allowNeedsReview = tag_cleanup_bool($args['allow-needs-review'] ?? false);
$allowedStatuses = $allowNeedsReview ? ['auto_approved', 'approved', 'needs_review'] : ['auto_approved', 'approved'];
$batchOrder = array_flip(['rename_slug', 'legacy_ptpt', 'exact_merge', 'translation_gap_rename', 'translation_gap_rebind', 'translation_gap_create', 'create_translation', 'recover_translation', 'realign_translation_relationships', 'semantic_merge', 'delete_unused', 'review']);

if (!$inputPath) {
    fwrite(STDERR, "Missing input argument. With wp eval-file, pass it as input=/path/to/tag_actions_approved.csv.\n");
    exit(1);
}

$actions = tag_cleanup_load_actions($inputPath);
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
    $leftBatch = $batchOrder[$left['batch'] ?? 'review'] ?? 999;
    $rightBatch = $batchOrder[$right['batch'] ?? 'review'] ?? 999;
    if ($leftBatch === $rightBatch) {
        return strcmp($left['action_id'] ?? '', $right['action_id'] ?? '');
    }
    return $leftBatch <=> $rightBatch;
});

$logHandle = tag_cleanup_prepare_log($logPath);
$success = 0;
$failures = 0;

foreach ($actions as $action) {
    $payload = tag_cleanup_apply_action($action, $dryRun, $sameSlugSupported);
    if (!($payload['ok'] ?? false)) {
        $failures++;
    } else {
        $success++;
    }

    tag_cleanup_log_action($logHandle, [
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

tag_cleanup_log(sprintf(
    'Processed %d actions from %s (%d ok, %d errors, dry-run=%s, same-slug-supported=%s).',
    count($actions),
    $inputPath,
    $success,
    $failures,
    $dryRun ? 'true' : 'false',
    $sameSlugSupported ? 'true' : 'false'
));

if ($failures > 0) {
    exit(1);
}
