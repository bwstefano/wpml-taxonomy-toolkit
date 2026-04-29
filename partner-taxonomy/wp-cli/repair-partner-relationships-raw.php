<?php
/**
 * Raw relationship repair for translated partner terms.
 *
 * This script intentionally writes term relationships by term_taxonomy_id to
 * avoid WPML term remapping inside wp_add_object_terms().
 *
 * Usage:
 *   wp --url=https://example.org eval-file repair-partner-relationships-raw.php -- \
 *     plan=~/media_partners_unification/output/partner_wpml_translation_plan.csv \
 *     baseline=~/media_partners_unification/output/partners_export_after_cleanup.csv \
 *     dry-run=1 \
 *     log=~/media_partners_unification/output/partner_relationships_raw_dry_run.csv
 */

function mpu_raw_repair_parse_args(): array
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

function mpu_raw_repair_read_csv(string $path): array
{
    $handle = fopen($path, 'rb');
    if ($handle === false) {
        throw new RuntimeException("Unable to open CSV: {$path}");
    }

    $header = fgetcsv($handle);
    if (!is_array($header)) {
        fclose($handle);
        throw new RuntimeException("CSV is empty: {$path}");
    }
    $header[0] = preg_replace('/^\xEF\xBB\xBF/', '', (string) $header[0]);

    $rows = [];
    while (($row = fgetcsv($handle)) !== false) {
        $item = [];
        foreach ($header as $index => $column) {
            $item[(string) $column] = $row[$index] ?? '';
        }
        $rows[] = $item;
    }

    fclose($handle);
    return $rows;
}

function mpu_raw_repair_log_open(string $path)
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
        throw new RuntimeException("Unable to open log: {$path}");
    }

    fputcsv($handle, [
        'timestamp',
        'dry_run',
        'status',
        'source_term_id',
        'post_id',
        'post_language',
        'expected_term_id',
        'expected_ttid',
        'current_ttid',
        'message',
    ]);

    return $handle;
}

function mpu_raw_repair_log($handle, bool $dryRun, string $status, array $context = []): void
{
    if (!$handle) {
        return;
    }

    fputcsv($handle, [
        gmdate('c'),
        $dryRun ? '1' : '0',
        $status,
        (string) ($context['source_term_id'] ?? ''),
        (string) ($context['post_id'] ?? ''),
        (string) ($context['post_language'] ?? ''),
        (string) ($context['expected_term_id'] ?? ''),
        (string) ($context['expected_ttid'] ?? ''),
        (string) ($context['current_ttid'] ?? ''),
        (string) ($context['message'] ?? ''),
    ]);
}

function mpu_raw_repair_wpml_table_exists(): bool
{
    global $wpdb;

    $table = $wpdb->prefix . 'icl_translations';
    return $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $table)) === $table;
}

function mpu_raw_repair_element_type(): string
{
    $elementType = apply_filters('wpml_element_type', 'partner');
    return $elementType === 'partner' ? 'tax_partner' : (string) $elementType;
}

function mpu_raw_repair_term_row(int $termId): ?array
{
    global $wpdb;

    $row = $wpdb->get_row($wpdb->prepare(
        "SELECT t.term_id, t.name, t.slug, tt.term_taxonomy_id, tt.parent, tt.count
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

function mpu_raw_repair_trid_for_ttid(int $ttid): int
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT trid
           FROM {$wpdb->prefix}icl_translations
          WHERE element_id = %d
            AND element_type = %s
          LIMIT 1",
        $ttid,
        mpu_raw_repair_element_type()
    ));
}

function mpu_raw_repair_translation_for_trid(int $trid, string $language): ?array
{
    global $wpdb;

    $ttid = (int) $wpdb->get_var($wpdb->prepare(
        "SELECT element_id
           FROM {$wpdb->prefix}icl_translations
          WHERE trid = %d
            AND element_type = %s
            AND language_code = %s
          LIMIT 1",
        $trid,
        mpu_raw_repair_element_type(),
        $language
    ));

    if ($ttid <= 0) {
        return null;
    }

    $termId = (int) $wpdb->get_var($wpdb->prepare(
        "SELECT term_id
           FROM {$wpdb->term_taxonomy}
          WHERE term_taxonomy_id = %d
            AND taxonomy = %s
          LIMIT 1",
        $ttid,
        'partner'
    ));

    return $termId > 0 ? mpu_raw_repair_term_row($termId) : null;
}

function mpu_raw_repair_post_language(int $postId): string
{
    global $wpdb;

    $postType = get_post_type($postId);
    if (!$postType) {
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

    return in_array($language, ['pt', 'en', 'es'], true) ? (string) $language : 'pt';
}

function mpu_raw_repair_group_plan(array $planRows): array
{
    $groups = [];
    foreach ($planRows as $row) {
        $sourceId = (string) ($row['source_term_id'] ?? '');
        if ($sourceId === '') {
            continue;
        }
        $groups[$sourceId] = true;
    }

    return array_keys($groups);
}

function mpu_raw_repair_translation_map(array $sourceIds): array
{
    $map = [];
    foreach ($sourceIds as $sourceId) {
        $source = mpu_raw_repair_term_row((int) $sourceId);
        if (!$source) {
            continue;
        }

        $trid = mpu_raw_repair_trid_for_ttid((int) $source['term_taxonomy_id']);
        if ($trid <= 0) {
            continue;
        }

        foreach (['pt', 'en', 'es'] as $language) {
            $row = $language === 'pt' ? $source : mpu_raw_repair_translation_for_trid($trid, $language);
            if (!$row) {
                continue;
            }
            $map[(string) $sourceId][$language] = [
                'term_id' => (int) $row['term_id'],
                'ttid' => (int) $row['term_taxonomy_id'],
            ];
        }
    }

    return $map;
}

function mpu_raw_repair_load_baseline(string $path): array
{
    $rows = mpu_raw_repair_read_csv($path);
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

function mpu_raw_repair_current_posts_for_ttid_group(array $ttids): array
{
    global $wpdb;

    $ttids = array_values(array_unique(array_filter(array_map('intval', $ttids))));
    if (!$ttids) {
        return [];
    }

    $placeholders = implode(',', array_fill(0, count($ttids), '%d'));
    return array_map('intval', $wpdb->get_col($wpdb->prepare(
        "SELECT DISTINCT object_id
           FROM {$wpdb->term_relationships}
          WHERE term_taxonomy_id IN ({$placeholders})",
        $ttids
    )));
}

function mpu_raw_repair_post_has_ttid(int $postId, int $ttid): bool
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(*)
           FROM {$wpdb->term_relationships}
          WHERE object_id = %d
            AND term_taxonomy_id = %d",
        $postId,
        $ttid
    )) > 0;
}

function mpu_raw_repair_add_ttid(int $postId, int $ttid): void
{
    global $wpdb;

    if (mpu_raw_repair_post_has_ttid($postId, $ttid)) {
        return;
    }

    $wpdb->insert($wpdb->term_relationships, [
        'object_id' => $postId,
        'term_taxonomy_id' => $ttid,
        'term_order' => 0,
    ], ['%d', '%d', '%d']);
}

function mpu_raw_repair_remove_ttid(int $postId, int $ttid): void
{
    global $wpdb;

    $wpdb->delete($wpdb->term_relationships, [
        'object_id' => $postId,
        'term_taxonomy_id' => $ttid,
    ], ['%d', '%d']);
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

if (!taxonomy_exists('partner')) {
    fwrite(STDERR, "Taxonomy not registered: partner\n");
    exit(1);
}

if (!mpu_raw_repair_wpml_table_exists()) {
    fwrite(STDERR, "WPML translations table not found.\n");
    exit(1);
}

$args = mpu_raw_repair_parse_args();
$planPath = (string) ($args['plan'] ?? '');
$baselinePath = (string) ($args['baseline'] ?? '');
$logPath = (string) ($args['log'] ?? '');
$dryRun = !isset($args['dry-run']) || !in_array(strtolower((string) $args['dry-run']), ['0', 'false', 'no'], true);

if ($planPath === '' || !is_readable($planPath)) {
    fwrite(STDERR, "Missing or unreadable plan CSV.\n");
    exit(1);
}
if ($baselinePath === '' || !is_readable($baselinePath)) {
    fwrite(STDERR, "Missing or unreadable baseline CSV.\n");
    exit(1);
}

$planRows = mpu_raw_repair_read_csv($planPath);
$sourceIds = mpu_raw_repair_group_plan($planRows);
$translationMap = mpu_raw_repair_translation_map($sourceIds);
$baseline = mpu_raw_repair_load_baseline($baselinePath);
$logHandle = mpu_raw_repair_log_open($logPath);
$summary = [
    'groups' => 0,
    'post_checks' => 0,
    'would_add' => 0,
    'added' => 0,
    'would_remove' => 0,
    'removed' => 0,
    'would_update_primary' => 0,
    'updated_primary' => 0,
    'missing_language_map' => 0,
    'failures' => 0,
];
$touchedTtids = [];
$metaKey = '_yoast_wpseo_primary_partner';

foreach ($translationMap as $sourceId => $byLanguage) {
    foreach (['pt', 'en', 'es'] as $language) {
        if (!isset($byLanguage[$language])) {
            $summary['missing_language_map']++;
            mpu_raw_repair_log($logHandle, $dryRun, 'missing_language_map', [
                'source_term_id' => $sourceId,
                'post_language' => $language,
                'message' => "Missing {$language} partner term for source {$sourceId}.",
            ]);
        }
    }

    $groupTtids = array_values(array_unique(array_map(static fn($item) => (int) $item['ttid'], $byLanguage)));
    $groupTermIds = array_values(array_unique(array_map(static fn($item) => (int) $item['term_id'], $byLanguage)));
    $postIds = array_values(array_unique(array_merge(
        $baseline[$sourceId] ?? [],
        mpu_raw_repair_current_posts_for_ttid_group($groupTtids)
    )));
    $summary['groups']++;

    foreach ($postIds as $postId) {
        $postId = (int) $postId;
        if ($postId <= 0) {
            continue;
        }

        $summary['post_checks']++;
        $postLanguage = mpu_raw_repair_post_language($postId);
        $expectedLanguage = isset($byLanguage[$postLanguage]) ? $postLanguage : 'pt';
        $expectedTermId = (int) $byLanguage[$expectedLanguage]['term_id'];
        $expectedTtid = (int) $byLanguage[$expectedLanguage]['ttid'];

        if (!mpu_raw_repair_post_has_ttid($postId, $expectedTtid)) {
            if ($dryRun) {
                $summary['would_add']++;
                mpu_raw_repair_log($logHandle, $dryRun, 'would_add_expected', [
                    'source_term_id' => $sourceId,
                    'post_id' => $postId,
                    'post_language' => $postLanguage,
                    'expected_term_id' => $expectedTermId,
                    'expected_ttid' => $expectedTtid,
                    'message' => 'Would add expected language partner relationship by term_taxonomy_id.',
                ]);
            } else {
                mpu_raw_repair_add_ttid($postId, $expectedTtid);
                $summary['added']++;
                $touchedTtids[] = $expectedTtid;
                mpu_raw_repair_log($logHandle, $dryRun, 'added_expected', [
                    'source_term_id' => $sourceId,
                    'post_id' => $postId,
                    'post_language' => $postLanguage,
                    'expected_term_id' => $expectedTermId,
                    'expected_ttid' => $expectedTtid,
                    'message' => 'Added expected language partner relationship by term_taxonomy_id.',
                ]);
            }
        }

        foreach ($byLanguage as $language => $termInfo) {
            $currentTtid = (int) $termInfo['ttid'];
            if ($currentTtid === $expectedTtid || !mpu_raw_repair_post_has_ttid($postId, $currentTtid)) {
                continue;
            }

            if ($dryRun) {
                $summary['would_remove']++;
                mpu_raw_repair_log($logHandle, $dryRun, 'would_remove_wrong_language', [
                    'source_term_id' => $sourceId,
                    'post_id' => $postId,
                    'post_language' => $postLanguage,
                    'expected_term_id' => $expectedTermId,
                    'expected_ttid' => $expectedTtid,
                    'current_ttid' => $currentTtid,
                    'message' => "Would remove {$language} partner relationship from {$postLanguage} post.",
                ]);
            } else {
                mpu_raw_repair_remove_ttid($postId, $currentTtid);
                $summary['removed']++;
                $touchedTtids[] = $currentTtid;
                mpu_raw_repair_log($logHandle, $dryRun, 'removed_wrong_language', [
                    'source_term_id' => $sourceId,
                    'post_id' => $postId,
                    'post_language' => $postLanguage,
                    'expected_term_id' => $expectedTermId,
                    'expected_ttid' => $expectedTtid,
                    'current_ttid' => $currentTtid,
                    'message' => "Removed {$language} partner relationship from {$postLanguage} post.",
                ]);
            }
        }

        $primary = (int) get_post_meta($postId, $metaKey, true);
        if ($primary > 0 && in_array($primary, $groupTermIds, true) && $primary !== $expectedTermId) {
            if ($dryRun) {
                $summary['would_update_primary']++;
                mpu_raw_repair_log($logHandle, $dryRun, 'would_update_primary', [
                    'source_term_id' => $sourceId,
                    'post_id' => $postId,
                    'post_language' => $postLanguage,
                    'expected_term_id' => $expectedTermId,
                    'expected_ttid' => $expectedTtid,
                    'message' => "Would update primary partner {$primary} -> {$expectedTermId}.",
                ]);
            } else {
                update_post_meta($postId, $metaKey, (string) $expectedTermId);
                $summary['updated_primary']++;
                mpu_raw_repair_log($logHandle, $dryRun, 'updated_primary', [
                    'source_term_id' => $sourceId,
                    'post_id' => $postId,
                    'post_language' => $postLanguage,
                    'expected_term_id' => $expectedTermId,
                    'expected_ttid' => $expectedTtid,
                    'message' => "Updated primary partner {$primary} -> {$expectedTermId}.",
                ]);
            }
        }
    }
}

if (!$dryRun) {
    $touchedTtids = array_values(array_unique(array_filter(array_map('intval', $touchedTtids))));
    if ($touchedTtids) {
        wp_update_term_count_now($touchedTtids, 'partner');
    }
}

if ($logHandle) {
    fclose($logHandle);
}

$summary['dry_run'] = $dryRun ? 1 : 0;
$summary['log'] = $logPath;

if (class_exists('WP_CLI')) {
    WP_CLI::log('Raw partner relationship repair summary: ' . wp_json_encode($summary));
} else {
    fwrite(STDOUT, 'Raw partner relationship repair summary: ' . json_encode($summary) . PHP_EOL);
}

if ((int) $summary['failures'] > 0 || (int) $summary['missing_language_map'] > 0) {
    exit(1);
}
