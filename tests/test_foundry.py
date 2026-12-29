import json
import tomllib

import pytest
from conftest import needs_docker

from slotwarden import foundry
from slotwarden.config import Limits
from slotwarden.errors import BuildError
from slotwarden.foundry import build_project, read_build, safe_settings, write_safe_config
from slotwarden.sandbox import DockerRunner, Result
from slotwarden.sandbox.image import default_image

SOURCE = "// SPDX-License-Identifier: MIT\npragma solidity ^0.8.20;\ncontract A { uint256 x; }\n"


class FakeRunner:
    def __init__(self, result):
        self.result = result

    def run(self, command, cwd, env=None):
        self.command = command
        return self.result


def test_dangerous_settings_are_dropped():
    kept, dropped = safe_settings(
        {
            "src": "contracts",
            "solc": "./evil",
            "ffi": True,
            "remappings": ["a/=lib/a/", "b/=/etc/"],
            "libs": ["lib", "../../other"],
            "allow_paths": ["/"],
            "via_ir": True,
            "optimizer_runs": "many",
        }
    )
    assert kept == {"src": "contracts", "via_ir": True}
    assert sorted(dropped) == ["allow_paths", "libs", "optimizer_runs", "remappings", "solc"]


def test_useful_settings_are_kept():
    profile = {"solc_version": "0.8.24", "libs": ["lib"], "remappings": ["@oz/=lib/oz/"]}
    kept, dropped = safe_settings(profile)
    assert kept == {"solc": "0.8.24", "libs": ["lib"], "remappings": ["@oz/=lib/oz/"]}
    assert dropped == []


def test_config_is_rewritten(tmp_path):
    (tmp_path / "foundry.toml").write_text(
        '[profile.default]\nffi = true\nsrc = "contr\\"acts"\n'
        '[profile.default.vyper]\npath = "/x"\n'
    )
    (tmp_path / ".env").write_text("FOUNDRY_FFI=true")
    (tmp_path / "out").mkdir()
    assert write_safe_config(tmp_path) == ["foundry.toml setting ignored: vyper"]
    written = tomllib.loads((tmp_path / "foundry.toml").read_text())["profile"]["default"]
    assert (written["ffi"], written["offline"], written["src"]) == (False, True, 'contr"acts')
    assert not (tmp_path / ".env").exists()
    assert not (tmp_path / "out").exists()


def test_not_a_foundry_project(tmp_path):
    with pytest.raises(BuildError, match="only Foundry"):
        write_safe_config(tmp_path)


def test_compile_errors_stop_the_run(tmp_path):
    (tmp_path / "foundry.toml").write_text("")
    errors = [{"severity": "error", "formattedMessage": "ParserError: boom"}]
    runner = FakeRunner(Result(1, json.dumps({"errors": errors}), ""))
    with pytest.raises(BuildError, match="boom"):
        build_project(runner, tmp_path)


def test_failure_without_json_still_stops_the_run(tmp_path):
    (tmp_path / "foundry.toml").write_text("")
    with pytest.raises(BuildError, match="no solc installed"):
        build_project(FakeRunner(Result(1, "", "no solc installed")), tmp_path)


def test_unusable_build_info(tmp_path):
    with pytest.raises(BuildError, match="no build-info"):
        read_build(tmp_path)
    folder = tmp_path / foundry.BUILD_INFO
    folder.mkdir(parents=True)
    (folder / "x.json").write_text("{}")
    with pytest.raises(BuildError, match="unreadable"):
        read_build(tmp_path)


def test_unit_lookup():
    unit = foundry.CompilationUnit("0.8.30", {"src/A.sol": {"A": {}}}, {})
    build = foundry.Build(None, (unit,))
    assert build.unit_of("src/A.sol:A") is unit
    with pytest.raises(BuildError, match=r"did you mean src/A\.sol:A"):
        build.unit_of("A.sol:A")
    with pytest.raises(BuildError, match="more than once"):
        foundry.Build(None, (unit, unit)).unit_of("src/A.sol:A")


@needs_docker
def test_real_build(tmp_path):
    good, bad = tmp_path / "old", tmp_path / "new"
    for root, source in (
        (good, SOURCE + "contract B { function f(uint a) public pure { uint b; } }"),
        (bad, SOURCE + "!"),
    ):
        (root / "src").mkdir(parents=True)
        (root / "foundry.toml").write_text("[profile.default]\nffi = true\n")
        (root / "src/A.sol").write_text(source)
    runner = DockerRunner(tmp_path, Limits(), default_image())
    build = build_project(runner, good)
    contract = build.unit_of("src/A.sol:A").contracts["src/A.sol"]["A"]
    assert contract["storageLayout"]["storage"][0]["label"] == "x"
    assert "ast" in build.units[0].sources["src/A.sol"]
    assert any("Unused function parameter" in w for w in build.warnings)
    with pytest.raises(BuildError, match="new version does not compile"):
        build_project(runner, bad)
