import tomllib
from pathlib import Path

from slotwarden.ai.keys import KEY_NAMES
from slotwarden.config import AuditConfig

ROOT = Path(__file__).parent.parent


def test_the_configuration_example_in_the_readme_is_valid():
    text = (ROOT / "README.md").read_text()
    example = text.partition("```toml\n")[2].partition("```")[0]
    config = AuditConfig.model_validate(tomllib.loads(example))
    assert config.ai.budget_usd == 2.0


def test_the_key_example_contains_only_placeholders():
    lines = [
        line.removeprefix("# ")
        for line in (ROOT / ".env.example").read_text().splitlines()
        if "=" in line
    ]
    assert dict(line.split("=") for line in lines) == dict.fromkeys(
        KEY_NAMES.values(), "your-key-here"
    )
