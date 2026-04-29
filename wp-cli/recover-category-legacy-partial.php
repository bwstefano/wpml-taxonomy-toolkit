<?php

function category_recovery_parse_assoc_args(): array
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

function category_recovery_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function category_recovery_taxonomy(): string
{
    return 'category';
}

function category_recovery_taxonomy_element_type(): string
{
    $elementType = has_filter('wpml_element_type')
        ? apply_filters('wpml_element_type', category_recovery_taxonomy())
        : 'tax_category';

    if ($elementType === category_recovery_taxonomy()) {
        return 'tax_category';
    }

    return str_starts_with((string) $elementType, 'tax_')
        ? (string) $elementType
        : 'tax_' . (string) $elementType;
}

function category_recovery_raw_term_row(int $termId): ?array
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
        category_recovery_taxonomy_element_type(),
        $termId,
        category_recovery_taxonomy()
    ), ARRAY_A);

    return is_array($row) ? $row : null;
}

function category_recovery_raw_child_term_ids(int $termId): array
{
    global $wpdb;

    $ids = $wpdb->get_col($wpdb->prepare(
        "SELECT term_id
           FROM {$wpdb->term_taxonomy}
          WHERE taxonomy = %s
            AND parent = %d
          ORDER BY term_id",
        category_recovery_taxonomy(),
        $termId
    ));

    return array_map('intval', is_array($ids) ? $ids : []);
}

function category_recovery_raw_object_ids_for_ttid(int $termTaxonomyId): array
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

function category_recovery_pt_term_id_for_trid(string $trid): int
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT tt.term_id
           FROM {$wpdb->prefix}icl_translations tr
           JOIN {$wpdb->term_taxonomy} tt
             ON tt.term_taxonomy_id = tr.element_id
          WHERE tr.element_type = %s
            AND tr.trid = %d
            AND tr.language_code = 'pt'
            AND tt.taxonomy = %s
          LIMIT 1",
        category_recovery_taxonomy_element_type(),
        (int) $trid,
        category_recovery_taxonomy()
    ));
}

function category_recovery_parse_object_ids(string $value): array
{
    $ids = [];
    foreach (preg_split('/[|,\s]+/', trim($value)) ?: [] as $part) {
        if ($part !== '' && ctype_digit($part)) {
            $ids[] = (int) $part;
        }
    }

    return array_values(array_unique($ids));
}

function category_recovery_validate_source(array $action): array
{
    $sourceTermId = (int) ($action['source_term_id'] ?? 0);
    if ($sourceTermId <= 0) {
        return ['ok' => false, 'message' => 'Missing source_term_id.'];
    }

    $row = category_recovery_raw_term_row($sourceTermId);
    if (!$row) {
        return ['ok' => false, 'message' => sprintf('Category term %d does not exist.', $sourceTermId)];
    }

    $expectedTtid = (int) ($action['source_ttid'] ?? 0);
    $actualTtid = (int) ($row['term_taxonomy_id'] ?? 0);
    if ($expectedTtid > 0 && $actualTtid !== $expectedTtid) {
        return [
            'ok' => false,
            'message' => sprintf('Term %d has term_taxonomy_id %d, not expected %d.', $sourceTermId, $actualTtid, $expectedTtid),
        ];
    }

    $expectedTrid = trim((string) ($action['source_trid'] ?? ''));
    $actualTrid = trim((string) ($row['trid'] ?? ''));
    if ($expectedTrid !== '' && $actualTrid !== $expectedTrid) {
        return [
            'ok' => false,
            'message' => sprintf('Term %d has WPML trid %s, not expected %s.', $sourceTermId, $actualTrid ?: '(empty)', $expectedTrid),
        ];
    }

    return ['ok' => true, 'row' => $row];
}

function category_recovery_validate_target(array $action): array
{
    $targetTermId = (int) ($action['target_term_id'] ?? 0);
    if ($targetTermId <= 0) {
        return ['ok' => false, 'message' => 'Missing target_term_id.'];
    }

    $row = category_recovery_raw_term_row($targetTermId);
    if (!$row) {
        return ['ok' => false, 'message' => sprintf('Category term %d does not exist.', $targetTermId)];
    }

    $expectedTtid = (int) ($action['target_ttid'] ?? 0);
    $actualTtid = (int) ($row['term_taxonomy_id'] ?? 0);
    if ($expectedTtid > 0 && $actualTtid !== $expectedTtid) {
        return [
            'ok' => false,
            'message' => sprintf('Target term %d has term_taxonomy_id %d, not expected %d.', $targetTermId, $actualTtid, $expectedTtid),
        ];
    }

    return ['ok' => true, 'row' => $row];
}

function category_recovery_refresh_counts(array $termTaxonomyIds): void
{
    $ids = array_values(array_unique(array_filter(array_map('intval', $termTaxonomyIds))));
    if ($ids) {
        wp_update_term_count_now($ids, category_recovery_taxonomy());
    }
}

function category_recovery_delete_term_direct(int $termId, array $row): array
{
    global $wpdb;

    $termTaxonomyId = (int) ($row['term_taxonomy_id'] ?? 0);
    if ($termTaxonomyId <= 0) {
        return ['ok' => false, 'message' => sprintf('Unable to resolve term_taxonomy_id for category %d.', $termId)];
    }

    $children = category_recovery_raw_child_term_ids($termId);
    if ($children) {
        return [
            'ok' => false,
            'message' => sprintf('Refusing to delete category %d because it still has raw child categories: %s.', $termId, implode('|', $children)),
        ];
    }

    $wpdb->delete($wpdb->term_relationships, ['term_taxonomy_id' => $termTaxonomyId], ['%d']);
    $wpdb->delete(
        $wpdb->prefix . 'icl_translations',
        [
            'element_id' => $termTaxonomyId,
            'element_type' => category_recovery_taxonomy_element_type(),
        ],
        ['%d', '%s']
    );

    $deletedTaxonomy = $wpdb->delete(
        $wpdb->term_taxonomy,
        [
            'term_taxonomy_id' => $termTaxonomyId,
            'term_id' => $termId,
            'taxonomy' => category_recovery_taxonomy(),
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

    clean_term_cache($termId, category_recovery_taxonomy());
    wp_cache_delete($termTaxonomyId, 'term_taxonomy');

    return ['ok' => true, 'message' => sprintf('Deleted category %d directly.', $termId)];
}

function category_recovery_insert_relationships(array $objectIds, int $termTaxonomyId): int
{
    global $wpdb;

    $inserted = 0;
    foreach ($objectIds as $objectId) {
        $result = $wpdb->query($wpdb->prepare(
            "INSERT IGNORE INTO {$wpdb->term_relationships} (object_id, term_taxonomy_id, term_order)
             VALUES (%d, %d, 0)",
            (int) $objectId,
            $termTaxonomyId
        ));
        if ($result === false) {
            throw new RuntimeException($wpdb->last_error ?: sprintf('Unable to restore relationship for object %d.', $objectId));
        }
        $inserted += (int) $result;
    }

    return $inserted;
}

function category_recovery_recover_as_pt(array $action, bool $dryRun): array
{
    global $wpdb;

    $validated = category_recovery_validate_source($action);
    if (!($validated['ok'] ?? false)) {
        return $validated;
    }

    $source = $validated['row'];
    $sourceTermId = (int) ($source['term_id'] ?? 0);
    $sourceTtid = (int) ($source['term_taxonomy_id'] ?? 0);
    $targetTrid = trim((string) ($action['target_trid'] ?? $action['source_trid'] ?? ''));
    $existingPtTermId = category_recovery_pt_term_id_for_trid($targetTrid);
    if ($existingPtTermId > 0 && $existingPtTermId !== $sourceTermId) {
        return [
            'ok' => false,
            'message' => sprintf('Refusing recovery because trid %s already has pt term %d.', $targetTrid, $existingPtTermId),
        ];
    }

    $parentTermId = (int) ($action['new_parent_term_id'] ?? 0);
    if ($parentTermId > 0 && !category_recovery_raw_term_row($parentTermId)) {
        return ['ok' => false, 'message' => sprintf('Recovery parent term %d does not exist.', $parentTermId)];
    }

    $restoreObjectIds = category_recovery_parse_object_ids((string) ($action['restore_object_ids'] ?? ''));
    $newName = trim((string) ($action['new_name'] ?? ''));
    $newSlug = trim((string) ($action['new_slug'] ?? ''));
    $sourceLanguage = trim((string) ($action['wpml_source_language_code'] ?? ''));

    if ($dryRun) {
        return [
            'ok' => true,
            'message' => sprintf(
                'Dry-run: would recover term %d as pt, restore %d old target relationships, parent=%d.',
                $sourceTermId,
                count($restoreObjectIds),
                $parentTermId
            ),
        ];
    }

    if ($newName !== '' || $newSlug !== '') {
        $termFields = [];
        $formats = [];
        if ($newName !== '') {
            $termFields['name'] = $newName;
            $formats[] = '%s';
        }
        if ($newSlug !== '') {
            $termFields['slug'] = $newSlug;
            $formats[] = '%s';
        }
        $updatedTerm = $wpdb->update($wpdb->terms, $termFields, ['term_id' => $sourceTermId], $formats, ['%d']);
        if ($updatedTerm === false) {
            return ['ok' => false, 'message' => $wpdb->last_error ?: sprintf('Unable to update term %d.', $sourceTermId)];
        }
    }

    $updatedTaxonomy = $wpdb->update(
        $wpdb->term_taxonomy,
        ['parent' => $parentTermId],
        ['term_taxonomy_id' => $sourceTtid, 'term_id' => $sourceTermId, 'taxonomy' => category_recovery_taxonomy()],
        ['%d'],
        ['%d', '%d', '%s']
    );
    if ($updatedTaxonomy === false) {
        return ['ok' => false, 'message' => $wpdb->last_error ?: sprintf('Unable to update parent for term %d.', $sourceTermId)];
    }

    $translationFields = [
        'trid' => (int) $targetTrid,
        'language_code' => 'pt',
        'source_language_code' => $sourceLanguage !== '' ? $sourceLanguage : null,
    ];
    $updatedTranslation = $wpdb->update(
        $wpdb->prefix . 'icl_translations',
        $translationFields,
        [
            'element_id' => $sourceTtid,
            'element_type' => category_recovery_taxonomy_element_type(),
        ],
        ['%d', '%s', '%s'],
        ['%d', '%s']
    );
    if ($updatedTranslation === false) {
        return ['ok' => false, 'message' => $wpdb->last_error ?: sprintf('Unable to update WPML row for term %d.', $sourceTermId)];
    }

    try {
        $inserted = category_recovery_insert_relationships($restoreObjectIds, $sourceTtid);
    } catch (RuntimeException $exception) {
        return ['ok' => false, 'message' => $exception->getMessage()];
    }

    category_recovery_refresh_counts([$sourceTtid]);
    clean_term_cache($sourceTermId, category_recovery_taxonomy());

    return [
        'ok' => true,
        'message' => sprintf('Recovered term %d as pt and inserted %d restored relationships.', $sourceTermId, $inserted),
    ];
}

function category_recovery_merge_existing(array $action, bool $dryRun): array
{
    $sourceValidation = category_recovery_validate_source($action);
    if (!($sourceValidation['ok'] ?? false)) {
        return $sourceValidation;
    }
    $targetValidation = category_recovery_validate_target($action);
    if (!($targetValidation['ok'] ?? false)) {
        return $targetValidation;
    }

    $source = $sourceValidation['row'];
    $target = $targetValidation['row'];
    $sourceTermId = (int) ($source['term_id'] ?? 0);
    $targetTermId = (int) ($target['term_id'] ?? 0);
    $sourceTtid = (int) ($source['term_taxonomy_id'] ?? 0);
    $targetTtid = (int) ($target['term_taxonomy_id'] ?? 0);
    $children = category_recovery_raw_child_term_ids($sourceTermId);
    if ($children) {
        return [
            'ok' => false,
            'message' => sprintf('Refusing to merge category %d because it still has raw child categories: %s.', $sourceTermId, implode('|', $children)),
        ];
    }

    $objectIds = category_recovery_raw_object_ids_for_ttid($sourceTtid);
    if ($dryRun) {
        return [
            'ok' => true,
            'message' => sprintf('Dry-run: would merge %d objects from %d into existing %d.', count($objectIds), $sourceTermId, $targetTermId),
        ];
    }

    try {
        $inserted = category_recovery_insert_relationships($objectIds, $targetTtid);
    } catch (RuntimeException $exception) {
        return ['ok' => false, 'message' => $exception->getMessage()];
    }

    $deleted = category_recovery_delete_term_direct($sourceTermId, $source);
    if (!($deleted['ok'] ?? false)) {
        return $deleted;
    }

    category_recovery_refresh_counts([$targetTtid]);
    clean_term_cache($targetTermId, category_recovery_taxonomy());

    return [
        'ok' => true,
        'message' => sprintf('Merged existing source %d into %d; inserted %d relationships.', $sourceTermId, $targetTermId, $inserted),
    ];
}

function category_recovery_delete_legacy(array $action, bool $dryRun): array
{
    $validated = category_recovery_validate_source($action);
    if (!($validated['ok'] ?? false)) {
        return $validated;
    }

    $source = $validated['row'];
    $sourceTermId = (int) ($source['term_id'] ?? 0);
    $sourceTtid = (int) ($source['term_taxonomy_id'] ?? 0);
    $objectIds = category_recovery_raw_object_ids_for_ttid($sourceTtid);
    if ($objectIds) {
        return [
            'ok' => false,
            'message' => sprintf('Refusing to delete category %d because it still has %d relationships.', $sourceTermId, count($objectIds)),
        ];
    }

    if ($dryRun) {
        return ['ok' => true, 'message' => sprintf('Dry-run: would delete empty legacy category %d.', $sourceTermId)];
    }

    return category_recovery_delete_term_direct($sourceTermId, $source);
}

function category_recovery_open_log(string $path)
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

function category_recovery_log_action($handle, array $payload): void
{
    fputcsv($handle, [
        gmdate('c'),
        $payload['dry_run'] ? '1' : '0',
        $payload['status'],
        $payload['action_id'],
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

function category_recovery_read_csv(string $path): array
{
    $handle = fopen($path, 'rb');
    if ($handle === false) {
        throw new RuntimeException("Unable to open input CSV: {$path}");
    }

    $headers = fgetcsv($handle);
    if (!is_array($headers)) {
        throw new RuntimeException("Input CSV is empty: {$path}");
    }

    $rows = [];
    while (($values = fgetcsv($handle)) !== false) {
        $row = [];
        foreach ($headers as $index => $header) {
            $row[$header] = $values[$index] ?? '';
        }
        $rows[] = $row;
    }
    fclose($handle);

    return $rows;
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

$args = category_recovery_parse_assoc_args();
$inputPath = (string) ($args['input'] ?? '');
$logPath = (string) ($args['log'] ?? '');
$dryRun = category_recovery_bool($args['dry-run'] ?? true);

if ($inputPath === '' || $logPath === '') {
    fwrite(STDERR, "Usage: wp eval-file recover-category-legacy-partial.php input=/path/actions.csv log=/path/log.csv dry-run=1\n");
    exit(1);
}

$actions = category_recovery_read_csv($inputPath);
$logHandle = category_recovery_open_log($logPath);

$ok = 0;
$errors = 0;

foreach ($actions as $action) {
    $sourceTermId = (int) ($action['source_term_id'] ?? 0);
    $targetTermId = (int) ($action['target_term_id'] ?? 0);
    $before = $sourceTermId > 0 ? category_recovery_raw_term_row($sourceTermId) : null;
    $beforeName = is_array($before) ? (string) ($before['name'] ?? '') : '';
    $beforeSlug = is_array($before) ? (string) ($before['slug'] ?? '') : '';
    $actionType = trim((string) ($action['action_type'] ?? ''));

    if ($actionType === 'recover_as_pt') {
        $result = category_recovery_recover_as_pt($action, $dryRun);
    } elseif ($actionType === 'merge_existing') {
        $result = category_recovery_merge_existing($action, $dryRun);
    } elseif ($actionType === 'delete_legacy') {
        $result = category_recovery_delete_legacy($action, $dryRun);
    } else {
        $result = ['ok' => false, 'message' => sprintf('Unsupported recovery action_type: %s.', $actionType)];
    }

    $after = $sourceTermId > 0 ? category_recovery_raw_term_row($sourceTermId) : null;
    if (!is_array($after) && $targetTermId > 0) {
        $after = category_recovery_raw_term_row($targetTermId);
    }

    if ($result['ok'] ?? false) {
        $ok++;
        $status = 'ok';
    } else {
        $errors++;
        $status = 'error';
    }

    category_recovery_log_action($logHandle, [
        'dry_run' => $dryRun,
        'status' => $status,
        'action_id' => $action['action_id'] ?? '',
        'action_type' => $actionType,
        'source_term_id' => $action['source_term_id'] ?? '',
        'target_term_id' => $action['target_term_id'] ?? '',
        'message' => $result['message'] ?? '',
        'before_name' => $beforeName,
        'before_slug' => $beforeSlug,
        'after_name' => is_array($after) ? (string) ($after['name'] ?? '') : '',
        'after_slug' => is_array($after) ? (string) ($after['slug'] ?? '') : '',
    ]);
}

fclose($logHandle);

printf(
    "Processed %d category recovery actions from %s (%d ok, %d errors, dry-run=%s).\n",
    count($actions),
    $inputPath,
    $ok,
    $errors,
    $dryRun ? 'true' : 'false'
);

exit($errors > 0 ? 1 : 0);
