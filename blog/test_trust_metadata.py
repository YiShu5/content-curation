"""Trust metadata and public library empty-state tests.

Run: blog/.venv/bin/python blog/test_trust_metadata.py
"""

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import app as app_module
import library_scopes
from app import app


@contextmanager
def _archive_fixture(metadata, *, directory="20260730-trust-item"):
    """Point the real archive loader at one controlled metadata file."""
    original_app_file = app_module.__file__
    original_cache = dict(app_module._archive_cache)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        archive_dir = root / "archive" / directory
        archive_dir.mkdir(parents=True)
        metadata_path = archive_dir / "metadata.json"
        metadata_path.write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        app_module.__file__ = str(root / "blog" / "app.py")
        app_module._archive_cache.update(records=[], expiry=0)
        try:
            yield metadata_path
        finally:
            app_module.__file__ = original_app_file
            app_module._archive_cache.clear()
            app_module._archive_cache.update(original_cache)


@contextmanager
def _archive_collection_fixture(entries):
    """Point the loader at several controlled metadata directories."""
    original_app_file = app_module.__file__
    original_cache = dict(app_module._archive_cache)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        paths = {}
        for directory, metadata in entries.items():
            archive_dir = root / "archive" / directory
            archive_dir.mkdir(parents=True)
            metadata_path = archive_dir / "metadata.json"
            metadata_path.write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            paths[directory] = metadata_path
        app_module.__file__ = str(root / "blog" / "app.py")
        app_module._archive_cache.update(records=[], expiry=0)
        try:
            yield paths
        finally:
            app_module.__file__ = original_app_file
            app_module._archive_cache.clear()
            app_module._archive_cache.update(original_cache)


@contextmanager
def _archive_files_fixture(entries):
    """Point the loader at controlled JSON, raw, or missing metadata files."""
    original_app_file = app_module.__file__
    original_cache = dict(app_module._archive_cache)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        archive_root = root / "archive"
        for directory, (kind, value) in entries.items():
            archive_dir = archive_root / directory
            archive_dir.mkdir(parents=True)
            metadata_path = archive_dir / "metadata.json"
            if kind == "json":
                metadata_path.write_text(
                    json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            elif kind == "raw":
                metadata_path.write_text(value, encoding="utf-8")
            elif kind != "missing":
                raise AssertionError(f"unsupported fixture kind: {kind}")
        app_module.__file__ = str(root / "blog" / "app.py")
        app_module._archive_cache.update(records=[], expiry=0)
        try:
            yield archive_root
        finally:
            app_module.__file__ = original_app_file
            app_module._archive_cache.clear()
            app_module._archive_cache.update(original_cache)


def _complete_metadata(**overrides):
    metadata = {
        "rewrite_complete": True,
        "id": "trust-item",
        "title": "显式信任字段测试",
        "platform": "youtube",
        "uploader": "测试上传者",
        "upload_date": "20260730",
        "processed_at": "2026-07-30T08:35:27.123456Z",
        "rewritten_at": "2026-07-30T16:45:59.123+08:00",
        "transcript_available": True,
        "transcript_source": "whisper-local",
        "url": "https://www.youtube.com/watch?v=trust-item",
        "deep_summary": "正文",
    }
    metadata.update(overrides)
    return metadata


def test_loader_and_library_share_public_completed_eligibility_without_rewriting_metadata():
    entries = {
        "20260730-public": _complete_metadata(id="public", title="公开完成内容"),
        "20260730-private": _complete_metadata(
            id="private", title="is_public 隐藏内容", is_public=False
        ),
        "20260730-legacy-private": _complete_metadata(
            id="legacy-private", title="public 隐藏内容", public=False
        ),
        "20260730-incomplete": _complete_metadata(
            id="incomplete", title="未完成内容", rewrite_complete=False
        ),
        "20260730-conflict-public-false": _complete_metadata(
            id="conflict-public-false", title="public false 冲突隐藏内容",
            is_public=True, public=False,
        ),
        "20260730-conflict-is-public-false": _complete_metadata(
            id="conflict-is-public-false", title="is_public false 冲突隐藏内容",
            is_public=False, public=True,
        ),
    }
    with _archive_collection_fixture(entries) as metadata_paths:
        before = {name: path.read_bytes() for name, path in metadata_paths.items()}
        records = app_module.load_archive_records()
        with TemporaryDirectory() as tmp:
            scope_path = Path(tmp) / "library-scopes.json"
            scope_path.write_text(json.dumps({
                "version": 1,
                "records": [
                    {"id": record_id, "scope": "ai_core"}
                    for record_id in (
                        "public", "private", "legacy-private", "incomplete",
                        "conflict-public-false", "conflict-is-public-false",
                    )
                ],
            }), encoding="utf-8")
            original_scope_path = app.config["LIBRARY_SCOPES_PATH"]
            app.config["LIBRARY_SCOPES_PATH"] = str(scope_path)
            try:
                response = app.test_client().get("/library")
            finally:
                app.config["LIBRARY_SCOPES_PATH"] = original_scope_path
        after = {name: path.read_bytes() for name, path in metadata_paths.items()}

    assert [record["id"] for record in records] == ["public"]
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "公开完成内容" in html
    assert "is_public 隐藏内容" not in html
    assert "public 隐藏内容" not in html
    assert "未完成内容" not in html
    assert "public false 冲突隐藏内容" not in html
    assert "is_public false 冲突隐藏内容" not in html
    assert after == before


def test_loader_and_inventory_reject_malformed_visibility_values_without_rewriting_metadata():
    malformed_values = ("false", "true", 0, 1, None, [], {})
    entries = {
        "valid": _complete_metadata(id="valid", title="合法公开内容"),
    }
    for field in ("is_public", "public"):
        for index, value in enumerate(malformed_values):
            entries[f"bad-{field}-{index}"] = _complete_metadata(
                id=f"bad-{field}-{index}",
                title=f"非法可见性 {field} {index}",
                **{field: value},
            )

    with _archive_collection_fixture(entries) as metadata_paths:
        archive_root = next(iter(metadata_paths.values())).parent.parent
        before = {name: path.read_bytes() for name, path in metadata_paths.items()}
        records = app_module.load_archive_records()
        config = library_scopes.parse_scope_config({
            "version": 1,
            "records": [{"id": "valid", "scope": "ai_core"}],
        })
        report = library_scopes.validate_inventory(config, archive_root)
        after = {name: path.read_bytes() for name, path in metadata_paths.items()}

    assert [record["id"] for record in records] == ["valid"]
    assert report.public_completed_ids == ("valid",)
    assert report.ok
    assert after == before


def test_archive_date_requires_exact_ascii_yyyymmdd_calendar_date():
    assert app_module._archive_date("20260101") == "2026-01-01"
    assert app_module._archive_date("20240229") == "2024-02-29"

    invalid_values = (
        "202671",
        "2026011",
        "２０２６０１０１",
        " 20260101",
        "20260101 ",
        "2026-01-01",
        "20260229",
        "20261301",
        "20260001",
        20260101,
        None,
    )
    for invalid_value in invalid_values:
        assert app_module._archive_date(invalid_value) == "", invalid_value


def test_loader_and_inventory_share_the_exact_quarantine_directory_rule():
    entries = {
        "ordinary": _complete_metadata(id="ordinary", title="普通目录"),
        "_legitimate_content": _complete_metadata(
            id="underscore-legitimate", title="合法下划线目录"
        ),
        "_duplicates_quarantine": _complete_metadata(
            id="quarantined", title="隔离内容"
        ),
        "_duplicates_quarantine_backup": _complete_metadata(
            id="quarantine-backup", title="名称相似但合法"
        ),
        ".legitimate_content": _complete_metadata(
            id="dot-legitimate", title="合法点目录"
        ),
    }
    visible_ids = {
        "ordinary", "underscore-legitimate", "quarantine-backup", "dot-legitimate"
    }
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [
            {"id": record_id, "scope": "ai_core"}
            for record_id in sorted(visible_ids)
        ],
    })

    with _archive_collection_fixture(entries) as metadata_paths:
        archive_root = next(iter(metadata_paths.values())).parent.parent
        records = app_module.load_archive_records()
        report = library_scopes.validate_inventory(config, archive_root)

    assert {record["id"] for record in records} == visible_ids
    assert set(report.public_completed_ids) == visible_ids
    assert report.ok


def test_loader_and_inventory_share_strict_ids_without_directory_fallback():
    entries = {
        "valid-directory": _complete_metadata(id="valid-id", title="合法 ID 内容"),
        "missing-id-directory": {
            key: value
            for key, value in _complete_metadata(title="缺失 ID 内容").items()
            if key != "id"
        },
        "null-id-directory": _complete_metadata(id=None, title="null ID 内容"),
        "numeric-id-directory": _complete_metadata(id=42, title="数字 ID 内容"),
        "empty-id-directory": _complete_metadata(id="", title="空 ID 内容"),
        "blank-id-directory": _complete_metadata(id="   ", title="空白 ID 内容"),
        "padded-id-directory": _complete_metadata(
            id=" padded-id ", title="首尾空白 ID 内容"
        ),
    }
    config = library_scopes.parse_scope_config({
        "version": 1,
        "records": [{"id": "valid-id", "scope": "ai_core"}],
    })

    with _archive_collection_fixture(entries) as metadata_paths:
        archive_root = next(iter(metadata_paths.values())).parent.parent
        records = app_module.load_archive_records()
        report = library_scopes.validate_inventory(config, archive_root)
        fallback_response = app.test_client().get("/article/missing-id-directory")

    assert [record["id"] for record in records] == ["valid-id"]
    assert report.public_completed_ids == ("valid-id",)
    assert report.metadata_invalid_ids == (
        "blank-id-directory",
        "empty-id-directory",
        "missing-id-directory",
        "null-id-directory",
        "numeric-id-directory",
        "padded-id-directory",
    )
    assert not report.ok
    assert fallback_response.status_code == 404


def test_loader_logs_safe_diagnostics_and_keeps_other_valid_records():
    entries = {
        "valid": ("json", _complete_metadata(id="valid-id", title="合法内容")),
        "missing": ("missing", None),
        "unreadable": ("json", _complete_metadata(id="unreadable")),
        "broken": ("raw", '{"transcript":"SECRET_TRANSCRIPT"'),
        "root-list": ("json", ["SECRET_TRANSCRIPT"]),
        "root-string": ("json", "SECRET_SUMMARY"),
        "root-null": ("json", None),
        "invalid-id": ("json", _complete_metadata(
            id=" padded-id ",
            transcript="SECRET_TRANSCRIPT",
            deep_summary="SECRET_SUMMARY",
        )),
    }

    original_read_text = Path.read_text

    def read_text_with_error(path, *args, **kwargs):
        if path.parent.name == "unreadable":
            raise OSError("SECRET_OS_ERROR_DETAIL")
        return original_read_text(path, *args, **kwargs)

    with _archive_files_fixture(entries):
        with patch.object(Path, "read_text", read_text_with_error):
            with patch.object(app_module.app.logger, "warning") as warning:
                records = app_module.load_archive_records()

    diagnostics = "\n".join(str(call) for call in warning.call_args_list)
    assert [record["id"] for record in records] == ["valid-id"]
    for directory in (
        "missing", "unreadable", "broken", "root-list", "root-string",
        "root-null", "invalid-id",
    ):
        assert directory in diagnostics
    for reason in (
        "metadata_missing",
        "metadata_read_error",
        "metadata_invalid_json",
        "metadata_root_not_object",
        "metadata_invalid_id",
    ):
        assert reason in diagnostics
    for secret in (
        "SECRET_TRANSCRIPT", "SECRET_SUMMARY", "SECRET_OS_ERROR_DETAIL"
    ):
        assert secret not in diagnostics


def test_loader_does_not_swallow_unexpected_metadata_programming_errors():
    with _archive_fixture(_complete_metadata()):
        with patch.object(
            library_scopes.json, "loads", side_effect=RuntimeError("programming error")
        ):
            try:
                app_module.load_archive_records()
            except RuntimeError as error:
                assert str(error) == "programming error"
            else:
                raise AssertionError("unexpected programming errors must propagate")


def test_loader_excludes_every_duplicate_id_conflict_and_keeps_unique_records():
    entries = {
        "two-b": _complete_metadata(id="same-two", title="重复二 B"),
        "two-a": _complete_metadata(id="same-two", title="重复二 A"),
        "three-c": _complete_metadata(id="same-three", title="重复三 C"),
        "three-a": _complete_metadata(id="same-three", title="重复三 A"),
        "three-b": _complete_metadata(id="same-three", title="重复三 B"),
        "unique": _complete_metadata(id="unique", title="唯一合法内容"),
        "private-conflict": _complete_metadata(
            id="unique", title="非公开同 ID", is_public=False
        ),
    }
    with _archive_collection_fixture(entries):
        with patch.object(app_module.app.logger, "warning") as warning:
            records = app_module.load_archive_records()
        with TemporaryDirectory() as tmp:
            scope_path = Path(tmp) / "library-scopes.json"
            scope_path.write_text(json.dumps({
                "version": 1,
                "records": [
                    {"id": "same-two", "scope": "ai_core"},
                    {"id": "same-three", "scope": "cross_domain"},
                    {"id": "unique", "scope": "ai_core"},
                ],
            }), encoding="utf-8")
            original_scope_path = app.config["LIBRARY_SCOPES_PATH"]
            app.config["LIBRARY_SCOPES_PATH"] = str(scope_path)
            try:
                library_response = app.test_client().get("/library")
                duplicate_detail = app.test_client().get("/article/same-two")

                def search_unique_only(query, searchable_records):
                    assert [record["id"] for record in searchable_records] == ["unique"]
                    return [(searchable_records[0], 0.9)]

                with patch("embeddings.search", side_effect=search_unique_only):
                    search_response = app.test_client().get("/search?q=唯一")
            finally:
                app.config["LIBRARY_SCOPES_PATH"] = original_scope_path

    diagnostics = "\n".join(str(call) for call in warning.call_args_list)
    assert [record["id"] for record in records] == ["unique"]
    assert "same-two" in diagnostics and "two-a" in diagnostics and "two-b" in diagnostics
    assert (
        "same-three" in diagnostics
        and "three-a" in diagnostics
        and "three-b" in diagnostics
        and "three-c" in diagnostics
    )
    assert diagnostics.count("archive_duplicate_id") == 2
    assert library_response.status_code == 200
    assert "唯一合法内容" in library_response.get_data(as_text=True)
    assert "重复二" not in library_response.get_data(as_text=True)
    assert duplicate_detail.status_code == 404
    assert search_response.status_code == 200
    assert "唯一合法内容" in search_response.get_data(as_text=True)


def test_loader_library_and_search_skip_nonobject_metadata_roots_without_rewriting_files():
    entries = {
        "20260730-public": _complete_metadata(id="public", title="正常公开内容"),
        "20260730-root-list": [],
        "20260730-root-string": "metadata",
        "20260730-root-null": None,
    }
    with _archive_collection_fixture(entries) as metadata_paths:
        before = {name: path.read_bytes() for name, path in metadata_paths.items()}
        records = app_module.load_archive_records()
        with TemporaryDirectory() as tmp:
            scope_path = Path(tmp) / "library-scopes.json"
            scope_path.write_text(json.dumps({
                "version": 1,
                "records": [{"id": "public", "scope": "ai_core"}],
            }), encoding="utf-8")
            original_scope_path = app.config["LIBRARY_SCOPES_PATH"]
            app.config["LIBRARY_SCOPES_PATH"] = str(scope_path)
            try:
                library_response = app.test_client().get("/library")
                with patch("embeddings.search", return_value=[(records[0], 0.9)]):
                    search_response = app.test_client().get("/search?q=metadata")
            finally:
                app.config["LIBRARY_SCOPES_PATH"] = original_scope_path
        after = {name: path.read_bytes() for name, path in metadata_paths.items()}

    assert [record["id"] for record in records] == ["public"]
    assert library_response.status_code == 200
    assert search_response.status_code == 200
    assert "正常公开内容" in library_response.get_data(as_text=True)
    assert "正常公开内容" in search_response.get_data(as_text=True)
    assert after == before


def test_loader_maps_only_explicit_trust_fields_without_rewriting_metadata():
    with _archive_fixture(_complete_metadata()) as metadata_path:
        before = metadata_path.read_bytes()
        records = app_module.load_archive_records()
        after = metadata_path.read_bytes()

    assert len(records) == 1
    record = records[0]
    assert record["platform"] == "YouTube"
    assert record["creator"] == "测试上传者"
    assert record["pub_date"] == "2026-07-30"
    assert record["processed_at"] == "2026-07-30 08:35 UTC"
    assert record["rewritten_at"] == "2026-07-30 16:45 +08:00"
    assert record["transcript_available"] is True
    assert after == before


def test_loader_does_not_infer_or_cross_fill_missing_and_invalid_fields():
    metadata = _complete_metadata(
        platform=None,
        uploader={"name": "不可推断上传者"},
        upload_date="2026-07-30",
        processed_at="not-a-date",
        rewritten_at=None,
        transcript_available=1,
        url="https://www.youtube.com/watch?v=must-not-infer",
        archive_dir="20200101-must-not-use",
    )
    with _archive_fixture(metadata) as metadata_path:
        # A plausible filesystem time must not become public provenance.
        os.utime(metadata_path, (946684800, 946684800))
        before = metadata_path.read_bytes()
        record = app_module.load_archive_records()[0]
        after = metadata_path.read_bytes()

    assert record["platform"] == ""
    assert record["creator"] == ""
    assert record["pub_date"] == ""
    assert record["processed_at"] == ""
    assert record["rewritten_at"] == ""
    assert record["transcript_available"] is False
    assert "2000-01-01" not in record.values()
    assert after == before


def test_loader_and_detail_keep_explicit_unknown_platform_string():
    metadata = _complete_metadata(
        platform="future-platform",
        upload_date="20260730",
        processed_at="2026-07-31T01:02:03Z",
        rewritten_at="2026-99-99T01:02:03Z",
    )
    with _archive_fixture(metadata):
        record = app_module.load_archive_records()[0]
        with patch("embeddings.related", return_value=[]):
            response = app.test_client().get("/article/trust-item")
            html = response.get_data(as_text=True)

    assert record["platform"] == "future-platform"
    assert record["pub_date"] == "2026-07-30"
    assert record["processed_at"] == "2026-07-31 01:02 UTC"
    assert record["rewritten_at"] == ""
    assert response.status_code == 200
    assert "原始平台" in html and "future-platform" in html


def test_loader_and_detail_hide_processing_times_without_strict_rfc3339_timezone():
    invalid_values = (
        "2026-07-30T08:35:27",
        "2026-07-30T08:35:27+08:30:30",
        True,
        1730000000,
    )
    for index, invalid_value in enumerate(invalid_values):
        metadata = _complete_metadata(
            processed_at=invalid_value,
            rewritten_at=invalid_value,
            transcript_available=False,
        )
        with _archive_fixture(metadata, directory=f"20260730-invalid-time-{index}") as metadata_path:
            before = metadata_path.read_bytes()
            record = app_module.load_archive_records()[0]
            with patch("embeddings.related", return_value=[]):
                response = app.test_client().get("/article/trust-item")
                html = response.get_data(as_text=True)
            after = metadata_path.read_bytes()

        assert response.status_code == 200, invalid_value
        assert record["processed_at"] == "", invalid_value
        assert record["rewritten_at"] == "", invalid_value
        assert "降噪处理时间" not in html, invalid_value
        assert "AI 整理时间" not in html, invalid_value
        assert after == before, invalid_value


def test_detail_renders_explicit_source_and_processing_information():
    with _archive_fixture(_complete_metadata()):
        with patch("embeddings.related", return_value=[]):
            response = app.test_client().get("/article/trust-item")
            html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "内容来源与处理" in html
    assert "原始平台" in html and "YouTube" in html
    assert "发布者 / 上传者" in html and "测试上传者" in html
    assert "来源记录日期" in html and "2026-07-30" in html
    assert "降噪处理时间" in html and "2026-07-30 08:35 UTC" in html
    assert "AI 整理时间" in html and "2026-07-30 16:45 +08:00" in html
    assert "AI 基于转录自动整理" in html
    assert "未记录人工复核" in html
    assert "whisper-local" not in html
    assert "transcript_source" not in html
    assert "<dt>作者</dt>" not in html
    for unsupported_claim in (
        "已核验",
        "权威来源",
        "人工审核通过",
        "作者已确认",
        "来源可信",
        "事实准确",
        "未经人工复核",
        "人工未审核",
        "内容未核验",
    ):
        assert unsupported_claim not in html


def test_detail_hides_missing_or_invalid_metadata_without_guessing():
    metadata = _complete_metadata(
        platform=None,
        uploader=None,
        upload_date="bad-upload-date",
        processed_at="bad-processed-at",
        rewritten_at="bad-rewritten-at",
        transcript_available=False,
        url="https://www.youtube.com/watch?v=still-must-not-infer",
    )
    with _archive_fixture(metadata) as metadata_path:
        os.utime(metadata_path, (946684800, 946684800))
        with patch("embeddings.related", return_value=[]):
            response = app.test_client().get("/article/trust-item")
            html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "内容来源与处理" in html
    assert "未记录人工复核" in html
    assert "AI 基于转录自动整理" not in html
    assert "原始平台" not in html
    assert "发布者 / 上传者" not in html
    assert "来源记录日期" not in html
    assert "降噪处理时间" not in html
    assert "AI 整理时间" not in html
    assert "YouTube" not in html
    assert "2000-01-01" not in html
    assert "bad-upload-date" not in html
    assert "bad-processed-at" not in html
    assert "bad-rewritten-at" not in html


def test_library_empty_state_uses_archive_truth_wording_without_feishu_sync():
    with patch.object(app_module, "load_archive_records", return_value=[]):
        response = app.test_client().get("/library")
        html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "暂无已完成整理的内容" in html
    assert "同步到飞书" not in html
    assert "等待同步到飞书" not in html
    assert "飞书同步后显示" not in html


if __name__ == "__main__":
    tests = [
        value for name, value in sorted(globals().copy().items())
        if name.startswith("test_") and callable(value)
    ]
    for test in tests:
        test()
    print("\n全部通过 ✅")
