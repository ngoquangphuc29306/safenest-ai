"""Legal-institution relevance of a reference passage for ONE contract (Cloud-4H). Pure functions, no I/O.

Term overlap says a passage *shares words* with a clause; it cannot tell "đặt cọc" (deposit, any asset) from "ký cược" (a deposit for a
lease of MOVABLE property), or a lessor's duty to repair from a SELLER's warranty repair. Both reached the Cloud-4G.2 report. This module
adds the two distinctions a reader would make first, and nothing more:

* the transaction a provision is written for (lease / lease-purchase / sale / gift / loan / …), read from the provision's own lead
  sentence, or from its article heading when the lead names none;
* movable vs immovable property, when the provision is explicitly restricted to movables ("tài sản là động sản").

It only ever DROPS a passage, and only when the contract's own title names its transaction/object. An unknown profile changes nothing.
It is a relevance rule for reference display, not a legal-applicability decision: a kept passage stays ``applicability=not_verified``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

Transaction = Literal["lease", "lease_purchase", "sale", "unknown"]
PropertyKind = Literal["immovable", "movable", "unknown"]

_LEASE_PURCHASE = re.compile(r"\bthuê\s+mua\b")
_FARM_LEASE = re.compile(r"\bthuê\s+khoán\b")
_LEASE = re.compile(r"\bthuê\b")
# Transactions other than a lease, named the way the codes name their parties or contracts.
_OTHER = {
    "sale": re.compile(r"\b(?:mua\s+bán|bên\s+bán|bên\s+mua|người\s+bán|người\s+mua|giá\s+bán)\b"),
    "gift": re.compile(r"\btặng\s+cho\b"),
    "loan": re.compile(r"\b(?:bên\s+cho\s+vay|bên\s+vay|hợp\s+đồng\s+vay)\b"),
    "exchange": re.compile(r"\btrao\s+đổi\s+tài\s+sản\b"),
    "borrowing": re.compile(r"\b(?:mượn\s+tài\s+sản|bên\s+mượn|bên\s+cho\s+mượn)\b"),
    "safekeeping": re.compile(r"\bgửi\s+giữ\b"),
    "carriage": re.compile(r"\bvận\s+chuyển\b"),
    "processing": re.compile(r"\bgia\s+công\b"),
    "mandate": re.compile(r"\bu[ỷỷ]\s*quyền\b"),
}
_MOVABLE_ONLY = re.compile(r"(?<!bất\s)động\s+sản")
_TITLE = re.compile(r"hợp\s+đồng\s+([^\n:]{1,80})")
_IMMOVABLE_WORDS = re.compile(r"\b(?:nhà|phòng|trọ|căn\s+hộ|mặt\s+bằng|bất\s+động\s+sản|đất|văn\s+phòng|nhà\s+xưởng|kho)\b")
_MOVABLE_WORDS = re.compile(r"\b(?:xe|ô\s+tô|xe\s+máy|máy\s+móc|thiết\s+bị)\b|(?<!bất\s)động\s+sản")
_HEADING_LINE = re.compile(r"^#{1,6}\s*")


@dataclass(frozen=True)
class ContractProfile:
    transaction: Transaction = "unknown"
    property_kind: PropertyKind = "unknown"


UNKNOWN = ContractProfile()


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).lower().split())


def contract_profile(preamble: str | None) -> ContractProfile:
    """From the contract's own title ("HỢP ĐỒNG THUÊ NHÀ TRỌ"…). Anything ambiguous stays unknown."""
    if not preamble:
        return UNKNOWN
    match = _TITLE.search(_norm(preamble))
    if match is None:
        return UNKNOWN
    title = match.group(1)
    if _LEASE_PURCHASE.search(title):
        transaction: Transaction = "lease_purchase"
    elif _FARM_LEASE.search(title):
        transaction = "unknown"
    elif _LEASE.search(title):
        transaction = "lease"
    elif re.search(r"\b(?:mua\s+bán|chuyển\s+nhượng)\b", title):
        transaction = "sale"
    else:
        transaction = "unknown"
    immovable, movable = bool(_IMMOVABLE_WORDS.search(title)), bool(_MOVABLE_WORDS.search(title))
    kind: PropertyKind = "immovable" if immovable and not movable else "movable" if movable and not immovable else "unknown"
    return ContractProfile(transaction, kind)


def named_transactions(text: str) -> set[str]:
    norm = _norm(text)
    found = {name for name, pattern in _OTHER.items() if pattern.search(norm)}
    if _LEASE_PURCHASE.search(norm):
        found.add("lease_purchase")
    if _FARM_LEASE.search(norm):
        found.add("farm_lease")
    rest = _FARM_LEASE.sub(" ", _LEASE_PURCHASE.sub(" ", norm))
    if _LEASE.search(rest):
        found.add("lease")
    return found


def lead_sentence(text: str) -> str:
    """The provision's first sentence (its subject and its transaction), without the markdown heading line."""
    lines = [line for line in text.splitlines() if line.strip() and not _HEADING_LINE.match(line)]
    body = " ".join(" ".join(lines).split())
    body = re.sub(r"^(?:\d{1,3}\.|[a-zđ]\))\s*", "", body)          # "1. …", "a) …": the numbering is not the sentence end
    cut = re.search(r"[.:](?:\s|$)", body)
    return body[: cut.start() if cut else 240][:240]


def institution_mismatch(profile: ContractProfile, heading: str | None, text: str) -> str | None:
    """``transaction_mismatch`` / ``object_mismatch`` / None. The lead sentence decides; the heading only when the lead names nothing."""
    lead = lead_sentence(text)
    if profile.transaction != "unknown":
        named = named_transactions(lead) or named_transactions(heading or "")
        if named and profile.transaction not in named:
            return "transaction_mismatch"
    if profile.property_kind == "immovable" and _MOVABLE_ONLY.search(_norm(f"{heading or ''} {lead}")):
        return "object_mismatch"
    return None
