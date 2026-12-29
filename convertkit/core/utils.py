"""Shared path, validation, error, and parsing utilities for ConvertKit."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

ProgressCallback = Callable[[int, int, str], None]


class ConvertKitError(Exception):
    """Base exception for all ConvertKit operational errors."""


class UnsupportedFormatError(ConvertKitError):
    """Raised when an input or target file format is not supported."""


class InvalidParameterError(ConvertKitError):
    """Raised when user-supplied parameters (dimensions, ranges, sizes) are invalid."""


def normalize_ext(path: str | Path) -> str:
    """Return a lowercase extension with a leading dot (e.g. '.jpg')."""
    return Path(path).suffix.lower()


def ensure_file_exists(path: str | Path) -> Path:
    """Validate that a file exists and return it as a Path object."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {p}")
    if not p.is_file():
        raise InvalidParameterError(f"Path is not a file: {p}")
    return p


def unique_output_path(
    source: str | Path,
    suffix: str = "",
    new_ext: str | None = None,
    output_dir: Path | None = None,
) -> Path:
    """Build a non-overwriting output file path next to `source` or in `output_dir`."""
    src = Path(source)
    target_dir = Path(output_dir) if output_dir is not None else src.parent
    target_dir.mkdir(parents=True, exist_ok=True)

    ext = new_ext if new_ext is not None else src.suffix
    if ext and not ext.startswith("."):
        ext = f".{ext}"
    ext = ext.lower()

    stem = src.stem
    candidate = target_dir / f"{stem}{suffix}{ext}"
    if not (candidate.exists() or candidate.is_symlink()):
        return candidate

    counter = 1
    while True:
        candidate = target_dir / f"{stem}{suffix}_{counter}{ext}"
        if not (candidate.exists() or candidate.is_symlink()):
            return candidate
        counter += 1


def unique_named_path(filename: str, output_dir: Path) -> Path:
    """Return a unique file path inside `output_dir` for an explicit base filename."""
    output_dir.mkdir(parents=True, exist_ok=True)
    base = Path(filename)
    stem = sanitize_filename(base.stem) or "output"
    ext = base.suffix.lower()

    candidate = output_dir / f"{stem}{ext}"
    if not candidate.exists():
        return candidate

    counter = 1
    while True:
        candidate = output_dir / f"{stem}_{counter}{ext}"
        if not candidate.exists():
            return candidate
        counter += 1


def sanitize_filename(name: str) -> str:
    """Remove characters illegal in Windows filenames while preserving Unicode text."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().strip(".")


def parse_page_ranges(spec: str, total_pages: int) -> list[list[int]]:
    """Parse a 1-based page range string such as '1-3,5,8-10' into 0-based index groups."""
    if total_pages <= 0:
        raise InvalidParameterError("The PDF document has no pages.")

    cleaned = spec.strip()
    if not cleaned:
        raise InvalidParameterError("Page range cannot be empty (example: 1-3,5).")

    groups: list[list[int]] = []
    raw_tokens = cleaned.split(",")
    if any(not token.strip() for token in raw_tokens):
        raise InvalidParameterError(
            "Invalid empty page range segment. Use commas only between pages or ranges."
        )

    tokens = [token.strip() for token in raw_tokens]
    if not tokens:
        raise InvalidParameterError("Page range cannot be empty (example: 1-3,5).")

    for token in tokens:
        if "-" in token:
            parts = token.split("-")
            if (
                len(parts) != 2
                or any(
                    not part.strip()
                    or any(character < "0" or character > "9" for character in part.strip())
                    for part in parts
                )
            ):
                raise InvalidParameterError(f"Invalid page range segment: '{token}'.")
            try:
                start = int(parts[0].strip())
                end = int(parts[1].strip())
            except (TypeError, ValueError) as exc:
                raise InvalidParameterError(
                    f"Invalid page range segment: '{token}'."
                ) from exc
            if start < 1 or end < 1 or start > total_pages or end > total_pages:
                raise InvalidParameterError(
                    f"Page range '{token}' is out of bounds (document has {total_pages} pages)."
                )
            if start > end:
                raise InvalidParameterError(
                    f"Invalid descending range '{token}': start page must be <= end page."
                )
            groups.append(list(range(start - 1, end)))
        else:
            if any(character < "0" or character > "9" for character in token):
                raise InvalidParameterError(f"Invalid page number: '{token}'.")
            try:
                page_num = int(token)
            except (TypeError, ValueError) as exc:
                raise InvalidParameterError(f"Invalid page number: '{token}'.") from exc
            if page_num < 1 or page_num > total_pages:
                raise InvalidParameterError(
                    f"Page {page_num} is out of bounds (document has {total_pages} pages)."
                )
            groups.append([page_num - 1])

    return groups


def format_file_size(size_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    kb = size_bytes / 1024.0
    if kb < 1024.0:
        return f"{kb:.1f} KB"
    mb = kb / 1024.0
    return f"{mb:.2f} MB"
