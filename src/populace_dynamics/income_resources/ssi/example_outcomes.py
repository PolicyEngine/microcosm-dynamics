"""Give each worked example one outcome and count them all.

Invariants: every example ends in exactly one outcome; the outcomes sum
to the number of examples; a refusal counts as expected only when its
condition, input names and detail all match; an engine that failed never
counts as agreement or as an expected refusal; an accepted example that
no engine ran is reported apart from agreement and is never scored as
one; every example that an engine was asked about is counted as sent,
whatever its outcome; the share that agree goes with the line that counts
the rest. This module compares results with answers. It holds no SSI rule
and starts no engine.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
from types import MappingProxyType

import numpy as np

from .contract import ContractRefusal
from .records import Case, Refusal, SSIResult
from .runner import prepare
from .worked_examples import Example, ExampleSet, build_case

TOLERANCE = Fraction(1, 100)  # dollars a month


class Outcome(str, Enum):
    AGREES = "Agrees"
    DISAGREES = "Disagrees"
    REFUSED_AS_EXPECTED = "Refused as expected"
    REFUSED_UNEXPECTEDLY = "Refused unexpectedly"
    ACCEPTED_SHOULD_REFUSE = "Accepted, should refuse"
    ACCEPTED_NOT_RUN = "Accepted, not run"
    ENGINE_FAILED = "Engine failed"
    NO_INPUT = "No input"


PASSES = frozenset(
    {Outcome.AGREES, Outcome.REFUSED_AS_EXPECTED, Outcome.NO_INPUT}
)
# Reported, but neither a pass nor a failure.
UNSCORED = frozenset({Outcome.ACCEPTED_NOT_RUN})


@dataclass(frozen=True)
class Refused:
    """The runner refused; ``detail`` is its text without a prefix.

    ``engine_asked`` is true where it refused only after a calculation.
    """

    condition: str
    inputs: tuple[str, ...]
    detail: str
    engine_asked: bool = False


@dataclass(frozen=True)
class AcceptedNotRun:
    """``prepare`` accepted, and no engine was asked."""


@dataclass(frozen=True)
class EngineFailed:
    """An engine was asked and returned no usable result."""

    detail: str


@dataclass(frozen=True)
class MonthlyAmounts:
    """An engine's dollars a month, by person, as exact fractions.

    It keeps a read-only copy, so an amount can't change once checked.
    """

    amounts: Mapping[str, Fraction]

    def __post_init__(self) -> None:
        amounts = dict(self.amounts)
        if any(type(x) is not Fraction for x in amounts.values()):
            raise TypeError("Monthly amounts must be exact fractions")
        object.__setattr__(self, "amounts", MappingProxyType(amounts))


Observation = Refused | AcceptedNotRun | EngineFailed | MonthlyAmounts


@dataclass(frozen=True)
class ExampleOutcome:
    """One example's outcome, with any refuser and the text behind it.

    ``engine_asked`` comes from the observation, not from the outcome: an
    example that should be refused may still have reached an engine.
    ``refused_by`` is set only when the suite or the runner refused.
    ``reason`` is the missing fact, the refusal's or the failed engine's
    text, or the refusal an accepted example should have met.
    """

    example: Example
    outcome: Outcome
    engine_asked: bool
    refused_by: str | None = None
    reason: str | None = None


def observe_prepare(case: Case) -> Refused | AcceptedNotRun:
    """Ask the runner's own checks, which need no engine."""
    try:
        prepare(case)
    except ContractRefusal as error:
        return Refused(error.condition, error.inputs, error.detail)
    return AcceptedNotRun()


def _as_printed(amount: float) -> Fraction:
    """Read a float as the shortest decimal that names it.

    A float's binary value isn't the decimal it stands for: 11927.88 is
    held as a little less, which can move an amount across the tolerance.
    Where single precision holds the same value, the decimal is the one
    that names it there, so 11927.8798828125 is read as 11927.88 too.
    The runner returns plain floats. ``True`` would pass as 1, so nothing
    else will do, not even a subclass of ``float``.
    """
    if type(amount) is not float:
        raise TypeError(
            f"An engine's dollars must be a plain float, not {amount!r}"
        )
    single = np.float32(amount)
    return Fraction(str(single if float(single) == amount else amount))


def read_engine_result(
    result: SSIResult | Refusal,
) -> MonthlyAmounts | Refused | EngineFailed:
    """Read what the runner returned for a case ``prepare`` accepted.

    The runner reports a missing interpreter, a crash and a timeout as
    refusals. After acceptance, a refusal is therefore a failed engine,
    whatever its text says, unless the runner marks it as made after a
    good result. A result holds dollars a year.
    """
    if isinstance(result, Refusal):
        if result.after_result:
            prefix = f"{result.condition}: {', '.join(result.inputs)}: "
            return Refused(
                result.condition,
                result.inputs,
                result.detail.removeprefix(prefix),
                engine_asked=True,
            )
        return EngineFailed(result.detail)
    return MonthlyAmounts(
        {
            person: _as_printed(amount) / 12
            for person, amount in zip(
                result.person_ids, result.federal_ssi, strict=True
            )
        }
    )


def _agrees(example: Example, observed: MonthlyAmounts) -> bool:
    return all(
        answer.person in observed.amounts
        and abs(observed.amounts[answer.person] - answer.value) <= TOLERANCE
        for answer in example.answers
    )


def classify(example: Example, observed: Observation | None) -> ExampleOutcome:
    """Give one example its only outcome.

    ``None`` means the suite refused first, because no input holds a
    fact the law needs. Only such an example may go unobserved, and none
    of them may be observed.
    """
    if (observed is None) != (example.missing_fact is not None):
        raise ValueError(
            f"{example.example_id}: observe every example, except those "
            "with a missing fact"
        )
    if observed is not None and not isinstance(observed, Observation):
        raise TypeError(
            f"{example.example_id}: {type(observed).__name__} isn't an "
            "observation"
        )
    if observed is None:
        return ExampleOutcome(
            example, Outcome.NO_INPUT, False, "suite", example.missing_fact
        )
    if isinstance(observed, EngineFailed):
        return ExampleOutcome(
            example, Outcome.ENGINE_FAILED, True, reason=observed.detail
        )
    expected = example.refusal
    if isinstance(observed, Refused):
        matches = expected is not None and (
            observed.condition,
            observed.inputs,
            observed.detail,
        ) == (expected.condition, expected.inputs, expected.detail)
        return ExampleOutcome(
            example,
            (
                Outcome.REFUSED_AS_EXPECTED
                if matches
                else Outcome.REFUSED_UNEXPECTEDLY
            ),
            observed.engine_asked,
            "runner",
            observed.detail,
        )
    asked = isinstance(observed, MonthlyAmounts)
    if expected is not None:
        return ExampleOutcome(
            example,
            Outcome.ACCEPTED_SHOULD_REFUSE,
            asked,
            reason=expected.detail,
        )
    if not asked:
        return ExampleOutcome(example, Outcome.ACCEPTED_NOT_RUN, asked)
    return ExampleOutcome(
        example,
        (Outcome.AGREES if _agrees(example, observed) else Outcome.DISAGREES),
        asked,
    )


@dataclass(frozen=True)
class Tally:
    """Counts over every example, with refusals and failures kept in."""

    outcomes: tuple[ExampleOutcome, ...]

    @property
    def denominator(self) -> int:
        return len(self.outcomes)

    @property
    def counts(self) -> Counter[Outcome]:
        return Counter(item.outcome for item in self.outcomes)

    @property
    def by_configuration(self) -> dict[str, Counter[Outcome]]:
        table: dict[str, Counter[Outcome]] = {}
        for item in self.outcomes:
            table.setdefault(item.example.configuration, Counter())[
                item.outcome
            ] += 1
        return table

    @property
    def sent_to_engine(self) -> int:
        """Examples an engine was asked about, failures included."""
        return sum(item.engine_asked for item in self.outcomes)

    def sent_line(self) -> str:
        """What became of every example that was sent to an engine.

        Show a share of agreement only with this line. The four counts add
        up to the number sent. A number where a refusal was due counts as
        disagreement.
        """
        became = Counter()
        for item in self.outcomes:
            if not item.engine_asked:
                continue
            if item.outcome is Outcome.AGREES:
                became["agree"] += 1
            elif item.outcome is Outcome.ENGINE_FAILED:
                became["failed"] += 1
            elif item.refused_by is not None:
                became["refused"] += 1
            else:
                became["disagree"] += 1
        return (
            f"{became['agree']} agree, {became['disagree']} disagree, "
            f"{became['refused']} refused after a calculation, "
            f"{became['failed']} failed, of {self.sent_to_engine} sent"
        )

    @property
    def agreement_over_all(self) -> Fraction | None:
        """Never show this without ``sent_line``."""
        return _share(self.counts[Outcome.AGREES], self.denominator)

    @property
    def agreement_over_sent(self) -> Fraction | None:
        """None, not zero or one, when no example reached an engine.

        Never show it without ``sent_line``.
        """
        return _share(self.counts[Outcome.AGREES], self.sent_to_engine)

    def keys(self, outcome: Outcome) -> tuple[str, ...]:
        return tuple(
            item.example.key
            for item in self.outcomes
            if item.outcome is outcome
        )


def _share(part: int, whole: int) -> Fraction | None:
    return Fraction(part, whole) if whole else None


def tally(
    examples: Iterable[Example],
    observations: Mapping[str, Observation],
) -> Tally:
    """Count every example once; refuse a missing or stray observation."""
    examples = tuple(examples)
    ids = [example.example_id for example in examples]
    if len(ids) != len(set(ids)):
        raise ValueError("An example may be counted only once")
    stray = observations.keys() - set(ids)
    if stray:
        raise ValueError(f"Observations without an example: {sorted(stray)}")
    return Tally(
        tuple(
            classify(example, observations.get(example.example_id))
            for example in examples
        )
    )


def tally_prepare(example_set: ExampleSet) -> Tally:
    """Count what the runner's checks accept and refuse, with no engine."""
    return tally(
        example_set.examples,
        {
            example.example_id: observe_prepare(
                build_case(example, example_set.runner_defaults)
            )
            for example in example_set.examples
            if example.missing_fact is None
        },
    )
