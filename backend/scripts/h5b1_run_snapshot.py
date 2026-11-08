"""Phase III-H5-B.1a: run a read-only snapshot SQL file against the LOCAL restore container with a pinned session.

    python -m scripts.h5b1_run_snapshot <snapshot.sql> <out.json> [--container h5b1-restore-db]

Why this exists (H5-B.1 Stage 0): ``pg_get_indexdef`` / ``pg_get_constraintdef`` render ``vector_cosine_ops`` and ``vector_norm``
with or without the ``extensions.`` prefix depending on the session search_path, so two runs of the same SQL on the same data
can hash differently. This runner never leaves that to the connection defaults: it switches to the read-only platform role,
sets ``search_path`` to ``"$user", public`` (what a login of that role gets, because it has no search_path setting) and
read-only transactions, ASKS the server for the effective search_path and refuses to write the result unless it is exactly that.

Local only: the container must be the restore container named below. Nothing here reaches Supabase Cloud or any other container.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ALLOWED_CONTAINER = "h5b1-restore-db"
EXPECTED_SEARCH_PATH = '"$user", public'
PREAMBLE = (
    "SET ROLE supabase_read_only_user;\n"
    'SET search_path TO "$user", public;\n'
    "SET default_transaction_read_only = on;\n"
    "SHOW search_path;\n"
)


class SnapshotError(RuntimeError):
    pass


def build_input(sql_text: str) -> str:
    return PREAMBLE + sql_text


def parse_output(stdout: str) -> dict:
    lines = [line for line in stdout.splitlines() if line.strip()]
    if len(lines) < 2:
        raise SnapshotError("the server returned no snapshot row")
    if lines[0].strip() != EXPECTED_SEARCH_PATH:
        raise SnapshotError("the effective search_path is not the pinned one; refusing to use this result")
    try:
        return json.loads("\n".join(lines[1:]))
    except json.JSONDecodeError:
        raise SnapshotError("the snapshot row is not valid JSON") from None


def run(sql_file: Path, container: str = ALLOWED_CONTAINER) -> dict:
    if container != ALLOWED_CONTAINER:
        raise SnapshotError(f"only the {ALLOWED_CONTAINER} container may be used")
    sql_text = Path(sql_file).read_text(encoding="utf-8")
    result = subprocess.run(
        ["docker", "exec", "-i", container, "psql", "-U", "supabase_admin", "-d", "postgres", "-X", "-A", "-t", "-q",
         "-v", "ON_ERROR_STOP=1"],
        input=build_input(sql_text), capture_output=True, text=True, encoding="utf-8", timeout=300)
    if result.returncode != 0:
        raise SnapshotError(f"psql failed with exit code {result.returncode}")
    return parse_output(result.stdout)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    container = ALLOWED_CONTAINER
    if "--container" in argv:
        index = argv.index("--container")
        container, argv = argv[index + 1], argv[:index] + argv[index + 2:]
    if len(argv) != 2:
        print(__doc__)
        return 2
    try:
        snapshot = run(Path(argv[0]), container)
    except SnapshotError as error:
        print(f"Refused: {error}")
        return 2
    Path(argv[1]).write_text(json.dumps(snapshot, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {len(snapshot)} keys (search_path {EXPECTED_SEARCH_PATH}, read-only role)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
