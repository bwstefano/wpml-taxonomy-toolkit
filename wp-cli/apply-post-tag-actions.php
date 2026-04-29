<?php

function post_tag_apply_parse_assoc_args(): array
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

function post_tag_apply_bool(mixed $value, bool $default = false): bool
{
    if ($value === null || $value === '') {
        return $default;
    }
    if (is_bool($value)) {
        return $value;
    }
    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function post_tag_apply_log_message(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }
    fwrite(STDERR, $message . PHP_EOL);
}

function post_tag_apply_fail(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::error($message);
    }
    fwrite(STDERR, $message . PHP_EOL);
    exit(1);
}

function post_tag_apply_list_arg(string $value, array $defaults): array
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

function post_tag_apply_discover_external_meta_candidates(string $postType, string $postStatus): array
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

function post_tag_apply_resolve_external_meta_key(array $args, string $postType, string $postStatus): string
{
    $explicit = trim((string) ($args['external-meta-key'] ?? ''));
    if ($explicit !== '') {
        return $explicit;
    }

    $candidates = post_tag_apply_discover_external_meta_candidates($postType, $postStatus);
    if (count($candidates) === 1) {
        $key = (string) ($candidates[0]['meta_key'] ?? '');
        post_tag_apply_log_message("Using discovered external meta key: {$key}");
        return $key;
    }

    if (!$candidates && post_tag_apply_bool($args['allow-missing-external-meta'] ?? false)) {
        post_tag_apply_log_message('No external meta key candidate found; continuing because allow-missing-external-meta=1.');
        return '';
    }

    if (!$candidates) {
        post_tag_apply_fail('No non-empty external meta key candidate found. Pass external-meta-key=... or allow-missing-external-meta=1.');
    }

    $keys = array_map(static fn(array $row): string => (string) ($row['meta_key'] ?? ''), $candidates);
    post_tag_apply_fail('Ambiguous external meta key candidates: ' . implode(', ', $keys) . '. Pass external-meta-key=...');
}

function post_tag_apply_meta_filled(int $postId, string $metaKey): bool
{
    if ($metaKey === '') {
        return false;
    }
    $value = get_post_meta($postId, $metaKey, true);
    if (is_array($value) || is_object($value)) {
        $raw = wp_json_encode($value, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    } else {
        $raw = (string) $value;
    }
    $clean = trim($raw);
    return $clean !== '' && $clean !== '0' && $clean !== 'a:0:{}';
}

function post_tag_apply_term_matches_list(WP_Term $term, array $slugs): bool
{
    $slugSet = array_fill_keys($slugs, true);
    return isset($slugSet[sanitize_title($term->slug)]) || isset($slugSet[sanitize_title($term->name)]);
}

function post_tag_apply_post_has_guard_tag(int $postId, array $slugs): bool
{
    $terms = wp_get_post_terms($postId, 'post_tag', ['fields' => 'all']);
    if (is_wp_error($terms)) {
        post_tag_apply_fail($terms->get_error_message());
    }
    foreach ($terms as $term) {
        if (post_tag_apply_term_matches_list($term, $slugs)) {
            return true;
        }
    }
    return false;
}

function post_tag_apply_term_taxonomy_id(int $termId): int
{
    global $wpdb;
    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT term_taxonomy_id FROM {$wpdb->term_taxonomy} WHERE term_id = %d AND taxonomy = 'post_tag' LIMIT 1",
        $termId
    ));
}

function post_tag_apply_raw_term_row(int $termId): ?array
{
    global $wpdb;

    $query = "SELECT
                t.term_id,
                t.name,
                t.slug,
                tt.term_taxonomy_id,
                tt.taxonomy,
                tr.trid,
                tr.language_code
              FROM {$wpdb->terms} t
              INNER JOIN {$wpdb->term_taxonomy} tt
                ON tt.term_id = t.term_id
              LEFT JOIN {$wpdb->prefix}icl_translations tr
                ON tr.element_id = tt.term_taxonomy_id
               AND tr.element_type = CONCAT('tax_', tt.taxonomy)
              WHERE t.term_id = %d
                AND tt.taxonomy = 'post_tag'
              LIMIT 1";

    $row = $wpdb->get_row($wpdb->prepare($query, $termId), ARRAY_A);
    return is_array($row) ? $row : null;
}

function post_tag_apply_validate_raw_term_identity(int $termId, array $action): array
{
    $row = post_tag_apply_raw_term_row($termId);
    if (!$row) {
        return ['ok' => false, 'message' => sprintf('Raw term %d does not exist in post_tag.', $termId)];
    }

    $expectedTtid = (int) ($action['source_ttid'] ?? 0);
    if ($expectedTtid <= 0) {
        return ['ok' => false, 'message' => sprintf('Refusing raw removal for term %d because source_ttid is missing.', $termId)];
    }
    $actualTtid = (int) ($row['term_taxonomy_id'] ?? 0);
    if ($actualTtid !== $expectedTtid) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing raw removal for term %d because term_taxonomy_id is %d, not expected %d.',
                $termId,
                $actualTtid,
                $expectedTtid
            ),
        ];
    }

    $expectedTrid = trim((string) ($action['source_trid'] ?? ''));
    if ($expectedTrid === '') {
        return ['ok' => false, 'message' => sprintf('Refusing raw removal for term %d because source_trid is missing.', $termId)];
    }
    $actualTrid = trim((string) ($row['trid'] ?? ''));
    if ($actualTrid !== $expectedTrid) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing raw removal for term %d because WPML trid is %s, not expected %s.',
                $termId,
                $actualTrid !== '' ? $actualTrid : '(empty)',
                $expectedTrid
            ),
        ];
    }

    $expectedLanguage = trim((string) ($action['source_lang'] ?? ''));
    if ($expectedLanguage === '') {
        return ['ok' => false, 'message' => sprintf('Refusing raw removal for term %d because source_lang is missing.', $termId)];
    }
    $actualLanguage = trim((string) ($row['language_code'] ?? ''));
    if ($actualLanguage !== $expectedLanguage) {
        return [
            'ok' => false,
            'message' => sprintf(
                'Refusing raw removal for term %d because WPML language is %s, not expected %s.',
                $termId,
                $actualLanguage !== '' ? $actualLanguage : '(empty)',
                $expectedLanguage
            ),
        ];
    }

    return ['ok' => true, 'row' => $row, 'ttid' => $actualTtid];
}

function post_tag_apply_wpml_sibling_term_row(string $trid, string $languageCode): ?array
{
    global $wpdb;

    $trid = trim($trid);
    $languageCode = trim($languageCode);
    if ($trid === '' || $languageCode === '') {
        return null;
    }

    $query = "SELECT
                t.term_id,
                t.name,
                t.slug,
                tt.term_taxonomy_id,
                tt.taxonomy,
                tr.trid,
                tr.language_code
              FROM {$wpdb->prefix}icl_translations tr
              INNER JOIN {$wpdb->term_taxonomy} tt
                ON tt.term_taxonomy_id = tr.element_id
               AND tr.element_type = CONCAT('tax_', tt.taxonomy)
              INNER JOIN {$wpdb->terms} t
                ON t.term_id = tt.term_id
              WHERE tr.trid = %d
                AND tr.language_code = %s
                AND tt.taxonomy = 'post_tag'
              LIMIT 1";

    $row = $wpdb->get_row($wpdb->prepare($query, (int) $trid, $languageCode), ARRAY_A);
    return is_array($row) ? $row : null;
}

function post_tag_apply_wpml_sibling_term_rows(string $trid): array
{
    global $wpdb;

    $trid = trim($trid);
    if ($trid === '') {
        return [];
    }

    $query = "SELECT
                t.term_id,
                t.name,
                t.slug,
                tt.term_taxonomy_id,
                tt.taxonomy,
                tr.trid,
                tr.language_code
              FROM {$wpdb->prefix}icl_translations tr
              INNER JOIN {$wpdb->term_taxonomy} tt
                ON tt.term_taxonomy_id = tr.element_id
               AND tr.element_type = CONCAT('tax_', tt.taxonomy)
              INNER JOIN {$wpdb->terms} t
                ON t.term_id = tt.term_id
              WHERE tr.trid = %d
                AND tt.taxonomy = 'post_tag'
              ORDER BY tr.language_code ASC, tt.term_taxonomy_id ASC";

    $rows = $wpdb->get_results($wpdb->prepare($query, (int) $trid), ARRAY_A);
    return is_array($rows) ? $rows : [];
}

function post_tag_apply_raw_relationship_exists(int $postId, int $termTaxonomyId): bool
{
    global $wpdb;

    $value = $wpdb->get_var($wpdb->prepare(
        "SELECT 1 FROM {$wpdb->term_relationships} WHERE object_id = %d AND term_taxonomy_id = %d LIMIT 1",
        $postId,
        $termTaxonomyId
    ));

    return (string) $value === '1';
}

function post_tag_apply_remove_relationship_raw(int $postId, int $termId, array $action): array
{
    global $wpdb;

    $validation = post_tag_apply_validate_raw_term_identity($termId, $action);
    if (!($validation['ok'] ?? false)) {
        return ['ok' => false, 'message' => $validation['message'] ?? 'Unable to validate raw term identity.'];
    }

    $ttid = (int) ($validation['ttid'] ?? 0);
    if ($ttid <= 0) {
        return ['ok' => false, 'message' => 'Unable to resolve term_taxonomy_id for raw removal.'];
    }
    $termIdToClean = $termId;
    $relationshipDescription = sprintf('%d/%d', $postId, $ttid);
    $extraTermIdsToClean = [];
    if (!post_tag_apply_raw_relationship_exists($postId, $ttid)) {
        $postLanguage = trim((string) ($action['post_language'] ?? ''));
        $sourceTrid = trim((string) ($action['source_trid'] ?? ''));
        $sibling = post_tag_apply_wpml_sibling_term_row($sourceTrid, $postLanguage);
        if (!$sibling) {
            return [
                'ok' => false,
                'message' => sprintf(
                    'Raw relationship %d/%d no longer exists and no WPML sibling was found for trid %s lang %s.',
                    $postId,
                    $ttid,
                    $sourceTrid !== '' ? $sourceTrid : '(empty)',
                    $postLanguage !== '' ? $postLanguage : '(empty)'
                ),
            ];
        }

        $siblingTtid = (int) ($sibling['term_taxonomy_id'] ?? 0);
        $siblingTermId = (int) ($sibling['term_id'] ?? 0);
        $siblingTrid = trim((string) ($sibling['trid'] ?? ''));
        $siblingLanguage = trim((string) ($sibling['language_code'] ?? ''));
        if ($siblingTtid <= 0 || $siblingTermId <= 0 || $siblingTrid !== $sourceTrid || $siblingLanguage !== $postLanguage) {
            return [
                'ok' => false,
                'message' => sprintf(
                    'Refusing sibling raw removal because sibling identity is invalid for trid %s lang %s.',
                    $sourceTrid !== '' ? $sourceTrid : '(empty)',
                    $postLanguage !== '' ? $postLanguage : '(empty)'
                ),
            ];
        }
        if (post_tag_apply_raw_relationship_exists($postId, $siblingTtid)) {
            $ttid = $siblingTtid;
            $termIdToClean = $siblingTermId;
            $relationshipDescription = sprintf(
                '%d/%d sibling term_id=%d lang=%s',
                $postId,
                $ttid,
                $siblingTermId,
                $siblingLanguage
            );
        } else {
            $relatedRows = post_tag_apply_wpml_sibling_term_rows($sourceTrid);
            $relatedWithRelationship = [];
            foreach ($relatedRows as $related) {
                $relatedTtid = (int) ($related['term_taxonomy_id'] ?? 0);
                $relatedTermId = (int) ($related['term_id'] ?? 0);
                $relatedTrid = trim((string) ($related['trid'] ?? ''));
                if ($relatedTtid <= 0 || $relatedTermId <= 0 || $relatedTrid !== $sourceTrid) {
                    continue;
                }
                if (post_tag_apply_raw_relationship_exists($postId, $relatedTtid)) {
                    $relatedWithRelationship[] = $related;
                }
            }

            if (!$relatedWithRelationship) {
                return [
                    'ok' => false,
                    'message' => sprintf(
                        'Raw relationship %d/%d no longer exists; sibling relationship %d/%d also does not exist; no related relationship found in trid %s.',
                        $postId,
                        $ttid,
                        $postId,
                        $siblingTtid,
                        $sourceTrid !== '' ? $sourceTrid : '(empty)'
                    ),
                ];
            }
            if (count($relatedWithRelationship) > 1) {
                return [
                    'ok' => false,
                    'message' => sprintf(
                        'Refusing raw removal because %d related relationships exist for post %d trid %s.',
                        count($relatedWithRelationship),
                        $postId,
                        $sourceTrid !== '' ? $sourceTrid : '(empty)'
                    ),
                ];
            }

            $related = $relatedWithRelationship[0];
            $ttid = (int) ($related['term_taxonomy_id'] ?? 0);
            $termIdToClean = (int) ($related['term_id'] ?? 0);
            $extraTermIdsToClean[] = $siblingTermId;
            $relationshipDescription = sprintf(
                '%d/%d related sibling term_id=%d lang=%s',
                $postId,
                $ttid,
                $termIdToClean,
                trim((string) ($related['language_code'] ?? ''))
            );
        }
    }

    $deleted = $wpdb->delete(
        $wpdb->term_relationships,
        [
            'object_id' => $postId,
            'term_taxonomy_id' => $ttid,
        ],
        ['%d', '%d']
    );
    if ($deleted === false) {
        return ['ok' => false, 'message' => 'wpdb delete failed during raw relationship removal.'];
    }
    if ((int) $deleted !== 1) {
        return ['ok' => false, 'message' => sprintf('Raw relationship delete affected %d rows, expected 1.', (int) $deleted)];
    }
    if (post_tag_apply_raw_relationship_exists($postId, $ttid)) {
        return ['ok' => false, 'message' => sprintf('Raw relationship %s still exists after delete.', $relationshipDescription)];
    }

    wp_update_term_count_now([$ttid], 'post_tag');
    clean_object_term_cache($postId, 'post_tag');
    clean_term_cache(array_values(array_unique(array_filter([$termIdToClean, ...$extraTermIdsToClean]))), 'post_tag');

    return [
        'ok' => true,
        'message' => sprintf('Removed raw term relationship %s after wp_remove_object_terms returned false.', $relationshipDescription),
    ];
}

function post_tag_apply_current_language(): ?string
{
    if (!has_filter('wpml_current_language')) {
        return defined('ICL_LANGUAGE_CODE') ? (string) ICL_LANGUAGE_CODE : null;
    }

    $language = apply_filters('wpml_current_language', null);
    return is_string($language) && $language !== '' ? $language : null;
}

function post_tag_apply_run_in_language(?string $languageCode, callable $callback): mixed
{
    if (!$languageCode || !has_action('wpml_switch_language')) {
        return $callback();
    }

    $previousLanguage = post_tag_apply_current_language();
    do_action('wpml_switch_language', $languageCode);

    try {
        return $callback();
    } finally {
        do_action('wpml_switch_language', $previousLanguage);
    }
}

function post_tag_apply_post_tag_count(int $postId): int
{
    $terms = wp_get_post_terms($postId, 'post_tag', ['fields' => 'ids']);
    if (is_wp_error($terms)) {
        post_tag_apply_fail($terms->get_error_message());
    }
    return count($terms);
}

function post_tag_apply_load_actions(string $inputPath): array
{
    $handle = fopen($inputPath, 'rb');
    if ($handle === false) {
        post_tag_apply_fail("Unable to open input action file: {$inputPath}");
    }
    $header = fgetcsv($handle);
    if (!is_array($header)) {
        fclose($handle);
        post_tag_apply_fail("The action file is empty: {$inputPath}");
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

function post_tag_apply_prepare_log(string $path)
{
    $directory = dirname($path);
    if (!is_dir($directory)) {
        wp_mkdir_p($directory);
    }
    $exists = file_exists($path);
    $handle = fopen($path, 'ab');
    if ($handle === false) {
        post_tag_apply_fail("Unable to open log path: {$path}");
    }
    if (!$exists) {
        fputcsv($handle, [
            'timestamp',
            'dry_run',
            'status',
            'action_id',
            'batch',
            'action_type',
            'post_id',
            'source_term_id',
            'message',
            'before_tag_count',
            'after_tag_count',
        ]);
    }
    return $handle;
}

function post_tag_apply_log_action($handle, array $payload): void
{
    fputcsv($handle, [
        gmdate('c'),
        $payload['dry_run'] ? '1' : '0',
        $payload['status'],
        $payload['action_id'],
        $payload['batch'],
        $payload['action_type'],
        $payload['post_id'],
        $payload['source_term_id'],
        $payload['message'],
        $payload['before_tag_count'],
        $payload['after_tag_count'],
    ]);
}

function post_tag_apply_relationship_exists(int $postId, int $termId): bool
{
    $result = is_object_in_term($postId, 'post_tag', [$termId]);
    if (is_wp_error($result)) {
        post_tag_apply_fail($result->get_error_message());
    }
    return (bool) $result;
}

function post_tag_apply_one(array $action, bool $dryRun, string $externalMetaKey, array $anexosSlugs, array $projectSlugs): array
{
    $postId = (int) ($action['post_id'] ?? 0);
    $termId = (int) ($action['source_term_id'] ?? 0);
    $beforeCount = $postId > 0 ? post_tag_apply_post_tag_count($postId) : 0;
    $base = [
        'ok' => false,
        'status' => 'error',
        'message' => '',
        'before_tag_count' => $beforeCount,
        'after_tag_count' => $beforeCount,
    ];

    if (($action['action_type'] ?? '') !== 'remove_tag_from_post') {
        return array_merge($base, ['message' => 'Unsupported action_type.']);
    }
    if ($postId <= 0 || $termId <= 0) {
        return array_merge($base, ['message' => 'Missing post_id or source_term_id.']);
    }

    $post = get_post($postId);
    if (!$post) {
        return array_merge($base, ['message' => 'Post not found.']);
    }
    if ((string) $post->post_status !== 'publish') {
        return array_merge($base, ['message' => 'Post is no longer published.']);
    }
    if (post_tag_apply_meta_filled($postId, $externalMetaKey)) {
        return array_merge($base, ['status' => 'blocked', 'message' => 'Post has external meta filled.']);
    }
    if (post_tag_apply_post_has_guard_tag($postId, $anexosSlugs)) {
        return array_merge($base, ['status' => 'blocked', 'message' => 'Post has anexos/attachments tag.']);
    }

    $term = get_term($termId, 'post_tag');
    if (!$term || is_wp_error($term)) {
        return array_merge($base, ['message' => 'Term not found.']);
    }
    if (post_tag_apply_term_matches_list($term, $projectSlugs)) {
        return array_merge($base, ['status' => 'blocked', 'message' => 'Term is project-protected.']);
    }
    if (!post_tag_apply_relationship_exists($postId, $termId)) {
        return array_merge($base, ['status' => 'skipped', 'message' => 'Post no longer has this tag.']);
    }

    if ($dryRun) {
        return [
            'ok' => true,
            'status' => 'dry_run',
            'message' => 'Dry-run: would remove tag from post.',
            'before_tag_count' => $beforeCount,
            'after_tag_count' => max(0, $beforeCount - 1),
        ];
    }

    $sourceLanguage = trim((string) ($action['source_lang'] ?? ''));
    $removed = post_tag_apply_run_in_language(
        $sourceLanguage !== '' ? $sourceLanguage : null,
        static function () use ($postId, $termId) {
            return wp_remove_object_terms($postId, $termId, 'post_tag');
        }
    );
    if (is_wp_error($removed)) {
        return array_merge($base, ['message' => $removed->get_error_message()]);
    }
    if ($removed === false) {
        $rawRemoved = post_tag_apply_remove_relationship_raw($postId, $termId, $action);
        if (!($rawRemoved['ok'] ?? false)) {
            return array_merge($base, [
                'message' => 'wp_remove_object_terms returned false; raw fallback failed: ' . ($rawRemoved['message'] ?? 'unknown failure'),
            ]);
        }
        $afterCount = post_tag_apply_post_tag_count($postId);
        return [
            'ok' => true,
            'status' => 'applied',
            'message' => $rawRemoved['message'] ?? 'Removed raw term relationship.',
            'before_tag_count' => $beforeCount,
            'after_tag_count' => $afterCount,
        ];
    }
    $ttid = post_tag_apply_term_taxonomy_id($termId);
    if ($ttid > 0) {
        wp_update_term_count_now([$ttid], 'post_tag');
    }
    $afterCount = post_tag_apply_post_tag_count($postId);
    return [
        'ok' => true,
        'status' => 'applied',
        'message' => 'Removed tag from post.',
        'before_tag_count' => $beforeCount,
        'after_tag_count' => $afterCount,
    ];
}

if (!function_exists('get_post')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

$args = post_tag_apply_parse_assoc_args();
$inputPath = trim((string) ($args['input'] ?? ''));
if ($inputPath === '') {
    post_tag_apply_fail('Missing input argument. Pass input=/path/to/post_tag_actions_approved.csv.');
}

$dryRun = post_tag_apply_bool($args['dry-run'] ?? true, true);
$logPath = trim((string) ($args['log'] ?? (getcwd() . '/output/post_tag_apply_log.csv')));
$batchFilter = array_filter(array_map('trim', explode(',', (string) ($args['batch'] ?? 'post_tag_remove_only'))));
$allowedStatuses = array_filter(array_map('trim', explode(',', (string) ($args['allowed-review-statuses'] ?? 'approved'))));
$postType = trim((string) ($args['post-type'] ?? 'post'));
$postStatus = trim((string) ($args['post-status'] ?? 'publish'));
$anexosSlugs = post_tag_apply_list_arg((string) ($args['anexos-slugs'] ?? ''), ['anexos', 'attachments']);
$projectSlugs = post_tag_apply_list_arg((string) ($args['project-protected-slugs'] ?? ''), [
    'special-project-alpha',
    'investigative-series-beta',
    'cross-border-project-gamma',
]);
$externalMetaKey = post_tag_apply_resolve_external_meta_key($args, $postType, $postStatus);

$actions = array_values(array_filter(
    post_tag_apply_load_actions($inputPath),
    static function (array $action) use ($batchFilter, $allowedStatuses): bool {
        if ($batchFilter && !in_array((string) ($action['batch'] ?? ''), $batchFilter, true)) {
            return false;
        }
        if ($allowedStatuses && !in_array((string) ($action['review_status'] ?? ''), $allowedStatuses, true)) {
            return false;
        }
        return true;
    }
));

$handle = post_tag_apply_prepare_log($logPath);
$counts = ['applied' => 0, 'dry_run' => 0, 'blocked' => 0, 'skipped' => 0, 'error' => 0];
foreach ($actions as $action) {
    $result = post_tag_apply_one($action, $dryRun, $externalMetaKey, $anexosSlugs, $projectSlugs);
    $status = $result['status'] ?? 'error';
    $counts[$status] = ($counts[$status] ?? 0) + 1;
    post_tag_apply_log_action($handle, [
        'dry_run' => $dryRun,
        'status' => $status,
        'action_id' => $action['action_id'] ?? '',
        'batch' => $action['batch'] ?? '',
        'action_type' => $action['action_type'] ?? '',
        'post_id' => $action['post_id'] ?? '',
        'source_term_id' => $action['source_term_id'] ?? '',
        'message' => $result['message'] ?? '',
        'before_tag_count' => $result['before_tag_count'] ?? '',
        'after_tag_count' => $result['after_tag_count'] ?? '',
    ]);
}
fclose($handle);

post_tag_apply_log_message(sprintf(
    'Processed %d actions: applied=%d dry_run=%d blocked=%d skipped=%d error=%d. Log: %s',
    count($actions),
    (int) ($counts['applied'] ?? 0),
    (int) ($counts['dry_run'] ?? 0),
    (int) ($counts['blocked'] ?? 0),
    (int) ($counts['skipped'] ?? 0),
    (int) ($counts['error'] ?? 0),
    $logPath
));
