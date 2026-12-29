import json
from pathlib import Path

import pytest

from slotwarden import __version__
from slotwarden.cli import main
from slotwarden.config import load_config
from slotwarden.errors import ConfigError

BASE = {
    "repo": "/tmp/repo",
    "old_ref": "v1",
    "new_ref": "v2",
    "contract": "src/Vault.sol:Vault",
    "proxy_kind": "uups",
}
ARGS = ["--repo", "/tmp/repo", "--old", "v1", "--new", "v2", "--proxy-kind", "uups"]


def test_version(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_command_line_overrides_file(tmp_path: Path, capsys):
    file = tmp_path / "audit.toml"
    file.write_text(
        'repo = "project"\nold_ref = "a"\nnew_ref = "b"\nproxy_kind = "uups"\n'
        'contract = "src/A.sol:A"\n[limits]\nmemory_mb = 512\ntimeout_seconds = 9\n'
    )
    assert main(["show-config", "--config", str(file), "--new", "c", "--timeout", "20"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["repo"] == str(tmp_path / "project")
    assert (shown["old_ref"], shown["new_ref"]) == ("a", "c")
    assert (shown["limits"]["memory_mb"], shown["limits"]["timeout_seconds"]) == (512, 20)


def test_tools_can_be_disabled(capsys):
    assert main(["show-config", *ARGS, "--contract", "A.sol:A", "--no-slither"]) == 0
    assert json.loads(capsys.readouterr().out)["tools"] == {"openzeppelin": True, "slither": False}


def test_missing_option_is_a_clean_error(capsys):
    assert main(["show-config", *ARGS]) == 1
    assert "contract" in capsys.readouterr().err


@pytest.mark.parametrize(
    "name",
    [
        "Vault",
        "../x/A.sol:A",
        "/abs/A.sol:A",
        "-x.sol:A",
        "src/A.sol:A;id",
        "src/A.txt:A",
        "a\n.sol:A",
    ],
)
def test_bad_contract_names_are_rejected(name):
    with pytest.raises(ConfigError):
        load_config(None, {**BASE, "contract": name})


@pytest.mark.parametrize("field", [{"deps_dirs": ["../up"]}, {"image": "-v"}, {"typo": 1}])
def test_unsafe_or_unknown_values_are_rejected(field):
    with pytest.raises(ConfigError):
        load_config(None, {**BASE, **field})


def test_unsafe_local_cannot_come_from_a_file(tmp_path: Path):
    file = tmp_path / "audit.toml"
    file.write_text("unsafe_local = true\n")
    with pytest.raises(ConfigError, match="--unsafe-local"):
        load_config(file, dict(BASE))


def test_new_contract_defaults_to_contract():
    assert load_config(None, dict(BASE)).target_contract == "src/Vault.sol:Vault"
    renamed = load_config(None, {**BASE, "new_contract": "src/V2.sol:V2"})
    assert renamed.target_contract == "src/V2.sol:V2"
