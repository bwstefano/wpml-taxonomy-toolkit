<?php
/**
 * Find post tags with the same name as partner terms, assign those partners to
 * tagged posts, then delete the matching tags after verification.
 *
 * This script is intentionally split into modes:
 *   scan           Build a reviewable plan CSV.
 *   relationships  Add missing partner relationships for posts in the plan.
 *   delete-tags    Delete planned post_tag terms only when posts are migrated.
 *
 * Usage:
 *   wp --url=https://example.org eval-file migrate-matching-tags-to-partners.php -- \
 *     mode=scan plan=/path/to/plan.csv
 *
 *   wp --url=https://example.org eval-file migrate-matching-tags-to-partners.php -- \
 *     mode=relationships plan=/path/to/plan.csv dry-run=1 log=/path/to/log.csv
 *
 *   wp --url=https://example.org eval-file migrate-matching-tags-to-partners.php -- \
 *     mode=delete-tags plan=/path/to/plan.csv dry-run=1 log=/path/to/log.csv
 */

function mpu_tag_partner_parse_args(): array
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

function mpu_tag_partner_bool_arg(array $args, string $key, bool $default): bool
{
    if (!isset($args[$key])) {
        return $default;
    }

    return !in_array(strtolower((string) $args[$key]), ['0', 'false', 'no'], true);
}

function mpu_tag_partner_csv_list(string $value, array $default): array
{
    $items = array_values(array_filter(array_map('trim', explode(',', $value))));
    return $items ?: $default;
}

function mpu_tag_partner_wpml_table_exists(): bool
{
    global $wpdb;

    $table = $wpdb->prefix . 'icl_translations';
    return $wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $table)) === $table;
}

function mpu_tag_partner_current_language(): ?string
{
    if (!has_filter('wpml_current_language')) {
        return defined('ICL_LANGUAGE_CODE') ? (string) ICL_LANGUAGE_CODE : null;
    }

    $language = apply_filters('wpml_current_language', null);
    return is_string($language) && $language !== '' ? $language : null;
}

function mpu_tag_partner_run_in_language(?string $language, callable $callback)
{
    if (!$language || !has_action('wpml_switch_language')) {
        return $callback();
    }

    $previousLanguage = mpu_tag_partner_current_language();
    do_action('wpml_switch_language', $language);

    try {
        return $callback();
    } finally {
        do_action('wpml_switch_language', $previousLanguage);
    }
}

function mpu_tag_partner_element_type(string $taxonomy): string
{
    $filtered = apply_filters('wpml_element_type', $taxonomy);
    if (is_string($filtered) && $filtered !== '' && $filtered !== $taxonomy) {
        return $filtered;
    }

    return 'tax_' . $taxonomy;
}

function mpu_tag_partner_name_key(string $name): string
{
    $name = html_entity_decode(wp_strip_all_tags($name), ENT_QUOTES, get_bloginfo('charset') ?: 'UTF-8');
    return strtolower(sanitize_title(remove_accents(trim($name))));
}

function mpu_tag_partner_read_csv(string $path): array
{
    $handle = fopen($path, 'rb');
    if ($handle === false) {
        throw new RuntimeException("Unable to open CSV: {$path}");
    }

    $header = fgetcsv($handle);
    if (!is_array($header)) {
        fclose($handle);
        throw new RuntimeException("CSV is empty: {$path}");
    }
    $header[0] = preg_replace('/^\xEF\xBB\xBF/', '', (string) $header[0]);

    $rows = [];
    while (($row = fgetcsv($handle)) !== false) {
        $item = [];
        foreach ($header as $index => $column) {
            $item[(string) $column] = $row[$index] ?? '';
        }
        $rows[] = $item;
    }

    fclose($handle);
    return $rows;
}

function mpu_tag_partner_open_csv(string $path, array $headers)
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
        throw new RuntimeException("Unable to open CSV for writing: {$path}");
    }

    fputcsv($handle, $headers);
    return $handle;
}

function mpu_tag_partner_log($handle, array $row): void
{
    if ($handle) {
        fputcsv($handle, $row);
    }
}

function mpu_tag_partner_term_rows(string $taxonomy): array
{
    global $wpdb;

    $rows = $wpdb->get_results($wpdb->prepare(
        "SELECT t.term_id, t.name, t.slug, tt.term_taxonomy_id, tt.count, tt.parent
           FROM {$wpdb->terms} t
           JOIN {$wpdb->term_taxonomy} tt ON tt.term_id = t.term_id
          WHERE tt.taxonomy = %s
          ORDER BY t.name, t.term_id",
        $taxonomy
    ), ARRAY_A);

    $elementType = mpu_tag_partner_element_type($taxonomy);
    foreach (is_array($rows) ? $rows : [] as $index => $row) {
        $translation = mpu_tag_partner_translation_for_ttid((int) $row['term_taxonomy_id'], $elementType);
        $rows[$index]['trid'] = (string) ($translation['trid'] ?? '');
        $rows[$index]['language_code'] = (string) ($translation['language_code'] ?? '');
        $rows[$index]['source_language_code'] = (string) ($translation['source_language_code'] ?? '');
        $rows[$index]['name_key'] = mpu_tag_partner_name_key((string) $row['name']);
    }

    return is_array($rows) ? $rows : [];
}

function mpu_tag_partner_translation_for_ttid(int $ttid, string $elementType): array
{
    global $wpdb;

    if (!mpu_tag_partner_wpml_table_exists()) {
        return [];
    }

    $row = $wpdb->get_row($wpdb->prepare(
        "SELECT trid, language_code, source_language_code
           FROM {$wpdb->prefix}icl_translations
          WHERE element_id = %d
            AND element_type = %s
          LIMIT 1",
        $ttid,
        $elementType
    ), ARRAY_A);

    return is_array($row) ? $row : [];
}

function mpu_tag_partner_group_key(array $termRow, string $taxonomy): string
{
    $trid = (string) ($termRow['trid'] ?? '');
    if ($trid !== '') {
        return 'trid:' . $trid;
    }

    return 'term:' . (string) $termRow['term_id'];
}

function mpu_tag_partner_partner_index(array $partnerRows): array
{
    $index = [];
    $groups = [];

    foreach ($partnerRows as $row) {
        $groupKey = mpu_tag_partner_group_key($row, 'partner');
        $language = (string) ($row['language_code'] ?? '');
        $key = (string) ($row['name_key'] ?? '');

        if ($key !== '') {
            $index[$key][$groupKey][] = $row;
        }

        $groups[$groupKey]['rows'][] = $row;
        if ($language !== '') {
            $groups[$groupKey]['by_language'][$language] = $row;
        }
    }

    return [$index, $groups];
}

function mpu_tag_partner_tag_groups(array $tagRows): array
{
    $groups = [];
    foreach ($tagRows as $row) {
        $groupKey = mpu_tag_partner_group_key($row, 'post_tag');
        $groups[$groupKey][] = $row;
    }

    return $groups;
}

function mpu_tag_partner_post_language(int $postId): string
{
    global $wpdb;

    $postType = get_post_type($postId);
    if (!$postType || !mpu_tag_partner_wpml_table_exists()) {
        return 'pt';
    }

    $language = $wpdb->get_var($wpdb->prepare(
        "SELECT language_code
           FROM {$wpdb->prefix}icl_translations
          WHERE element_id = %d
            AND element_type = %s
          LIMIT 1",
        $postId,
        'post_' . $postType
    ));

    return in_array($language, ['pt', 'en', 'es'], true) ? (string) $language : 'pt';
}

function mpu_tag_partner_posts_for_ttid(int $ttid, array $postTypes, array $postStatuses): array
{
    global $wpdb;

    $postTypes = array_values(array_unique(array_filter($postTypes)));
    if (!$postTypes) {
        $postTypes = ['post'];
    }

    $typePlaceholders = implode(',', array_fill(0, count($postTypes), '%s'));
    $values = array_merge([$ttid], $postTypes);
    $statusSql = '';

    if ($postStatuses !== ['any']) {
        $postStatuses = array_values(array_unique(array_filter($postStatuses)));
        if ($postStatuses) {
            $statusPlaceholders = implode(',', array_fill(0, count($postStatuses), '%s'));
            $statusSql = " AND p.post_status IN ({$statusPlaceholders})";
            $values = array_merge($values, $postStatuses);
        }
    }

    return array_map('intval', $wpdb->get_col($wpdb->prepare(
        "SELECT DISTINCT rel.object_id
           FROM {$wpdb->term_relationships} rel
           JOIN {$wpdb->posts} p ON p.ID = rel.object_id
          WHERE rel.term_taxonomy_id = %d
            AND p.post_type IN ({$typePlaceholders})
            {$statusSql}
          ORDER BY rel.object_id",
        $values
    )));
}

function mpu_tag_partner_all_relationship_object_ids(int $ttid): array
{
    global $wpdb;

    return array_map('intval', $wpdb->get_col($wpdb->prepare(
        "SELECT DISTINCT object_id
           FROM {$wpdb->term_relationships}
          WHERE term_taxonomy_id = %d
          ORDER BY object_id",
        $ttid
    )));
}

function mpu_tag_partner_pipe(array $values): string
{
    $values = array_values(array_unique(array_filter(array_map('strval', $values), static function ($value) {
        return $value !== '';
    })));
    sort($values, SORT_NATURAL);
    return implode('|', $values);
}

function mpu_tag_partner_target_string(array $partnerGroup): string
{
    $parts = [];
    foreach (['pt', 'en', 'es'] as $language) {
        if (!isset($partnerGroup['by_language'][$language])) {
            continue;
        }
        $row = $partnerGroup['by_language'][$language];
        $parts[] = $language . ':' . (int) $row['term_id'] . ':' . (int) $row['term_taxonomy_id'];
    }

    return implode('|', $parts);
}

function mpu_tag_partner_parse_target_string(string $value): array
{
    $map = [];
    foreach (explode('|', $value) as $part) {
        $part = trim($part);
        if ($part === '') {
            continue;
        }
        $bits = explode(':', $part);
        if (count($bits) !== 3) {
            continue;
        }
        $language = $bits[0];
        $termId = (int) $bits[1];
        $ttid = (int) $bits[2];
        if ($language !== '' && $termId > 0 && $ttid > 0) {
            $map[$language] = [
                'term_id' => $termId,
                'ttid' => $ttid,
            ];
        }
    }

    return $map;
}

function mpu_tag_partner_group_ttid_list(array $targetMap): array
{
    $ttids = [];
    foreach ($targetMap as $target) {
        $ttids[] = (int) $target['ttid'];
    }

    return array_values(array_unique(array_filter($ttids)));
}

function mpu_tag_partner_post_has_ttid(int $postId, int $ttid): bool
{
    global $wpdb;

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(*)
           FROM {$wpdb->term_relationships}
          WHERE object_id = %d
            AND term_taxonomy_id = %d",
        $postId,
        $ttid
    )) > 0;
}

function mpu_tag_partner_post_has_any_ttid(int $postId, array $ttids): bool
{
    global $wpdb;

    $ttids = array_values(array_unique(array_filter(array_map('intval', $ttids))));
    if (!$ttids) {
        return false;
    }

    $placeholders = implode(',', array_fill(0, count($ttids), '%d'));
    $values = array_merge([$postId], $ttids);

    return (int) $wpdb->get_var($wpdb->prepare(
        "SELECT COUNT(*)
           FROM {$wpdb->term_relationships}
          WHERE object_id = %d
            AND term_taxonomy_id IN ({$placeholders})",
        $values
    )) > 0;
}

function mpu_tag_partner_add_ttid(int $postId, int $ttid): bool
{
    global $wpdb;

    if (mpu_tag_partner_post_has_ttid($postId, $ttid)) {
        return true;
    }

    $inserted = $wpdb->insert($wpdb->term_relationships, [
        'object_id' => $postId,
        'term_taxonomy_id' => $ttid,
        'term_order' => 0,
    ], ['%d', '%d', '%d']);

    return $inserted !== false;
}

function mpu_tag_partner_missing_target_languages(array $partnerGroup): string
{
    $missing = [];
    foreach (['pt', 'en', 'es'] as $language) {
        if (!isset($partnerGroup['by_language'][$language])) {
            $missing[] = $language;
        }
    }

    return implode('|', $missing);
}

function mpu_tag_partner_scan(string $planPath, array $postTypes, array $postStatuses): array
{
    $partnerRows = mpu_tag_partner_term_rows('partner');
    $tagRows = mpu_tag_partner_term_rows('post_tag');
    [$partnerIndex, $partnerGroups] = mpu_tag_partner_partner_index($partnerRows);
    $tagGroups = mpu_tag_partner_tag_groups($tagRows);
    $matchedTagGroups = [];

    foreach ($tagRows as $tagRow) {
        $key = (string) ($tagRow['name_key'] ?? '');
        if ($key === '' || !isset($partnerIndex[$key])) {
            continue;
        }

        $tagGroupKey = mpu_tag_partner_group_key($tagRow, 'post_tag');
        foreach (array_keys($partnerIndex[$key]) as $partnerGroupKey) {
            $matchedTagGroups[$tagGroupKey]['partner_group_keys'][$partnerGroupKey] = true;
        }
        $matchedTagGroups[$tagGroupKey]['matched_name_keys'][$key] = true;
        $matchedTagGroups[$tagGroupKey]['seed_tag_ids'][(string) $tagRow['term_id']] = true;
    }

    $headers = [
        'status',
        'tag_group_key',
        'tag_trid',
        'tag_language_code',
        'tag_term_id',
        'tag_ttid',
        'tag_name',
        'tag_slug',
        'tag_count',
        'matched_by_name',
        'matched_name_keys',
        'partner_group_key',
        'partner_trid',
        'partner_term_ids_by_language',
        'matched_partner_names',
        'missing_partner_languages',
        'tag_object_ids',
        'tag_post_languages',
        'message',
    ];
    $handle = mpu_tag_partner_open_csv($planPath, $headers);
    $summary = [
        'mode' => 'scan',
        'tag_groups_matched' => 0,
        'tag_rows_planned' => 0,
        'ready_tag_rows' => 0,
        'conflict_tag_rows' => 0,
        'matched_posts' => 0,
        'plan' => $planPath,
    ];

    foreach ($matchedTagGroups as $tagGroupKey => $match) {
        $partnerGroupKeys = array_keys($match['partner_group_keys'] ?? []);
        $tagRowsForGroup = $tagGroups[$tagGroupKey] ?? [];
        $matchedNameKeys = array_keys($match['matched_name_keys'] ?? []);
        $seedTagIds = array_keys($match['seed_tag_ids'] ?? []);
        $status = count($partnerGroupKeys) === 1 ? 'ready' : 'conflict_partner_match';
        $partnerGroupKey = count($partnerGroupKeys) === 1 ? $partnerGroupKeys[0] : implode('|', $partnerGroupKeys);
        $partnerGroup = count($partnerGroupKeys) === 1 && isset($partnerGroups[$partnerGroupKey]) ? $partnerGroups[$partnerGroupKey] : null;
        $missingLanguages = $partnerGroup ? mpu_tag_partner_missing_target_languages($partnerGroup) : '';
        $partnerTrid = '';
        $partnerTargets = '';
        $partnerNames = [];
        $message = 'Ready to migrate matching tag group.';

        if ($status !== 'ready') {
            $message = 'Tag name matches more than one partner group; review manually.';
        } elseif ($missingLanguages !== '') {
            $status = 'missing_partner_translation';
            $message = 'Partner group is missing one or more language terms.';
        }

        if ($partnerGroup) {
            foreach ($partnerGroup['rows'] as $partnerRow) {
                $partnerTrid = (string) ($partnerRow['trid'] ?? $partnerTrid);
                $partnerNames[] = (string) $partnerRow['name'];
            }
            $partnerTargets = mpu_tag_partner_target_string($partnerGroup);
        }

        $summary['tag_groups_matched']++;

        foreach ($tagRowsForGroup as $tagRow) {
            $postIds = mpu_tag_partner_posts_for_ttid((int) $tagRow['term_taxonomy_id'], $postTypes, $postStatuses);
            $postLanguages = [];
            foreach ($postIds as $postId) {
                $postLanguages[] = mpu_tag_partner_post_language((int) $postId);
            }

            $matchedByName = in_array((string) $tagRow['term_id'], $seedTagIds, true) ? '1' : '0';
            $summary['tag_rows_planned']++;
            $summary['matched_posts'] += count($postIds);
            if ($status === 'ready') {
                $summary['ready_tag_rows']++;
            } else {
                $summary['conflict_tag_rows']++;
            }

            mpu_tag_partner_log($handle, [
                $status,
                $tagGroupKey,
                (string) ($tagRow['trid'] ?? ''),
                (string) ($tagRow['language_code'] ?? ''),
                (string) $tagRow['term_id'],
                (string) $tagRow['term_taxonomy_id'],
                (string) $tagRow['name'],
                (string) $tagRow['slug'],
                (string) $tagRow['count'],
                $matchedByName,
                implode('|', $matchedNameKeys),
                $partnerGroupKey,
                $partnerTrid,
                $partnerTargets,
                mpu_tag_partner_pipe($partnerNames),
                $missingLanguages,
                mpu_tag_partner_pipe($postIds),
                mpu_tag_partner_pipe($postLanguages),
                $message,
            ]);
        }
    }

    if ($handle) {
        fclose($handle);
    }

    return $summary;
}

function mpu_tag_partner_action_log_headers(): array
{
    return [
        'timestamp',
        'dry_run',
        'mode',
        'status',
        'tag_term_id',
        'tag_ttid',
        'tag_name',
        'post_id',
        'post_language',
        'target_partner_term_id',
        'target_partner_ttid',
        'message',
    ];
}

function mpu_tag_partner_relationships(string $planPath, string $logPath, bool $dryRun, array $postTypes, array $postStatuses): array
{
    $rows = mpu_tag_partner_read_csv($planPath);
    $log = mpu_tag_partner_open_csv($logPath, mpu_tag_partner_action_log_headers());
    $summary = [
        'mode' => 'relationships',
        'dry_run' => $dryRun ? 1 : 0,
        'plan_rows' => 0,
        'skipped_unready_rows' => 0,
        'posts_checked' => 0,
        'already_has_expected_partner' => 0,
        'already_has_partner_group_other_language' => 0,
        'would_add' => 0,
        'added' => 0,
        'failures' => 0,
        'log' => $logPath,
    ];
    $touchedPartnerTtids = [];

    foreach ($rows as $row) {
        $summary['plan_rows']++;
        if (($row['status'] ?? '') !== 'ready') {
            $summary['skipped_unready_rows']++;
            continue;
        }

        $tagTtid = (int) ($row['tag_ttid'] ?? 0);
        $tagTermId = (int) ($row['tag_term_id'] ?? 0);
        $targetMap = mpu_tag_partner_parse_target_string((string) ($row['partner_term_ids_by_language'] ?? ''));
        $groupTtids = mpu_tag_partner_group_ttid_list($targetMap);
        $postIds = mpu_tag_partner_posts_for_ttid($tagTtid, $postTypes, $postStatuses);

        foreach ($postIds as $postId) {
            $summary['posts_checked']++;
            $postLanguage = mpu_tag_partner_post_language((int) $postId);
            $targetLanguage = isset($targetMap[$postLanguage]) ? $postLanguage : (isset($targetMap['pt']) ? 'pt' : array_key_first($targetMap));
            $target = $targetLanguage !== null && isset($targetMap[$targetLanguage]) ? $targetMap[$targetLanguage] : null;

            if (!$target) {
                $summary['failures']++;
                mpu_tag_partner_log($log, [
                    gmdate('c'),
                    $dryRun ? '1' : '0',
                    'relationships',
                    'failure_missing_target_partner',
                    (string) $tagTermId,
                    (string) $tagTtid,
                    (string) ($row['tag_name'] ?? ''),
                    (string) $postId,
                    $postLanguage,
                    '',
                    '',
                    'No target partner term is available for this post language.',
                ]);
                continue;
            }

            if (mpu_tag_partner_post_has_ttid((int) $postId, (int) $target['ttid'])) {
                $summary['already_has_expected_partner']++;
                mpu_tag_partner_log($log, [
                    gmdate('c'),
                    $dryRun ? '1' : '0',
                    'relationships',
                    'already_has_expected_partner',
                    (string) $tagTermId,
                    (string) $tagTtid,
                    (string) ($row['tag_name'] ?? ''),
                    (string) $postId,
                    $postLanguage,
                    (string) $target['term_id'],
                    (string) $target['ttid'],
                    'Post already has the expected partner term; no relationship added.',
                ]);
                continue;
            }

            $hasOtherLanguagePartnerGroup = mpu_tag_partner_post_has_any_ttid((int) $postId, $groupTtids);
            if ($hasOtherLanguagePartnerGroup) {
                $summary['already_has_partner_group_other_language']++;
            }

            if ($dryRun) {
                $summary['would_add']++;
                mpu_tag_partner_log($log, [
                    gmdate('c'),
                    '1',
                    'relationships',
                    $hasOtherLanguagePartnerGroup ? 'would_add_expected_partner_has_other_language' : 'would_add_partner',
                    (string) $tagTermId,
                    (string) $tagTtid,
                    (string) ($row['tag_name'] ?? ''),
                    (string) $postId,
                    $postLanguage,
                    (string) $target['term_id'],
                    (string) $target['ttid'],
                    $hasOtherLanguagePartnerGroup ? 'Dry-run: would add expected language partner relationship; another language sibling is already present.' : 'Dry-run: would add partner relationship.',
                ]);
                continue;
            }

            if (mpu_tag_partner_add_ttid((int) $postId, (int) $target['ttid'])) {
                $summary['added']++;
                $touchedPartnerTtids[] = (int) $target['ttid'];
                mpu_tag_partner_log($log, [
                    gmdate('c'),
                    '0',
                    'relationships',
                    'added_partner',
                    (string) $tagTermId,
                    (string) $tagTtid,
                    (string) ($row['tag_name'] ?? ''),
                    (string) $postId,
                    $postLanguage,
                    (string) $target['term_id'],
                    (string) $target['ttid'],
                    'Added partner relationship.',
                ]);
            } else {
                $summary['failures']++;
                mpu_tag_partner_log($log, [
                    gmdate('c'),
                    '0',
                    'relationships',
                    'failure_add_partner',
                    (string) $tagTermId,
                    (string) $tagTtid,
                    (string) ($row['tag_name'] ?? ''),
                    (string) $postId,
                    $postLanguage,
                    (string) $target['term_id'],
                    (string) $target['ttid'],
                    'Database insert failed while adding partner relationship.',
                ]);
            }
        }
    }

    if (!$dryRun) {
        $touchedPartnerTtids = array_values(array_unique(array_filter($touchedPartnerTtids)));
        if ($touchedPartnerTtids) {
            wp_update_term_count_now($touchedPartnerTtids, 'partner');
        }
    }

    if ($log) {
        fclose($log);
    }

    return $summary;
}

function mpu_tag_partner_delete_tags(string $planPath, string $logPath, bool $dryRun, array $postTypes, array $postStatuses): array
{
    $rows = mpu_tag_partner_read_csv($planPath);
    $log = mpu_tag_partner_open_csv($logPath, mpu_tag_partner_action_log_headers());
    $summary = [
        'mode' => 'delete-tags',
        'dry_run' => $dryRun ? 1 : 0,
        'plan_rows' => 0,
        'skipped_unready_rows' => 0,
        'skipped_missing_tags' => 0,
        'skipped_unmigrated_posts' => 0,
        'skipped_uncovered_relationships' => 0,
        'would_delete' => 0,
        'deleted' => 0,
        'failures' => 0,
        'log' => $logPath,
    ];

    foreach ($rows as $row) {
        $summary['plan_rows']++;
        if (($row['status'] ?? '') !== 'ready') {
            $summary['skipped_unready_rows']++;
            continue;
        }

        $tagTermId = (int) ($row['tag_term_id'] ?? 0);
        $tagTtid = (int) ($row['tag_ttid'] ?? 0);
        $tagLanguage = (string) ($row['tag_language_code'] ?? '');
        $term = $tagTermId > 0 ? mpu_tag_partner_run_in_language($tagLanguage, static function () use ($tagTermId) {
            return get_term($tagTermId, 'post_tag');
        }) : null;
        if (!$term || is_wp_error($term)) {
            $summary['skipped_missing_tags']++;
            continue;
        }

        $targetMap = mpu_tag_partner_parse_target_string((string) ($row['partner_term_ids_by_language'] ?? ''));
        $groupTtids = mpu_tag_partner_group_ttid_list($targetMap);
        $coveredPostIds = mpu_tag_partner_posts_for_ttid($tagTtid, $postTypes, $postStatuses);
        $allObjectIds = mpu_tag_partner_all_relationship_object_ids($tagTtid);
        $uncovered = array_values(array_diff($allObjectIds, $coveredPostIds));

        if ($uncovered) {
            $summary['skipped_uncovered_relationships']++;
            mpu_tag_partner_log($log, [
                gmdate('c'),
                $dryRun ? '1' : '0',
                'delete-tags',
                'skip_uncovered_relationships',
                (string) $tagTermId,
                (string) $tagTtid,
                (string) ($row['tag_name'] ?? ''),
                '',
                '',
                '',
                '',
                'Tag has relationships outside the selected post-types/statuses: ' . mpu_tag_partner_pipe($uncovered),
            ]);
            continue;
        }

        $unmigrated = [];
        foreach ($coveredPostIds as $postId) {
            $postLanguage = mpu_tag_partner_post_language((int) $postId);
            $targetLanguage = isset($targetMap[$postLanguage]) ? $postLanguage : (isset($targetMap['pt']) ? 'pt' : array_key_first($targetMap));
            $target = $targetLanguage !== null && isset($targetMap[$targetLanguage]) ? $targetMap[$targetLanguage] : null;
            if (!$target || !mpu_tag_partner_post_has_ttid((int) $postId, (int) $target['ttid'])) {
                $unmigrated[] = (string) $postId . ':' . $postLanguage;
            }
        }

        if ($unmigrated) {
            $summary['skipped_unmigrated_posts']++;
            mpu_tag_partner_log($log, [
                gmdate('c'),
                $dryRun ? '1' : '0',
                'delete-tags',
                'skip_unmigrated_posts',
                (string) $tagTermId,
                (string) $tagTtid,
                (string) ($row['tag_name'] ?? ''),
                '',
                '',
                '',
                '',
                'Tag still has posts without the target partner group: ' . mpu_tag_partner_pipe($unmigrated),
            ]);
            continue;
        }

        if ($dryRun) {
            $summary['would_delete']++;
            mpu_tag_partner_log($log, [
                gmdate('c'),
                '1',
                'delete-tags',
                'would_delete_tag',
                (string) $tagTermId,
                (string) $tagTtid,
                (string) ($row['tag_name'] ?? ''),
                '',
                '',
                '',
                '',
                'Dry-run: would delete post_tag term.',
            ]);
            continue;
        }

        $deleted = mpu_tag_partner_run_in_language($tagLanguage, static function () use ($tagTermId) {
            return wp_delete_term($tagTermId, 'post_tag');
        });
        if (is_wp_error($deleted) || !$deleted) {
            $summary['failures']++;
            mpu_tag_partner_log($log, [
                gmdate('c'),
                '0',
                'delete-tags',
                'failure_delete_tag',
                (string) $tagTermId,
                (string) $tagTtid,
                (string) ($row['tag_name'] ?? ''),
                '',
                '',
                '',
                '',
                is_wp_error($deleted) ? $deleted->get_error_message() : 'wp_delete_term returned false.',
            ]);
            continue;
        }

        $summary['deleted']++;
        mpu_tag_partner_log($log, [
            gmdate('c'),
            '0',
            'delete-tags',
            'deleted_tag',
            (string) $tagTermId,
            (string) $tagTtid,
            (string) ($row['tag_name'] ?? ''),
            '',
            '',
            '',
            '',
            'Deleted post_tag term.',
        ]);
    }

    if ($log) {
        fclose($log);
    }

    return $summary;
}

if (!function_exists('get_term')) {
    fwrite(STDERR, "This script must run inside WordPress through wp eval-file.\n");
    exit(1);
}

if (!taxonomy_exists('partner') || !taxonomy_exists('post_tag')) {
    fwrite(STDERR, "Required taxonomies are not registered: partner and/or post_tag.\n");
    exit(1);
}

$args = mpu_tag_partner_parse_args();
$mode = (string) ($args['mode'] ?? 'scan');
$planPath = (string) ($args['plan'] ?? '');
$logPath = (string) ($args['log'] ?? '');
$dryRun = mpu_tag_partner_bool_arg($args, 'dry-run', true);
$postTypes = mpu_tag_partner_csv_list((string) ($args['post-types'] ?? 'post'), ['post']);
$postStatuses = mpu_tag_partner_csv_list((string) ($args['post-statuses'] ?? 'any'), ['any']);

if ($planPath === '') {
    fwrite(STDERR, "Missing required arg: plan=/path/to/plan.csv\n");
    exit(1);
}

try {
    if ($mode === 'scan') {
        $summary = mpu_tag_partner_scan($planPath, $postTypes, $postStatuses);
    } elseif ($mode === 'relationships') {
        if (!is_readable($planPath)) {
            throw new RuntimeException("Plan CSV is not readable: {$planPath}");
        }
        $summary = mpu_tag_partner_relationships($planPath, $logPath, $dryRun, $postTypes, $postStatuses);
    } elseif ($mode === 'delete-tags') {
        if (!is_readable($planPath)) {
            throw new RuntimeException("Plan CSV is not readable: {$planPath}");
        }
        $summary = mpu_tag_partner_delete_tags($planPath, $logPath, $dryRun, $postTypes, $postStatuses);
    } else {
        throw new RuntimeException("Unknown mode: {$mode}. Use scan, relationships, or delete-tags.");
    }
} catch (Throwable $exception) {
    fwrite(STDERR, $exception->getMessage() . PHP_EOL);
    exit(1);
}

$message = 'Matching tag to partner migration summary: ' . wp_json_encode($summary);
if (class_exists('WP_CLI')) {
    WP_CLI::log($message);
} else {
    fwrite(STDOUT, $message . PHP_EOL);
}

if (isset($summary['failures']) && (int) $summary['failures'] > 0) {
    exit(1);
}
