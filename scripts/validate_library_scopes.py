#!/usr/bin/env python3
"""Strict, read-only validation for public library display scopes."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "blog"))

from library_scopes import ScopeConfigError, load_scope_config, validate_inventory


def _print_config_error(error: ScopeConfigError) -> None:
    print("Scope configuration is invalid:", file=sys.stderr)
    for issue in error.issues:
        print(f"- [{issue.code}] {issue.message}", file=sys.stderr)
    print(f"empty IDs: {sum(issue.code == 'empty_id' for issue in error.issues)}", file=sys.stderr)
    print(f"duplicate mappings: {sum(issue.code == 'duplicate_id' for issue in error.issues)}", file=sys.stderr)
    print(f"invalid scopes: {sum(issue.code == 'invalid_scope' for issue in error.issues)}", file=sys.stderr)


def _print_report(report, config) -> None:
    stats = report.statistics(config)
    print(f"archive root: {report.archive_root}")
    print(f"public completed: {stats['public_completed']}")
    print(f"mapping records: {stats['mapping_records']}")
    print(f"ai_core: {stats['ai_core']}")
    print(f"cross_domain: {stats['cross_domain']}")
    print(f"unmapped: {stats['unmapped']} {', '.join(report.unmapped_ids)}")
    print(f"stale mappings: {stats['stale_mappings']} {', '.join(report.stale_mapping_ids)}")
    print(f"duplicate mappings: {stats['duplicate_mappings']}")
    print(f"duplicate archive IDs: {stats['duplicate_archive_ids']}")
    for record_id, directory_names in report.duplicate_archive_id_locations.items():
        print(
            f"duplicate archive ID: {record_id} "
            f"directories: {', '.join(directory_names)}"
        )
    print(f"invalid scopes: {stats['invalid_scopes']}")
    print(f"metadata missing: {stats['metadata_missing']} {', '.join(report.metadata_missing_ids)}")
    print(f"metadata invalid: {stats['metadata_invalid']} {', '.join(report.metadata_invalid_ids)}")
    for issue in report.metadata_issues:
        print(
            "metadata issue: "
            f"directory={issue.directory_name} reason={issue.code} "
            f"exception_type={issue.exception_type or '-'}"
        )
    if report.archive_missing:
        print("ERROR: archive root does not exist or is not a directory", file=sys.stderr)
    if report.archive_empty:
        print("ERROR: archive root is empty; coverage cannot be claimed", file=sys.stderr)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "library-scopes.json")
    parser.add_argument("--archive-root", type=Path, help="explicit archive root to inventory")
    parser.add_argument("--config-only", action="store_true", help="validate JSON structure only")
    args = parser.parse_args(argv)
    if args.config_only and args.archive_root:
        parser.error("--config-only cannot be combined with --archive-root")
    if not args.config_only and not args.archive_root:
        parser.error("--archive-root is required for strict inventory validation")

    try:
        config = load_scope_config(args.config)
    except ScopeConfigError as error:
        _print_config_error(error)
        return 2
    if args.config_only:
        print(f"Scope configuration OK: {len(config.records)} records")
        for scope, count in config.counts.items():
            print(f"{scope}: {count}")
        return 0

    report = validate_inventory(config, args.archive_root)
    _print_report(report, config)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
