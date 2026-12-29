"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from slotwarden import __version__
from slotwarden.config import AuditConfig, ProxyKind, load_config
from slotwarden.errors import SlotWardenError
from slotwarden.sandbox.image import build_image

EXIT_ERROR = 1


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="slotwarden", description="Check a Solidity contract upgrade before it is deployed."
    )
    parser.add_argument("--version", action="version", version=f"slotwarden {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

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
