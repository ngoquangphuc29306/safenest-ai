"""Windowed Gemini risk selection for one clause (Full-Clause Screening, Task 10E).

The clause body is cut into display units, the units are packed into windows, and each window is
sent on its own. The real token count (``count_tokens``) decides whether a window fits: if it does
not the window is split on a unit boundary and counted again; a single unit that still does not fit
is reported as ``unit_too_long`` and never cut. Evidence is validated against the window it came
from. Everything a model returns is kept per leaf window, so one failing window never throws away
what another one found.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.integrations.ai.gemini_legal_reasoning import GeminiReasoningError, build_selection_prompt
from app.schemas.contract_legal_queries import ContractClause
from app.schemas.mvp_contract_review import MvpLegalObservation
from app.services.contract_risk_presentation import (
    RiskPick,
    SelectionWindow,
    WindowQueue,
    clause_units,
    propose_windows,
)
from app.services.legal_reasoning_mvp import validate_risk_selection
from app.services.screening_budget import ScreeningBudget, is_valid_count

# The size estimate only *proposes* windows; count_tokens decides. 1.0 prefers fewer, larger
# windows (a wrong guess costs one extra count request). The design suggested a safer 0.6.
WINDOW_PROPOSAL_FRACTION = 1.0

LeafStatus = Literal["ok", "error", "unit_too_long", "unprocessed"]


def unit_cost(text: str) -> int:
    """Rough token estimate (bytes / 4), used only to propose windows, never as a gate."""
    return max(1, (len(text.encode("utf-8")) + 3) // 4)


def proposal_capacity(clause: ContractClause, topics, input_limit: int) -> int:
    """Estimated tokens of unit text one proposed window may hold beside the fixed prompt."""
    overhead = unit_cost(build_selection_prompt(clause, topics, [], window=SelectionWindow(0, 0)))
    return max(1, int((input_limit - overhead) * WINDOW_PROPOSAL_FRACTION))


@dataclass
class Leaf:
    """One leaf window: a unit range that was processed, failed, or never started."""

    first: int
    last: int
    window: SelectionWindow
    status: LeafStatus
    error_code: str | None = None
    picks: list[RiskPick] = field(default_factory=list)
    observations: list[MvpLegalObservation] = field(default_factory=list)
    rejected_items: int = 0
    rejected_notes: int = 0
    rejections: list[str] = field(default_factory=list)
    references_sent: int = 0
    references_dropped: bool = False
    overrun: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass
class ClauseScreening:
    leaves: list[Leaf]
    item_requests: int                        # requests shown on the item (admit refusals excluded)
    units: list[tuple[int, int]]

    def covers_all_units(self) -> bool:
        done = {i for leaf in self.leaves if leaf.status == "ok"
                for i in range(leaf.first, leaf.last)}
        return done == set(range(len(self.units)))


def screen_clause(clause: ContractClause, topics, references, *, reasoner,
                  budget: ScreeningBudget, input_limit: int) -> ClauseScreening:
    units = clause_units(clause.source_text)
    if not units:
        return ClauseScreening([], 0, units)
    costs = [unit_cost(clause.source_text[a:b]) for a, b in units]
    queue = WindowQueue(propose_windows(costs, proposal_capacity(clause, topics, input_limit)))
    leaves: list[Leaf] = []
    item_requests = 0
    references_pending = bool(references)
    too_long: set[int] = set()     # units proven alone over the limit; any window holding one is too

    def window_of(first: int, last: int) -> SelectionWindow:
        return SelectionWindow(units[first][0], units[last - 1][1])

    while (node := queue.pop()) is not None:
        first, last = node
        proven = too_long.intersection(range(first, last))
        if proven:      # tokens only grow with text: no request is needed to know this window is over
            if last - first == 1:
                leaves.append(Leaf(first, last, window_of(first, last), "unit_too_long",
                                   error_code="input_token_budget"))
            else:
                queue.split(node)
            continue
        sent = list(references) if references_pending else []
        references_pending = False          # the references get exactly one chance: the first window
        cap = 3 if sent else 2              # count, recount without references, generate
        if not budget.can_start(requests_cap=cap):
            for a, b in [node, *queue.drain()]:
                leaves.append(Leaf(a, b, window_of(a, b), "unprocessed"))
            break
        window = window_of(first, last)
        try:
            result = reasoner.generate_selection(
                clause, topics, sent, window=window, admit=budget.admit, input_limit=input_limit,
            )
        except GeminiReasoningError as exc:
            operation = exc.operation or ""
            budget.charge_failure(
                exc.request_count, counted_input_tokens=exc.counted_input_tokens,
                generated=(True if operation.endswith("_generation")
                           else False if operation.endswith("_count_tokens") else None),
                preflight=operation == "preflight" and exc.request_count == 0, requests_cap=cap,
            )
            if exc.category == "screening_budget_exhausted":     # refused at admit, not generated
                leaves.append(Leaf(first, last, window, "unprocessed"))
                continue
            if is_valid_count(exc.request_count):
                item_requests += exc.request_count
            if exc.category == "input_token_budget":
                if last - first == 1:                            # one unit alone: never cut it
                    too_long.add(first)
                    leaves.append(Leaf(first, last, window, "unit_too_long",
                                       error_code=exc.category))
                else:
                    queue.split(node)
                continue
            leaves.append(Leaf(first, last, window, "error", error_code=exc.category))
        except (ValueError, TypeError, AttributeError):
            budget.charge_failure(None)
            leaves.append(Leaf(first, last, window, "error", error_code="reasoning_validation_failed"))
        else:
            overrun = budget.charge_success(result, requests_cap=cap)
            if "invalid_usage" in budget.violations:
                # Corrupt usage: the response cannot be trusted, so it counts as a provider failure.
                leaves.append(Leaf(first, last, window, "error",
                                   error_code="reasoning_validation_failed"))
                continue
            item_requests += result.request_count
            dropped = bool(getattr(result, "references_dropped", False))
            used = [] if dropped else sent
            try:
                validation = validate_risk_selection(
                    clause, result.candidate, used, selectable=window)
            except (ValueError, TypeError, AttributeError):
                leaves.append(Leaf(first, last, window, "error",
                                   error_code="reasoning_validation_failed"))
                continue
            leaves.append(Leaf(
                first, last, window, "ok", picks=validation.picks,
                observations=validation.observations, rejected_items=validation.rejected_items,
                rejected_notes=validation.rejected_notes, rejections=validation.rejections,
                references_sent=len(used), references_dropped=dropped, overrun=overrun,
                input_tokens=result.input_tokens, output_tokens=result.output_tokens,
            ))
    return ClauseScreening(leaves, item_requests, units)
