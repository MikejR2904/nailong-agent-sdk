# Copyright (c) 2026 David Michael Indraputra

"""Identify the reference a check was made against, and check inputs against approved versions.

A passing check only supports a claim relative to the reference it used. This module names that
reference (where it came from, which version, which bytes) so the identity can be recorded with
the verdict, and provides a gate that compares the files an agent's tools consumed with the
versions a person approved, which is how an edited constraint or specification is caught.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from pydantic import Field, model_validator

from ..foundations.contracts import StrictModel
from ..foundations.hashing import canonical_hash, sha256_hex
from ..foundations.paths import relative_to_base
from ..observability.telemetry_models import TelemetryAuthority
from .verification import VerificationContext, VerificationDecision, clip_evidence_text

MAX_REFERENCE_TEXT_CHARS = 128
MAX_APPROVED_INPUTS = 256
MAX_LISTED_PROBLEMS = 10
_PATH_EVIDENCE_CHARS = 120
_SHA256 = re.compile(r"[0-9a-f]{64}")
REFERENCE_EVIDENCE_KEY = "reference"


@dataclass(frozen=True)
class ReferenceIdentity:
    """Where a reference came from, which version of it was used, and the digest of its bytes."""

    origin: str
    version: str
    sha256: str

    def __post_init__(self) -> None:
        for name in ("origin", "version"):
            value = getattr(self, name)
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > MAX_REFERENCE_TEXT_CHARS
            ):
                raise ValueError(
                    f"Reference {name} must be 1 to {MAX_REFERENCE_TEXT_CHARS} non-blank "
                    f"characters, got {value!r}."
                )
        if not isinstance(self.sha256, str) or _SHA256.fullmatch(self.sha256) is None:
            raise ValueError(
                f"Reference sha256 must be 64 lowercase hexadecimal characters, "
                f"got {self.sha256!r}."
            )

    def as_evidence(self) -> dict[str, str]:
        return {"origin": self.origin, "version": self.version, "sha256": self.sha256}


class ApprovedInputs(StrictModel):
    """Files a person approved, by path and content digest, with where the approval came from."""

    origin: str = Field(min_length=1, max_length=MAX_REFERENCE_TEXT_CHARS)
    version: str = Field(min_length=1, max_length=MAX_REFERENCE_TEXT_CHARS)
    files: dict[str, str] = Field(min_length=1, max_length=MAX_APPROVED_INPUTS)

    @model_validator(mode="after")
    def files_are_relative_and_have_digests(self) -> ApprovedInputs:
        for path, digest in self.files.items():
            _check_relative(path)
            if _SHA256.fullmatch(digest) is None:
                raise ValueError(
                    f'Approved digest for "{path}" must be 64 lowercase hexadecimal characters, '
                    f"got {digest!r}."
                )
        return self


def reference_identity(path: Path, *, origin: str, version: str) -> ReferenceIdentity:
    """Identify a reference file by the digest of its current bytes."""

    if not path.is_file():
        raise ValueError(f'Reference "{path}" does not exist or is not a file.')
    return ReferenceIdentity(origin=origin, version=version, sha256=sha256_hex(path.read_bytes()))


class ApprovedInputsGate:
    """Reject an output when an input file no longer matches the version that was approved.

    ``approved`` maps each path, relative to ``root``, to the SHA-256 of the approved content.
    The files are read when the gate runs. A file that differs, is missing, or resolves outside
    ``root`` fails the check: the supplied input is not the approved one. A file that cannot be
    read is undetermined, since nothing is known about it. The gate reads only files; it never
    writes them.
    """

    authority = TelemetryAuthority.DETERMINISTIC

    def __init__(
        self,
        root: Path,
        approved: Mapping[str, str],
        *,
        origin: str,
        version: str,
        verifier_id: str = "approved-inputs",
    ) -> None:
        if not approved:
            raise ValueError("ApprovedInputsGate needs at least one approved input.")
        if len(approved) > MAX_APPROVED_INPUTS:
            raise ValueError(
                f"ApprovedInputsGate accepts at most {MAX_APPROVED_INPUTS} approved inputs, "
                f"got {len(approved)}."
            )
        for path, digest in approved.items():
            _check_relative(path)
            if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
                raise ValueError(
                    f'Approved digest for "{path}" must be 64 lowercase hexadecimal characters, '
                    f"got {digest!r}."
                )
        self._root = root
        self._approved = dict(approved)
        self._reference = ReferenceIdentity(
            origin=origin, version=version, sha256=canonical_hash(self._approved)
        )
        self.verifier_id = verifier_id

    @property
    def reference(self) -> ReferenceIdentity:
        return self._reference

    def verify(self, context: VerificationContext) -> VerificationDecision:
        violations: list[dict[str, str]] = []
        unreadable: list[dict[str, str]] = []
        for path in sorted(self._approved):
            state = self._state(path)
            if state is None:
                continue
            row = {"path": clip_evidence_text(path, _PATH_EVIDENCE_CHARS), "state": state}
            (unreadable if state == "unreadable" else violations).append(row)
        evidence = self._evidence(violations + unreadable)
        if violations:
            return VerificationDecision(
                False,
                _problem_text(violations, "differ from the approved version"),
                verifier_id=self.verifier_id,
                authority=self.authority,
                evidence=evidence,
            )
        if unreadable:
            return VerificationDecision.undetermined(
                _problem_text(unreadable, "could not be read"),
                verifier_id=self.verifier_id,
                authority=self.authority,
                evidence=evidence,
            )
        return VerificationDecision(
            True, verifier_id=self.verifier_id, authority=self.authority, evidence=evidence
        )

    def _state(self, path: str) -> str | None:
        target = (self._root / path).resolve()
        try:
            relative_to_base(target, self._root.resolve())
        except ValueError:
            return "outside-root"
        try:
            content = target.read_bytes()
        except FileNotFoundError:
            return "missing"
        except OSError:
            return "unreadable"
        return None if sha256_hex(content) == self._approved[path] else "changed"

    def _evidence(self, problems: list[dict[str, str]]) -> dict[str, Any]:
        return {
            REFERENCE_EVIDENCE_KEY: self._reference.as_evidence(),
            "checked": len(self._approved),
            "problems": problems[:MAX_LISTED_PROBLEMS],
            "problems_omitted": max(0, len(problems) - MAX_LISTED_PROBLEMS),
        }


def _problem_text(problems: list[dict[str, str]], what: str) -> str:
    listed = ", ".join(f'"{row["path"]}" ({row["state"]})' for row in problems[:3])
    more = len(problems) - 3
    suffix = f" and {more} more" if more > 0 else ""
    return f"{len(problems)} approved input(s) {what}: {listed}{suffix}."


def _check_relative(path: Any) -> None:
    if not isinstance(path, str) or not path.strip():
        raise ValueError(f"Approved input path must be a non-blank string, got {path!r}.")
    posix = PurePosixPath(path)
    windows = PureWindowsPath(path)
    if posix.is_absolute() or windows.is_absolute() or windows.drive:
        raise ValueError(f'Approved input path "{path}" must be relative to the root.')
    if ".." in posix.parts or ".." in windows.parts:
        raise ValueError(f'Approved input path "{path}" must not contain "..".')
