"""Media layer: probe, audio analysis, captions, tracking, plan compilation.

Submodules are imported on demand (``from twistclip.media import plans``) rather
than eagerly re-exported here, because ``plans`` depends on ``captions`` and
``tracking`` and an eager package import would create a cycle.
"""
