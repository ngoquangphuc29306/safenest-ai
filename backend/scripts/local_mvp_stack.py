"""Owned, ephemeral FULL Supabase local stack. Never reads application .env or cloud keys."""

import json
import os
import re
import shutil
import socket
import subprocess
import tomllib
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

CONTEXT = "desktop-linux"
ENDPOINT = "npipe:////./pipe/dockerDesktopLinuxEngine"
EXCLUDED = "studio,realtime,edge-runtime,logflare,vector,supavisor,postgres-meta,mailpit,imgproxy"
MIGRATIONS = (
    "0001_listing_foundation.sql",
    "0002_contract_upload.sql",
    "0003_contract_extractions.sql",
    "0004_account_listing_api.sql",
    "0005_contract_review_lifecycle.sql",
    "0006_landlord_verification.sql",
    "0007_listing_media_archive.sql",
    "0008_bounded_listing_reads.sql",
    "0009_upload_recovery.sql",
    "0010_review_execution_barrier.sql",
    "0011_owner_media_identifiers.sql",
    "0012_listing_amenities_limit.sql",
    "0013_listing_coordinate_validation.sql",
    "0014_review_provenance.sql",
)
# The worker (post AI merge) records Gemini identity fields that only 0017 accepts; validate_sql runs its smoke too.
STACK_MIGRATIONS = (*MIGRATIONS, "0017_review_provenance_gemini_identity.sql", "0019_review_report_schema_v1_1.sql")


class LocalStackError(RuntimeError):
    """Carries only a safe phase identifier, never CLI/HTTP/provider content."""


def clean_environment():
    prefixes = (
        "SUPABASE_",
        "GEMINI_",
        "OPENAI_",
        "MVP_",
        "REVIEW_",
        "VERIFICATION_",
        "LISTING_MEDIA_",
        "AI_",
        "UPLOAD_WORKSPACE_",
        "EXECUTION_WORKSPACE_",
    )
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(prefixes)}
    env.update(
        DOCKER_CONTEXT=CONTEXT,
        DOCKER_HOST=ENDPOINT,
        DO_NOT_TRACK="1",
        SUPABASE_TELEMETRY_DISABLED="1",
        PYTHON_DOTENV_DISABLED="1",
        APP_ENV="development",
        NO_PROXY="127.0.0.1,localhost,::1",
    )
    return env


def configure_local_project(text: str, project: str) -> str:
    if not re.fullmatch(r"safenest-mvp-http-[0-9a-f]{12}", project):
        raise LocalStackError("invalid_project_id")
    text = re.sub(r"^project_id\s*=.*$", f'project_id = "{project}"', text, count=1, flags=re.M)

    def section(name, values):
        nonlocal text
        pattern = rf"(?ms)^\[{re.escape(name)}\]\s*\n(.*?)(?=^\[|\Z)"
        match = re.search(pattern, text)
        if match is None:
            raise LocalStackError("missing_config_section")
        body = match.group(1)
        for key, value in values.items():
            body, count = re.subn(
                rf"(?m)^{re.escape(key)}\s*=.*$", f"{key} = {value}", body, count=1
            )
            if count != 1:
                raise LocalStackError("missing_config_setting")
        text = text[: match.start(1)] + body + text[match.end(1) :]

    for name, values in {
        "api": {"port": "55321"},
        "db": {"port": "55322", "shadow_port": "55320"},
        "studio": {"enabled": "false", "port": "55323"},
        "local_smtp": {"enabled": "false", "port": "55324"},
        "db.pooler": {"enabled": "false", "port": "55329"},
        "analytics": {"enabled": "false", "port": "55327"},
        "edge_runtime": {"enabled": "false"},
        "realtime": {"enabled": "false"},
        "db.seed": {"enabled": "false"},
    }.items():
        section(name, values)
    parsed = tomllib.loads(text)
    if (
        parsed["project_id"] != project
        or parsed["api"]["port"] != 55321
        or parsed["db"]["port"] != 55322
    ):
        raise LocalStackError("unsafe_project_configuration")
    return text


PORTS = (55320, 55321, 55322)  # shadow DB, API, DB: the ports configure_local_project assigns
PROJECT_PATTERN = re.compile(r"safenest-mvp-http-[0-9a-f]{12}")
_SECRET_PATTERNS = (
    re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"),  # JWT (anon / service_role / user tokens)
    re.compile(r"sb_(?:secret|publishable)_[A-Za-z0-9_-]+"),
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),  # Google API key
    re.compile(r"(?i)\b(?:postgres(?:ql)?|https?)://[^\s'\"]+"),  # connection strings and URLs (may embed credentials)
    re.compile(r"(?i)\bbearer\s+\S+"),
    re.compile(r"(?i)\b(?:api[_-]?key|secret|password|token|jwt|key)\b\s*[=:]\s*\S+"),
    re.compile(r"[A-Za-z0-9+/_=-]{40,}"),  # any other long opaque string
)


def redact(text: str) -> str:
    """Removes anything that looks like a key, token, URL or connection string from diagnostic text."""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("<redacted>", text)
    return text


def busy_ports(ports=PORTS) -> list[int]:
    busy = []
    for port in ports:
        with socket.socket() as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                busy.append(port)
    return busy


class LocalMvpStack:
    def __init__(self, backend: Path):
        self.backend = backend.resolve()
        self.project = "safenest-mvp-http-" + uuid4().hex[:12]
        self.root = self.backend / "tmp" / self.project
        self.db_container = "supabase_db_" + self.project
        self.env = clean_environment()
        self.started = False
        self.stage = "init"
        self.last_failure: dict | None = None

    def _record_failure(self, args, returncode, stderr):
        """Safe diagnostics only: command label, exit code and the redacted tail of stderr (never stdout, which holds local keys)."""
        label = " ".join([Path(str(args[0])).stem, *[a for a in args[1:4] if re.fullmatch(r"[a-z][a-z-]*", str(a))]])
        tail = [redact(line)[:240] for line in (stderr or "").strip().splitlines()[-12:]]
        self.last_failure = {"stage": self.stage, "command": label, "exit_code": returncode, "stderr_tail": tail}

    def orphans(self) -> list[str]:
        """Stacks of this runner's naming scheme that are present now (never the current project)."""
        names = self.docker("ps", "-a", "--filter", "name=supabase_db_safenest-mvp-http-", "--format", "{{.Names}}")
        found = {n.removeprefix("supabase_db_") for n in names.split() if PROJECT_PATTERN.fullmatch(n.removeprefix("supabase_db_"))}
        return sorted(found - {self.project})

    def cleanup_orphan(self, project: str) -> None:
        """Stops and removes ONE earlier stack of this runner, only with evidence it is ours: the name pattern, a project directory under
        backend/tmp and a config.toml naming exactly that project. Nothing else is touched."""
        root = (self.backend / "tmp" / project).resolve()
        config = root / "supabase/config.toml"
        if (not PROJECT_PATTERN.fullmatch(project) or root.parent != (self.backend / "tmp").resolve() or not config.is_file()
                or tomllib.loads(config.read_text(encoding="utf-8")).get("project_id") != project):
            raise LocalStackError("orphan_not_provably_ours")
        self.run(["supabase", "stop", "--workdir", str(root), "--no-backup"], timeout=180)
        if self.docker("ps", "-a", "--filter", "name=" + project, "--format", "{{.Names}}").strip():
            raise LocalStackError("orphan_cleanup_incomplete")
        shutil.rmtree(root)

    def run(self, args, *, input=None, timeout=120):
        # Captured stdout can contain LOCAL ephemeral keys. It is NEVER printed or saved.
        result = subprocess.run(
            args,
            input=input,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            env=self.env,
            cwd=self.backend,
            timeout=timeout,
            check=False,
        )
        if result.returncode:
            self._record_failure(args, result.returncode, result.stderr)
            # psql SQLSTATE verbosity is safe to classify; never expose its statement/body.
            match = re.search(r"ERROR:\s+([0-9A-Z]{5})\s*(?:\n|$)", result.stderr)
            suffix = "_sqlstate_" + match.group(1) if match else ""
            line = re.search(r"psql:[^\r\n]*:([0-9]+): ERROR:", result.stderr)
            if line:
                suffix += "_line_" + line.group(1)
            raise LocalStackError("local_command_failed" + suffix)
        return result.stdout

    def docker(self, *args, **kw):
        return self.run(["docker", "--context", CONTEXT, *args], **kw)

    def start(self):
        self.stage = "docker_preflight"
        endpoint = self.run(
            ["docker", "context", "inspect", CONTEXT, "--format", "{{.Endpoints.docker.Host}}"]
        ).strip()
        if endpoint != ENDPOINT:
            raise LocalStackError("nonlocal_docker_endpoint")
        # Do not create a project directory when Desktop's engine/socket is unavailable.
        try:
            self.docker("info", "--format", "{{.ServerVersion}}")
        except LocalStackError:
            raise LocalStackError("local_engine_unavailable") from None
        self.stage = "port_preflight"
        busy = busy_ports()
        if busy:
            # A running stack of an earlier attempt keeps these ports; report it instead of failing inside `supabase start`.
            self.last_failure = {"stage": self.stage, "busy_ports": busy, "earlier_stacks_of_this_runner": self.orphans()}
            raise LocalStackError("ports_in_use")
        # mkdir must fail if a path already exists: never reuse another project's state.
        self.stage = "supabase_init"
        self.root.mkdir(parents=True, exist_ok=False)
        self.run(["supabase", "init", "--workdir", str(self.root)])
        config = self.root / "supabase/config.toml"
        config.write_text(
            configure_local_project(config.read_text(encoding="utf-8"), self.project),
            encoding="utf-8",
        )
        if (self.root / "supabase/.temp/project-ref").exists():
            raise LocalStackError("linked_project_refused")
        # The project id/ports are ours even if start fails partially; finally must stop it.
        self.started = True
        self.stage = "supabase_start"
        self.run(
            ["supabase", "start", "--workdir", str(self.root), "--exclude", EXCLUDED], timeout=480
        )
        self.stage = "container_identity"
        name = self.docker("inspect", self.db_container, "--format", "{{.Name}}").strip()
        if name != "/" + self.db_container:
            raise LocalStackError("container_identity_mismatch")
        return self

    def sql(self, statement: str):
        return self.docker(
            "exec",
            "-i",
            self.db_container,
            "psql",
            "-X",
            "-q",
            "-At",
            "-U",
            "postgres",
            "--dbname",
            "postgres",
            "--set",
            "ON_ERROR_STOP=1",
            "--set", "VERBOSITY=sqlstate",
            "--file",
            "-",
            input=statement,
        )

    def apply_migrations(self, migrations=None):
        """``migrations``: an ordered prefix of STACK_MIGRATIONS (upgrade tests apply the rest later)."""
        migrations = STACK_MIGRATIONS if migrations is None else tuple(migrations)
        if migrations != STACK_MIGRATIONS[:len(migrations)]:
            raise LocalStackError("migrations_not_a_prefix")
        rows = self.sql(
            "SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace AND relname IN ('profiles','contracts','listings');"
        )
        if rows.strip() != "0":
            raise LocalStackError("fresh_stack_required")
        for name in migrations:
            try:
                self.sql((self.backend / "migrations" / name).read_text(encoding="utf-8"))
            except LocalStackError as exc:
                raise LocalStackError("migration_" + Path(name).stem + "_" + str(exc)) from None

    def validate_sql(self):
        """Execute the original bootstrap and rollback smokes in a second NEW local DB."""
        from scripts.local_amenities_upgrade import run_upgrade_checks
        from scripts.local_provenance_upgrade import run_provenance_upgrade_checks

        # Separate committed synthetic fixtures test upgrading existing valid/invalid
        # snapshots, not just migration onto an empty database. Both owned DBs are removed.
        run_upgrade_checks(self, MIGRATIONS[:MIGRATIONS.index("0012_listing_amenities_limit.sql")])
        run_provenance_upgrade_checks(self, MIGRATIONS[:MIGRATIONS.index("0014_review_provenance.sql")])
        database = "safenest_mvp_validation_" + uuid4().hex
        self.docker(
            "exec",
            self.db_container,
            "createdb",
            "-U",
            "postgres",
            "--template",
            "template0",
            database,
        )
        files = [self.backend / "migrations/tests/bootstrap_minimal_supabase.sql"]
        # Historical smoke tests run at their schema version. Protocol v2 deliberately
        # revokes v1 claims; never rewrite old migrations/tests to conceal that boundary.
        for name in STACK_MIGRATIONS:
            files.append(self.backend / "migrations" / name)
            smoke = self.backend / "migrations/tests" / name.replace(".sql", "_smoke.sql")
            if smoke.exists():
                files.append(smoke)
        files += [
            self.backend / "migrations/drafts/0003_legal_vector_corpus.sql",
            self.backend / "migrations/tests/0003_legal_vector_corpus_smoke.sql",
        ]
        for file in files:
            try:
                self._validate_sql_file(database, file)
            except LocalStackError as exc:
                raise LocalStackError("validation_" + file.stem + "_" + str(exc)) from None
        return len(files)

    def _validate_sql_file(self, database, file):
        self.docker(
                "exec",
                "-i",
                self.db_container,
                "psql",
                "-X",
                "-q",
                "-At",
                "-U",
                "postgres",
                "--dbname",
                database,
                "--set",
                "ON_ERROR_STOP=1",
                "--set", "VERBOSITY=sqlstate",
                "--command",
                "SET safenest.test_environment='disposable_local';",
                "--file",
                "-",
                input=file.read_text(encoding="utf-8"),
            )

    def credentials(self):
        data = json.loads(
            self.run(["supabase", "status", "--workdir", str(self.root), "-o", "json"])
        )
        # Current CLI uses API_URL / ANON_KEY / SERVICE_ROLE_KEY. Never dump data on failure.
        url = data.get("API_URL")
        anon = data.get("ANON_KEY")
        service = data.get("SERVICE_ROLE_KEY")
        if not all(isinstance(x, str) and x for x in (url, anon, service)):
            raise LocalStackError("local_status_schema_mismatch")
        target = urlsplit(url)
        if (
            target.scheme != "http"
            or target.hostname != "127.0.0.1"
            or target.port != 55321
            or target.username
            or target.password
            or target.path not in {"", "/"}
            or target.query
            or target.fragment
        ):
            raise LocalStackError("nonlocal_api_refused")
        return url, anon, service

    def close(self):
        resolved = self.root.resolve()
        if (
            resolved.parent != (self.backend / "tmp").resolve()
            or resolved.name != self.project
            or not re.fullmatch(r"safenest-mvp-http-[0-9a-f]{12}", self.project)
            or self.db_container != "supabase_db_" + self.project
        ):
            raise LocalStackError("unsafe_cleanup_target")
        if self.started:
            # Never --all: scope stop/removal to the exact newly-created project.
            self.run(["supabase", "stop", "--workdir", str(self.root), "--no-backup"], timeout=180)
            self.started = False
            remaining = self.docker(
                "ps", "-a", "--filter", "name=" + self.project, "--format", "{{.Names}}"
            )
            if remaining.strip():
                raise LocalStackError("owned_stack_cleanup_incomplete")
        if resolved.exists():
            shutil.rmtree(resolved)
