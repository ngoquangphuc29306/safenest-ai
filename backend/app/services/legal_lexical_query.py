"""Source-grounded lexical query for the lexical branch of hybrid retrieval.

The lexical RPC ANDs every syllable of its query (``plainto_tsquery('simple')``), so a long sentence matches
no chunk at all. This builder gives the lexical branch a short, deterministic phrase instead, taken from
the contract clause itself. It never calls a model, never builds a legal identifier and never reads
anything but the verified clause source text and the (already gated) semantic query.

Choosing a phrase (all rules deterministic):
1. Candidates are catalog phrases (topic words such as "đặt cọc") that occur VERBATIM in the clause BODY
   (the article title is excluded, as in ``title_only_topics``).
2. A negation / exception marker ("không", "chưa", "miễn", "trừ trường hợp"...) removes everything AFTER it in
   its sentence ("Tiền đặt cọc được hoàn trả, trừ trường hợp bồi thường thiệt hại" keeps "đặt cọc" and drops
   "bồi thường thiệt hại"; "không thu tiền đặt cọc" drops "đặt cọc").
3. The topic must also be mentioned by the semantic query, so the lexical phrase serves the same intent.
4. Priority = catalog order (more specific institutions first); within a topic, the preferred phrase first.
   Exactly one phrase is returned: AND-ing two topics ("đặt cọc" + "bồi thường") matches no chunk, which would
   silence the branch again.
No candidate -> ``None``; the caller then keeps the old behaviour (the semantic query for both branches).

Relevance of the phrase is not legal applicability and does not verify any source.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from app.services.contract_risk_presentation import title_end

FLAG_NAME = "LEGAL_RAG_SOURCE_GROUNDED_LEXICAL_ENABLED"
MAX_PHRASE_SYLLABLES = 4


def source_grounded_lexical_enabled() -> bool:
    """Default OFF: only an explicit truthy value turns the feature on."""
    return os.getenv(FLAG_NAME, "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class LexicalConcept:
    topic: str
    phrase: str


@dataclass(frozen=True)
class _Entry:
    topic: str
    phrases: tuple[str, ...]          # preferred first; every phrase is plain topic vocabulary
    query_pattern: re.Pattern          # how the semantic query mentions the topic


# Catalog order is the priority order. These are topic words, not legal identifiers.
DEFAULT_CATALOG: tuple[_Entry, ...] = (
    _Entry("deposit", ("đặt cọc", "tiền cọc"), re.compile(r"cọc", re.I)),
    _Entry("compensation", ("bồi thường thiệt hại", "bồi thường"), re.compile(r"bồi\s*thường|thiệt\s*hại", re.I)),
    _Entry("termination", ("chấm dứt hợp đồng", "chấm dứt"), re.compile(r"chấm\s*dứt", re.I)),
    _Entry("repair", ("sửa chữa", "hư hỏng"), re.compile(r"sửa\s*chữa|hư\s*hỏng|bảo\s*trì", re.I)),
    _Entry("electricity", ("tiền điện", "giá điện"), re.compile(r"tiền\s*điện|giá\s*điện|điện\s*năng", re.I)),
    _Entry("water", ("tiền nước", "giá nước"), re.compile(r"tiền\s*nước|giá\s*nước|nước\s*sinh\s*hoạt", re.I)),
    _Entry("privacy", ("vào phòng", "riêng tư"), re.compile(r"vào\s*phòng|riêng\s*tư|phá\s*kh[oó]a", re.I)),
)
_SENTENCE = re.compile(r"[^.;!?\n]+")
_NEGATION = re.compile(r"(?<!\w)(?:không|chưa|miễn|ngoại\s+trừ|trừ\s+trường\s+hợp|trừ\s+khi)(?!\w)", re.I)


def _find(phrase: str, text: str) -> list[int]:
    pattern = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, phrase.split())) + r"(?!\w)", re.I)
    return [m.start() for m in pattern.finditer(text)]


class LegalLexicalQueryBuilder:
    def __init__(self, catalog: tuple[_Entry, ...] = DEFAULT_CATALOG) -> None:
        for entry in catalog:
            if any(not 1 <= len(p.split()) <= MAX_PHRASE_SYLLABLES for p in entry.phrases):
                raise ValueError("lexical phrase length invalid")
        self.catalog = catalog

    def build(self, clause_source_text: str, semantic_query: str) -> LexicalConcept | None:
        """``clause_source_text`` must be the verified clause text (never a reference excerpt or a model answer)."""
        if not isinstance(clause_source_text, str) or not isinstance(semantic_query, str):
            return None
        body = clause_source_text[title_end(clause_source_text):]
        usable = [sentence[:negation.start()] if (negation := _NEGATION.search(sentence)) else sentence
                  for sentence in _SENTENCE.findall(body)]
        for entry in self.catalog:                                    # catalog order IS the priority
            if not entry.query_pattern.search(semantic_query):
                continue                                              # the query does not ask about this topic
            for phrase in entry.phrases:
                if any(_find(phrase, sentence) for sentence in usable):
                    return LexicalConcept(entry.topic, phrase)
        return None


def lexical_builder_from_env() -> LegalLexicalQueryBuilder | None:
    return LegalLexicalQueryBuilder() if source_grounded_lexical_enabled() else None
