<?php

function category_audit_parse_assoc_args(): array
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

function category_audit_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function category_audit_path_parts(int $termId, string $taxonomy, string $field): string
{
    $ancestorIds = array_reverse(get_ancestors($termId, $taxonomy, 'taxonomy'));
    $pathIds = array_merge($ancestorIds, [$termId]);
    $parts = [];

    foreach ($pathIds as $pathId) {
        $term = get_term((int) $pathId, $taxonomy);
        if (!$term || is_wp_error($term)) {
            continue;
        }

        if ($field === 'term_id') {
            $parts[] = (string) $term->term_id;
        } elseif ($field === 'slug') {
            $parts[] = (string) $term->slug;
        } else {
            $parts[] = (string) $term->name;
        }
    }

    return implode('|', $parts);
}

if (!function_exists('get_term_link')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

global $wpdb;

$args = category_audit_parse_assoc_args();
$outputPath = $args['output'] ?? (getcwd() . '/output/categories_export_live.csv');
$taxonomy = $args['taxonomy'] ?? 'category';
$translationsTable = $wpdb->prefix . 'icl_translations';

if ($taxonomy !== 'category') {
    fwrite(STDERR, "This exporter currently supports only the category taxonomy.\n");
    exit(1);
}

if (!taxonomy_exists($taxonomy)) {
    fwrite(STDERR, "Taxonomy does not exist: {$taxonomy}\n");
    exit(1);
}

$tableExists = $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $translationsTable));
if ($tableExists !== $translationsTable) {
    fwrite(STDERR, "WPML translations table not found: {$translationsTable}\n");
    exit(1);
}

$elementType = 'tax_' . $taxonomy;
$wpdb->query('SET SESSION group_concat_max_len = 1000000');

$sql = $wpdb->prepare(
    "
    SELECT
        COALESCE(CAST(tr.trid AS CHAR), '') AS trid,
        COALESCE(tr.language_code, '') AS language_code,
        COALESCE(tr.source_language_code, '') AS source_language_code,
        CAST(t.term_id AS CHAR) AS term_id,
        CAST(tt.term_taxonomy_id AS CHAR) AS term_taxonomy_id,
        COALESCE(CAST(parent_t.term_id AS CHAR), '') AS parent_term_id,
        COALESCE(CAST(parent_tt.term_taxonomy_id AS CHAR), '') AS parent_ttid,
        COALESCE(CAST(parent_tr.trid AS CHAR), '') AS parent_trid,
        COALESCE(parent_tr.language_code, '') AS parent_language_code,
        COALESCE(parent_t.name, '') AS parent_name,
        COALESCE(parent_t.slug, '') AS parent_slug,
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
        AND tr.element_type = %s
    LEFT JOIN {$wpdb->terms} parent_t
        ON parent_t.term_id = tt.parent
    LEFT JOIN {$wpdb->term_taxonomy} parent_tt
        ON parent_tt.term_id = parent_t.term_id
        AND parent_tt.taxonomy = tt.taxonomy
    LEFT JOIN {$translationsTable} parent_tr
        ON parent_tr.element_id = parent_tt.term_taxonomy_id
        AND parent_tr.element_type = %s
    LEFT JOIN {$wpdb->term_relationships} rel
        ON rel.term_taxonomy_id = tt.term_taxonomy_id
    LEFT JOIN {$wpdb->posts} p
        ON p.ID = rel.object_id
        AND p.post_type NOT IN ('revision', 'nav_menu_item')
    WHERE tt.taxonomy = %s
    GROUP BY
        tr.trid,
        tr.language_code,
        tr.source_language_code,
        t.term_id,
        tt.term_taxonomy_id,
        parent_t.term_id,
        parent_tt.term_taxonomy_id,
        parent_tr.trid,
        parent_tr.language_code,
        parent_t.name,
        parent_t.slug,
        t.name,
        t.slug,
        tt.count
    ORDER BY
        tr.trid ASC,
        tr.language_code ASC,
        parent_t.name ASC,
        t.name ASC
    ",
    $elementType,
    $elementType,
    $taxonomy
);

$rows = $wpdb->get_results($sql, ARRAY_A);

if (!is_array($rows)) {
    fwrite(STDERR, "Failed to fetch the category export rows.\n");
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
    'parent_term_id',
    'parent_ttid',
    'parent_trid',
    'parent_language_code',
    'parent_name',
    'parent_slug',
    'path_ids',
    'path_names',
    'path_slugs',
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
    $pathIds = '';
    $pathNames = '';
    $pathSlugs = '';

    if ($termId > 0) {
        $archive = get_term_link($termId, $taxonomy);
        if (!is_wp_error($archive)) {
            $archiveUrl = (string) $archive;
        }

        $pathIds = category_audit_path_parts($termId, $taxonomy, 'term_id');
        $pathNames = category_audit_path_parts($termId, $taxonomy, 'name');
        $pathSlugs = category_audit_path_parts($termId, $taxonomy, 'slug');
    }

    fputcsv($handle, [
        $row['trid'] ?? '',
        $row['language_code'] ?? '',
        $row['source_language_code'] ?? '',
        $row['term_id'] ?? '',
        $row['term_taxonomy_id'] ?? '',
        $row['parent_term_id'] ?? '',
        $row['parent_ttid'] ?? '',
        $row['parent_trid'] ?? '',
        $row['parent_language_code'] ?? '',
        $row['parent_name'] ?? '',
        $row['parent_slug'] ?? '',
        $pathIds,
        $pathNames,
        $pathSlugs,
        $row['name'] ?? '',
        $row['slug'] ?? '',
        $row['count'] ?? '0',
        $row['object_ids'] ?? '',
        $row['post_statuses'] ?? '',
        $row['last_used_at'] ?? '',
        $archiveUrl,
        'wp_eval_category_export',
    ]);
}

fclose($handle);

category_audit_log(sprintf('Exported %d category rows to %s', count($rows), $outputPath));
