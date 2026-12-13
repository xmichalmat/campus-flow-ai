"""Security guards: canonical path validation, symlink escape rejection,
ground-truth leakage prevention, resource limits, and secret redaction."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any


class SecurityError(Exception):
    """Base exception for security policy violations."""


class PathTraversalError(SecurityError):
    """Raised when path traversal or symlink escape is detected."""


class GroundTruthLeakageError(SecurityError):
    """Raised when extraction attempts to access benchmark ground truth."""


class ResourceLimitError(SecurityError):
    """Raised when an untrusted input exceeds configured bounds."""


FORBIDDEN_BENCHMARK_DIR_NAMES = frozenset({"ground_truth", "ground-truth"})
FORBIDDEN_BENCHMARK_FILE_NAMES = frozenset(
    {
        "expected.json",
        "source_mapping.json",
        "reference_schedule.json",
        "reference_solution.json",
    }
)

_SENSITIVE_KEY_PATTERN = re.compile(
    r"(api[_-]?key|secret|password|passwd|authorization|credential|(?:^|_)(?:auth|access|refresh|api|bearer)_token$|^token$)",
    re.IGNORECASE,
)
_BEARER_PATTERN = re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.IGNORECASE)


def _check_parts_for_ground_truth(path: Path) -> None:
    lowered_parts = [part.lower() for part in path.parts]
    for part in lowered_parts:
        if part in FORBIDDEN_BENCHMARK_DIR_NAMES:
            raise GroundTruthLeakageError(
                f"Access to benchmark ground-truth directory is forbidden during extraction: {path}"
            )
    if path.name.lower() in FORBIDDEN_BENCHMARK_FILE_NAMES:
        raise GroundTruthLeakageError(
            f"Access to benchmark ground-truth file '{path.name}' is forbidden during extraction: {path}"
        )


def assert_not_ground_truth_path(path: Path) -> None:
    """Reject both raw and canonical paths touching benchmark ground truth."""
    _check_parts_for_ground_truth(path)
    try:
        resolved = path.resolve(strict=False)
    except OSError as exc:
        raise PathTraversalError(f"Unable to resolve path safely: {path}") from exc
    _check_parts_for_ground_truth(resolved)


def _contains_symlink_component(path: Path) -> bool:
    """Return True if path itself or any existing parent inside it is a symlink."""
    # Check iteratively from the anchor down to the target
    if path.is_symlink():
        return True
    current = path
    checked = 0
    while current != current.parent and checked < 128:
        if current.is_symlink():
            return True
        current = current.parent
        checked += 1
    return False


def validate_safe_input_path(
    path: Path,
    *,
    allowed_root: Path | None = None,
    reject_symlinks: bool = True,
    must_exist: bool = True,
    allowed_suffixes: tuple[str, ...] | None = None,
) -> Path:
    """Canonicalize and validate an untrusted input path.

    Prevents:
    - parent directory traversal ('..')
    - symlink-based directory escapes
    - access to ground_truth / expected.json / source_mapping.json
    - escape outside allowed_root when provided
    """
    raw = Path(path)

    if ".." in raw.parts:
        raise PathTraversalError(f"Path traversal segment '..' is not allowed: {raw}")

    assert_not_ground_truth_path(raw)

    if must_exist and not raw.exists() and not raw.is_symlink():
        raise FileNotFoundError(f"Input path does not exist: {raw}")

    if reject_symlinks:
        # Check relative/non-system symlink components: if allowed_root is set,
        # inspect from allowed_root downward; otherwise check the target and its immediate parents
        if raw.is_symlink():
            raise PathTraversalError(f"Symlink inputs are not allowed: {raw}")
        if allowed_root is not None:
            resolved_root = allowed_root.resolve(strict=True)
            # Check every component between allowed_root and raw (if raw is lexical child)
            candidate = raw if raw.is_absolute() else (Path.cwd() / raw)
            # Walk up until reaching allowed_root (by os.path.abspath)
            abs_root = Path(os.path.abspath(allowed_root))
            abs_target = Path(os.path.abspath(candidate))
            cur = abs_target
            while cur != cur.parent:
                if cur.is_symlink():
                    raise PathTraversalError(
                        f"Symlink component detected in path '{raw}': {cur}"
                    )
                if cur == abs_root or cur == resolved_root:
                    break
                cur = cur.parent

    try:
        resolved = raw.resolve(strict=must_exist)
    except OSError as exc:
        raise PathTraversalError(f"Cannot canonicalize path '{raw}': {exc}") from exc

    assert_not_ground_truth_path(resolved)

    if allowed_root is not None:
        resolved_root = allowed_root.resolve(strict=True)
        if not resolved.is_relative_to(resolved_root):
            raise PathTraversalError(
                f"Resolved path '{resolved}' escapes allowed root '{resolved_root}'"
            )

    if allowed_suffixes is not None and resolved.is_file():
        if resolved.suffix.lower() not in tuple(s.lower() for s in allowed_suffixes):
            raise SecurityError(
                f"Disallowed file extension '{resolved.suffix}' for '{resolved.name}'"
            )

    return resolved


def check_file_size(path: Path, max_bytes: int) -> int:
    """Verify file size does not exceed max_bytes and return exact byte size."""
    size = path.stat().st_size
    if size > max_bytes:
        raise ResourceLimitError(
            f"File '{path.name}' size ({size} bytes) exceeds limit ({max_bytes} bytes)"
        )
    return size


def compute_sha256(path: Path) -> str:
    """Compute lowercase hexadecimal SHA-256 checksum of exact file bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_bytes_sha256(data: bytes) -> str:
    """Compute lowercase hexadecimal SHA-256 checksum of a bytes object."""
    return hashlib.sha256(data).hexdigest()


def redact_secrets(value: Any) -> Any:
    """Recursively redact sensitive keys and bearer tokens before logging/saving."""
    if isinstance(value, dict):
        redacted: dict[Any, Any] = {}
        for k, v in value.items():
            if isinstance(k, str) and _SENSITIVE_KEY_PATTERN.search(k):
                redacted[k] = "[REDACTED]"
            else:
                redacted[k] = redact_secrets(v)
        return redacted
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, str):
        return _BEARER_PATTERN.sub("Bearer [REDACTED]", value)
    return value
