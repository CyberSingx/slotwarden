import os
from pathlib import Path

import pytest
from conftest import GitRepo

from slotwarden import loader
from slotwarden.errors import LoaderError
from slotwarden.loader import load_versions, resolve_ref


def snapshot(root: Path) -> dict[str, tuple[int, bytes]]:
    return {
        str(p.relative_to(root)): (p.stat().st_mtime_ns, p.read_bytes())
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_exports_both_versions_and_leaves_the_repo_alone(git_repo):
    first = git_repo.commit({"src/A.sol": "old"}, tag="v1")
    second = git_repo.commit({"src/A.sol": "new", "src/B.sol": "b"})
    (git_repo.path / "src/A.sol").write_text("uncommitted")
    before = snapshot(git_repo.path)
    with load_versions(git_repo.path, "v1", "main") as space:
        assert (space.old.commit, space.new.commit) == (first, second)
        assert (space.old.root / "src/A.sol").read_text() == "old"
        assert not (space.old.root / "src/B.sol").exists()
        assert (space.new.root / "src/A.sol").read_text() == "new"
        root = space.root
    assert not root.exists()
    assert snapshot(git_repo.path) == before


def test_attributes_cannot_hide_files(git_repo):
    git_repo.commit({"A.sol": "$Format:%H$", ".gitattributes": "*.sol export-ignore export-subst"})
    with load_versions(git_repo.path, "HEAD", "HEAD") as space:
        assert (space.new.root / "A.sol").read_text() == "$Format:%H$"


@pytest.mark.parametrize("ref", ["", "--help", "-n", "a\nb", "missing", "HEAD:A.sol", "main; id"])
def test_bad_refs_are_rejected(git_repo, ref):
    git_repo.commit({"A.sol": "x"})
    with pytest.raises(LoaderError):
        resolve_ref(git_repo.path, ref)


def test_links_that_leave_the_repo_are_dropped(git_repo, tmp_path):
    (tmp_path / "secret").write_text("secret")
    git_repo.commit({"src/A.sol": "a"})
    (git_repo.path / "ok.sol").symlink_to("src/A.sol")
    (git_repo.path / "abs.sol").symlink_to(tmp_path / "secret")
    (git_repo.path / "up.sol").symlink_to("../../../../etc/hosts")
    (git_repo.path / "chain.sol").symlink_to("up.sol")
    git_repo.commit({})
    with load_versions(git_repo.path, "HEAD", "HEAD") as space:
        assert (space.new.root / "ok.sol").read_text() == "a"
        for name in ("abs.sol", "up.sol"):
            assert not (space.new.root / name).is_symlink()
        assert not (space.new.root / "chain.sol").exists()
        assert sum("leaves the repository" in w for w in space.new.warnings) >= 2


@pytest.mark.parametrize("name", ["../x", "/x", "a/../../x", ".git/config", "a/.GIT/hooks/x"])
def test_unsafe_tree_paths_are_refused(name):
    with pytest.raises(LoaderError):
        loader._safe_parts(name)


def test_submodule_is_exported_at_its_recorded_commit(git_repo, tmp_path):
    library = GitRepo(tmp_path / "library")
    library.commit({"src/L.sol": "one"})
    git_repo.git("submodule", "add", "-q", str(library.path), "lib/l")
    git_repo.commit({"A.sol": "a"}, tag="v1")
    library.commit({"src/L.sol": "two"})
    git_repo.git("-C", "lib/l", "pull", "-q")
    git_repo.commit({}, tag="v2")
    with load_versions(git_repo.path, "v1", "v2") as space:
        assert (space.old.root / "lib/l/src/L.sol").read_text() == "one"
        assert (space.new.root / "lib/l/src/L.sol").read_text() == "two"
        assert space.new.warnings == ()


def test_missing_submodule_is_reported(git_repo, tmp_path):
    library = GitRepo(tmp_path / "library")
    library.commit({"L.sol": "one"})
    git_repo.git("submodule", "add", "-q", str(library.path), "lib/l")
    git_repo.commit({"A.sol": "a"})
    git_repo.git("submodule", "deinit", "-q", "-f", "lib/l")
    with load_versions(git_repo.path, "HEAD", "HEAD") as space:
        assert "submodule lib/l is not available" in space.old.warnings[0]


def test_dependency_directory_is_copied(git_repo, tmp_path):
    git_repo.commit({"A.sol": "a", ".gitignore": "node_modules"})
    package = git_repo.path / "node_modules/pkg"
    package.mkdir(parents=True)
    (package / "P.sol").write_text("p")
    (package / "leak").symlink_to(tmp_path)
    with load_versions(git_repo.path, "HEAD", "HEAD", ["node_modules"]) as space:
        copied = space.new.root / "node_modules/pkg"
        assert (copied / "P.sol").read_text() == "p"
        assert not (copied / "leak").is_symlink()
        assert any("same dependencies" in w for w in space.new.warnings)


def test_dependency_directory_must_exist_and_be_untracked(git_repo):
    git_repo.commit({"lib/A.sol": "a"})
    for name in ("absent", "lib"):
        with (
            pytest.raises(LoaderError),
            load_versions(git_repo.path, "HEAD", "HEAD", [name]),
        ):
            pass


def test_size_limit(git_repo, monkeypatch):
    git_repo.commit({"A.sol": "a" * 100})
    monkeypatch.setattr(loader._Export, "__init__", _small_export)
    with pytest.raises(LoaderError, match="larger"), load_versions(git_repo.path, "HEAD", "HEAD"):
        pass


def _small_export(self, destination):
    self.destination, self.warnings, self.links, self.remaining = destination, [], [], 10


def test_not_a_repository(tmp_path):
    with pytest.raises(LoaderError), load_versions(tmp_path, "a", "b"):
        pass
    with pytest.raises(LoaderError), load_versions(tmp_path / os.urandom(4).hex(), "a", "b"):
        pass
