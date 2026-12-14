"""Common vocabulary shared by engineering problems. Values are in the units in their names."""

import math
from dataclasses import dataclass
from typing import ClassVar

from pydantic import Field

from .enclosure import Enclosure
from .instrument import Instrument
from .revisions import Custom
from .study import digest
from .validation import Strict


@dataclass(frozen=True)
class Check:
    name: str
    actual: float
    limit: float
    minimum: bool = False

    def evidence(self):
        if not math.isfinite(self.actual) or not math.isfinite(self.limit):
            raise ArithmeticError("nonfinite engineering evidence")
        return {
            "metric": self.name,
            "actual": self.actual,
            "operator": ">=" if self.minimum else "<=",
            "limit": self.limit,
            "passed": self.actual >= self.limit if self.minimum else self.actual <= self.limit,
        }


@dataclass(frozen=True)
class Candidate:
    parameters: dict
    checks: list[Check]
    score: tuple[float, ...]

    @property
    def id(self):
        return digest(self.parameters)[:24]


class Requirement(Strict):
    """Trusted extensions implement these three methods. Clients supply data only."""

    max_mass_g: float = Field(gt=0, le=100000)
    objectives: ClassVar[tuple[str, ...]]
    compare_by: ClassVar[tuple[str, ...]] = ()
    architecture_key: ClassVar[str | None] = None
    requires_spice: ClassVar[bool] = False
    limitations: ClassVar[tuple[str, ...]]

    def candidates(self):
        raise NotImplementedError

    def source(self, trial: Candidate) -> Custom | Enclosure | Instrument:
        raise NotImplementedError

    def verify(self, root, trial: Candidate, built: dict) -> list[Check]:
        raise NotImplementedError
