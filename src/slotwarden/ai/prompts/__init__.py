"""Prompts, one Markdown file each.

A file starts with its version between two ``+++`` lines. The version has to grow whenever the
text changes; ``tests/test_prompts.py`` checks that. Reports name the version and the hash, so that
two results can be compared only when they come from the same prompts.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from importlib import resources

_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
NAMES = ("auditor", "task", "reminder")


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    text: str
    sha256: str
    """Hash of the whole file."""

    def render(self, **values: str) -> str:
        """Fill in ``{{name}}``. Values are inserted as they are and never expanded again."""
        expected = set(_PLACEHOLDER.findall(self.text))
        if expected != set(values):
            raise ValueError(f"prompt {self.name} needs exactly these values: {sorted(expected)}")
        return _PLACEHOLDER.sub(lambda match: values[match[1]], self.text)


def parse_prompt(name: str, content: str) -> Prompt:
    empty, _, rest = content.partition("+++\n")
    header, separator, text = rest.partition("\n+++\n")
    if empty or not separator:
        raise ValueError(f"prompt {name} has no header")
    version = tomllib.loads(header).get("version")
    if type(version) is not int or version < 1:
        raise ValueError(f"prompt {name} has no valid version")
    digest = hashlib.sha256(content.encode()).hexdigest()
    return Prompt(name, version, text.strip(), digest)


def load_prompt(name: str) -> Prompt:
    if name not in NAMES:
        raise ValueError(f"unknown prompt: {name}")
    file = resources.files(__name__).joinpath(f"{name}.md")
    return parse_prompt(name, file.read_text(encoding="utf-8"))
