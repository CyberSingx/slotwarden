# Modules

SlotWarden is built as separate modules. Each one lands in its own commit together with its tests,
and depends only on modules listed above it.

## 1. Skeleton, command line and configuration

- **Purpose:** package layout, `slotwarden` command, validated run options.
- **Depends on:** nothing.
- **Main files:** `pyproject.toml`, `src/slotwarden/cli.py`, `src/slotwarden/config.py`,
  `src/slotwarden/errors.py`
- **Status:** done

## 2. Findings and report model

- **Purpose:** typed findings with severity, location, impact, evidence level and recommendation;
  the verdict is derived from them and from the checks that ran.
- **Depends on:** 1.
- **Main files:** `src/slotwarden/models.py`
- **Status:** done

## 3. Version loader

- **Purpose:** export two git refs of one local repository, including submodules, into temporary
  directories. The audited repository is only read.
- **Depends on:** 1.
- **Main files:** `src/slotwarden/loader.py`
- **Status:** done

## 4. Sandbox and Foundry build

- **Purpose:** run external tools in a container without network access and with limited time,
  memory and processes; compile the project offline and read its build-info. The project's
  `foundry.toml` is replaced in the temporary copy by one that keeps only harmless settings.
- **Depends on:** 1, 3.
- **Main files:** `src/slotwarden/sandbox/`, `src/slotwarden/foundry.py`
- **Status:** done

## 5. Storage layout comparison

- **Purpose:** match the variables of both versions and report every one that is displaced,
  replaced, retyped or renamed, including inside structs, enums, mappings, arrays, storage gaps
  and ERC-7201 namespaces. Also finds variables of a custom proxy that collide with the
  implementation.
- **Depends on:** 2, 4.
- **Main files:** `src/slotwarden/soltree.py`, `src/slotwarden/storage/`
- **Status:** done

## 6. OpenZeppelin upgrades-core adapter

- **Purpose:** second opinion on storage compatibility and unsafe code. The old version is always
  passed as the reference, because the tool skips the storage comparison without one.
- **Depends on:** 2, 3, 4.
- **Main files:** `src/slotwarden/adapters/openzeppelin.py`,
  `src/slotwarden/adapters/openzeppelin_validate.js`, `src/slotwarden/adapters/common.py`
- **Status:** done

## 7. Slither adapter

- **Purpose:** run `slither-check-upgradeability` and map its results. Slither is AGPL-3.0, so it is
  only started as a separate program and never imported.
- **Depends on:** 2, 3, 4, 6 (shared adapter code).
- **Main files:** `src/slotwarden/adapters/slither.py`
- **Status:** done

## 8. Initializer and upgrade-pattern checks

- **Purpose:** find constructors and initial values that a proxy never sees, missing or unreachable
  initializers, reused reinitializer versions, unlocked implementations, `selfdestruct`, unsafe
  `delegatecall`, and lost or unprotected UUPS upgrade functions.
- **Depends on:** 2, 5 (AST index).
- **Main files:** `src/slotwarden/checks/`
- **Status:** done

## 9. Audit flow and reports

- **Purpose:** the `slotwarden audit` command: run every check, mark issues that the old version
  already had, and write a Markdown or JSON report. The exit code follows the verdict.
- **Depends on:** 1 to 8.
- **Main files:** `src/slotwarden/audit.py`, `src/slotwarden/report.py`, `src/slotwarden/cli.py`
- **Status:** done

## 10. Test contracts, documentation and CI

- **Purpose:** complete upgrades built on OpenZeppelin 5.6.1, each with one planted issue or none,
  audited from the command line; README, licence and CI.
- **Depends on:** 1 to 9.
- **Main files:** `tests/fixtures/`, `tests/test_end_to_end.py`, `README.md`,
  `.github/workflows/ci.yml`, `LICENSE`
- **Status:** done

## 11. Model access

- **Purpose:** call DeepSeek, Anthropic or OpenAI through one interface, with retries, a time limit
  and a spending limit that is checked before each call. DeepSeek and OpenAI share one wire format.
  The key is read here and goes nowhere else.
- **Depends on:** 1.
- **Main files:** `src/slotwarden/ai/model.py`, `client.py`, `wire.py`, `pricing.py`, `keys.py`
- **Status:** done, tried with DeepSeek only

## 12. Prompt management

- **Purpose:** one Markdown file per prompt with a version. A test fails if a text changes without a
  new version. Reports contain version and hash.
- **Depends on:** nothing.
- **Main files:** `src/slotwarden/ai/prompts/`
- **Status:** done

## 13. Upgrade facts and context selection

- **Purpose:** find changed definitions and external functions whose caller checks changed, and
  choose the code for the first message within a token budget: changes first, then callers, callees
  and state. What does not fit is named.
- **Depends on:** 5, 8.
- **Main files:** `src/slotwarden/facts.py`, `src/slotwarden/ai/context.py`
- **Status:** done

## 14. Agent tools

- **Purpose:** let the model list, read and search source files and ask for definitions, external
  functions and storage. Read-only, limited to the two exported versions and to source and text
  files.
- **Depends on:** 11, 13.
- **Main files:** `src/slotwarden/ai/files.py`, `src/slotwarden/ai/tools.py`
- **Status:** done

## 15. Review agent

- **Purpose:** one LangGraph agent for permissions and business logic. Checks every citation, never
  accepts a finding as proven, stops at a step limit, and treats all audited text as untrusted.
  LangSmith tracing is switched off, because it would send the code to a third party.
- **Depends on:** 2, 11 to 14.
- **Main files:** `src/slotwarden/ai/agent.py`, `review.py`, `task.py`
- **Status:** done, detection quality in real projects not measured

## 16. AI review in the command line and the report

- **Purpose:** `--ai` and its options, the notice that code is sent away, and the report section
  with model, prompts, tokens and cost. A failed review never hides the other results.
- **Depends on:** 9, 15.
- **Main files:** `src/slotwarden/ai/run.py`, `src/slotwarden/cli.py`, `src/slotwarden/report.py`
- **Status:** done

## 17. Evaluation

- **Purpose:** audit known upgrades several times and compare the findings with expected answers
  that the model cannot read. Needs an explicit spending limit.
- **Depends on:** 16.
- **Main files:** `evals/`
- **Status:** done

## 18. Harder evaluation cases

- **Purpose:** larger upgrades of a lending market, an order exchange and a share pool, in which a
  problem only shows by combining several places, next to clean upgrades that look suspicious.
  Foundry tests prove every planted problem: they pass in the old version and fail in the new one.
- **Depends on:** 17.
- **Main files:** `evals/hard/`, `evals/proofs/`, `tests/test_hard_cases.py`
- **Status:** done, run with two DeepSeek models

## 19. Model comparison

- **Purpose:** compare models on the same cases. The tables of a report are written from saved
  results, and a test fails if they do not match.
- **Depends on:** 17, 18.
- **Main files:** `evals/report.py`, `evals/results/`, `docs/evaluation/`
- **Status:** done for both sets with two DeepSeek models

## 20. Guides for checking a finding

- **Purpose:** tell a person how to check each finding: preconditions, attack or failure path, result,
  what to do and what would refute it. The places and functions that a model names are looked up in the
  code, and wrong ones are marked. Fixed texts for the deterministic checks and for checks that did not
  run, and a list of open points at the top of the report. Uses version 2 of the `auditor` prompt.
- **Depends on:** 9, 12, 15, 16.
- **Main files:** `src/slotwarden/guide.py`, `src/slotwarden/ai/review.py`, `src/slotwarden/models.py`,
  `src/slotwarden/report.py`
- **Status:** done, measured with one DeepSeek model

## 21 to 24. Split flow (removed)

- **What it was:** a search that lists suspicions (21), a separate check of each (22), both behind one option (23), and a list
  of risky changes made by a program (24).
- **Status:** removed. 26 showed more false alarms at three times the cost. The numbers 21 to 24 are not used again, because the
  data record refers to module numbers.

## 25. Held-out evaluation cases

- **Purpose:** eight new features of a payment stream, a treasury, an auction and a claim list, each once
  right and once wrong, with the same notes. Pairs show whether a review can tell the two apart
  ([Rajan](https://arxiv.org/abs/2602.17875)). Written after the prompts of the split flow were final; every
  planted problem is proven by a Foundry test that the right version passes.
- **Depends on:** 17, 18.
- **Main files:** `evals/heldout/`, `evals/heldout-proofs/`, `tests/test_heldout_cases.py`
- **Status:** done, results in 26

## 26. Measurement of the split flow

- **Purpose:** the single flow against the split flow, with and without the list of changes, on the held-out
  cases, with every finding and dismissal read by an AI assistant. Also a record of all measured reviews and of what was tried
  before, including what did not help.
- **Depends on:** 19, 25.
- **Main files:** `docs/evaluation/2027-01-01-split-flow.md`, `docs/evaluation-history.md`, `evals/record.py`,
  `evals/data/`, `evals/results/`
- **Status:** done; the split flow raised more false alarms and was removed
