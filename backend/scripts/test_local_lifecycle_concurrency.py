"""Opt-in, multi-session PostgreSQL test. Clones ONLY our empty local validation database.

No SDK keys or network DSN. Existing database is read as a template, never modified.
Concurrent fixtures commit only inside a new owned clone, which is dropped in finally.
"""

import argparse
import hashlib
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from uuid import UUID, uuid4

DOCKER = ["docker", "--context", "desktop-linux"]
CONTAINER = "supabase_db_safenest-vector-scratch"


class LocalCommandError(RuntimeError):
    def __init__(self, result):
        match = re.search(r"(?:ERROR|FATAL):\s+([0-9A-Z]{5})\b", result.stderr)
        self.sqlstate = match[1] if match else None
        self.exit_code = result.returncode
        super().__init__("local_command_failed")


def validate_target(name: str) -> str:
    if not re.fullmatch(r"safenest_mvp_validation_[a-z0-9_]{1,35}", name) or len(name) > 63:
        raise ValueError("Expected an explicitly named local validation database")
    return name


def command(arguments: list[str], *, timeout=30) -> str:
    result = subprocess.run(
        arguments, capture_output=True, text=True, encoding="utf-8", timeout=timeout
    )
    if result.returncode:
        # Provider/stderr/query contents are deliberately not printed.
        raise LocalCommandError(result)
    return result.stdout.strip()


def psql_args(database: str) -> list[str]:
    return DOCKER + [
        "exec",
        "-i",
        CONTAINER,
        "psql",
        "-X",
        "-qAt",
        "-U",
        "postgres",
        "--dbname",
        database,
        "--set",
        "ON_ERROR_STOP=1",
        "--set",
        "VERBOSITY=sqlstate",
    ]


def sql(database: str, statement: str, *, service=False) -> str:
    prefix = "SET statement_timeout='10s'; SET lock_timeout='8s'; "
    if service:
        prefix += "SET ROLE service_role; "
    return command(psql_args(database) + ["--command", prefix + statement])


def opened_transaction(database: str, statement: str):
    process = subprocess.Popen(
        psql_args(database) + ["--file", "-"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    process.stdin.write("BEGIN; SET LOCAL ROLE service_role; " + statement + "\n")
    process.stdin.flush()
    line = process.stdout.readline().strip()
    if not line:
        process.communicate(timeout=10)
        raise RuntimeError("Local transaction failed")
    return process, json.loads(line)


def close_transaction(process, *, commit=False):
    if process.poll() is None:
        process.stdin.write(("COMMIT;" if commit else "ROLLBACK;") + "\n\\q\n")
        process.stdin.flush()
        process.communicate(timeout=15)
    if commit and process.returncode:
        raise RuntimeError("Local commit failed")


def wait_for_lock(database: str):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        count = sql(
            database,
            f"SELECT count(*) FROM pg_stat_activity WHERE datname='{database}' AND wait_event_type='Lock';",
        )
        if int(count) > 0:
            return
    raise RuntimeError("Expected overlapping transactions did not block")


def run(database: str):
    validate_target(database)
    endpoint = command(
        ["docker", "context", "inspect", "desktop-linux", "--format", "{{.Endpoints.docker.Host}}"]
    )
    if endpoint != "npipe:////./pipe/dockerDesktopLinuxEngine":
        raise RuntimeError("Expected local Docker named pipe")
    count = sql(
        database,
        "SELECT (SELECT count(*) FROM auth.users)+(SELECT count(*) FROM public.contracts)+(SELECT count(*) FROM public.contract_reviews);",
    )
    if count != "0":
        raise RuntimeError("Empty disposable validation source required")
    clone = "safenest_mvp_cc_" + uuid4().hex[:12]
    created = False
    sessions = []
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        command(
            DOCKER
            + [
                "exec",
                CONTAINER,
                "createdb",
                "-U",
                "postgres",
                "--template",
                database,
                "--owner",
                "postgres",
                clone,
            ]
        )
        created = True
        actor = str(uuid4())
        contract = str(uuid4())
        sql(
            clone,
            f"INSERT INTO auth.users(id) VALUES ('{actor}'); INSERT INTO public.contracts(id,owner_id,storage_path,original_filename,detected_content_type,size_bytes) VALUES ('{contract}','{actor}','{actor}/{contract}/source.jpg','[DEMO] concurrency.jpg','image/jpeg',1); UPDATE public.contracts SET upload_status='ready' WHERE id='{contract}';",
        )
        key = hashlib.sha256(b"synthetic-concurrent-key").hexdigest()
        fingerprint = hashlib.sha256(b"synthetic-operation").hexdigest()
        create = f"SELECT public.create_contract_review('{actor}','{contract}','{key}','{fingerprint}','demo',3);"
        first, accepted = opened_transaction(clone, create)
        sessions.append(first)
        future = pool.submit(sql, clone, create, service=True)
        wait_for_lock(clone)
        close_transaction(first, commit=True)
        replay = json.loads(future.result(timeout=20))
        assert accepted["created"] is True and replay["created"] is False
        assert accepted["review"]["review_id"] == replay["review"]["review_id"]
        assert sql(clone, "SELECT count(*) FROM public.contract_reviews;") == "1"
        print("PASS overlapping idempotency: one review/job, replay same ID")

        holder, task = opened_transaction(
            clone, f"SELECT public.claim_review_job_v2('{uuid4()}',180);"
        )
        sessions.append(holder)
        assert (
            sql(clone, f"SELECT public.claim_review_job_v2('{uuid4()}',180);", service=True) == ""
        )
        close_transaction(holder, commit=True)
        assert (
            sql(clone, f"SELECT public.claim_review_job_v2('{uuid4()}',180);", service=True) == ""
        )
        print("PASS concurrent claim: SKIP LOCKED prevents second worker")

        sql(
            clone,
            f"UPDATE public.review_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id='{task['job_id']}';",
        )
        reclaimed = json.loads(
            sql(clone, f"SELECT public.claim_review_job_v2('{uuid4()}',180);", service=True)
        )
        assert reclaimed["lease_token"] != task["lease_token"]
        execution, host = str(uuid4()), str(uuid4())
        assert (
            sql(
                clone,
                f"SELECT public.activate_review_execution('{execution}','{reclaimed['job_id']}','{reclaimed['lease_token']}','{host}');",
                service=True,
            )
            == "t"
        )
        stale = f"SELECT public.finish_review_job('{task['job_id']}','{task['lease_token']}','failed','PIPELINE_ERROR',NULL);"
        assert sql(clone, stale, service=True) == "f"
        print("PASS expired lease recovery and stale-token rejection")

        deleter, deletion_id = opened_transaction(
            clone, f"SELECT to_jsonb(public.request_contract_deletion('{actor}','{contract}'));"
        )
        sessions.append(deleter)
        finish = f"SELECT public.finish_review_job('{reclaimed['job_id']}','{reclaimed['lease_token']}','failed','PIPELINE_ERROR',NULL);"
        completion = pool.submit(sql, clone, finish, service=True)
        wait_for_lock(clone)
        close_transaction(deleter, commit=True)
        assert completion.result(timeout=20) == "f"
        assert (
            sql(
                clone,
                f"SELECT result_json IS NULL FROM public.contract_reviews WHERE contract_id='{contract}';",
            )
            == "t"
        )
        print("PASS delete-versus-finish race: acceptance fences late worker")
        assert (
            sql(
                clone,
                f"SELECT public.release_review_execution('{execution}','{reclaimed['lease_token']}','{host}','{reclaimed['job_id']}','{contract}');",
                service=True,
            )
            == "t"
        )
        assert UUID(deletion_id)
    finally:
        for process in sessions:
            close_transaction(process)
        pool.shutdown(wait=True, cancel_futures=True)
        if created:
            assert re.fullmatch(r"safenest_mvp_cc_[0-9a-f]{12}", clone) and clone != database
            command(DOCKER + ["exec", CONTAINER, "dropdb", "-U", "postgres", clone])
            assert (
                sql(database, f"SELECT count(*) FROM pg_database WHERE datname='{clone}';") == "0"
            )
            print("PASS owned clone removed; no concurrent fixtures retained")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument(
        "--run",
        action="store_true",
        required=True,
        help="Confirm disposable LOCAL validation scope",
    )
    args = parser.parse_args()
    try:
        run(args.database)
        return 0
    except Exception as exc:
        if isinstance(exc, LocalCommandError):
            print(
                "Local concurrency check failed:",
                type(exc).__name__,
                "exit_code",
                exc.exit_code,
                "sqlstate",
                exc.sqlstate,
            )
        else:
            print("Local concurrency check failed:", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
