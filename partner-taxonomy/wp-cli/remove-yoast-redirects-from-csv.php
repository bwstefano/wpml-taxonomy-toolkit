<?php
/**
 * Remove Yoast Premium redirects listed in a CSV export/import file.
 *
 * Usage:
 *   wp --url=https://example.org eval-file remove-yoast-redirects-from-csv.php -- \
 *     input=/path/to/redirects.csv dry-run=1 log=/path/to/log.csv
 *
 * Expected CSV headers:
 *   Origin,Target,Type,Format
 *
 * The script deletes only exact matches by origin, target, type, and format by
 * default. This avoids removing a pre-existing redirect that happens to share
 * an origin with an imported row.
 *
 * Optional args:
 *   dry-run=1|0       Default 1.
 *   match-target=1|0  Default 1. When 0, deletes by origin only.
 *   log=/path.csv     Optional action log.
 */

if ( ! defined( 'ABSPATH' ) ) {
	fwrite( STDERR, "This script must be run through WP-CLI.\n" );
	exit( 1 );
}

function partner_redirect_undo_parse_assoc_args() {
	$parsed = [];
	if ( isset( $GLOBALS['assoc_args'] ) && is_array( $GLOBALS['assoc_args'] ) ) {
		$parsed = $GLOBALS['assoc_args'];
	}

	$argv = isset( $GLOBALS['argv'] ) && is_array( $GLOBALS['argv'] ) ? $GLOBALS['argv'] : [];
	foreach ( $argv as $argument ) {
		if ( preg_match( '/^--([^=]+)=(.*)$/', (string) $argument, $matches ) ) {
			$parsed[ $matches[1] ] = $matches[2];
		}
		elseif ( preg_match( '/^([^=]+)=(.*)$/', (string) $argument, $matches ) ) {
			$parsed[ $matches[1] ] = $matches[2];
		}
	}

	return $parsed;
}

$args = partner_redirect_undo_parse_assoc_args();

$input        = isset( $args['input'] ) ? $args['input'] : '';
$dry_run      = ! isset( $args['dry-run'] ) || ! in_array( strtolower( (string) $args['dry-run'] ), [ '0', 'false', 'no' ], true );
$match_target = ! isset( $args['match-target'] ) || ! in_array( strtolower( (string) $args['match-target'] ), [ '0', 'false', 'no' ], true );
$log_path     = isset( $args['log'] ) ? $args['log'] : '';

if ( $input === '' ) {
	fwrite( STDERR, "Missing required arg: input=/path/to/redirects.csv\n" );
	exit( 1 );
}

if ( ! is_readable( $input ) ) {
	fwrite( STDERR, "Input CSV is not readable: {$input}\n" );
	exit( 1 );
}

if ( ! class_exists( 'WPSEO_Redirect_Manager' ) || ! class_exists( 'WPSEO_Redirect' ) ) {
	fwrite( STDERR, "Yoast Premium redirect classes were not found. Is Yoast SEO Premium active?\n" );
	exit( 1 );
}

function partner_redirect_undo_normalize_header( $header ) {
	$header = preg_replace( '/^\xEF\xBB\xBF/', '', (string) $header );
	return strtolower( trim( $header ) );
}

function partner_redirect_undo_bool_text( $value ) {
	return $value ? '1' : '0';
}

function partner_redirect_undo_open_log( $log_path ) {
	if ( $log_path === '' ) {
		return null;
	}

	$handle = fopen( $log_path, 'w' );
	if ( ! $handle ) {
		fwrite( STDERR, "Could not open log for writing: {$log_path}\n" );
		exit( 1 );
	}

	fputcsv(
		$handle,
		[
			'timestamp',
			'dry_run',
			'status',
			'csv_origin',
			'stored_origin',
			'csv_target',
			'stored_target',
			'csv_type',
			'stored_type',
			'csv_format',
			'stored_format',
			'message',
		]
	);

	return $handle;
}

function partner_redirect_undo_log( $handle, $dry_run, $status, $csv_redirect, $stored_redirect, $message ) {
	if ( ! $handle ) {
		return;
	}

	fputcsv(
		$handle,
		[
			gmdate( 'c' ),
			partner_redirect_undo_bool_text( $dry_run ),
			$status,
			$csv_redirect ? $csv_redirect->get_origin() : '',
			$stored_redirect ? $stored_redirect->get_origin() : '',
			$csv_redirect ? $csv_redirect->get_target() : '',
			$stored_redirect ? $stored_redirect->get_target() : '',
			$csv_redirect ? $csv_redirect->get_type() : '',
			$stored_redirect ? $stored_redirect->get_type() : '',
			$csv_redirect ? $csv_redirect->get_format() : '',
			$stored_redirect ? $stored_redirect->get_format() : '',
			$message,
		]
	);
}

$input_handle = fopen( $input, 'r' );
if ( ! $input_handle ) {
	fwrite( STDERR, "Could not open input CSV: {$input}\n" );
	exit( 1 );
}

$headers = fgetcsv( $input_handle );
if ( ! is_array( $headers ) ) {
	fwrite( STDERR, "Input CSV is empty: {$input}\n" );
	exit( 1 );
}

$header_map = [];
foreach ( $headers as $index => $header ) {
	$header_map[ partner_redirect_undo_normalize_header( $header ) ] = $index;
}

foreach ( [ 'origin', 'target', 'type', 'format' ] as $required_header ) {
	if ( ! array_key_exists( $required_header, $header_map ) ) {
		fwrite( STDERR, "Missing required CSV header: {$required_header}\n" );
		exit( 1 );
	}
}

$manager    = new WPSEO_Redirect_Manager();
$log_handle = partner_redirect_undo_open_log( $log_path );
$counts     = [
	'rows'             => 0,
	'would_delete'     => 0,
	'deleted'          => 0,
	'skipped_missing'  => 0,
	'skipped_mismatch' => 0,
	'failures'         => 0,
];

while ( ( $row = fgetcsv( $input_handle ) ) !== false ) {
	$counts['rows']++;

	$origin = isset( $row[ $header_map['origin'] ] ) ? trim( $row[ $header_map['origin'] ] ) : '';
	$target = isset( $row[ $header_map['target'] ] ) ? trim( $row[ $header_map['target'] ] ) : '';
	$type   = isset( $row[ $header_map['type'] ] ) ? trim( $row[ $header_map['type'] ] ) : '301';
	$format = isset( $row[ $header_map['format'] ] ) ? trim( $row[ $header_map['format'] ] ) : 'plain';

	if ( $origin === '' ) {
		$counts['skipped_missing']++;
		partner_redirect_undo_log( $log_handle, $dry_run, 'skipped_missing_origin', null, null, 'CSV row has no origin.' );
		continue;
	}

	$csv_redirect    = new WPSEO_Redirect( $origin, $target, $type, $format );
	$stored_redirect = $manager->get_redirect( $csv_redirect->get_origin() );

	if ( ! $stored_redirect ) {
		$counts['skipped_missing']++;
		partner_redirect_undo_log( $log_handle, $dry_run, 'skipped_missing', $csv_redirect, null, 'No stored redirect found for this origin.' );
		continue;
	}

	$matches = true;
	if ( $match_target ) {
		$matches = (
			(string) $stored_redirect->get_target() === (string) $csv_redirect->get_target()
			&& (int) $stored_redirect->get_type() === (int) $csv_redirect->get_type()
			&& (string) $stored_redirect->get_format() === (string) $csv_redirect->get_format()
		);
	}

	if ( ! $matches ) {
		$counts['skipped_mismatch']++;
		partner_redirect_undo_log( $log_handle, $dry_run, 'skipped_mismatch', $csv_redirect, $stored_redirect, 'Origin exists, but target/type/format does not match the CSV row.' );
		continue;
	}

	if ( $dry_run ) {
		$counts['would_delete']++;
		partner_redirect_undo_log( $log_handle, $dry_run, 'would_delete', $csv_redirect, $stored_redirect, 'Dry-run: redirect would be deleted.' );
		continue;
	}

	$delete_redirect = new WPSEO_Redirect( $csv_redirect->get_origin(), '', $csv_redirect->get_type(), $csv_redirect->get_format() );
	if ( $manager->delete_redirects( [ $delete_redirect ] ) ) {
		$counts['deleted']++;
		partner_redirect_undo_log( $log_handle, $dry_run, 'deleted', $csv_redirect, $stored_redirect, 'Redirect deleted.' );
		continue;
	}

	$counts['failures']++;
	partner_redirect_undo_log( $log_handle, $dry_run, 'failure', $csv_redirect, $stored_redirect, 'Yoast did not delete the redirect.' );
}

fclose( $input_handle );
if ( $log_handle ) {
	fclose( $log_handle );
}

printf(
	"Yoast redirect CSV undo complete. rows=%d would_delete=%d deleted=%d skipped_missing=%d skipped_mismatch=%d failures=%d dry_run=%d match_target=%d%s\n",
	$counts['rows'],
	$counts['would_delete'],
	$counts['deleted'],
	$counts['skipped_missing'],
	$counts['skipped_mismatch'],
	$counts['failures'],
	$dry_run ? 1 : 0,
	$match_target ? 1 : 0,
	$log_path ? " log={$log_path}" : ''
);

if ( $counts['failures'] > 0 ) {
	exit( 1 );
}
