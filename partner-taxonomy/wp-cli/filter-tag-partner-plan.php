<?php
/**
 * Filter the tag/partner migration plan by tag_slug.
 *
 * Usage:
 *   wp --url=https://example.org eval-file filter-tag-partner-plan.php -- \
 *     input=/path/full.csv output=/path/filtered.csv tag-slugs=o-eco,rising-voices
 */

function mpu_filter_plan_parse_args(): array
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

$args = mpu_filter_plan_parse_args();
$input = (string) ($args['input'] ?? '');
$output = (string) ($args['output'] ?? '');
$tagSlugs = array_values(array_filter(array_map('trim', explode(',', (string) ($args['tag-slugs'] ?? '')))));

if ($input === '' || !is_readable($input)) {
    fwrite(STDERR, "Missing or unreadable input CSV.\n");
    exit(1);
}

if ($output === '') {
    fwrite(STDERR, "Missing output CSV path.\n");
    exit(1);
}

if (!$tagSlugs) {
    fwrite(STDERR, "Missing tag-slugs list.\n");
    exit(1);
}

$inputHandle = fopen($input, 'rb');
if ($inputHandle === false) {
    fwrite(STDERR, "Unable to open input CSV.\n");
    exit(1);
}

$outputDirectory = dirname($output);
if (!is_dir($outputDirectory)) {
    wp_mkdir_p($outputDirectory);
}

$outputHandle = fopen($output, 'wb');
if ($outputHandle === false) {
    fclose($inputHandle);
    fwrite(STDERR, "Unable to open output CSV.\n");
    exit(1);
}

$header = fgetcsv($inputHandle, 0, ',', '"', '\\');
if (!is_array($header)) {
    fclose($inputHandle);
    fclose($outputHandle);
    fwrite(STDERR, "Input CSV is empty.\n");
    exit(1);
}

$header[0] = preg_replace('/^\xEF\xBB\xBF/', '', (string) $header[0]);
$tagSlugIndex = array_search('tag_slug', $header, true);
if ($tagSlugIndex === false) {
    fclose($inputHandle);
    fclose($outputHandle);
    fwrite(STDERR, "Input CSV does not contain tag_slug column.\n");
    exit(1);
}

$wanted = array_fill_keys($tagSlugs, true);
$matched = 0;
$read = 0;

fputcsv($outputHandle, $header, ',', '"', '\\');
while (($row = fgetcsv($inputHandle, 0, ',', '"', '\\')) !== false) {
    $read++;
    $tagSlug = (string) ($row[$tagSlugIndex] ?? '');
    if (!isset($wanted[$tagSlug])) {
        continue;
    }

    fputcsv($outputHandle, $row, ',', '"', '\\');
    $matched++;
}

fclose($inputHandle);
fclose($outputHandle);

$summary = [
    'input' => $input,
    'output' => $output,
    'tag_slugs' => $tagSlugs,
    'rows_read' => $read,
    'rows_matched' => $matched,
];

if (class_exists('WP_CLI')) {
    WP_CLI::log('Filtered tag/partner plan summary: ' . wp_json_encode($summary));
} else {
    fwrite(STDOUT, 'Filtered tag/partner plan summary: ' . json_encode($summary) . PHP_EOL);
}
