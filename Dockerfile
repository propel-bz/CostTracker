# syntax=docker/dockerfile:1
#
# Runtime image for trypropel's web/API tier (`python -m app.web`,
# app/web/__main__.py). This is the only process this project currently
# ships as a real, deployable long-running service (see worker/DEPLOYMENT.md
# section 4: the scheduler is not yet co-located into any process, so there
# is nothing else here to run as a standing service).
#
# NOT wired into this image as an automated command: `run_scheduled_once.py`
# is explicitly SPONSOR-ONLY (see its own module docstring: "DO NOT RUN THIS
# FROM A SUBAGENT OR CI JOB") -- it opens a real, live, read-only Sonic
# PRODUCTION connection and writes real cost_fact rows. Never add it to a
# CMD, cron entry, or orchestrator job in any image built from this file;
# run it manually, outside a container, the way its own docstring describes.

ARG PYTHON_VERSION=3.12-slim

# ---------------------------------------------------------------------------
# Builder: resolve/install dependencies into a venv only (kept out of the
# final image so build tools some wheels may need don't ship to prod).
# ---------------------------------------------------------------------------
FROM python:${PYTHON_VERSION} AS builder

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

WORKDIR /build
COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# ---------------------------------------------------------------------------
# Runtime: slim base, no compilers, non-root user.
# ---------------------------------------------------------------------------
FROM python:${PYTHON_VERSION} AS runtime

RUN groupadd --system trypropel && useradd --system --gid trypropel --create-home trypropel

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# App code, root-level modules the compute layer imports directly
# (poc_anthropic_cost_usage.py / poc_azure_cost_usage.py /
# poc_openai_cost_usage.py -- see app/compute/{anthropic,azure_infra,
# openai}_cost.py), and worker/. Excludes tests, docs, screenshots, archive/,
# specs/, .venv, and anything else .dockerignore lists -- see that file for
# the full, commented exclusion list.
COPY . .

# .cache/ holds the on-disk per-period vendor word-count cache
# (worker/config.py:DEFAULT_VENDOR_WORDCOUNT_CACHE_PATH, CWD-relative) --
# create it up front so it's writable by the non-root user below rather than
# relying on the app to mkdir it under a uid it doesn't own.
RUN mkdir -p .cache && chown -R trypropel:trypropel /app

USER trypropel

# Loopback-only by default (app/web/config.py's own safe default, ADR-0005
# control 1 made config-enforced) -- reachable only from inside this
# container's network namespace until an operator explicitly widens it.
# To publish this service on a Docker network / expose a port, you MUST set
# both, exactly the same conscious opt-in app/web/config.py already requires
# outside a container:
#     -e WEB_HOST=0.0.0.0 -e WEB_ALLOW_PUBLIC_BIND=true
# Do not set these here as image defaults -- ADR-0005/worker/DEPLOYMENT.md
# section 1 treat "never bind all interfaces silently" as the one control
# the whole unauthenticated-v1 posture rests on; widening it is an explicit,
# per-deployment operator decision, not something this image should assume.
ENV WEB_PORT=8000
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os,urllib.request,sys; \
        urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"WEB_PORT\",\"8000\")}/', timeout=3)" \
        || exit 1

# Credentials (SONIC_DATABASE_URL, APP_DATABASE_URL, LANGFUSE_*, FATHOM_API_KEY,
# NOTION_API_KEY, AZURE_*, ...) are never baked into the image -- pass them at
# `docker run`/compose/orchestrator level via -e or an env file, per
# worker/DEPLOYMENT.md section 3 (constitution rule 2: secrets never committed).
#
# One-off alternate commands using this SAME image (override CMD, do not run
# both from one container):
#   docker run --rm <image> python -m app.db.migrate --dsn "$APP_DATABASE_URL"
CMD ["python", "-m", "app.web"]
