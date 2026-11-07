"""Disposable local integration fixture: pause a REAL worker; never a production entrypoint."""

import argparse
import sys
from pathlib import Path

from supabase import ClientOptions, create_client

from app.core.review_config import ReviewSettings
from app.integrations.ai.adapter import MockAIAdapter
from app.integrations.supabase.contract_storage import ContractStorage
from app.repositories.reviews import ReviewRepository
from app.workers.contracts import ContractWorker
from scripts.recover_pending_uploads import local_configuration


def pause():
    print("READY", flush=True)
    if sys.stdin.readline().strip() != "resume":
        raise RuntimeError("Local fixture resume not authorized")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--boundary",
        choices=["before_download", "during_download", "after_download"],
        required=True,
    )
    args = parser.parse_args()
    try:
        url, key, _ = local_configuration(55321)
        client = create_client(
            url, key, options=ClientOptions(auto_refresh_token=False, persist_session=False)
        )

        class PausedStorage(ContractStorage):
            def ensure_private(self):
                super().ensure_private()
                if args.boundary == "before_download":
                    pause()

            def download(self, path, size):
                data = super().download(path, size)
                if args.boundary == "during_download":
                    pause()
                return data

        class PausedMock(MockAIAdapter):
            def analyze(self, context, *, regeneration=False):
                if args.boundary == "after_download":
                    pause()
                    # Simulates an old live provider resuming AFTER cancellation. The DB
                    # must still hold deletion pending until this file is actually removed.
                    (Path(context.work_dir) / "late-synthetic-scratch").write_bytes(b"[DEMO]")
                return super().analyze(context, regeneration=regeneration)

        worker = ContractWorker(
            ReviewRepository(client),
            PausedStorage(client),
            PausedMock(),
            ReviewSettings.from_env(),
            bounded=False,
        )
        if not worker.review_once():
            return 2
        print("DONE", flush=True)
        return 0
    except Exception:
        print("FAIL local worker fault fixture; provider details suppressed", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
