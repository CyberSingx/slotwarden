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
