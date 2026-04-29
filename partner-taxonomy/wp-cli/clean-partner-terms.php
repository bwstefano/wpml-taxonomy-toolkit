<?php
/**
 * Clear partner term descriptions and delete unused WPML partner groups.
 *
 * "Unused" means no direct relationship to posts in any sibling term in the
 * WPML group. Empty translations are preserved when any sibling in the group
 * has at least one linked post.
 *
 * Usage:
 *   wp --url=https://example.org eval-file clean-partner-terms.php -- \
 *     dry-run=1 \
 *     batch=descriptions,delete-unused \
 *     log=~/media_partners_unification/output/partner_terms_cleanup_dry_run.csv
 *
 * Optional args:
 *   post-types=post          Comma-separated post types to count.
 *   post-statuses=any        Comma-separated statuses, or "any".
 *   delete-with-children=1   Default 1. When 0, unused groups that have child
 *                            terms are logged but not deleted.
 */

function mpu_clean_parse_args(): array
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

function mpu_clean_bool($value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function mpu_clean_csv_list(string $value): array
{
    return array_values(array_filter(array_map(static function ($item): string {
        return trim((string) $item);
    }, explode(',', $value))));
}

function mpu_clean_log_open(string $path)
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
        'batch',
        'status',
        'group_key',
        'trid',
        'term_id',
        'ttid',
        'language',
        'name',
        'slug',
        'group_post_count',
        'term_post_count',
        'child_count',
        'message',
    ]);

    return $handle;
}

function mpu_clean_log($handle, bool $dryRun, string $batch, string $status, array $context = []): void
{
    if (!$handle) {
        return;
    }

    fputcsv($handle, [
        gmdate('c'),
        $dryRun ? '1' : '0',
        $batch,
        $status,
        (string) ($context['group_key'] ?? ''),
        (string) ($context['trid'] ?? ''),
        (string) ($context['term_id'] ?? ''),
        (string) ($context['ttid'] ?? ''),
        (string) ($context['language'] ?? ''),
        (string) ($context['name'] ?? ''),
        (string) ($context['slug'] ?? ''),
        (string) ($context['group_post_count'] ?? ''),
        (string) ($context['term_post_count'] ?? ''),
        (string) ($context['child_count'] ?? ''),
        (string) ($context['message'] ?? ''),
    ]);
}

function mpu_clean_wpml_table_exists(): bool
{
    global $wpdb;

    $table = $wpdb->prefix . 'icl_translations';
    return $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $table)) === $table;
}

function mpu_clean_element_type(): string
{
    $elementType = apply_filters('wpml_element_type', 'partner');
    return $elementType === 'partner' ? 'tax_partner' : (string) $elementType;
}

function mpu_clean_placeholders(array $items): string
{
    return implode(',', array_fill(0, count($items), '%s'));
}

function mpu_clean_terms(): array
{
    global $wpdb;

    $wpmlSelect = "'' AS trid, '' AS language_code, '' AS source_language_code";
    $wpmlJoin = '';
    if (mpu_clean_wpml_table_exists()) {
        $translationsTable = $wpdb->prefix . 'icl_translations';
        $wpmlSelect = 'tr.trid, tr.language_code, tr.source_language_code';
        $wpmlJoin = $wpdb->prepare(
            "LEFT JOIN {$translationsTable} tr
                ON tr.element_id = tt.term_taxonomy_id
               AND tr.element_type = %s",
            mpu_clean_element_type()
        );
    }

    $rows = $wpdb->get_results(
        "SELECT
            t.term_id,
            t.name,
            t.slug,
            tt.term_taxonomy_id,
            tt.parent,
            tt.description,
            tt.count,
            {$wpmlSelect}
         FROM {$wpdb->terms} t
         JOIN {$wpdb->term_taxonomy} tt
           ON tt.term_id = t.term_id
         {$wpmlJoin}
         WHERE tt.taxonomy = 'partner'
         ORDER BY t.name, t.term_id",
        ARRAY_A
    );

    return is_array($rows) ? $rows : [];
}

function mpu_clean_child_count(int $termId): int
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(*)
           FROM {$wpdb->term_taxonomy}
          WHERE taxonomy = %s
            AND parent = %d",
        'partner',
        $termId
    ));
}

function mpu_clean_post_count_for_ttid(int $ttid, array $postTypes, array $postStatuses): int
{
    global $wpdb;

    if (!$postTypes) {
        $postTypes = ['post'];
    }

    $typePlaceholders = mpu_clean_placeholders($postTypes);
    $params = array_merge([$ttid], $postTypes);
    $statusSql = '';

    if ($postStatuses && !in_array('any', array_map('strtolower', $postStatuses), true)) {
        $statusPlaceholders = mpu_clean_placeholders($postStatuses);
        $statusSql = " AND p.post_status IN ({$statusPlaceholders})";
        $params = array_merge($params, $postStatuses);
    }

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(DISTINCT p.ID)
           FROM {$wpdb->term_relationships} rel
           JOIN {$wpdb->posts} p
             ON p.ID = rel.object_id
          WHERE rel.term_taxonomy_id = %d
            AND p.post_type IN ({$typePlaceholders})
            {$statusSql}",
        $params
    ));
}

function mpu_clean_group_terms(array $terms): array
{
    $groups = [];
    foreach ($terms as $term) {
        $trid = trim((string) ($term['trid'] ?? ''));
        $key = $trid !== '' ? 'trid:' . $trid : 'term:' . (string) $term['term_id'];
        $groups[$key][] = $term;
    }

    return $groups;
}

function mpu_clean_delete_order(array $terms): array
{
    usort($terms, static function (array $a, array $b): int {
        $aIsOriginal = trim((string) ($a['source_language_code'] ?? '')) === '';
        $bIsOriginal = trim((string) ($b['source_language_code'] ?? '')) === '';
        if ($aIsOriginal !== $bIsOriginal) {
            return $aIsOriginal ? 1 : -1;
        }

        return (int) $b['term_id'] <=> (int) $a['term_id'];
    });

    return $terms;
}

function mpu_clean_switch_language(?string $language): void
{
    do_action('wpml_switch_language', $language);
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

if (!taxonomy_exists('partner')) {
    fwrite(STDERR, "Taxonomy not registered: partner\n");
    exit(1);
}

$args = mpu_clean_parse_args();
$dryRun = !isset($args['dry-run']) || !in_array(strtolower((string) $args['dry-run']), ['0', 'false', 'no'], true);
$batch = mpu_clean_csv_list((string) ($args['batch'] ?? 'descriptions,delete-unused'));
$logPath = (string) ($args['log'] ?? '');
$postTypes = mpu_clean_csv_list((string) ($args['post-types'] ?? 'post'));
$postStatuses = mpu_clean_csv_list((string) ($args['post-statuses'] ?? 'any'));
$deleteWithChildren = !isset($args['delete-with-children']) || mpu_clean_bool($args['delete-with-children']);
$logHandle = mpu_clean_log_open($logPath);
$terms = mpu_clean_terms();

$summary = [
    'dry_run' => $dryRun ? 1 : 0,
    'terms_seen' => count($terms),
    'descriptions_nonempty' => 0,
    'descriptions_cleared' => 0,
    'unused_groups' => 0,
    'kept_groups_with_posts' => 0,
    'skipped_groups_with_children' => 0,
    'would_delete_terms' => 0,
    'deleted_terms' => 0,
    'failures' => 0,
    'post_types' => implode(',', $postTypes),
    'post_statuses' => implode(',', $postStatuses),
    'delete_with_children' => $deleteWithChildren ? 1 : 0,
    'log' => $logPath,
];

if (in_array('descriptions', $batch, true)) {
    global $wpdb;

    foreach ($terms as $term) {
        $description = (string) ($term['description'] ?? '');
        if ($description === '') {
            continue;
        }

        $summary['descriptions_nonempty']++;
        if ($dryRun) {
            mpu_clean_log($logHandle, $dryRun, 'descriptions', 'would_clear_description', [
                'term_id' => (int) $term['term_id'],
                'ttid' => (int) $term['term_taxonomy_id'],
                'language' => (string) ($term['language_code'] ?? ''),
                'name' => (string) $term['name'],
                'slug' => (string) $term['slug'],
                'message' => 'Would clear term_taxonomy.description.',
            ]);
            continue;
        }

        $updated = $wpdb->update(
            $wpdb->term_taxonomy,
            ['description' => ''],
            ['term_taxonomy_id' => (int) $term['term_taxonomy_id']],
            ['%s'],
            ['%d']
        );

        if ($updated === false) {
            $summary['failures']++;
            mpu_clean_log($logHandle, $dryRun, 'descriptions', 'failure', [
                'term_id' => (int) $term['term_id'],
                'ttid' => (int) $term['term_taxonomy_id'],
                'language' => (string) ($term['language_code'] ?? ''),
                'name' => (string) $term['name'],
                'slug' => (string) $term['slug'],
                'message' => 'Failed to clear description.',
            ]);
            continue;
        }

        clean_term_cache([(int) $term['term_id']], 'partner');
        $summary['descriptions_cleared']++;
        mpu_clean_log($logHandle, $dryRun, 'descriptions', 'cleared_description', [
            'term_id' => (int) $term['term_id'],
            'ttid' => (int) $term['term_taxonomy_id'],
            'language' => (string) ($term['language_code'] ?? ''),
            'name' => (string) $term['name'],
            'slug' => (string) $term['slug'],
            'message' => 'Cleared term_taxonomy.description.',
        ]);
    }
}

if (in_array('delete-unused', $batch, true)) {
    $groups = mpu_clean_group_terms($terms);

    foreach ($groups as $groupKey => $groupTerms) {
        $termPostCounts = [];
        $groupPostCount = 0;
        $childCount = 0;
        $trid = '';

        foreach ($groupTerms as $term) {
            $ttid = (int) $term['term_taxonomy_id'];
            $postCount = mpu_clean_post_count_for_ttid($ttid, $postTypes, $postStatuses);
            $termPostCounts[(string) $term['term_id']] = $postCount;
            $groupPostCount += $postCount;
            $childCount += mpu_clean_child_count((int) $term['term_id']);
            if ($trid === '' && trim((string) ($term['trid'] ?? '')) !== '') {
                $trid = (string) $term['trid'];
            }
        }

        if ($groupPostCount > 0) {
            $summary['kept_groups_with_posts']++;
            foreach ($groupTerms as $term) {
                mpu_clean_log($logHandle, $dryRun, 'delete-unused', 'kept_group_has_posts', [
                    'group_key' => $groupKey,
                    'trid' => $trid,
                    'term_id' => (int) $term['term_id'],
                    'ttid' => (int) $term['term_taxonomy_id'],
                    'language' => (string) ($term['language_code'] ?? ''),
                    'name' => (string) $term['name'],
                    'slug' => (string) $term['slug'],
                    'group_post_count' => $groupPostCount,
                    'term_post_count' => $termPostCounts[(string) $term['term_id']] ?? 0,
                    'child_count' => $childCount,
                    'message' => 'Kept all siblings because the WPML group has linked posts.',
                ]);
            }
            continue;
        }

        if ($childCount > 0 && !$deleteWithChildren) {
            $summary['skipped_groups_with_children']++;
            foreach ($groupTerms as $term) {
                mpu_clean_log($logHandle, $dryRun, 'delete-unused', 'skipped_unused_group_has_children', [
                    'group_key' => $groupKey,
                    'trid' => $trid,
                    'term_id' => (int) $term['term_id'],
                    'ttid' => (int) $term['term_taxonomy_id'],
                    'language' => (string) ($term['language_code'] ?? ''),
                    'name' => (string) $term['name'],
                    'slug' => (string) $term['slug'],
                    'group_post_count' => $groupPostCount,
                    'term_post_count' => 0,
                    'child_count' => $childCount,
                    'message' => 'Skipped unused group because it has child terms and delete-with-children=0.',
                ]);
            }
            continue;
        }

        $summary['unused_groups']++;
        foreach (mpu_clean_delete_order($groupTerms) as $term) {
            if ($dryRun) {
                $summary['would_delete_terms']++;
                mpu_clean_log($logHandle, $dryRun, 'delete-unused', 'would_delete_unused_term', [
                    'group_key' => $groupKey,
                    'trid' => $trid,
                    'term_id' => (int) $term['term_id'],
                    'ttid' => (int) $term['term_taxonomy_id'],
                    'language' => (string) ($term['language_code'] ?? ''),
                    'name' => (string) $term['name'],
                    'slug' => (string) $term['slug'],
                    'group_post_count' => $groupPostCount,
                    'term_post_count' => 0,
                    'child_count' => $childCount,
                    'message' => 'Would delete unused WPML sibling term.',
                ]);
                continue;
            }

            $language = trim((string) ($term['language_code'] ?? ''));
            mpu_clean_switch_language($language !== '' ? $language : null);
            $deleted = wp_delete_term((int) $term['term_id'], 'partner');
            mpu_clean_switch_language(null);

            if (is_wp_error($deleted) || $deleted === false) {
                $summary['failures']++;
                mpu_clean_log($logHandle, $dryRun, 'delete-unused', 'failure', [
                    'group_key' => $groupKey,
                    'trid' => $trid,
                    'term_id' => (int) $term['term_id'],
                    'ttid' => (int) $term['term_taxonomy_id'],
                    'language' => $language,
                    'name' => (string) $term['name'],
                    'slug' => (string) $term['slug'],
                    'group_post_count' => $groupPostCount,
                    'term_post_count' => 0,
                    'child_count' => $childCount,
                    'message' => is_wp_error($deleted) ? $deleted->get_error_message() : 'wp_delete_term returned false.',
                ]);
                continue;
            }

            $summary['deleted_terms']++;
            mpu_clean_log($logHandle, $dryRun, 'delete-unused', 'deleted_unused_term', [
                'group_key' => $groupKey,
                'trid' => $trid,
                'term_id' => (int) $term['term_id'],
                'ttid' => (int) $term['term_taxonomy_id'],
                'language' => $language,
                'name' => (string) $term['name'],
                'slug' => (string) $term['slug'],
                'group_post_count' => $groupPostCount,
                'term_post_count' => 0,
                'child_count' => $childCount,
                'message' => 'Deleted unused WPML sibling term.',
            ]);
        }
    }
}

if ($logHandle) {
    fclose($logHandle);
}

if (class_exists('WP_CLI')) {
    WP_CLI::log('Partner term cleanup summary: ' . wp_json_encode($summary));
} else {
    fwrite(STDOUT, 'Partner term cleanup summary: ' . json_encode($summary) . PHP_EOL);
}

if ((int) $summary['failures'] > 0) {
    exit(1);
}
