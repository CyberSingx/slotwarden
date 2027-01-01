"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from slotwarden import __version__
from slotwarden.audit import run_audit, runner_factory
from slotwarden.config import AuditConfig, Provider, ProxyKind, load_config
from slotwarden.errors import ConfigError, SlotWardenError
from slotwarden.report import EXIT_CODES, to_json, to_markdown
from slotwarden.sandbox.image import build_image

if TYPE_CHECKING:
    from slotwarden.ai.run import Reviewer

EXIT_ERROR = 1
MAX_NOTES_BYTES = 20_000


def _add_audit_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, metavar="FILE", help="TOML file with the options")
    parser.add_argument("--repo", type=Path, help="local git repository to audit")
    parser.add_argument("--old", dest="old_ref", metavar="REF", help="deployed version")
    parser.add_argument("--new", dest="new_ref", metavar="REF", help="version to upgrade to")
    parser.add_argument("--contract", metavar="PATH:NAME", help="implementation contract")
    parser.add_argument(
        "--new-contract", metavar="PATH:NAME", help="its name in the new version, if it changed"
    )
    parser.add_argument("--proxy-kind", choices=[kind.value for kind in ProxyKind])
    parser.add_argument(
        "--proxy-contract", metavar="PATH:NAME", help="custom proxy to check for slot collisions"
    )
    parser.add_argument(
        "--deps-dir",
        dest="deps_dirs",
        action="append",
        metavar="DIR",
        help="untracked dependency directory to copy, such as node_modules (repeatable)",
    )
    parser.add_argument("--image", help="sandbox image")
    parser.add_argument("--timeout", dest="limits.timeout_seconds", type=int, metavar="SECONDS")
    parser.add_argument("--memory", dest="limits.memory_mb", type=int, metavar="MB")
    parser.add_argument(
        "--no-openzeppelin", dest="tools.openzeppelin", action="store_false", default=None
    )
    parser.add_argument("--no-slither", dest="tools.slither", action="store_false", default=None)
    parser.add_argument("--ai-provider", dest="ai.provider", choices=[p.value for p in Provider])
    parser.add_argument("--ai-model", dest="ai.model", metavar="NAME")
    parser.add_argument(
        "--ai-budget", dest="ai.budget_usd", type=float, metavar="USD", help="default: 2"
    )


def _config_from(args: argparse.Namespace) -> AuditConfig:
    names = set(AuditConfig.model_fields)
    overrides: dict[str, Any] = {
        key: value for key, value in vars(args).items() if key.partition(".")[0] in names
    }
    return load_config(args.config, overrides)


def _show_config(args: argparse.Namespace) -> int:
    print(_config_from(args).model_dump_json(indent=2))
    return 0


def _prepare(args: argparse.Namespace) -> int:
    print("Building the sandbox image. This downloads several hundred megabytes.", file=sys.stderr)
    print(build_image(args.solc or ()))
    return 0


def _progress(message: str) -> None:
    print(f"slotwarden: {message}", file=sys.stderr)


def _reviewer(args: argparse.Namespace, config: AuditConfig) -> Reviewer | None:
    if not args.use_ai:
        if args.ai_notes is not None:
            raise ConfigError("--ai-notes only works together with --ai")
        return None
    notes = ""
    if args.ai_notes is not None:
        try:
            content = args.ai_notes.read_bytes()
            notes = content.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError(f"cannot read the notes: {exc}") from exc
        if len(content) > MAX_NOTES_BYTES:
            raise ConfigError(f"the notes are longer than {MAX_NOTES_BYTES} bytes")
    try:
        from slotwarden.ai.run import create_reviewer
    except ModuleNotFoundError as exc:
        raise ConfigError(
            f"the AI review needs the package {exc.name}; run pip install 'slotwarden[ai]'"
        ) from exc
    reviewer = create_reviewer(config, notes)
    _progress(reviewer.notice)
    return reviewer


def _audit(args: argparse.Namespace) -> int:
    config = _config_from(args)
    if args.unsafe_local:
        _progress("warning: running tools on untrusted code without a sandbox")
    reviewer = _reviewer(args, config)
    report = run_audit(config, runner_factory(config, args.unsafe_local), _progress, reviewer)
    text = to_json(report) if args.format == "json" else to_markdown(report)
    if args.output is None:
        sys.stdout.write(text)
    else:
        try:
            args.output.write_text(text, encoding="utf-8")
        except OSError as exc:
            raise SlotWardenError(f"cannot write the report: {exc}") from exc
    _progress(f"verdict: {report.verdict.value}")
    return EXIT_CODES[report.verdict]


_EXIT_HELP = """\
exit codes:
  0   no blocking issue found
  1   the audit could not be completed
  2   wrong command line options
  10  needs human confirmation
  20  block upgrade
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="slotwarden", description="Check a Solidity contract upgrade before it is deployed."
    )
    parser.add_argument("--version", action="version", version=f"slotwarden {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    audit = commands.add_parser(
        "audit",
        help="compare two versions and write a report",
        epilog=_EXIT_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_audit_options(audit)
    audit.add_argument("--format", choices=["markdown", "json"], default="markdown")
    audit.add_argument("--output", type=Path, metavar="FILE", help="default: standard output")
    audit.add_argument(
        "--unsafe-local",
        action="store_true",
        help="run forge, node and slither on this machine without a sandbox",
    )
    audit.add_argument(
        "--ai",
        dest="use_ai",
        action="store_true",
        help="also let a language model review permissions and business logic; "
        "this sends source code to the provider and costs money",
    )
    audit.add_argument(
        "--ai-notes",
        type=Path,
        metavar="FILE",
        help="what the developers say about the upgrade, for the AI review",
    )
    audit.set_defaults(handler=_audit)

    prepare = commands.add_parser("prepare", help="build the sandbox image (uses the network)")
    prepare.add_argument(
        "--solc", action="append", metavar="VERSION", help="also install this solc (repeatable)"
    )
    prepare.set_defaults(handler=_prepare)

    show = commands.add_parser("show-config", help="validate the options and print the result")
    _add_audit_options(show)
    show.set_defaults(handler=_show_config)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result: int = args.handler(args)
        return result
    except SlotWardenError as exc:
        print(f"slotwarden: error: {exc}", file=sys.stderr)
        return EXIT_ERROR
