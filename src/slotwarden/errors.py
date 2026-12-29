"""Errors that end a run with a readable message instead of a traceback."""


class SlotWardenError(Exception):
    """Base class for every expected failure."""


class ConfigError(SlotWardenError):
    """The command line or the configuration file is invalid."""


class LoaderError(SlotWardenError):
    """A version could not be exported from the audited repository."""
