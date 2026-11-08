"""Guards the legacy held-out file that serves as evidence of three known false acceptances.

`test_legal_reasoning_risk_heldout.py` was used once to find defects in the old
validator. Its three failing cases are reported in the "legacy diagnostics" part of the
quality gate (expected: 3 failed, 7 passed). This test only guarantees the file itself
is not edited; it does not assert anything about the validator.
"""

import hashlib
from pathlib import Path

LEGACY_HELDOUT_SHA256 = "d0c6f5b412a29d527a929388377dc0ca6b9b2dcb6f141bc9a78c0f43d1b3a43f"


def test_legacy_heldout_evidence_file_is_unchanged():
    path = Path(__file__).with_name("test_legal_reasoning_risk_heldout.py")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == LEGACY_HELDOUT_SHA256
