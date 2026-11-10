#!/bin/bash
# One container = the FastAPI API + EXACTLY ONE review worker. Do NOT scale this service beyond one instance: the Gemini
# RPM/TPM limiter lives in the worker's memory, so a second instance would double the request rate against one Google quota.
#
# Supervision (this script is PID 1):
#   * the API and the worker loop run as children; if EITHER exits, the container exits non-zero so the platform restarts it
#     (a half-alive container, API up and no worker, is worse than a restart);
#   * the worker loop itself restarts the worker after a crash (e.g. a transient database read timeout) after 15 s;
#   * SIGTERM/SIGINT are forwarded to both children, then the script waits for them (bounded) and exits.
# An abrupt stop in the middle of a review is safe: job ownership is a database lease (fenced finish), see
# docs/backend/CLOUD_5_1_RENDER_FREE.md. There is deliberately NO keep-alive/ping: a free instance may sleep when idle.
set -u
: "${PORT:=8000}"

# The Legal RAG namespace manifest is a small non-secret JSON file; platforms without secret files pass it as a variable.
if [ -n "${LEGAL_RAG_NAMESPACE_MANIFEST_JSON:-}" ]; then
  umask 077
  manifest="${TMPDIR:-/tmp}/legal_rag_namespace_manifest.json"
  printf '%s' "$LEGAL_RAG_NAMESPACE_MANIFEST_JSON" > "$manifest"
  export LEGAL_RAG_NAMESPACE_MANIFEST="$manifest"
fi
unset LEGAL_RAG_NAMESPACE_MANIFEST_JSON

worker_loop() {
  # A TERM sent to this subshell must also stop the python child it is waiting on.
  local child=0
  trap 'kill -TERM "$child" 2>/dev/null; wait "$child" 2>/dev/null; exit 0' TERM INT
  while true; do
    python -m scripts.run_contract_worker --allow-real-ai --loop &
    child=$!
    wait "$child"
    echo "review worker exited (code $?); restarting in 15 s" >&2
    sleep 15 &
    child=$!
    wait "$child"
  done
}

# --no-proxy-headers: a spoofed X-Forwarded-For must not choose the rate-limit bucket. Behind a platform proxy every user then
# shares the proxy's address in the pre-auth IP limiter (see the deployment guide). One uvicorn process, no --workers.
python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --no-proxy-headers &
api=$!
worker_loop &
worker=$!

stopping=0
stop() {
  stopping=1
  kill -TERM "$api" "$worker" 2>/dev/null
}
trap stop TERM INT

wait -n "$api" "$worker"
code=$?
if [ "$stopping" -eq 1 ]; then code=0; else echo "a supervised process exited (code $code); stopping the container" >&2; fi
kill -TERM "$api" "$worker" 2>/dev/null
# Give both a few seconds to finish, then force.
for _ in 1 2 3 4 5 6 7 8 9 10; do
  kill -0 "$api" 2>/dev/null || kill -0 "$worker" 2>/dev/null || break
  sleep 1
done
kill -KILL "$api" "$worker" 2>/dev/null
wait 2>/dev/null
exit "$code"
