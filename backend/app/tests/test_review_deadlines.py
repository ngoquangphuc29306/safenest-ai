"""Fake monotonic clocks only; no wall-clock sleeping or service access."""

import pytest

from app.workers.review_deadlines import ReviewDeadline


def budget(clock):
    return ReviewDeadline.start(
        180, finalization_reserve=10, cleanup_reserve=15, safety_margin=5, clock=lambda: clock[0]
    )


def test_one_deadline_reserves_finalization_cleanup_and_safety():
    clock = [100.0]
    deadline = budget(clock)
    assert deadline.remaining() == 150
    assert deadline.remaining("finalization") == 160
    assert deadline.remaining("cleanup") == 175
    clock[0] = 250
    with pytest.raises(TimeoutError):
        deadline.remaining()
    assert deadline.remaining("finalization") == 10
    clock[0] = 275
    with pytest.raises(TimeoutError):
        deadline.remaining("cleanup")


def test_budget_consumed_before_claim_response_and_regeneration_is_not_reset():
    clock = [0.0]
    deadline = budget(clock)
    clock[0] += 20  # claim, activation and registry
    assert deadline.remaining(cap=60) == 60
    clock[0] += 60  # first child, including metadata/provider attempts
    clock[0] += 15  # parent validation
    assert deadline.remaining(cap=60) == 55
    clock[0] += 55
    with pytest.raises(TimeoutError):
        deadline.remaining(cap=60)
    assert deadline.remaining("finalization") == 10


@pytest.mark.parametrize(
    "values",
    [
        (0, 0, 0, 0),
        (180, 100, 80, 0),
        (-1, 0, 0, 0),
        (180, -1, 0, 0),
        (float("inf"), 0, 0, 0),
        (180, 0, float("nan"), 0),
        (True, 0, 0, 0),
    ],
)
def test_invalid_or_impossible_budget_is_rejected(values):
    with pytest.raises(ValueError):
        ReviewDeadline.start(
            values[0],
            finalization_reserve=values[1],
            cleanup_reserve=values[2],
            safety_margin=values[3],
        )


@pytest.mark.parametrize("cap", [0, -1, True, float("nan"), float("inf")])
def test_invalid_operation_cap_is_rejected(cap):
    with pytest.raises(ValueError):
        budget([0]).remaining(cap=cap)


def test_lease_180_cannot_cover_assumed_worst_case_without_admission():
    # Assumptions, NOT performance measurements or new production defaults.
    work = dict(
        claim_activation=20,
        source=25,
        registry=10,
        candidates=120,
        parent_validation=25,
        citation_ack=10,
    )
    reserves = dict(finalization=10, cleanup=15, safety=5)
    assert sum(work.values()) + sum(reserves.values()) == 240
    assert 240 > 180  # full-cap guarantee remains BLOCKED; never change lease to hide this.
