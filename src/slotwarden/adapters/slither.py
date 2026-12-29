"""Slither's upgradeability checks.

Slither is licensed under AGPL-3.0. SlotWarden only starts its command line program and reads the
JSON that it prints. It must not be imported here.
"""

from __future__ import annotations

from typing import Any

from slotwarden.adapters.common import AdapterResult, failed, parse_object, skipped
from slotwarden.errors import SandboxError
from slotwarden.loader import Workspace
from slotwarden.models import CheckResult, CheckStatus, Evidence, Finding, Location, Severity
from slotwarden.sandbox.runner import Runner

NAME = "slither upgradeability"
_TOOL = "slither-check-upgradeability"
# The JSON output has no impact field. These are the levels from --list-detectors, except for the
# four checks that compare variables. They go by index and treat every struct and enum as changed
# when the versions are compiled separately. SlotWarden's own layout check always runs and is exact,
# so they are kept only as a hint.
_IMPACT = {
    "became-constant": Severity.HIGH,
    "function-id-collision": Severity.HIGH,
    "function-shadowing": Severity.HIGH,
    "missing-calls": Severity.HIGH,
    "missing-init-modifier": Severity.HIGH,
    "multiple-calls": Severity.HIGH,
    "order-vars-contracts": Severity.LOW,
    "order-vars-proxy": Severity.LOW,
    "variables-initialized": Severity.HIGH,
    "were-constant": Severity.HIGH,
    "extra-vars-proxy": Severity.LOW,
    "missing-variables": Severity.LOW,
    "multiple-new-reinitializers": Severity.LOW,
    "extra-vars-v2": Severity.INFO,
    "init-inherited": Severity.INFO,
    "init-missing": Severity.INFO,
    "initialize-target": Severity.INFO,
    "initializer-missing": Severity.INFO,
}
# Facts that Slither reads directly from the code. Its other checks compare names or follow calls
# in a simplified way, so a person has to confirm them. Exact positions come from the layout check.
_FACTS = {"became-constant", "were-constant", "variables-initialized", "function-id-collision"}
_INEXACT = {"order-vars-contracts", "order-vars-proxy", "extra-vars-proxy", "missing-variables"}
_COMPARES = {
    *("became-constant", "were-constant", "order-vars-contracts", "missing-variables"),
    *("extra-vars-v2", "multiple-new-reinitializers"),
}


def _locations(result: dict[str, Any], roots: dict[str, str]) -> list[Location]:
    found = []
    for element in result.get("elements") or []:
        source = element.get("source_mapping") or {}
        absolute = str(source.get("filename_absolute") or "")
        lines = source.get("lines") or [None]
        for version, root in roots.items():
            if absolute.startswith(f"{root}/"):
                path = absolute.removeprefix(f"{root}/")
                found.append(Location(path=path, line=lines[0], version=version))
    return found


def parse(output: str, roots: dict[str, str]) -> AdapterResult:
    data = parse_object(output)
    if data.get("success") is not True:
        return failed(NAME, str(data.get("error") or "unknown error"))
    results = data["results"]
    # Slither also reports success when it stopped before comparing anything.
    if results.get("contract_v2-present") is not True:
        return failed(NAME, "the two versions were not compared")
    findings = []
    for result in results.get("detectors") or []:
        check = str(result["check"])
        locations = _locations(result, roots)
        new = [found for found in locations if found.version == "new"]
        place = next(iter(new or locations), None)
        if locations and not new and check not in _COMPARES:
            continue  # Only about the version that is being replaced.
        fact = check in _FACTS
        title = " ".join(str(result.get("description") or check).split())
        for root in roots.values():
            title = title.replace(f"{root}/", "")
        findings.append(
            Finding(
                rule=f"slither-{check}",
                title=title[:300],
                severity=_IMPACT.get(check, Severity.MEDIUM),
                evidence=Evidence.SUPPORTED if fact else Evidence.NEEDS_CONFIRMATION,
                impact=f"Reported by Slither's {check} check."
                + (" The storage findings show the exact positions." if check in _INEXACT else ""),
                recommendation="See https://github.com/crytic/slither/wiki/Upgradeability-Checks",
                location=place,
                source="slither",
            )
        )
    return AdapterResult(CheckResult(name=NAME, status=CheckStatus.COMPLETED), tuple(findings))


def run_slither(
    runner: Runner,
    workspace: Workspace,
    old_contract: str,
    new_contract: str,
    proxy_contract: str | None = None,
) -> AdapterResult:
    if not runner.has(_TOOL):
        return skipped(NAME, f"{_TOOL} is not installed")
    old, new = runner.path(workspace.old.root), runner.path(workspace.new.root)
    command = [
        *(_TOOL, old, old_contract.rpartition(":")[2]),
        *("--new-contract-filename", new),
        *("--new-contract-name", new_contract.rpartition(":")[2]),
        *("--foundry-ignore-compile", "--json", "-"),
    ]
    if proxy_contract:
        command += ["--proxy-name", proxy_contract.rpartition(":")[2]]
    try:
        done = runner.run(command, workspace.root)
        if not done.stdout.strip():
            return failed(NAME, done.stderr)
        return parse(done.stdout, {"old": old, "new": new})
    except (SandboxError, KeyError, TypeError, ValueError, AttributeError) as exc:
        return failed(NAME, f"{type(exc).__name__}: {exc}")
