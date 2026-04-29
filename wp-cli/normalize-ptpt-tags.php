<?php

function normalize_ptpt_parse_assoc_args(): array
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

function normalize_ptpt_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function normalize_ptpt_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function normalize_ptpt_prepare_csv(string $outputPath)
{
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
        'status',
        'translation_id',
        'trid',
        'term_id',
        'term_taxonomy_id',
        'name',
        'slug',
        'old_language_code',
        'new_language_code',
        'old_source_language_code',
        'new_source_language_code',
        'message',
    ]);

    return $handle;
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

global $wpdb;

$args = normalize_ptpt_parse_assoc_args();
$taxonomy = $args['taxonomy'] ?? 'post_tag';
$dryRun = normalize_ptpt_bool($args['dry-run'] ?? true);
$outputPath = $args['output'] ?? (getcwd() . '/output/normalize_ptpt_tags_log.csv');
$translationsTable = $wpdb->prefix . 'icl_translations';

if ($taxonomy !== 'post_tag') {
    fwrite(STDERR, "This normalizer currently supports only the post_tag taxonomy.\n");
    exit(1);
}

$tableExists = $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $translationsTable));
if ($tableExists !== $translationsTable) {
    fwrite(STDERR, "WPML translations table not found: {$translationsTable}\n");
    exit(1);
}

$elementType = 'tax_' . $taxonomy;
$rows = $wpdb->get_results($wpdb->prepare(
    "SELECT
        tr.translation_id,
        tr.trid,
        tr.element_id AS term_taxonomy_id,
        tr.language_code,
        tr.source_language_code,
        t.term_id,
        t.name,
        t.slug
     FROM {$translationsTable} tr
     INNER JOIN {$wpdb->term_taxonomy} tt
        ON tt.term_taxonomy_id = tr.element_id
     INNER JOIN {$wpdb->terms} t
        ON t.term_id = tt.term_id
     WHERE tr.element_type = %s
        AND tt.taxonomy = %s
        AND (tr.language_code = 'pt-pt' OR tr.source_language_code = 'pt-pt')
     ORDER BY tr.trid ASC, tr.language_code ASC, t.name ASC",
    $elementType,
    $taxonomy
), ARRAY_A);

if (!is_array($rows)) {
    fwrite(STDERR, "Failed to fetch WPML tag rows.\n");
    exit(1);
}

$handle = normalize_ptpt_prepare_csv($outputPath);
$updated = 0;
$skipped = 0;
$conflicts = 0;

foreach ($rows as $row) {
    $translationId = (int) ($row['translation_id'] ?? 0);
    $trid = (int) ($row['trid'] ?? 0);
    $oldLanguage = (string) ($row['language_code'] ?? '');
    $oldSource = (string) ($row['source_language_code'] ?? '');
    $newLanguage = $oldLanguage === 'pt-pt' ? 'pt' : $oldLanguage;
    $newSource = $oldSource === 'pt-pt' ? 'pt' : $oldSource;
    $status = $dryRun ? 'dry_run' : 'updated';
    $message = 'Normalized pt-pt to pt.';

    if ($translationId <= 0 || $trid <= 0) {
        $status = 'skipped';
        $message = 'Missing translation_id or trid.';
        $skipped++;
    } elseif ($oldLanguage === 'pt-pt') {
        $duplicatePt = (int) $wpdb->get_var($wpdb->prepare(
            "SELECT translation_id
             FROM {$translationsTable}
             WHERE trid = %d
                AND element_type = %s
                AND language_code = 'pt'
                AND translation_id <> %d
             LIMIT 1",
            $trid,
            $elementType,
            $translationId
        ));

        if ($duplicatePt > 0) {
            $status = 'conflict_duplicate_pt';
            $message = "Skipped because trid {$trid} already has pt translation_id {$duplicatePt}. Merge or rebind this term first.";
            $conflicts++;
        }
    }

    if (($status === 'updated' || $status === 'dry_run') && !$dryRun) {
        $sourceValue = $newSource !== '' ? $newSource : null;
        $result = $wpdb->update(
            $translationsTable,
            [
                'language_code' => $newLanguage,
                'source_language_code' => $sourceValue,
            ],
            ['translation_id' => $translationId],
            ['%s', '%s'],
            ['%d']
        );

        if ($result === false) {
            $status = 'failed';
            $message = $wpdb->last_error ?: 'Database update failed.';
            $skipped++;
        } else {
            $updated++;
        }
    } elseif ($status === 'dry_run') {
        $updated++;
    }

    fputcsv($handle, [
        $status,
        $translationId,
        $trid,
        $row['term_id'] ?? '',
        $row['term_taxonomy_id'] ?? '',
        $row['name'] ?? '',
        $row['slug'] ?? '',
        $oldLanguage,
        $newLanguage,
        $oldSource,
        $newSource,
        $message,
    ]);
}

fclose($handle);

if (!$dryRun && function_exists('icl_cache_clear')) {
    icl_cache_clear();
}

normalize_ptpt_log(sprintf(
    '%s %d pt-pt tag translation rows. Conflicts: %d. Skipped/failed: %d. Log: %s',
    $dryRun ? 'Would update' : 'Updated',
    $updated,
    $conflicts,
    $skipped,
    $outputPath
));
