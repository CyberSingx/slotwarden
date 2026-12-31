"""Find the API key without ever showing it."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from pydantic import SecretStr

from slotwarden.config import Provider
from slotwarden.errors import ConfigError

KEY_NAMES = {
    Provider.DEEPSEEK: "DEEPSEEK_API_KEY",
    Provider.ANTHROPIC: "ANTHROPIC_API_KEY",
    Provider.OPENAI: "OPENAI_API_KEY",
}


def _from_file(path: Path, name: str) -> str:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {type(exc).__name__}") from None
    value = ""
    for line in lines:
        key, separator, text = line.strip().removeprefix("export ").partition("=")
        if separator and key.strip() == name:
            value = text.strip()
            if value[:1] in ("'", '"'):
                value = value[1:].partition(value[0])[0]
            else:
                value = value.partition(" #")[0].strip()
    return value


def load_key(
    provider: Provider,
    audited: Path,
    env: Mapping[str, str] | None = None,
    folder: Path | None = None,
) -> SecretStr:
    """Read the key from the environment, or else from ``.env`` in the current folder.

    A ``.env`` inside the audited repository is not used. Whoever wrote that repository could
    otherwise have the code sent to an account of their own.
    """
    name = KEY_NAMES[provider]
    value = (os.environ if env is None else env).get(name, "").strip()
    file = (folder or Path.cwd()) / ".env"
    inside = file.resolve().is_relative_to(audited.resolve())
    if not value and not inside:
        value = _from_file(file, name)
    if not value:
        hint = " (the .env file of the audited repository is not used)" if inside else ""
        raise ConfigError(f"set {name} in the environment or in a local .env file{hint}")
    if not (value.isascii() and value.isprintable()) or " " in value:
        raise ConfigError(f"{name} contains characters that no API key has")
    return SecretStr(value)
