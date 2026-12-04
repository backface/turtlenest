import importlib.util


def debug_toolbar_enabled(debug, testing, environment, installed=None):
    """Only for local development; the package is a dev dependency."""
    if installed is None:
        installed = importlib.util.find_spec("debug_toolbar") is not None
    return bool(debug and not testing and environment == "development" and installed)
