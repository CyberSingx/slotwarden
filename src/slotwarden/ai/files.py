"""Read-only access to the source files of both exported versions, and to nothing else."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from slotwarden.config import relative_path
from slotwarden.errors import SlotWardenError

# Only source code and documentation. Other files are more likely to hold secrets than answers.
SUFFIXES = {".sol", ".yul", ".vy", ".md", ".txt"}
MAX_FILE_BYTES = 1024**2
_BUILD_FOLDERS = {"out", "cache"}


class ToolError(SlotWardenError):
    """The model asked for something that it cannot have. The message goes back to it."""


def _readable(path: PurePosixPath) -> bool:
    hidden = any(part.startswith(".") for part in path.parts)
    return not hidden and path.parts[0] not in _BUILD_FOLDERS and path.suffix in SUFFIXES


class ProjectFiles:
    def __init__(self, old: Path, new: Path) -> None:
        self._roots = {"old": old.resolve(), "new": new.resolve()}
        self._lines: dict[tuple[str, str], list[str]] = {}

    def _resolve(self, version: str, name: str) -> tuple[Path, Path]:
        root = self._roots.get(version)
        if root is None:
            raise ToolError("version must be old or new")
        try:
            path = relative_path(name)
        except ValueError:
            raise ToolError("the path must be relative to the project, without ..") from None
        try:
            target = (root / path).resolve()
        except (OSError, RuntimeError, ValueError):
            raise ToolError(f"cannot open {path}") from None
        # Links inside the project are fine. This also checks where they lead.
        if not target.is_relative_to(root):
            raise ToolError(f"{path} is outside the project")
        return root, target

    def lines(self, version: str, name: str) -> list[str]:
        key = (version, name)
        if key not in self._lines:
            root, target = self._resolve(version, name)
            allowed = target != root and _readable(PurePosixPath(target.relative_to(root)))
            if not allowed or not _readable(PurePosixPath(relative_path(name))):
                kinds = ", ".join(sorted(SUFFIXES))
                raise ToolError(f"only source and text files can be read ({kinds})")
            if not target.is_file():
                raise ToolError(f"there is no file {name} in the {version} version")
            if target.stat().st_size > MAX_FILE_BYTES:
                raise ToolError(f"{name} is too large")
            try:
                text = target.read_bytes().decode("utf-8", "replace")
            except OSError:
                raise ToolError(f"cannot open {name}") from None
            # Not splitlines(): the compiler and SlotWarden count only these line ends.
            self._lines[key] = text.replace("\r\n", "\n").split("\n")
        return self._lines[key]

    def names(self, version: str, folder: str = "") -> Iterator[str]:
        """Readable files in a folder and below it, sorted. Links to folders are not followed."""
        root, start = self._resolve(version, folder or ".")
        if not start.is_dir():
            raise ToolError(f"there is no folder {folder} in the {version} version")
        for current, folders, files in os.walk(start):
            folders.sort()
            for file in sorted(files):
                path = Path(current, file)
                name = PurePosixPath(path.relative_to(root))
                if _readable(name) and not path.is_symlink():
                    yield str(name)
