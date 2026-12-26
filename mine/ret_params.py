"""Five names that the input checks ask for; no test here uses one."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ParameterValue:
    pass


@dataclass(frozen=True)
class ProjectionInputs:
    pass


@dataclass(frozen=True)
class RETParameters:
    pass


@dataclass(frozen=True)
class RETYear:
    pass


@dataclass(frozen=True)
class SourcePin:
    pass
