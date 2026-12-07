"""A shared per-run budget for deep reasoning and its nested model calls."""
from contextvars import ContextVar
from dataclasses import dataclass


class ModelBudgetExceeded(RuntimeError):
    pass


@dataclass
class ModelBudget:
    requests_left: int
    decisions_left: int

    def request(self):
        if self.requests_left <= 0:
            raise ModelBudgetExceeded
        self.requests_left -= 1

    def decision(self):
        if self.decisions_left <= 0 or self.requests_left <= 0:
            raise ModelBudgetExceeded
        self.decisions_left -= 1


active_budget: ContextVar[ModelBudget | None] = ContextVar("active_model_budget", default=None)
