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

function mpu_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function mpu_wpml_table_exists(): bool
{
    global $wpdb;

    $table = $wpdb->prefix . 'icl_translations';
    return $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $table)) === $table;
}

function mpu_wpml_details_for_ttid(int $termTaxonomyId): array
{
    global $wpdb;

    if (!mpu_wpml_table_exists()) {
        return [
            'trid' => '',
            'language_code' => '',
            'source_language_code' => '',
        ];
    }

    $row = $wpdb->get_row($wpdb->prepare(
        "SELECT trid, language_code, source_language_code
           FROM {$wpdb->prefix}icl_translations
          WHERE element_id = %d
            AND element_type = %s
          LIMIT 1",
        $termTaxonomyId,
        'tax_partner'
    ), ARRAY_A);

    if (!is_array($row)) {
        return [
            'trid' => '',
            'language_code' => '',
            'source_language_code' => '',
        ];
    }

    return [
        'trid' => (string) ($row['trid'] ?? ''),
        'language_code' => (string) ($row['language_code'] ?? ''),
        'source_language_code' => (string) ($row['source_language_code'] ?? ''),
    ];
}

function mpu_pipe_join(array $values): string
{
    $values = array_values(array_unique(array_filter(array_map('strval', $values))));
    sort($values, SORT_NATURAL);
    return implode('|', $values);
}

function mpu_relationship_context(int $termTaxonomyId): array
{
    global $wpdb;

    $rows = $wpdb->get_results($wpdb->prepare(
        "SELECT rel.object_id, p.post_status, p.post_type, COALESCE(p.post_modified_gmt, p.post_date_gmt) AS touched_at
           FROM {$wpdb->term_relationships} rel
           LEFT JOIN {$wpdb->posts} p
             ON p.ID = rel.object_id
            AND p.post_type NOT IN ('revision', 'nav_menu_item')
          WHERE rel.term_taxonomy_id = %d
          ORDER BY rel.object_id",
        $termTaxonomyId
    ), ARRAY_A);

    $objectIds = [];
    $statuses = [];
    $postTypes = [];
    $lastUsedAt = '';

    foreach (is_array($rows) ? $rows : [] as $row) {
        $objectId = (int) ($row['object_id'] ?? 0);
        if ($objectId > 0) {
            $objectIds[] = (string) $objectId;
        }
        if (!empty($row['post_status'])) {
            $statuses[] = (string) $row['post_status'];
        }
        if (!empty($row['post_type'])) {
            $postTypes[] = (string) $row['post_type'];
        }
        if (!empty($row['touched_at']) && (string) $row['touched_at'] > $lastUsedAt) {
            $lastUsedAt = (string) $row['touched_at'];
        }
    }

    return [
        'object_ids' => mpu_pipe_join($objectIds),
        'post_statuses' => mpu_pipe_join($statuses),
        'post_types' => mpu_pipe_join($postTypes),
        'last_used_at' => $lastUsedAt,
    ];
}

function mpu_primary_context(int $termId, string $taxonomy): array
{
    global $wpdb;

    $metaKey = '_yoast_wpseo_primary_' . $taxonomy;
    $rows = $wpdb->get_results($wpdb->prepare(
        "SELECT pm.post_id, p.post_status, p.post_type
           FROM {$wpdb->postmeta} pm
           LEFT JOIN {$wpdb->posts} p
             ON p.ID = pm.post_id
            AND p.post_type NOT IN ('revision', 'nav_menu_item')
          WHERE pm.meta_key = %s
            AND pm.meta_value = %s
          ORDER BY pm.post_id",
        $metaKey,
        (string) $termId
    ), ARRAY_A);

    $postIds = [];
    $statuses = [];
    $postTypes = [];

    foreach (is_array($rows) ? $rows : [] as $row) {
        $postId = (int) ($row['post_id'] ?? 0);
        if ($postId > 0) {
            $postIds[] = (string) $postId;
        }
        if (!empty($row['post_status'])) {
            $statuses[] = (string) $row['post_status'];
        }
        if (!empty($row['post_type'])) {
            $postTypes[] = (string) $row['post_type'];
        }
    }

    return [
        'primary_object_ids' => mpu_pipe_join($postIds),
        'primary_post_statuses' => mpu_pipe_join($statuses),
        'primary_post_types' => mpu_pipe_join($postTypes),
    ];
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

if (!function_exists('get_term_link')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

$args = mpu_parse_assoc_args();
$taxonomy = $args['taxonomy'] ?? 'partner';
$language = $args['language'] ?? 'all';
$outputPath = $args['output'] ?? (getcwd() . '/media_partners_unification/output/partners_export_live.csv');

if ($taxonomy !== 'partner') {
    fwrite(STDERR, "This exporter is intentionally limited to the partner taxonomy.\n");
    exit(1);
}

if (!taxonomy_exists($taxonomy)) {
    fwrite(STDERR, "Taxonomy not registered: {$taxonomy}\n");
    exit(1);
}

$terms = mpu_run_in_language($language, static function () use ($taxonomy) {
    return get_terms([
        'taxonomy' => $taxonomy,
        'hide_empty' => false,
        'fields' => 'all',
        'orderby' => 'name',
        'order' => 'ASC',
        'suppress_filter' => false,
    ]);
});

if (is_wp_error($terms)) {
    fwrite(STDERR, "Failed to fetch partner terms: " . $terms->get_error_message() . "\n");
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
    'parent',
    'object_ids',
    'post_statuses',
    'post_types',
    'last_used_at',
    'primary_object_ids',
    'primary_post_statuses',
    'primary_post_types',
    'logo',
    'partner_homepage_url',
    'archive_url',
    'data_source',
]);

foreach ($terms as $term) {
    if (!$term instanceof WP_Term) {
        continue;
    }

    $wpml = mpu_wpml_details_for_ttid((int) $term->term_taxonomy_id);
    $relationships = mpu_relationship_context((int) $term->term_taxonomy_id);
    $primary = mpu_primary_context((int) $term->term_id, $taxonomy);
    $archiveUrl = '';
    $termLanguage = (string) ($wpml['language_code'] ?? '');
    $archive = mpu_run_in_language($termLanguage ?: null, static function () use ($term, $taxonomy) {
        return get_term_link($term, $taxonomy);
    });
    if (!is_wp_error($archive)) {
        $archiveUrl = (string) $archive;
    }

    fputcsv($handle, [
        $wpml['trid'],
        $wpml['language_code'],
        $wpml['source_language_code'],
        (string) $term->term_id,
        (string) $term->term_taxonomy_id,
        (string) $term->name,
        (string) $term->slug,
        (string) $term->count,
        (string) $term->parent,
        $relationships['object_ids'],
        $relationships['post_statuses'],
        $relationships['post_types'],
        $relationships['last_used_at'],
        $primary['primary_object_ids'],
        $primary['primary_post_statuses'],
        $primary['primary_post_types'],
        (string) get_term_meta((int) $term->term_id, 'logo', true),
        (string) get_term_meta((int) $term->term_id, 'partner_homepage_url', true),
        $archiveUrl,
        'wp_eval_export',
    ]);
}

fclose($handle);

if (count($terms) === 0) {
    $siteUrl = function_exists('get_site_url') ? get_site_url() : '';
    mpu_log(sprintf(
        'Warning: get_terms returned 0 partner rows for siteurl=%s language=%s. Confirm with: wp --url=%s term list partner --fields=term_id,name --format=count',
        $siteUrl ?: '(unknown)',
        (string) $language,
        $siteUrl ?: 'https://example.org'
    ));
}

mpu_log(sprintf('Exported %d partner rows to %s language=%s', count($terms), $outputPath, (string) $language));
