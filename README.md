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

## Checking a finding

A report starts with a list of what somebody has to fix or check, the most severe first. Every finding
says how to check it and what would show that it is wrong. For the deterministic checks these are fixed
texts. If a check was skipped or failed, the report says what to look at by hand instead.

A finding of the AI review also has:

- who the attacker is and which rights they need, or who is harmed if nobody attacks
- the preconditions, each marked as shown in the code or as an assumption
- the path, step by step, with caller, function, change of state, file and line
- who loses what, and whether the notes of the developers describe the behaviour

A program looks up every file, line and function of the guide. What it cannot find is marked in the
report. It cannot tell whether a step is true, and neither can the model: **a convincing path can still
be wrong**, so follow it in the code or write a test. Do not dismiss a finding only because its "wrong if"
applies.

## AI review

```bash
.venv/bin/pip install '.[ai]'
cp .env.example .env     # then put your key into .env
slotwarden audit ... --ai --ai-notes upgrade-notes.md --ai-budget 1.50
```

**`--ai` sends source code of the audited project to the provider, and it costs money.** Check that
you may share the code, and read the provider's terms for data. Without `--ai` no model is used, no
key is needed, and nothing leaves your machine.

An agent gets the changes between the two versions, reads more code with tools that can only read
the two exported versions, and submits its findings. What it says is limited in several ways:

- Every finding must cite a real file, line and text. A program checks this and sends wrong ones
  back.
- A finding always "needs confirmation". It can ask for a human, but it can never block an upgrade,
  and it cannot remove or change the result of another check.
- Every finding comes with a guide for the person who checks it, see below. What the model leaves out
  is named, and the finding stays.
- If the review fails or reaches a limit, all other results are still reported, the AI review is
  marked as failed, and the verdict is at best "needs human confirmation".
- Comments in the audited code are treated as untrusted. Text that tries to steer a reviewer is also
  searched for without the model, and reported.

**How well it detects problems in real projects has not been measured**, so do not rely on it. On 20
small upgrades written for this project, and with an older prompt, `deepseek-v4-pro` found 41 of 42 planted problems and
`deepseek-flash` 42 of 42, both without a false alarm of medium severity or more. These cases are
easy. On 15 harder ones both found 35 of 36, but raised false alarms on 3 and 4 of 15 reviews of
clean upgrades. See [the comparison](docs/evaluation/2026-12-31-deepseek-v4-pro-vs-flash.md). An
empty AI review does not mean that permissions and business logic are fine.

These numbers belong to version 1 of the `auditor` prompt, which is kept as `auditor.v1.md`. With version
2, which also asks for the guides, `deepseek-flash` found 28 of 28 and 22 of 24, with false alarms on 2 of
10 reviews of the harder clean upgrades. Two of its guides would lead a reviewer to dismiss a real problem.
See [the report](docs/evaluation/2027-01-01-flash-prompt-v2.md).

| Provider | `--ai-provider` | Key | Default model |
| --- | --- | --- | --- |
| DeepSeek (default) | `deepseek` | `DEEPSEEK_API_KEY` | `deepseek-flash`; also `deepseek-v4-pro` |
| Anthropic | `anthropic` | `ANTHROPIC_API_KEY` | `claude-opus-5-6`; also `claude-sonnet-5-6` |
| OpenAI | `openai` | `OPENAI_API_KEY` | none; set `model` and `prices` |

For an important upgrade, run a second review with `--ai-model deepseek-v4-pro` and compare the two.

The key is read from the environment or from `.env` in the current folder, but never from a `.env`
inside the audited repository. It does not appear in reports or messages, and the analysis tools do
not get it.

Before each call SlotWarden works out the most that the call can cost. If that does not fit into
what is left of the budget (2 USD per audit by default), it stops. The prices are list prices from
2026-12-30, at DeepSeek's peak rate. Set your own if they have changed:

```toml
# slotwarden audit --config audit.toml --ai
repo = "../my-project"
old_ref = "v1.0.0"
new_ref = "main"
contract = "src/Vault.sol:Vault"
proxy_kind = "uups"

[ai]                          # --ai is still needed to turn the review on
provider = "deepseek"
model = "deepseek-flash"
effort = "high"               # low, high or max for DeepSeek
budget_usd = 2.0
max_steps = 30
context_tokens = 40000        # code in the first message

[ai.prices]                   # USD per million tokens
input = 0.30
cached_input = 0.006
output = 1.20
```

### Measure it

`evals/` holds three sets of upgrades. `basic` has 20 small ones: 14 with a planted problem and 6 clean
ones. `hard` has 15 larger ones: 10 with 12 planted problems, which only show when several places or
the state of an existing proxy are considered, and 5 clean ones that look suspicious. Foundry tests in
`evals/proofs` show that each problem of the hard set is real. `heldout` has 16: eight new features of
other kinds of contract, each once right and once wrong. They were written after the prompts
were final. The author of the prompts knew the two older sets.

```bash
python evals/run.py --check            # compile the cases, no model
python evals/run.py --max-usd 30 --output result.json
python evals/run.py --set hard --max-usd 30 --output hard.json
python evals/run.py --set heldout --max-usd 30 --output heldout.json
```

All but the first make real, paid calls: every case three times, with at most 0.50 USD per review
and never more than `--max-usd`. They print the detection rate, the false positive rate and the cost.

[`evals/data`](evals/data/summary.md) has one line for every review that was ever measured for a report.
Where a report says that findings were read, an AI assistant did it, not an independent human auditor.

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
- The AI review reads code that the contract uses. Other contracts that call it, or that it calls
  through an interface, are only looked at if the model decides to open them.
- OpenZeppelin's `unsafe-allow` comments in the audited code silence upgrades-core, but not
  SlotWarden's own checks.
- For an incompatible namespace, upgrades-core wants to download a compiler. That is not possible in
  the sandbox, so its result then only asks for confirmation. SlotWarden's own check is not
  affected.

## Develop

```bash
pip install -e '.[dev]'
(cd tests/fixtures/deps && npm ci --ignore-scripts)
slotwarden prepare
pytest -n 4
```

Tests that need Docker or a local solc are skipped with a reason if it is missing.
[docs/modules.md](docs/modules.md) describes how the code is divided.

## References

The evaluation uses an idea from this paper.

- Rajan, [Recall Without Discrimination: Multi-Agent LLM Vulnerability Detectors on Paired
  Code](https://arxiv.org/abs/2602.17875), 2026: test with pairs of vulnerable and fixed code. The
  held-out cases are such pairs, written for this project.

Papers whose ideas were tried and not kept are named in [the history](docs/evaluation-history.md).

## Licence

MIT. Slither (AGPL-3.0) and OpenZeppelin upgrades-core (MIT) are not part of this package. They are
downloaded into the analysis image and run as separate programs.
