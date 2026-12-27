"""School Operations domain (Phase 7): transport, library, inventory/assets, hostel.

Each subdomain owns its own models, repository, service and router. Shared
helpers cover tenant guards, audit snapshots and advisory locking only; domain
semantics (routes vs. book copies vs. beds vs. stock) stay separate.
"""
