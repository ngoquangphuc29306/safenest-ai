"""Task 11: the held-out v2 evaluation harness (infrastructure only - no real dataset exists yet).

Every case below is built in the test to exercise one rule of the metrics. They are NOT held-out
cases, are never written to the fixture directory and say nothing about system quality. The real
cases and gold labels must come from the evaluation team and be frozen with SHA-256 first.
"""

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.integrations.ai.gemini_legal_queries import QueryGenerationError
from app.schemas.contract_legal_queries import LegalQueryGeneration
from app.services import clause_screening
from app.services.contract_risk_presentation import DroppedRisk, RiskTrace, title_end
from app.services.mvp_contract_review import ClauseTrace, MvpContractReviewService, ScreeningUsage
from app.services.screening_budget import ScreeningLimits
from app.tests.ai.test_clause_screening import WindowModel, choose, quote, sentence
from scripts import risk_heldout_v2 as harness
from scripts.risk_heldout_v2 import (
    CaseRun,
    HeldoutCase,
    Metrics,
    build_clauses,
    case_ids,
    compare_proposal_fractions,
    compute_metrics,
    metrics_by_phenomenon,
    pipeline_fingerprint,
    rates,
    run_case,
    run_deterministic,
)

PRICE = "Điều 8. Giá. Bên A được điều chỉnh giá thuê mỗi 6 tháng."


def unit(text, phrase, *, severity="must_flag", types=("price_change",), qualifiers=()):
    start = text.index(phrase)
    return {"start": start, "end": start + len(phrase), "severity": severity,
            "acceptable_risk_types": list(types),
            "qualifier_spans": [{"start": text.index(q), "end": text.index(q) + len(q), "kind": kind}
                                for q, kind in qualifiers]}


def make_case(text=PRICE, units=None, *, case_id="t1", phenomena=("normal",), segments=None,
              extra=(), no_risk=False):
    clause = ({"clause_id": "c1", "segments": [{"page_number": i + 1, "text": s}
                                              for i, s in enumerate(segments)]}
              if segments else {"clause_id": "c1", "page_number": 1, "text": text})
    gold = ({"no_risk": True} if no_risk
            else {"no_risk": False, "risky_units": units if units is not None
                  else [unit(text, "điều chỉnh giá thuê mỗi 6 tháng")]})
    return HeldoutCase.model_validate({
        "case_id": case_id, "author": "unit-test", "phenomena": list(phenomena), "topics": [],
        "clauses": [clause, *extra], "target_clause_id": "c1", "gold": gold})


# ---- the runner ----------------------------------------------------------------------------------

def test_clauses_are_built_with_the_pipelines_own_validators():
    case = make_case(segments=["Điều 8. Giá. Bên A được điều chỉnh", "giá thuê mỗi 6 tháng."],
                     units=[{"start": 20, "end": 30, "severity": "must_flag",
                             "acceptable_risk_types": ["price_change"]}])
    (clause,) = build_clauses(case, UUID(int=1))
    assert clause.clause_id == "c1" and [s.page_number for s in clause.source_segments] == [1, 2]
    assert clause.source_segments[0].source_sha256 == hashlib.sha256(
        clause.source_segments[0].source_text.encode()).hexdigest()


def test_v1_unavailable_is_exactly_the_service_with_a_failing_generator():
    class Down:
        def generate(self, clause):
            raise QueryGenerationError("provider_unavailable")

    class NoRetrieval:
        def retrieve(self, _q):
            raise AssertionError

        expand = retrieve

    case = make_case()
    contract_id, ocr_run_id = case_ids(case)
    direct, _ = MvpContractReviewService(Down(), NoRetrieval()).review_clauses_traced(
        build_clauses(case, contract_id), contract_id=contract_id, ocr_run_id=ocr_run_id)
    report, trace = run_deterministic(case)
    assert report == direct and isinstance(trace, ClauseTrace) and trace.clause_id == "c1"


def test_v1_replay_uses_the_recorded_generation_and_rejects_a_missing_clause():
    case = make_case("Điều 2. Cọc. Bên A giữ tiền đặt cọc khi Bên B trả phòng.",
                     units=[unit("Điều 2. Cọc. Bên A giữ tiền đặt cọc khi Bên B trả phòng.",
                                 "tiền đặt cọc", types=("deposit_terms",))])
    recorded = {"c1": LegalQueryGeneration(clause_id="c1", status="uncertain", legal_issues=["deposit"])}
    report, trace = run_deterministic(case, v1_outputs=recorded)
    assert [r.risk_type for r in trace.risks] == ["deposit_terms"]
    assert report.items[0].ai_issue_suggestions == ["deposit"]
    with pytest.raises(ValueError, match="c1"):
        run_deterministic(case, v1_outputs={})


def test_changing_the_gold_never_changes_the_report():
    other = make_case(units=[unit(PRICE, "Bên A", types=("vague_term",), severity="nice_to_flag")])
    assert run_deterministic(make_case())[0] == run_deterministic(other)[0]


def test_the_same_input_gives_identical_metrics():
    runs = [run_case(make_case())]
    assert compute_metrics(runs) == compute_metrics([run_case(make_case())])


# ---- detection metrics -------------------------------------------------------------------------

def test_a_found_unit_counts_as_found_and_nothing_else_is_invented():
    m = compute_metrics([run_case(make_case())])
    assert (m.cases, m.units_must_flag, m.missed_must_flag) == (1, 1, 0)
    assert (m.risks_total, m.risks_on_units, m.wrong_type, m.risks_off_unit) == (1, 1, 0, 0)


def test_a_missed_unit_is_counted_missed():
    text = "Điều 5. Phòng. Bên B giữ gìn phòng sạch sẽ."
    m = compute_metrics([run_case(make_case(text, [unit(text, "giữ gìn phòng")]))])
    assert (m.units_must_flag, m.missed_must_flag, m.risks_total) == (1, 1, 0)


def test_wrong_type_comes_from_the_trace_not_from_the_text():
    m = compute_metrics([run_case(make_case(units=[unit(PRICE, "điều chỉnh giá thuê",
                                                        types=("vague_term",))]))])
    assert (m.risks_on_units, m.wrong_type) == (1, 1)


def test_a_risk_in_a_no_risk_case_is_over_flagging():
    m = compute_metrics([run_case(make_case(no_risk=True))])
    assert (m.no_risk_cases, m.no_risk_cases_flagged, m.risks_off_unit, m.risks_total) == (1, 1, 1, 1)
    assert rates(m)["over_flag_rate"] == {"n": 1, "of": 1, "value": 1.0}


# synthetic runs for the rules that need a hand-made trace --------------------------------------------

def synthetic(case, risks, dropped=(), spans=None, flags=(), complete=False):
    """A run whose trace says exactly where each risk was *detected* and how it is displayed."""
    traces = [RiskTrace("price_change", rt, "keyword", fs, fe, mode) for rt, fs, fe, mode in risks]
    shown = [SimpleNamespace(source_spans=spans[i] if spans else [], description="Giá")
             for i in range(len(risks))]
    item = SimpleNamespace(
        clause_id="c1", potential_risks=shown, review_flags=list(flags),
        screening_status="complete" if complete else "incomplete",
        screening_incomplete_reasons=[] if complete else ["no_reasoner"],
        screening_windows_total=0, screening_windows_completed=0)
    report = SimpleNamespace(items=[item], screening_coverage=None, review_flags=[])
    return CaseRun(case=case, report=report, usage=None, target_index=0,
                   trace=ClauseTrace("c1", traces, [DroppedRisk(t, r) for t, r in dropped]))


def three_units():
    text = "Aaaaaaaa. Bbbbbbbb. Cccccccc."
    units = [unit(text, "Aaaaaaaa"), unit(text, "Bbbbbbbb"), unit(text, "Cccccccc")]
    return make_case(text, units), text


def test_widened_display_does_not_count_as_detecting_other_units():
    case, text = three_units()
    whole = [SimpleNamespace(segment_index=0, start_offset=0, end_offset=len(text),
                             source_text=text, source_sha256=None, page_number=1)]
    m = compute_metrics([synthetic(case, [("price_change", 0, 8, "clause_widened")], spans=[whole])])
    assert (m.units_must_flag, m.missed_must_flag, m.widened_to_clause) == (3, 2, 1)


def test_focus_spanning_two_units_is_assigned_to_the_longer_one_only():
    case, _ = three_units()
    m = compute_metrics([synthetic(case, [("price_change", 4, 17, "unit")])])   # 4 chars of A, 7 of B
    assert harness.assigned_units(case, [(4, 17)]) == [1]              # B, the longer overlap
    assert (m.risks_on_units, m.missed_must_flag) == (1, 2)           # only B is credited


def test_equal_overlap_goes_to_the_earlier_unit():
    case, _ = three_units()
    m = compute_metrics([synthetic(case, [("price_change", 4, 14, "unit")])])  # 4 chars of A, 4 of B
    assert harness.assigned_units(case, run_trace=[(4, 14)]) == [0]
    assert m.missed_must_flag == 2


def test_dropped_risks_are_missed_and_counted_by_reason():
    case, _ = three_units()
    dropped = RiskTrace("price_change", "price_change", "keyword", 0, 8, "unit")
    m = compute_metrics([synthetic(case, [], dropped=[(dropped, "risk_cap")])])
    assert (m.missed_must_flag, m.dropped_risk_cap, m.dropped_spans_exceeded) == (3, 1, 0)
    m = compute_metrics([synthetic(case, [], dropped=[(dropped, "spans_exceeded")])])
    assert (m.dropped_risk_cap, m.dropped_spans_exceeded) == (0, 1)


def test_a_risk_with_no_overlap_is_not_assigned():
    case, _ = three_units()
    m = compute_metrics([synthetic(case, [("price_change", 9, 10, "unit")])])   # the gap between units
    assert (m.risks_total, m.risks_on_units, m.risks_off_unit) == (1, 0, 1)


# ---- qualifier preservation + exact provenance -------------------------------------------------------

def test_qualifier_is_preserved_when_the_displayed_spans_cover_it():
    units = [unit(PRICE, "điều chỉnh giá thuê mỗi 6 tháng", qualifiers=[("mỗi 6 tháng", "time")])]
    m = compute_metrics([run_case(make_case(units=units))])
    assert (m.units_with_qualifiers, m.context_preserved) == (1, 1)
    assert rates(m)["qualifier_preservation"]["value"] == 1.0


def test_only_the_risk_assigned_to_a_unit_can_preserve_its_context():
    case, text = three_units()
    case = make_case(text, [unit(text, "Aaaaaaaa", qualifiers=[("Aaa", "negation")]), unit(text, "Bbbbbbbb")])
    whole = [SimpleNamespace(segment_index=0, start_offset=0, end_offset=len(text),
                             source_text=text, source_sha256=None, page_number=1)]
    m = compute_metrics([synthetic(case, [("price_change", 9, 17, "clause_widened")], spans=[whole])])
    assert (m.units_with_qualifiers, m.context_preserved) == (0, 0)       # A has no assigned risk
    assert m.units_with_qualifiers_unassigned == 1                         # and its qualifier is lost


def test_a_qualifier_outside_the_displayed_span_is_not_preserved():
    text = "Aaaaaaaa không bbbbbbbb. Cccccccc."
    case = make_case(text, [unit(text, "Aaaaaaaa không bbbbbbbb", qualifiers=[("không", "negation")])])
    narrow = [SimpleNamespace(segment_index=0, start_offset=0, end_offset=8, source_text="Aaaaaaaa",
                              source_sha256=None, page_number=1)]
    m = compute_metrics([synthetic(case, [("price_change", 0, 8, "unit")], spans=[narrow])])
    assert (m.units_with_qualifiers, m.context_preserved) == (1, 0)


def test_spans_are_mapped_into_full_text_coordinates_across_pages():
    segments = ["Điều 8. Giá. Bên A được điều chỉnh giá thuê", "mỗi 6 tháng, trừ khi hai bên thỏa thuận."]
    full = "\n".join(segments)
    units = [unit(full, "điều chỉnh giá thuê\nmỗi 6 tháng, trừ khi hai bên thỏa thuận",
                  qualifiers=[("trừ khi hai bên thỏa thuận", "exception")])]
    m = compute_metrics([run_case(make_case(segments=segments, units=units))])
    assert m.risks_on_units == 1 and m.units_with_qualifiers == 1 and m.context_preserved == 1


def test_provenance_counts_every_displayed_span_and_flags_a_corrupted_one():
    clean = compute_metrics([run_case(make_case())])
    assert clean.spans_total >= 1 and clean.spans_exact == clean.spans_total
    case, text = three_units()
    bad = [SimpleNamespace(segment_index=0, start_offset=0, end_offset=8, source_text="XXXXXXXX",
                           source_sha256=None, page_number=1)]
    m = compute_metrics([synthetic(case, [("price_change", 0, 8, "unit")], spans=[bad])])
    assert (m.spans_total, m.spans_exact) == (1, 0)


# ---- technical completeness is not detection -------------------------------------------------------

def test_the_deterministic_baseline_is_never_a_screened_report():
    m = compute_metrics([run_case(make_case())])
    assert (m.clauses_total, m.screening_complete, m.target_complete) == (1, 0, 0)
    assert m.screening_incomplete_by_reason == {"no_reasoner": 1}
    assert (m.requests_used, m.input_tokens_used, m.output_tokens_used) == (0, 0, 0)


def test_a_complete_screening_is_not_a_correct_prediction():
    text = "Điều 5. Phòng. Bên B giữ gìn phòng sạch sẽ."
    case = make_case(text, [unit(text, "giữ gìn phòng")])
    silent = WindowModel()                                       # screens everything, flags nothing
    run = run_case(case, reasoner=silent, input_limit=2048)
    m = compute_metrics([run])
    assert (m.target_complete, m.screening_complete) == (1, 1)    # technically complete ...
    assert (m.units_must_flag, m.missed_must_flag) == (1, 1)      # ... and still wrong
    assert m.complete_but_missed == 1
    r = rates(m)
    assert r["must_flag_recall"]["value"] == 0.0 and r["screening_complete_rate"]["value"] == 1.0
    baseline = compute_metrics([run_case(case)])
    assert baseline.missed_must_flag == m.missed_must_flag        # completeness changed nothing here


def test_usage_windows_budget_and_unit_too_long_are_captured_per_report():
    huge = "Bên B " + "rất " * 150 + "phải thanh toán."
    text = f"Điều 3. Khác. {sentence(1)} {huge} {sentence(2)}"
    case = make_case(text, [unit(text, sentence(1)[:-1])])
    model = WindowModel(script=lambda t: [choose(1)] if quote(1) in t else [])
    run = run_case(case, reasoner=model, input_limit=300)
    m = compute_metrics([run])
    assert m.screening_incomplete_by_reason == {"unit_too_long": 1}
    assert m.windows_completed >= 1 and m.windows_total - m.windows_completed >= 1
    assert m.requests_used == run.report.screening_coverage.requests_used > 0
    assert m.input_tokens_used > 0 and m.output_tokens_used > 0
    assert m.clauses_windowed == 1
    tight = compute_metrics([run_case(case, reasoner=WindowModel(), input_limit=300,
                                      limits=ScreeningLimits(max_requests=2))])
    assert tight.screening_incomplete_by_reason.get("budget_exhausted") == 1
    assert tight.requests_max_per_report <= 2


def test_observed_usage_comes_from_the_diagnostics_not_the_capped_dto():
    case = make_case()
    run = run_case(case, reasoner=WindowModel(), input_limit=2048)
    assert isinstance(run.usage, ScreeningUsage) and run.usage.requests >= 2


def test_heading_units_are_counted_and_a_heading_quote_cannot_be_credited():
    text = "Điều 1. Bên thuê phải bồi thường\nthiệt hại thực tế, trừ trường hợp bất khả kháng."
    heading = title_end(text)
    case = make_case(text, [unit(text, "Bên thuê phải bồi thường"), unit(text, "thiệt hại thực tế")])
    m = compute_metrics([run_case(case)])
    assert text[:heading].endswith("bồi thường")
    assert (m.units_must_flag, m.must_flag_units_in_heading) == (2, 1)
    assert m.must_flag_units_in_heading_missed == 1
    assert rates(m)["heading_unit_miss_rate"] == {"n": 1, "of": 1, "value": 1.0}


# ---- breakdown --------------------------------------------------------------------------------------

def test_breakdown_lists_every_phenomenon_and_says_which_have_no_cases():
    runs = [run_case(make_case(case_id="a", phenomena=("negation", "condition_cross_page"))),
            run_case(make_case(case_id="b", phenomena=("normal",)))]
    table = metrics_by_phenomenon(runs)
    assert table["negation"].cases == table["condition_cross_page"].cases == 1
    assert table["normal"].cases == 1
    for name in ("condition_cross_window", "exception_inline", "exception_reference_present",
                 "exception_reference_absent"):
        assert name in table and table[name].cases == 0           # present, explicitly empty
    assert set(table) == set(harness.PHENOMENA)


def test_a_case_with_two_phenomena_is_counted_under_both_without_double_counting_overall():
    runs = [run_case(make_case(phenomena=("negation", "exception_inline")))]
    table = metrics_by_phenomenon(runs)
    assert table["negation"].units_must_flag == table["exception_inline"].units_must_flag == 1
    assert compute_metrics(runs).units_must_flag == 1


def test_rates_report_counts_and_sample_size_and_none_for_empty_denominators():
    r = rates(Metrics())
    assert r["must_flag_recall"] == {"n": 0, "of": 0, "value": None}
    m = compute_metrics([run_case(make_case())])
    assert r is not None and rates(m)["must_flag_recall"] == {"n": 1, "of": 1, "value": 1.0}


# ---- proposal fraction: same frozen data, same conditions ---------------------------------------------

def long_case():
    body = " ".join(sentence(i) for i in range(12))
    text = f"Điều 7. Nghĩa vụ chung. {body}"
    return make_case(text, [unit(text, sentence(5)[:-1])], phenomena=("condition_cross_window",))


def test_synthetic_fraction_comparison_uses_identical_conditions_and_restores_the_setting():
    original = clause_screening.WINDOW_PROPOSAL_FRACTION
    seen = []

    def factory():
        model = WindowModel(script=lambda t: [choose(5)] if quote(5) in t else [])
        seen.append(model)
        return model

    result = compare_proposal_fractions([long_case()], factory, limits=ScreeningLimits(),
                                        input_limit=300)
    assert clause_screening.WINDOW_PROPOSAL_FRACTION == original
    assert list(result["runs"]) == ["1.0", "0.6"] and len(seen) == 2          # a fresh model each
    assert result["evaluation"] == "synthetic" and result["cases_sha256"] is None
    assert "not a frozen evaluation" in result["warning"]
    assert result["conditions"] == {"input_limit": 300, "limits": {
        "max_requests": 60, "max_input_tokens": 60000, "max_output_tokens": 30720}}
    for fraction in ("1.0", "0.6"):
        assert result["runs"][fraction]["metrics"]["cases"] == 1
    assert (result["runs"]["1.0"]["metrics"]["units_must_flag"]
            == result["runs"]["0.6"]["metrics"]["units_must_flag"])


def test_a_synthetic_comparison_cannot_be_given_a_hash():
    with pytest.raises(TypeError):
        compare_proposal_fractions([long_case()], WindowModel, cases_sha256="a" * 64)


def test_a_comparison_needs_a_reasoner():
    with pytest.raises(ValueError, match="reasoner"):
        compare_proposal_fractions([long_case()], None)


def test_a_failing_run_still_restores_the_fraction():
    original = clause_screening.WINDOW_PROPOSAL_FRACTION

    def boom():
        raise RuntimeError("factory failed")

    with pytest.raises(RuntimeError):
        compare_proposal_fractions([long_case()], boom)
    assert clause_screening.WINDOW_PROPOSAL_FRACTION == original


# ---- the official comparison is bound to the frozen file ------------------------------------------------

def frozen_model_factory(seen):
    def factory():
        model = WindowModel(script=lambda t: [choose(5)] if quote(5) in t else [])
        seen.append(model)
        return model
    return factory


def write_frozen(directory, *cases):
    path = write_cases(directory, *cases)
    freeze(path)
    return path


def test_frozen_comparison_carries_the_hash_of_the_file_it_loaded(tmp_path):
    path = write_frozen(tmp_path, long_case())
    seen = []
    result = harness.compare_frozen_proposal_fractions(
        path, frozen_model_factory(seen), input_limit=300)
    assert result["evaluation"] == "frozen"
    assert result["cases_sha256"] == harness.file_sha256(path)
    assert result["pipeline_fingerprint"] == pipeline_fingerprint() and len(seen) == 2
    assert list(result["runs"]) == ["1.0", "0.6"]
    assert result["runs"]["1.0"]["metrics"]["cases"] == 1 and "warning" not in result


def test_a_well_formed_but_wrong_hash_is_refused_before_any_run(tmp_path):
    path = write_cases(tmp_path, long_case())
    path.with_name("FROZEN_SHA256").write_text("a" * 64 + "\n", encoding="utf-8")
    seen = []
    with pytest.raises(harness.FrozenDatasetError) as caught:
        harness.compare_frozen_proposal_fractions(path, frozen_model_factory(seen))
    assert caught.value.code == "hash_mismatch" and seen == []         # no reasoner was ever built


def test_a_dataset_edited_after_the_freeze_is_refused(tmp_path):
    path = write_frozen(tmp_path, long_case())
    write_cases(tmp_path, long_case(), make_case(case_id="added-later"))
    seen = []
    with pytest.raises(harness.FrozenDatasetError) as caught:
        harness.compare_frozen_proposal_fractions(path, frozen_model_factory(seen))
    assert caught.value.code == "hash_mismatch" and seen == []


def test_a_missing_dataset_or_missing_freeze_is_refused_and_invents_nothing(tmp_path):
    seen = []
    with pytest.raises(harness.FrozenDatasetError) as caught:
        harness.compare_frozen_proposal_fractions(tmp_path / "cases.jsonl", frozen_model_factory(seen))
    assert caught.value.code == "not_delivered" and "chưa được giao" in str(caught.value)
    path = write_cases(tmp_path, long_case())
    with pytest.raises(harness.FrozenDatasetError) as caught:
        harness.compare_frozen_proposal_fractions(path, frozen_model_factory(seen))
    assert caught.value.code == "not_frozen" and "FROZEN_SHA256" in str(caught.value)
    assert seen == []


def test_the_cases_that_are_run_are_the_exact_bytes_that_were_hashed(tmp_path, monkeypatch):
    path = write_frozen(tmp_path, long_case())
    parsed = []
    original = harness.parse_cases

    def spy(text, name):
        parsed.append(text)
        return original(text, name)

    monkeypatch.setattr(harness, "parse_cases", spy)
    cases, digest = harness.load_frozen_cases(path)
    assert len(parsed) == 1 and hashlib.sha256(parsed[0].encode("utf-8")).hexdigest() == digest
    assert digest == harness.file_sha256(path) and [c.case_id for c in cases] == ["t1"]


def test_the_file_is_read_once_so_it_cannot_change_between_hash_and_parse(tmp_path, monkeypatch):
    path = write_frozen(tmp_path, long_case())
    reads = []
    original = type(path).read_bytes

    def counting(self):
        if self.name == "cases.jsonl":
            reads.append(self)
        return original(self)

    monkeypatch.setattr(type(path), "read_bytes", counting)
    monkeypatch.setattr(type(path), "read_text", lambda self, *a, **k: (
        _ for _ in ()).throw(AssertionError("cases.jsonl must not be re-read as text"))
        if self.name == "cases.jsonl" else original(self).decode("utf-8"))
    harness.load_frozen_cases(path)
    assert len(reads) == 1


# ---- CLI + freeze ------------------------------------------------------------------------------------

def write_cases(directory, *cases):
    path = directory / "cases.jsonl"
    path.write_text("\n".join(json.dumps(c.model_dump(mode="json"), ensure_ascii=False)
                              for c in cases) + "\n", encoding="utf-8")
    return path


def freeze(path):
    path.with_name("FROZEN_SHA256").write_text(harness.file_sha256(path) + "\n", encoding="utf-8")


def test_cli_reports_a_missing_dataset_as_not_delivered_and_invents_nothing(tmp_path, capsys):
    code = harness.main(["--cases", str(tmp_path / "cases.jsonl")])
    err = capsys.readouterr()
    assert code != 0 and "chưa được giao" in err.err and err.out == ""


def test_cli_refuses_an_unfrozen_dataset(tmp_path, capsys):
    path = write_cases(tmp_path, make_case())
    assert harness.main(["--cases", str(path)]) != 0
    assert "FROZEN_SHA256" in capsys.readouterr().err


def test_cli_refuses_a_dataset_whose_hash_changed(tmp_path, capsys):
    path = write_cases(tmp_path, make_case())
    freeze(path)
    write_cases(tmp_path, make_case(), make_case(case_id="t2"))
    assert harness.main(["--cases", str(path)]) != 0
    assert "không khớp" in capsys.readouterr().err


def test_cli_prints_mode_hash_fingerprint_metrics_rates_and_breakdown(tmp_path, capsys):
    path = write_cases(tmp_path, make_case(phenomena=("negation",)))
    freeze(path)
    assert harness.main(["--cases", str(path)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["mode"] == "v1_unavailable" and out["cases_sha256"] == harness.file_sha256(path)
    assert out["pipeline_fingerprint"] == pipeline_fingerprint() and out["cases"] == 1
    assert out["metrics"]["units_must_flag"] == 1 and "must_flag_recall" in out["rates"]
    assert "condition_cross_window" in out["by_phenomenon"]
    assert out["screening"]["note"].startswith("Technical")        # completeness is labelled as such


def test_cli_replay_mode_needs_recorded_v1_data_and_never_invents_it(tmp_path, capsys):
    path = write_cases(tmp_path, make_case())
    freeze(path)
    assert harness.main(["--cases", str(path), "--mode", "v1_replay"]) != 0
    assert "chưa có dữ liệu v1" in capsys.readouterr().err
    v1 = tmp_path / "v1.json"
    v1.write_text(json.dumps({"c1": {"clause_id": "c1", "status": "uncertain",
                                     "legal_issues": ["deposit"]}}), encoding="utf-8")
    assert harness.main(["--cases", str(path), "--mode", "v1_replay", "--v1-outputs", str(v1)]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "v1_replay"


def test_cli_baseline_output_is_written_once_and_never_overwritten(tmp_path, capsys):
    path = write_cases(tmp_path, make_case())
    freeze(path)
    out = tmp_path / "baseline.json"
    assert harness.main(["--cases", str(path), "--out", str(out)]) == 0
    first = out.read_text(encoding="utf-8")
    assert harness.main(["--cases", str(path), "--out", str(out)]) != 0
    assert out.read_text(encoding="utf-8") == first
    assert "đã tồn tại" in capsys.readouterr().err


def test_the_fingerprint_is_stable_and_names_the_pipeline_files():
    first = pipeline_fingerprint()
    assert re.fullmatch(r"[a-f0-9]{64}", first) and first == pipeline_fingerprint()


APP = Path(harness.__file__).resolve().parents[1] / "app"


def copy_pipeline(destination):
    """A scratch copy of exactly the files the fingerprint covers (and the harness)."""
    for relative in harness._FINGERPRINT_FILES:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((APP / relative).read_bytes())
    harness_copy = destination / "risk_heldout_v2.py"
    harness_copy.write_bytes(Path(harness.__file__).read_bytes())
    return harness_copy


@pytest.mark.parametrize("relative", harness._FINGERPRINT_FILES)
def test_changing_any_covered_dependency_changes_the_fingerprint(tmp_path, relative):
    harness_copy = copy_pipeline(tmp_path)
    before = pipeline_fingerprint(app_dir=tmp_path, harness_file=harness_copy)
    assert before == pipeline_fingerprint()                      # the copy fingerprints like the original
    target = tmp_path / relative
    target.write_bytes(target.read_bytes() + b"\n# changed\n")
    assert pipeline_fingerprint(app_dir=tmp_path, harness_file=harness_copy) != before


def test_changing_the_harness_itself_changes_the_fingerprint(tmp_path):
    harness_copy = copy_pipeline(tmp_path)
    before = pipeline_fingerprint(app_dir=tmp_path, harness_file=harness_copy)
    harness_copy.write_bytes(harness_copy.read_bytes() + b"\n# changed\n")
    assert pipeline_fingerprint(app_dir=tmp_path, harness_file=harness_copy) != before


def test_the_fingerprint_covers_the_query_planning_and_clause_extraction_modules():
    covered = set(harness._FINGERPRINT_FILES)
    for required in ("services/contract_legal_retrieval.py", "services/legal_query_planning.py",
                     "services/semantic_legal_query_planning.py",
                     "services/semantic_legal_query_planning_lite.py",
                     "integrations/ai/gemini_semantic_query_planner.py",
                     "schemas/contract_legal_queries.py"):
        assert required in covered


def first_party_imports(path):
    import ast

    out = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.add(node.module)
            out.update(f"{node.module}.{alias.name}" for alias in node.names)
    return {name for name in out if name.split(".")[0] in ("app", "scripts")}


def module_file(name):
    base = APP.parent.joinpath(*name.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.exists():
            return candidate
    return None


def import_closure():
    seen, todo = set(), ["app.services.mvp_contract_review", "scripts.risk_heldout_v2"]
    while todo:
        name = todo.pop()
        path = module_file(name)
        if path is None or name in seen:
            continue
        seen.add(name)
        todo.extend(first_party_imports(path))
    return seen


def test_every_first_party_dependency_is_covered_or_excluded_with_a_reason():
    """A new import in the evaluated path fails here until someone decides whether it can change
    a prediction (covered) or not (excluded, with the reason written next to it)."""
    covered = {"app." + f[:-3].replace("/", ".") for f in harness._FINGERPRINT_FILES}
    excluded = set(harness._FINGERPRINT_EXCLUDED)
    assert not covered & excluded
    unclassified = import_closure() - covered - excluded - {"scripts.risk_heldout_v2"}
    assert unclassified == set(), f"classify these in risk_heldout_v2.py: {sorted(unclassified)}"
    assert all(reason.strip() for reason in harness._FINGERPRINT_EXCLUDED.values())
    assert all(module_file(name) for name in covered | excluded)     # no stale names


def test_the_delivered_dataset_is_absent_so_no_metric_exists_to_report():
    # Not a pass condition for G5b: it documents that nothing here was measured on real data.
    assert not harness.CASES_PATH.exists() or harness.FROZEN_HASH_PATH.exists()
