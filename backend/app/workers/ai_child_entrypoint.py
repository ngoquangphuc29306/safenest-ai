"""Environment-isolated CPython spawn. Bootstrap imports ONLY stdlib before prepare.

Retains multiprocessing Process/Pipe and its JSON application protocol. Pickle is
private parent-to-child bootstrap for trusted adapter objects, never LLM input.
This is environment hygiene, not an OS sandbox against malicious same-user code.
"""

import io
import os
import subprocess
import sys
import threading
import time
from multiprocessing import spawn, util
from multiprocessing.context import reduction, set_spawning_popen
from pathlib import Path

# Non-secret tuning the AI child must run with exactly as the parent was configured. Credentials are NOT listed:
# they travel inside the pickled provider settings. A name added here becomes readable by the child.
FORWARDED_CONFIG_VARIABLES = (
    "SAFENEST_SCREENING_MAX_REQUESTS", "SAFENEST_SCREENING_MAX_INPUT_TOKENS", "SAFENEST_SCREENING_MAX_OUTPUT_TOKENS",
    "GEMINI_RUNTIME_DEFAULT_RPM", "GEMINI_RUNTIME_DEFAULT_TPM", "GEMINI_RUNTIME_MODEL_LIMITS_JSON",
    "GEMINI_RUNTIME_MODEL_PRICING_JSON", "GEMINI_RUNTIME_INPUT_USD_PER_MILLION_TOKENS",
    "GEMINI_RUNTIME_OUTPUT_USD_PER_MILLION_TOKENS", "GEMINI_RUNTIME_MAX_CONCURRENCY", "GEMINI_RUNTIME_COUNT_TOKENS_RPM",
    "LEGAL_RAG_SOURCE_GROUNDED_LEXICAL_ENABLED",
    "SAFENEST_AI_TELEMETRY_DIR", "SAFENEST_AI_TELEMETRY_RETENTION_DAYS",
)


def child_environment(directory):
    env = {name: os.environ[name] for name in ("SystemRoot", "WINDIR") if name in os.environ}
    env.update({name: os.environ[name] for name in FORWARDED_CONFIG_VARIABLES if name in os.environ})
    env.update(
        PATH=os.defpath,
        TEMP=str(directory),
        TMP=str(directory),
        TMPDIR=str(directory),
        PYTHON_DOTENV_DISABLED="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",
        PYTHONIOENCODING="utf-8",
    )
    if os.name == "nt":
        system = Path(env["SystemRoot"]) / "System32"
        env["PATH"] = os.pathsep.join((str(system), str(system / "WindowsPowerShell/v1.0")))
    # Provider configuration needed by an explicitly selected adapter is passed in
    # that trusted adapter's settings, never inherited from ambient credentials.
    if os.name == "nt" and sys.executable != sys._base_executable:
        env["__PYVENV_LAUNCHER__"] = sys.executable
    return env


def isolate_process(process, directory, timeout):
    if sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Isolated spawn requires validated CPython 3.12")
    if process._start_method != "spawn":
        raise ValueError("Isolated AI requires spawn")
    process._child_environment = child_environment(directory)
    process._startup_deadline = time.monotonic() + timeout
    process._Popen = _launch
    return process


def _launch(process):
    return _IsolatedPopen(process)


def _close_resources(fds, proc):
    for fd in fds:
        os.close(fd)
    fds.clear()
    if proc is not None and os.name == "nt":
        proc._handle.Close()


class _DupFd:
    def __init__(self, fd):
        self.fd = fd

    def detach(self):
        return self.fd


class _IsolatedPopen:
    method = "spawn"
    DupFd = _DupFd

    def __init__(self, process):
        self._fds = []
        self._owned_fds = []
        self.proc = None
        self.returncode = None
        prep = spawn.get_preparation_data(process.name)
        prep["sys_argv"] = ["isolated-ai-child"]
        backend = Path(__file__).resolve().parents[2]
        prefixes = (Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), backend)
        prep["sys_path"] = [str(backend)] + [
            p
            for p in prep["sys_path"]
            if p
            and Path(p).is_absolute()
            and any(Path(p).resolve().is_relative_to(root) for root in prefixes)
        ]
        kwargs = {}
        if os.name == "nt":
            import _winapi

            handle = _winapi.DuplicateHandle(
                _winapi.GetCurrentProcess(),
                _winapi.GetCurrentProcess(),
                _winapi.GetCurrentProcess(),
                _winapi.SYNCHRONIZE,
                True,
                0,
            )
            info = subprocess.STARTUPINFO()
            info.lpAttributeList = {"handle_list": [handle]}
            kwargs["startupinfo"] = info
            sentinel = handle
        else:
            sentinel, parent_writer = os.pipe()
            exited, child_writer = os.pipe()
            self._owned_fds.extend((parent_writer, exited))
            self.sentinel = exited
            # Serialize first on POSIX so all reduction-inherited FDs are known.
        data = io.BytesIO()
        try:
            if os.name != "nt":
                set_spawning_popen(self)
                try:
                    reduction.dump(prep, data)
                    reduction.dump(process, data)
                finally:
                    set_spawning_popen(None)
                kwargs["pass_fds"] = tuple(set(self._fds + [sentinel, child_writer]))
            executable = sys._base_executable if os.name == "nt" else sys.executable
            if time.monotonic() >= process._startup_deadline:
                raise TimeoutError("AI bootstrap deadline")
            self.proc = subprocess.Popen(
                [executable, "-I", "-B", str(Path(__file__).resolve()), str(sentinel)],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=process._child_environment,
                close_fds=True,
                **kwargs,
            )
            self.pid = self.proc.pid
            if os.name == "nt":
                self.sentinel = int(self.proc._handle)
                set_spawning_popen(self)
                try:
                    reduction.dump(prep, data)
                    reduction.dump(process, data)
                finally:
                    set_spawning_popen(None)
            completed = threading.Event()
            errors = []

            def transmit():
                try:
                    self.proc.stdin.write(data.getbuffer())
                    self.proc.stdin.close()
                except (OSError, ValueError):
                    errors.append(True)
                finally:
                    completed.set()

            writer = threading.Thread(target=transmit, name="ai-bootstrap", daemon=True)
            writer.start()
            if not completed.wait(max(0, process._startup_deadline - time.monotonic())):
                self.proc.kill()
                self.proc.wait(timeout=5)
                writer.join(timeout=5)
                raise TimeoutError("AI bootstrap deadline")
            writer.join()
            if errors:
                raise RuntimeError("AI bootstrap failed")
        except BaseException:
            if self.proc is not None:
                if self.proc.poll() is None:
                    self.proc.kill()
                self.proc.wait(timeout=5)
            self.close()
            raise
        finally:
            if os.name == "nt":
                _winapi.CloseHandle(handle)
            else:
                os.close(sentinel)
                os.close(child_writer)
        self.finalizer = util.Finalize(
            self, _close_resources, (self._owned_fds, self.proc), exitpriority=None
        )

    def duplicate_for_child(self, handle):
        if os.name == "nt":
            return reduction.duplicate(handle, self.sentinel)
        self._fds.append(handle)
        return handle

    def poll(self, flag=None):
        self.returncode = self.proc.poll()
        return self.returncode

    def wait(self, timeout=None):
        try:
            self.returncode = self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None
        return self.returncode

    def terminate(self):
        self.proc.terminate()

    def kill(self):
        self.proc.kill()

    def close(self):
        if hasattr(self, "finalizer"):
            self.finalizer()
        else:
            _close_resources(self._owned_fds, self.proc)


def main():
    if os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        return 1
    if os.name == "nt":
        import msvcrt

        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    return spawn._main(os.dup(sys.stdin.fileno()), int(sys.argv[1]))


if __name__ == "__main__":
    raise SystemExit(main())
