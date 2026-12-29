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
