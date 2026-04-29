<?php

function recovery_inspect_parse_assoc_args(): array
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

function recovery_inspect_wpml_post_language(int $postId, string $postType): string
{
    if (!has_filter('wpml_element_language_details')) {
        return '';
    }

    $details = apply_filters('wpml_element_language_details', null, [
        'element_id' => $postId,
        'element_type' => apply_filters('wpml_element_type', $postType),
    ]);

    return is_object($details) ? (string) ($details->language_code ?? '') : '';
}

function recovery_inspect_tag_summary(int $postId): string
{
    $terms = wp_get_post_terms($postId, 'post_tag', ['fields' => 'all']);
    if (is_wp_error($terms) || !$terms) {
        return '';
    }

    $formatted = [];
    foreach ($terms as $term) {
        $language = '';
        if (has_filter('wpml_element_language_details')) {
            $details = apply_filters('wpml_element_language_details', null, [
                'element_id' => (int) ($term->term_taxonomy_id ?? 0),
                'element_type' => 'post_tag',
            ]);
            $language = is_object($details) ? (string) ($details->language_code ?? '') : '';
        }

        $prefix = $language !== '' ? "{$language}:" : '';
        $formatted[] = sprintf('%s%s (%s)', $prefix, (string) $term->name, (string) $term->slug);
    }

    return implode(' | ', $formatted);
}

function recovery_inspect_rows(string $inputPath): array
{
    $handle = fopen($inputPath, 'rb');
    if ($handle === false) {
        throw new RuntimeException("Unable to open input file: {$inputPath}");
    }

    $header = fgetcsv($handle);
    if (!is_array($header)) {
        fclose($handle);
        throw new RuntimeException("The input file is empty: {$inputPath}");
    }

    $rows = [];
    while (($row = fgetcsv($handle)) !== false) {
        $record = [];
        foreach ($header as $index => $column) {
            $record[$column] = $row[$index] ?? '';
        }
        $rows[] = $record;
    }

    fclose($handle);
    return $rows;
}

if (!function_exists('get_post')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

$args = recovery_inspect_parse_assoc_args();
$inputPath = $args['input'] ?? '';
$outputPath = $args['output'] ?? (getcwd() . '/output/recovery_post_inspection.csv');

if (!$inputPath) {
    fwrite(STDERR, "Missing input argument. Pass input=/path/to/recovery_verification_sample.csv.\n");
    exit(1);
}

$inputRows = recovery_inspect_rows($inputPath);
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
    'case_slug',
    'case_name',
    'case_trid',
    'delta_count',
    'post_id',
    'post_title',
    'post_status',
    'post_type',
    'post_language',
    'current_tags',
]);

$written = 0;
foreach ($inputRows as $row) {
    $addedIds = array_values(array_filter(array_map('trim', explode('|', (string) ($row['added_object_ids_sample'] ?? '')))));
    foreach ($addedIds as $postIdRaw) {
        $postId = (int) $postIdRaw;
        if ($postId <= 0) {
            continue;
        }

        $post = get_post($postId);
        if (!$post) {
            fputcsv($handle, [
                $row['slug'] ?? '',
                $row['name'] ?? '',
                $row['trid'] ?? '',
                $row['delta_count'] ?? '',
                $postId,
                '',
                'missing',
                '',
                '',
                '',
            ]);
            $written++;
            continue;
        }

        fputcsv($handle, [
            $row['slug'] ?? '',
            $row['name'] ?? '',
            $row['trid'] ?? '',
            $row['delta_count'] ?? '',
            $postId,
            get_the_title($post),
            (string) $post->post_status,
            (string) $post->post_type,
            recovery_inspect_wpml_post_language($postId, (string) $post->post_type),
            recovery_inspect_tag_summary($postId),
        ]);
        $written++;
    }
}

fclose($handle);

if (class_exists('WP_CLI')) {
    WP_CLI::log(sprintf('Wrote %d inspection rows to %s', $written, $outputPath));
} else {
    fwrite(STDERR, sprintf("Wrote %d inspection rows to %s\n", $written, $outputPath));
}
