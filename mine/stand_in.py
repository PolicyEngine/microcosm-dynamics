"""Five empty classes for a module that this copy lacks; nobody uses them."""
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
