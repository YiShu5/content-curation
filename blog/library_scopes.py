"""Explicit display scopes for the public deep-content library.

Configuration validation is deliberately separate from archive inventory
validation: a worktree with an empty archive can validate configuration, but
can never claim that its mappings cover a production inventory.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping
from types import MappingProxyType


ALLOWED_SCOPES = frozenset({"ai_core", "cross_domain"})
ARCHIVE_QUARANTINE_DIRECTORY = "_duplicates_quarantine"


def _exact_record_id(value: object) -> str | None:
    """Accept a stable ID only when its stored characters need no cleanup."""
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or not value.isprintable()
    ):
        return None
    return value


def iter_archive_candidate_directories(
    archive_root: str | Path, *, reverse: bool = False
) -> tuple[Path, ...]:
    """Return deterministic direct archive children eligible for inspection."""
    root = Path(archive_root)
    return tuple(sorted(
        (
            path for path in root.iterdir()
            if path.is_dir() and path.name != ARCHIVE_QUARANTINE_DIRECTORY
        ),
        key=lambda path: path.name,
        reverse=reverse,
    ))


@dataclass(frozen=True)
class ScopeRecord:
    id: str
    scope: str


@dataclass(frozen=True)
class ScopeIssue:
    code: str
    record_index: int | None
    record_id: str
    message: str


class ScopeConfigError(ValueError):
    def __init__(self, issues: tuple[ScopeIssue, ...]):
        self.issues = issues
        super().__init__("; ".join(issue.message for issue in issues))

    @property
    def codes(self) -> set[str]:
        return {issue.code for issue in self.issues}

    def ids_for(self, code: str) -> tuple[str, ...]:
        return tuple(issue.record_id for issue in self.issues if issue.code == code and issue.record_id)


@dataclass(frozen=True)
class ArchiveMetadataIssue:
    code: str
    directory_name: str
    exception_type: str = ""


@dataclass(frozen=True)
class ArchiveEntry:
    directory: Path
    metadata: Mapping[str, Any] | None
    record_id: str | None
    issue: ArchiveMetadataIssue | None


@dataclass(frozen=True)
class ScopeConfig:
    version: int
    records: tuple[ScopeRecord, ...]
    _by_id: Mapping[str, str] = field(init=False, repr=False, compare=False)
    _counts: Mapping[str, int] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        mapping = {record.id: record.scope for record in self.records}
        counts = {scope: sum(record.scope == scope for record in self.records) for scope in sorted(ALLOWED_SCOPES)}
        object.__setattr__(self, "_by_id", MappingProxyType(mapping))
        object.__setattr__(self, "_counts", MappingProxyType(counts))

    @property
    def by_id(self) -> Mapping[str, str]:
        """The validated lookup table, reusable by the runtime display layer."""
        return self._by_id

    @property
    def counts(self) -> Mapping[str, int]:
        return self._counts

    def scope_for(self, record_id: object) -> str | None:
        return self.by_id.get(record_id) if isinstance(record_id, str) else None


@dataclass(frozen=True)
class InventoryReport:
    archive_root: Path
    archive_missing: bool
    archive_empty: bool
    public_completed_ids: tuple[str, ...]
    unmapped_ids: tuple[str, ...]
    stale_mapping_ids: tuple[str, ...]
    metadata_missing_ids: tuple[str, ...]
    metadata_invalid_ids: tuple[str, ...]
    metadata_issues: tuple[ArchiveMetadataIssue, ...] = ()
    duplicate_archive_id_locations: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: MappingProxyType({})
    )

    def __post_init__(self) -> None:
        locations = {
            record_id: tuple(sorted(directory_names))
            for record_id, directory_names in sorted(
                self.duplicate_archive_id_locations.items()
            )
        }
        object.__setattr__(
            self,
            "duplicate_archive_id_locations",
            MappingProxyType(locations),
        )

    @property
    def public_completed_count(self) -> int:
        return len(self.public_completed_ids)

    @property
    def ok(self) -> bool:
        return not (
            self.archive_missing
            or self.archive_empty
            or self.unmapped_ids
            or self.stale_mapping_ids
            or self.metadata_missing_ids
            or self.metadata_invalid_ids
            or self.duplicate_archive_id_locations
        )

    def statistics(self, config: ScopeConfig) -> dict[str, int]:
        return {
            "public_completed": self.public_completed_count,
            "mapping_records": len(config.records),
            "ai_core": config.counts["ai_core"],
            "cross_domain": config.counts["cross_domain"],
            "unmapped": len(self.unmapped_ids),
            "stale_mappings": len(self.stale_mapping_ids),
            "duplicate_mappings": 0,
            "duplicate_archive_ids": len(self.duplicate_archive_id_locations),
            "invalid_scopes": 0,
            "metadata_missing": len(self.metadata_missing_ids),
            "metadata_invalid": len(self.metadata_invalid_ids),
        }


def parse_scope_config(payload: Any, *, source: str = "scope config") -> ScopeConfig:
    """Validate an already-decoded mapping configuration without I/O."""
    issues: list[ScopeIssue] = []
    if not isinstance(payload, Mapping):
        raise ScopeConfigError((ScopeIssue("invalid_structure", None, "", f"{source}: root must be an object"),))
    version = payload.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version != 1:
        issues.append(ScopeIssue("invalid_version", None, "", f"{source}: version must be 1"))
    rows = payload.get("records")
    if not isinstance(rows, list):
        issues.append(ScopeIssue("invalid_records", None, "", f"{source}: records must be an array"))
        rows = []

    records: list[ScopeRecord] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            issues.append(ScopeIssue("invalid_record", index, "", f"{source}: records[{index}] must be an object"))
            continue
        raw_id = row.get("id")
        exact_id = _exact_record_id(raw_id)
        record_id = exact_id or ""
        duplicate = False
        if not isinstance(raw_id, str) or not raw_id:
            issues.append(ScopeIssue("empty_id", index, "", f"{source}: records[{index}].id must be a non-empty string"))
        elif exact_id is None:
            issues.append(ScopeIssue("invalid_id", index, "", f"{source}: records[{index}].id must be stored exactly without whitespace or control characters"))
        elif record_id in seen:
            duplicate = True
            issues.append(ScopeIssue("duplicate_id", index, record_id, f"{source}: duplicate mapping ID {record_id}"))
        else:
            seen.add(record_id)

        scope = row.get("scope")
        valid_scope = isinstance(scope, str) and scope in ALLOWED_SCOPES
        if not valid_scope:
            issues.append(ScopeIssue("invalid_scope", index, record_id, f"{source}: invalid scope for {record_id or f'record {index}'}"))
        if record_id and not duplicate and valid_scope:
            records.append(ScopeRecord(record_id, scope))

    if issues:
        raise ScopeConfigError(tuple(issues))
    return ScopeConfig(version=version, records=tuple(records))


def load_scope_config(path: str | Path) -> ScopeConfig:
    """Read and structurally validate the explicit JSON mapping."""
    source = str(path)
    try:
        with Path(path).open(encoding="utf-8") as handle:
            payload = json.load(handle)
    except FileNotFoundError as error:
        raise ScopeConfigError((ScopeIssue("config_missing", None, "", f"{source}: file not found"),)) from error
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ScopeConfigError((ScopeIssue("config_invalid_json", None, "", f"{source}: invalid JSON ({error})"),)) from error
    return parse_scope_config(payload, source=source)


def is_public_completed(metadata: object) -> bool:
    """Match public-library eligibility without guessing from title or URL.

    Existing records are public by default once rewrite is complete. A future
    explicit ``is_public: false`` / ``public: false`` opt-out is respected.
    """
    if not isinstance(metadata, Mapping):
        return False
    if metadata.get("rewrite_complete") is not True:
        return False
    for field_name in ("is_public", "public"):
        if field_name not in metadata:
            continue
        visibility = metadata[field_name]
        if type(visibility) is not bool or visibility is False:
            return False
    return True


def metadata_record_id(metadata: object) -> str | None:
    """Return an explicit stable archive ID without normalizing or guessing."""
    if not isinstance(metadata, Mapping):
        return None
    return _exact_record_id(metadata.get("id"))


def inspect_archive_directory(directory: str | Path) -> ArchiveEntry:
    """Read and classify one direct archive child without exposing its content."""
    directory = Path(directory)
    metadata_path = directory / "metadata.json"
    try:
        raw_metadata = metadata_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ArchiveEntry(
            directory,
            None,
            None,
            ArchiveMetadataIssue("metadata_missing", directory.name),
        )
    except (OSError, UnicodeError) as error:
        return ArchiveEntry(
            directory,
            None,
            None,
            ArchiveMetadataIssue(
                "metadata_read_error", directory.name, type(error).__name__
            ),
        )
    try:
        metadata = json.loads(raw_metadata)
    except json.JSONDecodeError as error:
        return ArchiveEntry(
            directory,
            None,
            None,
            ArchiveMetadataIssue(
                "metadata_invalid_json", directory.name, type(error).__name__
            ),
        )
    if not isinstance(metadata, Mapping):
        return ArchiveEntry(
            directory,
            None,
            None,
            ArchiveMetadataIssue("metadata_root_not_object", directory.name),
        )
    record_id = metadata_record_id(metadata)
    if record_id is None:
        return ArchiveEntry(
            directory,
            metadata,
            None,
            ArchiveMetadataIssue("metadata_invalid_id", directory.name),
        )
    return ArchiveEntry(directory, metadata, record_id, None)


def duplicate_public_archive_ids(
    entries: Iterable[ArchiveEntry],
) -> Mapping[str, tuple[str, ...]]:
    """Group every conflicting directory for valid public completed IDs."""
    locations: dict[str, list[str]] = {}
    for entry in entries:
        if (
            entry.issue is None
            and entry.record_id is not None
            and is_public_completed(entry.metadata)
        ):
            locations.setdefault(entry.record_id, []).append(entry.directory.name)
    duplicates = {
        record_id: tuple(sorted(directory_names))
        for record_id, directory_names in sorted(locations.items())
        if len(directory_names) > 1
    }
    return MappingProxyType(duplicates)


def validate_inventory(config: ScopeConfig, archive_root: str | Path) -> InventoryReport:
    """Validate one explicit archive root; never falls back to a default root."""
    root = Path(archive_root)
    if not root.exists() or not root.is_dir():
        return InventoryReport(root, True, False, (), (), (), (), ())

    directories = iter_archive_candidate_directories(root)
    if not directories:
        return InventoryReport(root, False, True, (), (), (), (), ())

    entries = tuple(inspect_archive_directory(directory) for directory in directories)
    issues = tuple(entry.issue for entry in entries if entry.issue is not None)
    missing = [
        issue.directory_name for issue in issues
        if issue.code == "metadata_missing"
    ]
    invalid = [
        issue.directory_name for issue in issues
        if issue.code != "metadata_missing"
    ]
    public_ids = {
        entry.record_id
        for entry in entries
        if entry.issue is None
        and entry.record_id is not None
        and is_public_completed(entry.metadata)
    }
    duplicate_locations = duplicate_public_archive_ids(entries)

    public = tuple(sorted(public_ids))
    mapped_ids = set(config.by_id)
    unmapped = tuple(sorted(set(public) - mapped_ids))
    # An empty archive is inconclusive by design: reporting every configured
    # ID as stale would make a worktree look like a real inventory result.
    stale = tuple(sorted(mapped_ids - set(public)))
    return InventoryReport(
        root,
        False,
        False,
        public,
        unmapped,
        stale,
        tuple(sorted(missing)),
        tuple(sorted(invalid)),
        issues,
        duplicate_locations,
    )
