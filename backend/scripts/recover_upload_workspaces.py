"""Filesystem-only upload recovery. No dotenv, database, retention or remote calls."""

import argparse
import json

from app.workers.journal_workspaces import recover_journals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Remove recognized inactive scratch only")
    args = parser.parse_args()
    try:
        counts = recover_journals("upload", apply=args.apply)
        print(json.dumps(counts))
        return 1 if counts["failed"] or counts["unrecognized"] else 0
    except Exception:
        parser.exit(1, "Workspace recovery failed; no database outcome inferred.\n")


if __name__ == "__main__":
    raise SystemExit(main())
