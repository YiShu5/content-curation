"""Library scope configuration and archive inventory tests.

Run: blog/.venv/bin/python blog/test_library_scopes.py
"""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import library_scopes


ROOT = Path(__file__).parent.parent
CONFIG_PATH = ROOT / "config" / "library-scopes.json"


def _write_metadata(root, directory, payload=None, raw=None):
    target = root / directory
    target.mkdir()
    metadata = target / "metadata.json"
    if raw is not None:
        metadata.write_text(raw, encoding="utf-8")
    elif payload is not None:
        metadata.write_text(json.dumps(payload), encoding="utf-8")
    return target


def _completed(record_id, **extra):
    return {"id": record_id, "rewrite_complete": True, **extra}


def test_confirmed_config_parses_with_expected_partition_counts():
    config = library_scopes.load_scope_config(CONFIG_PATH)
    expected_ai_core = frozenset({
        "hR1-I0YPy3U", "xpeRVyFFy_Q", "oHwUD9b9_pg", "z4gueKVs6Bo",
        "Mxs4erDxOEE", "a9T9kWwpaNg", "W_wW6AFrqQo", "Ju8LVdvuxGM",
        "audio-e236dbe679b4d0e9", "ff3j4olCUig", "bAZclpZwl-E", "BacJ6sEhqMo",
        "tu4rU4YD1Jk", "CIDVbaXWp64", "694gEFJNvlY", "x8qdqWIVVTA",
        "KIGVHE7aKSU", "krdrkl38nRw", "JF6XIixstmQ", "vif8NQcjVf0",
        "aR20FWCCjAs", "wgDzOSPbTqg", "yUmDRxV0krg", "fGKNUvivvnc",
        "1pZQkhexEJg", "sgD-sw0RW78", "_PioN-CpOP0", "W2HVdB4Jbjs",
        "qyH3NxFz3Aw", "7xTGNNLPyMI", "JTL0yp85FsE", "7LWTZqksmSg",
    })
    expected_cross_domain = frozenset({
        "JNu6c4G6q5M", "pv1TUJSEM2k", "XwfUzW32cIA", "_FBivfgOvuE",
        "1M3Vdl6DRkU", "yfafpyhB-8E", "XROaLetSxg0", "nepKKz-MzFM",
        "YAyYCdCkwo4", "jHECsr9GCs8", "PCypBUVhff8", "H9rF1CSSh-w",
        "WEDIj9JBTC8",
    })

    assert config.version == 1
    assert len(config.records) == 45
    assert config.counts == {"ai_core": 32, "cross_domain": 13}
    assert len(config.by_id) == 45
    assert frozenset(record.id for record in config.records if record.scope == "ai_core") == expected_ai_core
    assert frozenset(record.id for record in config.records if record.scope == "cross_domain") == expected_cross_domain
    print("✓ confirmed scope config parses with 32 AI core and 13 cross-domain records")


def test_config_rejects_empty_ids_invalid_scopes_and_duplicate_ids():
    payload = {
        "version": 1,
        "records": [
            {"id": "", "scope": "ai_core"},
            {"id": "dup", "scope": "ai_core"},
            {"id": "dup", "scope": "cross_domain"},
            {"id": "bad", "scope": "other"},
        ],
    }

    try:
        library_scopes.parse_scope_config(payload, source="fixture")
    except library_scopes.ScopeConfigError as error:
        assert "empty_id" in error.codes
        assert "duplicate_id" in error.codes
        assert "invalid_scope" in error.codes
        assert "dup" in error.ids_for("duplicate_id")
        assert "bad" in error.ids_for("invalid_scope")
    else:
        raise AssertionError("invalid scope config must be rejected")
    print("✓ scope config rejects empty IDs, duplicate IDs, and invalid scopes")


def test_config_rejects_non_string_nonhashable_scopes_without_traceback():
    payload = {
        "version": 1,
        "records": [
            {"id": "bad-list", "scope": []},
            {"id": "bad-dict", "scope": {}},
        ],
    }

    try:
        library_scopes.parse_scope_config(payload, source="nonhashable-scope")
    except library_scopes.ScopeConfigError as error:
        assert error.codes == {"invalid_scope"}
        assert frozenset(error.ids_for("invalid_scope")) == {"bad-list", "bad-dict"}
    else:
        raise AssertionError("non-string scopes must be rejected structurally")
    print("✓ non-string non-hashable scopes are structured validation errors")


def test_config_rejects_non_exact_and_non_string_ids_without_normalizing():
    invalid_ids = (
        " padded-id",
        "padded-id ",
        "line\nbreak",
        "tab\tid",
        "null\x00byte",
        "",
        "   ",
        None,
        1,
        [],
        {},
    )

    for invalid_id in invalid_ids:
        try:
            library_scopes.parse_scope_config({
                "version": 1,
                "records": [{"id": invalid_id, "scope": "ai_core"}],
            }, source="exact-id-fixture")
        except library_scopes.ScopeConfigError as error:
            assert error.codes <= {"empty_id", "invalid_id"}, (invalid_id, error.codes)
            assert error.codes, invalid_id
        else:
            raise AssertionError(f"non-exact mapping ID must be rejected: {invalid_id!r}")
    print("✓ mapping IDs are validated byte-for-character without normalization")


def test_config_rejects_boolean_version_and_invalid_utf8_without_traceback():
    try:
        library_scopes.parse_scope_config({"version": True, "records": []}, source="bool-version")
    except library_scopes.ScopeConfigError as error:
        assert error.codes == {"invalid_version"}
    else:
        raise AssertionError("boolean version must not be accepted as version 1")

    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "invalid-utf8.json"
        path.write_bytes(b"\xff")
        try:
            library_scopes.load_scope_config(path)
        except library_scopes.ScopeConfigError as error:
            assert error.codes == {"config_invalid_json"}
        else:
            raise AssertionError("invalid UTF-8 config must become a structured config error")
    print("✓ boolean version and invalid UTF-8 config are rejected structurally")


def test_inventory_passes_only_when_every_completed_public_record_is_mapped():
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [
            {"id": "ai-1", "scope": "ai_core"},
            {"id": "cross-1", "scope": "cross_domain"},
        ],
    })
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_metadata(root, "one", _completed("ai-1"))
        _write_metadata(root, "two", _completed("cross-1"))

        report = library_scopes.validate_inventory(config, root)

    assert report.ok
    assert report.public_completed_count == 2
    assert report.unmapped_ids == ()
    assert report.stale_mapping_ids == ()
    print("✓ mapped completed public archive inventory passes")


def test_inventory_reports_unmapped_completed_public_record_id():
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [{"id": "mapped", "scope": "ai_core"}],
    })
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_metadata(root, "mapped", _completed("mapped"))
        _write_metadata(root, "new-public", _completed("new-public"))

        report = library_scopes.validate_inventory(config, root)

    assert not report.ok
    assert report.unmapped_ids == ("new-public",)
    print("✓ unmapped completed public record is reported by ID")


def test_inventory_reports_stale_mapping_id():
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [
            {"id": "present", "scope": "ai_core"},
            {"id": "gone", "scope": "cross_domain"},
        ],
    })
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_metadata(root, "present", _completed("present"))

        report = library_scopes.validate_inventory(config, root)

    assert not report.ok
    assert report.stale_mapping_ids == ("gone",)
    print("✓ stale mapping is reported by ID")


def test_inventory_ignores_nonpublic_and_incomplete_records():
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [{"id": "public", "scope": "ai_core"}],
    })
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_metadata(root, "public", _completed("public"))
        _write_metadata(root, "private", _completed("private", is_public=False))
        _write_metadata(root, "legacy-private", _completed("legacy-private", public=False))
        _write_metadata(root, "incomplete", {"id": "incomplete", "rewrite_complete": False})

        report = library_scopes.validate_inventory(config, root)

    assert report.ok
    assert report.public_completed_ids == ("public",)
    print("✓ non-public and incomplete records do not become mapping requirements")


def test_public_completed_conflicting_visibility_flags_fail_closed():
    assert library_scopes.is_public_completed(_completed("public"))
    assert not library_scopes.is_public_completed(_completed(
        "conflict-public-false", is_public=True, public=False
    ))
    assert not library_scopes.is_public_completed(_completed(
        "conflict-is-public-false", is_public=False, public=True
    ))
    print("✓ either explicit false visibility flag makes a record non-public")


def test_public_completed_rejects_malformed_visibility_values_fail_closed():
    malformed_values = ("false", "true", 0, 1, None, [], {})

    assert library_scopes.is_public_completed(_completed(
        "both-true", is_public=True, public=True
    ))
    for field in ("is_public", "public"):
        for value in malformed_values:
            assert not library_scopes.is_public_completed(
                _completed(f"bad-{field}", **{field: value})
            ), (field, value)
    print("✓ explicit visibility values must be strict booleans")


def test_public_completed_rejects_non_mapping_metadata_roots():
    for metadata in ([], "metadata", None):
        assert library_scopes.is_public_completed(metadata) is False
    print("✓ non-object metadata roots are never public completed records")


def test_metadata_record_id_requires_an_explicit_exact_nonempty_string():
    invalid_metadata = (
        {},
        {"id": None},
        {"id": 42},
        {"id": ""},
        {"id": "   "},
        {"id": " padded-id "},
        {"id": "line\nbreak"},
        {"id": "tab\tid"},
        {"id": "null\x00byte"},
    )

    for metadata in invalid_metadata:
        assert library_scopes.metadata_record_id(metadata) is None, metadata
    assert library_scopes.metadata_record_id({"id": "valid-id"}) == "valid-id"
    print("✓ metadata IDs must be explicit exact non-empty strings")


def test_inventory_and_config_use_the_same_exact_id_contract():
    invalid_ids = (" padded", "padded ", "line\nbreak", "tab\tid", "null\x00byte")

    for index, invalid_id in enumerate(invalid_ids):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_metadata(root, f"record-{index}", _completed(invalid_id))
            config = library_scopes.parse_scope_config({"version": 1, "records": []})
            report = library_scopes.validate_inventory(config, root)

        assert report.public_completed_ids == (), invalid_id
        assert report.metadata_invalid_ids == (f"record-{index}",), invalid_id
        assert report.metadata_issues[0].code == "metadata_invalid_id", invalid_id
    print("✓ archive inventory and mapping config share the exact ID contract")


def test_inventory_keeps_explicitly_mapped_nonpublic_ids_stale():
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [
            {"id": "public", "scope": "ai_core"},
            {"id": "private", "scope": "ai_core"},
            {"id": "legacy-private", "scope": "cross_domain"},
            {"id": "conflict-public-false", "scope": "ai_core"},
            {"id": "conflict-is-public-false", "scope": "cross_domain"},
        ],
    })
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_metadata(root, "public", _completed("public"))
        _write_metadata(root, "private", _completed("private", is_public=False))
        _write_metadata(root, "legacy-private", _completed("legacy-private", public=False))
        _write_metadata(root, "conflict-public-false", _completed(
            "conflict-public-false", is_public=True, public=False
        ))
        _write_metadata(root, "conflict-is-public-false", _completed(
            "conflict-is-public-false", is_public=False, public=True
        ))

        report = library_scopes.validate_inventory(config, root)

    assert not report.ok
    assert report.public_completed_ids == ("public",)
    assert report.stale_mapping_ids == (
        "conflict-is-public-false", "conflict-public-false",
        "legacy-private", "private",
    )
    print("✓ explicitly mapped non-public IDs remain stale mappings")


def test_candidate_directories_only_exclude_the_exact_quarantine_name():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in (
            "ordinary",
            "_legitimate_content",
            "_duplicates_quarantine",
            "_duplicates_quarantine_backup",
            ".legitimate_content",
        ):
            (root / name).mkdir()

        names = tuple(
            path.name
            for path in library_scopes.iter_archive_candidate_directories(root)
        )

    assert names == (
        ".legitimate_content",
        "_duplicates_quarantine_backup",
        "_legitimate_content",
        "ordinary",
    )
    print("✓ candidate directories exclude only the exact quarantine name")


def test_inventory_ignores_internal_archive_maintenance_directories():
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [{"id": "public", "scope": "ai_core"}],
    })
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_metadata(root, "public", _completed("public"))
        (root / "_duplicates_quarantine" / "nested").mkdir(parents=True)

        report = library_scopes.validate_inventory(config, root)

    assert report.ok
    assert report.public_completed_ids == ("public",)
    assert report.metadata_missing_ids == ()
    assert report.metadata_invalid_ids == ()
    assert report.stale_mapping_ids == ()
    print("✓ internal archive maintenance directories are outside public inventory")


def test_inventory_diagnoses_missing_or_invalid_metadata():
    config = library_scopes.parse_scope_config({"version": 1, "records": []})
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "missing").mkdir()
        _write_metadata(root, "broken", raw="{not json")
        _write_metadata(root, "bad-id", {"id": [], "rewrite_complete": True})
        _write_metadata(root, "root-list", [])
        _write_metadata(root, "root-string", raw='"metadata"')
        _write_metadata(root, "root-null", raw="null")

        report = library_scopes.validate_inventory(config, root)

    assert not report.ok
    assert report.metadata_missing_ids == ("missing",)
    assert report.metadata_invalid_ids == (
        "bad-id", "broken", "root-list", "root-null", "root-string",
    )
    assert {
        issue.directory_name: issue.code for issue in report.metadata_issues
    } == {
        "missing": "metadata_missing",
        "broken": "metadata_invalid_json",
        "bad-id": "metadata_invalid_id",
        "root-list": "metadata_root_not_object",
        "root-string": "metadata_root_not_object",
        "root-null": "metadata_root_not_object",
    }
    print("✓ missing and invalid metadata have precise diagnostics")


def test_archive_metadata_inspection_classifies_expected_failures():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        missing = root / "missing"
        missing.mkdir()
        broken = _write_metadata(root, "broken", raw="{not json")
        root_list = _write_metadata(root, "root-list", [])
        root_string = _write_metadata(root, "root-string", raw='"metadata"')
        root_null = _write_metadata(root, "root-null", raw="null")
        invalid_id = _write_metadata(root, "invalid-id", _completed(" padded "))
        unreadable = _write_metadata(root, "unreadable", _completed("unreadable"))
        valid = _write_metadata(root, "valid", _completed("valid-id"))

        original_read_text = Path.read_text

        def read_text_with_error(path, *args, **kwargs):
            if path.parent.name == "unreadable":
                raise OSError("simulated read failure")
            return original_read_text(path, *args, **kwargs)

        with patch.object(Path, "read_text", read_text_with_error):
            entries = {
                directory.name: library_scopes.inspect_archive_directory(directory)
                for directory in (
                    missing, broken, root_list, root_string, root_null,
                    invalid_id, unreadable, valid,
                )
            }

    assert entries["missing"].issue.code == "metadata_missing"
    assert entries["broken"].issue.code == "metadata_invalid_json"
    assert entries["root-list"].issue.code == "metadata_root_not_object"
    assert entries["root-string"].issue.code == "metadata_root_not_object"
    assert entries["root-null"].issue.code == "metadata_root_not_object"
    assert entries["invalid-id"].issue.code == "metadata_invalid_id"
    assert entries["unreadable"].issue.code == "metadata_read_error"
    assert entries["unreadable"].issue.exception_type == "OSError"
    assert entries["valid"].issue is None
    assert entries["valid"].record_id == "valid-id"
    print("✓ archive metadata inspection classifies expected failures")


def test_archive_metadata_inspection_does_not_swallow_programming_errors():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        directory = _write_metadata(root, "valid", _completed("valid-id"))
        with patch.object(
            library_scopes.json, "loads", side_effect=RuntimeError("programming error")
        ):
            try:
                library_scopes.inspect_archive_directory(directory)
            except RuntimeError as error:
                assert str(error) == "programming error"
            else:
                raise AssertionError("unexpected programming errors must propagate")
    print("✓ archive metadata inspection propagates programming errors")


def test_duplicate_public_archive_ids_are_grouped_before_inventory_deduplication():
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [
            {"id": "same-two", "scope": "ai_core"},
            {"id": "same-three", "scope": "cross_domain"},
            {"id": "unique", "scope": "ai_core"},
        ],
    })
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_metadata(root, "two-b", _completed("same-two"))
        _write_metadata(root, "two-a", _completed("same-two"))
        _write_metadata(root, "three-c", _completed("same-three"))
        _write_metadata(root, "three-a", _completed("same-three"))
        _write_metadata(root, "three-b", _completed("same-three"))
        _write_metadata(root, "unique", _completed("unique"))
        _write_metadata(root, "private-same", _completed("same-two", is_public=False))
        _write_metadata(
            root, "incomplete-same", _completed("same-three", rewrite_complete=False)
        )
        quarantine = root / "_duplicates_quarantine"
        quarantine.mkdir()
        (quarantine / "metadata.json").write_text(
            json.dumps(_completed("same-two")), encoding="utf-8"
        )

        entries = tuple(
            library_scopes.inspect_archive_directory(directory)
            for directory in library_scopes.iter_archive_candidate_directories(root)
        )
        duplicates = library_scopes.duplicate_public_archive_ids(entries)
        report = library_scopes.validate_inventory(config, root)

    assert dict(duplicates) == {
        "same-three": ("three-a", "three-b", "three-c"),
        "same-two": ("two-a", "two-b"),
    }
    assert dict(report.duplicate_archive_id_locations) == dict(duplicates)
    assert report.public_completed_ids == ("same-three", "same-two", "unique")
    assert report.statistics(config)["duplicate_archive_ids"] == 2
    assert not report.ok
    print("✓ duplicate public archive IDs retain every conflicting directory")


def test_validator_cli_keeps_archive_and_config_duplicate_diagnostics_separate():
    validator = ROOT / "scripts" / "validate_library_scopes.py"
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        archive = root / "archive"
        archive.mkdir()
        _write_metadata(archive, "dir-b", _completed("same-id"))
        _write_metadata(archive, "dir-a", _completed("same-id"))

        valid_config = root / "valid-config.json"
        valid_config.write_text(json.dumps({
            "version": 1,
            "records": [{"id": "same-id", "scope": "ai_core"}],
        }), encoding="utf-8")
        archive_result = subprocess.run(
            [
                sys.executable, str(validator),
                "--config", str(valid_config),
                "--archive-root", str(archive),
            ],
            text=True,
            capture_output=True,
            check=False,
        )

        duplicate_config = root / "duplicate-config.json"
        duplicate_config.write_text(json.dumps({
            "version": 1,
            "records": [
                {"id": "same-id", "scope": "ai_core"},
                {"id": "same-id", "scope": "cross_domain"},
            ],
        }), encoding="utf-8")
        config_result = subprocess.run(
            [
                sys.executable, str(validator),
                "--config", str(duplicate_config),
                "--archive-root", str(archive),
            ],
            text=True,
            capture_output=True,
            check=False,
        )

    assert archive_result.returncode == 1
    assert "duplicate archive IDs: 1" in archive_result.stdout
    assert "duplicate archive ID: same-id directories: dir-a, dir-b" in archive_result.stdout
    assert "duplicate mappings: 0" in archive_result.stdout
    assert config_result.returncode == 2
    assert "duplicate mappings: 1" in config_result.stderr
    assert "duplicate archive ID:" not in config_result.stdout + config_result.stderr
    print("✓ CLI keeps archive and mapping duplicate diagnostics separate")


def test_empty_archive_fails_instead_of_claiming_coverage():
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [{"id": "configured", "scope": "ai_core"}],
    })
    with TemporaryDirectory() as tmp:
        report = library_scopes.validate_inventory(config, Path(tmp))

    assert not report.ok
    assert report.archive_empty
    assert report.public_completed_count == 0
    assert report.stale_mapping_ids == ()  # empty roots are inconclusive, not stale
    print("✓ empty archive cannot masquerade as complete coverage")


def test_runtime_scope_lookup_is_fail_closed_for_unmapped_records():
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [{"id": "mapped", "scope": "ai_core"}],
    })

    assert config.scope_for("mapped") == "ai_core"
    assert config.scope_for("unmapped") is None
    print("✓ unmapped runtime records have no default library scope")


if __name__ == "__main__":
    test_confirmed_config_parses_with_expected_partition_counts()
    test_config_rejects_empty_ids_invalid_scopes_and_duplicate_ids()
    test_config_rejects_non_string_nonhashable_scopes_without_traceback()
    test_config_rejects_non_exact_and_non_string_ids_without_normalizing()
    test_config_rejects_boolean_version_and_invalid_utf8_without_traceback()
    test_inventory_passes_only_when_every_completed_public_record_is_mapped()
    test_inventory_reports_unmapped_completed_public_record_id()
    test_inventory_reports_stale_mapping_id()
    test_inventory_ignores_nonpublic_and_incomplete_records()
    test_public_completed_conflicting_visibility_flags_fail_closed()
    test_public_completed_rejects_malformed_visibility_values_fail_closed()
    test_public_completed_rejects_non_mapping_metadata_roots()
    test_metadata_record_id_requires_an_explicit_exact_nonempty_string()
    test_inventory_and_config_use_the_same_exact_id_contract()
    test_inventory_keeps_explicitly_mapped_nonpublic_ids_stale()
    test_candidate_directories_only_exclude_the_exact_quarantine_name()
    test_inventory_ignores_internal_archive_maintenance_directories()
    test_inventory_diagnoses_missing_or_invalid_metadata()
    test_archive_metadata_inspection_classifies_expected_failures()
    test_archive_metadata_inspection_does_not_swallow_programming_errors()
    test_duplicate_public_archive_ids_are_grouped_before_inventory_deduplication()
    test_validator_cli_keeps_archive_and_config_duplicate_diagnostics_separate()
    test_empty_archive_fails_instead_of_claiming_coverage()
    test_runtime_scope_lookup_is_fail_closed_for_unmapped_records()
    print("\n全部通过 ✅")
