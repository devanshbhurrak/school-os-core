# ── Build stage ──────────────────────────────────────────────────────────────
FROM python:3.11-slim AS builder

# libmagic is required by python-magic (A2: MIME type sniffing)
RUN apt-get update && apt-get install -y --no-install-recommends \
        libmagic1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install dependencies into an isolated prefix so the runtime stage can copy only
# the installed packages (no build tools needed at runtime).
COPY pyproject.toml .
RUN pip install --no-cache-dir --prefix=/install .


# ── Runtime stage ─────────────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

# libmagic shared library needed at runtime
RUN apt-get update && apt-get install -y --no-install-recommends \
        libmagic1 \
    && rm -rf /var/lib/apt/lists/*

# Non-root user — Cloud Run runs as non-root by default anyway, but being
# explicit satisfies container security scanners.
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

WORKDIR /app

# Copy installed packages from build stage
COPY --from=builder /install /usr/local

# Copy application source
COPY alembic/ alembic/
COPY alembic.ini .
COPY app/ app/

# Ensure the app package is importable
RUN pip install --no-cache-dir --no-deps -e . 2>/dev/null || true

USER appuser

# Cloud Run injects PORT; uvicorn binds to it.
ENV PORT=8000
EXPOSE 8000

# Use Gunicorn with uvicorn workers for production-grade process management.
# Cloud Run scales instances horizontally; one container = one Gunicorn process.
# Worker count: 2×CPU + 1 is the standard formula; Cloud Run default is 1 vCPU → 3 workers.
CMD ["sh", "-c", \
     "gunicorn app.main:app \
      --worker-class uvicorn.workers.UvicornWorker \
      --workers 3 \
      --bind 0.0.0.0:${PORT} \
      --timeout 120 \
      --graceful-timeout 30 \
      --log-level info \
      --access-logfile -"]
