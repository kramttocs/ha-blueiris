"""The schema library Home Assistant itself uses: probatio from Home Assistant 2026.10, voluptuous before it.

The two are API-compatible; using the host's own keeps the integration loading when Home Assistant stops installing
voluptuous.
"""

try:
    import probatio as vol
except ImportError:  # Home Assistant before 2026.10
    import voluptuous as vol  # type: ignore[no-redef]

__all__ = ["vol"]
