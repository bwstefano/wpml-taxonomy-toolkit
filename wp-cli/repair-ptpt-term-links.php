<?php

function repair_ptpt_parse_assoc_args(): array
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

function repair_ptpt_bool(mixed $value): bool
{
    if (is_bool($value)) {
        return $value;
    }

    return in_array(strtolower((string) $value), ['1', 'true', 'yes', 'on'], true);
}

function repair_ptpt_log(string $message): void
{
    if (class_exists('WP_CLI')) {
        WP_CLI::log($message);
        return;
    }

    fwrite(STDERR, $message . PHP_EOL);
}

function repair_ptpt_prepare_csv(string $outputPath, array $headers)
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

    fputcsv($handle, $headers);
    return $handle;
}

function repair_ptpt_current_language(): ?string
{
    if (!has_filter('wpml_current_language')) {
        return defined('ICL_LANGUAGE_CODE') ? (string) ICL_LANGUAGE_CODE : null;
    }

    $language = apply_filters('wpml_current_language', null);
    return is_string($language) && $language !== '' ? $language : null;
}

function repair_ptpt_run_in_language(?string $languageCode, callable $callback): mixed
{
    if (!$languageCode || !has_action('wpml_switch_language')) {
        return $callback();
    }

    $previousLanguage = repair_ptpt_current_language();
    do_action('wpml_switch_language', $languageCode);

    try {
        return $callback();
    } finally {
        do_action('wpml_switch_language', $previousLanguage);
    }
}

function repair_ptpt_wpml_details(int $termTaxonomyId): ?object
{
    if (!has_filter('wpml_element_language_details')) {
        return null;
    }

    $details = apply_filters('wpml_element_language_details', null, [
        'element_id' => $termTaxonomyId,
        'element_type' => 'post_tag',
    ]);

    return is_object($details) ? $details : null;
}

function repair_ptpt_set_wpml_details(int $termTaxonomyId, int|string $trid, string $languageCode, ?string $sourceLanguageCode): void
{
    do_action('wpml_set_element_language_details', [
        'element_id' => $termTaxonomyId,
        'element_type' => apply_filters('wpml_element_type', 'post_tag'),
        'trid' => $trid,
        'language_code' => $languageCode,
        'source_language_code' => $sourceLanguageCode,
        'check_duplicates' => false,
    ]);
}

function repair_ptpt_term_taxonomy_id(int $termId): int
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT term_taxonomy_id FROM {$wpdb->term_taxonomy} WHERE term_id = %d AND taxonomy = 'post_tag'",
        $termId
    ));
}

function repair_ptpt_term_row(int $termId): ?array
{
    global $wpdb;

    $row = $wpdb->get_row($wpdb->prepare(
        "SELECT term_id, name, slug FROM {$wpdb->terms} WHERE term_id = %d",
        $termId
    ), ARRAY_A);

    return is_array($row) ? $row : null;
}

function repair_ptpt_url_path(string $url): string
{
    $path = (string) (parse_url($url, PHP_URL_PATH) ?: $url);
    if ($path === '') {
        return '';
    }
    if (!str_starts_with($path, '/')) {
        $path = '/' . $path;
    }
    if (!str_ends_with($path, '/')) {
        $path .= '/';
    }
    return $path;
}

function repair_ptpt_expected_url(string $slug, string $languagePrefix): string
{
    $tagBase = trim((string) get_option('tag_base'), '/');
    if ($tagBase === '') {
        $tagBase = 'tag';
    }

    $pieces = array_filter([
        trim($languagePrefix, '/'),
        $tagBase,
        trim($slug, '/'),
    ]);

    return home_url(user_trailingslashit(implode('/', $pieces)));
}

function repair_ptpt_term_link(int $termId, ?string $languageCode = null): string
{
    $callback = static function () use ($termId): string {
        $url = get_term_link($termId, 'post_tag');
        return is_wp_error($url) ? '' : (string) $url;
    };

    return (string) repair_ptpt_run_in_language($languageCode, $callback);
}

function repair_ptpt_clean_term_state(int $termId): void
{
    clean_term_cache($termId, 'post_tag');
    if (function_exists('clean_taxonomy_cache')) {
        clean_taxonomy_cache('post_tag');
    }
    if (function_exists('icl_cache_clear')) {
        icl_cache_clear();
    }
    do_action('wpml_cache_clear');
}

function repair_ptpt_discover_term_ids(string $languageCode, string $badSegment): array
{
    global $wpdb;

    $translationsTable = $wpdb->prefix . 'icl_translations';
    $rows = $wpdb->get_results($wpdb->prepare(
        "SELECT t.term_id
         FROM {$wpdb->term_taxonomy} tt
         INNER JOIN {$wpdb->terms} t
            ON t.term_id = tt.term_id
         INNER JOIN {$translationsTable} tr
            ON tr.element_id = tt.term_taxonomy_id
            AND tr.element_type = 'tax_post_tag'
         WHERE tt.taxonomy = 'post_tag'
            AND tr.language_code = %s
         ORDER BY t.term_id ASC",
        $languageCode
    ), ARRAY_A);

    $termIds = [];
    foreach (is_array($rows) ? $rows : [] as $row) {
        $termId = (int) ($row['term_id'] ?? 0);
        if ($termId <= 0) {
            continue;
        }
        $url = repair_ptpt_term_link($termId, $languageCode);
        if ($url !== '' && str_contains($url, $badSegment)) {
            $termIds[] = $termId;
        }
    }

    return $termIds;
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

global $wpdb;

$args = repair_ptpt_parse_assoc_args();
$dryRun = repair_ptpt_bool($args['dry-run'] ?? true);
$languageCode = trim((string) ($args['language'] ?? 'pt'));
$badSegment = (string) ($args['bad-segment'] ?? '/pt-pt/');
$languagePrefix = (string) ($args['canonical-language-prefix'] ?? '');
$flushObjectCache = repair_ptpt_bool($args['flush-object-cache'] ?? false);
$flushPageCache = repair_ptpt_bool($args['flush-page-cache'] ?? false);
$logPath = $args['output'] ?? (getcwd() . '/tmp/repair_ptpt_term_links_log.csv');
$redirectsPath = $args['redirects-output'] ?? (getcwd() . '/tmp/repair_ptpt_term_links_redirects.csv');
$termIdsArg = trim((string) ($args['term-ids'] ?? ''));

$termIds = [];
if ($termIdsArg !== '') {
    $termIds = array_values(array_unique(array_filter(array_map('intval', preg_split('/[,\s]+/', $termIdsArg)))));
} else {
    $termIds = repair_ptpt_discover_term_ids($languageCode, $badSegment);
}

$logHeaders = [
    'status',
    'term_id',
    'term_taxonomy_id',
    'trid',
    'language_code',
    'source_language_code',
    'name',
    'slug',
    'before_url_current',
    'before_url_language',
    'expected_url',
    'after_url_current',
    'after_url_language',
    'message',
];
$logHandle = repair_ptpt_prepare_csv($logPath, $logHeaders);
$redirectHandle = repair_ptpt_prepare_csv($redirectsPath, ['Origin', 'Target', 'Type', 'Format']);

$processed = 0;
$fixed = 0;
$stillResidual = 0;
$skipped = 0;
$redirects = [];

foreach ($termIds as $termId) {
    $termRow = repair_ptpt_term_row($termId);
    $termTaxonomyId = repair_ptpt_term_taxonomy_id($termId);
    $details = $termTaxonomyId > 0 ? repair_ptpt_wpml_details($termTaxonomyId) : null;
    $language = is_object($details) ? (string) ($details->language_code ?? '') : '';
    $sourceLanguage = is_object($details) ? (string) ($details->source_language_code ?? '') : '';
    $trid = is_object($details) ? (string) ($details->trid ?? '') : '';
    $beforeCurrent = repair_ptpt_term_link($termId, null);
    $beforeLanguage = repair_ptpt_term_link($termId, $languageCode);
    $expectedUrl = $termRow ? repair_ptpt_expected_url((string) $termRow['slug'], $languagePrefix) : '';
    $status = $dryRun ? 'dry_run' : 'updated';
    $message = 'Reasserted WPML language details, refreshed term state, and resaved the term.';

    if (!$termRow || $termTaxonomyId <= 0 || !is_object($details)) {
        $status = 'skipped';
        $message = 'Term or WPML language details were not found.';
        $skipped++;
    } elseif ($language !== $languageCode) {
        $status = 'skipped';
        $message = "Expected language {$languageCode}, found {$language}.";
        $skipped++;
    } else {
        $processed++;
        $origin = repair_ptpt_url_path(str_contains($beforeLanguage, $badSegment) ? $beforeLanguage : $beforeCurrent);
        $target = repair_ptpt_url_path($expectedUrl);
        if ($origin !== '' && $target !== '' && $origin !== $target && str_contains($origin, $badSegment)) {
            $redirects[$origin] = $target;
        }

        if (!$dryRun) {
            repair_ptpt_clean_term_state($termId);
            repair_ptpt_set_wpml_details($termTaxonomyId, $trid, $languageCode, null);
            $updateResult = repair_ptpt_run_in_language($languageCode, static function () use ($termId, $termRow) {
                return wp_update_term($termId, 'post_tag', [
                    'name' => (string) $termRow['name'],
                    'slug' => (string) $termRow['slug'],
                ]);
            });
            if (is_wp_error($updateResult)) {
                $status = 'failed';
                $message = $updateResult->get_error_message();
                $skipped++;
            }
            repair_ptpt_clean_term_state($termId);
        }
    }

    $afterCurrent = repair_ptpt_term_link($termId, null);
    $afterLanguage = repair_ptpt_term_link($termId, $languageCode);
    if ($status === 'updated') {
        if (str_contains($afterLanguage, $badSegment)) {
            $status = 'still_residual';
            $message .= ' The language-scoped URL still contains the legacy segment in this request.';
            $stillResidual++;
        } else {
            $fixed++;
        }
    }

    fputcsv($logHandle, [
        $status,
        $termId,
        $termTaxonomyId,
        $trid,
        $language,
        $sourceLanguage,
        $termRow ? (string) $termRow['name'] : '',
        $termRow ? (string) $termRow['slug'] : '',
        $beforeCurrent,
        $beforeLanguage,
        $expectedUrl,
        $afterCurrent,
        $afterLanguage,
        $message,
    ]);
}

ksort($redirects);
foreach ($redirects as $origin => $target) {
    fputcsv($redirectHandle, [$origin, $target, '301', 'plain']);
}

fclose($logHandle);
fclose($redirectHandle);

if (!$dryRun) {
    if ($flushObjectCache && function_exists('wp_cache_flush')) {
        wp_cache_flush();
    }
    flush_rewrite_rules(false);
    if ($flushPageCache) {
        if (function_exists('wpfc_clear_all_cache')) {
            wpfc_clear_all_cache(true);
        }
        if (function_exists('rocket_clean_domain')) {
            rocket_clean_domain();
        }
        if (function_exists('w3tc_flush_all')) {
            w3tc_flush_all();
        }
        if (function_exists('sg_cachepress_purge_cache')) {
            sg_cachepress_purge_cache();
        }
        do_action('litespeed_purge_all');
    }
}

repair_ptpt_log(sprintf(
    '%s %d terms. Fixed now: %d. Still residual in request: %d. Skipped/failed: %d. Redirect rows: %d. Log: %s. Redirects: %s',
    $dryRun ? 'Would repair' : 'Repaired',
    count($termIds),
    $fixed,
    $stillResidual,
    $skipped,
    count($redirects),
    $logPath,
    $redirectsPath
));
