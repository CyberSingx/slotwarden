"""Run every check on one upgrade and collect the report."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from slotwarden import __version__
from slotwarden.adapters.common import AdapterResult, skipped
from slotwarden.adapters.openzeppelin import NAME as OPENZEPPELIN
from slotwarden.adapters.openzeppelin import run_openzeppelin
from slotwarden.adapters.slither import NAME as SLITHER
from slotwarden.adapters.slither import run_slither
from slotwarden.checks import ContractView, check_initializers, check_upgrade_pattern
from slotwarden.config import AuditConfig
from slotwarden.errors import BuildError
from slotwarden.foundry import Build, build_project
from slotwarden.guide import by_hand, with_guide
from slotwarden.loader import SourceVersion, Workspace, load_versions
from slotwarden.models import (
    AiRun,
    CheckResult,
    CheckStatus,
    Finding,
    Report,
    VersionInfo,
    sort_findings,
)
from slotwarden.sandbox import DockerRunner, LocalRunner, Runner
from slotwarden.sandbox.image import default_image, require_image
from slotwarden.soltree import SourceTree
from slotwarden.storage.compare import check_namespaces, compare_layouts, compare_with_proxy
from slotwarden.storage.layout import Layout, read_layout

if TYPE_CHECKING:
    from slotwarden.ai.run import Material, Reviewer

Progress = Callable[[str], None]
RunnerFactory = Callable[[Path], Runner]


def _done(name: str, detail: str = "") -> CheckResult:
    return CheckResult(name=name, status=CheckStatus.COMPLETED, detail=detail)


def runner_factory(config: AuditConfig, unsafe_local: bool) -> RunnerFactory:
    if unsafe_local:
        return lambda workspace: LocalRunner(workspace, config.limits)
    image = config.image or default_image()
    require_image(image)
    return lambda workspace: DockerRunner(workspace, config.limits, image)


class _Audit:
    def __init__(self, config: AuditConfig, workspace: Workspace, runner: Runner) -> None:
        self.config = config
        self.workspace = workspace
        self.runner = runner
        self.checks: list[CheckResult] = []
        self.findings: list[Finding] = []
        self.ai: AiRun | None = None
        self._views: tuple[ContractView, ContractView] | None = None
        self._layouts: tuple[Layout, Layout] | None = None

    def _tree(self, build: Build, contract: str, version: str) -> SourceTree:
        return SourceTree(build.unit_of(contract), build.root, version)

    def static_checks(self, old: Build, new: Build) -> None:
        config = self.config
        old_tree = self._tree(old, config.contract, "old")
        new_tree = self._tree(new, config.target_contract, "new")
        old_layout = read_layout(old_tree, config.contract)
        new_layout = read_layout(new_tree, config.target_contract)
        before = ContractView(old_tree, config.contract)
        after = ContractView(new_tree, config.target_contract)
        self._views, self._layouts = (before, after), (old_layout, new_layout)
        for name, view in (("old", before), ("new", after)):
            if view.node.get("abstract") or view.node.get("contractKind") != "contract":
                raise BuildError(
                    f"{view.name} in the {name} version is not a contract that can be deployed"
                )

        found = compare_layouts(old_layout, new_layout)
        self.checks.append(
            _done(
                "storage layout",
                f"{len(old_layout.variables)} old and {len(new_layout.variables)} new variables, "
                f"{len(old_layout.namespaces)} old and {len(new_layout.namespaces)} new namespaces",
            )
        )
        found += self._proxy(old, new, new_layout)
        found += check_initializers(after, before)
        self.checks.append(_done("initializers"))
        found += check_upgrade_pattern(after, before, config.proxy_kind)
        self.checks.append(_done("upgrade pattern"))

        # The same checks on the old version alone show what the upgrade did not introduce.
        known = {
            (finding.rule, finding.title)
            for finding in (
                *check_namespaces(old_layout),
                *check_initializers(before, before),
                *check_upgrade_pattern(before, before, config.proxy_kind),
            )
        }
        self.findings += [
            f.model_copy(update={"preexisting": True}) if (f.rule, f.title) in known else f
            for f in found
        ]

    def _proxy(self, old: Build, new: Build, implementation: Layout) -> list[Finding]:
        name, proxy = "proxy storage", self.config.proxy_contract
        if proxy is None:
            detail = "assumes a standard ERC-1967 proxy; use --proxy-contract for a custom one"
            self.checks.append(
                CheckResult(name=name, status=CheckStatus.NOT_APPLICABLE, detail=detail)
            )
            return []
        # The proxy that is already deployed belongs to the old version.
        try:
            tree, version = self._tree(old, proxy, "old"), "old"
        except BuildError:
            tree, version = self._tree(new, proxy, "new"), "new"
        findings = compare_with_proxy(read_layout(tree, proxy), implementation)
        self.checks.append(_done(name, f"{proxy} from the {version} version"))
        return findings

    def external_checks(self, progress: Progress) -> None:
        config = self.config
        names = (config.contract, config.target_contract)
        results: list[AdapterResult] = []
        if config.tools.openzeppelin:
            progress("running OpenZeppelin upgrades-core")
            results.append(run_openzeppelin(self.runner, self.workspace, *names))
        else:
            results.append(skipped(OPENZEPPELIN, "disabled by the user"))
        if config.tools.slither:
            progress("running Slither")
            results.append(run_slither(self.runner, self.workspace, *names, self._slither_proxy()))
        else:
            results.append(skipped(SLITHER, "disabled by the user"))
        for result in results:
            self.checks.append(result.check)
            self.findings += result.findings

    def ai_review(self, reviewer: Reviewer, progress: Progress) -> None:
        # Imported here, because the packages it needs are optional.
        from slotwarden.ai.run import run_review

        progress("running the AI review")
        outcome = run_review(self.config, reviewer, self._material())
        self.checks.append(outcome.check)
        self.findings += outcome.findings
        self.ai = outcome.run

    def _material(self) -> Material:
        from slotwarden.ai.run import Material

        if self._views is None or self._layouts is None:
            raise RuntimeError("the static checks have to run first")
        return Material(
            self.workspace,
            *self._views,
            self._layouts,
            tuple(self.checks),
            sort_findings(self.findings),
        )

    def _slither_proxy(self) -> str | None:
        """Slither looks for the proxy in the old version only."""
        proxy = self.config.proxy_contract
        if proxy is None:
            return None
        path = self.workspace.old.root / proxy.rpartition(":")[0]
        return proxy if path.is_file() else None


def _info(version: SourceVersion, contract: str) -> VersionInfo:
    return VersionInfo(ref=version.ref, commit=version.commit, contract=contract)


def run_audit(
    config: AuditConfig,
    factory: RunnerFactory,
    progress: Progress = lambda _: None,
    reviewer: Reviewer | None = None,
) -> Report:
    progress("exporting both versions")
    with load_versions(config.repo, config.old_ref, config.new_ref, config.deps_dirs) as space:
        runner = factory(space.root)
        builds = []
        for version in (space.old, space.new):
            progress(f"compiling the {version.root.name} version ({version.ref})")
            try:
                builds.append(build_project(runner, version.root))
            except BuildError as exc:
                hints = "".join(f"\nnote: {w}" for w in version.warnings if "submodule" in w)
                raise BuildError(f"{exc}{hints}") from exc
        old, new = builds
        audit = _Audit(config, space, runner)
        progress("comparing storage and checking the code")
        audit.static_checks(old, new)
        audit.external_checks(progress)
        if reviewer is not None:
            audit.ai_review(reviewer, progress)
        warnings = [
            *(f"old: {w}" for w in (*space.old.warnings, *_own_warnings(old))),
            *(f"new: {w}" for w in (*space.new.warnings, *new.warnings)),
        ]
        if not runner.sandboxed:
            warnings.insert(0, "ran without a sandbox (--unsafe-local)")
        return Report(
            tool_version=__version__,
            old=_info(space.old, config.contract),
            new=_info(space.new, config.target_contract),
            proxy_kind=config.proxy_kind.value,
            sandboxed=runner.sandboxed,
            checks=tuple(by_hand(check) for check in audit.checks),
            findings=sort_findings(with_guide(finding) for finding in audit.findings),
            warnings=tuple(warnings),
            ai=audit.ai,
        )


def _own_warnings(build: Build) -> list[str]:
    """Compiler warnings matter only for the version that is going to be deployed."""
    return [warning for warning in build.warnings if not warning.startswith("solc: ")]
