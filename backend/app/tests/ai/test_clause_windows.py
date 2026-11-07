"""Task 10E: the pure windowing functions - units, proposal, split, queue - and their guarantees.

Nothing here talks to a model. The property test drives the real ``WindowQueue`` with an
arbitrary "does this window fit" predicate, so termination, coverage and the call-count bound
are checked on the code the service uses.
"""

import random

import pytest

from app.services.contract_risk_presentation import (
    WindowQueue,
    _unit_starts,
    clause_units,
    has_selectable_text,
    propose_windows,
    split_window,
    title_end,
)

# Forms taken from the repo's own clause tests (the private OCR corpus is not available here).
TITLE_LINE = "Điều 1. Tiền đặt cọc\nBên thuê đặt cọc 2.000.000 đồng. Tiền cọc được hoàn khi trả phòng."
TWO_PAGES = "Điều 1. Bên thuê phải bồi thường\nthiệt hại thực tế, trừ trường hợp bất khả kháng."
TITLE_ONLY = ["Điều 3. Tiền nước", "Điều 6. Sửa chữa.", "Điều 2: Sửa chữa"]
ONE_SENTENCE = "Điều 4. Bên thuê phải trả tiền thuê đúng hạn."


# ---- units -----------------------------------------------------------------------------------

def test_units_are_contiguous_and_cover_exactly_the_body():
    for text in (TITLE_LINE, TWO_PAGES, "Bên thuê giữ gìn phòng. Bên cho thuê sửa chữa."):
        units = clause_units(text)
        assert text[title_end(text):units[0][0]].strip() == "" and units[-1][1] == len(text)
        assert not text[units[0][0]].isspace()
        assert all(left < right for left, right in units)
        assert all(units[i][1] == units[i + 1][0] for i in range(len(units) - 1))


def test_units_start_only_at_conservative_sentence_starts():
    units = clause_units(TITLE_LINE)
    starts = set(_unit_starts(TITLE_LINE))
    assert all(left in starts or left == title_end(TITLE_LINE) for left, _ in units[1:])
    assert len(units) == 2                                  # "2.000.000" is not a sentence end
    assert "2.000.000 đồng." in TITLE_LINE[units[0][0]:units[0][1]]


def test_the_heading_is_never_a_unit():
    (unit,) = clause_units(TWO_PAGES)
    assert TWO_PAGES[unit[0]:unit[1]].strip() == "thiệt hại thực tế, trừ trường hợp bất khả kháng."
    assert "Bên thuê phải bồi thường" not in TWO_PAGES[unit[0]:unit[1]]


def test_title_only_clauses_have_one_unit_that_is_the_whole_text():
    # Documented behaviour (not changed in 10E): with no body after it, the line is not separable
    # as a title, so the whole text is selectable. Task 11 measures what that means in practice.
    for text in TITLE_ONLY:
        assert title_end(text) == 0 and has_selectable_text(text)
        assert clause_units(text) == [(0, len(text))]


def test_a_short_obligation_sentence_is_not_excluded_when_it_is_the_whole_article():
    assert title_end(ONE_SENTENCE) == 0
    assert clause_units(ONE_SENTENCE) == [(0, len(ONE_SENTENCE))]


def test_an_obligation_on_the_title_line_is_read_as_a_title_and_stays_context():
    # Known limitation of the title heuristic, left as it is: the line becomes read-only context
    # (the model still sees it as read_only_heading) but it cannot be quoted as evidence.
    assert TWO_PAGES[:title_end(TWO_PAGES)] == "Điều 1. Bên thuê phải bồi thường"


def test_no_body_means_no_units():
    assert clause_units("") == [] and clause_units("   \n ") == []


# ---- proposal ---------------------------------------------------------------------------------

def test_everything_that_fits_is_one_window():
    assert propose_windows([3, 3, 3], capacity=100) == [(0, 3)]
    assert propose_windows([5], capacity=1) == [(0, 1)]       # one oversized unit is still a window


def test_consecutive_windows_overlap_one_unit_when_they_hold_at_least_two():
    assert propose_windows([5, 5, 5, 5], capacity=10) == [(0, 2), (1, 3), (2, 4)]
    assert propose_windows([5, 5, 5, 5, 5], capacity=15) == [(0, 3), (2, 5)]


def test_single_unit_windows_do_not_overlap():
    assert propose_windows([9, 9, 9], capacity=9) == [(0, 1), (1, 2), (2, 3)]


def test_proposal_starts_strictly_increase_and_cover_every_unit():
    rng = random.Random(20261103)
    for _ in range(200):
        costs = [rng.randint(1, 30) for _ in range(rng.randint(1, 40))]
        windows = propose_windows(costs, capacity=rng.randint(1, 80))
        starts = [a for a, _ in windows]
        assert starts == sorted(set(starts))
        assert starts[0] == 0 and windows[-1][1] == len(costs)
        assert set().union(*(range(a, b) for a, b in windows)) == set(range(len(costs)))


# ---- split ------------------------------------------------------------------------------------

def test_split_of_three_or_more_overlaps_one_unit():
    assert split_window(0, 3) == [(0, 2), (1, 3)]
    assert split_window(0, 5) == [(0, 3), (2, 5)]
    assert split_window(4, 8) == [(4, 6), (5, 8)]


def test_split_of_two_has_no_overlap_and_no_repeat():
    assert split_window(3, 5) == [(3, 4), (4, 5)]


def test_a_single_unit_cannot_be_split():
    with pytest.raises(ValueError):
        split_window(2, 3)


def test_every_child_is_shorter_than_its_parent_and_the_children_cover_it():
    for a in range(0, 4):
        for n in range(2, 40):
            children = split_window(a, a + n)
            assert all(b - c < n for c, b in ((x, y) for x, y in children))
            assert min(c for c, _ in children) == a and max(b for _, b in children) == a + n
            assert set().union(*(range(c, b) for c, b in children)) == set(range(a, a + n))


# ---- queue + termination / coverage / bound -----------------------------------------------------

def run_queue(proposal, fits):
    """Drive the real queue: returns (leaves, count_calls, order_ok). ``fits(a, b)`` is the oracle."""
    queue, leaves, counts = WindowQueue(proposal), [], 0
    while (window := queue.pop()) is not None:
        counts += 1
        a, b = window
        if fits(a, b):
            leaves.append(window)
        elif b - a == 1:
            leaves.append(window)          # unit_too_long leaf
        else:
            queue.split(window)
    return leaves, counts


def test_queue_pops_in_text_order_and_children_come_before_the_next_window():
    queue = WindowQueue([(0, 4), (3, 7)])
    assert queue.pop() == (0, 4)
    queue.split((0, 4))
    assert [queue.pop(), queue.pop(), queue.pop()] == [(0, 2), (1, 4), (3, 7)]
    assert queue.pop() is None


def test_drain_returns_what_is_left_in_text_order():
    queue = WindowQueue([(0, 4), (3, 7), (6, 9)])
    queue.pop()
    assert queue.drain() == [(3, 7), (6, 9)] and queue.pop() is None


def test_multi_level_split_counts_and_order():
    # six units, nothing longer than one unit fits: the worst case of the bound
    leaves, counts = run_queue([(0, 6)], lambda a, b: b - a <= 1)
    assert counts == 19 == 4 * 6 - 5                                  # f(6) = 19, attained
    assert [leaf for leaf in leaves if leaf[1] - leaf[0] == 1]
    starts = [a for a, _ in leaves]
    assert starts == sorted(starts)
    assert set().union(*(range(a, b) for a, b in leaves)) == set(range(6))


def test_windowing_property_terminates_and_covers_every_unit():
    rng = random.Random(20261103)
    for _ in range(200):
        k = rng.randint(1, 30)
        costs = [rng.randint(1, 20) for _ in range(k)]
        proposal = propose_windows(costs, capacity=rng.randint(1, 60))
        limit = rng.randint(1, 80)
        too_long = {i for i, c in enumerate(costs) if c > limit}
        leaves, counts = run_queue(
            proposal, lambda a, b, costs=costs, limit=limit: sum(costs[a:b]) <= limit)
        covered = set().union(*(range(a, b) for a, b in leaves))
        assert covered == set(range(k))                               # no unit is lost
        for a, b in leaves:                                            # a leaf is whole units only
            assert 0 <= a < b <= k
            assert sum(costs[a:b]) <= limit or (b - a == 1 and a in too_long)
        bound = sum(max(1, 4 * (b - a) - 5) if b - a >= 2 else 1 for a, b in proposal)
        assert counts <= bound <= 8 * k                                # f(n) <= 4n - 5, total <= 8k
