"""Lemoncello — self-hosted score library and playback server."""

from importlib.metadata import PackageNotFoundError, version

try:
    # Single source of truth for the version: the installed distribution metadata
    # (pyproject.toml [project].version). Tags, /health and the API version all read it.
    __version__ = version("lemoncello")
except PackageNotFoundError:
    # Running from a source tree without the package installed: no version to report.
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
