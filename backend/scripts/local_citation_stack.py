"""Owned B3 services in an internal network, all using ONE guarded named database.

No CLI start/reset, image pull, existing stack, cloud target or dotenv. A loopback
test gateway relays real HTTP through curl inside our PostgreSQL container because
Docker Desktop 29 does not publish ports on the internal network used here.
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from scripts.local_mvp_stack import CONTEXT, ENDPOINT, MIGRATIONS, clean_environment

IMAGES = {
    "db": "public.ecr.aws/supabase/postgres:17.11.0.006",
    "auth": "public.ecr.aws/supabase/gotrue:v2.197.0",
    "rest": "public.ecr.aws/supabase/postgrest:v16.5",
    "storage": "public.ecr.aws/supabase/storage-api:v1.84.19",
}
ROUTES = {"/auth/v1": ("auth", 9999), "/rest/v1": ("rest", 3000), "/storage/v1": ("storage", 5000)}
MAX_HTTP_BYTES = 24 * 1024 * 1024
HOP_HEADERS = {
    "connection",
    "transfer-encoding",
    "content-length",
    "keep-alive",
    "proxy-connection",
}
RELAY = (
    "IFS= read -r c; IFS= read -r b; "
    'curl --silent --show-error --include --max-time 10 --noproxy "*" --proto "=http" '
    '--config <(printf %s "$c" | base64 -d) --data-binary @- '
    '< <(printf %s "$b" | base64 -d)'
)


class B3StackError(RuntimeError):
    """A fixed safe phase only; no CLI output, SQL, credentials or response bodies."""


def synthetic_token(secret, role):
    def encode(value):
        return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).rstrip(
            b"="
        )

    message = (
        encode({"alg": "HS256", "typ": "JWT"})
        + b"."
        + encode({"role": role, "iss": "supabase", "exp": int(time.time()) + 3600})
    )
    signature = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), message, hashlib.sha256).digest()
    ).rstrip(b"=")
    return (message + b"." + signature).decode()


def relay_target(path):
    """Only fixed service origins; an HTTP caller cannot choose a host/command."""
    if not path.startswith("/") or any(c in path for c in "\r\n\x00\\"):
        raise B3StackError("invalid_gateway_path")
    parsed = urlsplit(path)
    if parsed.scheme or parsed.netloc or parsed.fragment:
        raise B3StackError("invalid_gateway_path")
    for prefix, (host, port) in ROUTES.items():
        if parsed.path == prefix or parsed.path.startswith(prefix + "/"):
            suffix = parsed.path[len(prefix) :] or "/"
            return f"http://{host}:{port}{suffix}" + ("?" + parsed.query if parsed.query else "")
    raise B3StackError("unknown_gateway_route")


def relay_frame(method, target, headers, body):
    if (
        method not in {"GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"}
        or len(body) > MAX_HTTP_BYTES
    ):
        raise B3StackError("invalid_gateway_request")
    parsed = urlsplit(target)
    if (
        parsed.scheme != "http"
        or (parsed.hostname, parsed.port) not in set(ROUTES.values())
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise B3StackError("invalid_relay_origin")
    config = (
        "url = "
        + json.dumps(target)
        + "\nrequest = "
        + json.dumps(method)
        + '\nheader = "Expect:"\n'
    )
    for key, value in headers.items():
        if any(c in key + value for c in "\r\n\x00"):
            raise B3StackError("invalid_gateway_header")
        if key.lower() not in HOP_HEADERS | {"host", "accept-encoding"}:
            config += "header = " + json.dumps(key + ": " + value) + "\n"
    config += 'header = "Accept-Encoding: identity"\n'
    # Keys/passwords/body travel in stdin pipes, never argv or files.
    return base64.b64encode(config.encode()) + b"\n" + base64.b64encode(body) + b"\n"


def relay_response(raw):
    while True:
        head, body = raw.split(b"\r\n\r\n", 1)
        lines = head.split(b"\r\n")
        status = int(lines[0].split(b" ")[1])
        if status >= 200:
            break
        raw = body
    headers = []
    for line in lines[1:]:
        key, value = line.decode("latin1").split(":", 1)
        if key.lower() not in HOP_HEADERS:
            headers.append((key, value.strip()))
    return status, headers, body


class LocalCitationStack:
    def __init__(self, backend: Path):
        self.backend = backend.resolve()
        self.project = "safenest-b3-" + uuid4().hex
        self.database = "safenest_mvp_validation_" + uuid4().hex
        self.root = self.backend / "tmp" / self.project
        self.env = {
            k: v for k, v in clean_environment().items() if not k.upper().endswith("_PROXY")
        }
        self.env["NO_PROXY"] = "127.0.0.1,localhost,::1"
        self.network = None
        self.containers = {}
        self.image_ids = {}
        self.server = None
        self.server_thread = None
        self.secret = secrets.token_urlsafe(48)
        self.password = secrets.token_hex(24)
        self.anon = synthetic_token(self.secret, "anon")
        self.service = synthetic_token(self.secret, "service_role")
        self.original_containers = set()

    def command(self, args, *, input=None, env=None, timeout=90):
        try:
            result = subprocess.run(
                args, input=input, capture_output=True, env=env or self.env, timeout=timeout
            )
        except (OSError, subprocess.TimeoutExpired):
            raise B3StackError("local_command_unavailable") from None
        if result.returncode:
            raise B3StackError("local_command_failed")
        return result.stdout

    def docker(self, *args, **kwargs):
        return self.command(["docker", "--context", CONTEXT, *args], **kwargs)

    def inspect_network(self):
        meta = json.loads(self.docker("network", "inspect", self.network))[0]
        if (
            meta["Name"] != self.project
            or meta["Labels"].get("safenest.b3") != self.project
            or not meta["Internal"]
        ):
            raise B3StackError("unsafe_network")
        return meta

    def inspect_container(self, suffix):
        meta = json.loads(self.docker("inspect", self.containers[suffix]))[0]
        if (
            meta["Name"] != "/" + self.project + "-" + suffix
            or meta["Config"]["Labels"].get("safenest.b3") != self.project
            or meta["Image"] != self.image_ids[suffix]
            or meta["Mounts"]
            or meta["HostConfig"]["PortBindings"]
            or set(meta["NetworkSettings"]["Networks"]) != {self.project}
        ):
            raise B3StackError("unsafe_container")
        return meta

    def create(self, suffix, variables=None, extra=(), arguments=()):
        env = self.env | {k: str(v) for k, v in (variables or {}).items()}
        args = [
            "create",
            "--pull",
            "never",
            "--name",
            self.project + "-" + suffix,
            "--label",
            "safenest.b3=" + self.project,
            "--network",
            self.network,
            "--network-alias",
            suffix,
        ]
        for name in variables or {}:
            args += ["-e", name]
        cid = self.docker(*args, *extra, IMAGES[suffix], *arguments, env=env).decode().strip()
        self.containers[suffix] = cid
        self.inspect_container(suffix)
        self.docker("start", cid)

    def sql(self, statement, *, database=None):
        target = database or self.database
        if target != self.database and target != "postgres":
            raise B3StackError("unsafe_database")
        if not re.fullmatch(r"safenest_mvp_validation_[0-9a-f]{32}", self.database):
            raise B3StackError("unsafe_database")
        self.inspect_container("db")
        return (
            self.docker(
                "exec",
                "-i",
                self.containers["db"],
                "psql",
                "-h",
                "/tmp",
                "-X",
                "-q",
                "-At",
                "-U",
                "postgres",
                "-d",
                target,
                "-v",
                "ON_ERROR_STOP=1",
                "-v",
                "VERBOSITY=sqlstate",
                "-f",
                "-",
                input=statement.encode(),
            )
            .decode()
            .strip()
        )

    def relay(self, method, path, headers, body):
        self.inspect_container("db")
        self.inspect_network()
        frame = relay_frame(method, relay_target(path), headers, body)
        raw = self.docker(
            "exec", "-i", self.containers["db"], "/bin/bash", "-c", RELAY, input=frame, timeout=15
        )
        try:
            return relay_response(raw)
        except (ValueError, IndexError):
            raise B3StackError("malformed_relay_response") from None

    def gateway(self):
        stack = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def handle_request(self):
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= size <= MAX_HTTP_BYTES or self.headers.get("Transfer-Encoding"):
                        raise B3StackError("invalid_gateway_size")
                    self.connection.settimeout(20)
                    body = self.rfile.read(size)
                    if len(body) != size:
                        raise B3StackError("incomplete_gateway_body")
                    status, headers, data = stack.relay(
                        self.command, self.path, dict(self.headers), body
                    )
                except (B3StackError, ValueError, OSError):
                    status, headers, data = (
                        503,
                        [("Content-Type", "application/json")],
                        b'{"message":"Local test relay unavailable"}',
                    )
                try:
                    self.send_response(status)
                    for key, value in headers:
                        self.send_header(key, value)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = do_OPTIONS = handle_request

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()
        self.url = "http://127.0.0.1:" + str(self.server.server_port)

    def wait(self, path):
        import httpx

        deadline = time.monotonic() + 60
        with httpx.Client(trust_env=False, timeout=15) as http:
            while time.monotonic() < deadline:
                if http.get(self.url + path).status_code == 200:
                    return
                time.sleep(0.1)
        raise B3StackError("service_not_ready")

    def start(self):
        endpoint = self.command(
            ["docker", "context", "inspect", CONTEXT, "--format", "{{.Endpoints.docker.Host}}"]
        )
        if endpoint.decode().strip() != ENDPOINT:
            raise B3StackError("nonlocal_docker_context")
        self.docker("info", "--format", "{{.ServerVersion}}")
        self.original_containers = set(self.docker("ps", "-aq").decode().split())
        for suffix, image in IMAGES.items():
            self.image_ids[suffix] = (
                self.docker("image", "inspect", image, "--format", "{{.Id}}").decode().strip()
            )
        self.root.mkdir(parents=True, exist_ok=False)
        (self.root / "owner.txt").write_text(self.project, encoding="utf-8")
        self.network = (
            self.docker(
                "network",
                "create",
                "--internal",
                "--label",
                "safenest.b3=" + self.project,
                self.project,
            )
            .decode()
            .strip()
        )
        self.create(
            "db",
            extra=("--user", "postgres", "--entrypoint", "/bin/sh"),
            arguments=(
                "-c",
                "initdb -D /tmp/b3-data -U postgres --auth=trust >/tmp/init.log 2>&1 && exec postgres -D /tmp/b3-data -k /tmp -h 0.0.0.0 -c wal_level=logical",
            ),
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                self.sql("SELECT 1;", database="postgres")
                break
            except B3StackError:
                time.sleep(0.1)
        else:
            raise B3StackError("postgres_not_ready")
        self.sql(
            "CREATE DATABASE " + self.database + "; CREATE ROLE supabase_admin;",
            database="postgres",
        )
        for name in (
            "00000000000000-initial-schema.sql",
            "00000000000001-auth-schema.sql",
            "00000000000002-storage-schema.sql",
        ):
            vendor = self.docker(
                "exec",
                self.containers["db"],
                "cat",
                "/docker-entrypoint-initdb.d/init-scripts/" + name,
            ).decode()
            self.sql(vendor)
        self.sql(
            "ALTER FUNCTION auth.uid() OWNER TO supabase_auth_admin; ALTER FUNCTION auth.role() OWNER TO supabase_auth_admin; ALTER FUNCTION auth.email() OWNER TO supabase_auth_admin; GRANT authenticator TO supabase_storage_admin;"
        )
        self.sql(
            "ALTER DATABASE "
            + self.database
            + " SET safenest.test_environment='disposable_local'; GRANT CREATE ON DATABASE "
            + self.database
            + " TO supabase_storage_admin; "
            + "".join(
                "ALTER ROLE " + role + " LOGIN PASSWORD '" + self.password + "';"
                for role in ("authenticator", "supabase_auth_admin", "supabase_storage_admin")
            )
        )
        subnet = self.inspect_network()["IPAM"]["Config"][0]["Subnet"]
        if not ipaddress.ip_network(subnet).is_private or ipaddress.ip_network(subnet).version != 4:
            raise B3StackError("unsafe_network_subnet")
        self.docker(
            "exec",
            self.containers["db"],
            "/bin/sh",
            "-c",
            "printf '\nhost all all " + subnet + " scram-sha-256\n' >> /tmp/b3-data/pg_hba.conf",
        )
        self.sql("SELECT pg_reload_conf();")
        connection = "postgresql://{user}:" + self.password + "@db:5432/" + self.database
        self.create(
            "auth",
            {
                "GOTRUE_API_HOST": "0.0.0.0",
                "GOTRUE_API_PORT": "9999",
                "API_EXTERNAL_URL": "http://127.0.0.1",
                "GOTRUE_DB_DRIVER": "postgres",
                "GOTRUE_DB_DATABASE_URL": connection.format(user="supabase_auth_admin"),
                "GOTRUE_SITE_URL": "http://localhost",
                "GOTRUE_JWT_SECRET": self.secret,
                "GOTRUE_JWT_EXP": "3600",
                "GOTRUE_JWT_ADMIN_ROLES": "service_role",
                "GOTRUE_JWT_AUD": "authenticated",
                "GOTRUE_JWT_DEFAULT_GROUP_NAME": "authenticated",
                "GOTRUE_EXTERNAL_EMAIL_ENABLED": "true",
                "GOTRUE_MAILER_AUTOCONFIRM": "true",
                "GOTRUE_DISABLE_SIGNUP": "false",
            },
        )
        self.gateway()
        self.wait("/auth/v1/health")
        self.create(
            "rest",
            {
                "PGRST_DB_URI": connection.format(user="authenticator"),
                "PGRST_DB_SCHEMAS": "public,storage",
                "PGRST_DB_ANON_ROLE": "anon",
                "PGRST_JWT_SECRET": self.secret,
                "PGRST_DB_EXTRA_SEARCH_PATH": "public,extensions",
            },
        )
        self.wait("/rest/v1/")
        self.create(
            "storage",
            {
                "DATABASE_URL": connection.format(user="supabase_storage_admin"),
                "AUTH_JWT_SECRET": self.secret,
                "ANON_KEY": self.anon,
                "SERVICE_KEY": self.service,
                "POSTGREST_URL": "http://rest:3000",
                "STORAGE_BACKEND": "file",
                "FILE_STORAGE_BACKEND_PATH": "/tmp/storage",
                "TENANT_ID": "demo-b3",
                "REGION": "local",
                "GLOBAL_S3_BUCKET": "demo-b3",
                "FILE_SIZE_LIMIT": "20971520",
                "ENABLE_IMAGE_TRANSFORMATION": "false",
                "LOG_LEVEL": "silent",
            },
        )
        self.wait("/storage/v1/status")
        for name in MIGRATIONS:
            self.sql((self.backend / "migrations" / name).read_text(encoding="utf-8"))
        for name in (
            "0003_legal_vector_corpus.sql",
            "phase2a_citation_ledger.sql",
            "phase2b_registry_loader.sql",
        ):
            self.sql((self.backend / "migrations/drafts" / name).read_text(encoding="utf-8"))
        self.sql("NOTIFY pgrst,'reload schema';")

    def close(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server_thread.join(timeout=25)
            self.server = None
        # Inspect ALL resources before deleting any; do not delete if scope is unclear.
        if self.network:
            network = self.inspect_network()
            attached = set(network["Containers"])
            if not attached.issubset(set(self.containers.values())):
                raise B3StackError("foreign_network_attachment")
        for suffix in self.containers:
            self.inspect_container(suffix)
        for cid in reversed(list(self.containers.values())):
            self.docker("rm", "-f", cid)
        self.containers.clear()
        if self.network:
            if self.inspect_network()["Containers"]:
                raise B3StackError("network_cleanup_incomplete")
            self.docker("network", "rm", self.network)
            self.network = None
        if self.root.exists():
            if (
                self.root.is_symlink()
                or self.root.resolve().parent != (self.backend / "tmp").resolve()
                or (self.root / "owner.txt").read_text(encoding="utf-8") != self.project
            ):
                raise B3StackError("unsafe_local_cleanup")
            shutil.rmtree(self.root)
        if self.original_containers:
            remaining = set(self.docker("ps", "-aq").decode().split())
            if not self.original_containers.issubset(remaining):
                raise B3StackError("preexisting_container_missing")
        if self.image_ids:
            # A cancelled create may not have returned its ID. Never silently claim
            # cleanup success or delete an unrecorded object without verification.
            leftovers = self.docker("ps", "-aq", "--filter", "label=safenest.b3=" + self.project)
            networks = self.docker(
                "network", "ls", "-q", "--filter", "label=safenest.b3=" + self.project
            )
            if leftovers.strip() or networks.strip():
                raise B3StackError("unacknowledged_owned_resource_requires_review")
