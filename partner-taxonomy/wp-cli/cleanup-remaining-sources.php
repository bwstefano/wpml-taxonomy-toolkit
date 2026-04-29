<?php

function mpu_cleanup_parse_assoc_args(): array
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

function mpu_cleanup_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function mpu_cleanup_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function mpu_cleanup_load_actions(string $inputPath): array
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

function mpu_cleanup_prepare_log(string $path)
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
            'source_term_id',
            'target_term_id',
            'source_name',
            'source_slug',
            'remaining_objects_before',
            'moved_objects',
            'primary_refs_updated',
            'remaining_objects_after',
            'deleted_source',
            'message',
        ]);
    }

    return $handle;
}

function mpu_cleanup_objects_for_term(int $termId, string $taxonomy): array
{
    $objects = get_objects_in_term($termId, $taxonomy);
    if (is_wp_error($objects)) {
        return [];
    }

    return array_values(array_unique(array_map('intval', $objects)));
}

function mpu_cleanup_update_primary_terms(int $sourceTermId, int $targetTermId, string $taxonomy): int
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

    return $updated;
}

function mpu_cleanup_child_count(int $termId, string $taxonomy): int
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

function mpu_cleanup_refresh_counts(array $termIds, string $taxonomy): void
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

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

if (!taxonomy_exists('partner')) {
    fwrite(STDERR, "Taxonomy not registered: partner\n");
    exit(1);
}

$args = mpu_cleanup_parse_assoc_args();
$inputPath = $args['input'] ?? '';
$logPath = $args['log'] ?? (getcwd() . '/media_partners_unification/output/partner_remaining_sources_cleanup_log.csv');
$dryRun = mpu_cleanup_bool($args['dry-run'] ?? true);
$onlyRaw = trim((string) ($args['only'] ?? ''));
$only = array_filter(array_map('intval', array_map('trim', explode(',', $onlyRaw))));
$onlySet = array_fill_keys($only, true);
$taxonomy = 'partner';

if (!$inputPath) {
    fwrite(STDERR, "Missing input argument. Pass input=/path/to/partner_unification_actions_approved.csv.\n");
    exit(1);
}

$actions = array_values(array_filter(mpu_cleanup_load_actions($inputPath), static function (array $action) use ($onlySet): bool {
    if (($action['action_type'] ?? '') !== 'merge_partner') {
        return false;
    }
    if (($action['review_status'] ?? '') !== 'approved') {
        return false;
    }
    $sourceTermId = (int) ($action['source_term_id'] ?? 0);
    if ($sourceTermId <= 0) {
        return false;
    }
    if ($onlySet && !isset($onlySet[$sourceTermId])) {
        return false;
    }
    return true;
}));

$logHandle = mpu_cleanup_prepare_log($logPath);
$success = 0;
$failures = 0;
$skippedMissing = 0;

foreach ($actions as $action) {
    $sourceTermId = (int) ($action['source_term_id'] ?? 0);
    $targetTermId = (int) ($action['target_term_id'] ?? 0);
    $source = get_term($sourceTermId, $taxonomy);
    if (!$source || is_wp_error($source)) {
        $skippedMissing++;
        continue;
    }

    $target = get_term($targetTermId, $taxonomy);
    $objectsBefore = mpu_cleanup_objects_for_term($sourceTermId, $taxonomy);
    $payload = [
        'timestamp' => gmdate('c'),
        'dry_run' => $dryRun ? '1' : '0',
        'status' => 'ok',
        'source_term_id' => (string) $sourceTermId,
        'target_term_id' => (string) $targetTermId,
        'source_name' => (string) $source->name,
        'source_slug' => (string) $source->slug,
        'remaining_objects_before' => (string) count($objectsBefore),
        'moved_objects' => '0',
        'primary_refs_updated' => '0',
        'remaining_objects_after' => (string) count($objectsBefore),
        'deleted_source' => '0',
        'message' => '',
    ];

    if (!$target || is_wp_error($target)) {
        $payload['status'] = 'error';
        $payload['message'] = sprintf('Target term %d no longer exists.', $targetTermId);
        $failures++;
    } elseif (mpu_cleanup_child_count($sourceTermId, $taxonomy) > 0) {
        $payload['status'] = 'error';
        $payload['message'] = 'Source has child terms; refusing cleanup.';
        $failures++;
    } elseif ($dryRun) {
        $payload['moved_objects'] = (string) count($objectsBefore);
        $payload['message'] = sprintf(
            'Dry-run: would move %d remaining objects to %d, update primary refs, and delete source if empty.',
            count($objectsBefore),
            $targetTermId
        );
        $success++;
    } else {
        $moved = 0;
        foreach ($objectsBefore as $objectId) {
            $addResult = wp_add_object_terms($objectId, $targetTermId, $taxonomy, true);
            if (is_wp_error($addResult)) {
                $payload['status'] = 'error';
                $payload['message'] = $addResult->get_error_message();
                break;
            }

            $removeResult = wp_remove_object_terms($objectId, $sourceTermId, $taxonomy);
            if (is_wp_error($removeResult)) {
                $payload['status'] = 'error';
                $payload['message'] = $removeResult->get_error_message();
                break;
            }
            if ($removeResult === false) {
                $payload['status'] = 'error';
                $payload['message'] = 'Failed to remove source relationship.';
                break;
            }
            $moved++;
        }

        if ($payload['status'] === 'ok') {
            $primaryUpdated = mpu_cleanup_update_primary_terms($sourceTermId, $targetTermId, $taxonomy);
            mpu_cleanup_refresh_counts([$sourceTermId, $targetTermId], $taxonomy);
            clean_term_cache([$sourceTermId, $targetTermId], $taxonomy);
            $objectsAfter = mpu_cleanup_objects_for_term($sourceTermId, $taxonomy);
            $payload['moved_objects'] = (string) $moved;
            $payload['primary_refs_updated'] = (string) $primaryUpdated;
            $payload['remaining_objects_after'] = (string) count($objectsAfter);

            if (!$objectsAfter) {
                $deleteResult = wp_delete_term($sourceTermId, $taxonomy);
                if (is_wp_error($deleteResult)) {
                    $payload['status'] = 'error';
                    $payload['message'] = $deleteResult->get_error_message();
                } elseif ($deleteResult === false) {
                    $payload['status'] = 'error';
                    $payload['message'] = 'wp_delete_term returned false.';
                } else {
                    $payload['deleted_source'] = '1';
                    $payload['message'] = sprintf('Moved %d objects and deleted source.', $moved);
                }
            } else {
                $payload['message'] = sprintf('Moved %d objects but %d source relationships remain.', $moved, count($objectsAfter));
            }
        }

        if ($payload['status'] === 'ok') {
            $success++;
        } else {
            $failures++;
        }
    }

    fputcsv($logHandle, [
        $payload['timestamp'],
        $payload['dry_run'],
        $payload['status'],
        $payload['source_term_id'],
        $payload['target_term_id'],
        $payload['source_name'],
        $payload['source_slug'],
        $payload['remaining_objects_before'],
        $payload['moved_objects'],
        $payload['primary_refs_updated'],
        $payload['remaining_objects_after'],
        $payload['deleted_source'],
        $payload['message'],
    ]);
}

fclose($logHandle);

mpu_cleanup_log(sprintf(
    'Remaining source cleanup complete. success=%d failures=%d skipped_missing=%d dry_run=%s log=%s',
    $success,
    $failures,
    $skippedMissing,
    $dryRun ? '1' : '0',
    $logPath
));

if ($failures > 0) {
    exit(1);
}
