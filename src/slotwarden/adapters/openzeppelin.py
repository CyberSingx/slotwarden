"""OpenZeppelin upgrades-core: a second opinion on storage and on unsafe code."""

from __future__ import annotations

import shutil
from importlib import resources
from pathlib import Path
from typing import Any

from slotwarden.adapters.common import AdapterResult, failed, parse_object, skipped
from slotwarden.errors import SandboxError
from slotwarden.foundry import BUILD_INFO
from slotwarden.loader import Workspace
from slotwarden.models import (
    CheckResult,
    CheckStatus,
    Evidence,
    Finding,
    Location,
    Severity,
    StorageChange,
)
from slotwarden.sandbox.runner import Runner

NAME = "openzeppelin upgrades-core"
_SCRIPT = "openzeppelin_validate.js"
_IMAGE_MODULE = "/opt/oz/node_modules/@openzeppelin/upgrades-core"

_SUPPORTED, _UNSURE = Evidence.SUPPORTED, Evidence.NEEDS_CONFIRMATION
_CODE_RULES: dict[str, tuple[Severity, Evidence, str]] = {
    "constructor": (Severity.HIGH, _UNSURE, "The contract has a constructor"),
    "delegatecall": (Severity.HIGH, _UNSURE, "The contract uses delegatecall"),
    "selfdestruct": (Severity.HIGH, _SUPPORTED, "The contract uses selfdestruct"),
    "state-variable-assignment": (
        Severity.HIGH,
        _SUPPORTED,
        "State variable {name} has an initial value",
    ),
    "state-variable-immutable": (Severity.LOW, _UNSURE, "{name} is immutable"),
    "external-library-linking": (Severity.LOW, _UNSURE, "External library {name} is linked"),
    "missing-public-upgradeto": (Severity.CRITICAL, _SUPPORTED, "No public upgrade function"),
    "internal-function-storage": (
        Severity.HIGH,
        _SUPPORTED,
        "{name} stores an internal function pointer",
    ),
    "missing-initializer": (Severity.MEDIUM, _UNSURE, "No initializer found"),
    "missing-initializer-call": (
        Severity.MEDIUM,
        _UNSURE,
        "Parent initializers are not called: {parentContracts}",
    ),
    "duplicate-initializer-call": (
        Severity.MEDIUM,
        _UNSURE,
        "{parentInitializer} is called more than once",
    ),
    "incorrect-initializer-order": (
        Severity.LOW,
        _UNSURE,
        "Parent initializers are called in an unusual order",
    ),
}


def _location(source: object) -> Location | None:
    path, _, line = str(source or "").rpartition(":")
    return Location(path=path, line=int(line)) if path and line.isdigit() and int(line) else None


def _code_finding(error: dict[str, Any]) -> Finding:
    kind = str(error.get("kind"))
    default = (Severity.HIGH, _UNSURE, f"Unsafe code: {kind}")
    severity, evidence, title = _CODE_RULES.get(kind, default)
    values = {
        key: ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        for key, value in error.items()
    }
    try:
        title = title.format(**values)
    except KeyError:
        title = f"Unsafe code: {kind}"
    known = kind in _CODE_RULES
    return Finding(
        rule=f"oz-{kind}" if known else "oz-other",
        title=title,
        severity=severity,
        evidence=evidence,
        impact="OpenZeppelin upgrades-core considers this unsafe behind a proxy.",
        recommendation="Remove it, or confirm that it is safe for this contract.",
        location=_location(error.get("src")),
        source="openzeppelin",
    )


def _describe(variable: dict[str, Any] | None) -> str | None:
    return f"{variable.get('type')} {variable.get('label')}" if variable else None


def _storage_finding(operations: list[dict[str, Any]], exact: bool) -> Finding:
    rows = []
    for operation in operations:
        place = operation.get("original") or operation.get("updated") or {}
        rows.append(
            StorageChange(
                slot=str(place.get("slot") if place.get("slot") is not None else "unknown"),
                offset=int(place.get("offset") or 0),
                old=_describe(operation.get("original")),
                new=_describe(operation.get("updated")),
                consequence=str(operation.get("kind")),
            )
        )
    only_renames = all(operation.get("kind") == "rename" for operation in operations)
    first = next((o["updated"] for o in operations if o.get("updated")), None)
    return Finding(
        rule="oz-storage-layout",
        title="The storage layouts are not compatible",
        severity=Severity.MEDIUM if only_renames else Severity.HIGH,
        evidence=_UNSURE if only_renames or not exact else _SUPPORTED,
        impact="OpenZeppelin upgrades-core expects existing values to be lost or misread.",
        recommendation="See SlotWarden's own storage findings, and restore the old layout.",
        location=_location(first.get("src")) if first else None,
        storage=tuple(rows),
        source="openzeppelin",
    )


def parse(output: str, contract: str) -> AdapterResult:
    data = parse_object(output)
    contracts = data.get("contracts") or []
    if len(contracts) != 1 or contracts[0].get("contract") != contract:
        return failed(NAME, f"{contract} was not checked")
    item = contracts[0]
    if not item.get("layoutCompared"):
        return failed(NAME, "the storage layout was not compared with the old version")
    notes = " ".join(str(note) for note in data.get("notes") or [])
    findings = [_code_finding(error) for error in item.get("errors") or []]
    operations = item.get("operations") or []
    if operations:
        findings.append(_storage_finding(operations, exact=not notes))
    check = CheckResult(name=NAME, status=CheckStatus.COMPLETED, detail=notes)
    return AdapterResult(check, tuple(findings))


def run_openzeppelin(
    runner: Runner, workspace: Workspace, old_contract: str, new_contract: str
) -> AdapterResult:
    """The old version is always passed as reference. Without it storage would go unchecked."""
    if not runner.has("node"):
        return skipped(NAME, "node is not installed")
    tools = workspace.root / "tools"
    tools.mkdir(exist_ok=True)
    script = tools / _SCRIPT
    with resources.as_file(resources.files("slotwarden.adapters") / _SCRIPT) as source:
        shutil.copyfile(source, script)
    folders: list[Path] = [workspace.old.root / BUILD_INFO, workspace.new.root / BUILD_INFO]
    command = ["node", runner.path(script), *map(runner.path, folders), old_contract, new_contract]
    env = {"SLOTWARDEN_UPGRADES_CORE": _IMAGE_MODULE} if runner.sandboxed else {}
    try:
        done = runner.run(command, workspace.root, env)
        if done.returncode != 0:
            return failed(NAME, done.stderr or done.stdout)
        return parse(done.stdout, new_contract)
    except (SandboxError, KeyError, TypeError, ValueError, AttributeError) as exc:
        return failed(NAME, f"{type(exc).__name__}: {exc}")
