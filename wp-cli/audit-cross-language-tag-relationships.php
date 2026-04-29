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

if (!function_exists('get_post')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

global $wpdb;

$args = tag_cleanup_parse_assoc_args();
$taxonomy = (string) ($args['taxonomy'] ?? 'post_tag');
if ($taxonomy !== 'post_tag') {
    tag_cleanup_exit_error('This audit currently supports only post_tag.');
}

$postStatus = (string) ($args['post-status'] ?? 'publish');
$postType = (string) ($args['post-type'] ?? 'post');
$roundDefault = getcwd();
$relationshipsOutput = (string) ($args['relationships-output'] ?? "{$roundDefault}/cross_language_tag_relationships.csv");
$actionsOutput = (string) ($args['actions-output'] ?? "{$roundDefault}/cross_language_tag_realign_actions.csv");
$skippedOutput = (string) ($args['skipped-output'] ?? "{$roundDefault}/cross_language_tag_realign_skipped.csv");
$summaryOutput = (string) ($args['summary-output'] ?? "{$roundDefault}/cross_language_tag_relationships_summary.json");

$translationsTable = $wpdb->prefix . 'icl_translations';
$tableExists = $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $translationsTable));
if ($tableExists !== $translationsTable) {
    tag_cleanup_exit_error("WPML translations table not found: {$translationsTable}");
}

$sql = "
    SELECT
        CAST(rel.object_id AS CHAR) AS object_id,
        p.post_title,
        p.post_type,
        p.post_status,
        post_icl.language_code AS post_lang,
        CAST(source_t.term_id AS CHAR) AS source_term_id,
        CAST(source_tt.term_taxonomy_id AS CHAR) AS source_ttid,
        source_t.name AS source_name,
        source_t.slug AS source_slug,
        CAST(source_tt.count AS CHAR) AS source_count,
        source_icl.language_code AS source_lang,
        CAST(source_icl.trid AS CHAR) AS source_trid,
        CAST(target_t.term_id AS CHAR) AS target_term_id,
        CAST(target_tt.term_taxonomy_id AS CHAR) AS target_ttid,
        target_t.name AS target_name,
        target_t.slug AS target_slug,
        CAST(target_tt.count AS CHAR) AS target_count,
        target_icl.language_code AS target_lang,
        CAST(target_icl.trid AS CHAR) AS target_trid
    FROM {$wpdb->term_relationships} rel
    INNER JOIN {$wpdb->term_taxonomy} source_tt
        ON source_tt.term_taxonomy_id = rel.term_taxonomy_id
        AND source_tt.taxonomy = %s
    INNER JOIN {$wpdb->terms} source_t
        ON source_t.term_id = source_tt.term_id
    INNER JOIN {$wpdb->posts} p
        ON p.ID = rel.object_id
        AND p.post_type = %s
        AND p.post_status = %s
    INNER JOIN {$translationsTable} post_icl
        ON post_icl.element_id = p.ID
        AND post_icl.element_type = CONCAT('post_', p.post_type)
    INNER JOIN {$translationsTable} source_icl
        ON source_icl.element_id = source_tt.term_taxonomy_id
        AND source_icl.element_type = 'tax_post_tag'
    LEFT JOIN {$translationsTable} target_icl
        ON target_icl.trid = source_icl.trid
        AND target_icl.language_code = CASE
            WHEN post_icl.language_code = 'pt-pt' THEN 'pt'
            ELSE post_icl.language_code
        END
        AND target_icl.element_type = 'tax_post_tag'
    LEFT JOIN {$wpdb->term_taxonomy} target_tt
        ON target_tt.term_taxonomy_id = target_icl.element_id
        AND target_tt.taxonomy = %s
    LEFT JOIN {$wpdb->terms} target_t
        ON target_t.term_id = target_tt.term_id
    WHERE post_icl.language_code IS NOT NULL
      AND source_icl.language_code IS NOT NULL
      AND post_icl.language_code <> source_icl.language_code
    ORDER BY source_icl.trid, source_icl.language_code, source_t.term_id, rel.object_id
";

$rows = $wpdb->get_results($wpdb->prepare($sql, $taxonomy, $postType, $postStatus, $taxonomy), ARRAY_A);
if (!is_array($rows)) {
    tag_cleanup_exit_error('Failed to query cross-language tag relationships.');
}

$relationshipRows = [];
$skippedRows = [];
$sources = [];
$relationshipsWithTarget = 0;

foreach ($rows as $row) {
    $hasTarget = (int) ($row['target_term_id'] ?? 0) > 0
        && (string) ($row['target_trid'] ?? '') === (string) ($row['source_trid'] ?? '');
    $out = [
        'object_id' => $row['object_id'] ?? '',
        'post_title' => $row['post_title'] ?? '',
        'post_type' => $row['post_type'] ?? '',
        'post_status' => $row['post_status'] ?? '',
        'post_lang' => $row['post_lang'] ?? '',
        'source_term_id' => $row['source_term_id'] ?? '',
        'source_ttid' => $row['source_ttid'] ?? '',
        'source_trid' => $row['source_trid'] ?? '',
        'source_lang' => $row['source_lang'] ?? '',
        'source_name' => $row['source_name'] ?? '',
        'source_slug' => $row['source_slug'] ?? '',
        'source_count' => $row['source_count'] ?? '',
        'target_term_id' => $row['target_term_id'] ?? '',
        'target_ttid' => $row['target_ttid'] ?? '',
        'target_trid' => $row['target_trid'] ?? '',
        'target_lang' => $row['target_lang'] ?? '',
        'target_name' => $row['target_name'] ?? '',
        'target_slug' => $row['target_slug'] ?? '',
        'target_count' => $row['target_count'] ?? '',
        'status' => $hasTarget ? 'ready' : 'missing_target',
    ];
    $relationshipRows[] = $out;

    if (!$hasTarget) {
        $skippedRows[] = $out + ['skip_reason' => 'No sibling tag exists in the post language for this tag trid.'];
        continue;
    }

    $relationshipsWithTarget++;
    $sourceKey = (string) ($row['source_term_id'] ?? '');
    if ($sourceKey === '') {
        continue;
    }
    if (!isset($sources[$sourceKey])) {
        $sources[$sourceKey] = [
            'source_term_id' => $row['source_term_id'] ?? '',
            'source_ttid' => $row['source_ttid'] ?? '',
            'source_trid' => $row['source_trid'] ?? '',
            'source_lang' => $row['source_lang'] ?? '',
            'source_name' => $row['source_name'] ?? '',
            'source_slug' => $row['source_slug'] ?? '',
            'source_count' => $row['source_count'] ?? '',
            'object_ids' => [],
            'target_langs' => [],
            'target_terms' => [],
        ];
    }
    $sources[$sourceKey]['object_ids'][] = (string) ($row['object_id'] ?? '');
    $targetLang = (string) ($row['target_lang'] ?? '');
    if ($targetLang !== '') {
        $sources[$sourceKey]['target_langs'][$targetLang] = true;
    }
    $targetTerm = (string) ($row['target_lang'] ?? '') . ':' . (string) ($row['target_term_id'] ?? '') . ':' . (string) ($row['target_name'] ?? '');
    $sources[$sourceKey]['target_terms'][$targetTerm] = true;
}

$actionRows = [];
foreach ($sources as $source) {
    $objectIds = array_values(array_unique($source['object_ids']));
    sort($objectIds, SORT_NUMERIC);
    $targetLangs = array_keys($source['target_langs']);
    sort($targetLangs);
    $targetTerms = array_keys($source['target_terms']);
    sort($targetTerms);
    $sourceTermId = (string) $source['source_term_id'];
    $sourceLang = (string) $source['source_lang'];
    $sourceTrid = (string) $source['source_trid'];
    $actionRows[] = [
        'action_id' => sprintf('final-realign-trid-%s-%s-%s', $sourceTrid, $sourceLang, $sourceTermId),
        'batch' => 'realign_translation_relationships',
        'action_type' => 'realign_translation_relationships',
        'risk' => 'medium',
        'source_term_id' => $sourceTermId,
        'source_ttid' => (string) $source['source_ttid'],
        'source_trid' => $sourceTrid,
        'source_lang' => $sourceLang,
        'target_cluster' => '',
        'target_term_id' => '',
        'target_ttid' => '',
        'target_trid' => '',
        'target_lang' => implode('|', $targetLangs),
        'target_name' => implode('|', $targetTerms),
        'target_slug' => '',
        'target_count' => '',
        'new_name' => '',
        'new_slug' => '',
        'reason' => sprintf(
            'Final cross-language relationship repair: move %d published post relationships from this %s tag to sibling tags in each post language within the same WPML trid.',
            count($objectIds),
            $sourceLang
        ),
        'confidence' => '0.99',
        'review_status' => 'approved',
        'flags' => 'final_cross_language_tag_relationship_repair|same_trid_sibling_target|post_language_realign',
        'current_name' => (string) $source['source_name'],
        'current_slug' => (string) $source['source_slug'],
        'current_count' => (string) $source['source_count'],
    ];
}

tag_cleanup_write_csv(
    $relationshipsOutput,
    [
        'object_id',
        'post_title',
        'post_type',
        'post_status',
        'post_lang',
        'source_term_id',
        'source_ttid',
        'source_trid',
        'source_lang',
        'source_name',
        'source_slug',
        'source_count',
        'target_term_id',
        'target_ttid',
        'target_trid',
        'target_lang',
        'target_name',
        'target_slug',
        'target_count',
        'status',
    ],
    $relationshipRows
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
        'object_id',
        'post_title',
        'post_type',
        'post_status',
        'post_lang',
        'source_term_id',
        'source_ttid',
        'source_trid',
        'source_lang',
        'source_name',
        'source_slug',
        'source_count',
        'target_term_id',
        'target_ttid',
        'target_trid',
        'target_lang',
        'target_name',
        'target_slug',
        'target_count',
        'status',
        'skip_reason',
    ],
    $skippedRows
);

$summary = [
    'taxonomy' => $taxonomy,
    'post_type' => $postType,
    'post_status' => $postStatus,
    'cross_language_relationships' => count($relationshipRows),
    'relationships_with_sibling_target' => $relationshipsWithTarget,
    'relationships_missing_sibling_target' => count($skippedRows),
    'realign_source_terms' => count($actionRows),
    'relationships_output' => $relationshipsOutput,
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
    'Cross-language published post/tag relationships=%d, ready=%d, missing target=%d, source-term actions=%d.',
    count($relationshipRows),
    $relationshipsWithTarget,
    count($skippedRows),
    count($actionRows)
));

