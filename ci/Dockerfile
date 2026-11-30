# Job image for the Forgejo Actions workflow .forgejo/workflows/weekly-extractor.yml
#
# Contains everything the job needs, so a run doesn't apt-get anything:
#   - Python 3.12 + uv (project tooling)
#   - Python 3.11 managed by uv: the repo's .python-version pins 3.11, and
#     without this uv would download it on every run
#   - Node.js: JS actions (actions/checkout, actions/cache, upload-artifact)
#     run with `node` INSIDE the job container
#   - firefox-esr + libraries for Selenium, plus git (checkout), zstd
#     (actions/cache compression), curl + jq (LLM health check)
#
# Published to Forgejo's container registry as
#   git.lan.fuhr.no/ask/handlelurt-ci:<YYYYMMDD>
# Build/push steps: ci/README.md. Bump the tag in the workflow when this changes.

FROM node:26.13.1-bookworm-slim AS node

FROM python:3.12.16-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /usr/local/bin/
COPY --from=node /usr/local/bin/node /usr/local/bin/node

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      firefox-esr \
      curl \
      ca-certificates \
      bzip2 \
      libgtk-3-0 \
      libdbus-glib-1-2 \
      libxt6 \
      git \
      zstd \
      jq \
      libatomic1 \
 && rm -rf /var/lib/apt/lists/*
# (libatomic1: required by the node binary copied from the node image)

# uv-managed Pythons live outside $HOME so the uv cache path stays clean.
# UV_LINK_MODE=copy: the cache (/root/.cache/uv) and the project venv sit on
# different filesystems in CI, so hardlinking would just warn and copy anyway.
ENV UV_PYTHON_INSTALL_DIR=/opt/uv/python \
    UV_LINK_MODE=copy
RUN uv python install 3.11

# Fail the build if anything is missing.
RUN node --version && uv --version && uv python find 3.11 \
 && firefox --version && git --version && jq --version && zstd --version
