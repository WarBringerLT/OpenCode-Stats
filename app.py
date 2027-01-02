"""Private OpenCode Stats web application."""
from __future__ import annotations

import base64
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import hmac
import ipaddress
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import URLError, HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from flask import Flask, g, jsonify, render_template, request, send_file

from analytics import read_day, read_stats
from agent_control import ONLINE_TTL, AgentError, AgentRegistry, create_agent_transport
from agent_definitions import (host_candidates, is_remote_target, validate_remote_definition,
                               wire_definition)
from llm_targets import is_local, local_servers, unavailable_snapshot
from llama_server_controller import (LlamaServerController, find_llama_server_executable,
                                     inspect_llama_executable, validate_server)
from llama_server_supervisor import SupervisorClient
from model_library import default_model_directory, list_folders, list_models
from recovery import RECOVERY_AAD
from scripts import windows_autostart
from site_access import (CONFIG_AAD, DEFAULT_HOST, DEFAULT_PORT, interface_addresses,
                         validate_site_access)


ITERATIONS = 310_000
CHALLENGE_TTL = 90
SESSION_TTL = 30 * 60
TRUST_TTL = 72 * 60 * 60
PROBE_INTERVAL = 5 * 60
HISTORY_WINDOW = 24 * 60 * 60 * 1000
AAD = CONFIG_AAD
REFRESH_INTERVAL = 60
REFRESH_MIN = 15
REFRESH_MAX = 120
GITHUB_REPO = "WarBringerLT/OpenCode-Stats"
AGENT_REPOSITORY = "https://github.com/WarBringerLT/OpenCode-Stats-agent"
AGENT_COMPOSE_URL = "https://raw.githubusercontent.com/WarBringerLT/OpenCode-Stats-agent/master/compose.yaml"
# Per-session transport encryption: every login performs a fresh ECDH exchange;
# the derived AES-256-GCM key lives only in server memory for that session.
SESSION_KDF_SALT = b"opencode-stats-salt-v1"
SESSION_KDF_INFO = b"opencode-stats-session-v1:"
# Endpoints that speak plaintext because no session key exists yet (or is being dropped).
HANDSHAKE_PATHS = frozenset({"/api/status", "/api/challenge", "/api/login", "/api/setup", "/api/trust/login"})
# Session persistence: each derived session key is stored encrypted at rest (AES-256-GCM,
# key derived from secret.key + the account verifier, like the config vault) so a service
# restart or update does not sign open tabs out. Idle expiry is wall-clock so it survives
# restarts; owner recovery/reset deletes the account and every persisted session.
SESSION_SAVE_INTERVAL = 60


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(value: str, limit: int = 2048) -> bytes:
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("Invalid encoding")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def github_json(url: str):
    """Fetch a public GitHub API URL; only ever called with constants built in-app."""
    req = Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "OpenCode-Stats-update-check",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with build_opener(ProxyHandler({})).open(req, timeout=8) as response:
        return json.loads(response.read(1_000_001))


def github_raw_text(url: str, limit: int = 65_536) -> str:
    """Fetch a small public raw file as text; only ever called with constants built in-app."""
    req = Request(url, headers={"User-Agent": "OpenCode-Stats-update-check"})
    with build_opener(ProxyHandler({})).open(req, timeout=8) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("File exceeds the size limit.")
    return data.decode("utf-8")


def windows_taskkill_available() -> bool:
    return os.name == "nt"


def kill_all_llama_server_processes() -> tuple[bool, str]:
    """Force-stop every local process with the llama-server.exe image name."""
    if not windows_taskkill_available():
        return False, "Killing llama-server.exe by image name is supported only on Windows."
    system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR")
    if not system_root:
        return False, "Windows system directory is unavailable; no processes were killed."
    taskkill = Path(system_root) / "System32" / "taskkill.exe"
    if not taskkill.is_file():
        return False, "Windows taskkill.exe was not found; no processes were killed."
    try:
        result = subprocess.run(
            [str(taskkill), "/F", "/IM", "llama-server.exe"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=20, check=False, shell=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Windows could not complete the kill request: {str(exc)[:240]}"
    output = f"{result.stdout or ''}\n{result.stderr or ''}".strip()
    if result.returncode == 0:
        return True, "Windows terminated all matching llama-server.exe processes."
    lowered = output.casefold()
    if (("not found" in lowered or "no running instance" in lowered)
            and "access is denied" not in lowered and "could not be terminated" not in lowered):
        return True, "No llama-server.exe processes were running."
    detail = " ".join(output.split())[:240] or f"taskkill exited with code {result.returncode}."
    return False, f"Windows could not terminate every llama-server.exe process: {detail}"


def default_database() -> str:
    return str(Path.home() / ".local" / "share" / "opencode" / "opencode.db")


def opencode_config_path() -> Path:
    return Path.home() / ".config" / "opencode" / "opencode.json"


def import_provider_catalog(path: Path) -> tuple[dict, dict] | None:
    """Read only public display metadata; never retain provider options or credentials."""
    try:
        if path.stat().st_size > 1_000_000:
            return None
        source = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(source, dict):
        return None
    definitions = source.get("providers", source.get("provider", {}))
    if not isinstance(definitions, dict):
        return None
    providers, models = {}, {}
    for provider_id, value in definitions.items():
        if not isinstance(provider_id, str) or not 1 <= len(provider_id) <= 128 or not isinstance(value, dict):
            continue
        display = value.get("name")
        name = display if isinstance(display, str) and 0 < len(display) <= 128 else provider_id
        options = value.get("settings", value.get("options", {}))
        base = options.get("baseURL") if isinstance(options, dict) else None
        endpoint = None
        if isinstance(base, str):
            try:
                parsed = urlsplit(base)
                # OpenAI-compatible endpoints commonly end in /v1. Never import
                # arbitrary paths, query strings, credentials or public addresses.
                if parsed.path.rstrip("/") in ("", "/v1") and not parsed.query and not parsed.fragment:
                    endpoint = validate_endpoint(f"{parsed.scheme}://{parsed.netloc}")
            except ValueError:
                pass
        providers[provider_id] = {"name": name, "endpoint": endpoint}
        definitions_models = value.get("models", {})
        if not isinstance(definitions_models, dict):
            continue
        for model_id, model in definitions_models.items():
            if not isinstance(model_id, str) or not 1 <= len(model_id) <= 256:
                continue
            label = model.get("name") if isinstance(model, dict) else None
            models[f"{provider_id}/{model_id}"] = {
                "provider": provider_id, "id": model_id,
                "name": label if isinstance(label, str) and 0 < len(label) <= 256 else model_id,
            }
    return providers, models


def validate_endpoint(value: str) -> str:
    if not isinstance(value, str) or len(value) > 250:
        raise ValueError("Invalid endpoint")
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
        raise ValueError("Use an http(s) URL without credentials.")
    if parsed.path not in ("", "/", "/health") or parsed.query or parsed.fragment:
        raise ValueError("Specify a server root or /health, without query parameters.")
    host = parsed.hostname
    if not host:
        raise ValueError("Missing server host")
    if host != "localhost":
        try:
            ip = ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError("Use a literal private/local IP address or localhost.") from exc
        if not (ip.is_private or ip.is_loopback) or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Only private or loopback addresses are allowed.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid port.") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Invalid port.")
    return value.rstrip("/")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# Content fingerprints of the source database for client auto-refresh polling.
# The stat signature (size + nanosecond mtime of the main file and its WAL) lets
# unchanged databases cost O(1); any stat change triggers a full streamed SHA-256
# of the real content, so the hash only changes when bytes actually changed.
_fingerprints: dict[str, tuple[tuple, str]] = {}


def _file_signature(path: Path):
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_size, stat.st_mtime_ns)


def db_fingerprint(path: str) -> str:
    main = Path(path).expanduser()
    wal = main.with_name(main.name + "-wal")
    signature = (str(main), _file_signature(main), _file_signature(wal))
    cached = _fingerprints.get(signature[0])
    if cached is not None and cached[0] == signature:
        return cached[1]
    if signature[1] is None:
        raise ValueError("Database file not found.")
    digest = hashlib.sha256()
    for target in (main, wal):
        if not target.exists():
            continue
        with target.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    value = digest.hexdigest()
    _fingerprints[signature[0]] = (signature, value)
    return value


def probe(url: str) -> dict:
    started = time.monotonic()
    target = validate_endpoint(url)
    if not target.endswith("/health"):
        target += "/health"
    try:
        # Never let ambient HTTP(S)_PROXY settings receive private health requests.
        with build_opener(ProxyHandler({}), NoRedirect()).open(
            Request(target, headers={"User-Agent": "OpenCode-Stats/1"}), timeout=2.5
        ) as response:
            status = response.status
        latency = round((time.monotonic() - started) * 1000)
        # Cap at 2000ms for display - anything over is "Timed Out"
        display_latency = min(latency, 2000)
        return {"healthy": 200 <= status < 300, "status": status,
                "latency_ms": display_latency, "_timed_out": latency > 2000}
    except HTTPError as exc:
        latency = round((time.monotonic() - started) * 1000)
        display_latency = min(latency, 2000)
        return {"healthy": False, "status": exc.code,
                "latency_ms": display_latency, "_timed_out": latency > 2000}
    except (URLError, OSError, ValueError) as exc:
        latency = round((time.monotonic() - started) * 1000)
        display_latency = min(latency, 2000)
        return {"healthy": False, "status": None,
                "latency_ms": display_latency, "_timed_out": latency > 2000,
                "error": type(exc).__name__}


def create_app(data_dir: str | Path | None = None, *, enable_monitor: bool = True,
               ca_cert_path: str | Path | None = None,
               tls_cert_path: str | Path | None = None,
               active_site_access: dict | None = None,
               active_agent_access: dict | None = None) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    try:
        app_version = (Path(__file__).resolve().parent / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        app_version = "0.1.0"
    try:
        supervisor_version = (Path(__file__).resolve().parent / "SUPERVISOR_VERSION").read_text(
            encoding="ascii").strip()
    except OSError:
        supervisor_version = "unknown"
    root = Path(data_dir or os.environ.get("OPENCODE_STATS_DATA") or Path(__file__).parent / "data")
    active_bind = active_site_access or {"host": DEFAULT_HOST, "port": DEFAULT_PORT}
    ca_path = Path(ca_cert_path) if ca_cert_path is not None else None
    tls_path = Path(tls_cert_path) if tls_cert_path is not None else None
    root.mkdir(parents=True, exist_ok=True)
    db_path = root / "stats.sqlite3"
    secret_path = root / "secret.key"
    try:
        with secret_path.open("xb") as file:
            file.write(secrets.token_bytes(32))
        os.chmod(secret_path, 0o600)
    except FileExistsError:
        pass
    secret = secret_path.read_bytes()
    if len(secret) != 32:
        raise RuntimeError("Invalid app encryption secret. Restore the original secret.key.")
    lock = threading.RLock()
    challenges: dict[str, tuple[float, str, str, str]] = {}
    # token HMAC -> {"expiry": wall-clock seconds, "key": 32-byte AES-256-GCM
    # session key, "saved": expiry last written to the encrypted sessions table}
    sessions: dict[bytes, dict] = {}
    attempts: dict[str, deque] = defaultdict(deque)
    update_progress_lock = threading.Lock()
    update_progress = {"stage": "idle", "downloaded": 0, "total": 0, "error": ""}
    # The detached supervisor owns llama child handles, console readers and
    # metrics polling across a dashboard/update process restart. Test apps that
    # explicitly disable background monitoring retain an in-process controller.
    llama_controller = (SupervisorClient(root, secret, app.logger) if enable_monitor
                        else LlamaServerController(app.logger))
    app.extensions["llama_server_controller"] = llama_controller

    def set_update_progress(stage: str, downloaded: int = 0, total: int = 0, error: str = "") -> None:
        with update_progress_lock:
            update_progress.update(stage=stage, downloaded=downloaded, total=total, error=error)

    @contextmanager
    def connect():
        conn = sqlite3.connect(db_path, timeout=5)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            with conn:
                yield conn
        finally:
            conn.close()

    with connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS account ("
                     "id INTEGER PRIMARY KEY CHECK(id=1), username_hash TEXT NOT NULL, "
                     "username_salt TEXT NOT NULL, password_salt TEXT NOT NULL, "
                     "verifier BLOB NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS encrypted_config ("
                     "id INTEGER PRIMARY KEY CHECK(id=1), nonce BLOB NOT NULL, ciphertext BLOB NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS recovery ("
                     "id INTEGER PRIMARY KEY CHECK(id=1), code_hash BLOB NOT NULL, "
                     "nonce BLOB NOT NULL, ciphertext BLOB NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS sessions ("
                     "token_hash BLOB PRIMARY KEY, expiry REAL NOT NULL, "
                     "nonce BLOB NOT NULL, ciphertext BLOB NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS trusted_devices ("
                     "token_hash BLOB PRIMARY KEY, expiry REAL NOT NULL)")

    def account():
        with connect() as conn:
            return conn.execute(
                "SELECT username_hash, username_salt, password_salt, verifier FROM account WHERE id=1"
            ).fetchone()

    def recovery_row():
        with connect() as conn:
            return conn.execute(
                "SELECT code_hash, nonce, ciphertext FROM recovery WHERE id=1"
            ).fetchone()

    def config_key(verifier: bytes) -> bytes:
        return hmac.digest(secret, b"config:" + verifier, "sha256")

    def sync_managed_endpoints(value: dict) -> bool:
        """Track every managed definition at the same loopback address used for local probes."""
        entries = value.setdefault("servers", [])
        before = [dict(item) for item in entries]
        managed = {server["id"]: server for server in local_servers(value.get("llama_servers", []))}
        entries[:] = [item for item in entries if not item.get("managed_id")
                      or item["managed_id"] in managed]
        for server in managed.values():
            url = f"http://127.0.0.1:{server['args']['port']}"
            name = str(server["model_path"]).replace("\\", "/").rstrip("/").split("/")[-1][:64] or server["name"][:64]
            entry = next((item for item in entries if item.get("managed_id") == server["id"]), None)
            if entry is not None:
                entry.update(name=name, url=url)
            else:
                existing = next((item for item in entries if item["url"] == url), None)
                if existing is not None:
                    existing["managed_id"] = server["id"]
                    existing["name"] = name
                else:
                    entries.append({"name": name, "url": url, "managed_id": server["id"]})
        # A changed port must not create a duplicate monitor for the same address.
        seen = {}
        for item in entries:
            old = seen.get(item["url"])
            if old is None or (item.get("managed_id") and not old.get("managed_id")):
                seen[item["url"]] = item
        entries[:] = list(seen.values())
        return entries != before

    def get_config(verifier: bytes) -> dict:
        with lock:
            with connect() as conn:
                row = conn.execute("SELECT nonce, ciphertext FROM encrypted_config WHERE id=1").fetchone()
            if row is None:
                value = {"database": default_database(), "servers": [],
                         "refresh_interval": REFRESH_INTERVAL, "update_check": "12h",
                         "update_aggressive": False,
                         "site_access": {"host": DEFAULT_HOST, "port": DEFAULT_PORT},
                         "autostart": os.name == "nt",
                         "llm_manager": {"max_active": 1, "mode": "native", "idle_seconds": 60}}
            else:
                value = json.loads(AESGCM(config_key(verifier)).decrypt(row[0], row[1], AAD))
            interval = value.get("refresh_interval", REFRESH_INTERVAL)
            if isinstance(interval, bool) or not isinstance(interval, int) or not REFRESH_MIN <= interval <= REFRESH_MAX:
                interval = REFRESH_INTERVAL
            value["refresh_interval"] = interval
            update_check = value.get("update_check", "12h")
            if not isinstance(update_check, str) or update_check not in {"never", "12h", "24h"}:
                update_check = "12h"
            value["update_check"] = update_check
            value["update_aggressive"] = value.get("update_aggressive") is True
            if not isinstance(value.get("site_access"), dict):
                value["site_access"] = {"host": DEFAULT_HOST, "port": DEFAULT_PORT}
            value["site_access"].setdefault("host", DEFAULT_HOST)
            value["site_access"].setdefault("port", DEFAULT_PORT)
            autostart = value.get("autostart", os.name == "nt")
            value["autostart"] = autostart if isinstance(autostart, bool) else False
            manager = value.get("llm_manager", {})
            if not isinstance(manager, dict):
                manager = {}
            max_active = manager.get("max_active", 1)
            if isinstance(max_active, bool) or not isinstance(max_active, int) or not 1 <= max_active <= 32:
                max_active = 1
            mode = manager.get("mode", "native")
            if mode not in {"native", "switch"}:
                mode = "native"
            idle_seconds = manager.get("idle_seconds", 60)
            if isinstance(idle_seconds, bool) or not isinstance(idle_seconds, int) or not 5 <= idle_seconds <= 3600:
                idle_seconds = 60
            value["llm_manager"] = {"max_active": max_active, "mode": mode, "idle_seconds": idle_seconds}
            catalog = import_provider_catalog(opencode_config_path())
            if catalog is not None:
                providers, models = catalog
                merged_providers = {**value.get("providers", {}), **providers}
                merged_models = {**value.get("models", {}), **models}
                urls = {item["url"] for item in value["servers"]}
                new_servers = list(value["servers"])
                for provider_id, item in providers.items():
                    url = item["endpoint"]
                    if url and url not in urls and len(new_servers) < 64:
                        new_servers.append({"name": item["name"][:64], "url": url})
                        urls.add(url)
                if (merged_providers != value.get("providers", {})
                        or merged_models != value.get("models", {})
                        or new_servers != value["servers"]):
                    value.update(providers=merged_providers, models=merged_models, servers=new_servers)
                    if row is not None:
                        save_config(verifier, value)
            if sync_managed_endpoints(value) and row is not None:
                save_config(verifier, value)
            return value

    def save_config(verifier: bytes, value: dict) -> None:
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(config_key(verifier)).encrypt(
            nonce, json.dumps(value, separators=(",", ":")).encode(), AAD
        )
        with connect() as conn:
            conn.execute(
                "INSERT INTO encrypted_config(id,nonce,ciphertext) VALUES(1,?,?) "
                "ON CONFLICT(id) DO UPDATE SET nonce=excluded.nonce,ciphertext=excluded.ciphertext",
                (nonce, ciphertext),
            )

    agent_registry = AgentRegistry()

    def agent_transaction(operation):
        with lock:
            acc = account()
            if acc is None:
                raise AgentError("Owner setup is required before connecting agents.", 503)
            config = get_config(acc[3])
            result, changed = operation(config)
            if changed:
                save_config(acc[3], config)
            return jsonify(result)

    app.extensions["agent_registry"] = agent_registry
    def agent_ca():
        # Reuse the browser trust route's public-only validation, including
        # proof that this CA signed the active server certificate.
        validated = public_ca()
        return validated[0] if validated is not None and len(validated[0]) <= 8192 else None

    app.extensions["agent_transport"] = create_agent_transport(
        agent_registry, agent_transaction, agent_ca)

    @app.errorhandler(AgentError)
    def agent_error(exc):
        return jsonify(error=str(exc)), exc.status

    @app.get("/api/agents")
    def agents_get():
        with lock:
            config = get_config(account()[3])
            return jsonify({"agents": agent_registry.snapshot(config),
                            "listener": active_agent_access,
                            "remote_execution": True,
                            "agent_repository": AGENT_REPOSITORY,
                            "agent_releases_url": AGENT_REPOSITORY + "/releases/latest"})

    @app.get("/api/agents/docker-compose")
    def agents_docker_compose():
        """Serve the agent repository's Portainer compose file for the setup guide.

        The browser never calls GitHub directly (CSP connect-src 'self'); this is
        the same trusted, read-only raw source the setup tab links to, proxied so
        the guide always shows the current upstream stack definition.
        """
        try:
            return jsonify({"compose": github_raw_text(AGENT_COMPOSE_URL)})
        except (OSError, ValueError) as exc:
            app.logger.info("Agent compose file unavailable: %s", exc)
            return jsonify({"error": "Compose file unavailable."}), 503

    @app.post("/api/agents/invitations")
    def agents_invite():
        if active_agent_access is None:
            raise AgentError("Enable the dedicated agent listener and restart the dashboard first.", 409)
        return agent_transaction(lambda config: (
            agent_registry.issue_invitation(config, agent_ca()), True))

    @app.post("/api/agents/<agent_id>/<action>")
    def agents_action(agent_id, action):
        def update(config):
            agent_registry.action(config, agent_id, action, g.payload.get("fingerprint"))
            return {"ok": True}, True
        return agent_transaction(update)

    @app.post("/api/agents/<agent_id>/operations")
    def agents_operation_create(agent_id):
        with lock:
            config = get_config(account()[3])
            operation = agent_registry.submit_operation(
                config, agent_id, g.payload.get("name"), g.payload.get("payload", {}))
            return jsonify(operation), 202

    @app.get("/api/agents/<agent_id>/operations/<operation_id>")
    def agents_operation_get(agent_id, operation_id):
        with lock:
            # Results are private and retained only in this web process.
            try:
                return jsonify(agent_registry.broker.snapshot(agent_id, operation_id))
            except KeyError:
                return fail("Agent operation not found (or dashboard restarted).", 404)

    def server_snapshot(config: dict) -> list[dict]:
        history = config.get("history", {})
        cutoff = int(time.time() * 1000) - HISTORY_WINDOW
        results = []
        for item in config["servers"]:
            samples = [sample for sample in history.get(item["url"], [])
                       if sample["at"] >= cutoff]
            latest = samples[-1] if samples else None
            provider_ids = [key for key, provider in config.get("providers", {}).items()
                            if provider["endpoint"] == item["url"]]
            labels = [config["providers"][key]["name"] for key in provider_ids]
            model_names = [model["name"] for model in config.get("models", {}).values()
                           if model["provider"] in provider_ids]
            if item.get("managed_id"):
                labels.append("This machine")
                model_names.append(item["name"])
            results.append({**item, "history": samples, "latest": latest,
                            "providers": labels, "models": model_names})
        return results

    def check_servers() -> list[dict]:
        with lock:
            acc = account()
            if acc is None:
                return []
            configured = list(get_config(acc[3])["servers"])
        if not configured:
            return []
        with ThreadPoolExecutor(max_workers=5) as executor:
            checks = list(executor.map(lambda item: probe(item["url"]), configured))
        now = int(time.time() * 1000)
        with lock:
            acc = account()
            if acc is None:
                return []
            config = get_config(acc[3])
            active = {item["url"] for item in config["servers"]}
            history = config.setdefault("history", {})
            for item, result in zip(configured, checks):
                url = item["url"]
                if url in active:
                    samples = history.setdefault(url, [])
                    samples.append({"at": now, **result})
                    history[url] = [sample for sample in samples
                                    if sample["at"] >= now - HISTORY_WINDOW][-320:]
            config["history"] = {url: samples for url, samples in history.items() if url in active}
            save_config(acc[3], config)
            return server_snapshot(config)

    def llama_server_snapshot(config: dict) -> list[dict]:
        agents = agent_registry.snapshot(config)
        # Surface expired/lost deliveries as unknown on read paths; never replay.
        agent_registry.refresh_sync(config)
        tracker = agent_registry.sync_tracker(config)
        return [llama_controller.snapshot(server, log_limit=0) if is_local(server)
                else unavailable_snapshot(server, agents, tracker.snapshot(server.get("id")))
                for server in config.get("llama_servers", [])]

    def llama_server_metrics_snapshot(config: dict) -> list[dict]:
        servers = [{
            "id": server["id"],
            "enabled": server.get("enabled", True),
            "args": {"metrics": server.get("args", {}).get("metrics") is True},
        } for server in local_servers(config.get("llama_servers", []))]
        batch_snapshot = getattr(llama_controller, "snapshots", None)
        if callable(batch_snapshot):
            return batch_snapshot(servers, log_limit=0)
        return [llama_controller.snapshot(server, log_limit=0) for server in servers]

    def llama_server_live_output(config: dict) -> list[dict]:
        servers = [{
            "id": server["id"],
            "enabled": True,
            "desired_running": True,
            "args": {},
        } for server in local_servers(config.get("llama_servers", []))
            if server.get("enabled", True) is True and server.get("desired_running") is True]
        if not servers:
            return []
        batch_snapshot = getattr(llama_controller, "snapshots", None)
        snapshots = (batch_snapshot(servers, log_limit=20) if callable(batch_snapshot) else
                     [llama_controller.snapshot(server, log_limit=20) for server in servers])
        output = []
        for server in snapshots:
            if server.get("status") != "running":
                continue
            metrics = server.get("metrics", {})
            output.append({
                "id": server["id"],
                "status": server["status"],
                "logs": server.get("logs", [])[-20:],
                "metrics": {
                    key: metrics.get(key)
                    for key in ("active_requests", "sleeping", "slots_available",
                                "activity_source", "activity_confirmed")
                },
                "standby_pending": server.get("standby_pending", False),
                "standby_error": server.get("standby_error", ""),
            })
        return output

    def llama_watchdog_loop():
        while True:
            try:
                with lock:
                    acc = account()
                    configured = local_servers(get_config(acc[3]).get("llama_servers", [])) if acc else []
                    manager = get_config(acc[3]).get("llm_manager", {}) if acc else {}
                llama_controller.reconcile(configured, manager)
            except Exception:
                app.logger.exception("LLM server watchdog cycle failed")
            time.sleep(5)

    def monitor_loop():
        # Runs once at launch, then at five-minute intervals while Waitress runs.
        while True:
            try:
                check_servers()
            except Exception:
                app.logger.exception("Server monitor cycle failed")
            time.sleep(PROBE_INTERVAL)

    def start_session(token: str, client_public: ec.EllipticCurvePublicKey) -> tuple[bytes, dict]:
        # Fresh server-side ephemeral ECDH key per login; the shared secret and the
        # derived AES key never cross the network. HKDF binds the token so a session
        # key can never be reused by another session.
        server = ec.generate_private_key(ec.SECP256R1())
        shared = server.exchange(ec.ECDH(), client_public)
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=SESSION_KDF_SALT,
                   info=SESSION_KDF_INFO + token.encode("ascii")).derive(shared)
        numbers = server.public_key().public_numbers()
        return key, {"x": b64(numbers.x.to_bytes(32, "big")),
                      "y": b64(numbers.y.to_bytes(32, "big"))}

    def issue_session(client_public: ec.EllipticCurvePublicKey) -> dict:
        token = b64(secrets.token_bytes(32))
        key, enc_pub = start_session(token, client_public)
        token_hash = token_digest(token)
        expiry = time.time() + SESSION_TTL
        sessions[token_hash] = {"expiry": expiry, "key": key, "saved": expiry}
        save_session(token_hash, expiry, key)
        return {"token": token, "enc_pub": enc_pub}

    def trust_digest(value: str) -> bytes:
        return hmac.digest(secret, b"trusted-device:" + value.encode("ascii"), "sha256")

    def valid_trust(value) -> bool:
        try:
            return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", value) is not None \
                and len(unb64(value, 64)) == 32
        except ValueError:
            return False

    def token_digest(token: str) -> bytes:
        # Bearer tokens are never stored verbatim; only an HMAC keyed with the
        # app secret, so a database leak alone reveals no usable credential.
        return hmac.digest(secret, token.encode("utf-8"), "sha256")

    def session_vault_key(verifier: bytes) -> bytes:
        # Domain-separated from the config key: a session blob can never be
        # replayed as config, and an account reset changes the key family.
        return hmac.digest(secret, b"session:" + verifier, "sha256")

    def save_session(token_hash: bytes, expiry: float, key: bytes) -> None:
        with lock:
            acc = account()
            if acc is None:
                return
            nonce = secrets.token_bytes(12)
            ciphertext = AESGCM(session_vault_key(acc[3])).encrypt(nonce, key, token_hash)
            with connect() as conn:
                conn.execute(
                    "INSERT INTO sessions(token_hash,expiry,nonce,ciphertext) VALUES(?,?,?,?) "
                    "ON CONFLICT(token_hash) DO UPDATE SET expiry=excluded.expiry,"
                    "nonce=excluded.nonce,ciphertext=excluded.ciphertext",
                    (token_hash, expiry, nonce, ciphertext),
                )

    def delete_session(token_hash: bytes) -> None:
        with lock:
            with connect() as conn:
                conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def load_persisted_sessions() -> None:
        # Restore unexpired sessions after a restart. Rows that expired while
        # the service was down, or that no longer decrypt under the current
        # account (owner reset), are dropped — sessions fail closed.
        with lock:
            acc = account()
            if acc is None:
                return
            vault = AESGCM(session_vault_key(acc[3]))
            now = time.time()
            with connect() as conn:
                conn.execute("DELETE FROM sessions WHERE expiry<=?", (now,))
                rows = conn.execute(
                    "SELECT token_hash, expiry, nonce, ciphertext FROM sessions").fetchall()
            live, dead = [], []
            for row_hash, expiry, nonce, ciphertext in rows:
                try:
                    key = vault.decrypt(nonce, ciphertext, row_hash)
                except Exception:
                    dead.append(row_hash)
                    continue
                if len(key) == 32:
                    live.append((row_hash, expiry, key))
                else:
                    dead.append(row_hash)
            if dead:
                with connect() as conn:
                    conn.executemany("DELETE FROM sessions WHERE token_hash=?",
                                     [(item,) for item in dead])
            for row_hash, expiry, key in live:
                sessions[row_hash] = {"expiry": expiry, "key": key, "saved": expiry}

    def aad() -> bytes:
        return f"{g.session_token}:{request.method}:{request.path}".encode("ascii")

    def fail(message="Authentication failed.", status=401, code=None):
        body = {"error": message}
        if code:
            body["code"] = code
        return jsonify(body), status

    @app.after_request
    def secure_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
            "manifest-src 'self'; "
            "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        if request.path == "/static/service-worker.js" and response.status_code == 200:
            response.headers["Service-Worker-Allowed"] = "/"
        return response

    @app.after_request
    def encrypt_api_response(response):
        # Authenticated /api/* JSON travels as AES-GCM envelopes. Plaintext remains
        # only for handshake endpoints and unauthenticated failures (no key exists).
        key = g.get("session_key")
        if key is not None and response.mimetype == "application/json":
            iv = secrets.token_bytes(12)
            body = AESGCM(key).encrypt(iv, response.get_data(), aad())
            response.set_data(json.dumps({"enc": 1, "iv": b64(iv), "ct": b64(body)}).encode())
        return response

    @app.before_request
    def guard():
        if not request.path.startswith("/api/"):
            return
        if request.method != "GET":
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                return fail("Origin mismatch.", 403)
        if request.content_length and request.content_length > 16_384:
            return fail("Request too large.", 413)
        if request.path in HANDSHAKE_PATHS:
            return
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        token_hash = token_digest(token)
        now = time.time()
        with lock:
            for expired in [key for key, entry in sessions.items() if entry["expiry"] < now]:
                sessions.pop(expired, None)
            session = sessions.get(token_hash)
            if session is None:
                return fail("Session expired. Please sign in again.", 401, code="session_expired")
            session["expiry"] = now + SESSION_TTL
            # Persist the renewed expiry at most once per interval; a restart
            # then resumes within SESSION_SAVE_INTERVAL of true idle expiry.
            if session["expiry"] - session.get("saved", 0.0) >= SESSION_SAVE_INTERVAL:
                save_session(token_hash, session["expiry"], session["key"])
                session["saved"] = session["expiry"]
        g.session_token = token
        g.session_key = session["key"]
        if request.method != "GET":
            # Every non-handshake request body must arrive as a sealed envelope;
            # anything else is refused before it is parsed (fail closed).
            body = request.get_json(silent=True)
            try:
                if not isinstance(body, dict) or body.get("enc") != 1:
                    raise ValueError("Envelope required.")
                iv = unb64(body["iv"], 64)
                if len(iv) != 12:
                    raise ValueError("Invalid IV.")
                plaintext = AESGCM(g.session_key).decrypt(iv, unb64(body["ct"], 16_384), aad())
                payload = json.loads(plaintext)
                if not isinstance(payload, dict):
                    raise ValueError("Invalid payload.")
            except Exception:
                return fail("Encrypted request body required.", 400)
            g.payload = payload

    def asset_versions() -> dict:
        # Content hashes appended to static URLs: after an update the browser
        # always fetches the new build, so a reload never serves stale CSS/JS.
        static_root = Path(__file__).resolve().parent / "static"
        versions = {}
        for rel in ("css/site.css", "css/ca-onboarding.css", "css/configuration.css",
                    "css/update-settings.css", "css/monitor.css",
                    "css/llm-console.css", "css/agents.css", "js/site.js", "js/snow.js",
                    "js/llm-console.js", "favicon.svg"):
            try:
                versions[rel] = hashlib.sha256((static_root / rel).read_bytes()).hexdigest()[:12]
            except OSError:
                versions[rel] = app_version
        return versions

    assets = asset_versions()

    def public_ca():
        # A setup device cannot authenticate until it trusts TLS. Only the
        # configured public CA certificate may be downloaded, never a key.
        if account() is None or ca_path is None or tls_path is None:
            return None
        if ca_path.is_symlink() or tls_path.is_symlink():
            return None
        try:
            data = ca_path.read_bytes()
            leaf_data = tls_path.read_bytes()
            if len(data) > 16_384 or len(leaf_data) > 16_384:
                return None
            cert = x509.load_pem_x509_certificate(data)
            leaf = x509.load_pem_x509_certificate(leaf_data)
            if not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                return None
            key = cert.public_key()
            if leaf.issuer != cert.subject or not isinstance(key, ec.EllipticCurvePublicKey):
                return None
            key.verify(leaf.signature, leaf.tbs_certificate_bytes,
                       ec.ECDSA(leaf.signature_hash_algorithm))
            # Re-encode only the parsed certificate: never serve extra PEM
            # blocks if a misconfigured ca.crt also contains a private key.
            return cert.public_bytes(serialization.Encoding.PEM), cert
        except (OSError, ValueError, InvalidSignature, x509.ExtensionNotFound):
            return None

    @app.get("/")
    def index():
        return render_template("index.html", assets=assets, version=app_version)

    @app.get("/ca.crt")
    def download_ca():
        result = public_ca()
        if result is None:
            return "", 404
        return send_file(BytesIO(result[0]), mimetype="application/x-x509-ca-cert",
                         as_attachment=True, download_name="opencode-stats-ca.crt",
                         conditional=False)

    @app.get("/llm-console")
    def llama_console_page():
        return render_template("llm_console.html", assets=assets, version=app_version)

    @app.get("/api/status")
    def status():
        ca = public_ca()
        return jsonify({"setup": account() is not None,
                        "recovery": recovery_row() is not None, "iterations": ITERATIONS,
                        "version": app_version, "supervisor_version": supervisor_version,
                        "ca_available": ca is not None,
                        "ca_fingerprint": ca[1].fingerprint(hashes.SHA256()).hex() if ca else None})

    @app.post("/api/challenge")
    def challenge():
        ip = request.remote_addr or "unknown"
        now = time.monotonic()
        with lock:
            recent = attempts[ip]
            while recent and recent[0] < now - 60:
                recent.popleft()
            if len(recent) >= 12:
                return fail("Too many attempts. Try again in a minute.", 429)
            recent.append(now)
            for key, entry in list(challenges.items()):
                if entry[0] < now:
                    challenges.pop(key, None)
            acc = account()
            nonce = b64(secrets.token_bytes(32))
            username_salt = acc[1] if acc else b64(secrets.token_bytes(16))
            password_salt = acc[2] if acc else b64(secrets.token_bytes(16))
            challenges[nonce] = (now + CHALLENGE_TTL, ip, username_salt, password_salt)
        return jsonify({"nonce": nonce, "username_salt": username_salt,
                        "password_salt": password_salt, "iterations": ITERATIONS,
                        "setup": acc is None, "recovery": acc is None and recovery_row() is not None})

    def verify_payload(body, stored=None):
        nonce = body.get("nonce", "")
        with lock:
            record = challenges.pop(nonce, None)
        if not record or record[0] < time.monotonic() or record[1] != (request.remote_addr or "unknown"):
            raise ValueError("Challenge expired.")
        username = body.get("username_hash", "")
        verifier = unb64(body.get("verifier", "")) if stored is None else stored
        public = body.get("public_key", "")
        enc_key = body.get("enc_key", "")
        signature = unb64(body.get("signature", ""))
        proof = unb64(body.get("proof", ""))
        if len(verifier) != 32 or len(username) != 64 or len(public) > 512:
            raise ValueError("Invalid credentials.")
        # The client's ECDH public key is committed into the signed message, so
        # substituting it in transit breaks both the HMAC proof and the signature.
        message = f"{nonce}:{username}:{public}:{enc_key}".encode("ascii")
        if not hmac.compare_digest(hmac.digest(verifier, message, "sha256"), proof):
            raise ValueError("Invalid credentials.")
        key = serialization.load_der_public_key(unb64(public))
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError("Invalid key.")
        if len(signature) != 64:
            raise ValueError("Invalid signature.")
        r = int.from_bytes(signature[:32], "big")
        s = int.from_bytes(signature[32:], "big")
        key.verify(utils.encode_dss_signature(r, s), message, ec.ECDSA(hashes.SHA256()))
        try:
            client_public = ec.EllipticCurvePublicKey.from_encoded_point(
                ec.SECP256R1(), unb64(enc_key, 256))
        except ValueError as exc:
            raise ValueError("Invalid encryption key.") from exc
        return username, verifier, record, client_public

    @app.post("/api/setup")
    def setup():
        if request.remote_addr not in ("127.0.0.1", "::1"):
            return fail("Initial setup is local-only.", 403)
        with lock:
            if account() is not None:
                return fail("Already configured.", 409)
            body = request.get_json(silent=True) or {}
            try:
                username, verifier, issued, client_public = verify_payload(body)
                pending = recovery_row()
                if pending is not None:
                    code = body.get("recovery_code", "")
                    if not isinstance(code, str) or not hmac.compare_digest(
                        hashlib.sha256(code.encode()).digest(), pending[0]
                    ):
                        raise ValueError("Invalid recovery code.")
                    preserved = AESGCM(secret).decrypt(pending[1], pending[2], RECOVERY_AAD)
                    new_config = json.loads(preserved)
                else:
                    new_config = {"database": default_database(), "servers": [], "history": {},
                                  "refresh_interval": REFRESH_INTERVAL, "update_check": "12h"}
                nonce = secrets.token_bytes(12)
                ciphertext = AESGCM(config_key(verifier)).encrypt(
                    nonce, json.dumps(new_config, separators=(",", ":")).encode(), AAD
                )
                with connect() as conn:
                    conn.execute("INSERT INTO account VALUES (1,?,?,?,?)",
                                 (username, issued[2], issued[3], verifier))
                    conn.execute("INSERT INTO encrypted_config VALUES (1,?,?)", (nonce, ciphertext))
                    if pending is not None:
                        conn.execute("DELETE FROM recovery WHERE id=1")
                    # A fresh account invalidates every previous session.
                    conn.execute("DELETE FROM sessions")
                    conn.execute("DELETE FROM trusted_devices")
                    sessions.clear()
            except Exception:
                return fail("Setup failed. Request a new challenge.", 400)
            if pending is not None:
                (root / "recovery-code.txt").unlink(missing_ok=True)
            result = issue_session(client_public)
        return jsonify(result)

    @app.post("/api/login")
    def login():
        acc = account()
        if acc is None:
            return fail("Set up the owner account first.", 409)
        body = request.get_json(silent=True) or {}
        try:
            username, _, _, client_public = verify_payload(body, acc[3])
            if not hmac.compare_digest(username, acc[0]):
                raise ValueError("Invalid user.")
        except Exception:
            return fail()
        if not isinstance(body.get("trust_device", False), bool):
            return fail("Invalid trusted-device selection.", 400)
        with lock:
            result = issue_session(client_public)
            if body.get("trust_device"):
                trusted = b64(secrets.token_bytes(32))
                with connect() as conn:
                    conn.execute("DELETE FROM trusted_devices WHERE expiry<=?", (time.time(),))
                    conn.execute("INSERT INTO trusted_devices VALUES (?,?)",
                                 (trust_digest(trusted), time.time() + TRUST_TTL))
                result["trusted_token"] = trusted
        return jsonify(result)

    @app.post("/api/trust/login")
    def trusted_login():
        body = request.get_json(silent=True) or {}
        try:
            trusted = body["trusted_token"]
            if not valid_trust(trusted):
                raise ValueError("Invalid trusted token.")
            client_public = ec.EllipticCurvePublicKey.from_encoded_point(
                ec.SECP256R1(), unb64(body["enc_key"], 256))
            with lock:
                with connect() as conn:
                    row = conn.execute("SELECT expiry FROM trusted_devices WHERE token_hash=?",
                                       (trust_digest(trusted),)).fetchone()
                    if row is None or row[0] <= time.time() or account() is None:
                        raise ValueError("Trusted device expired.")
                result = issue_session(client_public)
        except (KeyError, TypeError, ValueError):
            return fail("Trusted device expired. Please sign in again.", 401, code="trusted_expired")
        return jsonify(result)

    @app.post("/api/trust/revoke")
    def revoke_trust():
        trusted = g.payload.get("trusted_token")
        if valid_trust(trusted):
            with lock:
                with connect() as conn:
                    conn.execute("DELETE FROM trusted_devices WHERE token_hash=?",
                                 (trust_digest(trusted),))
        return jsonify({"ok": True})

    @app.post("/api/logout")
    def logout():
        token_hash = token_digest(request.headers["Authorization"].removeprefix("Bearer "))
        with lock:
            trusted = g.payload.get("trusted_token")
            if valid_trust(trusted):
                with connect() as conn:
                    conn.execute("DELETE FROM trusted_devices WHERE token_hash=?",
                                 (trust_digest(trusted),))
            sessions.pop(token_hash, None)
            delete_session(token_hash)
        return jsonify({"ok": True})

    @app.post("/api/password/change")
    def password_change():
        body = g.payload
        try:
            with lock:
                acc = account()
                if acc is None:
                    return fail("Owner account is not configured.", 409)
                username, _, _, _ = verify_payload(body, acc[3])
                if not hmac.compare_digest(username, acc[0]):
                    raise ValueError("Current password could not be verified.")
                new_salt = unb64(body.get("new_password_salt", ""), 128)
                new_verifier = unb64(body.get("new_verifier", ""), 128)
                if len(new_salt) != 16 or len(new_verifier) != 32:
                    raise ValueError("New password material is invalid.")

                current = get_config(acc[3])
                nonce = secrets.token_bytes(12)
                ciphertext = AESGCM(config_key(new_verifier)).encrypt(
                    nonce, json.dumps(current, separators=(",", ":")).encode(), AAD
                )
                now = time.time()
                active_sessions = {
                    key: entry for key, entry in sessions.items()
                    if entry["expiry"] > now and isinstance(entry.get("key"), bytes)
                }
                vault = AESGCM(session_vault_key(new_verifier))
                encrypted_sessions = []
                for key, entry in active_sessions.items():
                    session_nonce = secrets.token_bytes(12)
                    encrypted_sessions.append(
                        (key, entry["expiry"], session_nonce,
                         vault.encrypt(session_nonce, entry["key"], key))
                    )
                with connect() as conn:
                    conn.execute("UPDATE account SET password_salt=?, verifier=? WHERE id=1",
                                 (b64(new_salt), new_verifier))
                    conn.execute("UPDATE encrypted_config SET nonce=?, ciphertext=? WHERE id=1",
                                 (nonce, ciphertext))
                    conn.execute("DELETE FROM sessions")
                    conn.execute("DELETE FROM trusted_devices")
                    conn.executemany(
                        "INSERT INTO sessions(token_hash,expiry,nonce,ciphertext) VALUES(?,?,?,?)",
                        encrypted_sessions,
                    )
                sessions.clear()
                sessions.update(active_sessions)
        except Exception:
            return fail("Current password could not be verified, or the new password was invalid.", 400)
        return jsonify({"ok": True})

    @app.get("/api/updates")
    def updates():
        """Return public GitHub release notes, including commits since the previous release."""
        cache_path = root / "release-check.json"
        with lock:
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else None
            except (OSError, ValueError):
                cached = None
            now = time.time()
            if not (isinstance(cached, dict) and
                    isinstance(cached.get("checked_at"), (int, float)) and
                    0 <= now - cached["checked_at"] < 180 and
                    (cached.get("release") is None or
                     (isinstance(cached["release"], dict) and
                      isinstance(cached["release"].get("latest"), str)))):
                try:
                    releases = github_json(f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=20")
                    releases = [r for r in releases if not r.get("draft") and not r.get("prerelease")]
                    release = {"latest": "", "commits": [], "release_url": "", "body": "", "asset_url": None}
                    if releases:
                        latest = releases[0]
                        previous = releases[1]["tag_name"] if len(releases) > 1 else None
                        commits = []
                        if previous:
                            page = 1
                            while True:
                                comparison = github_json(
                                    f"https://api.github.com/repos/{GITHUB_REPO}/compare/"
                                    f"{previous}...{latest['tag_name']}?per_page=100&page={page}"
                                )
                                batch = comparison.get("commits", [])
                                commits.extend(
                                    {"sha": item["sha"],
                                     "url": f"https://github.com/{GITHUB_REPO}/commit/{item['sha']}",
                                     "message": item["commit"]["message"][:1200]}
                                    for item in batch
                                )
                                if len(batch) < 100:
                                    break
                                page += 1
                        asset = next((a for a in latest.get("assets", [])
                                      if a.get("name") == f"OpenCode-Stats_{latest['tag_name'].removeprefix('v')}.zip"), None)
                        release = {"latest": latest["tag_name"].removeprefix("v"),
                                   "release_url": latest.get("html_url", ""),
                                   "body": latest.get("body", "")[:12000], "commits": commits,
                                   "asset_url": asset.get("browser_download_url") if asset else None}
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    app.logger.info("GitHub release check unavailable: %s", exc)
                    release = None
                cached = {"checked_at": now, "release": release}
                temporary = root / f".release-check-{secrets.token_hex(8)}.tmp"
                try:
                    temporary.write_text(json.dumps(cached), encoding="utf-8")
                    temporary.replace(cache_path)
                except OSError as exc:
                    app.logger.info("Could not persist release check: %s", exc)
                    temporary.unlink(missing_ok=True)
            release = cached["release"]
        if release is None:
            return jsonify({"current": app_version, "available": False, "error": "Release check unavailable."}), 503
        update_notice = root / "update-notice.txt"
        legacy_notice = Path(__file__).resolve().parent / "update-notice.txt"
        notice_path = update_notice if update_notice.is_file() else legacy_notice
        return jsonify({**release, "current": app_version, "latest": release["latest"] or app_version,
                        "available": bool(release["latest"] and release["latest"] != app_version),
                        "updated_to": notice_path.read_text(encoding="utf-8").strip()
                        if notice_path.is_file() else None})

    @app.get("/api/changelog")
    def changelog_feed():
        """Return one page of the public GitHub release history for the in-app changelog.

        The browser never calls GitHub directly (CSP connect-src 'self'); this is
        the same trusted, read-only source the update check already uses.
        """
        try:
            page = int(request.args.get("page", 1))
            per_page = int(request.args.get("per_page", 5))
        except ValueError:
            return fail("Invalid pagination.", 400)
        page = max(1, min(page, 100))
        per_page = max(1, min(per_page, 20))
        try:
            batch = github_json(
                f"https://api.github.com/repos/{GITHUB_REPO}/releases"
                f"?per_page={per_page}&page={page}")
            if not isinstance(batch, list):
                raise ValueError("Unexpected GitHub response.")
            releases = [{
                "tag": str(item.get("tag_name") or ""),
                "url": str(item.get("html_url") or ""),
                "date": str(item.get("published_at") or item.get("created_at") or ""),
                "body": str(item.get("body") or "")[:8000],
            } for item in batch if not item.get("draft") and not item.get("prerelease")]
            # has_more follows the raw batch size: filtering drafts/prereleases
            # must not make pagination stop early.
            return jsonify({"page": page, "per_page": per_page,
                            "has_more": len(batch) == per_page, "releases": releases})
        except (OSError, ValueError, KeyError, TypeError) as exc:
            app.logger.info("Changelog feed unavailable: %s", exc)
            return jsonify({"error": "Changelog unavailable."}), 503

    @app.post("/api/updates/acknowledge")
    def update_acknowledge():
        (root / "update-notice.txt").unlink(missing_ok=True)
        (Path(__file__).resolve().parent / "update-notice.txt").unlink(missing_ok=True)
        return jsonify({"ok": True})

    @app.get("/api/updates/progress")
    def update_progress_get():
        with update_progress_lock:
            return jsonify(dict(update_progress))

    @app.post("/api/updates/apply")
    def update_apply():
        """Stage the latest public release, then let a helper replace files on exit."""
        archive_path = None
        set_update_progress("preparing")
        try:
            check = updates()
            if isinstance(check, tuple):
                check_response, check_status = check
            else:
                check_response, check_status = check, 200
            payload = check_response.get_json()
            if check_status != 200 or not payload.get("available"):
                set_update_progress("error", error="No update is currently available.")
                return fail("No update is currently available.", 409)
            asset_url = payload.get("asset_url")
            if not isinstance(asset_url, str) or not asset_url.startswith(
                f"https://github.com/{GITHUB_REPO}/releases/download/"
            ) or not asset_url.endswith(".zip"):
                set_update_progress("error", error="This release does not include a supported update package.")
                return fail("This release does not include a supported update package.", 409)
            req = Request(asset_url, headers={"User-Agent": "OpenCode-Stats-updater"})
            content_parts = []
            downloaded = 0
            with build_opener(ProxyHandler({})).open(req, timeout=30) as response:
                try:
                    total = int(response.headers.get("Content-Length", "0") or 0)
                except (AttributeError, TypeError, ValueError):
                    total = 0
                set_update_progress("downloading", total=total)
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    downloaded += len(chunk)
                    if downloaded > 100_000_000:
                        set_update_progress("error", downloaded, total, "Release package is too large.")
                        return fail("The release package is invalid or too large.", 502)
                    content_parts.append(chunk)
                    set_update_progress("downloading", downloaded, total)
            content = b"".join(content_parts)
            if not content.startswith(b"PK"):
                set_update_progress("error", downloaded, total, "Release package is invalid.")
                return fail("The release package is invalid or too large.", 502)
            with tempfile.NamedTemporaryFile(prefix="opencode-stats-update-", suffix=".zip",
                                             delete=False) as package:
                package.write(content)
                archive_path = package.name
            install_root = Path(__file__).resolve().parent
            helper = install_root / "scripts" / "apply_update.py"
            kwargs = {"cwd": str(install_root), "close_fds": True, "start_new_session": True}
            if os.name == "nt":
                kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            set_update_progress("installing", downloaded, total)
            subprocess.Popen([sys.executable, str(helper), archive_path, str(install_root),
                             str(os.getpid()), str(root)],
                             **kwargs)
            # This endpoint runs under both Waitress and Hypercorn, neither of
            # which exposes a portable in-request shutdown hook. Give the
            # encrypted 202 response time to flush, then exit so the helper can
            # replace the currently running files and relaunch run.py.
            threading.Timer(1.5, os._exit, args=(0,)).start()
            return jsonify({"ok": True, "message": "Update staged. The dashboard will restart shortly."}), 202
        except (OSError, ValueError, TypeError, KeyError) as exc:
            set_update_progress("error", error="Could not stage the update. Please try again later.")
            if archive_path:
                Path(archive_path).unlink(missing_ok=True)
            app.logger.warning("Could not stage release update: %s", exc)
            return fail("Could not stage the update. Please try again later.", 502)

    def service_control(action: str):
        """Restart or shut down this service after the encrypted response flushes.

        Neither Waitress nor Hypercorn exposes a portable in-request control hook,
        so the process exits on a short timer. Restart hands off to a detached
        helper that relaunches run.py once this process is gone; shutdown only
        needs the exit itself.
        """
        install_root = Path(__file__).resolve().parent
        if action == "restart":
            kwargs = {"cwd": str(install_root), "close_fds": True, "start_new_session": True}
            if os.name == "nt":
                kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            helper = install_root / "scripts" / "service_control.py"
            subprocess.Popen([sys.executable, str(helper), action,
                              str(install_root), str(os.getpid())], **kwargs)
        threading.Timer(1.5, os._exit, args=(0,)).start()
        message = ("The dashboard will restart shortly." if action == "restart"
                   else "The dashboard is shutting down.")
        return jsonify({"ok": True, "message": message}), 202

    @app.post("/api/service/restart")
    def service_restart():
        return service_control("restart")

    @app.post("/api/service/shutdown")
    def service_shutdown():
        return service_control("shutdown")

    @app.get("/api/site-access")
    def site_access_get():
        return jsonify({"saved": get_config(account()[3])["site_access"],
                        "active": active_bind, "addresses": interface_addresses(),
                        "overridden": "OPENCODE_STATS_HOST" in os.environ or
                        "OPENCODE_STATS_PORT" in os.environ})

    @app.put("/api/site-access")
    def site_access_put():
        if "OPENCODE_STATS_HOST" in os.environ or "OPENCODE_STATS_PORT" in os.environ:
            return fail("Site Access is controlled by environment overrides. Remove them to use this page.", 409)
        body = g.payload
        try:
            selected = validate_site_access(body.get("host"), body.get("port"))
        except ValueError as exc:
            return fail(str(exc), 400)
        with lock:
            acc = account()
            current = get_config(acc[3])
            if selected != active_bind and selected["port"] != active_bind["port"]:
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as check:
                        check.bind((selected["host"], selected["port"]))
                except OSError:
                    return fail("This address and port cannot be bound right now. Choose another port.", 409)
            save_config(acc[3], {**current, "site_access": selected})
        return jsonify({"ok": True, "saved": selected, "restart_required": selected != active_bind})

    @app.get("/api/config")
    def config_get():
        current = get_config(account()[3])
        return jsonify({"database": current["database"], "servers": current["servers"],
                        "refresh_interval": current["refresh_interval"],
                        "update_check": current["update_check"],
                        "update_aggressive": current["update_aggressive"],
                        "autostart": current["autostart"], "autostart_supported": os.name == "nt",
                        "llm_manager": current["llm_manager"]})

    @app.put("/api/config")
    def config_put():
        body = g.payload
        path = body.get("database")
        servers = body.get("servers")
        if not isinstance(path, str) or not 1 <= len(path) <= 1024:
            return fail("Invalid database path.", 400)
        if not isinstance(servers, list) or len(servers) > 64:
            return fail("Use at most 64 servers.", 400)
        provided = body.get("refresh_interval")
        if provided is not None and (
            isinstance(provided, bool) or not isinstance(provided, int)
            or not REFRESH_MIN <= provided <= REFRESH_MAX
        ):
            return fail(f"Refresh interval must be an integer between {REFRESH_MIN} and {REFRESH_MAX} seconds.", 400)
        update_check = body.get("update_check")
        if update_check is not None and (
            not isinstance(update_check, str) or update_check not in {"never", "12h", "24h"}
        ):
            return fail("Automatic update check must be never, 12h or 24h.", 400)
        update_aggressive = body.get("update_aggressive")
        if update_aggressive is not None and not isinstance(update_aggressive, bool):
            return fail("Aggressive release checking must be a checkbox value.", 400)
        autostart = body.get("autostart")
        if autostart is not None and not isinstance(autostart, bool):
            return fail("Auto-start must be a checkbox value.", 400)
        clean = []
        try:
            for server in servers:
                name = server["name"].strip()
                if not 1 <= len(name) <= 64 or any(ord(c) < 32 for c in name):
                    raise ValueError("Invalid server name.")
                clean.append({"name": name, "url": validate_endpoint(server["url"])})
        except (ValueError, TypeError, KeyError) as exc:
            return fail(str(exc), 400)
        with lock:
            acc = account()
            current = get_config(acc[3])
            auto_start_value = current["autostart"] if autostart is None else autostart
            if auto_start_value and os.name != "nt":
                return fail("Windows auto-start is only available on Windows.", 400)
            # A saved manual list may omit managed entries; restore them and their history.
            combined = {**current, "servers": clean}
            sync_managed_endpoints(combined)
            clean = combined["servers"]
            if len(clean) > 64:
                return fail("Use at most 64 endpoints including managed servers.", 400)
            if os.name == "nt":
                try:
                    if auto_start_value:
                        windows_autostart.install_task(Path(__file__).resolve().parent)
                    else:
                        windows_autostart.remove_task()
                except (OSError, RuntimeError) as exc:
                    return fail(f"Could not update Windows auto-start: {exc}", 500)
            keep = {server["url"] for server in clean}
            history = {url: samples for url, samples in current.get("history", {}).items() if url in keep}
            interval = provided if provided is not None else current["refresh_interval"]
            save_config(acc[3], {**current, "database": path, "servers": clean, "history": history,
                                  "refresh_interval": interval,
                                  "update_check": update_check or current["update_check"],
                                  "update_aggressive": current["update_aggressive"] if update_aggressive is None else update_aggressive,
                                  "autostart": auto_start_value})
        return jsonify({"ok": True})

    @app.get("/api/stats")
    def stats():
        current = get_config(account()[3])
        try:
            result = read_stats(current["database"])
            catalog = current.get("models", {})
            for model in result["models"]:
                entry = catalog.get(model["name"])
                if entry:
                    model["label"] = entry["name"]
            result["catalog"] = [{"key": key, **value} for key, value in sorted(catalog.items())]
            return jsonify(result)
        except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
            return jsonify({"error": f"Could not read OpenCode database: {exc}"}), 422

    @app.get("/api/stats/fingerprint")
    def stats_fingerprint():
        current = get_config(account()[3])
        try:
            # checked_at: UTC epoch milliseconds stamped on every successful
            # read (stat-cache hit or full re-hash) so the client can show how
            # long ago the database was last read.
            digest = hashlib.sha256()
            digest.update(db_fingerprint(current["database"]).encode("ascii"))
            digest.update(json.dumps(current.get("models", {}), sort_keys=True).encode())
            return jsonify({"hash": digest.hexdigest(), "version": app_version,
                            "checked_at": time.time_ns() // 1_000_000})
        except (OSError, ValueError) as exc:
            return jsonify({"error": f"Could not fingerprint OpenCode database: {exc}"}), 422

    @app.get("/api/day/<date>")
    def day_details(date: str):
        try:
            return jsonify(read_day(get_config(account()[3])["database"], date))
        except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
            return jsonify({"error": str(exc)}), 422

    @app.get("/api/servers")
    def servers_get():
        return jsonify(server_snapshot(get_config(account()[3])))

    @app.post("/api/servers/check")
    def servers_check():
        return jsonify(check_servers())

    load_persisted_sessions()

    if enable_monitor:
        threading.Thread(target=monitor_loop, daemon=True, name="opencode-stats-monitor").start()
        threading.Thread(target=llama_watchdog_loop, daemon=True, name="llama-server-watchdog").start()

    @app.get("/api/llm-servers")
    def llama_servers_get():
        config = get_config(account()[3])
        servers = llama_server_snapshot(config)
        return jsonify({"servers": servers, "suggested_executable": find_llama_server_executable(local_servers(servers)),
                        "model_directory": config.get("model_directory") or str(default_model_directory()),
                        "manager": config["llm_manager"]})

    @app.get("/api/llm-servers/metrics")
    def llama_server_metrics_get():
        config = get_config(account()[3])
        return jsonify({"servers": [
            {"id": server["id"], "status": server["status"], "metrics": server["metrics"],
             "standby_pending": server.get("standby_pending", False),
             "standby_error": server.get("standby_error", "")}
            for server in llama_server_metrics_snapshot(config)
        ]})

    @app.get("/api/llm-servers/live-output")
    def llama_server_live_output_get():
        config = get_config(account()[3])
        return jsonify({"servers": llama_server_live_output(config)})

    @app.get("/api/llm-servers/<server_id>/logs")
    def llama_server_logs_get(server_id: str):
        config = get_config(account()[3])
        server = next((item for item in config.get("llama_servers", [])
                       if item.get("id") == server_id), None)
        if server is None:
            return fail("LLM server not found.", 404)
        if not is_local(server):
            return fail("This definition is hosted on an agent. Its console is read through "
                        "bounded agent snapshots, not the local log endpoint.", 409)
        snapshot = llama_controller.snapshot(server, log_limit=1000)
        return jsonify({
            "id": server_id,
            "name": server["name"],
            "status": snapshot["status"],
            "logs": snapshot["logs"],
            "error": snapshot.get("error", ""),
        })

    @app.post("/api/llm-servers/kill-all")
    def llama_servers_kill_all():
        if g.payload.get("confirm") is not True:
            return fail("Explicit confirmation is required before killing all llama-server.exe processes.", 400)
        if not windows_taskkill_available():
            return fail("Kill all is available only on Windows.", 501)
        with lock:
            acc = account()
            config = get_config(acc[3])
            servers = [
                {**server, "enabled": False, "desired_running": False} if is_local(server) else server
                for server in config.get("llama_servers", [])
            ]
            manager = config.get("llm_manager", {})
            save_config(acc[3], {**config, "llama_servers": servers})
            # Keep dashboard mutations serialized until the supervisor has
            # acknowledged the disabled state and image-name kill is complete.
            # The supervisor separately serializes reconciliation against its
            # watchdog, preventing stale desired-state snapshots from relaunching.
            try:
                llama_controller.reconcile(local_servers(servers), manager)
            except Exception:
                app.logger.exception("Could not disarm managed llama-server processes")
                return fail(
                    "Managed server definitions were disabled, but the supervisor could not "
                    "confirm the change. No image-name kill was attempted.", 503)
            succeeded, message = kill_all_llama_server_processes()
        if not succeeded:
            return fail(
                f"{message} All managed server definitions remain disabled and will not "
                "auto-restart.", 503)
        # The independent supervisor may have loaded older scheduler code and
        # deliberately survives dashboard restarts. All matching child images
        # are now gone, so it is safe to retire that process owner; the next
        # explicit server action lazily starts the current supervisor version.
        shutdown_supervisor = getattr(llama_controller, "shutdown", None)
        if callable(shutdown_supervisor):
            try:
                shutdown_supervisor()
            except Exception:
                app.logger.exception("Could not retire the LLM process supervisor after kill-all")
                return fail(
                    f"{message} Managed definitions remain disabled and the processes were "
                    "stopped, but the old supervisor could not be retired. Restart the "
                    "dashboard service before enabling a server.", 503)
        return jsonify({
            "message": message,
            "managed_servers_disabled": len(local_servers(servers)),
        })

    @app.put("/api/llm-manager")
    def llama_manager_put():
        body = g.payload
        max_active = body.get("max_active")
        mode = body.get("mode")
        idle_seconds = body.get("idle_seconds")
        if isinstance(max_active, bool) or not isinstance(max_active, int) or not 1 <= max_active <= 32:
            return fail("Ready model limit must be an integer from 1 to 32.", 400)
        if mode not in {"native", "switch"}:
            return fail("Choose native sleep or dashboard switching.", 400)
        if isinstance(idle_seconds, bool) or not isinstance(idle_seconds, int) or not 5 <= idle_seconds <= 3600:
            return fail("Sleep delay must be an integer from 5 to 3600 seconds.", 400)
        manager = {"max_active": max_active, "mode": mode, "idle_seconds": idle_seconds}
        with lock:
            acc = account()
            current = get_config(acc[3])
            save_config(acc[3], {**current, "llm_manager": manager})
            servers = local_servers(current.get("llama_servers", []))
        llama_controller.reconcile(servers, manager)
        return jsonify({"manager": manager})

    @app.get("/api/llm-folders")
    def llama_folders_get():
        try:
            return jsonify(list_folders(request.args.get("path")))
        except (ValueError, OSError) as exc:
            return fail(str(exc), 400)

    @app.get("/api/llm-models")
    def llama_models_get():
        try:
            return jsonify(list_models(request.args.get("directory")))
        except (ValueError, OSError) as exc:
            return fail(str(exc), 400)

    @app.get("/api/llm-server-options")
    def llama_server_options_get():
        try:
            return jsonify(inspect_llama_executable(request.args.get("executable", "")))
        except (ValueError, OSError) as exc:
            return fail(str(exc), 400)

    # ---- Remote target routing (host-aware definitions) -------------------
    # Desired-state changes for a saved remote target are delivered as the
    # FULL per-host set through the existing operation queue, always after the
    # definition change is persisted. Queued/dispatched is never proof of
    # applied state; the sync tracker records pending/applied/failed/unknown.

    def remote_target_problem(config, target):
        """Fail-closed gate before any remote change: the target must be an
        approved, online, operation-capable agent. Presence and capability are
        in-memory, so restarts, revocation, blocking and disconnection all
        fail closed instead of queueing work or falling back to local."""
        record = agent_registry.state(config)["agents"].get(target)
        if record is None or record["status"] != "approved":
            return "The target agent is not approved. No remote change was saved."
        presence = agent_registry.presence.get(target)
        if (presence is None
                or not 0 <= time.time() - presence.get("last_seen", 0) < ONLINE_TTL
                or "operations_v1" not in presence.get("capabilities", [])):
            return ("The target agent must be online and operation-capable. "
                    "No remote change was saved.")
        return None

    def host_port_conflict(candidates):
        """First enabled-port collision within one host's candidate set. The
        same port on different hosts is fine; the agent re-checks on its own
        OS before applying anything."""
        seen = set()
        for item in candidates:
            if item.get("enabled", True) is not True:
                continue
            port = (item.get("args") or {}).get("port", 8080)
            if isinstance(port, int) and not isinstance(port, bool):
                if port in seen:
                    return port
                seen.add(port)
        return None

    def reconcile_payload(config, target, servers):
        """The complete desired set for one host — never a single edited model."""
        return {"servers": [wire_definition(item) for item in host_candidates(servers, target)],
                "manager": config.get("llm_manager") or {}}

    def payload_too_large(payload):
        return len(json.dumps(payload, allow_nan=False).encode("utf-8")) > 64_000

    def queue_host_reconcile(target, payload, tracker, generation, definition_ids):
        """Queue the delivery AFTER the caller persisted config. Returns
        (operation, None) on success, (None, error) when the queue refuses."""
        try:
            operation = agent_registry.broker.submit(
                target, "reconcile", payload,
                meta={"definition_ids": list(definition_ids), "generation": generation})
        except ValueError as exc:
            return None, str(exc)
        # The reconcile delivers the whole host set, so its result confirms
        # every listed definition; only definitions marked pending are shown
        # as outstanding until the agent reports back.
        tracker.note_queued(target, operation["id"], generation, list(definition_ids))
        return operation, None

    def mark_delivery_failed(config, acc, target, generation, definition_ids, error):
        """Persisted but undeliverable: record the failure through the same
        generation-gated result path used for agent outcomes, so a refused
        queue never leaves a definition stuck pending. The sentinel operation
        is never dispatched; refresh_sync leaves terminal states alone."""
        tracker = agent_registry.sync_tracker(config)
        sentinel = f"unqueued-{generation}-{secrets.token_hex(6)}"
        tracker.note_queued(target, sentinel, generation, list(definition_ids))
        tracker.note_result(target, sentinel, "failed", error)
        config["agent_sync"] = tracker.to_state()
        save_config(acc[3], config)

    def remote_llm_server_create(body, target):
        if not is_remote_target(target):
            return fail("Remote execution targets must be an approved agent identity.", 400)
        with lock:
            acc = account()
            config = get_config(acc[3])
            problem = remote_target_problem(config, target)
            if problem is not None:
                return fail(problem, 409)
            try:
                clean = validate_remote_definition(
                    {**body, "execution_target": target}, target)
            except (ValueError, TypeError) as exc:
                return fail(str(exc), 400)
            clean["id"] = secrets.token_urlsafe(12)
            servers = list(config.get("llama_servers", []))
            if len(servers) >= 32:
                return fail("You can configure up to 32 LLM servers.", 400)
            if any(item["name"].casefold() == clean["name"].casefold() for item in servers):
                return fail("An LLM server with that name already exists.", 400)
            conflict = host_port_conflict([*host_candidates(servers, target), clean])
            if conflict is not None:
                return fail(f"Another enabled model on this host already uses port {conflict}.", 400)
            payload = reconcile_payload(config, target, [*servers, clean])
            if payload_too_large(payload):
                return fail("The full host model set is too large to deliver in one update.", 400)
            servers.append(clean)
            config["llama_servers"] = servers
            sync_managed_endpoints(config)
            if len(config["servers"]) > 64:
                return fail("Use at most 64 endpoints including managed servers.", 400)
            tracker = agent_registry.sync_tracker(config)
            # "servers" already includes the new definition; the reconcile
            # delivers the whole host set, so its result confirms every entry.
            delivered = [item["id"] for item in host_candidates(servers, target)]
            tracker.note_persisted(target, [clean["id"]])
            generation = tracker.generation(target)
            config["agent_sync"] = tracker.to_state()
            save_config(acc[3], config)
            operation, error = queue_host_reconcile(target, payload, tracker, generation, delivered)
            if operation is None:
                # Persisted but undeliverable: record the failure instead of
                # pretending the host received anything.
                mark_delivery_failed(config, acc, target, generation, delivered, error)
                return fail(error, 503)
            sync = tracker.snapshot(clean["id"])
        return jsonify({"server": unavailable_snapshot(
            clean, agent_registry.snapshot(config), sync), "sync": sync}), 201

    @app.post("/api/llm-servers")
    def llama_servers_create():
        body = g.payload
        requested = body.get("execution_target", "local") if isinstance(body, dict) else "local"
        if requested != "local":
            return remote_llm_server_create(body, requested)
        try:
            clean = validate_server(body)
        except (ValueError, TypeError) as exc:
            return fail(str(exc), 400)
        clean["id"] = secrets.token_urlsafe(12)
        with lock:
            acc = account()
            config = get_config(acc[3])
            servers = list(config.get("llama_servers", []))
            if len(servers) >= 32:
                return fail("You can configure up to 32 LLM servers.", 400)
            if any(item["name"].casefold() == clean["name"].casefold() for item in servers):
                return fail("An LLM server with that name already exists.", 400)
            servers.append(clean)
            if body.get("model_directory"):
                config["model_directory"] = clean["model_directory"]
            config["llama_servers"] = servers
            sync_managed_endpoints(config)
            if len(config["servers"]) > 64:
                return fail("Use at most 64 endpoints including managed servers.", 400)
            save_config(acc[3], config)
        if clean["enabled"] and clean["desired_running"]:
            llama_controller.request_start(clean["id"], local_servers(servers), config["llm_manager"])
        result = llama_controller.snapshot(clean)
        return jsonify({"server": result}), 201

    def remote_llm_server_update(server_id, body, target):
        if not is_remote_target(target):
            return fail("Remote execution targets must be an approved agent identity.", 400)
        with lock:
            acc = account()
            config = get_config(acc[3])
            servers = list(config.get("llama_servers", []))
            index = next((i for i, item in enumerate(servers) if item["id"] == server_id), None)
            if index is None:
                return fail("LLM server not found.", 404)
            previous = servers[index]
            if previous.get("execution_target", "local") not in ("local", target):
                # Moving a saved definition between execution hosts (remote to
                # a different agent, or remote back to local) is not enabled
                # yet; the old host must be stopped explicitly first.
                return fail("Moving a saved definition between execution hosts is not enabled "
                            "yet. No change was saved.", 409)
            problem = remote_target_problem(config, target)
            if problem is not None:
                return fail(problem, 409)
            try:
                clean = validate_remote_definition(
                    {**body, "id": server_id, "execution_target": target}, target)
            except (ValueError, TypeError) as exc:
                return fail(str(exc), 400)
            if any(i != index and item["name"].casefold() == clean["name"].casefold()
                   for i, item in enumerate(servers)):
                return fail("An LLM server with that name already exists.", 400)
            updated = [clean if item["id"] == server_id else item for item in servers]
            conflict = host_port_conflict(host_candidates(updated, target))
            if conflict is not None:
                return fail(f"Another enabled model on this host already uses port {conflict}.", 400)
            payload = reconcile_payload(config, target, updated)
            if payload_too_large(payload):
                return fail("The full host model set is too large to deliver in one update.", 400)
            servers[index] = clean
            config["llama_servers"] = servers
            sync_managed_endpoints(config)
            if len(config["servers"]) > 64:
                return fail("Use at most 64 endpoints including managed servers.", 400)
            tracker = agent_registry.sync_tracker(config)
            delivered = [item["id"] for item in host_candidates(updated, target)]
            tracker.note_persisted(target, [server_id])
            generation = tracker.generation(target)
            config["agent_sync"] = tracker.to_state()
            save_config(acc[3], config)
            operation, error = queue_host_reconcile(target, payload, tracker, generation, delivered)
            if operation is None:
                mark_delivery_failed(config, acc, target, generation, delivered, error)
                return fail(error, 503)
            sync = tracker.snapshot(server_id)
        if previous.get("execution_target", "local") == "local":
            # The definition no longer runs on this machine; stop what it owned.
            llama_controller.stop(previous)
        return jsonify({"server": unavailable_snapshot(
            clean, agent_registry.snapshot(config), sync), "sync": sync})

    @app.put("/api/llm-servers/<server_id>")
    def llama_servers_update(server_id: str):
        body = g.payload
        requested = body.get("execution_target", "local") if isinstance(body, dict) else "local"
        if requested != "local":
            return remote_llm_server_update(server_id, body, requested)
        try:
            clean = validate_server({**body, "id": server_id})
        except (ValueError, TypeError) as exc:
            return fail(str(exc), 400)
        with lock:
            acc = account()
            config = get_config(acc[3])
            servers = list(config.get("llama_servers", []))
            index = next((i for i, item in enumerate(servers) if item["id"] == server_id), None)
            if index is None:
                return fail("LLM server not found.", 404)
            if any(i != index and item["name"].casefold() == clean["name"].casefold()
                   for i, item in enumerate(servers)):
                return fail("An LLM server with that name already exists.", 400)
            previous = servers[index]
            if not is_local(previous):
                return fail("This definition is hosted on an agent. No local change was saved; "
                            "edit it through its agent execution target.", 409)
            servers[index] = clean
            if body.get("model_directory"):
                config["model_directory"] = clean["model_directory"]
            config["llama_servers"] = servers
            sync_managed_endpoints(config)
            if len(config["servers"]) > 64:
                return fail("Use at most 64 endpoints including managed servers.", 400)
            save_config(acc[3], config)
        if clean["enabled"] and clean["desired_running"]:
            if previous != clean:
                llama_controller.stop(previous)
            llama_controller.request_start(server_id, local_servers(servers), config["llm_manager"])
            result = llama_controller.snapshot(clean)
        else:
            llama_controller.stop(previous)
            result = llama_controller.snapshot(clean)
        return jsonify({"server": result})

    def llama_server_action(server_id: str, action: str):
        with lock:
            acc = account()
            config = get_config(acc[3])
            servers = list(config.get("llama_servers", []))
            index = next((i for i, item in enumerate(servers) if item["id"] == server_id), None)
            if index is None:
                return fail("LLM server not found.", 404)
            server = dict(servers[index])
            if not is_local(server):
                return fail("This definition is hosted on an agent. No local action was "
                            "attempted; use the agent-hosted controls for this server.", 409)
            if action in {"start", "restart", "enable"}:
                server["enabled"] = True
                server["desired_running"] = True
            elif action == "stop":
                server["desired_running"] = False
            elif action == "disable":
                server["enabled"] = False
                server["desired_running"] = False
            servers[index] = server
            save_config(acc[3], {**config, "llama_servers": servers})
        if action == "restart":
            llama_controller.stop(server)
            llama_controller.request_start(server_id, local_servers(servers), config["llm_manager"])
            result = llama_controller.snapshot(server)
        elif action in {"start", "enable"}:
            llama_controller.request_start(server_id, local_servers(servers), config["llm_manager"])
            result = llama_controller.snapshot(server)
        elif action in {"stop", "disable"}:
            llama_controller.stop(server)
            result = llama_controller.snapshot(server)
        else:
            return fail("Unsupported LLM server action.", 400)
        return jsonify({"server": result})

    for action_name in ("start", "stop", "restart", "enable", "disable"):
        def bind_llama_action(action):
            def endpoint(server_id):
                return llama_server_action(server_id, action)
            endpoint.__name__ = f"llama_server_{action}"
            return endpoint
        app.add_url_rule(
            f"/api/llm-servers/<server_id>/{action_name}", endpoint=f"llama_server_{action_name}",
            view_func=bind_llama_action(action_name), methods=["POST"],
        )

    def remote_llm_server_delete(server_id, server, config, acc, servers):
        target = server.get("execution_target")
        if not is_remote_target(target):
            # A malformed saved identity can never be resolved to an agent;
            # fail closed without removing anything.
            return fail("The saved target is not a valid agent identity. No definition was removed.", 409)
        problem = remote_target_problem(config, target)
        if problem is not None:
            return fail(problem, 409)
        remaining = [item for item in servers if item["id"] != server_id]
        payload = reconcile_payload(config, target, remaining)
        if payload_too_large(payload):
            return fail("The full host model set is too large to deliver in one update.", 400)
        config["llama_servers"] = remaining
        sync_managed_endpoints(config)
        tracker = agent_registry.sync_tracker(config)
        # Bump the agent's generation so an in-flight result for an older
        # delivery cannot mark the removed definition's state afterwards.
        tracker.note_persisted(target, [])
        generation = tracker.generation(target)
        config["agent_sync"] = tracker.to_state()
        save_config(acc[3], config)
        operation, error = queue_host_reconcile(
            target, payload, tracker, generation,
            [item["id"] for item in host_candidates(remaining, target)])
        if operation is None:
            return fail(error, 503)
        return jsonify({"ok": True, "operation": operation["id"]})

    @app.delete("/api/llm-servers/<server_id>")
    def llama_servers_delete(server_id: str):
        with lock:
            acc = account()
            config = get_config(acc[3])
            servers = list(config.get("llama_servers", []))
            server = next((item for item in servers if item["id"] == server_id), None)
            if server is None:
                return fail("LLM server not found.", 404)
            if not is_local(server):
                return remote_llm_server_delete(server_id, server, config, acc, servers)
            remaining = [item for item in servers if item["id"] != server_id]
            config["llama_servers"] = remaining
            sync_managed_endpoints(config)
            save_config(acc[3], config)
        llama_controller.stop(server)
        llama_controller.forget(server_id)
        return jsonify({"ok": True})

    return app
