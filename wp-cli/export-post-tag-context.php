<?php

function post_tag_audit_parse_assoc_args(): array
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

function post_tag_audit_bool(mixed $value, bool $default = false): bool
{
    if ($value === null || $value === '') {
        return $default;
    }
    if (is_bool($value)) {
        return $value;
    }
    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function post_tag_audit_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }
    fwrite(STDERR, $message . PHP_EOL);
}

function post_tag_audit_fail(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::error($message);
    }
    fwrite(STDERR, $message . PHP_EOL);
    exit(1);
}

function post_tag_audit_list_arg(string $value, array $defaults): array
{
    $value = trim($value);
    $items = $value === '' ? $defaults : preg_split('/[|,]/', $value);
    $normalized = [];
    foreach ($items as $item) {
        $slug = sanitize_title((string) $item);
        if ($slug !== '') {
            $normalized[$slug] = true;
        }
    }
    return array_keys($normalized);
}

function post_tag_audit_truncate(string $value, int $maxChars): string
{
    $value = trim(preg_replace('/\s+/u', ' ', $value) ?? '');
    if ($maxChars <= 0) {
        return $value;
    }
    if (function_exists('mb_strlen') && function_exists('mb_substr')) {
        return mb_strlen($value, 'UTF-8') > $maxChars ? rtrim(mb_substr($value, 0, $maxChars, 'UTF-8')) : $value;
    }
    return strlen($value) > $maxChars ? rtrim(substr($value, 0, $maxChars)) : $value;
}

function post_tag_audit_clean_text(string $value, int $maxChars = 0): string
{
    $value = strip_shortcodes($value);
    $value = wp_strip_all_tags($value, true);
    $value = html_entity_decode($value, ENT_QUOTES | ENT_HTML5, get_bloginfo('charset') ?: 'UTF-8');
    return post_tag_audit_truncate($value, $maxChars);
}

function post_tag_audit_opening_paragraphs(string $content, int $paragraphLimit, int $charLimit): string
{
    $content = strip_shortcodes($content);
    $content = preg_replace('/<!--.*?-->/s', ' ', $content) ?? $content;
    $chunks = [];
    if (preg_match_all('/<p\b[^>]*>(.*?)<\/p>/is', $content, $matches) && !empty($matches[1])) {
        $chunks = $matches[1];
    } else {
        $chunks = preg_split('/\n\s*\n/', $content) ?: [];
    }

    $paragraphs = [];
    foreach ($chunks as $chunk) {
        $clean = post_tag_audit_clean_text((string) $chunk, 0);
        if ($clean === '') {
            continue;
        }
        $paragraphs[] = $clean;
        if (count($paragraphs) >= $paragraphLimit) {
            break;
        }
    }

    return post_tag_audit_truncate(implode("\n\n", $paragraphs), $charLimit);
}

function post_tag_audit_post_language(int $postId, string $postType): string
{
    if (!has_filter('wpml_element_language_details')) {
        return '';
    }
    $details = apply_filters('wpml_element_language_details', null, [
        'element_id' => $postId,
        'element_type' => apply_filters('wpml_element_type', $postType),
    ]);
    return is_object($details) && isset($details->language_code) ? (string) $details->language_code : '';
}

function post_tag_audit_term_ttid(int $termId): int
{
    global $wpdb;
    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT term_taxonomy_id FROM {$wpdb->term_taxonomy} WHERE term_id = %d AND taxonomy = 'post_tag' LIMIT 1",
        $termId
    ));
}

function post_tag_audit_discover_external_meta_candidates(string $postType, string $postStatus): array
{
    global $wpdb;
    $whereStatus = '';
    $params = [$postType];
    if ($postStatus !== '') {
        $whereStatus = 'AND p.post_status = %s';
        $params[] = $postStatus;
    }
    $params[] = '%' . $wpdb->esc_like('external') . '%';
    $params[] = '%' . $wpdb->esc_like('extern') . '%';

    $sql = "
        SELECT
            pm.meta_key,
            COUNT(*) AS rows_count,
            COUNT(DISTINCT pm.post_id) AS posts_count
        FROM {$wpdb->postmeta} pm
        INNER JOIN {$wpdb->posts} p
            ON p.ID = pm.post_id
        WHERE p.post_type = %s
            {$whereStatus}
            AND (pm.meta_key LIKE %s OR pm.meta_key LIKE %s)
            AND pm.meta_value IS NOT NULL
            AND TRIM(CAST(pm.meta_value AS CHAR)) NOT IN ('', '0', 'a:0:{}')
        GROUP BY pm.meta_key
        ORDER BY posts_count DESC, rows_count DESC, pm.meta_key ASC
    ";

    $prepared = $wpdb->prepare($sql, ...$params);
    $rows = $wpdb->get_results($prepared, ARRAY_A);
    return is_array($rows) ? $rows : [];
}

function post_tag_audit_write_meta_candidates(string $path, array $candidates): void
{
    $directory = dirname($path);
    if (!is_dir($directory)) {
        wp_mkdir_p($directory);
    }
    $handle = fopen($path, 'wb');
    if ($handle === false) {
        post_tag_audit_fail("Unable to open external meta discovery output: {$path}");
    }
    fputcsv($handle, ['meta_key', 'posts_count', 'rows_count']);
    foreach ($candidates as $candidate) {
        fputcsv($handle, [
            $candidate['meta_key'] ?? '',
            $candidate['posts_count'] ?? '0',
            $candidate['rows_count'] ?? '0',
        ]);
    }
    fclose($handle);
}

function post_tag_audit_resolve_external_meta_key(array $args, string $postType, string $postStatus): string
{
    $explicit = trim((string) ($args['external-meta-key'] ?? ''));
    if ($explicit !== '') {
        return $explicit;
    }

    $candidates = post_tag_audit_discover_external_meta_candidates($postType, $postStatus);
    $discoveryOutput = trim((string) ($args['external-meta-discovery-output'] ?? ''));
    if ($discoveryOutput !== '') {
        post_tag_audit_write_meta_candidates($discoveryOutput, $candidates);
    }
    if (post_tag_audit_bool($args['discover-external-meta-only'] ?? false)) {
        foreach ($candidates as $candidate) {
            post_tag_audit_log(sprintf(
                '%s posts=%s rows=%s',
                $candidate['meta_key'] ?? '',
                $candidate['posts_count'] ?? '0',
                $candidate['rows_count'] ?? '0'
            ));
        }
        exit(0);
    }

    if (count($candidates) === 1) {
        $key = (string) ($candidates[0]['meta_key'] ?? '');
        post_tag_audit_log("Using discovered external meta key: {$key}");
        return $key;
    }

    if (!$candidates && post_tag_audit_bool($args['allow-missing-external-meta'] ?? false)) {
        post_tag_audit_log('No external meta key candidate found; continuing because allow-missing-external-meta=1.');
        return '';
    }

    if (!$candidates) {
        post_tag_audit_fail('No non-empty external meta key candidate found. Pass external-meta-key=... or allow-missing-external-meta=1.');
    }

    $keys = array_map(static fn(array $row): string => (string) ($row['meta_key'] ?? ''), $candidates);
    post_tag_audit_fail('Ambiguous external meta key candidates: ' . implode(', ', $keys) . '. Pass external-meta-key=...');
}

function post_tag_audit_meta_filled(int $postId, string $metaKey): array
{
    if ($metaKey === '') {
        return [false, ''];
    }
    $value = get_post_meta($postId, $metaKey, true);
    if (is_array($value) || is_object($value)) {
        $raw = wp_json_encode($value, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    } else {
        $raw = (string) $value;
    }
    $clean = trim($raw);
    $filled = $clean !== '' && $clean !== '0' && $clean !== 'a:0:{}';
    return [$filled, post_tag_audit_truncate($clean, 200)];
}

function post_tag_audit_term_matches_list(WP_Term $term, array $slugs): bool
{
    $slugSet = array_fill_keys($slugs, true);
    return isset($slugSet[sanitize_title($term->slug)]) || isset($slugSet[sanitize_title($term->name)]);
}

if (!function_exists('get_posts')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

global $wpdb;

$args = post_tag_audit_parse_assoc_args();
$outputPath = $args['output'] ?? (getcwd() . '/output/post_tag_context_export.csv');
$postType = trim((string) ($args['post-type'] ?? 'post'));
$postStatus = trim((string) ($args['post-status'] ?? 'publish'));
$paragraphLimit = max(1, (int) ($args['paragraph-limit'] ?? 3));
$charLimit = max(200, (int) ($args['char-limit'] ?? 2000));
$anexosSlugs = post_tag_audit_list_arg((string) ($args['anexos-slugs'] ?? ''), ['anexos', 'attachments']);
$projectSlugs = post_tag_audit_list_arg((string) ($args['project-protected-slugs'] ?? ''), [
    'special-project-alpha',
    'investigative-series-beta',
    'cross-border-project-gamma',
]);
$externalMetaKey = post_tag_audit_resolve_external_meta_key($args, $postType, $postStatus);

$directory = dirname($outputPath);
if (!is_dir($directory)) {
    wp_mkdir_p($directory);
}

$handle = fopen($outputPath, 'wb');
if ($handle === false) {
    post_tag_audit_fail("Unable to open output path: {$outputPath}");
}

fputcsv($handle, [
    'post_id',
    'post_language',
    'post_status',
    'post_type',
    'title',
    'summary',
    'opening_paragraphs',
    'content_hash',
    'current_tag_ids',
    'current_ttid_ids',
    'current_tag_names',
    'current_tag_slugs',
    'current_tag_count',
    'has_external_post',
    'external_meta_key',
    'external_meta_value',
    'has_anexos',
    'has_project_protected_tag',
]);

$whereStatus = '';
$params = [$postType];
if ($postStatus !== '') {
    $whereStatus = 'AND post_status = %s';
    $params[] = $postStatus;
}
$postIds = $wpdb->get_col($wpdb->prepare(
    "SELECT ID FROM {$wpdb->posts} WHERE post_type = %s {$whereStatus} ORDER BY ID ASC",
    ...$params
));

$exported = 0;
foreach ($postIds as $postIdRaw) {
    $postId = (int) $postIdRaw;
    $post = get_post($postId);
    if (!$post) {
        continue;
    }

    $terms = wp_get_post_terms($postId, 'post_tag', ['fields' => 'all']);
    if (is_wp_error($terms)) {
        post_tag_audit_fail($terms->get_error_message());
    }
    usort($terms, static fn(WP_Term $left, WP_Term $right): int => $left->term_id <=> $right->term_id);

    $termIds = [];
    $ttids = [];
    $names = [];
    $slugs = [];
    $hasAnexos = false;
    $hasProject = false;
    foreach ($terms as $term) {
        $termIds[] = (string) $term->term_id;
        $ttids[] = (string) post_tag_audit_term_ttid((int) $term->term_id);
        $names[] = (string) $term->name;
        $slugs[] = (string) $term->slug;
        if (post_tag_audit_term_matches_list($term, $anexosSlugs)) {
            $hasAnexos = true;
        }
        if (post_tag_audit_term_matches_list($term, $projectSlugs)) {
            $hasProject = true;
        }
    }

    [$hasExternal, $externalValue] = post_tag_audit_meta_filled($postId, $externalMetaKey);
    $title = post_tag_audit_clean_text(get_the_title($postId), 500);
    $summary = post_tag_audit_clean_text((string) $post->post_excerpt, 1000);
    $opening = post_tag_audit_opening_paragraphs((string) $post->post_content, $paragraphLimit, $charLimit);
    $contentHash = hash('sha256', implode("\n", [$title, $summary, $opening]));

    fputcsv($handle, [
        (string) $postId,
        post_tag_audit_post_language($postId, (string) $post->post_type),
        (string) $post->post_status,
        (string) $post->post_type,
        $title,
        $summary,
        $opening,
        $contentHash,
        implode('|', $termIds),
        implode('|', $ttids),
        implode('|', $names),
        implode('|', $slugs),
        (string) count($termIds),
        $hasExternal ? '1' : '0',
        $externalMetaKey,
        $externalValue,
        $hasAnexos ? '1' : '0',
        $hasProject ? '1' : '0',
    ]);
    $exported++;
}

fclose($handle);
post_tag_audit_log(sprintf('Exported %d post context rows to %s', $exported, $outputPath));
