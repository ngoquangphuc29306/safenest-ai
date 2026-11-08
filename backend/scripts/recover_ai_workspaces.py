"""Local scratch recovery only. No config, credentials, SDK, or network access."""

import argparse

from app.workers.workspaces import recover_workspaces


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect stale inactive AI scratch; dry run by default"
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Remove only eligible workspaces, older than 2h, with both OS locks free",
    )
    args = parser.parse_args()
    try:
        counts = recover_workspaces(apply=args.apply)
        print(
            "Local workspace recovery: "
            + ", ".join(f"{key}={value}" for key, value in counts.items())
        )
        return 0
    except Exception:
        print("Local workspace recovery failed; no private details are displayed.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
