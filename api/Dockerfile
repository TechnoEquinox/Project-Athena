# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Connor Bailey

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Run as a non-root user inside the container. The ID is one no account on the server uses
# (not 1000, which Ubuntu gives the first person's login), because the server agent trusts
# request files from this ID. Keep it the same as AGENT_REQUEST_UID in installer/lib/agentsetup.sh.
RUN useradd --create-home --uid 10001 appuser

# Install dependencies first so Docker caches this layer
ARG INSTALL_DEV=false
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt && \
    if [ "$INSTALL_DEV" = "true" ]; then pip install --no-cache-dir -r requirements-dev.txt; fi

COPY . .
USER appuser

EXPOSE 8000
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "wsgi:app"]