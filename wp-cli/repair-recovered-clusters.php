<?php

function repair_clusters_parse_assoc_args(): array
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

function repair_clusters_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function repair_clusters_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function repair_clusters_load_rows(string $inputPath): array
{
    $handle = fopen($inputPath, 'rb');
    if ($handle === false) {
        throw new RuntimeException("Unable to open CSV file: {$inputPath}");
    }

    $header = fgetcsv($handle);
    if (!is_array($header)) {
        fclose($handle);
        throw new RuntimeException("The CSV file is empty: {$inputPath}");
    }

    $rows = [];
    while (($row = fgetcsv($handle)) !== false) {
        $record = [];
        foreach ($header as $index => $column) {
            $record[$column] = $row[$index] ?? '';
        }
        $rows[] = $record;
    }

    fclose($handle);
    return $rows;
}

function repair_clusters_extract_object_ids(string $rawValue): array
{
    $values = array_filter(array_map('trim', explode('|', $rawValue)));
    $values = array_values(array_unique(array_filter(array_map('intval', $values))));
    sort($values);
    return $values;
}

function repair_clusters_post_language(int $postId, string $postType): ?string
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

    $language = (string) $details->language_code;
    return $language === 'pt-pt' ? 'pt' : $language;
}

function repair_clusters_term_id_from_taxonomy_id(int $termTaxonomyId): int
{
    global $wpdb;

    $value = $wpdb->get_var($wpdb->prepare(
        "SELECT term_id FROM {$wpdb->term_taxonomy} WHERE term_taxonomy_id = %d",
        $termTaxonomyId
    ));

    return (int) $value;
}

function repair_clusters_current_translation_map(int|string $trid): array
{
    if (!$trid || !has_filter('wpml_get_element_translations')) {
        return [];
    }

    $translations = apply_filters('wpml_get_element_translations', null, $trid, apply_filters('wpml_element_type', 'post_tag'));
    if (!is_array($translations)) {
        return [];
    }

    $map = [];
    foreach ($translations as $language => $translation) {
        if (!is_object($translation) || empty($translation->element_id)) {
            continue;
        }
        $termTaxonomyId = (int) $translation->element_id;
        $map[(string) $language] = [
            'ttid' => $termTaxonomyId,
            'term_id' => repair_clusters_term_id_from_taxonomy_id($termTaxonomyId),
        ];
    }

    return $map;
}

function repair_clusters_relationship_exists(int $objectId, int $termTaxonomyId): bool
{
    global $wpdb;

    $value = $wpdb->get_var($wpdb->prepare(
        "SELECT 1 FROM {$wpdb->term_relationships} WHERE object_id = %d AND term_taxonomy_id = %d LIMIT 1",
        $objectId,
        $termTaxonomyId
    ));

    return (bool) $value;
}

function repair_clusters_add_relationship(int $objectId, int $termTaxonomyId): bool
{
    global $wpdb;

    $sql = $wpdb->prepare(
        "INSERT IGNORE INTO {$wpdb->term_relationships} (object_id, term_taxonomy_id, term_order) VALUES (%d, %d, 0)",
        $objectId,
        $termTaxonomyId
    );

    return $wpdb->query($sql) !== false;
}

function repair_clusters_remove_relationship(int $objectId, int $termTaxonomyId): bool
{
    global $wpdb;

    $sql = $wpdb->prepare(
        "DELETE FROM {$wpdb->term_relationships} WHERE object_id = %d AND term_taxonomy_id = %d",
        $objectId,
        $termTaxonomyId
    );

    return $wpdb->query($sql) !== false;
}

function repair_clusters_refresh_counts(array $termTaxonomyIds): void
{
    $termTaxonomyIds = array_values(array_unique(array_filter(array_map('intval', $termTaxonomyIds))));
    if ($termTaxonomyIds) {
        wp_update_term_count_now($termTaxonomyIds, 'post_tag');
    }
}

function repair_clusters_prepare_log(string $path)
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
            'trid',
            'managed_posts',
            'extra_posts',
            'added',
            'removed',
            'skipped_missing_target',
            'skipped_missing_post',
            'message',
        ]);
    }

    return $handle;
}

function repair_clusters_log_row($handle, array $payload): void
{
    fputcsv($handle, [
        gmdate('c'),
        $payload['dry_run'] ? '1' : '0',
        $payload['status'],
        $payload['trid'],
        $payload['managed_posts'],
        $payload['extra_posts'],
        $payload['added'],
        $payload['removed'],
        $payload['skipped_missing_target'],
        $payload['skipped_missing_post'],
        $payload['message'],
    ]);
}

function repair_clusters_build_plan(array $baselineRows, array $recoveryRows): array
{
    $baselineByTrid = [];
    foreach ($baselineRows as $row) {
        $baselineByTrid[$row['trid']][] = $row;
    }

    $recoveryByTrid = [];
    foreach ($recoveryRows as $row) {
        $recoveryByTrid[$row['trid']][] = $row;
    }

    $plans = [];
    foreach ($recoveryByTrid as $trid => $rows) {
        if ($trid === '') {
            continue;
        }

        $baselineRowsForTrid = $baselineByTrid[$trid] ?? [];
        if (!$baselineRowsForTrid) {
            continue;
        }

        $desiredByLanguage = [];
        $baselineClusterIds = [];
        $baselineLanguageMap = [];
        foreach ($baselineRowsForTrid as $row) {
            $language = $row['language_code'] ?? '';
            if ($language === '') {
                continue;
            }
            $ids = repair_clusters_extract_object_ids($row['object_ids'] ?? '');
            $baselineLanguageMap[$language] = $ids;
            if (!$ids) {
                continue;
            }
            $desiredByLanguage[$language] = array_values(array_unique(array_merge($desiredByLanguage[$language] ?? [], $ids)));
            $baselineClusterIds = array_values(array_unique(array_merge($baselineClusterIds, $ids)));
        }

        $recoveryClusterIds = [];
        $recoveryLanguageMap = [];
        foreach ($rows as $row) {
            $language = $row['language_code'] ?? '';
            if ($language !== '') {
                $recoveryLanguageMap[$language] = repair_clusters_extract_object_ids($row['object_ids'] ?? '');
            }
            $recoveryClusterIds = array_values(array_unique(array_merge(
                $recoveryClusterIds,
                repair_clusters_extract_object_ids($row['object_ids'] ?? '')
            )));
        }

        if (!$desiredByLanguage && !$recoveryClusterIds) {
            continue;
        }

        $extraIds = array_values(array_diff($recoveryClusterIds, $baselineClusterIds));
        sort($extraIds);

        $languages = array_values(array_unique(array_merge(
            array_keys($baselineLanguageMap),
            array_keys($recoveryLanguageMap)
        )));
        sort($languages);

        $languageDiffDetected = false;
        foreach ($languages as $language) {
            $baselineIds = $baselineLanguageMap[$language] ?? [];
            $recoveryIds = $recoveryLanguageMap[$language] ?? [];
            sort($baselineIds);
            sort($recoveryIds);
            if ($baselineIds !== $recoveryIds) {
                $languageDiffDetected = true;
                break;
            }
        }

        $managedCount = count(array_unique(array_merge($baselineClusterIds, $extraIds)));
        if ($managedCount === 0 || (!$languageDiffDetected && !$extraIds)) {
            continue;
        }

        $plans[] = [
            'trid' => $trid,
            'desired_by_language' => $desiredByLanguage,
            'extra_ids' => $extraIds,
            'managed_count' => $managedCount,
        ];
    }

    usort($plans, static function (array $left, array $right): int {
        if ($left['managed_count'] === $right['managed_count']) {
            return strcmp((string) $left['trid'], (string) $right['trid']);
        }
        return $right['managed_count'] <=> $left['managed_count'];
    });

    return $plans;
}

function repair_clusters_execute_plan(array $plan, bool $dryRun): array
{
    $trid = $plan['trid'];
    $currentMap = repair_clusters_current_translation_map($trid);
    if (!$currentMap) {
        return [
            'ok' => false,
            'trid' => $trid,
            'managed_posts' => $plan['managed_count'],
            'extra_posts' => count($plan['extra_ids']),
            'added' => 0,
            'removed' => 0,
            'skipped_missing_target' => 0,
            'skipped_missing_post' => 0,
            'message' => 'No current translations were found for this trid.',
        ];
    }

    $allTtids = array_values(array_map(static fn(array $row): int => (int) $row['ttid'], $currentMap));
    $desiredAssignments = [];
    foreach ($plan['desired_by_language'] as $language => $postIds) {
        $targetLanguage = $language === 'pt-pt' ? 'pt' : $language;
        if (!isset($currentMap[$targetLanguage])) {
            foreach ($postIds as $postId) {
                $desiredAssignments[$postId] = ['language' => $targetLanguage, 'target_missing' => true];
            }
            continue;
        }

        foreach ($postIds as $postId) {
            $desiredAssignments[$postId] = ['language' => $targetLanguage, 'target_missing' => false];
        }
    }

    foreach ($plan['extra_ids'] as $postId) {
        $post = get_post((int) $postId);
        if (!$post) {
            $desiredAssignments[$postId] = ['language' => '', 'target_missing' => true, 'missing_post' => true];
            continue;
        }

        $postLanguage = repair_clusters_post_language((int) $postId, (string) $post->post_type);
        if (!$postLanguage || !isset($currentMap[$postLanguage])) {
            $desiredAssignments[$postId] = ['language' => $postLanguage ?: '', 'target_missing' => true];
            continue;
        }

        $desiredAssignments[$postId] = ['language' => $postLanguage, 'target_missing' => false];
    }

    $added = 0;
    $removed = 0;
    $skippedMissingTarget = 0;
    $skippedMissingPost = 0;
    $touchedTtids = [];
    $touchedPostTypes = [];

    foreach ($desiredAssignments as $postId => $assignment) {
        $postId = (int) $postId;
        if ($postId <= 0) {
            continue;
        }

        if (!empty($assignment['missing_post'])) {
            $skippedMissingPost++;
            continue;
        }

        $post = get_post($postId);
        if (!$post) {
            $skippedMissingPost++;
            continue;
        }
        $touchedPostTypes[(string) $post->post_type][] = $postId;

        if (!empty($assignment['target_missing'])) {
            $skippedMissingTarget++;
            continue;
        }

        $targetLanguage = $assignment['language'];
        $targetTtid = (int) ($currentMap[$targetLanguage]['ttid'] ?? 0);
        if ($targetTtid <= 0) {
            $skippedMissingTarget++;
            continue;
        }

        $touchedTtids[] = $targetTtid;
        if (!repair_clusters_relationship_exists($postId, $targetTtid)) {
            if (!$dryRun && !repair_clusters_add_relationship($postId, $targetTtid)) {
                return [
                    'ok' => false,
                    'trid' => $trid,
                    'managed_posts' => $plan['managed_count'],
                    'extra_posts' => count($plan['extra_ids']),
                    'added' => $added,
                    'removed' => $removed,
                    'skipped_missing_target' => $skippedMissingTarget,
                    'skipped_missing_post' => $skippedMissingPost,
                    'message' => sprintf('Failed to add relationship for post %d and term_taxonomy_id %d.', $postId, $targetTtid),
                ];
            }
            $added++;
        }

        foreach ($allTtids as $siblingTtid) {
            if ($siblingTtid === $targetTtid) {
                continue;
            }
            $touchedTtids[] = $siblingTtid;
            if (!repair_clusters_relationship_exists($postId, $siblingTtid)) {
                continue;
            }
            if (!$dryRun && !repair_clusters_remove_relationship($postId, $siblingTtid)) {
                return [
                    'ok' => false,
                    'trid' => $trid,
                    'managed_posts' => $plan['managed_count'],
                    'extra_posts' => count($plan['extra_ids']),
                    'added' => $added,
                    'removed' => $removed,
                    'skipped_missing_target' => $skippedMissingTarget,
                    'skipped_missing_post' => $skippedMissingPost,
                    'message' => sprintf('Failed to remove sibling relationship for post %d and term_taxonomy_id %d.', $postId, $siblingTtid),
                ];
            }
            $removed++;
        }
    }

    if (!$dryRun) {
        repair_clusters_refresh_counts($touchedTtids);
        foreach ($touchedPostTypes as $postType => $postIds) {
            clean_object_term_cache(array_values(array_unique($postIds)), $postType);
        }
    }

    return [
        'ok' => true,
        'trid' => $trid,
        'managed_posts' => $plan['managed_count'],
        'extra_posts' => count($plan['extra_ids']),
        'added' => $added,
        'removed' => $removed,
        'skipped_missing_target' => $skippedMissingTarget,
        'skipped_missing_post' => $skippedMissingPost,
        'message' => sprintf(
            'Processed trid %s with %d managed posts (%d extra). Added %d relationships and removed %d sibling relationships.',
            $trid,
            $plan['managed_count'],
            count($plan['extra_ids']),
            $added,
            $removed
        ),
    ];
}

if (!function_exists('get_post')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

$args = repair_clusters_parse_assoc_args();
$baselineExportPath = $args['baseline-export'] ?? '';
$recoveryExportPath = $args['recovery-export'] ?? '';
$logPath = $args['log'] ?? (getcwd() . '/output/repair_recovered_clusters_log.csv');
$dryRun = repair_clusters_bool($args['dry-run'] ?? true);
$limit = (int) ($args['limit'] ?? 0);

if ($baselineExportPath === '' || $recoveryExportPath === '') {
    fwrite(STDERR, "Missing required arguments. Pass baseline-export=/path/to/pre_delete_export.csv and recovery-export=/path/to/post_recovery_export.csv.\n");
    exit(1);
}

$baselineRows = repair_clusters_load_rows($baselineExportPath);
$recoveryRows = repair_clusters_load_rows($recoveryExportPath);
$plans = repair_clusters_build_plan($baselineRows, $recoveryRows);
if ($limit > 0) {
    $plans = array_slice($plans, 0, $limit);
}

$logHandle = repair_clusters_prepare_log($logPath);
$success = 0;
$failures = 0;

foreach ($plans as $plan) {
    $result = repair_clusters_execute_plan($plan, $dryRun);
    if ($result['ok'] ?? false) {
        $success++;
    } else {
        $failures++;
    }

    repair_clusters_log_row($logHandle, [
        'dry_run' => $dryRun,
        'status' => ($result['ok'] ?? false) ? 'ok' : 'error',
        'trid' => $result['trid'] ?? $plan['trid'],
        'managed_posts' => $result['managed_posts'] ?? $plan['managed_count'],
        'extra_posts' => $result['extra_posts'] ?? count($plan['extra_ids']),
        'added' => $result['added'] ?? 0,
        'removed' => $result['removed'] ?? 0,
        'skipped_missing_target' => $result['skipped_missing_target'] ?? 0,
        'skipped_missing_post' => $result['skipped_missing_post'] ?? 0,
        'message' => $result['message'] ?? '',
    ]);
}

fclose($logHandle);

repair_clusters_log(sprintf(
    'Processed %d cluster repairs from %s + %s (%d ok, %d errors, dry-run=%s).',
    count($plans),
    $baselineExportPath,
    $recoveryExportPath,
    $success,
    $failures,
    $dryRun ? 'true' : 'false'
));

if ($failures > 0) {
    exit(1);
}
