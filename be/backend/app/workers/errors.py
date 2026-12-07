"""Errors shared by every worker transport. Messages are safe to log (no credentials)."""


class WorkerError(RuntimeError):
    """A remote worker refused, failed or could not be reached."""


class WorkerTimeout(WorkerError):
    """The worker did not finish inside the dispatch deadline."""


class WorkerConfigError(WorkerError):
    """The node is missing a required setting (repo, token, host, ...)."""
