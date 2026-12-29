# Modules

SlotWarden is built as separate modules. Each one lands in its own commit together with its tests,
and depends only on modules listed above it.

## 1. Skeleton, command line and configuration

- **Purpose:** package layout, `slotwarden` command, validated run options.
- **Depends on:** nothing.
- **Main files:** `pyproject.toml`, `src/slotwarden/cli.py`, `src/slotwarden/config.py`,
  `src/slotwarden/errors.py`
- **Status:** done
