# syntax=docker/dockerfile:1
# Explorer image for the Foundry IQ graph lab.
# Build from the REPO ROOT so the lab's artifacts, logs and scripts are in the context:
#   docker build -f app/Dockerfile -t graph-lab-explorer .
# Ignore rules live in the root .dockerignore (also used by `az acr build` in scripts/09_deploy_app.py).

# ---- 1. build the single-page app ----
FROM node:20-alpine AS web
WORKDIR /src/app/web
COPY app/web/package.json app/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY app/web/ ./
RUN npm run build

# ---- 2. API + saved lab outputs ----
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LAB_ROOT=/lab
WORKDIR /lab

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# lab/ is only needed for live queries (Search client + Entra token via DefaultAzureCredential).
COPY lab/ lab/
COPY app/__init__.py app/__init__.py
COPY app/api/ app/api/
# What the explorer shows: JSON snapshots, run logs, the scripts that wrote them, and inputs.
COPY artifacts/ artifacts/
COPY runs/ runs/
COPY scripts/ scripts/
COPY ontology/ ontology/
COPY eval/ eval/
COPY docs/ docs/
COPY --from=web /src/app/web/dist app/web/dist

RUN useradd --create-home --uid 10001 explorer && chown -R explorer /lab
USER explorer

EXPOSE 8000
# Live mode is off unless LIVE_QUERIES=1 and SEARCH_ENDPOINT are set at run time.
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
