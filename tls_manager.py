"""Select or generate the server's private TLS credentials."""
from pathlib import Path

from scripts.create_tls import create_tls


def server_credentials(directory, host, certfile=None, keyfile=None):
    """Return certificate and key paths, creating a private CA on first launch."""
    if bool(certfile) != bool(keyfile):
        raise ValueError("Set both OPENCODE_STATS_TLS_CERT and OPENCODE_STATS_TLS_KEY.")
    if certfile:
        return str(certfile), str(keyfile)
    directory = Path(directory)
    if not directory.exists():
        create_tls(directory, host)
    cert, key, ca = (directory / name for name in ("server.crt", "server.key", "ca.crt"))
    if not all(path.is_file() for path in (cert, key, ca)):
        raise ValueError(f"Incomplete TLS credentials in {directory}; restore them or configure explicit TLS credentials.")
    return str(cert), str(key)
