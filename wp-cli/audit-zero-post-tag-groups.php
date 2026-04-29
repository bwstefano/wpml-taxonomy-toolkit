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

function tag_cleanup_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function tag_cleanup_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function tag_cleanup_exit_error(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::error($message);
    }

    fwrite(STDERR, $message . PHP_EOL);
    exit(1);
}

function tag_cleanup_write_csv(string $path, array $fields, array $rows): void
{
    $directory = dirname($path);
    if (!is_dir($directory)) {
        wp_mkdir_p($directory);
    }

    $handle = fopen($path, 'wb');
    if ($handle === false) {
        tag_cleanup_exit_error("Unable to open CSV output: {$path}");
    }

    fputcsv($handle, $fields);
    foreach ($rows as $row) {
        $out = [];
        foreach ($fields as $field) {
            $out[] = $row[$field] ?? '';
        }
        fputcsv($handle, $out);
    }
    fclose($handle);
}

function tag_cleanup_split_csv_arg(string $value): array
{
    $parts = array_map('trim', explode(',', $value));
    return array_values(array_filter($parts, static fn($part) => $part !== ''));
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

global $wpdb;

$args = tag_cleanup_parse_assoc_args();
$taxonomy = (string) ($args['taxonomy'] ?? 'post_tag');
if ($taxonomy !== 'post_tag') {
    tag_cleanup_exit_error('This audit currently supports only post_tag.');
}

$requiredLanguages = tag_cleanup_split_csv_arg((string) ($args['required-languages'] ?? 'en,es,pt'));
sort($requiredLanguages);
$cleanupOrphans = tag_cleanup_bool($args['cleanup-orphans'] ?? false);

$roundDefault = getcwd();
$orphanOutput = (string) ($args['orphan-output'] ?? "{$roundDefault}/zero_post_tag_orphan_relationships.csv");
$candidatesOutput = (string) ($args['candidates-output'] ?? "{$roundDefault}/zero_post_tag_group_candidates.csv");
$actionsOutput = (string) ($args['actions-output'] ?? "{$roundDefault}/zero_post_tag_group_delete_actions.csv");
$skippedOutput = (string) ($args['skipped-output'] ?? "{$roundDefault}/zero_post_tag_group_skipped.csv");
$summaryOutput = (string) ($args['summary-output'] ?? "{$roundDefault}/zero_post_tag_group_audit_summary.json");

$translationsTable = $wpdb->prefix . 'icl_translations';
$tableExists = $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $translationsTable));
if ($tableExists !== $translationsTable) {
    tag_cleanup_exit_error("WPML translations table not found: {$translationsTable}");
}

$wpdb->query('SET SESSION group_concat_max_len = 1000000');

$orphanSql = "
    SELECT
        CAST(rel.object_id AS CHAR) AS object_id,
        CAST(tt.term_taxonomy_id AS CHAR) AS term_taxonomy_id,
        CAST(t.term_id AS CHAR) AS term_id,
        t.name,
        t.slug,
        CAST(tt.count AS CHAR) AS stored_count,
        COALESCE(CAST(icl.trid AS CHAR), '') AS trid,
        COALESCE(icl.language_code, '') AS language_code
    FROM {$wpdb->term_relationships} rel
    INNER JOIN {$wpdb->term_taxonomy} tt
        ON tt.term_taxonomy_id = rel.term_taxonomy_id
        AND tt.taxonomy = %s
    INNER JOIN {$wpdb->terms} t
        ON t.term_id = tt.term_id
    LEFT JOIN {$wpdb->posts} p
        ON p.ID = rel.object_id
    LEFT JOIN {$translationsTable} icl
        ON icl.element_id = tt.term_taxonomy_id
        AND icl.element_type = 'tax_post_tag'
    WHERE p.ID IS NULL
    ORDER BY tt.term_taxonomy_id, rel.object_id
";
$orphanRows = $wpdb->get_results($wpdb->prepare($orphanSql, $taxonomy), ARRAY_A);
if (!is_array($orphanRows)) {
    tag_cleanup_exit_error('Failed to query orphan tag relationships.');
}

tag_cleanup_write_csv(
    $orphanOutput,
    ['object_id', 'term_taxonomy_id', 'term_id', 'name', 'slug', 'stored_count', 'trid', 'language_code'],
    $orphanRows
);

$orphanRelationshipsDeleted = 0;
if ($cleanupOrphans && count($orphanRows) > 0) {
    $affectedTtids = array_values(array_unique(array_map(
        static fn($row) => (int) ($row['term_taxonomy_id'] ?? 0),
        $orphanRows
    )));
    $affectedTtids = array_values(array_filter($affectedTtids, static fn($ttid) => $ttid > 0));

    $deleteSql = "
        DELETE rel
        FROM {$wpdb->term_relationships} rel
        INNER JOIN {$wpdb->term_taxonomy} tt
            ON tt.term_taxonomy_id = rel.term_taxonomy_id
            AND tt.taxonomy = %s
        LEFT JOIN {$wpdb->posts} p
            ON p.ID = rel.object_id
        WHERE p.ID IS NULL
    ";
    $deleted = $wpdb->query($wpdb->prepare($deleteSql, $taxonomy));
    if ($deleted === false) {
        tag_cleanup_exit_error('Failed to delete orphan tag relationships: ' . $wpdb->last_error);
    }
    $orphanRelationshipsDeleted = (int) $deleted;

    if ($affectedTtids) {
        wp_update_term_count_now($affectedTtids, $taxonomy);
    }
}

$rowSql = "
    SELECT
        COALESCE(CAST(icl.trid AS CHAR), '') AS trid,
        COALESCE(icl.language_code, '') AS language_code,
        COALESCE(icl.source_language_code, '') AS source_language_code,
        CAST(t.term_id AS CHAR) AS term_id,
        CAST(tt.term_taxonomy_id AS CHAR) AS term_taxonomy_id,
        t.name,
        t.slug,
        CAST(tt.count AS CHAR) AS stored_count,
        CAST(COUNT(DISTINCT rel.object_id) AS CHAR) AS raw_relationship_count,
        CAST(COUNT(DISTINCT CASE WHEN p.ID IS NULL AND rel.object_id IS NOT NULL THEN rel.object_id END) AS CHAR) AS orphan_relationship_count,
        CAST(COUNT(DISTINCT CASE WHEN p.ID IS NOT NULL AND p.post_type NOT IN ('revision', 'nav_menu_item') THEN rel.object_id END) AS CHAR) AS valid_post_relationship_count,
        COALESCE(GROUP_CONCAT(DISTINCT CASE WHEN p.ID IS NOT NULL AND p.post_type NOT IN ('revision', 'nav_menu_item') THEN CAST(rel.object_id AS CHAR) END ORDER BY rel.object_id SEPARATOR '|'), '') AS valid_object_ids,
        COALESCE(GROUP_CONCAT(DISTINCT CASE WHEN p.ID IS NOT NULL AND p.post_type NOT IN ('revision', 'nav_menu_item') THEN p.post_status END ORDER BY p.post_status SEPARATOR '|'), '') AS valid_post_statuses,
        COALESCE(GROUP_CONCAT(DISTINCT CASE WHEN p.ID IS NULL AND rel.object_id IS NOT NULL THEN CAST(rel.object_id AS CHAR) END ORDER BY rel.object_id SEPARATOR '|'), '') AS orphan_object_ids
    FROM {$wpdb->term_taxonomy} tt
    INNER JOIN {$wpdb->terms} t
        ON t.term_id = tt.term_id
    LEFT JOIN {$translationsTable} icl
        ON icl.element_id = tt.term_taxonomy_id
        AND icl.element_type = 'tax_post_tag'
    LEFT JOIN {$wpdb->term_relationships} rel
        ON rel.term_taxonomy_id = tt.term_taxonomy_id
    LEFT JOIN {$wpdb->posts} p
        ON p.ID = rel.object_id
    WHERE tt.taxonomy = %s
    GROUP BY
        icl.trid,
        icl.language_code,
        icl.source_language_code,
        t.term_id,
        tt.term_taxonomy_id,
        t.name,
        t.slug,
        tt.count
    ORDER BY icl.trid, icl.language_code, t.term_id
";
$rows = $wpdb->get_results($wpdb->prepare($rowSql, $taxonomy), ARRAY_A);
if (!is_array($rows)) {
    tag_cleanup_exit_error('Failed to query tag groups.');
}

$groups = [];
foreach ($rows as $row) {
    $trid = trim((string) ($row['trid'] ?? ''));
    $key = $trid !== '' ? "trid:{$trid}" : 'unassigned:' . (string) ($row['term_taxonomy_id'] ?? '');
    if (!isset($groups[$key])) {
        $groups[$key] = [];
    }
    $groups[$key][] = $row;
}

$candidateRows = [];
$actionRows = [];
$skippedRows = [];
$candidateGroups = 0;

foreach ($groups as $groupKey => $groupRows) {
    $languages = [];
    $rawTotal = 0;
    $orphanTotal = 0;
    $validTotal = 0;
    $storedTotal = 0;
    $missingIdentity = false;
    $trid = '';

    foreach ($groupRows as $row) {
        $rowTrid = trim((string) ($row['trid'] ?? ''));
        $language = trim((string) ($row['language_code'] ?? ''));
        if ($rowTrid !== '') {
            $trid = $rowTrid;
        }
        if ($language !== '') {
            $languages[$language] = true;
        }
        if ($rowTrid === '' || $language === '' || trim((string) ($row['term_taxonomy_id'] ?? '')) === '') {
            $missingIdentity = true;
        }
        $rawTotal += (int) ($row['raw_relationship_count'] ?? 0);
        $orphanTotal += (int) ($row['orphan_relationship_count'] ?? 0);
        $validTotal += (int) ($row['valid_post_relationship_count'] ?? 0);
        $storedTotal += (int) ($row['stored_count'] ?? 0);
    }

    $languageList = array_keys($languages);
    sort($languageList);
    $missingRequired = array_values(array_diff($requiredLanguages, $languageList));
    $hasAllRequired = count($missingRequired) === 0;
    $isCandidate = $trid !== ''
        && !$missingIdentity
        && $hasAllRequired
        && $rawTotal === 0
        && $orphanTotal === 0
        && $validTotal === 0;

    if ($isCandidate) {
        $candidateGroups++;
        foreach ($groupRows as $row) {
            $candidateRows[] = [
                'trid' => $trid,
                'language_code' => $row['language_code'] ?? '',
                'term_id' => $row['term_id'] ?? '',
                'term_taxonomy_id' => $row['term_taxonomy_id'] ?? '',
                'name' => $row['name'] ?? '',
                'slug' => $row['slug'] ?? '',
                'stored_count' => $row['stored_count'] ?? '0',
                'raw_relationship_count' => $row['raw_relationship_count'] ?? '0',
                'valid_post_relationship_count' => $row['valid_post_relationship_count'] ?? '0',
                'group_languages' => implode('|', $languageList),
                'required_languages' => implode('|', $requiredLanguages),
                'group_raw_relationship_count' => (string) $rawTotal,
                'group_valid_post_relationship_count' => (string) $validTotal,
            ];
            $actionRows[] = [
                'action_id' => sprintf(
                    'final-zero-trid-%s-%s-%s-delete',
                    $trid,
                    (string) ($row['language_code'] ?? 'unknown'),
                    (string) ($row['term_id'] ?? '')
                ),
                'batch' => 'delete_unused',
                'action_type' => 'delete',
                'risk' => 'low',
                'source_term_id' => $row['term_id'] ?? '',
                'source_ttid' => $row['term_taxonomy_id'] ?? '',
                'source_trid' => $trid,
                'source_lang' => $row['language_code'] ?? '',
                'target_cluster' => '',
                'target_term_id' => '',
                'target_ttid' => '',
                'target_trid' => '',
                'target_lang' => '',
                'target_name' => '',
                'target_slug' => '',
                'target_count' => '',
                'new_name' => '',
                'new_slug' => '',
                'reason' => 'Final zero-post cleanup: every term in this WPML trid has zero raw term relationships after orphan relationship audit, and the required languages are present.',
                'confidence' => '0.99',
                'review_status' => 'approved',
                'flags' => 'final_zero_post_trid_group|all_required_languages_zero|post_relationship_audit',
                'current_name' => $row['name'] ?? '',
                'current_slug' => $row['slug'] ?? '',
                'current_count' => '0',
            ];
        }
        continue;
    }

    if ($rawTotal === 0 || $validTotal === 0 || $orphanTotal > 0) {
        $reason = [];
        if ($trid === '') {
            $reason[] = 'missing_trid';
        }
        if ($missingIdentity) {
            $reason[] = 'missing_wpml_identity';
        }
        if (!$hasAllRequired) {
            $reason[] = 'missing_required_languages:' . implode('|', $missingRequired);
        }
        if ($rawTotal !== 0) {
            $reason[] = 'has_raw_relationships';
        }
        if ($orphanTotal !== 0) {
            $reason[] = 'has_orphan_relationships';
        }
        if ($validTotal !== 0) {
            $reason[] = 'has_valid_post_relationships';
        }
        foreach ($groupRows as $row) {
            $skippedRows[] = [
                'trid' => $trid,
                'language_code' => $row['language_code'] ?? '',
                'term_id' => $row['term_id'] ?? '',
                'term_taxonomy_id' => $row['term_taxonomy_id'] ?? '',
                'name' => $row['name'] ?? '',
                'slug' => $row['slug'] ?? '',
                'stored_count' => $row['stored_count'] ?? '0',
                'raw_relationship_count' => $row['raw_relationship_count'] ?? '0',
                'valid_post_relationship_count' => $row['valid_post_relationship_count'] ?? '0',
                'orphan_relationship_count' => $row['orphan_relationship_count'] ?? '0',
                'group_languages' => implode('|', $languageList),
                'required_languages' => implode('|', $requiredLanguages),
                'skip_reason' => implode(';', $reason),
            ];
        }
    }
}

tag_cleanup_write_csv(
    $candidatesOutput,
    [
        'trid',
        'language_code',
        'term_id',
        'term_taxonomy_id',
        'name',
        'slug',
        'stored_count',
        'raw_relationship_count',
        'valid_post_relationship_count',
        'group_languages',
        'required_languages',
        'group_raw_relationship_count',
        'group_valid_post_relationship_count',
    ],
    $candidateRows
);

tag_cleanup_write_csv(
    $actionsOutput,
    [
        'action_id',
        'batch',
        'action_type',
        'risk',
        'source_term_id',
        'source_ttid',
        'source_trid',
        'source_lang',
        'target_cluster',
        'target_term_id',
        'target_ttid',
        'target_trid',
        'target_lang',
        'target_name',
        'target_slug',
        'target_count',
        'new_name',
        'new_slug',
        'reason',
        'confidence',
        'review_status',
        'flags',
        'current_name',
        'current_slug',
        'current_count',
    ],
    $actionRows
);

tag_cleanup_write_csv(
    $skippedOutput,
    [
        'trid',
        'language_code',
        'term_id',
        'term_taxonomy_id',
        'name',
        'slug',
        'stored_count',
        'raw_relationship_count',
        'valid_post_relationship_count',
        'orphan_relationship_count',
        'group_languages',
        'required_languages',
        'skip_reason',
    ],
    $skippedRows
);

$summary = [
    'taxonomy' => $taxonomy,
    'required_languages' => $requiredLanguages,
    'cleanup_orphans' => $cleanupOrphans,
    'orphan_relationships_before' => count($orphanRows),
    'orphan_relationships_deleted' => $orphanRelationshipsDeleted,
    'groups_scanned' => count($groups),
    'candidate_zero_post_groups' => $candidateGroups,
    'candidate_delete_actions' => count($actionRows),
    'skipped_rows_written' => count($skippedRows),
    'orphan_output' => $orphanOutput,
    'candidates_output' => $candidatesOutput,
    'actions_output' => $actionsOutput,
    'skipped_output' => $skippedOutput,
];

$summaryDirectory = dirname($summaryOutput);
if (!is_dir($summaryDirectory)) {
    wp_mkdir_p($summaryDirectory);
}
file_put_contents(
    $summaryOutput,
    json_encode($summary, JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE) . PHP_EOL
);

tag_cleanup_log(sprintf(
    'Orphan relationships before=%d deleted=%d. Candidate zero-post groups=%d, delete actions=%d.',
    count($orphanRows),
    $orphanRelationshipsDeleted,
    $candidateGroups,
    count($actionRows)
));

