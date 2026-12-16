"""CSV serialization and atomic publication for application exports."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import tempfile
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any, TextIO

import pandas as pd
import pm4py


PROVENANCE_FORMAT = "traceon-csv-provenance-v1"
PROTECTED_PREFIX = "Text: "
CSV_BATCH_ROWS = 25_000


def _protect_text(value: Any) -> Any:
    """Give formula-like text a visible prefix while preserving other values."""
    if not isinstance(value, str):
        return value
    normalized = unicodedata.normalize("NFKC", value)
    for character in normalized:
        if character in "\t\r\n=+-@":
            return PROTECTED_PREFIX + value
        if not character.isspace() and unicodedata.category(character) not in ("Cc", "Cf"):
            break
    return value


@contextmanager
def _staged_file(destination: Path, *, suffix: str = "") -> Iterator[Path]:
    with tempfile.NamedTemporaryFile(
        prefix=".traceon-export-", suffix=suffix, dir=destination.parent, delete=False
    ) as file:
        staged = Path(file.name)
    try:
        yield staged
    finally:
        staged.unlink(missing_ok=True)


def _read_previous_companion(companion: Path, csv_name: str) -> bytes | None:
    if not companion.exists() and not companion.is_symlink():
        return None
    if companion.is_symlink() or not companion.is_file():
        raise FileExistsError(f"Cannot replace the provenance path {companion}. Choose another filename.")
    previous = companion.read_bytes()
    try:
        record = json.loads(previous)
    except ValueError:
        record = None
    if (
        not isinstance(record, dict)
        or record.get("format") not in (PROVENANCE_FORMAT, "bpic17-csv-provenance-v1")
        or record.get("csv_file") != csv_name
    ):
        raise FileExistsError(f"An unrelated file already exists at {companion}. Choose another filename.")
    return previous


def export_sublog_xes(events: pd.DataFrame, path: str, *, protected: tuple[str, ...]) -> None:
    """Publish a complete XES file while protecting the input and saved source."""
    destination = Path(path).resolve()
    if destination.suffix.lower() != ".xes":
        raise ValueError("Choose an .xes filename.")
    if any(destination == Path(source).resolve() or (
        destination.exists() and Path(source).exists() and destination.samefile(source)
    ) for source in protected):
        raise ValueError("Choose a different filename to preserve the source log.")
    with _staged_file(destination, suffix=".xes") as staged:
        pm4py.write_xes(events, str(staged), show_progress_bar=False)
        os.replace(staged, destination)


def _write_export(
    output_path: str | Path,
    serialize: Callable[[TextIO], None],
    provenance: Mapping[str, Any] | None,
    spreadsheet_protected: bool,
) -> Path | None:
    destination = Path(output_path)
    companion = destination.with_name(f"{destination.name}.pm4py.json")
    previous = _read_previous_companion(companion, destination.name) if provenance is not None else None
    with ExitStack() as stack:
        csv_stage = stack.enter_context(_staged_file(destination))
        with csv_stage.open("w", newline="", encoding="utf-8") as stream:
            serialize(stream)
        if provenance is None:
            os.replace(csv_stage, destination)
            return None

        # Stage both files before publishing. Keep the previous CSV until the
        # companion can be replaced, and restore its companion if CSV commit fails.
        backup = None
        if previous is not None:
            backup = stack.enter_context(_staged_file(companion))
            backup.write_bytes(previous)
        with csv_stage.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        record = {
            **provenance,
            "format": PROVENANCE_FORMAT,
            "csv_file": destination.name,
            "csv_sha256": digest,
            "csv_mode": "spreadsheet_protected" if spreadsheet_protected else "exact",
        }
        if spreadsheet_protected:
            record["protected_text_prefix"] = PROTECTED_PREFIX
        metadata_stage = stack.enter_context(_staged_file(companion))
        metadata_stage.write_text(
            json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
        )
        os.replace(metadata_stage, companion)
        try:
            os.replace(csv_stage, destination)
        except OSError:
            try:
                if backup is None:
                    companion.unlink()
                else:
                    os.replace(backup, companion)
            except OSError as rollback_error:
                raise OSError(
                    f"CSV was not replaced and its companion could not be restored: {companion}. "
                    "Check the CSV hash before using this companion."
                ) from rollback_error
            raise
    return companion


def export_dataframe_csv(
    df: pd.DataFrame,
    output_path: str | Path,
    *,
    provenance: Mapping[str, Any] | None = None,
    spreadsheet_protected: bool = False,
) -> Path | None:
    """Save a nonempty table with its existing columns and row order."""
    if df.empty:
        raise ValueError("No table rows to export.")

    def serialize(stream: TextIO) -> None:
        if not spreadsheet_protected:
            df.to_csv(stream, index=False, chunksize=CSV_BATCH_ROWS)
            return
        text_columns = [
            index for index, dtype in enumerate(df.dtypes)
            if pd.api.types.is_object_dtype(dtype) or pd.api.types.is_string_dtype(dtype)
            or isinstance(dtype, pd.CategoricalDtype)
        ]
        for start in range(0, len(df), CSV_BATCH_ROWS):
            chunk = df.iloc[start:start + CSV_BATCH_ROWS].copy(deep=False)
            for index in text_columns:
                chunk.isetitem(index, chunk.iloc[:, index].map(_protect_text))
            chunk = chunk.rename(columns=_protect_text)
            chunk.to_csv(stream, index=False, header=start == 0, quoting=csv.QUOTE_ALL)

    return _write_export(output_path, serialize, provenance, spreadsheet_protected)


def export_summary_rows(
    rows: Sequence[Mapping[str, Any]],
    output_path: str | Path,
    *,
    provenance: Mapping[str, Any] | None = None,
    spreadsheet_protected: bool = False,
) -> Path | None:
    """Save a previously captured exercise summary."""
    if not rows:
        raise ValueError("No summary rows to export.")

    def serialize(stream: TextIO) -> None:
        if spreadsheet_protected:
            writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
            writer.writerow([_protect_text(key) for key in rows[0]])
            for row in rows:
                writer.writerow([_protect_text(row[key]) for key in rows[0]])
        else:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    return _write_export(output_path, serialize, provenance, spreadsheet_protected)
