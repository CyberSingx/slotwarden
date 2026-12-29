"""Errors that end a run with a readable message instead of a traceback."""


class SlotWardenError(Exception):
    """Base class for every expected failure."""


class ConfigError(SlotWardenError):
    """The command line or the configuration file is invalid."""
