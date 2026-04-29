<?php

function category_source_lang_parse_assoc_args(): array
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

function category_source_lang_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function category_source_lang_element_type(): string
{
    $elementType = has_filter('wpml_element_type')
        ? apply_filters('wpml_element_type', 'category')
        : 'tax_category';

    if ($elementType === 'category') {
        return 'tax_category';
    }

    return str_starts_with((string) $elementType, 'tax_')
        ? (string) $elementType
        : 'tax_' . (string) $elementType;
}

function category_source_lang_open_log(string $path)
{
    $directory = dirname($path);
    if (!is_dir($directory)) {
        wp_mkdir_p($directory);
    }

    $exists = file_exists($path);
    $handle = fopen($path, 'ab');
    if ($handle === false) {
        throw new RuntimeException("Unable to open log file: {$path}");
    }

    if (!$exists) {
        fputcsv($handle, [
            'timestamp',
            'dry_run',
            'status',
            'trid',
            'term_id',
            'term_taxonomy_id',
            'language_code',
            'before_source_language_code',
            'after_source_language_code',
            'message',
        ]);
    }

    return $handle;
}

function category_source_lang_log($handle, array $payload): void
{
    fputcsv($handle, [
        gmdate('c'),
        $payload['dry_run'] ? '1' : '0',
        $payload['status'],
        $payload['trid'],
        $payload['term_id'],
        $payload['term_taxonomy_id'],
        $payload['language_code'],
        $payload['before_source_language_code'],
        $payload['after_source_language_code'],
        $payload['message'],
    ]);
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

global $wpdb;

$args = category_source_lang_parse_assoc_args();
$logPath = (string) ($args['log'] ?? '');
$dryRun = category_source_lang_bool($args['dry-run'] ?? true);
$legacySources = ['pt-pt', 'pt-br'];
$elementType = category_source_lang_element_type();

if ($logPath === '') {
    fwrite(STDERR, "Usage: wp eval-file normalize-category-wpml-source-language.php log=/path/log.csv dry-run=1\n");
    exit(1);
}

$rows = $wpdb->get_results(
    $wpdb->prepare(
        "SELECT
            tr.translation_id,
            tr.trid,
            tr.element_id AS term_taxonomy_id,
            tr.language_code,
            tr.source_language_code,
            tt.term_id
          FROM {$wpdb->prefix}icl_translations tr
          JOIN {$wpdb->term_taxonomy} tt
            ON tt.term_taxonomy_id = tr.element_id
          WHERE tr.element_type = %s
            AND tt.taxonomy = 'category'
            AND tr.source_language_code IN ('pt-pt', 'pt-br')
          ORDER BY tr.trid, tr.language_code",
        $elementType
    ),
    ARRAY_A
);

if (!is_array($rows)) {
    fwrite(STDERR, "Failed to fetch WPML category source-language rows.\n");
    exit(1);
}

$logHandle = category_source_lang_open_log($logPath);
$ok = 0;
$errors = 0;

foreach ($rows as $row) {
    $trid = (int) ($row['trid'] ?? 0);
    $languageCode = (string) ($row['language_code'] ?? '');
    $beforeSource = (string) ($row['source_language_code'] ?? '');

    $hasPt = (int) $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(*)
           FROM {$wpdb->prefix}icl_translations tr
           JOIN {$wpdb->term_taxonomy} tt
             ON tt.term_taxonomy_id = tr.element_id
          WHERE tr.element_type = %s
            AND tt.taxonomy = 'category'
            AND tr.trid = %d
            AND tr.language_code = 'pt'",
        $elementType,
        $trid
    ));

    if ($hasPt <= 0) {
        $errors++;
        category_source_lang_log($logHandle, [
            'dry_run' => $dryRun,
            'status' => 'error',
            'trid' => (string) $trid,
            'term_id' => (string) ($row['term_id'] ?? ''),
            'term_taxonomy_id' => (string) ($row['term_taxonomy_id'] ?? ''),
            'language_code' => $languageCode,
            'before_source_language_code' => $beforeSource,
            'after_source_language_code' => '',
            'message' => 'Refusing to normalize source language because trid has no pt category.',
        ]);
        continue;
    }

    $afterSource = $languageCode === 'pt' ? null : 'pt';
    $afterLogValue = $afterSource ?? '';

    if (!$dryRun) {
        $updated = $wpdb->update(
            $wpdb->prefix . 'icl_translations',
            ['source_language_code' => $afterSource],
            ['translation_id' => (int) ($row['translation_id'] ?? 0)],
            ['%s'],
            ['%d']
        );

        if ($updated === false) {
            $errors++;
            category_source_lang_log($logHandle, [
                'dry_run' => $dryRun,
                'status' => 'error',
                'trid' => (string) $trid,
                'term_id' => (string) ($row['term_id'] ?? ''),
                'term_taxonomy_id' => (string) ($row['term_taxonomy_id'] ?? ''),
                'language_code' => $languageCode,
                'before_source_language_code' => $beforeSource,
                'after_source_language_code' => $afterLogValue,
                'message' => $wpdb->last_error ?: 'Unable to update source_language_code.',
            ]);
            continue;
        }
    }

    $ok++;
    category_source_lang_log($logHandle, [
        'dry_run' => $dryRun,
        'status' => 'ok',
        'trid' => (string) $trid,
        'term_id' => (string) ($row['term_id'] ?? ''),
        'term_taxonomy_id' => (string) ($row['term_taxonomy_id'] ?? ''),
        'language_code' => $languageCode,
        'before_source_language_code' => $beforeSource,
        'after_source_language_code' => $afterLogValue,
        'message' => $dryRun
            ? sprintf('Dry-run: would set source_language_code to %s.', $afterLogValue !== '' ? $afterLogValue : 'NULL')
            : sprintf('Set source_language_code to %s.', $afterLogValue !== '' ? $afterLogValue : 'NULL'),
    ]);
}

fclose($logHandle);

printf(
    "Processed %d WPML category source-language rows (%d ok, %d errors, dry-run=%s).\n",
    count($rows),
    $ok,
    $errors,
    $dryRun ? 'true' : 'false'
);

exit($errors > 0 ? 1 : 0);
