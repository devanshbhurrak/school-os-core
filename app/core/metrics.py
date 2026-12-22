"""Prometheus metrics setup for school-os-api.

Instruments the FastAPI app with request/latency histograms via
`prometheus-fastapi-instrumentator` and exposes custom counters for
application-level events (e.g. auth failures, background jobs, db pool).
"""
from __future__ import annotations

from prometheus_client import Counter, Gauge
from prometheus_fastapi_instrumentator import Instrumentator
from prometheus_fastapi_instrumentator import routing as prom_routing
from starlette.routing import Match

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


def _compat_get_route_name(request):
    routes = request.app.routes
    if not any(hasattr(route, "effective_route_contexts") for route in routes):
        return prom_routing._school_os_original_get_route_name(request)
    scope = request.scope
    partial = None
    for route in routes:
        contexts = getattr(route, "effective_route_contexts", None)
        candidates = contexts() if contexts else (route,)
        for candidate in candidates:
            match, _ = candidate.matches(scope)
            if match == Match.FULL:
                return getattr(candidate, "path", None)
            if match == Match.PARTIAL and partial is None:
                partial = getattr(candidate, "path", None)
    return partial


def _install_lazy_router_compat() -> None:
    if not hasattr(prom_routing, "_school_os_original_get_route_name"):
        prom_routing._school_os_original_get_route_name = prom_routing.get_route_name
        prom_routing.get_route_name = _compat_get_route_name


def setup_metrics(app) -> None:  # noqa: ANN001
    """Attach Prometheus instrumentation to *app* and expose /metrics."""
    _install_lazy_router_compat()
    instrumentator = Instrumentator(
        should_group_status_codes=True,
        should_ignore_untemplated=True,
        excluded_handlers=["/health", "/health/ready", "/metrics"],
    )
    instrumentator.instrument(app)
    instrumentator.expose(app, endpoint="/metrics", include_in_schema=False)
