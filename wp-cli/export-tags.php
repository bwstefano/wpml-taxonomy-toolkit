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

function tag_cleanup_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

if (!function_exists('get_term_link')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

global $wpdb;

$args = tag_cleanup_parse_assoc_args();
$outputPath = $args['output'] ?? (getcwd() . '/output/tags_export_live.csv');
$taxonomy = $args['taxonomy'] ?? 'post_tag';
$translationsTable = $wpdb->prefix . 'icl_translations';

if ($taxonomy !== 'post_tag') {
    fwrite(STDERR, "This exporter currently supports only the post_tag taxonomy.\n");
    exit(1);
}

$tableExists = $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $translationsTable));
if ($tableExists !== $translationsTable) {
    fwrite(STDERR, "WPML translations table not found: {$translationsTable}\n");
    exit(1);
}

$wpdb->query('SET SESSION group_concat_max_len = 1000000');

$sql = "
    SELECT
        COALESCE(CAST(tr.trid AS CHAR), '') AS trid,
        COALESCE(tr.language_code, '') AS language_code,
        COALESCE(tr.source_language_code, '') AS source_language_code,
        CAST(t.term_id AS CHAR) AS term_id,
        CAST(tt.term_taxonomy_id AS CHAR) AS term_taxonomy_id,
        t.name,
        t.slug,
        CAST(tt.count AS CHAR) AS count,
        COALESCE(GROUP_CONCAT(DISTINCT CAST(rel.object_id AS CHAR) ORDER BY rel.object_id SEPARATOR '|'), '') AS object_ids,
        COALESCE(GROUP_CONCAT(DISTINCT p.post_status ORDER BY p.post_status SEPARATOR '|'), '') AS post_statuses,
        COALESCE(MAX(COALESCE(p.post_modified_gmt, p.post_date_gmt)), '') AS last_used_at
    FROM {$wpdb->term_taxonomy} tt
    INNER JOIN {$wpdb->terms} t
        ON t.term_id = tt.term_id
    LEFT JOIN {$translationsTable} tr
        ON tr.element_id = tt.term_taxonomy_id
        AND tr.element_type = 'tax_post_tag'
    LEFT JOIN {$wpdb->term_relationships} rel
        ON rel.term_taxonomy_id = tt.term_taxonomy_id
    LEFT JOIN {$wpdb->posts} p
        ON p.ID = rel.object_id
        AND p.post_type NOT IN ('revision', 'nav_menu_item')
    WHERE tt.taxonomy = 'post_tag'
    GROUP BY
        tr.trid,
        tr.language_code,
        tr.source_language_code,
        t.term_id,
        tt.term_taxonomy_id,
        t.name,
        t.slug,
        tt.count
    ORDER BY
        tr.trid ASC,
        tr.language_code ASC,
        t.name ASC
";

$rows = $wpdb->get_results($sql, ARRAY_A);

if (!is_array($rows)) {
    fwrite(STDERR, "Failed to fetch the tag export rows.\n");
    exit(1);
}

$directory = dirname($outputPath);
if (!is_dir($directory)) {
    wp_mkdir_p($directory);
}

$handle = fopen($outputPath, 'wb');
if ($handle === false) {
    fwrite(STDERR, "Unable to open output path: {$outputPath}\n");
    exit(1);
}

fputcsv($handle, [
    'trid',
    'language_code',
    'source_language_code',
    'term_id',
    'term_taxonomy_id',
    'name',
    'slug',
    'count',
    'object_ids',
    'post_statuses',
    'last_used_at',
    'archive_url',
    'data_source',
]);

foreach ($rows as $row) {
    $termId = (int) ($row['term_id'] ?? 0);
    $archiveUrl = '';
    if ($termId > 0) {
        $archive = get_term_link($termId, 'post_tag');
        if (!is_wp_error($archive)) {
            $archiveUrl = (string) $archive;
        }
    }

    fputcsv($handle, [
        $row['trid'] ?? '',
        $row['language_code'] ?? '',
        $row['source_language_code'] ?? '',
        $row['term_id'] ?? '',
        $row['term_taxonomy_id'] ?? '',
        $row['name'] ?? '',
        $row['slug'] ?? '',
        $row['count'] ?? '0',
        $row['object_ids'] ?? '',
        $row['post_statuses'] ?? '',
        $row['last_used_at'] ?? '',
        $archiveUrl,
        'wp_eval_export',
    ]);
}

fclose($handle);

tag_cleanup_log(sprintf('Exported %d tag rows to %s', count($rows), $outputPath));
