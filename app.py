"""Private OpenCode Stats web application."""
from __future__ import annotations

import base64
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time
from urllib.error import URLError, HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import Flask, jsonify, render_template, request

from analytics import read_day, read_stats
from recovery import RECOVERY_AAD


ITERATIONS = 310_000
CHALLENGE_TTL = 90
SESSION_TTL = 30 * 60
PROBE_INTERVAL = 5 * 60
HISTORY_WINDOW = 24 * 60 * 60 * 1000
AAD = b"opencode-stats-config-v1"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(value: str) -> bytes:
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError("Invalid encoding")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def default_database() -> str:
    return str(Path.home() / ".local" / "share" / "opencode" / "opencode.db")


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
        return {"healthy": 200 <= status < 300, "status": status,
                "latency_ms": round((time.monotonic() - started) * 1000)}
    except HTTPError as exc:
        return {"healthy": False, "status": exc.code,
                "latency_ms": round((time.monotonic() - started) * 1000)}
    except (URLError, OSError, ValueError) as exc:
        return {"healthy": False, "status": None,
                "latency_ms": round((time.monotonic() - started) * 1000),
                "error": type(exc).__name__}


def create_app(data_dir: str | Path | None = None, *, enable_monitor: bool = True) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    root = Path(data_dir or os.environ.get("OPENCODE_STATS_DATA") or Path(__file__).parent / "data")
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
    sessions: dict[str, float] = {}
    attempts: dict[str, deque] = defaultdict(deque)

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

    def get_config(verifier: bytes) -> dict:
        with connect() as conn:
            row = conn.execute("SELECT nonce, ciphertext FROM encrypted_config WHERE id=1").fetchone()
        if row is None:
            return {"database": default_database(), "servers": []}
        return json.loads(AESGCM(config_key(verifier)).decrypt(row[0], row[1], AAD))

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

    def server_snapshot(config: dict) -> list[dict]:
        history = config.get("history", {})
        cutoff = int(time.time() * 1000) - HISTORY_WINDOW
        results = []
        for item in config["servers"]:
            samples = [sample for sample in history.get(item["url"], [])
                       if sample["at"] >= cutoff]
            latest = samples[-1] if samples else None
            results.append({**item, "history": samples, "latest": latest})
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

    def monitor_loop():
        # Runs once at launch, then at five-minute intervals while Waitress runs.
        while True:
            try:
                check_servers()
            except Exception:
                app.logger.exception("Server monitor cycle failed")
            time.sleep(PROBE_INTERVAL)

    def fail(message="Authentication failed.", status=401):
        return jsonify({"error": message}), status

    @app.after_request
    def secure_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
            "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.before_request
    def guard():
        if request.path.startswith("/api/") and request.method != "GET":
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                return fail("Origin mismatch.", 403)
        if request.path.startswith("/api/") and request.content_length and request.content_length > 16_384:
            return fail("Request too large.", 413)
        if request.path.startswith("/api/") and request.path not in (
            "/api/status", "/api/challenge", "/api/login", "/api/setup"
        ):
            token = request.headers.get("Authorization", "").removeprefix("Bearer ")
            with lock:
                expiry = sessions.get(token, 0)
                if expiry < time.monotonic():
                    sessions.pop(token, None)
                    return fail()
                sessions[token] = time.monotonic() + SESSION_TTL

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/status")
    def status():
        return jsonify({"setup": account() is not None,
                        "recovery": recovery_row() is not None, "iterations": ITERATIONS})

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
        signature = unb64(body.get("signature", ""))
        proof = unb64(body.get("proof", ""))
        if len(verifier) != 32 or len(username) != 64 or len(public) > 512:
            raise ValueError("Invalid credentials.")
        message = f"{nonce}:{username}:{public}".encode("ascii")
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
        return username, verifier, record

    @app.post("/api/setup")
    def setup():
        if request.remote_addr not in ("127.0.0.1", "::1"):
            return fail("Initial setup is local-only.", 403)
        with lock:
            if account() is not None:
                return fail("Already configured.", 409)
            body = request.get_json(silent=True) or {}
            try:
                username, verifier, issued = verify_payload(body)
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
                    new_config = {"database": default_database(), "servers": [], "history": {}}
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
            except Exception:
                return fail("Setup failed. Request a new challenge.", 400)
            if pending is not None:
                (root / "recovery-code.txt").unlink(missing_ok=True)
            token = b64(secrets.token_bytes(32))
            sessions[token] = time.monotonic() + SESSION_TTL
        return jsonify({"token": token})

    @app.post("/api/login")
    def login():
        acc = account()
        if acc is None:
            return fail("Set up the owner account first.", 409)
        body = request.get_json(silent=True) or {}
        try:
            username, _, _ = verify_payload(body, acc[3])
            if not hmac.compare_digest(username, acc[0]):
                raise ValueError("Invalid user.")
        except Exception:
            return fail()
        token = b64(secrets.token_bytes(32))
        with lock:
            sessions[token] = time.monotonic() + SESSION_TTL
        return jsonify({"token": token})

    @app.post("/api/logout")
    def logout():
        with lock:
            sessions.pop(request.headers["Authorization"].removeprefix("Bearer "), None)
        return jsonify({"ok": True})

    @app.get("/api/config")
    def config_get():
        current = get_config(account()[3])
        return jsonify({"database": current["database"], "servers": current["servers"]})

    @app.put("/api/config")
    def config_put():
        body = request.get_json(silent=True) or {}
        path = body.get("database")
        servers = body.get("servers")
        if not isinstance(path, str) or not 1 <= len(path) <= 1024:
            return fail("Invalid database path.", 400)
        if not isinstance(servers, list) or len(servers) > 20:
            return fail("Use at most 20 servers.", 400)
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
            keep = {server["url"] for server in clean}
            history = {url: samples for url, samples in current.get("history", {}).items() if url in keep}
            save_config(acc[3], {"database": path, "servers": clean, "history": history})
        return jsonify({"ok": True})

    @app.get("/api/stats")
    def stats():
        path = get_config(account()[3])["database"]
        try:
            return jsonify(read_stats(path))
        except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
            return jsonify({"error": f"Could not read OpenCode database: {exc}"}), 422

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

    if enable_monitor:
        threading.Thread(target=monitor_loop, daemon=True, name="opencode-stats-monitor").start()

    return app
