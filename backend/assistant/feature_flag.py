"""Environment-controlled switch for the isolated Assistant LAB section."""

import os


def assistant_lab_enabled():
    """Enabled by default as requested; any explicit non-true value disables it."""
    value = os.environ.get("ASSISTANT_LAB_ENABLED")
    if value is None:
        return True
    return value.strip().casefold() in {"1", "true", "yes", "on"}
