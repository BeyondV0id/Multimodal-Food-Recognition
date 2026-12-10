"""Legacy compat node adapters.

Each module delegates to the single typed implementation in
``app.agents.nodes`` / ``app.core`` — kept so the original
``src.agents`` dict-state scaffold API keeps working without duplicated,
fabricated demo logic. New code should import from ``app.agents``.
"""
