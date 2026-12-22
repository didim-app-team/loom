FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY compiler/src ./compiler/src
COPY pipeline/src ./pipeline/src
COPY mcp/src ./mcp/src
RUN pip install .

COPY tenants ./tenants
