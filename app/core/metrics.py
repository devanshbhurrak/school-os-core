"""Prometheus metrics setup for school-os-api.

Instruments the FastAPI app with request/latency histograms via
`prometheus-fastapi-instrumentator` and exposes custom counters for
application-level events (e.g. auth failures, background jobs, db pool).
"""
from __future__ import annotations

from prometheus_client import Counter, Gauge
from prometheus_fastapi_instrumentator import Instrumentator

# ---------------------------------------------------------------------------
# Custom application counters / gauges
# ---------------------------------------------------------------------------

auth_failures_total = Counter(
    "auth_failures_total",
    "Total authentication failures",
    ["reason"],
)

background_jobs_total = Counter(
    "background_jobs_total",
    "Total background job completions",
    ["job_type", "status"],  # status: succeeded | failed | cancelled
)

db_pool_size = Gauge(
    "db_pool_size",
    "Configured SQLAlchemy connection pool size",
)

db_pool_checked_out = Gauge(
    "db_pool_checked_out",
    "Number of connections currently checked out from the pool",
)


def update_pool_metrics(engine) -> None:  # noqa: ANN001
    """Refresh pool gauges from a SQLAlchemy async engine.

    Call this periodically (e.g. in a startup hook or middleware) to keep
    the gauges current.  The underlying sync pool is accessed via
    ``engine.sync_engine.pool``.
    """
    pool = engine.sync_engine.pool
    db_pool_size.set(pool.size())
    db_pool_checked_out.set(pool.checkedout())


# ---------------------------------------------------------------------------
# Instrumentator setup
# ---------------------------------------------------------------------------


def setup_metrics(app) -> None:  # noqa: ANN001
    """Attach Prometheus instrumentation to *app* and expose /metrics."""
    instrumentator = Instrumentator(
        should_group_status_codes=True,
        should_ignore_untemplated=True,
        excluded_handlers=["/health", "/health/ready", "/metrics"],
    )
    instrumentator.instrument(app)
    instrumentator.expose(app, endpoint="/metrics", include_in_schema=False)
