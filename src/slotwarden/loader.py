"""Export two versions of a local repository into temporary directories.

Files are read straight from git objects (``ls-tree`` and ``cat-file``). Nothing is checked out, so
the audited repository is not modified, its hooks, filters and ``export-ignore`` attributes have no
effect, and uncommitted changes are never audited by accident.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO

from slotwarden.errors import LoaderError

MAX_EXPORT_BYTES = 1024**3
MAX_SUBMODULE_DEPTH = 8


@dataclass(frozen=True)
class SourceVersion:
    ref: str
    commit: str
    root: Path
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Workspace:
    """Temporary directory that holds ``old/`` and ``new/``."""

    root: Path
    old: SourceVersion
    new: SourceVersion


@dataclass
class _Export:
    destination: Path
    warnings: list[str] = field(default_factory=list)
    remaining: int = MAX_EXPORT_BYTES
    links: list[tuple[Path, str]] = field(default_factory=list)


def _git_environment() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
        LC_ALL="C",
    )
    return env


def _git_command(repo: Path, *args: str) -> list[str]:
    safe = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]
    return ["git", *safe, "-C", str(repo), *args]


def _git(repo: Path, *args: str) -> bytes:
    try:
        done = subprocess.run(  # noqa: S603
            _git_command(repo, *args), capture_output=True, env=_git_environment(), check=False
        )
    except OSError as exc:
        raise LoaderError(f"cannot run git: {exc}") from exc
    if done.returncode != 0:
        message = done.stderr.decode(errors="replace").strip()
        raise LoaderError(f"git {args[0]} failed in {repo}: {message or 'no output'}")
    return done.stdout


def resolve_ref(repo: Path, ref: str) -> str:
    """Return the full commit id. The ref can never be read as a git option."""
    if not ref or ref.startswith("-") or not ref.isprintable():
        raise LoaderError(f"invalid ref name: {ref!r}")
    try:
        out = _git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    except LoaderError as exc:
        raise LoaderError(f"{ref!r} is not a commit in {repo}: {exc}") from exc
    return out.decode().strip()


def _safe_parts(name: str) -> tuple[str, ...]:
    """Refuse tree entries that could be written outside the export or into git metadata."""
    parts = PurePosixPath(name).parts
    if not parts or name.startswith("/") or any(p == ".." or p.lower() == ".git" for p in parts):
        raise LoaderError(f"unsafe path in repository: {name!r}")
    return parts


def _tree(repo: Path, commit: str) -> Iterator[tuple[str, str, str]]:
    for entry in _git(repo, "ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
        if entry:
            meta, _, name = entry.partition(b"\t")
            mode, _, oid = meta.decode().split(" ")
            yield mode, oid, os.fsdecode(name)


def _read_blob(stream: IO[bytes], export: _Export) -> bytes:
    header = stream.readline().split()
    if len(header) != 3:
        raise LoaderError("an object is missing from the repository; is it a partial clone?")
    size = int(header[2])
    export.remaining -= size
    if export.remaining < 0:
        raise LoaderError(f"version is larger than {MAX_EXPORT_BYTES} bytes")
    data = stream.read(size)
    stream.read(1)
    return data


def _export_tree(repo: Path, commit: str, prefix: str, export: _Export, depth: int = 0) -> None:
    submodules: list[tuple[str, str]] = []
    with subprocess.Popen(  # noqa: S603
        _git_command(repo, "cat-file", "--batch"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=_git_environment(),
    ) as process:
        if process.stdin is None or process.stdout is None:
            raise LoaderError("cannot talk to git cat-file")
        for mode, oid, name in _tree(repo, commit):
            parts = _safe_parts(name)
            if mode == "160000":
                submodules.append((name, oid))
                continue
            process.stdin.write(oid.encode() + b"\n")
            process.stdin.flush()
            data = _read_blob(process.stdout, export)
            target = export.destination.joinpath(prefix, *parts)
            if mode == "120000":
                export.links.append((target, os.fsdecode(data)))
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as handle:
                handle.write(data)
        process.stdin.close()

    for name, oid in submodules:
        path = f"{prefix}{name}"
        export.destination.joinpath(path).mkdir(parents=True, exist_ok=True)
        source = repo / name
        if depth >= MAX_SUBMODULE_DEPTH or not _has_commit(source, oid):
            export.warnings.append(
                f"submodule {path} is not available locally at {oid[:12]}; "
                "run 'git submodule update --init --recursive' at that version"
            )
            continue
        _export_tree(source, oid, f"{path}/", export, depth + 1)


def _has_commit(repo: Path, oid: str) -> bool:
    # Without its own .git, git would silently answer from the parent repository.
    if repo.is_symlink() or not (repo / ".git").exists():
        return False
    try:
        _git(repo, "cat-file", "-e", f"{oid}^{{commit}}")
    except LoaderError:
        return False
    return True


def _create_links(export: _Export) -> None:
    """Create links last, so that no file is ever written through one."""
    root = export.destination.resolve()
    for link, target in export.links:
        name = link.relative_to(export.destination)
        if Path(target).is_absolute() or "\0" in target:
            export.warnings.append(f"skipped symbolic link that leaves the repository: {name}")
            continue
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
    for link, _ in export.links:
        _drop_escaping_link(link, root, export)


def _drop_escaping_link(link: Path, root: Path, export: _Export) -> None:
    if not link.is_symlink():
        return
    try:
        inside = link.resolve().is_relative_to(root)
    except (OSError, RuntimeError):
        inside = False
    if not inside:
        link.unlink()
        name = link.relative_to(export.destination)
        export.warnings.append(f"skipped symbolic link that leaves the repository: {name}")


def _copy_dependencies(repo: Path, directories: Iterable[str], export: _Export) -> None:
    root = export.destination.resolve()
    for name in directories:
        source, target = repo / name, export.destination / name
        if not source.is_dir() or not source.resolve().is_relative_to(repo.resolve()):
            raise LoaderError(f"dependency directory not found in the repository: {name}")
        if target.exists():
            raise LoaderError(f"{name} is tracked by git, so it must not be passed as --deps-dir")
        shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        for folder, folders, files in os.walk(target):
            for entry in (*folders, *files):
                _drop_escaping_link(Path(folder, entry), root, export)
        export.warnings.append(
            f"{name} was copied from the working tree, so both versions use the same dependencies"
        )


def _export_version(
    repo: Path, ref: str, destination: Path, deps_dirs: Iterable[str]
) -> SourceVersion:
    commit = resolve_ref(repo, ref)
    destination.mkdir()
    export = _Export(destination)
    _export_tree(repo, commit, "", export)
    _create_links(export)
    _copy_dependencies(repo, deps_dirs, export)
    return SourceVersion(ref, commit, destination, tuple(export.warnings))


@contextmanager
def load_versions(
    repo: Path, old_ref: str, new_ref: str, deps_dirs: Iterable[str] = ()
) -> Iterator[Workspace]:
    """Export both versions and delete them again when the block ends."""
    if not repo.is_dir():
        raise LoaderError(f"repository not found: {repo}")
    top = Path(os.fsdecode(_git(repo, "rev-parse", "--show-toplevel")).rstrip("\n"))
    directories = tuple(deps_dirs)
    with tempfile.TemporaryDirectory(prefix="slotwarden-") as temporary:
        root = Path(temporary).resolve()
        yield Workspace(
            root=root,
            old=_export_version(top, old_ref, root / "old", directories),
            new=_export_version(top, new_ref, root / "new", directories),
        )
