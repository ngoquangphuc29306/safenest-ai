# SafeNest backend: ONE container runs the FastAPI API and EXACTLY ONE review worker (the Gemini rate limiter is per process,
# so a second worker would break the quota guarantees). No secret is baked into the image: every value comes from the
# platform's environment at run time (see docs/backend/CLOUD_5_DEPLOYMENT.md and backend/deploy/env.production.example).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PYTHON_DOTENV_DISABLED=1

WORKDIR /srv/app
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY deploy/start.sh ./deploy/start.sh

# Private, ephemeral workspaces (the worker re-downloads from private Storage; nothing here has to survive a restart).
# The directory NAMES are enforced by the backend (it refuses e.g. AI_WORKSPACE_ROOT unless it ends in safenest-ai-workspaces).
RUN useradd --system --uid 10001 --home-dir /srv/data safenest \
 && mkdir -p /srv/data/safenest-upload-workspaces /srv/data/safenest-execution-workspaces /srv/data/safenest-ai-workspaces /srv/data/tmp \
 && chown -R safenest:safenest /srv/data /srv/app \
 && chmod -R 700 /srv/data \
 && sed -i 's/\r$//' deploy/start.sh && chmod 755 deploy/start.sh
ENV UPLOAD_WORKSPACE_ROOT=/srv/data/safenest-upload-workspaces EXECUTION_WORKSPACE_ROOT=/srv/data/safenest-execution-workspaces \
    AI_WORKSPACE_ROOT=/srv/data/safenest-ai-workspaces TMPDIR=/srv/data/tmp

USER safenest
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','8000'),timeout=4)"
CMD ["bash", "deploy/start.sh"]
