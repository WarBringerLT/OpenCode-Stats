"""Read the saved HTTPS bind settings without starting the dashboard.

The settings live in the existing encrypted app payload, not OpenCode's source
database. Environment overrides remain available if a saved bind is unreachable.
"""
from contextlib import closing
import hmac
import ipaddress
import json
import os
from pathlib import Path
import socket
import sqlite3

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import psutil

CONFIG_AAD = b"opencode-stats-config-v1"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787


def interface_addresses():
    """Available, up IPv4 addresses and their local interface display names."""
    found = {}
    stats = psutil.net_if_stats()
    for name, entries in psutil.net_if_addrs().items():
        if name in stats and not stats[name].isup:
            continue
        for entry in entries:
            if entry.family != socket.AF_INET:
                continue
            try:
                ip = ipaddress.IPv4Address(entry.address)
            except ipaddress.AddressValueError:
                continue
            if ip.is_unspecified or ip.is_multicast:
                continue
            found.setdefault(str(ip), name)
    found.pop(DEFAULT_HOST, None)
    return [{"host": DEFAULT_HOST, "label": "127.0.0.1 · This computer only"},
            *({"host": address, "label": f"{address} · {name}"}
              for address, name in sorted(found.items(), key=lambda item: ipaddress.IPv4Address(item[0]))),
            {"host": "0.0.0.0", "label": "0.0.0.0 · All IPv4 interfaces"}]


def validate_site_access(host, port, *, addresses=None):
    if not isinstance(host, str):
        raise ValueError("Choose a listed network address.")
    try:
        address = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError as exc:
        raise ValueError("Choose a listed IPv4 address.") from exc
    if str(address) != host or host not in {
        item["host"] for item in (addresses if addresses is not None else interface_addresses())
    }:
        raise ValueError("This address is not available on an active interface. Refresh Site Access.")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Choose a port from 1 to 65535.")
    return {"host": host, "port": port}


def read_site_access(data_dir):
    """Read only the app's encrypted SQLite payload; missing setup uses loopback."""
    root = Path(data_dir)
    db_path = root / "stats.sqlite3"
    if not db_path.is_file():
        return {"host": DEFAULT_HOST, "port": DEFAULT_PORT}
    try:
        with closing(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            row = conn.execute("SELECT verifier FROM account WHERE id=1").fetchone()
            payload = conn.execute("SELECT nonce,ciphertext FROM encrypted_config WHERE id=1").fetchone()
        if row is None or payload is None:
            return {"host": DEFAULT_HOST, "port": DEFAULT_PORT}
        secret = (root / "secret.key").read_bytes()
        if len(secret) != 32:
            raise ValueError("Invalid app encryption secret.")
        key = hmac.digest(secret, b"config:" + row[0], "sha256")
        value = json.loads(AESGCM(key).decrypt(payload[0], payload[1], CONFIG_AAD))
        if not isinstance(value, dict):
            raise ValueError("Invalid encrypted configuration.")
        bind = value.get("site_access", {"host": DEFAULT_HOST, "port": DEFAULT_PORT})
        return validate_site_access(bind["host"], bind["port"])
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        raise ValueError("Cannot read saved Site Access; restore app data or set "
                         "OPENCODE_STATS_HOST and OPENCODE_STATS_PORT to recover.") from exc


def effective_site_access(data_dir):
    """Explicit environment settings override saved values for recovery/deployments."""
    if "OPENCODE_STATS_HOST" in os.environ and "OPENCODE_STATS_PORT" in os.environ:
        # Environment overrides may bind an IP temporarily absent from the list
        # and retain the earlier IPv6 override support.
        host = os.environ["OPENCODE_STATS_HOST"]
        try:
            ipaddress.ip_address(host)
            port = int(os.environ["OPENCODE_STATS_PORT"])
        except (ValueError, TypeError) as exc:
            raise ValueError("Invalid OPENCODE_STATS_HOST or OPENCODE_STATS_PORT.") from exc
        if not 1 <= port <= 65535:
            raise ValueError("OPENCODE_STATS_PORT must be from 1 to 65535.")
        return {"host": host, "port": port}
    saved = read_site_access(data_dir)
    host = os.environ.get("OPENCODE_STATS_HOST", saved["host"])
    try:
        ipaddress.ip_address(host)
        port = int(os.environ.get("OPENCODE_STATS_PORT", saved["port"]))
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid OPENCODE_STATS_HOST or OPENCODE_STATS_PORT.") from exc
    if not 1 <= port <= 65535:
        raise ValueError("OPENCODE_STATS_PORT must be from 1 to 65535.")
    return {"host": host, "port": port}
