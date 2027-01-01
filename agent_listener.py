"""Explicit opt-in network settings for the restricted agent HTTPS listener."""
import os

from site_access import validate_site_access


def agent_access(site_port, environ=None, *, host=None, port=None):
    environ = os.environ if environ is None else environ
    if port is None and "OPENCODE_STATS_AGENT_PORT" not in environ:
        if host is not None or "OPENCODE_STATS_AGENT_HOST" in environ:
            raise ValueError("Set OPENCODE_STATS_AGENT_PORT to enable the agent listener.")
        return None
    try:
        port = int(port if port is not None else environ["OPENCODE_STATS_AGENT_PORT"])
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid OPENCODE_STATS_AGENT_PORT.") from exc
    if not 1024 <= port <= 65535 or port == site_port:
        raise ValueError("Agent port must be 1024–65535 and different from the dashboard port.")
    return validate_site_access(host if host is not None else
                                environ.get("OPENCODE_STATS_AGENT_HOST", "127.0.0.1"), port)
