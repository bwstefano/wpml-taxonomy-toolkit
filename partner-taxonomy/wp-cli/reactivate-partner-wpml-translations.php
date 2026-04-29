<?php
/**
 * Recreate WPML translations for the partner taxonomy after the unification pass.
 *
 * Usage:
 *   wp --url=https://example.org eval-file reactivate-partner-wpml-translations.php -- \
 *     plan=~/media_partners_unification/partner_wpml_translation_plan.csv \
 *     merge-plan=~/media_partners_unification/partner_wpml_merge_plan.csv \
 *     baseline=~/media_partners_unification/partners_export_after_cleanup.csv \
 *     dry-run=1 repair-relationships=1 restore-missing=1 \
 *     log=~/media_partners_unification/partner_wpml_reactivation_dry_run.csv
 */

function mpu_wpml_reactivation_parse_args(): array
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

function mpu_wpml_reactivation_bool($value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function mpu_wpml_reactivation_read_csv(string $path): array
{
    $handle = fopen($path, 'rb');
    if ($handle === false) {
        throw new RuntimeException("Unable to open CSV: {$path}");
    }

    $headers = fgetcsv($handle);
    if (!is_array($headers)) {
        fclose($handle);
        throw new RuntimeException("CSV is empty: {$path}");
    }

    $headers[0] = preg_replace('/^\xEF\xBB\xBF/', '', (string) $headers[0]);
    $rows = [];
    while (($row = fgetcsv($handle)) !== false) {
        $item = [];
        foreach ($headers as $index => $header) {
            $item[(string) $header] = $row[$index] ?? '';
        }
        $rows[] = $item;
    }

    fclose($handle);
    return $rows;
}

function mpu_wpml_reactivation_prepare_log(string $path)
{
    if ($path === '') {
        return null;
    }

    $directory = dirname($path);
    if (!is_dir($directory)) {
        wp_mkdir_p($directory);
    }

    $handle = fopen($path, 'wb');
    if ($handle === false) {
        throw new RuntimeException("Unable to open log file: {$path}");
    }

    fputcsv($handle, [
        'timestamp',
        'dry_run',
        'phase',
        'status',
        'source_term_id',
        'language',
        'term_id',
        'term_taxonomy_id',
        'post_id',
        'message',
    ]);

    return $handle;
}

function mpu_wpml_reactivation_log($handle, bool $dryRun, string $phase, string $status, array $context = []): void
{
    if ($handle) {
        fputcsv($handle, [
            gmdate('c'),
            $dryRun ? '1' : '0',
            $phase,
            $status,
            (string) ($context['source_term_id'] ?? ''),
            (string) ($context['language'] ?? ''),
            (string) ($context['term_id'] ?? ''),
            (string) ($context['term_taxonomy_id'] ?? ''),
            (string) ($context['post_id'] ?? ''),
            (string) ($context['message'] ?? ''),
        ]);
    }
}

function mpu_wpml_reactivation_taxonomy_element_type(): string
{
    $elementType = apply_filters('wpml_element_type', 'partner');
    return $elementType === 'partner' ? 'tax_partner' : (string) $elementType;
}

function mpu_wpml_reactivation_wpml_table_exists(): bool
{
    global $wpdb;

    $table = $wpdb->prefix . 'icl_translations';
    return $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $table)) === $table;
}

function mpu_wpml_reactivation_term_row(int $termId): ?array
{
    global $wpdb;

    $row = $wpdb->get_row($wpdb->prepare(
        "SELECT t.term_id, t.name, t.slug, tt.term_taxonomy_id, tt.taxonomy, tt.parent, tt.count
           FROM {$wpdb->terms} t
           JOIN {$wpdb->term_taxonomy} tt ON tt.term_id = t.term_id
          WHERE t.term_id = %d
            AND tt.taxonomy = %s
          LIMIT 1",
        $termId,
        'partner'
    ), ARRAY_A);

    return is_array($row) ? $row : null;
}

function mpu_wpml_reactivation_term_id_for_ttid(int $ttid): int
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT term_id FROM {$wpdb->term_taxonomy} WHERE term_taxonomy_id = %d AND taxonomy = %s LIMIT 1",
        $ttid,
        'partner'
    ));
}

function mpu_wpml_reactivation_trid_for_ttid(int $ttid): int
{
    global $wpdb;

    if (!mpu_wpml_reactivation_wpml_table_exists()) {
        return 0;
    }

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT trid
           FROM {$wpdb->prefix}icl_translations
          WHERE element_id = %d
            AND element_type = %s
          LIMIT 1",
        $ttid,
        mpu_wpml_reactivation_taxonomy_element_type()
    ));
}

function mpu_wpml_reactivation_language_for_post(int $postId): string
{
    global $wpdb;

    $postType = get_post_type($postId);
    if (!$postType) {
        return 'pt';
    }

    if (!mpu_wpml_reactivation_wpml_table_exists()) {
        return 'pt';
    }

    $language = $wpdb->get_var($wpdb->prepare(
        "SELECT language_code
           FROM {$wpdb->prefix}icl_translations
          WHERE element_id = %d
            AND element_type = %s
          LIMIT 1",
        $postId,
        'post_' . $postType
    ));

    return $language ? (string) $language : 'pt';
}

function mpu_wpml_reactivation_translation_for_trid(int $trid, string $language): ?array
{
    global $wpdb;

    if ($trid <= 0 || !mpu_wpml_reactivation_wpml_table_exists()) {
        return null;
    }

    $ttid = (int) $wpdb->get_var($wpdb->prepare(
        "SELECT element_id
           FROM {$wpdb->prefix}icl_translations
          WHERE trid = %d
            AND element_type = %s
            AND language_code = %s
          LIMIT 1",
        $trid,
        mpu_wpml_reactivation_taxonomy_element_type(),
        $language
    ));

    if ($ttid <= 0) {
        return null;
    }

    $termId = mpu_wpml_reactivation_term_id_for_ttid($ttid);
    return $termId > 0 ? mpu_wpml_reactivation_term_row($termId) : null;
}

function mpu_wpml_reactivation_set_language(int $ttid, int $trid, string $language, ?string $sourceLanguage): void
{
    $args = [
        'element_id'           => $ttid,
        'element_type'         => mpu_wpml_reactivation_taxonomy_element_type(),
        'trid'                 => $trid > 0 ? $trid : false,
        'language_code'        => $language,
        'source_language_code' => $sourceLanguage,
    ];

    do_action('wpml_set_element_language_details', $args);
}

function mpu_wpml_reactivation_switch_language(?string $language): void
{
    if ($language) {
        do_action('wpml_switch_language', $language);
    }
}

function mpu_wpml_reactivation_copy_meta(int $sourceTermId, int $targetTermId, bool $dryRun, $logHandle, string $language, string $sourceId): int
{
    $copied = 0;
    foreach (['logo', 'partner_homepage_url'] as $metaKey) {
        $sourceValue = get_term_meta($sourceTermId, $metaKey, true);
        if ($sourceValue === '' || $sourceValue === null) {
            continue;
        }

        $targetValue = get_term_meta($targetTermId, $metaKey, true);
        if ($targetValue !== '' && $targetValue !== null) {
            continue;
        }

        if (!$dryRun) {
            update_term_meta($targetTermId, $metaKey, $sourceValue);
        }
        $copied++;
        mpu_wpml_reactivation_log($logHandle, $dryRun, 'term_meta', $dryRun ? 'would_copy' : 'copied', [
            'source_term_id' => $sourceId,
            'language' => $language,
            'term_id' => $targetTermId,
            'message' => "Copied {$metaKey} from {$sourceTermId}.",
        ]);
    }

    return $copied;
}

function mpu_wpml_reactivation_update_term(int $termId, string $name, string $slug, int $parent, bool $dryRun, $logHandle, string $phase, string $language, string $sourceId): array
{
    $row = mpu_wpml_reactivation_term_row($termId);
    if (!$row) {
        return ['ok' => false, 'message' => "Term {$termId} not found."];
    }

    $updates = [];
    if ((string) $row['name'] !== $name) {
        $updates['name'] = $name;
    }
    if ((string) $row['slug'] !== $slug) {
        $updates['slug'] = $slug;
    }
    if ((int) $row['parent'] !== $parent) {
        $updates['parent'] = $parent;
    }

    if (!$updates) {
        return ['ok' => true, 'updated' => false, 'message' => 'No term update needed.'];
    }

    $message = 'Update term ' . $termId . ' fields: ' . implode('|', array_keys($updates));
    if ($dryRun) {
        mpu_wpml_reactivation_log($logHandle, $dryRun, $phase, 'would_update_term', [
            'source_term_id' => $sourceId,
            'language' => $language,
            'term_id' => $termId,
            'term_taxonomy_id' => (int) $row['term_taxonomy_id'],
            'message' => $message,
        ]);
        return ['ok' => true, 'updated' => true, 'message' => $message];
    }

    mpu_wpml_reactivation_switch_language($language);
    $result = wp_update_term($termId, 'partner', $updates);
    mpu_wpml_reactivation_switch_language(null);

    if (is_wp_error($result)) {
        return ['ok' => false, 'message' => $result->get_error_message()];
    }

    clean_term_cache([$termId], 'partner');
    mpu_wpml_reactivation_log($logHandle, $dryRun, $phase, 'updated_term', [
        'source_term_id' => $sourceId,
        'language' => $language,
        'term_id' => $termId,
        'term_taxonomy_id' => (int) $row['term_taxonomy_id'],
        'message' => $message,
    ]);

    return ['ok' => true, 'updated' => true, 'message' => $message];
}

function mpu_wpml_reactivation_move_relationships(int $sourceTermId, int $targetTermId, bool $dryRun, $logHandle): array
{
    $objectIds = get_objects_in_term($sourceTermId, 'partner');
    if (is_wp_error($objectIds)) {
        return ['ok' => false, 'message' => $objectIds->get_error_message()];
    }

    $moved = 0;
    foreach (array_unique(array_map('intval', $objectIds)) as $objectId) {
        if ($dryRun) {
            $moved++;
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'eco_merge', 'would_move_relationship', [
                'source_term_id' => (string) $sourceTermId,
                'term_id' => $targetTermId,
                'post_id' => $objectId,
                'message' => "Would move object {$objectId} from {$sourceTermId} to {$targetTermId}.",
            ]);
            continue;
        }

        $addResult = wp_add_object_terms($objectId, $targetTermId, 'partner', true);
        if (is_wp_error($addResult)) {
            return ['ok' => false, 'message' => $addResult->get_error_message()];
        }

        $removeResult = wp_remove_object_terms($objectId, $sourceTermId, 'partner');
        if (is_wp_error($removeResult)) {
            return ['ok' => false, 'message' => $removeResult->get_error_message()];
        }

        $moved++;
    }

    $metaKey = '_yoast_wpseo_primary_partner';
    global $wpdb;
    $primaryPostIds = $wpdb->get_col($wpdb->prepare(
        "SELECT post_id FROM {$wpdb->postmeta} WHERE meta_key = %s AND meta_value = %s",
        $metaKey,
        (string) $sourceTermId
    ));
    foreach ($primaryPostIds as $postId) {
        if (!$dryRun) {
            update_post_meta((int) $postId, $metaKey, (string) $targetTermId);
        }
        mpu_wpml_reactivation_log($logHandle, $dryRun, 'eco_merge', $dryRun ? 'would_update_primary' : 'updated_primary', [
            'source_term_id' => (string) $sourceTermId,
            'term_id' => $targetTermId,
            'post_id' => (int) $postId,
            'message' => "Primary partner {$sourceTermId} -> {$targetTermId}.",
        ]);
    }

    return ['ok' => true, 'moved' => $moved, 'primary_updates' => count($primaryPostIds)];
}

function mpu_wpml_reactivation_apply_merge_plan(array $mergeRows, bool $dryRun, $logHandle): array
{
    $summary = ['success' => 0, 'failures' => 0, 'moved' => 0, 'primary_updates' => 0, 'deleted' => 0];

    foreach ($mergeRows as $row) {
        if (($row['action'] ?? '') !== 'merge_partner') {
            continue;
        }

        $sourceTermId = (int) ($row['source_term_id'] ?? 0);
        $targetTermId = (int) ($row['target_term_id'] ?? 0);
        $newName = trim((string) ($row['new_target_name'] ?? ''));
        $newSlug = trim((string) ($row['new_target_slug'] ?? ''));

        $source = mpu_wpml_reactivation_term_row($sourceTermId);
        $target = mpu_wpml_reactivation_term_row($targetTermId);
        if (!$source) {
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'eco_merge', 'skipped_missing_source', [
                'source_term_id' => (string) $sourceTermId,
                'term_id' => $targetTermId,
                'message' => "Source term {$sourceTermId} already missing.",
            ]);
            continue;
        }
        if (!$target) {
            $summary['failures']++;
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'eco_merge', 'failure', [
                'source_term_id' => (string) $sourceTermId,
                'term_id' => $targetTermId,
                'message' => "Target term {$targetTermId} not found.",
            ]);
            continue;
        }

        $move = mpu_wpml_reactivation_move_relationships($sourceTermId, $targetTermId, $dryRun, $logHandle);
        if (!($move['ok'] ?? false)) {
            $summary['failures']++;
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'eco_merge', 'failure', [
                'source_term_id' => (string) $sourceTermId,
                'term_id' => $targetTermId,
                'message' => $move['message'] ?? 'Unable to move relationships.',
            ]);
            continue;
        }

        $summary['moved'] += (int) ($move['moved'] ?? 0);
        $summary['primary_updates'] += (int) ($move['primary_updates'] ?? 0);
        mpu_wpml_reactivation_copy_meta($sourceTermId, $targetTermId, $dryRun, $logHandle, 'pt', (string) $targetTermId);

        if ($newName !== '' && $newSlug !== '') {
            $updated = mpu_wpml_reactivation_update_term($targetTermId, $newName, $newSlug, (int) $target['parent'], $dryRun, $logHandle, 'eco_merge', 'pt', (string) $targetTermId);
            if (!($updated['ok'] ?? false)) {
                $summary['failures']++;
                mpu_wpml_reactivation_log($logHandle, $dryRun, 'eco_merge', 'failure', [
                    'source_term_id' => (string) $sourceTermId,
                    'term_id' => $targetTermId,
                    'message' => $updated['message'] ?? 'Unable to rename target.',
                ]);
                continue;
            }
        }

        if ($dryRun) {
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'eco_merge', 'would_delete_source', [
                'source_term_id' => (string) $sourceTermId,
                'term_id' => $targetTermId,
                'message' => "Would delete source term {$sourceTermId}.",
            ]);
        } else {
            $delete = wp_delete_term($sourceTermId, 'partner');
            if (is_wp_error($delete) || $delete === false) {
                $summary['failures']++;
                mpu_wpml_reactivation_log($logHandle, $dryRun, 'eco_merge', 'failure', [
                    'source_term_id' => (string) $sourceTermId,
                    'term_id' => $targetTermId,
                    'message' => is_wp_error($delete) ? $delete->get_error_message() : 'Unable to delete source term.',
                ]);
                continue;
            }
            $summary['deleted']++;
        }

        $summary['success']++;
    }

    return $summary;
}

function mpu_wpml_reactivation_group_plan(array $planRows): array
{
    $groups = [];
    foreach ($planRows as $row) {
        $sourceId = (string) ($row['source_term_id'] ?? '');
        if ($sourceId === '') {
            continue;
        }
        $groups[$sourceId][(string) ($row['target_language'] ?? '')] = $row;
    }

    return $groups;
}

function mpu_wpml_reactivation_ensure_translations(array $planGroups, bool $dryRun, $logHandle): array
{
    $summary = ['set_original' => 0, 'created' => 0, 'updated' => 0, 'existing' => 0, 'failures' => 0];

    foreach ($planGroups as $sourceId => $byLanguage) {
        if (!isset($byLanguage['pt'])) {
            $summary['failures']++;
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'failure', [
                'source_term_id' => $sourceId,
                'message' => 'Missing pt row in plan.',
            ]);
            continue;
        }

        $sourceTermId = (int) $sourceId;
        $source = mpu_wpml_reactivation_term_row($sourceTermId);
        if (!$source) {
            $summary['failures']++;
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'failure', [
                'source_term_id' => $sourceId,
                'message' => "Source term {$sourceId} not found.",
            ]);
            continue;
        }

        $ptPlan = $byLanguage['pt'];
        $ptName = (string) ($ptPlan['target_name'] ?? $source['name']);
        $ptSlug = (string) ($ptPlan['target_slug'] ?? $source['slug']);
        $ptParent = (int) ($source['parent'] ?? 0);
        $trid = mpu_wpml_reactivation_trid_for_ttid((int) $source['term_taxonomy_id']);

        $updated = mpu_wpml_reactivation_update_term($sourceTermId, $ptName, $ptSlug, $ptParent, $dryRun, $logHandle, 'translations', 'pt', $sourceId);
        if (!($updated['ok'] ?? false)) {
            $summary['failures']++;
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'failure', [
                'source_term_id' => $sourceId,
                'language' => 'pt',
                'term_id' => $sourceTermId,
                'message' => $updated['message'] ?? 'Unable to update source term.',
            ]);
            continue;
        }
        if ($updated['updated'] ?? false) {
            $summary['updated']++;
        }

        if ($dryRun) {
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'would_set_original', [
                'source_term_id' => $sourceId,
                'language' => 'pt',
                'term_id' => $sourceTermId,
                'term_taxonomy_id' => (int) $source['term_taxonomy_id'],
                'message' => 'Would set source term as pt original.',
            ]);
        } else {
            mpu_wpml_reactivation_set_language((int) $source['term_taxonomy_id'], $trid, 'pt', null);
            $trid = mpu_wpml_reactivation_trid_for_ttid((int) $source['term_taxonomy_id']);
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'set_original', [
                'source_term_id' => $sourceId,
                'language' => 'pt',
                'term_id' => $sourceTermId,
                'term_taxonomy_id' => (int) $source['term_taxonomy_id'],
                'message' => "Set source term as pt original in trid {$trid}.",
            ]);
        }
        $summary['set_original']++;

        if ($dryRun && $trid <= 0) {
            $trid = (int) ($ptPlan['source_trid'] ?? 0);
        }

        foreach (['en', 'es'] as $language) {
            if (!isset($byLanguage[$language])) {
                continue;
            }

            $plan = $byLanguage[$language];
            $name = (string) ($plan['target_name'] ?? '');
            $slug = (string) ($plan['target_slug'] ?? '');
            if ($name === '' || $slug === '') {
                $summary['failures']++;
                mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'failure', [
                    'source_term_id' => $sourceId,
                    'language' => $language,
                    'message' => 'Missing translation name or slug.',
                ]);
                continue;
            }

            $existing = $trid > 0 ? mpu_wpml_reactivation_translation_for_trid($trid, $language) : null;
            if ($existing) {
                $translationTermId = (int) $existing['term_id'];
                $update = mpu_wpml_reactivation_update_term($translationTermId, $name, $slug, 0, $dryRun, $logHandle, 'translations', $language, $sourceId);
                if (!($update['ok'] ?? false)) {
                    $summary['failures']++;
                    mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'failure', [
                        'source_term_id' => $sourceId,
                        'language' => $language,
                        'term_id' => $translationTermId,
                        'message' => $update['message'] ?? 'Unable to update existing translation.',
                    ]);
                    continue;
                }
                if (!$dryRun) {
                    mpu_wpml_reactivation_set_language((int) $existing['term_taxonomy_id'], $trid, $language, 'pt');
                }
                mpu_wpml_reactivation_copy_meta($sourceTermId, $translationTermId, $dryRun, $logHandle, $language, $sourceId);
                $summary['existing']++;
                continue;
            }

            if ($dryRun) {
                $summary['created']++;
                mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'would_create_translation', [
                    'source_term_id' => $sourceId,
                    'language' => $language,
                    'message' => "Would create {$language} translation {$name} ({$slug}).",
                ]);
                continue;
            }

            mpu_wpml_reactivation_switch_language($language);
            $insert = wp_insert_term($name, 'partner', ['slug' => $slug, 'parent' => 0]);
            mpu_wpml_reactivation_switch_language(null);

            if (is_wp_error($insert)) {
                $summary['failures']++;
                mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'failure', [
                    'source_term_id' => $sourceId,
                    'language' => $language,
                    'message' => $insert->get_error_message(),
                ]);
                continue;
            }

            $translationTermId = (int) ($insert['term_id'] ?? 0);
            $translation = mpu_wpml_reactivation_term_row($translationTermId);
            if (!$translation) {
                $summary['failures']++;
                mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'failure', [
                    'source_term_id' => $sourceId,
                    'language' => $language,
                    'term_id' => $translationTermId,
                    'message' => 'Inserted term was not found.',
                ]);
                continue;
            }

            mpu_wpml_reactivation_set_language((int) $translation['term_taxonomy_id'], $trid, $language, 'pt');
            mpu_wpml_reactivation_copy_meta($sourceTermId, $translationTermId, $dryRun, $logHandle, $language, $sourceId);
            $summary['created']++;
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'translations', 'created_translation', [
                'source_term_id' => $sourceId,
                'language' => $language,
                'term_id' => $translationTermId,
                'term_taxonomy_id' => (int) $translation['term_taxonomy_id'],
                'message' => "Created {$language} translation in trid {$trid}.",
            ]);
        }
    }

    return $summary;
}

function mpu_wpml_reactivation_translation_map(array $planGroups): array
{
    $map = [];
    foreach ($planGroups as $sourceId => $byLanguage) {
        $source = mpu_wpml_reactivation_term_row((int) $sourceId);
        if (!$source) {
            continue;
        }
        $trid = mpu_wpml_reactivation_trid_for_ttid((int) $source['term_taxonomy_id']);
        if ($trid <= 0) {
            continue;
        }

        foreach (['pt', 'en', 'es'] as $language) {
            $row = $language === 'pt' ? $source : mpu_wpml_reactivation_translation_for_trid($trid, $language);
            if (!$row) {
                continue;
            }
            $map[$sourceId][$language] = [
                'term_id' => (int) $row['term_id'],
                'ttid' => (int) $row['term_taxonomy_id'],
            ];
        }
    }

    return $map;
}

function mpu_wpml_reactivation_apply_parents(array $planGroups, array $translationMap, bool $dryRun, $logHandle): array
{
    $summary = ['updated' => 0, 'skipped' => 0, 'failures' => 0];

    foreach ($planGroups as $sourceId => $byLanguage) {
        $parentSourceId = (string) ((int) ($byLanguage['pt']['current_parent'] ?? 0));
        if ($parentSourceId === '0') {
            continue;
        }

        foreach (['pt', 'en', 'es'] as $language) {
            if (!isset($translationMap[$sourceId][$language])) {
                $summary['skipped']++;
                continue;
            }

            $childTermId = (int) $translationMap[$sourceId][$language]['term_id'];
            $parentTermId = isset($translationMap[$parentSourceId][$language])
                ? (int) $translationMap[$parentSourceId][$language]['term_id']
                : (int) $parentSourceId;

            $row = mpu_wpml_reactivation_term_row($childTermId);
            if (!$row) {
                $summary['failures']++;
                continue;
            }

            if ((int) $row['parent'] === $parentTermId) {
                continue;
            }

            if ($dryRun) {
                $summary['updated']++;
                mpu_wpml_reactivation_log($logHandle, $dryRun, 'parents', 'would_update_parent', [
                    'source_term_id' => $sourceId,
                    'language' => $language,
                    'term_id' => $childTermId,
                    'message' => "Would set parent to {$parentTermId}.",
                ]);
                continue;
            }

            $result = wp_update_term($childTermId, 'partner', ['parent' => $parentTermId]);
            if (is_wp_error($result)) {
                $summary['failures']++;
                mpu_wpml_reactivation_log($logHandle, $dryRun, 'parents', 'failure', [
                    'source_term_id' => $sourceId,
                    'language' => $language,
                    'term_id' => $childTermId,
                    'message' => $result->get_error_message(),
                ]);
                continue;
            }

            $summary['updated']++;
            mpu_wpml_reactivation_log($logHandle, $dryRun, 'parents', 'updated_parent', [
                'source_term_id' => $sourceId,
                'language' => $language,
                'term_id' => $childTermId,
                'message' => "Set parent to {$parentTermId}.",
            ]);
        }
    }

    return $summary;
}

function mpu_wpml_reactivation_relationship_post_ids(array $ttids): array
{
    global $wpdb;

    $ttids = array_values(array_unique(array_filter(array_map('intval', $ttids))));
    if (!$ttids) {
        return [];
    }

    $placeholders = implode(',', array_fill(0, count($ttids), '%d'));
    return array_map('intval', $wpdb->get_col($wpdb->prepare(
        "SELECT DISTINCT object_id FROM {$wpdb->term_relationships} WHERE term_taxonomy_id IN ({$placeholders})",
        $ttids
    )));
}

function mpu_wpml_reactivation_post_has_ttid(int $postId, int $ttid): bool
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(*) FROM {$wpdb->term_relationships} WHERE object_id = %d AND term_taxonomy_id = %d",
        $postId,
        $ttid
    )) > 0;
}

function mpu_wpml_reactivation_remove_ttid(int $postId, int $ttid): void
{
    global $wpdb;

    $wpdb->delete($wpdb->term_relationships, [
        'object_id' => $postId,
        'term_taxonomy_id' => $ttid,
    ], ['%d', '%d']);
}

function mpu_wpml_reactivation_load_baseline(string $path): array
{
    if ($path === '') {
        return [];
    }

    $rows = mpu_wpml_reactivation_read_csv($path);
    $baseline = [];
    foreach ($rows as $row) {
        $termId = (string) ($row['term_id'] ?? '');
        if ($termId === '') {
            continue;
        }

        $ids = [];
        foreach (explode('|', (string) ($row['object_ids'] ?? '')) as $id) {
            $id = (int) trim($id);
            if ($id > 0) {
                $ids[] = $id;
            }
        }
        $baseline[$termId] = array_values(array_unique($ids));
    }

    if (isset($baseline['8281'])) {
        $baseline['1746'] = array_values(array_unique(array_merge($baseline['1746'] ?? [], $baseline['8281'])));
        unset($baseline['8281']);
    }

    return $baseline;
}

function mpu_wpml_reactivation_repair_relationships(array $translationMap, array $baseline, bool $restoreMissing, bool $dryRun, $logHandle): array
{
    $summary = [
        'groups' => 0,
        'post_checks' => 0,
        'would_add' => 0,
        'added' => 0,
        'would_remove' => 0,
        'removed' => 0,
        'would_restore_missing' => 0,
        'restored_missing' => 0,
        'primary_updates' => 0,
        'missing_baseline_relationships' => 0,
        'failures' => 0,
    ];

    $metaKey = '_yoast_wpseo_primary_partner';

    foreach ($translationMap as $sourceId => $byLanguage) {
        $ttids = array_map(static fn($item) => (int) $item['ttid'], $byLanguage);
        $termIds = array_map(static fn($item) => (int) $item['term_id'], $byLanguage);
        $postIds = mpu_wpml_reactivation_relationship_post_ids($ttids);

        foreach ($baseline[$sourceId] ?? [] as $baselinePostId) {
            if (!in_array((int) $baselinePostId, $postIds, true)) {
                $summary['missing_baseline_relationships']++;
                if ($restoreMissing) {
                    $postIds[] = (int) $baselinePostId;
                    $summary[$dryRun ? 'would_restore_missing' : 'restored_missing']++;
                    mpu_wpml_reactivation_log($logHandle, $dryRun, 'relationships', $dryRun ? 'would_restore_missing' : 'restored_missing', [
                        'source_term_id' => $sourceId,
                        'post_id' => (int) $baselinePostId,
                        'message' => 'Baseline post was missing from all translations in this group.',
                    ]);
                } else {
                    mpu_wpml_reactivation_log($logHandle, $dryRun, 'relationships', 'missing_baseline_relationship', [
                        'source_term_id' => $sourceId,
                        'post_id' => (int) $baselinePostId,
                        'message' => 'Baseline post is missing from all translations in this group.',
                    ]);
                }
            }
        }

        $summary['groups']++;
        foreach (array_values(array_unique($postIds)) as $postId) {
            $summary['post_checks']++;
            $postLanguage = mpu_wpml_reactivation_language_for_post((int) $postId);
            $expectedLanguage = isset($byLanguage[$postLanguage]) ? $postLanguage : 'pt';
            $expectedTermId = (int) $byLanguage[$expectedLanguage]['term_id'];
            $expectedTtid = (int) $byLanguage[$expectedLanguage]['ttid'];

            if (!mpu_wpml_reactivation_post_has_ttid((int) $postId, $expectedTtid)) {
                if ($dryRun) {
                    $summary['would_add']++;
                    mpu_wpml_reactivation_log($logHandle, $dryRun, 'relationships', 'would_add_expected', [
                        'source_term_id' => $sourceId,
                        'language' => $expectedLanguage,
                        'term_id' => $expectedTermId,
                        'term_taxonomy_id' => $expectedTtid,
                        'post_id' => (int) $postId,
                        'message' => "Would add expected {$expectedLanguage} partner term.",
                    ]);
                } else {
                    $add = wp_add_object_terms((int) $postId, $expectedTermId, 'partner', true);
                    if (is_wp_error($add)) {
                        $summary['failures']++;
                        mpu_wpml_reactivation_log($logHandle, $dryRun, 'relationships', 'failure', [
                            'source_term_id' => $sourceId,
                            'language' => $expectedLanguage,
                            'term_id' => $expectedTermId,
                            'post_id' => (int) $postId,
                            'message' => $add->get_error_message(),
                        ]);
                        continue;
                    }
                    $summary['added']++;
                }
            }

            foreach ($byLanguage as $language => $termInfo) {
                $ttid = (int) $termInfo['ttid'];
                if ($ttid === $expectedTtid || !mpu_wpml_reactivation_post_has_ttid((int) $postId, $ttid)) {
                    continue;
                }

                if ($dryRun) {
                    $summary['would_remove']++;
                    mpu_wpml_reactivation_log($logHandle, $dryRun, 'relationships', 'would_remove_wrong_language', [
                        'source_term_id' => $sourceId,
                        'language' => $language,
                        'term_id' => (int) $termInfo['term_id'],
                        'term_taxonomy_id' => $ttid,
                        'post_id' => (int) $postId,
                        'message' => "Would remove {$language} partner term from {$postLanguage} post.",
                    ]);
                } else {
                    mpu_wpml_reactivation_remove_ttid((int) $postId, $ttid);
                    $summary['removed']++;
                }
            }

            $primary = (int) get_post_meta((int) $postId, $metaKey, true);
            if ($primary > 0 && in_array($primary, $termIds, true) && $primary !== $expectedTermId) {
                if (!$dryRun) {
                    update_post_meta((int) $postId, $metaKey, (string) $expectedTermId);
                }
                $summary['primary_updates']++;
                mpu_wpml_reactivation_log($logHandle, $dryRun, 'relationships', $dryRun ? 'would_update_primary' : 'updated_primary', [
                    'source_term_id' => $sourceId,
                    'language' => $expectedLanguage,
                    'term_id' => $expectedTermId,
                    'post_id' => (int) $postId,
                    'message' => "Primary partner {$primary} -> {$expectedTermId}.",
                ]);
            }
        }

        if (!$dryRun) {
            wp_update_term_count_now($ttids, 'partner');
        }
    }

    return $summary;
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

if (!taxonomy_exists('partner')) {
    fwrite(STDERR, "Taxonomy not registered: partner\n");
    exit(1);
}

if (!mpu_wpml_reactivation_wpml_table_exists()) {
    fwrite(STDERR, "WPML translations table not found. Reactivate/configure WPML before running this script.\n");
    exit(1);
}

$args = mpu_wpml_reactivation_parse_args();
$planPath = (string) ($args['plan'] ?? '');
$mergePlanPath = (string) ($args['merge-plan'] ?? '');
$baselinePath = (string) ($args['baseline'] ?? '');
$logPath = (string) ($args['log'] ?? '');
$dryRun = !isset($args['dry-run']) || !in_array(strtolower((string) $args['dry-run']), ['0', 'false', 'no'], true);
$allowNeedsReview = mpu_wpml_reactivation_bool($args['allow-needs-review'] ?? false);
$repairRelationships = mpu_wpml_reactivation_bool($args['repair-relationships'] ?? false);
$restoreMissing = mpu_wpml_reactivation_bool($args['restore-missing'] ?? false);

if ($planPath === '' || !is_readable($planPath)) {
    fwrite(STDERR, "Missing or unreadable plan CSV. Pass plan=/path/to/partner_wpml_translation_plan.csv\n");
    exit(1);
}

$planRows = mpu_wpml_reactivation_read_csv($planPath);
$mergeRows = ($mergePlanPath !== '' && is_readable($mergePlanPath)) ? mpu_wpml_reactivation_read_csv($mergePlanPath) : [];

if (!$allowNeedsReview) {
    $needsReview = array_values(array_filter($planRows, static function (array $row): bool {
        return ($row['review_status'] ?? '') === 'needs_review';
    }));
    if ($needsReview) {
        fwrite(STDERR, sprintf(
            "Plan has %d needs_review rows. Review/edit the CSV and mark them approved, or rerun with allow-needs-review=1.\n",
            count($needsReview)
        ));
        exit(1);
    }
}

$logHandle = mpu_wpml_reactivation_prepare_log($logPath);
$planGroups = mpu_wpml_reactivation_group_plan($planRows);
$baseline = $baselinePath !== '' && is_readable($baselinePath) ? mpu_wpml_reactivation_load_baseline($baselinePath) : [];

$mergeSummary = mpu_wpml_reactivation_apply_merge_plan($mergeRows, $dryRun, $logHandle);
$translationSummary = mpu_wpml_reactivation_ensure_translations($planGroups, $dryRun, $logHandle);

$relationshipSummary = [];
if ($repairRelationships) {
    $translationMap = $dryRun ? [] : mpu_wpml_reactivation_translation_map($planGroups);

    if ($dryRun) {
        /*
         * In dry-run, translations do not exist yet. Audit only the current pt/source
         * terms plus any already-existing translations.
         */
        $translationMap = mpu_wpml_reactivation_translation_map($planGroups);
    }

    $relationshipSummary = mpu_wpml_reactivation_repair_relationships($translationMap, $baseline, $restoreMissing, $dryRun, $logHandle);
}

if ($logHandle) {
    fclose($logHandle);
}

$summary = [
    'dry_run' => $dryRun ? 1 : 0,
    'allow_needs_review' => $allowNeedsReview ? 1 : 0,
    'repair_relationships' => $repairRelationships ? 1 : 0,
    'restore_missing' => $restoreMissing ? 1 : 0,
    'merge' => $mergeSummary,
    'translations' => $translationSummary,
    'relationships' => $relationshipSummary,
    'log' => $logPath,
];

if (class_exists('WP_CLI')) {
    WP_CLI::log('Partner WPML reactivation summary: ' . wp_json_encode($summary));
} else {
    fwrite(STDOUT, 'Partner WPML reactivation summary: ' . json_encode($summary) . PHP_EOL);
}

$failures = (int) ($mergeSummary['failures'] ?? 0)
    + (int) ($translationSummary['failures'] ?? 0)
    + (int) ($relationshipSummary['failures'] ?? 0);

if ($failures > 0) {
    exit(1);
}
