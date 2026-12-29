"""Compile an exported Foundry project and read its build-info files."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from slotwarden.errors import BuildError
from slotwarden.sandbox.runner import Runner

BUILD_INFO = Path("out/build-info")
_SOLC_VERSION = re.compile(r"=?\d+\.\d+\.\d+")
_PATH_KEYS = ("src", "test", "script")
_PATH_LIST_KEYS = ("libs", "include_paths")
_PLAIN_KEYS: dict[str, type] = {
    "optimizer": bool,
    "optimizer_runs": int,
    "via_ir": bool,
    "evm_version": str,
    "auto_detect_remappings": bool,
}
# Settings that have no effect on the result, or that SlotWarden always sets itself.
_IGNORED_QUIETLY = {
    *("out", "cache", "cache_path", "ffi", "fs_permissions", "build_info", "build_info_path"),
    *("extra_output", "extra_output_files", "ast", "offline", "verbosity", "gas_reports", "fuzz"),
    *("invariant", "fmt", "doc", "lint", "rpc_endpoints", "etherscan", "bytecode_hash"),
    *("cbor_metadata", "broadcast", "auto_detect_solc", "ignored_error_codes", "deny_warnings"),
}


@dataclass(frozen=True)
class CompilationUnit:
    """One solc run. AST ids are only unique inside a unit."""

    solc_version: str
    contracts: dict[str, dict[str, Any]]
    sources: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class Build:
    root: Path
    units: tuple[CompilationUnit, ...]
    warnings: tuple[str, ...] = ()

    def unit_of(self, qualified_name: str) -> CompilationUnit:
        """Return the compilation that contains ``path/File.sol:Contract``."""
        path, _, name = qualified_name.rpartition(":")
        found = [unit for unit in self.units if name in unit.contracts.get(path, {})]
        if not found:
            raise BuildError(f"contract {qualified_name} not found; {self._suggest(name)}")
        if len(found) > 1:
            versions = ", ".join(unit.solc_version for unit in found)
            raise BuildError(f"{qualified_name} was compiled more than once ({versions})")
        return found[0]

    def _suggest(self, name: str) -> str:
        matches = sorted(
            f"{path}:{name}"
            for unit in self.units
            for path, c in unit.contracts.items()
            if name in c
        )
        return f"did you mean {', '.join(matches)}?" if matches else "no contract has that name"


def _inside(value: object) -> bool:
    if not isinstance(value, str) or not value.isprintable():
        return False
    path = PurePosixPath(value)
    return not path.is_absolute() and ".." not in path.parts


def _remapping_is_safe(value: object) -> bool:
    return isinstance(value, str) and "=" in value and _inside(value.partition("=")[2])


def safe_settings(profile: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Keep only the settings that affect compilation and cannot run code or leave the project."""
    kept: dict[str, Any] = {}
    dropped: list[str] = []
    for key, value in profile.items():
        if key in _PATH_KEYS:
            ok = _inside(value)
        elif key in _PATH_LIST_KEYS:
            ok = isinstance(value, list) and all(map(_inside, value))
        elif key == "remappings":
            ok = isinstance(value, list) and all(map(_remapping_is_safe, value))
        elif key in ("solc", "solc_version"):
            # solc may also be the path of an executable.
            ok = isinstance(value, str) and _SOLC_VERSION.fullmatch(value) is not None
            key = "solc"
        elif key in _PLAIN_KEYS:
            ok = type(value) is _PLAIN_KEYS[key]
        elif key in _IGNORED_QUIETLY:
            continue
        else:
            ok = False
        if ok:
            kept[key] = value
        else:
            dropped.append(key)
    return kept, dropped


def write_safe_config(root: Path) -> list[str]:
    """Replace foundry.toml in the exported copy. Returns warnings."""
    path = root / "foundry.toml"
    if not path.is_file():
        raise BuildError("foundry.toml not found; only Foundry projects are supported")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise BuildError(f"cannot read foundry.toml: {exc}") from exc
    profiles = data.get("profile")
    profile = profiles.get("default", {}) if isinstance(profiles, dict) else {}
    kept, dropped = safe_settings(profile if isinstance(profile, dict) else {})
    settings = {
        **kept,
        "out": "out",
        "cache_path": "cache",
        "ffi": False,
        "offline": True,
        "ast": True,
        "build_info": True,
        "extra_output": ["storageLayout"],
    }
    # JSON strings, numbers, booleans and flat arrays are also valid TOML.
    lines = [f"{key} = {json.dumps(value)}" for key, value in settings.items()]
    text = "\n".join(["[profile.default]", *lines, "", "[lint]", "lint_on_build = false", ""])
    path.unlink()
    path.write_text(text, encoding="utf-8")
    # forge would load these and let them override the settings above.
    for name in (".env", "out", "cache"):
        stale = root / name
        if stale.is_symlink() or stale.is_file():
            stale.unlink()
        elif stale.is_dir():
            stale.rename(root / f"{name}.ignored-by-slotwarden")
    return [f"foundry.toml setting ignored: {key}" for key in sorted(dropped)]


def _diagnostics(stdout: str) -> tuple[list[str], list[str]]:
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return [], []
    errors: list[str] = []
    warnings: list[str] = []
    for item in data.get("errors") or [] if isinstance(data, dict) else []:
        text = str(item.get("formattedMessage") or item.get("message") or item).strip()
        if item.get("severity") == "error":
            errors.append(text)
        elif item.get("severity") == "warning":
            where = item.get("sourceLocation") or {}
            warnings.append(f"solc: {where.get('file', '?')}: {item.get('message', text)}")
    return errors, warnings


def read_build(root: Path, warnings: tuple[str, ...] = ()) -> Build:
    units = []
    for path in sorted((root / BUILD_INFO).glob("*.json")):
        if path.is_symlink():
            raise BuildError(f"unexpected symbolic link in the build output: {path.name}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            output = data["output"]
            units.append(
                CompilationUnit(
                    solc_version=str(data["solcVersion"]),
                    contracts=output.get("contracts") or {},
                    sources=output["sources"],
                )
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise BuildError(f"unreadable build-info file {path.name}: {exc}") from exc
    if not units:
        raise BuildError("forge produced no build-info; does the project contain contracts?")
    return Build(root, tuple(units), warnings)


def build_project(runner: Runner, root: Path) -> Build:
    """Compile ``root`` offline. Any compile error ends the run."""
    warnings = write_safe_config(root)
    command = ["forge", "build", "--force", "--offline", "--json", "--skip", "test", "script"]
    done = runner.run(command, root, {"FOUNDRY_PROFILE": "default", "NO_COLOR": "1"})
    errors, solc_warnings = _diagnostics(done.stdout)
    if errors or done.returncode != 0:
        detail = "\n".join(errors) or (done.stderr.strip() or done.stdout.strip())[-4000:]
        raise BuildError(f"{root.name} version does not compile:\n{detail}")
    return read_build(root, (*warnings, *dict.fromkeys(solc_warnings)))
