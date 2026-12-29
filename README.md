# SlotWarden

SlotWarden checks an upgrade of a Solidity contract behind a proxy before you deploy it. It takes
two versions of a Foundry project, compiles both, and reports what the upgrade does to existing
storage, whether the new code is initialised correctly, and whether the upgrade mechanism still
works and is still protected.

All checks are deterministic. No AI model is involved in this version.

## What it checks

| Area | Examples |
| --- | --- |
| Storage layout | inserted, deleted, reordered, retyped and renamed variables; inheritance order; structs, enums, mappings and arrays; storage gaps; ERC-7201 namespaces |
| Proxy storage | variables of a custom proxy that share a slot with the implementation |
| Initializers | initial values and constructors that a proxy never sees, parents that are never set up, reused `reinitializer` versions, unlocked implementations |
| Upgrade pattern | missing or unprotected UUPS upgrade function, `selfdestruct`, unsafe `delegatecall` |
| Second opinions | OpenZeppelin upgrades-core and Slither's upgradeability checks |

Transparent and UUPS proxies are supported. Beacon proxies and diamonds are not.

## Install

You need Python 3.11 or newer, git and a running Docker.

```bash
git clone https://github.com/CyberSingx/slotwarden.git
cd slotwarden
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/slotwarden prepare
```

`prepare` builds the analysis image. It is the only command that uses the network. The image
contains solc 0.8.20 to 0.8.35; add others with `--solc`, for example `prepare --solc 0.8.19`.

## Use

```bash
slotwarden audit \
  --repo ../my-project \
  --old v1.0.0 \
  --new main \
  --contract src/Vault.sol:Vault \
  --proxy-kind uups
```

- `--old` should be the commit that is deployed. SlotWarden does not read the chain.
- `--new-contract` names the contract in the new version if its name or file changed.
- `--proxy-contract` names your own proxy contract, if you do not use a standard one.
- `--deps-dir node_modules` copies dependencies that are not in git. Submodules are found
  automatically, if they are checked out.
- `--format json` and `--output FILE` write a report for other programs.
- `--config FILE` reads the same options from a TOML file.

### Result

| Verdict | Exit code |
| --- | --- |
| no blocking issue found | 0 |
| needs human confirmation | 10 |
| block upgrade | 20 |

Exit code 1 means that the audit could not be completed, and 2 that the options are wrong.

Each finding has a severity and, separately, an evidence level: *proven* follows from compiler
output, *supported* matches a known unsafe pattern, and *needs confirmation* depends on something
the code does not say. A finding blocks when it is high or critical and at least supported. A check
that failed or was skipped always leads to "needs human confirmation".

"No blocking issue found" is not a statement that the upgrade is safe.

## How it treats your code

The audited repository is only read, through git objects; nothing is checked out or changed. Its
`foundry.toml` is reduced to harmless settings, FFI is always off, and all tools run in a container
without network access and with limits on time, memory and processes.

`--unsafe-local` runs the tools directly on your machine instead. They then have your user's file
and network access, and the memory limit is not enforced. Use it only for code you trust.

## Limits

- It compares source code. It cannot know whether the old ref is what is really deployed, or which
  values are in storage.
- Storage accessed through hand-written assembly is only understood for ERC-7201 accessors with a
  literal location constant.
- Business logic, economic risk and general access control are not checked. Only the permission to
  upgrade is.
- OpenZeppelin's `unsafe-allow` comments in the audited code silence upgrades-core, but not
  SlotWarden's own checks.
- For an incompatible namespace, upgrades-core wants to download a compiler. That is not possible in
  the sandbox, so its result then only asks for confirmation. SlotWarden's own check is not affected.

## Develop

```bash
pip install -e '.[dev]'
(cd tests/fixtures/deps && npm ci --ignore-scripts)
slotwarden prepare
pytest -n 4
```

Tests that need Docker or a local solc are skipped with a reason if it is missing.
[docs/modules.md](docs/modules.md) describes how the code is divided.

## Licence

MIT. Slither (AGPL-3.0) and OpenZeppelin upgrades-core (MIT) are not part of this package. They are
downloaded into the analysis image and run as separate programs.
