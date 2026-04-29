<?php

function mpu_parse_assoc_args(): array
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

function mpu_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function mpu_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function mpu_taxonomy_element_type(): string
{
    $elementType = apply_filters('wpml_element_type', 'partner');
    return $elementType === 'partner' ? 'tax_partner' : (string) $elementType;
}

function mpu_wpml_table_exists(): bool
{
    global $wpdb;
    $table = $wpdb->prefix . 'icl_translations';
    return $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $table)) === $table;
}

function mpu_raw_term_row(int $termId, string $taxonomy): ?array
{
    global $wpdb;

    $wpmlJoin = '';
    $wpmlSelect = "'' AS trid, '' AS language_code, '' AS source_language_code";
    if (mpu_wpml_table_exists()) {
        $translationsTable = $wpdb->prefix . 'icl_translations';
        $wpmlSelect = 'tr.trid, tr.language_code, tr.source_language_code';
        $wpmlJoin = $wpdb->prepare(
            "LEFT JOIN {$translationsTable} tr
                ON tr.element_id = tt.term_taxonomy_id
               AND tr.element_type = %s",
            mpu_taxonomy_element_type()
        );
    }

    $query = "SELECT
                t.term_id,
                t.name,
                t.slug,
                tt.term_taxonomy_id,
                tt.taxonomy,
                tt.count,
                tt.parent,
                {$wpmlSelect}
              FROM {$wpdb->terms} t
              JOIN {$wpdb->term_taxonomy} tt
                ON tt.term_id = t.term_id
              {$wpmlJoin}
              WHERE t.term_id = %d
                AND tt.taxonomy = %s
              LIMIT 1";

    $row = $wpdb->get_row($wpdb->prepare($query, $termId, $taxonomy), ARRAY_A);
    return is_array($row) ? $row : null;
}

function mpu_validate_term_identity(int $termId, string $taxonomy, array $action, string $prefix): array
{
    $row = mpu_raw_term_row($termId, $taxonomy);
    if (!$row) {
        return ['ok' => false, 'message' => sprintf('Term %d does not exist in taxonomy %s.', $termId, $taxonomy)];
    }

    $expectedTtid = (int) ($action[$prefix . '_ttid'] ?? 0);
    $actualTtid = (int) ($row['term_taxonomy_id'] ?? 0);
    if ($expectedTtid > 0 && $actualTtid !== $expectedTtid) {
        return [
            'ok' => false,
            'message' => sprintf('Term %d has term_taxonomy_id %d, not expected %d.', $termId, $actualTtid, $expectedTtid),
        ];
    }

    $expectedTrid = trim((string) ($action[$prefix . '_trid'] ?? ''));
    $actualTrid = trim((string) ($row['trid'] ?? ''));
    if ($expectedTrid !== '' && $actualTrid !== $expectedTrid) {
        return [
            'ok' => false,
            'message' => sprintf('Term %d has WPML trid %s, not expected %s.', $termId, $actualTrid ?: '(empty)', $expectedTrid),
        ];
    }

    $expectedLanguage = trim((string) ($action[$prefix . '_lang'] ?? ''));
    $actualLanguage = trim((string) ($row['language_code'] ?? ''));
    if ($expectedLanguage !== '' && $actualLanguage !== $expectedLanguage) {
        return [
            'ok' => false,
            'message' => sprintf('Term %d has WPML language %s, not expected %s.', $termId, $actualLanguage ?: '(empty)', $expectedLanguage),
        ];
    }

    return ['ok' => true, 'row' => $row];
}

function mpu_current_language(): ?string
{
    if (!has_filter('wpml_current_language')) {
        return defined('ICL_LANGUAGE_CODE') ? (string) ICL_LANGUAGE_CODE : null;
    }

    $language = apply_filters('wpml_current_language', null);
    return is_string($language) && $language !== '' ? $language : null;
}

function mpu_run_in_language(?string $languageCode, callable $callback): mixed
{
    if (!$languageCode || !has_action('wpml_switch_language')) {
        return $callback();
    }

    $previousLanguage = mpu_current_language();
    do_action('wpml_switch_language', $languageCode);

    try {
        return $callback();
    } finally {
        do_action('wpml_switch_language', $previousLanguage);
    }
}

function mpu_load_actions(string $inputPath): array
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

function mpu_prepare_log(string $path)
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
            'review_status',
            'source_term_id',
            'target_term_id',
            'moved_objects',
            'updated_primary_terms',
            'copied_meta',
            'deleted_source',
            'message',
        ]);
    }

    return $handle;
}

function mpu_log_action($handle, array $payload): void
{
    fputcsv($handle, [
        gmdate('c'),
        $payload['dry_run'] ? '1' : '0',
        $payload['status'],
        $payload['action_id'],
        $payload['batch'],
        $payload['action_type'],
        $payload['review_status'],
        $payload['source_term_id'],
        $payload['target_term_id'],
        $payload['moved_objects'],
        $payload['updated_primary_terms'],
        $payload['copied_meta'],
        $payload['deleted_source'],
        $payload['message'],
    ]);
}

function mpu_pipe_ids(string $raw): array
{
    $ids = array_map('intval', array_filter(array_map('trim', explode('|', $raw))));
    return array_values(array_unique(array_filter($ids)));
}

function mpu_objects_for_term(int $termId, string $taxonomy): array
{
    $objects = get_objects_in_term($termId, $taxonomy);
    if (is_wp_error($objects)) {
        return [];
    }

    return array_values(array_unique(array_map('intval', $objects)));
}

function mpu_child_count(int $termId, string $taxonomy): int
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(*)
           FROM {$wpdb->term_taxonomy}
          WHERE taxonomy = %s
            AND parent = %d",
        $taxonomy,
        $termId
    ));
}

function mpu_move_relationships(int $sourceTermId, int $targetTermId, string $taxonomy): array
{
    $objectIds = mpu_objects_for_term($sourceTermId, $taxonomy);
    $moved = 0;

    foreach ($objectIds as $objectId) {
        $addResult = wp_add_object_terms($objectId, $targetTermId, $taxonomy, true);
        if (is_wp_error($addResult)) {
            return ['ok' => false, 'message' => $addResult->get_error_message()];
        }

        $removeResult = wp_remove_object_terms($objectId, $sourceTermId, $taxonomy);
        if (is_wp_error($removeResult)) {
            return ['ok' => false, 'message' => $removeResult->get_error_message()];
        }
        if ($removeResult === false) {
            return ['ok' => false, 'message' => 'Failed to remove the source partner relationship.'];
        }

        $moved++;
    }

    return ['ok' => true, 'moved' => $moved];
}

function mpu_update_primary_terms(int $sourceTermId, int $targetTermId, string $taxonomy): array
{
    global $wpdb;

    $metaKey = '_yoast_wpseo_primary_' . $taxonomy;
    $postIds = $wpdb->get_col($wpdb->prepare(
        "SELECT post_id
           FROM {$wpdb->postmeta}
          WHERE meta_key = %s
            AND meta_value = %s",
        $metaKey,
        (string) $sourceTermId
    ));

    $updated = 0;
    foreach ($postIds as $postId) {
        update_post_meta((int) $postId, $metaKey, (string) $targetTermId);
        $updated++;
    }

    return ['ok' => true, 'updated' => $updated];
}

function mpu_copy_term_meta_if_missing(int $sourceTermId, int $targetTermId, array $action): array
{
    $copyMap = [
        'copy_logo' => 'logo',
        'copy_partner_homepage_url' => 'partner_homepage_url',
    ];
    $copied = [];

    foreach ($copyMap as $flag => $metaKey) {
        if (!mpu_bool($action[$flag] ?? false)) {
            continue;
        }

        $targetValue = get_term_meta($targetTermId, $metaKey, true);
        if ($targetValue !== '' && $targetValue !== null) {
            continue;
        }

        $sourceValue = get_term_meta($sourceTermId, $metaKey, true);
        if ($sourceValue === '' || $sourceValue === null) {
            continue;
        }

        update_term_meta($targetTermId, $metaKey, $sourceValue);
        $copied[] = $metaKey;
    }

    return ['ok' => true, 'copied' => $copied];
}

function mpu_refresh_counts(array $termIds, string $taxonomy): void
{
    global $wpdb;

    $ttids = [];
    foreach ($termIds as $termId) {
        $ttid = (int) $wpdb->get_var($wpdb->prepare(
            "SELECT term_taxonomy_id
               FROM {$wpdb->term_taxonomy}
              WHERE term_id = %d
                AND taxonomy = %s",
            (int) $termId,
            $taxonomy
        ));
        if ($ttid > 0) {
            $ttids[] = $ttid;
        }
    }

    if ($ttids) {
        wp_update_term_count_now(array_values(array_unique($ttids)), $taxonomy);
    }
}

function mpu_apply_action(array $action, bool $dryRun, bool $allowChildren): array
{
    $taxonomy = 'partner';
    $sourceTermId = (int) ($action['source_term_id'] ?? 0);
    $targetTermId = (int) ($action['target_term_id'] ?? 0);
    $actionType = (string) ($action['action_type'] ?? '');

    $payload = [
        'ok' => true,
        'message' => 'No-op.',
        'moved_objects' => 0,
        'updated_primary_terms' => 0,
        'copied_meta' => '',
        'deleted_source' => '0',
    ];

    if (!in_array($actionType, ['merge_partner', 'reslug_partner'], true)) {
        return ['ok' => false, 'message' => "Unsupported action type: {$actionType}"] + $payload;
    }

    if ($actionType === 'reslug_partner') {
        $termId = $targetTermId > 0 ? $targetTermId : $sourceTermId;
        $newSlug = trim((string) ($action['new_slug'] ?? ''));
        if ($termId <= 0 || $newSlug === '') {
            return ['ok' => false, 'message' => 'Invalid target term or new slug for reslug action.'] + $payload;
        }

        $validation = mpu_validate_term_identity($termId, $taxonomy, $action, 'target');
        if (!($validation['ok'] ?? false)) {
            return ['ok' => false, 'message' => $validation['message'] ?? 'Unable to validate target term.'] + $payload;
        }

        $row = $validation['row'] ?? [];
        $currentSlug = trim((string) ($row['slug'] ?? ''));
        $expectedSlug = trim((string) ($action['target_slug'] ?? $action['source_slug'] ?? ''));
        if ($expectedSlug !== '' && $currentSlug !== $expectedSlug) {
            return [
                'ok' => false,
                'message' => sprintf(
                    'Target term %d currently has slug %s, not expected %s.',
                    $termId,
                    $currentSlug ?: '(empty)',
                    $expectedSlug
                ),
            ] + $payload;
        }

        if ($currentSlug === $newSlug) {
            $payload['message'] = sprintf('Slug already normalized for partner %d.', $termId);
            return $payload;
        }

        if ($dryRun) {
            $payload['message'] = sprintf(
                'Dry-run: would update partner %d slug from %s to %s.',
                $termId,
                $currentSlug,
                $newSlug
            );
            return $payload;
        }

        $targetLanguage = trim((string) ($action['target_lang'] ?? ''));
        $updated = mpu_run_in_language($targetLanguage ?: null, static function () use ($termId, $taxonomy, $newSlug) {
            return wp_update_term($termId, $taxonomy, ['slug' => $newSlug]);
        });

        if (is_wp_error($updated)) {
            return ['ok' => false, 'message' => $updated->get_error_message()] + $payload;
        }

        clean_term_cache([$termId], $taxonomy);
        $payload['message'] = sprintf('Updated partner %d slug from %s to %s.', $termId, $currentSlug, $newSlug);
        return $payload;
    }

    if ($sourceTermId <= 0 || $targetTermId <= 0 || $sourceTermId === $targetTermId) {
        return ['ok' => false, 'message' => 'Invalid source or target term.'] + $payload;
    }

    $sourceValidation = mpu_validate_term_identity($sourceTermId, $taxonomy, $action, 'source');
    if (!($sourceValidation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $sourceValidation['message'] ?? 'Unable to validate source term.'] + $payload;
    }

    $targetValidation = mpu_validate_term_identity($targetTermId, $taxonomy, $action, 'target');
    if (!($targetValidation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $targetValidation['message'] ?? 'Unable to validate target term.'] + $payload;
    }

    if (!$allowChildren && mpu_child_count($sourceTermId, $taxonomy) > 0) {
        return ['ok' => false, 'message' => 'Source partner has child terms; refusing to merge without allow-children=1.'] + $payload;
    }

    $liveObjectIds = mpu_objects_for_term($sourceTermId, $taxonomy);
    $livePrimaryRefs = mpu_pipe_ids((string) ($action['source_primary_object_ids'] ?? ''));

    if ($dryRun) {
        $payload['message'] = sprintf(
            'Dry-run: would move %d objects, update %d primary partner refs, copy requested meta, and delete source term.',
            count($liveObjectIds),
            count($livePrimaryRefs)
        );
        $payload['moved_objects'] = count($liveObjectIds);
        $payload['updated_primary_terms'] = count($livePrimaryRefs);
        $payload['copied_meta'] = trim(implode('|', array_filter([
            mpu_bool($action['copy_logo'] ?? false) ? 'logo' : '',
            mpu_bool($action['copy_partner_homepage_url'] ?? false) ? 'partner_homepage_url' : '',
        ])));
        $payload['deleted_source'] = mpu_bool($action['delete_source'] ?? true) ? '1' : '0';
        return $payload;
    }

    $moveResult = mpu_move_relationships($sourceTermId, $targetTermId, $taxonomy);
    if (!($moveResult['ok'] ?? false)) {
        return ['ok' => false, 'message' => $moveResult['message'] ?? 'Unable to move relationships.'] + $payload;
    }

    $primaryResult = mpu_update_primary_terms($sourceTermId, $targetTermId, $taxonomy);
    $metaResult = mpu_copy_term_meta_if_missing($sourceTermId, $targetTermId, $action);

    $deleted = '0';
    if (mpu_bool($action['delete_source'] ?? true)) {
        $sourceLanguage = trim((string) ($action['source_lang'] ?? ''));
        $deleteResult = mpu_run_in_language($sourceLanguage ?: null, static function () use ($sourceTermId, $taxonomy) {
            return wp_delete_term($sourceTermId, $taxonomy);
        });
        if (is_wp_error($deleteResult)) {
            return ['ok' => false, 'message' => $deleteResult->get_error_message()] + $payload;
        }
        if ($deleteResult === false) {
            return ['ok' => false, 'message' => 'Failed to delete source partner term.'] + $payload;
        }
        $deleted = '1';
    }

    mpu_refresh_counts([$targetTermId], $taxonomy);
    clean_term_cache([$targetTermId], $taxonomy);

    $payload['message'] = sprintf(
        'Moved %d objects from partner %d to %d; updated %d Yoast primary refs.',
        (int) ($moveResult['moved'] ?? 0),
        $sourceTermId,
        $targetTermId,
        (int) ($primaryResult['updated'] ?? 0)
    );
    $payload['moved_objects'] = (int) ($moveResult['moved'] ?? 0);
    $payload['updated_primary_terms'] = (int) ($primaryResult['updated'] ?? 0);
    $payload['copied_meta'] = implode('|', $metaResult['copied'] ?? []);
    $payload['deleted_source'] = $deleted;

    return $payload;
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

if (!taxonomy_exists('partner')) {
    fwrite(STDERR, "Taxonomy not registered: partner\n");
    exit(1);
}

$args = mpu_parse_assoc_args();
$inputPath = $args['input'] ?? '';
$logPath = $args['log'] ?? (getcwd() . '/media_partners_unification/output/partner_unification_apply_log.csv');
$batchFilter = array_values(array_filter(array_map('trim', explode(',', $args['batch'] ?? 'merge_partner,reslug_partner'))));
$dryRun = mpu_bool($args['dry-run'] ?? true);
$allowNeedsReview = mpu_bool($args['allow-needs-review'] ?? false);
$allowChildren = mpu_bool($args['allow-children'] ?? false);
$allowedStatuses = $allowNeedsReview ? ['auto_approved', 'approved', 'needs_review'] : ['auto_approved', 'approved'];

if (!$inputPath) {
    fwrite(STDERR, "Missing input argument. Pass input=/path/to/partner_unification_actions.csv.\n");
    exit(1);
}

$actions = mpu_load_actions($inputPath);
$actions = array_values(array_filter($actions, static function (array $action) use ($allowedStatuses, $batchFilter): bool {
    if (!in_array($action['review_status'] ?? '', $allowedStatuses, true)) {
        return false;
    }
    if ($batchFilter && !in_array($action['batch'] ?? '', $batchFilter, true)) {
        return false;
    }
    return true;
}));

$batchOrder = ['merge_partner' => 10, 'reslug_partner' => 20];
usort($actions, static function (array $left, array $right) use ($batchOrder): int {
    $leftOrder = $batchOrder[$left['batch'] ?? ''] ?? 999;
    $rightOrder = $batchOrder[$right['batch'] ?? ''] ?? 999;
    if ($leftOrder !== $rightOrder) {
        return $leftOrder <=> $rightOrder;
    }
    return strcmp($left['action_id'] ?? '', $right['action_id'] ?? '');
});

$logHandle = mpu_prepare_log($logPath);
$success = 0;
$failures = 0;

foreach ($actions as $action) {
    $result = mpu_apply_action($action, $dryRun, $allowChildren);
    if (!($result['ok'] ?? false)) {
        $failures++;
    } else {
        $success++;
    }

    mpu_log_action($logHandle, [
        'dry_run' => $dryRun,
        'status' => ($result['ok'] ?? false) ? 'ok' : 'error',
        'action_id' => $action['action_id'] ?? '',
        'batch' => $action['batch'] ?? '',
        'action_type' => $action['action_type'] ?? '',
        'review_status' => $action['review_status'] ?? '',
        'source_term_id' => $action['source_term_id'] ?? '',
        'target_term_id' => $action['target_term_id'] ?? '',
        'moved_objects' => $result['moved_objects'] ?? 0,
        'updated_primary_terms' => $result['updated_primary_terms'] ?? 0,
        'copied_meta' => $result['copied_meta'] ?? '',
        'deleted_source' => $result['deleted_source'] ?? '0',
        'message' => $result['message'] ?? '',
    ]);
}

fclose($logHandle);

mpu_log(sprintf(
    'Partner unification complete. success=%d failures=%d dry_run=%s log=%s',
    $success,
    $failures,
    $dryRun ? '1' : '0',
    $logPath
));

if ($failures > 0) {
    exit(1);
}
