"""Errors that end a run with a readable message instead of a traceback."""


class SlotWardenError(Exception):
    """Base class for every expected failure."""


class ConfigError(SlotWardenError):
    """The command line or the configuration file is invalid."""


class LoaderError(SlotWardenError):
    """A version could not be exported from the audited repository."""


class SandboxError(SlotWardenError):
    """The sandbox is missing, or a tool ran out of time or memory."""


class BuildError(SlotWardenError):
    """The audited project does not compile, or its build output is unusable."""


class ModelError(SlotWardenError):
    """The language model could not be used, or its answer is unusable."""


class BudgetError(ModelError):
    """The next call to the language model could cost more than what is left of the budget."""
