"""Task 10F: the 20-clause MVP limit is a hard, explicit failure - never a silent truncation.

A contract with more than ``MAX_CLAUSES`` clauses must fail before any Gemini call, retrieval or
report exists, so a 21-clause review can never be taken for a fully screened one. The worker
(owned by the team) maps ``ContractClauseLimitExceeded.code`` to a failed job; nothing here may
leave a success-looking or partial report behind.
"""

from pathlib import Path
from uuid import uuid4

import pytest

from app.services.contract_legal_retrieval import (
    MAX_CLAUSES,
    ContractClauseLimitExceeded,
    extract_contract_clauses,
)
from app.services.mvp_contract_review import MvpContractReviewService
from app.tests.ai.risk_report_invariants import make_clause
from app.tests.ai.test_mvp_contract_review import extraction
from app.tests.ai.test_screening_budget import Scripted, limits

CONTRACT_ID = uuid4()


def articles(count):
    return "\n".join(f"Điều {i}. Quy định số {i}\nBên B giữ gìn phòng sạch sẽ theo mục {i}."
                     for i in range(1, count + 1))


def clauses(count, contract_id=CONTRACT_ID):
    return [make_clause(f"Bên B giữ gìn phòng sạch sẽ theo mục {i}.", clause_id=f"k{i:02d}",
                        contract_id=contract_id) for i in range(count)]


class CountingGenerator:
    def __init__(self):
        self.calls = []

    def generate(self, clause):
        self.calls.append(clause.clause_id)
        from app.schemas.contract_legal_queries import LegalQueryGeneration

        return LegalQueryGeneration(clause_id=clause.clause_id, status="uncertain")


class NoRetrieval:
    def retrieve(self, _query):
        raise AssertionError("retrieval must not run")

    def expand(self, _candidates):
        raise AssertionError("retrieval must not run")


def service(reasoner=None, generator=None, **options):
    return MvpContractReviewService(generator or CountingGenerator(), NoRetrieval(),
                                    reasoner=reasoner, **options)


# ---- the error -------------------------------------------------------------------------------

def test_the_error_is_a_value_error_with_a_stable_safe_code():
    error = ContractClauseLimitExceeded()
    assert isinstance(error, ValueError)
    assert error.code == error.category == "contract_clause_limit_exceeded"
    assert str(error) == "contract clause limit exceeded"     # the message the code always had
    assert MAX_CLAUSES == 20


# ---- extraction ------------------------------------------------------------------------------

@pytest.mark.parametrize("count", [1, 2, 19, 20])
def test_extraction_up_to_the_limit_keeps_every_clause(count):
    result = extract_contract_clauses(extraction(articles(count)))
    assert len(result) == count


def test_extraction_of_an_empty_contract_has_no_clauses():
    assert extract_contract_clauses(extraction(" ")) == []


def test_extraction_over_the_limit_raises_the_stable_error_and_never_truncates():
    with pytest.raises(ContractClauseLimitExceeded) as caught:
        extract_contract_clauses(extraction(articles(MAX_CLAUSES + 1)))
    assert caught.value.code == "contract_clause_limit_exceeded"
    assert "Quy định" not in str(caught.value) and "Bên B" not in str(caught.value)


# ---- review ----------------------------------------------------------------------------------

def test_review_over_the_limit_raises_before_any_generator_reasoner_or_budget_use():
    generator, reasoner = CountingGenerator(), Scripted()
    with pytest.raises(ContractClauseLimitExceeded) as caught:
        service(reasoner, generator).review_clauses(
            clauses(MAX_CLAUSES + 1), contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    assert caught.value.code == "contract_clause_limit_exceeded"
    assert generator.calls == [] and reasoner.calls == []        # nothing ran, nothing was spent


def test_review_extraction_of_21_articles_fails_before_any_call():
    generator, reasoner = CountingGenerator(), Scripted()
    with pytest.raises(ContractClauseLimitExceeded):
        service(reasoner, generator).review_extraction(extraction(articles(MAX_CLAUSES + 1)))
    assert generator.calls == [] and reasoner.calls == []


def test_the_limit_is_checked_before_the_identity_check():
    wrong = clauses(MAX_CLAUSES + 1, contract_id=uuid4())
    with pytest.raises(ContractClauseLimitExceeded):
        service().review_clauses(wrong, contract_id=CONTRACT_ID, ocr_run_id=uuid4())


@pytest.mark.parametrize("count", [0, 1, 20])
def test_review_boundaries_zero_one_and_twenty_clauses(count):
    reasoner = Scripted()
    report = service(reasoner).review_clauses(
        clauses(count), contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    assert len(report.items) == count and len(reasoner.calls) == count
    cov = report.screening_coverage
    assert cov.total_clauses == count and cov.requests_used == 2 * count
    if count:
        assert report.screening_status == "complete" and cov.complete_clauses == count
    else:
        assert report.screening_status == "incomplete"           # nothing screened is never complete


def test_twenty_clauses_use_the_queue_and_the_default_budget_without_exhausting_it():
    reasoner = Scripted()
    report = service(reasoner).review_clauses(
        clauses(MAX_CLAUSES), contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    assert sorted(reasoner.called) == sorted(c.clause_id for c in clauses(MAX_CLAUSES))
    assert report.screening_coverage.requests_used == 40 <= report.screening_coverage.requests_limit
    assert not any(item.screening_incomplete_reasons for item in report.items)


def test_twenty_clauses_with_a_small_budget_report_the_rest_not_a_truncated_review():
    reasoner = Scripted()
    report = service(reasoner, screening_limits=limits(max_requests=10)).review_clauses(
        clauses(MAX_CLAUSES), contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    assert len(report.items) == MAX_CLAUSES                      # every clause is still in the report
    assert len(reasoner.calls) == 5 and report.screening_status == "incomplete"
    assert report.screening_coverage.incomplete_by_reason == {"budget_exhausted": 15}


# ---- identity -------------------------------------------------------------------------------

def test_contract_identity_mismatch_is_a_separate_plain_value_error():
    with pytest.raises(ValueError) as caught:
        service().review_clauses(clauses(2, contract_id=uuid4()), contract_id=CONTRACT_ID,
                                 ocr_run_id=uuid4())
    assert not isinstance(caught.value, ContractClauseLimitExceeded)
    assert str(caught.value) == "MVP review clause identity or budget mismatch"


def test_duplicate_clause_identity_is_refused():
    same = clauses(1)[0]
    with pytest.raises(ValueError, match="duplicate clause identity"):
        service().review_clauses([same, same], contract_id=CONTRACT_ID, ocr_run_id=uuid4())


# ---- saved contract (what a worker calls) -------------------------------------------------------

class Extraction:
    """Extraction service stand-in: records who asked, hands back a prepared extraction."""

    def __init__(self, result):
        self.result, self.asked = result, []

    def extract_and_persist(self, owner_id, contract_id):
        self.asked.append((owner_id, contract_id))
        return self.result


def saved(count, *, contract_id):
    result = extraction(articles(count))
    return result.model_copy(update={"contract_id": contract_id})


def test_saved_contract_over_the_limit_fails_without_a_report_or_a_model_call():
    owner, contract = uuid4(), uuid4()
    worker_extraction = Extraction(saved(MAX_CLAUSES + 1, contract_id=contract))
    generator, reasoner = CountingGenerator(), Scripted()
    with pytest.raises(ContractClauseLimitExceeded) as caught:
        service(reasoner, generator).review_saved_contract(owner, contract, worker_extraction)
    assert caught.value.category == "contract_clause_limit_exceeded"
    assert worker_extraction.asked == [(owner, contract)]        # ownership inputs passed through as given
    assert generator.calls == [] and reasoner.calls == []


def test_saved_contract_identity_comes_from_the_requested_contract():
    owner, contract = uuid4(), uuid4()
    worker_extraction = Extraction(saved(2, contract_id=contract))
    report = service(Scripted()).review_saved_contract(owner, contract, worker_extraction)
    assert report.contract_id == contract and len(report.items) == 2
    assert all(c.contract_id == contract for c in extract_contract_clauses(worker_extraction.result))


def test_saved_contract_with_a_foreign_extraction_is_refused_before_any_call():
    owner, contract = uuid4(), uuid4()
    reasoner = Scripted()
    with pytest.raises(ValueError, match="extraction contract identity mismatch"):
        service(reasoner).review_saved_contract(
            owner, contract, Extraction(saved(2, contract_id=uuid4())))
    assert reasoner.calls == []


# ---- retry: no state leaks between attempts ------------------------------------------------------

def test_a_failed_review_leaves_no_state_and_a_retry_starts_from_a_clean_budget():
    reasoner = Scripted()
    svc = service(reasoner)
    for _ in range(2):                                             # a worker retrying the same job
        with pytest.raises(ContractClauseLimitExceeded):
            svc.review_clauses(clauses(MAX_CLAUSES + 1), contract_id=CONTRACT_ID, ocr_run_id=uuid4())
    assert reasoner.calls == []
    fresh = service(Scripted()).review_clauses(
        clauses(3), contract_id=CONTRACT_ID, ocr_run_id=uuid4()).screening_coverage
    retried = svc.review_clauses(
        clauses(3), contract_id=CONTRACT_ID, ocr_run_id=uuid4()).screening_coverage
    assert retried == fresh and retried.requests_used == 6


def test_two_reviews_of_the_same_input_give_the_same_report_apart_from_the_run_id():
    svc = service(Scripted())
    run_id = uuid4()
    first = svc.review_clauses(clauses(4), contract_id=CONTRACT_ID, ocr_run_id=run_id)
    second = svc.review_clauses(clauses(4), contract_id=CONTRACT_ID, ocr_run_id=run_id)
    assert first == second                                         # no accumulation, no duplicated output


# ---- the two live scripts ----------------------------------------------------------------------

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"


def _assigned(source, name):
    line = next(text for text in source.splitlines() if f"{name}=" in text)
    return int(line.split(f"{name}=")[1].split(",")[0].split(")")[0])


def test_live_scripts_still_pass_max_reasoning_clauses_which_is_now_only_an_on_off_switch():
    live = (SCRIPTS / "run_ai_engine_live_mvp.py").read_text(encoding="utf-8")
    multipage = (SCRIPTS / "run_multipage_ai_engine_e2e.py").read_text(encoding="utf-8")
    assert _assigned(live, "max_reasoning_clauses") == 1
    assert _assigned(multipage, "max_reasoning_clauses") == 3
    assert "screening_limits" not in live + multipage     # not edited: any change must be explicit


def test_live_scripts_fail_closed_on_the_selection_operations():
    """Their cost tables only know the legacy operations. The selection operations are unknown, so
    the scripts' own reservation hook refuses the first reasoning request instead of overspending."""
    from scripts import run_ai_engine_live_mvp as live
    from scripts import run_multipage_ai_engine_e2e as multipage

    for table in (live._WORST_COST, multipage._COST_RESERVATION):
        assert "risk_selection_count_tokens" not in table
        assert "risk_selection_generation" not in table
        assert "legal_reasoning_generation" in table
