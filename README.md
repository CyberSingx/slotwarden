# SlotWarden

SlotWarden checks an upgrade of a Solidity contract behind a proxy before you deploy it. It takes
two versions of a Foundry project, compiles both, and reports what the upgrade does to existing
storage, whether the new code is initialised correctly, and whether the upgrade mechanism still
works and is still protected.

These checks are deterministic. An optional AI review can also look for problems with permissions
and business logic. It is off unless you ask for it.

## What it checks

| Area | Examples |
| --- | --- |
| Storage layout | inserted, deleted, reordered, retyped and renamed variables; inheritance order; structs, enums, mappings and arrays; storage gaps; ERC-7201 namespaces |
| Proxy storage | variables of a custom proxy that share a slot with the implementation |
| Initializers | initial values and constructors that a proxy never sees, parents that are never set up, reused `reinitializer` versions, unlocked implementations |
| Upgrade pattern | missing or unprotected UUPS upgrade function, `selfdestruct`, unsafe `delegatecall` |
| Second opinions | OpenZeppelin upgrades-core and Slither's upgradeability checks |
| AI review (optional) | lost or weaker access checks, roles with more power, changed accounting, fees and units |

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

`prepare` builds the analysis image. Only this command and the AI review use the network. The image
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

## AI review

```bash
.venv/bin/pip install '.[ai]'
export DEEPSEEK_API_KEY=your-key-here
slotwarden audit ... --ai --ai-budget 1.50
```

**`--ai` sends source code of the audited project to the provider, and it costs money.** Check that
you may share the code. Without `--ai` no model is used, no key is needed, and nothing leaves your
machine.

One agent reads the changes between the two versions with tools that can only read, and reports what
it finds. Every finding must cite a real line of code, which a program checks, and is always marked
"needs confirmation". It can ask for a human, but it cannot block an upgrade or change the result of
another check. **How well it detects problems in real projects has not been measured**, so an empty
review does not mean that permissions and business logic are fine.

- The key is read from the environment or from `.env` in the current folder, never from the audited
  repository.
- `--ai-budget` limits the cost of one audit, 2 USD by default. A call that could exceed it is not made.
- `--ai-notes FILE` passes on what the developers say about the upgrade.
- `--ai-provider` also takes `anthropic` (`ANTHROPIC_API_KEY`) and `openai` (`OPENAI_API_KEY`; set a
  model and its prices in the file for `--config`). Only DeepSeek has been tried.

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
- Without `--ai`, business logic, economic risk and general access control are not checked. Only the
  permission to upgrade is.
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
