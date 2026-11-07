"""Schema, loader and freeze checks for held-out v2 (Phase 1, Task 3).

The cases below are tiny synthetic fixtures for the validators only. They are not part of
held-out v2, which is written and labelled by the project owner or team.
"""

import hashlib
import json
import re
import unicodedata
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.services.legal_query_planning import _span_refs
from scripts.risk_heldout_v2 import (
    CASES_PATH,
    FROZEN_HASH_PATH,
    SCHEMA_PATH,
    HeldoutCase,
    HeldoutClause,
    file_sha256,
    load_cases,
    to_contract_clause,
)

TEXT = "Khách thuê không được mang vật nuôi vào phòng nếu chưa có sự đồng ý."


def _case(**overrides) -> dict:
    negation = TEXT.index("không được")
    case = {
        "case_id": "t-001",
        "author": "AB",
        "phenomena": ["negation"],
        "topics": ["tenant_obligation"],
        "clauses": [{"clause_id": "c1", "page_number": 1, "text": TEXT}],
        "target_clause_id": "c1",
        "gold": {
            "no_risk": False,
            "risky_units": [{
                "start": 0, "end": len(TEXT), "severity": "must_flag",
                "acceptable_risk_types": ["condition_trigger", "responsibility_scope"],
                "acceptable_topics": ["tenant_obligation"],
                "qualifier_spans": [
                    {"start": negation, "end": negation + len("không được"), "kind": "negation"},
                ],
                "references": [],
            }],
        },
    }
    case.update(overrides)
    return case


def _with_unit(**unit_overrides) -> dict:
    case = _case()
    case["gold"]["risky_units"][0].update(unit_overrides)
    return case


def test_valid_case_is_accepted():
    case = HeldoutCase.model_validate(_case())
    assert case.target_clause_id == "c1" and case.gold.risky_units[0].severity == "must_flag"


def test_schema_json_matches_model():
    assert json.loads(SCHEMA_PATH.read_text("utf-8")) == HeldoutCase.model_json_schema()


def test_model_rejects_unit_end_outside_text():
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(_with_unit(end=len(TEXT) + 1))


def test_model_rejects_empty_or_reversed_unit():
    for start, end in ((5, 5), (9, 4)):
        with pytest.raises(ValidationError):
            HeldoutCase.model_validate(_with_unit(start=start, end=end))


def test_model_rejects_no_risk_with_units():
    case = _case()
    case["gold"]["no_risk"] = True
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(case)


def test_model_accepts_no_risk_without_units():
    case = _case(phenomena=["normal"])
    case["gold"] = {"no_risk": True, "risky_units": []}
    assert HeldoutCase.model_validate(case).gold.risky_units == []


def test_model_rejects_risk_case_without_units():
    case = _case()
    case["gold"] = {"no_risk": False, "risky_units": []}
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(case)


def test_model_rejects_unknown_target_clause():
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(_case(target_clause_id="missing"))


def test_model_rejects_duplicate_clause_ids():
    clause = {"clause_id": "c1", "page_number": 2, "text": "Câu khác."}
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(_case(clauses=[_case()["clauses"][0], clause]))


def test_model_rejects_qualifier_outside_its_unit():
    unit = {"start": 0, "end": 10}
    qualifier = {"start": 8, "end": 20, "kind": "condition"}
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(_with_unit(**unit, qualifier_spans=[qualifier]))


def test_model_rejects_unknown_or_missing_risk_type():
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(_with_unit(acceptable_risk_types=["free_text"]))
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(_with_unit(acceptable_risk_types=[]))


def test_model_rejects_unknown_phenomenon_and_empty_phenomena():
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(_case(phenomena=["invented"]))
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(_case(phenomena=[]))


def test_model_rejects_misspelled_field():
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(_with_unit(severty="must_flag"))


def test_offsets_are_checked_against_nfc_text():
    nfd = unicodedata.normalize("NFD", TEXT)
    assert len(nfd) > len(TEXT)
    case = _case(clauses=[{"clause_id": "c1", "page_number": 1, "text": nfd}])
    assert HeldoutCase.model_validate(case).clauses[0].text == TEXT
    too_long = _with_unit(end=len(nfd))
    too_long["clauses"] = case["clauses"]
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(too_long)


def _segments(*pages_and_texts) -> list[dict]:
    return [{"page_number": page, "text": text} for page, text in pages_and_texts]


def test_clause_with_segments_is_joined_by_one_newline():
    clause = HeldoutClause.model_validate(
        {"clause_id": "c1", "segments": _segments((1, "Câu một,"), (2, "câu hai."))},
    )
    assert clause.full_text == "Câu một,\ncâu hai."
    assert [s.page_number for s in clause.source_segments] == [1, 2]


def test_single_page_shorthand_is_one_segment():
    clause = HeldoutClause.model_validate({"clause_id": "c1", "page_number": 4, "text": TEXT})
    assert clause.full_text == TEXT
    assert [(s.page_number, s.text) for s in clause.source_segments] == [(4, TEXT)]


@pytest.mark.parametrize("clause", [
    {"clause_id": "c1"},                                                       # neither form
    {"clause_id": "c1", "page_number": 1, "text": "x", "segments": _segments((1, "x"))},  # both
    {"clause_id": "c1", "text": "Chỉ có văn bản, thiếu trang."},               # text without page
    {"clause_id": "c1", "page_number": 2, "segments": _segments((2, "x"))},    # page + segments
    {"clause_id": "c1", "segments": []},
])
def test_clause_requires_exactly_one_form(clause):
    with pytest.raises(ValidationError):
        HeldoutClause.model_validate(clause)


def test_segment_pages_must_be_consecutive():
    for pages in ((1, 3), (2, 1), (2, 2)):
        with pytest.raises(ValidationError):
            HeldoutClause.model_validate({"clause_id": "c1", "segments": _segments(
                (pages[0], "Câu một,"), (pages[1], "câu hai."),
            )})


def test_each_segment_is_normalized_to_nfc():
    nfd = unicodedata.normalize("NFD", "tiếng Việt")
    clause = HeldoutClause.model_validate(
        {"clause_id": "c1", "segments": _segments((1, nfd), (2, nfd))},
    )
    assert clause.full_text == "tiếng Việt\ntiếng Việt"


def test_assembled_clause_text_is_bounded_like_contract_clause():
    with pytest.raises(ValidationError):
        HeldoutClause.model_validate({"clause_id": "c1", "segments": _segments(
            (1, "a" * 10_001), (2, "b" * 10_001),
        )})


def test_unit_offsets_are_checked_against_the_joined_text():
    page_one, page_two = "Người thuê được nuôi mèo trong phòng nếu chưa", "có văn bản đồng ý."
    joined = page_one + "\n" + page_two
    base = _case(clauses=[{"clause_id": "c1", "segments": _segments((1, page_one), (2, page_two))}])
    base["gold"]["risky_units"][0].update(start=0, end=len(joined), qualifier_spans=[])
    assert HeldoutCase.model_validate(base).clauses[0].full_text == joined
    base["gold"]["risky_units"][0]["end"] = len(joined) + 1
    with pytest.raises(ValidationError):
        HeldoutCase.model_validate(base)


# Qualifiers (condition, negation, exception) whose words are split by a page break.
CROSS_PAGE = [
    ("condition", "Người thuê được nuôi mèo trong phòng nếu chưa", "có văn bản đồng ý của chủ nhà.",
     "nếu chưa\ncó văn bản đồng ý của chủ nhà"),
    ("negation", "Người thuê không", "được nuôi chó trong phòng.", "không\nđược"),
    ("exception", "Người thuê được nuôi mèo trong phòng, trừ trường hợp", "quy định tại Điều 9.",
     "trừ trường hợp\nquy định tại Điều 9"),
]


def _two_page_case(page_one, page_two, qualifier, kind):
    joined = page_one + "\n" + page_two
    start = joined.index(qualifier)
    case = _case(
        phenomena=["condition_cross_page"],
        clauses=[{"clause_id": "c1", "segments": _segments((3, page_one), (4, page_two))}],
    )
    case["gold"]["risky_units"][0].update(
        start=0, end=len(joined),
        qualifier_spans=[{"start": start, "end": start + len(qualifier), "kind": kind}],
    )
    return case, joined, (start, start + len(qualifier))


@pytest.mark.parametrize(("kind", "page_one", "page_two", "qualifier"), CROSS_PAGE)
def test_qualifier_spanning_two_pages_keeps_offsets_hash_and_pages(kind, page_one, page_two, qualifier):
    case, joined, (start, end) = _two_page_case(page_one, page_two, qualifier, kind)
    clause = HeldoutCase.model_validate(case).clauses[0]
    assert clause.full_text == joined

    contract = to_contract_clause(clause, uuid4())          # validated by the real ContractClause
    segments = contract.source_segments
    assert contract.source_text == joined
    assert [s.page_number for s in segments] == [3, 4]
    assert [s.source_sha256 for s in segments] == [
        hashlib.sha256(text.encode("utf-8")).hexdigest() for text in (page_one, page_two)
    ]

    refs = _span_refs(contract, start, end)                 # the pipeline's own offset mapping
    assert [(r.page_number, r.segment_index) for r in refs] == [(3, 0), (4, 1)]
    assert [r.source_sha256 for r in refs] == [s.source_sha256 for s in segments]
    assert "\n".join(r.source_text for r in refs) == joined[start:end]
    assert all("\n" not in r.source_text for r in refs)
    for ref, segment in zip(refs, segments, strict=True):
        assert segment.source_text[ref.start_offset:ref.end_offset] == ref.source_text

    whole = _span_refs(contract, 0, len(joined))
    assert [r.source_text for r in whole] == [page_one, page_two]


def test_qualifier_wholly_on_second_page_maps_to_second_segment_only():
    page_one, page_two = "Người thuê được nuôi mèo trong phòng,", "nếu chưa có văn bản đồng ý của chủ nhà."
    case, joined, (start, end) = _two_page_case(
        page_one, page_two, "nếu chưa có văn bản đồng ý của chủ nhà", "condition",
    )
    contract = to_contract_clause(HeldoutCase.model_validate(case).clauses[0], uuid4())
    refs = _span_refs(contract, start, end)
    assert [(r.page_number, r.segment_index, r.start_offset) for r in refs] == [(4, 1, 0)]


def test_to_contract_clause_for_single_page_clause_and_block_index():
    clause = HeldoutClause.model_validate({"clause_id": "c7", "page_number": 5, "text": TEXT})
    contract = to_contract_clause(clause, uuid4(), block_index=2)
    assert (contract.clause_id, contract.page_number, contract.block_index) == ("c7", 5, 2)
    assert (contract.start_offset, contract.end_offset) == (0, len(TEXT))
    assert len(contract.source_segments) == 1 and contract.source_segments[0].block_index == 2


def _write(path, *cases):
    path.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", "utf-8")


def test_loader_reads_cases_and_skips_blank_lines(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text(
        json.dumps(_case(), ensure_ascii=False) + "\n\n"
        + json.dumps(_case(case_id="t-002"), ensure_ascii=False) + "\n", "utf-8",
    )
    assert [c.case_id for c in load_cases(path)] == ["t-001", "t-002"]


def test_loader_rejects_duplicate_case_ids(tmp_path):
    path = tmp_path / "cases.jsonl"
    _write(path, _case(), _case())
    with pytest.raises(ValueError, match="duplicate case_id"):
        load_cases(path)


def test_loader_reports_line_number_for_bad_json_and_bad_case(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text(json.dumps(_case(), ensure_ascii=False) + "\n{not json}\n", "utf-8")
    with pytest.raises(ValueError, match="line 2"):
        load_cases(path)
    _write(path, _case(), _case(case_id="t-002", target_clause_id="missing"))
    with pytest.raises(ValueError, match="line 2"):
        load_cases(path)


def test_loader_rejects_a_file_without_cases(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text("\n\n", "utf-8")
    with pytest.raises(ValueError, match="no cases"):
        load_cases(path)


def test_file_sha256_hashes_raw_bytes(tmp_path):
    path = tmp_path / "x.jsonl"
    path.write_bytes(b"abc\n")
    assert file_sha256(path) == hashlib.sha256(b"abc\n").hexdigest()


def test_readme_examples_are_valid_cases_and_not_part_of_the_dataset():
    readme = (SCHEMA_PATH.parent / "README.md").read_text("utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", readme, flags=re.DOTALL)
    assert len(blocks) == 2, "README must show a single-page and a two-page example"
    examples = [HeldoutCase.model_validate(json.loads(block)) for block in blocks]
    assert all(e.case_id.startswith("example-") for e in examples)   # never collide with real ids
    assert [len(c.source_segments) for e in examples for c in e.clauses] == [1, 1, 2]


def test_delivered_heldout_is_frozen():
    if not CASES_PATH.exists():
        pytest.skip("held-out v2 chưa được giao (do người dùng/nhóm cung cấp)")
    assert FROZEN_HASH_PATH.exists(), "phải ghi hash trước lần đo đầu tiên"
    assert file_sha256(CASES_PATH) == FROZEN_HASH_PATH.read_text().strip()
    load_cases(CASES_PATH)


def test_condition_cross_window_is_a_valid_phenomenon_documented_in_schema_and_readme():
    case = HeldoutCase.model_validate(_case(phenomena=["condition_cross_window"]))
    assert case.phenomena == ["condition_cross_window"]
    assert "condition_cross_window" in SCHEMA_PATH.read_text("utf-8")
    assert "`condition_cross_window`" in (SCHEMA_PATH.parent / "README.md").read_text("utf-8")
